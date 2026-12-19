import math
import random
from datetime import datetime, timedelta
from typing import Dict

from app.database import clear_readings_by_source, get_conn


def generate_demo_readings(days: int = 365) -> Dict[str, int]:
    """
    Generate realistic hourly home electricity readings for the past `days` days
    (tagged with source='demo' so they can be cleanly removed later).
    """
    clear_readings_by_source("demo")

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(days=days)
    rng = random.Random(42)

    rows = []
    cumulative_kwh_a = 800.0
    cumulative_kwh_b = 400.0
    cur = start
    while cur <= now:
        hour = cur.hour
        month = cur.month
        is_weekend = cur.weekday() >= 5

        # Seasonal factor (Thai summer Mar-May uses more AC)
        if month in (3, 4, 5):
            season = 1.30
        elif month in (11, 12, 1):
            season = 0.85
        else:
            season = 1.05

        # Diurnal home load curve (kWh per hour)
        if 0 <= hour < 6:
            base = 0.45  # nighttime AC + fridge
        elif 6 <= hour < 9:
            base = 0.65  # morning routine
        elif 9 <= hour < 17:
            base = 0.85 if is_weekend else 0.38  # daytime
        elif 17 <= hour < 22:
            base = 1.45  # evening peak (cooking, TV, AC)
        else:
            base = 0.95  # bedtime AC

        noise = rng.uniform(0.82, 1.22)
        kwh_used = round(base * season * noise, 3)
        split_ratio = rng.uniform(0.55, 0.72)
        kwh_used_a = round(kwh_used * split_ratio, 3)
        kwh_used_b = round(max(0.0, kwh_used - kwh_used_a), 3)

        cumulative_kwh_a = round(cumulative_kwh_a + kwh_used_a, 3)
        cumulative_kwh_b = round(cumulative_kwh_b + kwh_used_b, 3)
        cumulative_kwh = round(cumulative_kwh_a + cumulative_kwh_b, 3)

        voltage_v = round(228.0 + math.sin(hour / 3.0) * 2.5 + rng.uniform(-1.5, 1.5), 1)
        power_a_w = round(kwh_used_a * 1000.0, 1)
        power_b_w = round(kwh_used_b * 1000.0, 1)
        power_w = round(power_a_w + power_b_w, 1)
        current_a_a = round(power_a_w / voltage_v, 2)
        current_b_a = round(power_b_w / voltage_v, 2)
        current_a = round(current_a_a + current_b_a, 2)

        rows.append(
            (
                cur.isoformat(timespec="seconds"),
                voltage_v,
                current_a,
                power_w,
                cumulative_kwh,
                kwh_used,
                power_a_w,
                current_a_a,
                cumulative_kwh_a,
                kwh_used_a,
                power_b_w,
                current_b_a,
                cumulative_kwh_b,
                kwh_used_b,
                "demo",
                None,
            )
        )
        cur += timedelta(hours=1)

    with get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO readings (
                timestamp, voltage_v, current_a, power_w, total_kwh, kwh_used,
                power_a_w, current_a_a, total_kwh_a, kwh_used_a,
                power_b_w, current_b_a, total_kwh_b, kwh_used_b,
                source, raw_dps
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )

    return {"inserted": len(rows), "days": days}
