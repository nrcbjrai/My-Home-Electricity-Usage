import base64
import calendar
import csv
import io
import os
import secrets
import tempfile
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.background import BackgroundTask

from app.database import (
    BASE_DIR,
    DB_PATH,
    clear_readings_by_source,
    create_backup_snapshot,
    get_latest_reading,
    get_readings_in_range,
    get_recent_sync_logs,
    get_settings,
    init_db,
    insert_reading,
    log_sync,
    update_settings,
)
from app.demo_data import generate_demo_readings
from app.tariff import calculate_reading_cost, compare_normal_vs_tou
from app.tuya_client import fetch_tuya_meter

STATIC_DIR = BASE_DIR / "static"
scheduler = BackgroundScheduler()
SYNC_JOB_ID = "tuya_hourly_sync"
_sync_lock = threading.Lock()


def _sanitize_tuya_for_client(tuya_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Never return the plaintext Tuya local_key to the browser."""
    sanitized = dict(tuya_cfg)
    has_key = bool(sanitized.get("local_key"))
    sanitized["local_key"] = ""
    sanitized["local_key_set"] = has_key
    return sanitized


def sync_tuya_once(manual: bool = False) -> Dict[str, Any]:
    """Read current values from Tuya Watt Meter and store into SQLite."""
    if not _sync_lock.acquire(blocking=False):
        return {"ok": False, "skipped": True, "message": "กำลัง Sync อยู่แล้ว กรุณารอสักครู่"}
    try:
        return _sync_tuya_locked(manual=manual)
    finally:
        _sync_lock.release()


def _compute_delta(
    cur_total: Optional[float],
    prev_total: Optional[float],
    cur_power_w: Optional[float],
    elapsed_hours: float,
) -> float:
    if cur_total is not None and prev_total is not None:
        delta = cur_total - float(prev_total)
        return round(delta, 4) if delta >= 0 else round(cur_total, 4)
    if cur_power_w is not None and elapsed_hours <= 6.0:
        return round((cur_power_w * elapsed_hours) / 1000.0, 4)
    return 0.0


def _sync_tuya_locked(manual: bool = False) -> Dict[str, Any]:
    now = datetime.now().replace(microsecond=0)
    now_iso = now.isoformat(timespec="seconds")
    settings = get_settings()
    tuya_cfg = settings["tuya"]

    if not manual and not tuya_cfg.get("enabled", False):
        return {"ok": False, "skipped": True, "message": "Auto-sync is disabled"}

    try:
        result = fetch_tuya_meter(tuya_cfg)
        parsed = result["parsed"]
        raw_dps = result["raw_dps"]

        prev = get_latest_reading(source="tuya")
        kwh_used = 0.0
        kwh_used_a = 0.0
        kwh_used_b = 0.0
        total_kwh = parsed.get("total_kwh")
        power_w = parsed.get("power_w")
        total_kwh_a = parsed.get("total_kwh_a")
        power_a_w = parsed.get("power_a_w")
        total_kwh_b = parsed.get("total_kwh_b")
        power_b_w = parsed.get("power_b_w")

        if prev is not None:
            prev_dt = datetime.fromisoformat(prev["timestamp"])
            elapsed_hours = max(0.0, (now - prev_dt).total_seconds() / 3600.0)
            kwh_used = _compute_delta(total_kwh, prev.get("total_kwh"), power_w, elapsed_hours)
            kwh_used_a = _compute_delta(total_kwh_a, prev.get("total_kwh_a"), power_a_w, elapsed_hours)
            kwh_used_b = _compute_delta(total_kwh_b, prev.get("total_kwh_b"), power_b_w, elapsed_hours)

        reading_id = insert_reading(
            timestamp=now_iso,
            voltage_v=parsed.get("voltage_v"),
            current_a=parsed.get("current_a"),
            power_w=power_w,
            total_kwh=total_kwh,
            kwh_used=kwh_used,
            source="tuya",
            raw_dps=raw_dps,
            power_a_w=power_a_w,
            current_a_a=parsed.get("current_a_a"),
            total_kwh_a=total_kwh_a,
            kwh_used_a=kwh_used_a,
            power_b_w=power_b_w,
            current_b_a=parsed.get("current_b_a"),
            total_kwh_b=total_kwh_b,
            kwh_used_b=kwh_used_b,
        )
        msg = (
            f"Synced OK (Power: {power_w} W [A:{power_a_w}W, B:{power_b_w}W], "
            f"Total: {total_kwh} kWh, Delta: {kwh_used} kWh)"
        )
        log_sync(now_iso, "success", msg)
        return {
            "ok": True,
            "reading_id": reading_id,
            "timestamp": now_iso,
            "parsed": parsed,
            "kwh_used": kwh_used,
            "kwh_used_a": kwh_used_a,
            "kwh_used_b": kwh_used_b,
            "raw_dps": raw_dps,
            "message": msg,
        }
    except Exception as exc:
        err_msg = str(exc)
        log_sync(now_iso, "error", err_msg)
        return {"ok": False, "timestamp": now_iso, "message": err_msg}


def configure_scheduler() -> None:
    settings = get_settings()
    tuya_cfg = settings["tuya"]
    interval_min = max(5, int(tuya_cfg.get("sync_interval_minutes", 60)))

    if scheduler.get_job(SYNC_JOB_ID):
        scheduler.remove_job(SYNC_JOB_ID)

    if interval_min == 60:
        # Run cleanly at the top of every hour (:00)
        scheduler.add_job(
            sync_tuya_once,
            trigger="cron",
            minute=0,
            id=SYNC_JOB_ID,
            replace_existing=True,
            kwargs={"manual": False},
        )
    else:
        scheduler.add_job(
            sync_tuya_once,
            trigger="interval",
            minutes=interval_min,
            id=SYNC_JOB_ID,
            replace_existing=True,
            kwargs={"manual": False},
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    configure_scheduler()
    if not scheduler.running:
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="My-Home-Electricity-Usage", lifespan=lifespan)


@app.middleware("http")
async def optional_basic_auth(request: Request, call_next):
    """
    If APP_PASSWORD env var is set, require HTTP Basic Auth for all routes.
    Set APP_USER (default: 'admin') and APP_PASSWORD in systemd for LAN protection.
    """
    expected_pass = os.environ.get("APP_PASSWORD", "")
    if not expected_pass:
        return await call_next(request)

    expected_user = os.environ.get("APP_USER", "admin")
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Basic "):
        try:
            decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
            user, _, passwd = decoded.partition(":")
            if secrets.compare_digest(user, expected_user) and secrets.compare_digest(
                passwd, expected_pass
            ):
                return await call_next(request)
        except Exception:
            pass

    return Response(
        content="Unauthorized",
        status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="My Home Electricity Usage"'},
    )


class TariffUpdate(BaseModel):
    mode: str = "flat"
    flat_rate: float = 5.0
    tou: Dict[str, Any] = {}
    ft_rate: float = 0.0
    vat_percent: float = 0.0
    currency: str = "THB"


class TuyaUpdate(BaseModel):
    ip: str = "192.168.1.100"
    device_id: str = ""
    local_key: str = ""
    version: str = "3.3"
    sync_interval_minutes: int = 60
    enabled: bool = False
    dps_preset: str = "auto"
    channel_a_name: str = "Home"
    channel_b_name: str = "EV Charger"
    dps_map: Dict[str, Any] = {}


def _parse_date(date_str: Optional[str]) -> datetime:
    if not date_str:
        return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        return datetime.strptime(date_str[:10], "%Y-%m-%d")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid date format, use YYYY-MM-DD") from exc


def _hour_in_window(hour: int, start_hour: int, end_hour: int) -> bool:
    if start_hour <= end_hour:
        return start_hour <= hour <= end_hour
    # Overnight window (e.g. 22 -> 6)
    return hour >= start_hour or hour <= end_hour


def _empty_bucket(key: str, label: str) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "kwh": 0.0,
        "cost": 0.0,
        "kwh_a": 0.0,
        "cost_a": 0.0,
        "kwh_b": 0.0,
        "cost_b": 0.0,
        "on_peak_kwh": 0.0,
        "off_peak_kwh": 0.0,
        "on_peak_cost": 0.0,
        "off_peak_cost": 0.0,
        "readings": 0,
    }


def _resolve_range_and_buckets(
    period: str,
    ref_date: datetime,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    buckets: List[Dict[str, Any]] = []
    bucket_index: Dict[str, int] = {}
    granularity = "day"

    if period == "day":
        start = ref_date.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        label = start.strftime("%Y-%m-%d")
        granularity = "hour"
        for h in range(24):
            key = f"{h:02d}:00"
            bucket_index[key] = len(buckets)
            buckets.append(_empty_bucket(key, key))
    elif period == "week":
        start = (ref_date - timedelta(days=ref_date.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        end = start + timedelta(days=7)
        label = f"{start.strftime('%Y-%m-%d')} ถึง {(end - timedelta(days=1)).strftime('%Y-%m-%d')}"
        day_names = ["จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส.", "อา."]
        granularity = "day"
        for i in range(7):
            d = start + timedelta(days=i)
            key = d.strftime("%Y-%m-%d")
            bucket_index[key] = len(buckets)
            buckets.append(_empty_bucket(key, f"{day_names[i]} {d.strftime('%d/%m')}"))
    elif period == "month":
        start = ref_date.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        end = start + timedelta(days=days_in_month)
        label = start.strftime("%Y-%m")
        granularity = "day"
        for day_num in range(1, days_in_month + 1):
            d = start.replace(day=day_num)
            key = d.strftime("%Y-%m-%d")
            bucket_index[key] = len(buckets)
            buckets.append(_empty_bucket(key, f"{day_num:02d}"))
    elif period == "year":
        start = ref_date.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        end = start.replace(year=start.year + 1)
        label = str(start.year)
        month_names = [
            "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
            "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.",
        ]
        granularity = "month"
        for m in range(1, 13):
            key = f"{start.year}-{m:02d}"
            bucket_index[key] = len(buckets)
            buckets.append(_empty_bucket(key, month_names[m - 1]))
    elif period == "custom":
        s_dt = _parse_date(start_date) if start_date else (ref_date - timedelta(days=6))
        e_dt = _parse_date(end_date) if end_date else ref_date
        if e_dt < s_dt:
            s_dt, e_dt = e_dt, s_dt
        start = s_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        end = e_dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        span_days = (end - start).days
        label = f"{start.strftime('%Y-%m-%d')} ถึง {(end - timedelta(days=1)).strftime('%Y-%m-%d')}"

        if span_days <= 2:
            granularity = "day_hour"
            cur = start
            while cur < end:
                key = cur.strftime("%Y-%m-%d %H:00")
                lbl = cur.strftime("%d/%m %H:00") if span_days > 1 else cur.strftime("%H:00")
                bucket_index[key] = len(buckets)
                buckets.append(_empty_bucket(key, lbl))
                cur += timedelta(hours=1)
        elif span_days <= 62:
            granularity = "day"
            cur = start
            while cur < end:
                key = cur.strftime("%Y-%m-%d")
                bucket_index[key] = len(buckets)
                buckets.append(_empty_bucket(key, cur.strftime("%d/%m")))
                cur += timedelta(days=1)
        else:
            granularity = "month"
            cur_y, cur_m = start.year, start.month
            end_inc = end - timedelta(days=1)
            while (cur_y, cur_m) <= (end_inc.year, end_inc.month):
                key = f"{cur_y}-{cur_m:02d}"
                bucket_index[key] = len(buckets)
                buckets.append(_empty_bucket(key, key))
                cur_m += 1
                if cur_m > 12:
                    cur_m = 1
                    cur_y += 1
    else:
        raise HTTPException(
            status_code=400, detail="period must be day, week, month, year, or custom"
        )

    return start, end, label, granularity, buckets, bucket_index


def _aggregate_usage(
    period: str,
    ref_date: datetime,
    tariff_cfg: Dict[str, Any],
    channel: str = "all",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    start_hour: int = 0,
    end_hour: int = 23,
    tuya_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    start, end, label, granularity, buckets, bucket_index = _resolve_range_and_buckets(
        period, ref_date, start_date=start_date, end_date=end_date
    )

    readings = get_readings_in_range(
        start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")
    )

    total_kwh = 0.0
    total_cost = 0.0
    total_kwh_a = 0.0
    total_cost_a = 0.0
    total_kwh_b = 0.0
    total_cost_b = 0.0
    on_peak_kwh = 0.0
    off_peak_kwh = 0.0
    on_peak_cost = 0.0
    off_peak_cost = 0.0
    compare_items = []

    for r in readings:
        ts = r["timestamp"]
        dt = datetime.fromisoformat(ts)
        if not _hour_in_window(dt.hour, start_hour, end_hour):
            continue

        kwh_total_row = float(r.get("kwh_used") or 0.0)
        kwh_a = float(r.get("kwh_used_a") or 0.0)
        kwh_b = float(r.get("kwh_used_b") or 0.0)
        # Fallback for legacy single-channel rows before dual-channel backfill
        if kwh_a == 0.0 and kwh_b == 0.0 and kwh_total_row > 0.0:
            kwh_a = kwh_total_row

        cost_a, tou_period, _ = calculate_reading_cost(ts, kwh_a, tariff_cfg)
        cost_b, _, _ = calculate_reading_cost(ts, kwh_b, tariff_cfg)

        if channel == "a":
            sel_kwh, sel_cost = kwh_a, cost_a
        elif channel == "b":
            sel_kwh, sel_cost = kwh_b, cost_b
        else:
            sel_kwh = kwh_total_row if kwh_total_row > 0 else (kwh_a + kwh_b)
            sel_cost, _, _ = calculate_reading_cost(ts, sel_kwh, tariff_cfg)

        compare_items.append((ts, sel_kwh))

        if granularity == "hour":
            bkey = f"{dt.hour:02d}:00"
        elif granularity == "day_hour":
            bkey = dt.strftime("%Y-%m-%d %H:00")
        elif granularity == "day":
            bkey = dt.strftime("%Y-%m-%d")
        else:
            bkey = dt.strftime("%Y-%m")

        idx = bucket_index.get(bkey)
        if idx is not None:
            b = buckets[idx]
            b["kwh"] += sel_kwh
            b["cost"] += sel_cost
            b["kwh_a"] += kwh_a
            b["cost_a"] += cost_a
            b["kwh_b"] += kwh_b
            b["cost_b"] += cost_b
            b["readings"] += 1
            if tou_period == "on_peak":
                b["on_peak_kwh"] += sel_kwh
                b["on_peak_cost"] += sel_cost
            elif tou_period == "off_peak":
                b["off_peak_kwh"] += sel_kwh
                b["off_peak_cost"] += sel_cost

        total_kwh += sel_kwh
        total_cost += sel_cost
        total_kwh_a += kwh_a
        total_cost_a += cost_a
        total_kwh_b += kwh_b
        total_cost_b += cost_b
        if tou_period == "on_peak":
            on_peak_kwh += sel_kwh
            on_peak_cost += sel_cost
        elif tou_period == "off_peak":
            off_peak_kwh += sel_kwh
            off_peak_cost += sel_cost

    # If filtering by hour window on hourly views, trim buckets to only matching hours
    if granularity == "hour" and not (start_hour == 0 and end_hour == 23):
        buckets = [
            b for b in buckets if _hour_in_window(int(b["key"][:2]), start_hour, end_hour)
        ]
    elif granularity == "day_hour" and not (start_hour == 0 and end_hour == 23):
        buckets = [
            b for b in buckets if _hour_in_window(int(b["key"][11:13]), start_hour, end_hour)
        ]

    for b in buckets:
        b["kwh"] = round(b["kwh"], 3)
        b["cost"] = round(b["cost"], 2)
        b["kwh_a"] = round(b["kwh_a"], 3)
        b["cost_a"] = round(b["cost_a"], 2)
        b["kwh_b"] = round(b["kwh_b"], 3)
        b["cost_b"] = round(b["cost_b"], 2)
        b["on_peak_kwh"] = round(b["on_peak_kwh"], 3)
        b["off_peak_kwh"] = round(b["off_peak_kwh"], 3)
        b["on_peak_cost"] = round(b["on_peak_cost"], 2)
        b["off_peak_cost"] = round(b["off_peak_cost"], 2)

    ch_names = {
        "a": (tuya_cfg or {}).get("channel_a_name") or "Channel A",
        "b": (tuya_cfg or {}).get("channel_b_name") or "Channel B",
    }

    comparison = compare_normal_vs_tou(
        compare_items,
        tariff_cfg,
        include_service_charge=(period in ("month", "year")),
    )

    return {
        "period": period,
        "channel": channel,
        "channel_names": ch_names,
        "label": label,
        "start": start.strftime("%Y-%m-%d"),
        "end": (end - timedelta(seconds=1)).strftime("%Y-%m-%d"),
        "start_hour": start_hour,
        "end_hour": end_hour,
        "tariff_mode": tariff_cfg.get("mode", "flat"),
        "comparison": comparison,
        "totals": {
            "kwh": round(total_kwh, 3),
            "cost": round(total_cost, 2),
            "kwh_a": round(total_kwh_a, 3),
            "cost_a": round(total_cost_a, 2),
            "kwh_b": round(total_kwh_b, 3),
            "cost_b": round(total_cost_b, 2),
            "on_peak_kwh": round(on_peak_kwh, 3),
            "off_peak_kwh": round(off_peak_kwh, 3),
            "on_peak_cost": round(on_peak_cost, 2),
            "off_peak_cost": round(off_peak_cost, 2),
            "avg_rate": round(total_cost / total_kwh, 2) if total_kwh > 0 else 0.0,
        },
        "buckets": buckets,
    }


@app.get("/api/summary")
def api_summary():
    settings = get_settings()
    tariff_cfg = settings["tariff"]
    tuya_cfg = settings["tuya"]

    now = datetime.now()
    today_agg = _aggregate_usage("day", now, tariff_cfg, tuya_cfg=tuya_cfg)
    month_agg = _aggregate_usage("month", now, tariff_cfg, tuya_cfg=tuya_cfg)
    latest = get_latest_reading()
    logs = get_recent_sync_logs(limit=1)

    return {
        "latest": latest,
        "today": today_agg["totals"],
        "month": month_agg["totals"],
        "channel_names": {
            "a": tuya_cfg.get("channel_a_name") or "Channel A",
            "b": tuya_cfg.get("channel_b_name") or "Channel B",
        },
        "tariff": {
            "mode": tariff_cfg.get("mode", "flat"),
            "flat_rate": tariff_cfg.get("flat_rate", 5.0),
            "on_peak_rate": tariff_cfg.get("tou", {}).get("on_peak_rate", 5.7982),
            "off_peak_rate": tariff_cfg.get("tou", {}).get("off_peak_rate", 2.6369),
        },
        "tuya_status": {
            "ip": tuya_cfg.get("ip"),
            "configured": bool(tuya_cfg.get("device_id") and tuya_cfg.get("local_key")),
            "enabled": bool(tuya_cfg.get("enabled", False)),
            "sync_interval_minutes": tuya_cfg.get("sync_interval_minutes", 60),
            "last_log": logs[0] if logs else None,
        },
    }


@app.get("/api/usage")
def api_usage(
    period: str = Query("day", pattern="^(day|week|month|year|custom)$"),
    date: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    start_hour: int = Query(0, ge=0, le=23),
    end_hour: int = Query(23, ge=0, le=23),
    channel: str = Query("all", pattern="^(all|split|a|b)$"),
):
    settings = get_settings()
    ref_date = _parse_date(date)
    return _aggregate_usage(
        period,
        ref_date,
        settings["tariff"],
        channel=channel,
        start_date=start_date,
        end_date=end_date,
        start_hour=start_hour,
        end_hour=end_hour,
        tuya_cfg=settings["tuya"],
    )


@app.get("/api/settings")
def api_get_settings():
    cfg = get_settings()
    cfg["tuya"] = _sanitize_tuya_for_client(cfg["tuya"])
    return cfg


@app.put("/api/settings/tariff")
def api_update_tariff(payload: TariffUpdate):
    if payload.mode not in ("flat", "tou"):
        raise HTTPException(status_code=400, detail="mode must be 'flat' or 'tou'")
    updated = update_settings("tariff", payload.model_dump())
    return {"ok": True, "tariff": updated}


@app.put("/api/settings/tuya")
def api_update_tuya(payload: TuyaUpdate):
    data = payload.model_dump()
    # Preserve existing local_key if browser left the masked field blank
    if not data.get("local_key"):
        existing_key = get_settings()["tuya"].get("local_key", "")
        data["local_key"] = existing_key
    updated = update_settings("tuya", data)
    configure_scheduler()
    return {"ok": True, "tuya": _sanitize_tuya_for_client(updated)}


@app.post("/api/tuya/test")
def api_test_tuya(payload: Optional[TuyaUpdate] = None):
    stored_tuya = get_settings()["tuya"]
    if payload is not None:
        cfg = payload.model_dump()
        if not cfg.get("local_key"):
            cfg["local_key"] = stored_tuya.get("local_key", "")
    else:
        cfg = stored_tuya
    try:
        res = fetch_tuya_meter(cfg)
        return {"ok": True, **res}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/sync")
def api_manual_sync():
    return sync_tuya_once(manual=True)


@app.get("/api/sync/logs")
def api_sync_logs(limit: int = Query(20, ge=1, le=100)):
    return {"logs": get_recent_sync_logs(limit=limit)}


@app.post("/api/demo/generate")
def api_generate_demo(days: int = Query(365, ge=7, le=730)):
    res = generate_demo_readings(days=days)
    return {"ok": True, **res}


@app.delete("/api/demo/clear")
def api_clear_demo():
    deleted = clear_readings_by_source("demo")
    return {"ok": True, "deleted": deleted}


@app.get("/api/export/csv")
def api_export_csv(
    period: str = Query("month", pattern="^(day|week|month|year|custom)$"),
    date: Optional[str] = Query(None),
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    start_hour: int = Query(0, ge=0, le=23),
    end_hour: int = Query(23, ge=0, le=23),
    channel: str = Query("all", pattern="^(all|split|a|b)$"),
):
    settings = get_settings()
    tariff_cfg = settings["tariff"]
    ref_date = _parse_date(date)
    start, end, _, _, _, _ = _resolve_range_and_buckets(
        period, ref_date, start_date=start_date, end_date=end_date
    )

    readings = get_readings_in_range(
        start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "timestamp",
            "voltage_v",
            "current_a",
            "power_w",
            "power_a_w",
            "power_b_w",
            "total_kwh",
            "kwh_used_total",
            "kwh_used_a",
            "kwh_used_b",
            "selected_channel",
            "selected_kwh",
            "tariff_period",
            "rate_thb_per_kwh",
            "cost_thb",
            "source",
        ]
    )
    for r in readings:
        dt = datetime.fromisoformat(r["timestamp"])
        if not _hour_in_window(dt.hour, start_hour, end_hour):
            continue
        kwh_total = float(r.get("kwh_used") or 0.0)
        kwh_a = float(r.get("kwh_used_a") or 0.0)
        kwh_b = float(r.get("kwh_used_b") or 0.0)
        if kwh_a == 0.0 and kwh_b == 0.0 and kwh_total > 0.0:
            kwh_a = kwh_total
        sel_kwh = kwh_a if channel == "a" else (kwh_b if channel == "b" else kwh_total)
        cost, t_period, rate = calculate_reading_cost(r["timestamp"], sel_kwh, tariff_cfg)
        writer.writerow(
            [
                r["timestamp"],
                r["voltage_v"],
                r["current_a"],
                r["power_w"],
                r.get("power_a_w"),
                r.get("power_b_w"),
                r["total_kwh"],
                round(kwh_total, 4),
                round(kwh_a, 4),
                round(kwh_b, 4),
                channel,
                round(sel_kwh, 4),
                t_period,
                round(rate, 4),
                round(cost, 2),
                r["source"],
            ]
        )

    output.seek(0)
    filename = f"electricity_{period}_{channel}_{start.strftime('%Y-%m-%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/backup/db")
def api_backup_db():
    if not DB_PATH.exists():
        raise HTTPException(status_code=404, detail="Database file not found")
    fd, tmp_name = tempfile.mkstemp(prefix="electricity_backup_", suffix=".db")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        create_backup_snapshot(tmp_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Backup failed: {exc}") from exc

    return FileResponse(
        path=tmp_path,
        filename=f"electricity_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.db",
        media_type="application/octet-stream",
        background=BackgroundTask(tmp_path.unlink, missing_ok=True),
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(index_file)
