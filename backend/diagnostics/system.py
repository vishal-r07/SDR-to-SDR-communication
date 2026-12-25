"""System diagnostics (OS, CPU, RAM, USB, drivers) and structured log buffer."""

from __future__ import annotations

import collections
import platform
import subprocess
import threading
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List


class LogBuffer:
    def __init__(self, maxlen: int = 1000):
        self._lock = threading.Lock()
        self._entries: Deque[Dict[str, str]] = collections.deque(maxlen=maxlen)

    def log(self, level: str, category: str, message: str) -> Dict[str, str]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level.upper(),
            "category": category,
            "message": message,
        }
        with self._lock:
            self._entries.append(entry)
        return entry

    def recent(self, limit: int = 200) -> List[Dict[str, str]]:
        with self._lock:
            items = list(self._entries)
        return items[-limit:][::-1]


def get_host_diagnostics() -> Dict[str, Any]:
    """Collect host OS, CPU, Python, and USB controller diagnostics."""
    info: Dict[str, Any] = {
        "os": platform.platform(),
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python_version": platform.python_version(),
        "usb_controllers": [],
    }
    if platform.system() == "Windows":
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "Get-PnpDevice -Class USB -PresentOnly | Select-Object Status,FriendlyName | ConvertTo-Json",
                ],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                import json
                parsed = json.loads(proc.stdout)
                if isinstance(parsed, dict):
                    parsed = [parsed]
                info["usb_controllers"] = parsed
        except Exception:
            pass
    return info
