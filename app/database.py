import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ELECTRICITY_DATA_DIR", BASE_DIR / "data"))
DB_PATH = DATA_DIR / "electricity.db"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "tuya": {
        "ip": "192.168.1.100",
        "device_id": "",
        "local_key": "",
        "version": "3.3",
        "sync_interval_minutes": 60,
        "enabled": False,
        "dps_preset": "auto",
        "channel_a_name": "Home",
        "channel_b_name": "EV Charger",
        "dps_map": {
            "total_kwh_dp": "17",
            "total_kwh_scale": 0.01,
            "current_dp": "18",
            "current_scale": 0.001,
            "power_dp": "19",
            "power_scale": 0.1,
            "voltage_dp": "20",
            "voltage_scale": 0.1,
        },
    },
    "tariff": {
        "mode": "flat",  # "flat" or "tou"
        "flat_rate": 5.0,
        "tou": {
            "on_peak_rate": 5.7982,
            "off_peak_rate": 2.6369,
            "on_peak_start_hour": 9,
            "on_peak_end_hour": 22,
            "on_peak_days": [0, 1, 2, 3, 4],  # 0=Mon .. 6=Sun
            "holidays": [],  # ["YYYY-MM-DD", ...]
        },
        "ft_rate": 0.0,
        "vat_percent": 0.0,
        "currency": "THB",
    },
}


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = deep_merge(result[k], v)
        else:
            result[k] = v
    return result


@contextmanager
def get_conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                voltage_v REAL,
                current_a REAL,
                power_w REAL,
                total_kwh REAL,
                kwh_used REAL NOT NULL DEFAULT 0.0,
                power_a_w REAL,
                current_a_a REAL,
                total_kwh_a REAL,
                kwh_used_a REAL NOT NULL DEFAULT 0.0,
                power_b_w REAL,
                current_b_a REAL,
                total_kwh_b REAL,
                kwh_used_b REAL NOT NULL DEFAULT 0.0,
                source TEXT NOT NULL DEFAULT 'tuya',
                raw_dps TEXT
            );
            """
        )
        # Safe schema migration for existing DBs
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(readings)").fetchall()
        }
        migrations = [
            ("power_a_w", "REAL"),
            ("current_a_a", "REAL"),
            ("total_kwh_a", "REAL"),
            ("kwh_used_a", "REAL NOT NULL DEFAULT 0.0"),
            ("power_b_w", "REAL"),
            ("current_b_a", "REAL"),
            ("total_kwh_b", "REAL"),
            ("kwh_used_b", "REAL NOT NULL DEFAULT 0.0"),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE readings ADD COLUMN {col_name} {col_def};")

        # Backfill dual-channel fields from raw_dps for existing PJ1103B rows if needed
        rows_to_backfill = conn.execute(
            """
            SELECT id, raw_dps FROM readings
            WHERE source = 'tuya' AND raw_dps IS NOT NULL AND total_kwh_a IS NULL
            ORDER BY timestamp ASC, id ASC
            """
        ).fetchall()
        if rows_to_backfill:
            prev_a = None
            prev_b = None
            for row in rows_to_backfill:
                try:
                    dps = json.loads(row["raw_dps"])
                except Exception:
                    continue
                if "106" not in dps and "108" not in dps:
                    continue
                pa = round(float(dps["101"]) * 0.1, 2) if "101" in dps else None
                ca = round(float(dps["113"]) * 0.001, 3) if "113" in dps else None
                ta = round(float(dps["106"]) * 0.01, 4) if "106" in dps else None
                pb = round(float(dps["105"]) * 0.1, 2) if "105" in dps else None
                cb = round(float(dps["114"]) * 0.001, 3) if "114" in dps else None
                tb = round(float(dps["108"]) * 0.01, 4) if "108" in dps else None

                da = 0.0
                if ta is not None and prev_a is not None:
                    da = round(ta - prev_a, 4) if ta >= prev_a else round(ta, 4)
                db = 0.0
                if tb is not None and prev_b is not None:
                    db = round(tb - prev_b, 4) if tb >= prev_b else round(tb, 4)

                if ta is not None:
                    prev_a = ta
                if tb is not None:
                    prev_b = tb

                conn.execute(
                    """
                    UPDATE readings
                    SET power_a_w = ?, current_a_a = ?, total_kwh_a = ?, kwh_used_a = ?,
                        power_b_w = ?, current_b_a = ?, total_kwh_b = ?, kwh_used_b = ?
                    WHERE id = ?
                    """,
                    (pa, ca, ta, max(0.0, da), pb, cb, tb, max(0.0, db), row["id"]),
                )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_readings_timestamp ON readings(timestamp);"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                message TEXT
            );
            """
        )
        # One-time bidirectional backfill for PJ1103B meters (handles reversed CT clamp e.g. DP 104=REVERSE / DP 109)
        mig_row = conn.execute(
            "SELECT value FROM settings WHERE key = 'migration_pj1103b_bidir_v1'"
        ).fetchone()
        if mig_row is None:
            tuya_rows = conn.execute(
                """
                SELECT id, raw_dps FROM readings
                WHERE source = 'tuya' AND raw_dps IS NOT NULL
                ORDER BY timestamp ASC, id ASC
                """
            ).fetchall()
            prev_a = None
            prev_b = None
            prev_tot = None
            for row in tuya_rows:
                try:
                    dps = json.loads(row["raw_dps"])
                except Exception:
                    continue
                if "106" not in dps or ("108" not in dps and "109" not in dps):
                    continue
                v = round(float(dps["112"]) * 0.1, 2) if "112" in dps else None
                pa = round(abs(float(dps["101"])) * 0.1, 2) if "101" in dps else 0.0
                ca = round(abs(float(dps["113"])) * 0.001, 3) if "113" in dps else 0.0
                ta = round((float(dps.get("106", 0)) + float(dps.get("107", 0))) * 0.01, 4)

                pb = round(abs(float(dps["105"])) * 0.1, 2) if "105" in dps else 0.0
                cb = round(abs(float(dps["114"])) * 0.001, 3) if "114" in dps else 0.0
                tb = round((float(dps.get("108", 0)) + float(dps.get("109", 0))) * 0.01, 4)

                p_tot = round(pa + pb, 2)
                c_tot = round(ca + cb, 3)
                t_tot = round(ta + tb, 4)

                da = 0.0
                if prev_a is not None:
                    da = round(ta - prev_a, 4) if ta >= prev_a else round(ta, 4)
                db = 0.0
                if prev_b is not None:
                    db = round(tb - prev_b, 4) if tb >= prev_b else round(tb, 4)
                dtot = 0.0
                if prev_tot is not None:
                    dtot = round(t_tot - prev_tot, 4) if t_tot >= prev_tot else round(t_tot, 4)

                prev_a, prev_b, prev_tot = ta, tb, t_tot

                conn.execute(
                    """
                    UPDATE readings
                    SET voltage_v = COALESCE(?, voltage_v),
                        current_a = ?, power_w = ?, total_kwh = ?, kwh_used = ?,
                        power_a_w = ?, current_a_a = ?, total_kwh_a = ?, kwh_used_a = ?,
                        power_b_w = ?, current_b_a = ?, total_kwh_b = ?, kwh_used_b = ?
                    WHERE id = ?
                    """,
                    (
                        v,
                        c_tot, p_tot, t_tot, max(0.0, dtot),
                        pa, ca, ta, max(0.0, da),
                        pb, cb, tb, max(0.0, db),
                        row["id"],
                    ),
                )
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('migration_pj1103b_bidir_v1', 'true')"
            )

        # Seed default settings if missing
        for key, default_val in DEFAULT_SETTINGS.items():
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?)",
                    (key, json.dumps(default_val)),
                )


