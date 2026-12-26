from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Tuple

# Official MEA/PEA reference rates (base THB/kWh, Ft, VAT 7%, monthly service charge)
DEFAULT_COMPARE_RATES = {
    "tier1_limit": 200.0,
    "tier1_rate": 3.0000,
    "tier2_limit": 400.0,
    "tier2_rate": 4.1584,
    "tier3_rate": 4.3583,
    "tou_on_peak_base": 5.7982,
    "tou_off_peak_base": 2.6369,
    "ft_rate": 0.1623,
    "vat_percent": 7.0,
    "service_charge": 24.62,
}


def calculate_progressive_base(kwh: float, rates: Dict[str, float]) -> Tuple[float, Dict[str, float]]:
    """Calculate progressive base energy cost for a single billing month."""
    t1_lim = rates["tier1_limit"]
    t2_lim = rates["tier2_limit"]
    t1_kwh = min(kwh, t1_lim)
    t2_kwh = min(max(0.0, kwh - t1_lim), max(0.0, t2_lim - t1_lim))
    t3_kwh = max(0.0, kwh - t2_lim)
    base_cost = (
        t1_kwh * rates["tier1_rate"]
        + t2_kwh * rates["tier2_rate"]
        + t3_kwh * rates["tier3_rate"]
    )
    return base_cost, {
        "tier1_kwh": round(t1_kwh, 3),
        "tier2_kwh": round(t2_kwh, 3),
        "tier3_kwh": round(t3_kwh, 3),
    }


def compare_normal_vs_tou(
    items: List[Tuple[str, float]],
    tariff_cfg: Dict[str, Any],
    include_service_charge: bool = True,
) -> Dict[str, Any]:
    """
    Compare Thai MEA/PEA Progressive (หม้อธรรมดา) vs TOU (หม้อ TOU)
    for a list of (timestamp_iso, kwh) readings.
    Progressive tiers (1-200, 201-400, 401+) are applied per calendar month.
    """
    rates = dict(DEFAULT_COMPARE_RATES)
    tou_cfg = tariff_cfg.get("tou", {})
    ft_rate = rates["ft_rate"]
    vat_mult = 1.0 + rates["vat_percent"] / 100.0

    monthly_kwh: Dict[str, float] = defaultdict(float)
    on_peak_kwh = 0.0
    off_peak_kwh = 0.0
    total_kwh = 0.0

    for ts, kwh in items:
        if kwh <= 0:
            continue
        dt = datetime.fromisoformat(ts)
        month_key = dt.strftime("%Y-%m")
        monthly_kwh[month_key] += kwh
        total_kwh += kwh
        if is_on_peak(dt, tou_cfg):
            on_peak_kwh += kwh
        else:
            off_peak_kwh += kwh

    months_count = len(monthly_kwh) if include_service_charge else 0
    service_fee = rates["service_charge"] * months_count

    # 1. Normal progressive meter (tiered per month)
    normal_base = 0.0
    tier_totals = {"tier1_kwh": 0.0, "tier2_kwh": 0.0, "tier3_kwh": 0.0}
    for m_kwh in monthly_kwh.values():
        m_base, m_tiers = calculate_progressive_base(m_kwh, rates)
        normal_base += m_base
        for k in tier_totals:
            tier_totals[k] += m_tiers[k]

    normal_ft = total_kwh * ft_rate
    normal_total = (normal_base + normal_ft + service_fee) * vat_mult

    # 2. TOU meter
    tou_base = (
        on_peak_kwh * rates["tou_on_peak_base"]
        + off_peak_kwh * rates["tou_off_peak_base"]
    )
    tou_ft = total_kwh * ft_rate
    tou_total = (tou_base + tou_ft + service_fee) * vat_mult

    diff_thb = normal_total - tou_total  # > 0 means TOU is cheaper
    if total_kwh == 0:
        cheaper = "equal"
        savings_thb = 0.0
        savings_pct = 0.0
    elif diff_thb > 0.005:
        cheaper = "tou"
        savings_thb = diff_thb
        savings_pct = (savings_thb / normal_total * 100.0) if normal_total > 0 else 0.0
    elif diff_thb < -0.005:
        cheaper = "normal"
        savings_thb = -diff_thb
        savings_pct = (savings_thb / tou_total * 100.0) if tou_total > 0 else 0.0
    else:
        cheaper = "equal"
        savings_thb = 0.0
        savings_pct = 0.0

    return {
        "total_kwh": round(total_kwh, 3),
        "months_count": months_count,
        "include_service_charge": include_service_charge,
        "service_charge_thb": round(service_fee * vat_mult, 2),
        "ft_rate": ft_rate,
        "vat_percent": rates["vat_percent"],
        "normal": {
            "total_thb": round(normal_total, 2),
            "avg_rate": round(normal_total / total_kwh, 2) if total_kwh > 0 else 0.0,
            "tier1_kwh": round(tier_totals["tier1_kwh"], 2),
            "tier2_kwh": round(tier_totals["tier2_kwh"], 2),
            "tier3_kwh": round(tier_totals["tier3_kwh"], 2),
        },
        "tou": {
            "total_thb": round(tou_total, 2),
            "avg_rate": round(tou_total / total_kwh, 2) if total_kwh > 0 else 0.0,
            "on_peak_kwh": round(on_peak_kwh, 2),
            "off_peak_kwh": round(off_peak_kwh, 2),
            "on_peak_pct": round((on_peak_kwh / total_kwh) * 100.0, 1) if total_kwh > 0 else 0.0,
            "off_peak_pct": round((off_peak_kwh / total_kwh) * 100.0, 1) if total_kwh > 0 else 0.0,
        },
        "cheaper": cheaper,
        "savings_thb": round(savings_thb, 2),
        "savings_pct": round(savings_pct, 1),
    }


