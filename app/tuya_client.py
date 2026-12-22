import base64
import ipaddress
from typing import Any, Dict, Optional, Tuple

try:
    import tinytuya
except ImportError:
    tinytuya = None


def _validate_lan_ipv4(ip: str) -> str:
    """Allow only private LAN IPv4 addresses to prevent SSRF / external probing."""
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError as exc:
        raise RuntimeError(f"IP Address ไม่ถูกต้อง: {ip}") from exc
    if not addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast:
        raise RuntimeError(
            f"อนุญาตเฉพาะ Private LAN IPv4 (เช่น 192.168.x.x, 10.x.x.x) เท่านั้น: {ip}"
        )
    return str(addr)


def _decode_phase_a_base64(b64_val: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Decode Tuya DIN-rail meter DP 6 (phase_a) 8-byte base64 payload:
      bytes 0..1: Voltage (uint16 big-endian) * 0.1 V
      bytes 2..4: Current (uint24 big-endian) * 0.001 A
      bytes 5..7: Power   (uint24 big-endian) * 1 W
    """
    try:
        raw = base64.b64decode(b64_val)
        if len(raw) < 8:
            return None, None, None
        voltage = int.from_bytes(raw[0:2], "big") * 0.1
        current = int.from_bytes(raw[2:5], "big") * 0.001
        power = float(int.from_bytes(raw[5:8], "big"))
        return round(voltage, 2), round(current, 3), round(power, 2)
    except Exception:
        return None, None, None


def _to_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def parse_tuya_dps(dps: Dict[str, Any], tuya_cfg: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """Parse raw Tuya DPS dict into standardized voltage_v, current_a, power_w, total_kwh."""
    preset = tuya_cfg.get("dps_preset", "auto")
    dps_map = tuya_cfg.get("dps_map", {})

    voltage_v: Optional[float] = None
    current_a: Optional[float] = None
    power_w: Optional[float] = None
    total_kwh: Optional[float] = None
    power_a_w: Optional[float] = None
    current_a_a: Optional[float] = None
    total_kwh_a: Optional[float] = None
    power_b_w: Optional[float] = None
    current_b_a: Optional[float] = None
    total_kwh_b: Optional[float] = None

    # Always extract dual-channel metrics when PJ1103B DPs are present.
    # Use abs() for power and sum Forward + Reverse energy so reversed CT clamps
    # (e.g. DP 104 == "REVERSE") are always counted accurately without flipping hardware.
    is_pj1103b = "106" in dps and ("108" in dps or "109" in dps)
    if "101" in dps and _to_float(dps.get("101")) is not None:
        power_a_w = round(abs(_to_float(dps["101"])) * 0.1, 2)
    if "113" in dps and _to_float(dps.get("113")) is not None:
        current_a_a = round(abs(_to_float(dps["113"])) * 0.001, 3)
    if "106" in dps and _to_float(dps.get("106")) is not None:
        fwd_a = _to_float(dps["106"]) or 0.0
        rev_a = _to_float(dps.get("107")) or 0.0
        total_kwh_a = round((fwd_a + rev_a) * 0.01, 4)
    if "105" in dps and _to_float(dps.get("105")) is not None:
        power_b_w = round(abs(_to_float(dps["105"])) * 0.1, 2)
    if "114" in dps and _to_float(dps.get("114")) is not None:
        current_b_a = round(abs(_to_float(dps["114"])) * 0.001, 3)
    if "108" in dps or "109" in dps:
        fwd_b = _to_float(dps.get("108")) or 0.0
        rev_b = _to_float(dps.get("109")) or 0.0
        total_kwh_b = round((fwd_b + rev_b) * 0.01, 4)

    if preset == "auto":
        # Case 0: Tuya PJ1103B Dual-Channel Energy Meter (bidirectional-safe)
        if is_pj1103b and "112" in dps:
            v = _to_float(dps.get("112"))
            if v is not None:
                voltage_v = round(v * 0.1, 2)
            if current_a_a is not None or current_b_a is not None:
                current_a = round((current_a_a or 0.0) + (current_b_a or 0.0), 3)
            if power_a_w is not None or power_b_w is not None:
                power_w = round((power_a_w or 0.0) + (power_b_w or 0.0), 2)
            if total_kwh_a is not None or total_kwh_b is not None:
                total_kwh = round((total_kwh_a or 0.0) + (total_kwh_b or 0.0), 4)

        # Case 1: Tuya DIN-rail meter with DP 6 (base64 phase_a) and DP 1 (total_forward_energy * 0.01)
        if voltage_v is None and "6" in dps and isinstance(dps["6"], str):
            v, c, p = _decode_phase_a_base64(dps["6"])
            voltage_v, current_a, power_w = v, c, p
            if "1" in dps and _to_float(dps["1"]) is not None:
                total_kwh = round(_to_float(dps["1"]) * 0.01, 4)

        # Case 2: Standard Tuya Smart Meter / Plug (DP 17/18/19/20)
        if voltage_v is None and "20" in dps:
            val = _to_float(dps["20"])
            if val is not None:
                voltage_v = round(val * 0.1, 2)
        if current_a is None and "18" in dps:
            val = _to_float(dps["18"])
            if val is not None:
                current_a = round(val * 0.001, 3)
        if power_w is None and "19" in dps:
            val = _to_float(dps["19"])
            if val is not None:
                power_w = round(val * 0.1, 2)
        if total_kwh is None and "17" in dps:
            val = _to_float(dps["17"])
            if val is not None:
                total_kwh = round(val * 0.01, 4)
        # Fallback for DIN-rail meters using DP 101/102/103 or DP 1
        if total_kwh is None and "1" in dps and isinstance(dps["1"], (int, float)):
            total_kwh = round(float(dps["1"]) * 0.01, 4)
    else:
        # Custom mapping
        def read_mapped(dp_key: str, scale_key: str, digits: int = 3) -> Optional[float]:
            dp_id = str(dps_map.get(dp_key, "")).strip()
            if not dp_id or dp_id not in dps:
                return None
            val = _to_float(dps[dp_id])
            if val is None:
                return None
            scale = float(dps_map.get(scale_key, 1.0))
            return round(val * scale, digits)

        total_kwh = read_mapped("total_kwh_dp", "total_kwh_scale", 4)
        current_a = read_mapped("current_dp", "current_scale", 3)
        power_w = read_mapped("power_dp", "power_scale", 2)
        voltage_v = read_mapped("voltage_dp", "voltage_scale", 2)

        # If custom mode was set to PJ1103B's DP 130/115, still use bidirectional A+B totals
        if is_pj1103b and str(dps_map.get("total_kwh_dp", "")).strip() == "130":
            total_kwh = round((total_kwh_a or 0.0) + (total_kwh_b or 0.0), 4)
        if is_pj1103b and str(dps_map.get("power_dp", "")).strip() == "115":
            power_w = round((power_a_w or 0.0) + (power_b_w or 0.0), 2)
        if is_pj1103b and str(dps_map.get("current_dp", "")).strip() == "113":
            current_a = round((current_a_a or 0.0) + (current_b_a or 0.0), 3)

    # For single-channel meters without separate A/B DPs, mirror total into Channel A
    if power_a_w is None and power_b_w is None and power_w is not None:
        power_a_w = power_w
    if current_a_a is None and current_b_a is None and current_a is not None:
        current_a_a = current_a
    if total_kwh_a is None and total_kwh_b is None and total_kwh is not None:
        total_kwh_a = total_kwh

    return {
        "voltage_v": voltage_v,
        "current_a": current_a,
        "power_w": power_w,
        "total_kwh": total_kwh,
        "power_a_w": power_a_w,
        "current_a_a": current_a_a,
        "total_kwh_a": total_kwh_a,
        "power_b_w": power_b_w,
        "current_b_a": current_b_a,
        "total_kwh_b": total_kwh_b,
    }


def fetch_tuya_meter(tuya_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Connect to the Tuya Watt Meter over local LAN and return parsed metrics + raw DPS.
    Raises RuntimeError on configuration or connection errors.
    """
    if tinytuya is None:
        raise RuntimeError("tinytuya library is not installed. Run: pip install tinytuya")

    ip = (tuya_cfg.get("ip") or "").strip()
    device_id = (tuya_cfg.get("device_id") or "").strip()
    local_key = (tuya_cfg.get("local_key") or "").strip()
    version = float(tuya_cfg.get("version") or 3.3)

    if not ip:
        raise RuntimeError("ยังไม่ได้ตั้งค่า IP Address ของ Tuya Meter")
    ip = _validate_lan_ipv4(ip)
    if not device_id or not local_key:
        raise RuntimeError("ยังไม่ได้ใส่ Device ID หรือ Local Key ในหน้าตั้งค่า")

    device = tinytuya.OutletDevice(
        dev_id=device_id,
        address=ip,
        local_key=local_key,
        version=version,
    )
    device.set_socketTimeout(5)
    device.set_socketRetryLimit(2)
    device.set_socketPersistent(False)

    data = device.status()
    if not isinstance(data, dict):
        raise RuntimeError(f"ไม่สามารถอ่านข้อมูลจากมิเตอร์ได้: {data}")
    if "Error" in data:
        raise RuntimeError(f"Tuya Error: {data.get('Error')} (Err {data.get('Err')})")

    dps = data.get("dps") or {}
    parsed = parse_tuya_dps(dps, tuya_cfg)
    return {
        "parsed": parsed,
        "raw_dps": dps,
    }
