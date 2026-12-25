"""Genuine LTE-V2X Release 14 PC5 Mode 4 Transport Gate (HHI Sidelink / srsLTE).

Strictly probes for an actual 3GPP LTE-V2X stack (Linux + TUN + sidelink/srsLTE binary)
and refuses to run or fake PC5 frames when the genuine stack is unavailable.
"""

from __future__ import annotations

import os
import platform
import shutil
from typing import Any, Dict, List

from backend.veilx.config import ExecutionMode
from backend.veilx.transport.base import RadioTransport, ReceivedTransportFrame


def probe_hhi_sidelink_stack() -> Dict[str, Any]:
    """Probe host OS, TUN interface, and HHI Sidelink (srsLTE-derived) availability."""
    os_name = platform.system()
    if os_name == "Windows":
        return {
            "available": False,
            "stack_name": "UNAVAILABLE ON WINDOWS",
            "reason": (
                "HHI Sidelink (https://github.com/Paul-Geppert/sidelink, srsLTE-derived) requires Linux "
                "(Ubuntu/Debian + /dev/net/tun + POSIX real-time scheduling + UHD C++). "
                "Cannot execute on Windows 11."
            ),
            "tun_present": False,
            "binary_path": None,
        }

    tun_ok = os.path.exists("/dev/net/tun")
    bin_path = shutil.which("sidelink") or shutil.which("srsue_pc5") or shutil.which("srslte_pc5")
    if not bin_path:
        return {
            "available": False,
            "stack_name": "HHI SIDELINK NOT INSTALLED",
            "reason": (
                "Genuine LTE-V2X Rel-14 PC5 binary (HHI Sidelink / srsLTE) not found in PATH. "
                "Note: HHI Sidelink targets B210/X300/N310 at 15.36-23.04 MSps and requires >=4 GB RAM; "
                "USRP-2900 (B200) on 2 GB RAM UNO Q is unverified/resource-constrained. "
                "Use VEILX_SECURE_RAW_SDR for the physical SDR-to-SDR demonstrator."
            ),
            "tun_present": tun_ok,
            "binary_path": None,
        }

    if not tun_ok:
        return {
            "available": False,
            "stack_name": "HHI SIDELINK (NO TUN)",
            "reason": "Linux /dev/net/tun device is missing; cannot attach PC5 IP/WSMP TUN interface.",
            "tun_present": False,
            "binary_path": bin_path,
        }

    return {
        "available": True,
        "stack_name": "HHI Sidelink (srsLTE LTE-V2X Rel-14)",
        "reason": "Stack binary and /dev/net/tun detected; requires explicit Mode 4 resource-pool config & RF gate.",
        "tun_present": True,
        "binary_path": bin_path,
    }


class LtePc5Transport(RadioTransport):
    """Genuine LTE-V2X Rel-14 PC5 Mode 4 transport (unavailable unless real stack is installed)."""

    mode = ExecutionMode.LTE_V2X_PC5_MODE4

    def __init__(self) -> None:
        self.probe = probe_hhi_sidelink_stack()
        if not self.probe["available"]:
            raise RuntimeError(self.probe["reason"])

    def send_frame(self, payload: bytes, msg_type: int = 1, repeats: int = 1) -> int:
        raise NotImplementedError("Genuine HHI Sidelink TUN TX requires active sidelink daemon session.")

    def poll_received(self, max_items: int = 16) -> List[ReceivedTransportFrame]:
        return []

    def get_metrics(self) -> Dict[str, Any]:
        return {
            "mode": self.mode.value,
            "mode_label": self.mode_label,
            "available": self.probe["available"],
            "stack_name": self.probe["stack_name"],
            "reason": self.probe["reason"],
        }

    def close(self) -> None:
        return
