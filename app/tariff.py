from datetime import datetime
from typing import Any, Dict, Tuple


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