def get_settings() -> Dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    stored: Dict[str, Any] = {}
    for row in rows:
        try:
            stored[row["key"]] = json.loads(row["value"])
        except json.JSONDecodeError:
            stored[row["key"]] = row["value"]
    return deep_merge(DEFAULT_SETTINGS, stored)


def update_settings(section: str, data: Dict[str, Any]) -> Dict[str, Any]:
    if section not in DEFAULT_SETTINGS:
        raise ValueError(f"Unknown settings section: {section}")
    current = get_settings()
    merged = deep_merge(current[section], data)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (section, json.dumps(merged)),
        )
    return merged


def get_latest_reading(source: Optional[str] = None) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        if source:
            row = conn.execute(
                "SELECT * FROM readings WHERE source = ? ORDER BY timestamp DESC, id DESC LIMIT 1",
                (source,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM readings ORDER BY timestamp DESC, id DESC LIMIT 1"
            ).fetchone()
    return dict(row) if row else None


def insert_reading(
    timestamp: str,
    voltage_v: Optional[float],
    current_a: Optional[float],
    power_w: Optional[float],
    total_kwh: Optional[float],
    kwh_used: float,
    source: str = "tuya",
    raw_dps: Optional[Dict[str, Any]] = None,
    power_a_w: Optional[float] = None,
    current_a_a: Optional[float] = None,
    total_kwh_a: Optional[float] = None,
    kwh_used_a: float = 0.0,
    power_b_w: Optional[float] = None,
    current_b_a: Optional[float] = None,
    total_kwh_b: Optional[float] = None,
    kwh_used_b: float = 0.0,
) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO readings (
                timestamp, voltage_v, current_a, power_w, total_kwh, kwh_used,
                power_a_w, current_a_a, total_kwh_a, kwh_used_a,
                power_b_w, current_b_a, total_kwh_b, kwh_used_b,
                source, raw_dps
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                timestamp,
                voltage_v,
                current_a,
                power_w,
                total_kwh,
                max(0.0, float(kwh_used)),
                power_a_w,
                current_a_a,
                total_kwh_a,
                max(0.0, float(kwh_used_a)),
                power_b_w,
                current_b_a,
                total_kwh_b,
                max(0.0, float(kwh_used_b)),
                source,
                json.dumps(raw_dps) if raw_dps is not None else None,
            ),
        )
        return int(cur.lastrowid)


def get_readings_in_range(start_iso: str, end_iso: str) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, timestamp, voltage_v, current_a, power_w, total_kwh, kwh_used,
                   power_a_w, current_a_a, total_kwh_a, kwh_used_a,
                   power_b_w, current_b_a, total_kwh_b, kwh_used_b,
                   source
            FROM readings
            WHERE timestamp >= ? AND timestamp < ?
            ORDER BY timestamp ASC, id ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
    return [dict(r) for r in rows]


def log_sync(timestamp: str, status: str, message: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sync_logs (timestamp, status, message) VALUES (?, ?, ?)",
            (timestamp, status, message),
        )
        # Keep only the latest 200 log entries
        conn.execute(
            """
            DELETE FROM sync_logs
            WHERE id NOT IN (SELECT id FROM sync_logs ORDER BY id DESC LIMIT 200)
            """
        )


def get_recent_sync_logs(limit: int = 20) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM sync_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def clear_readings_by_source(source: str) -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM readings WHERE source = ?", (source,))
        return cur.rowcount


def create_backup_snapshot(dest_path: Path) -> None:
    """Create a WAL-safe, consistent SQLite backup snapshot at dest_path."""
    with get_conn() as src_conn:
        dst_conn = sqlite3.connect(dest_path)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
