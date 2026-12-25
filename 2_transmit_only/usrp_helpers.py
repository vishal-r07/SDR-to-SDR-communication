import time
import uhd


def discover_usrp_serials(retries: int = 5, delay_s: float = 0.5) -> list[str]:
    """Return sorted unique serials of attached B200/NI USRP-2900 units."""
    for _ in range(retries):
        devs = uhd.find("type=b200")
        serials = []
        for d in devs:
            s = str(d.get("serial", "")).strip()
            if s and s not in serials:
                serials.append(s)
        if serials:
            return serials
        time.sleep(delay_s)
    return []


def open_usrp(serial: str = "auto", retries: int = 10, delay_s: float = 0.6):
    """Open a B200/NI USRP-2900 (by serial or 'auto' for single-unit hosts) with retry."""
    addr = "type=b200" if (not serial or serial.lower() == "auto") else f"type=b200,serial={serial}"
    last_err = None
    for _ in range(retries):
        try:
            return uhd.usrp.MultiUSRP(addr)
        except RuntimeError as exc:
            last_err = exc
            time.sleep(delay_s)
    raise last_err