def is_on_peak(dt: datetime, tou_cfg: Dict[str, Any]) -> bool:
    """Return True if timestamp falls in TOU On-Peak period."""
    date_str = dt.strftime("%Y-%m-%d")
    holidays = set(tou_cfg.get("holidays") or [])
    if date_str in holidays:
        return False

    on_peak_days = set(tou_cfg.get("on_peak_days", [0, 1, 2, 3, 4]))
    if dt.weekday() not in on_peak_days:
        return False

    start_h = int(tou_cfg.get("on_peak_start_hour", 9))
    end_h = int(tou_cfg.get("on_peak_end_hour", 22))
    hour = dt.hour

    if start_h <= end_h:
        return start_h <= hour < end_h
    # Overnight window (e.g., 22 -> 9)
    return hour >= start_h or hour < end_h


def get_rate_for_timestamp(dt: datetime, tariff_cfg: Dict[str, Any]) -> Tuple[float, str]:
    """
    Compute effective THB/kWh rate (including Ft and VAT if configured)
    and period label ('flat', 'on_peak', or 'off_peak').
    """
    mode = tariff_cfg.get("mode", "flat")
    ft_rate = float(tariff_cfg.get("ft_rate", 0.0) or 0.0)
    vat_percent = float(tariff_cfg.get("vat_percent", 0.0) or 0.0)

    if mode == "tou":
        tou_cfg = tariff_cfg.get("tou", {})
        if is_on_peak(dt, tou_cfg):
            base_rate = float(tou_cfg.get("on_peak_rate", 5.7982))
            period = "on_peak"
        else:
            base_rate = float(tou_cfg.get("off_peak_rate", 2.6369))
            period = "off_peak"
    else:
        base_rate = float(tariff_cfg.get("flat_rate", 5.0))
        period = "flat"

    effective_rate = (base_rate + ft_rate) * (1.0 + vat_percent / 100.0)
    return effective_rate, period


def calculate_reading_cost(
    timestamp_iso: str, kwh_used: float, tariff_cfg: Dict[str, Any]
) -> Tuple[float, str, float]:
    """Return (cost_thb, period, effective_rate)."""
    dt = datetime.fromisoformat(timestamp_iso)
    rate, period = get_rate_for_timestamp(dt, tariff_cfg)
    cost = float(kwh_used) * rate
    return cost, period, rate
