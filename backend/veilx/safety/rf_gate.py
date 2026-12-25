"""RF Safety and Regulatory Gate for VEIL-X SDR Transmission.

Enforces:
  - No automatic RF transmission on startup (defaults to SIMULATION_ONLY / RX_ONLY).
  - Explicit operator arming with radio serial, frequency, TX gain, test mode, and attenuation.
  - Explicit notice that USRP-2900 is NOT a type-approved C-V2X OBU under DoT G.S.R. 466(E).
  - Immediate software TX disarm.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple


@dataclass
class RFSafetyGateState:
    armed: bool = False
    tx_active: bool = False
    radio_serial: str = "UNASSIGNED"
    freq_hz: float = 866.0e6
    tx_gain_db: float = 0.0
    test_mode: str = "CABLED_ATTENUATED"  # CABLED_ATTENUATED | AUTHORISED_OTA_LAB
    attenuation_db: float = 30.0
    authorised_confirmed: bool = False
    regulatory_notice: str = (
        "USRP-2900 is a general-purpose SDR, NOT a type-approved C-V2X OBU under DoT G.S.R. 466(E) "
        "(5875-5905 MHz). Use >=30 dB conducted attenuation or an authorised shielded/lab environment."
    )

    def arm(
        self,
        radio_serial: str,
        freq_hz: float,
        tx_gain_db: float,
        test_mode: str,
        attenuation_db: float,
        authorised_confirmed: bool,
    ) -> Tuple[bool, str]:
        if not radio_serial or radio_serial == "UNASSIGNED":
            return False, "Radio serial must be selected before arming RF TX."
        if test_mode not in ("CABLED_ATTENUATED", "AUTHORISED_OTA_LAB"):
            return False, "test_mode must be CABLED_ATTENUATED or AUTHORISED_OTA_LAB."
        if test_mode == "CABLED_ATTENUATED" and attenuation_db < 30.0:
            return False, f"Conducted test requires >=30.0 dB attenuation (got {attenuation_db:.1f} dB)."
        if not authorised_confirmed:
            return False, "Operator must confirm authorised lab/conducted test environment before arming TX."
        if tx_gain_db < 0.0 or tx_gain_db > 75.0:
            return False, f"TX gain {tx_gain_db} dB out of safe range [0, 75] dB."

        self.radio_serial = radio_serial
        self.freq_hz = freq_hz
        self.tx_gain_db = tx_gain_db
        self.test_mode = test_mode
        self.attenuation_db = attenuation_db
        self.authorised_confirmed = True
        self.armed = True
        return True, f"RF TX armed for {radio_serial} @ {freq_hz / 1e6:.3f} MHz ({test_mode})."

    def disarm(self) -> None:
        self.armed = False
        self.tx_active = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "armed": self.armed,
            "tx_active": self.tx_active,
            "radio_serial": self.radio_serial,
            "freq_mhz": round(self.freq_hz / 1e6, 3),
            "tx_gain_db": self.tx_gain_db,
            "test_mode": self.test_mode,
            "attenuation_db": self.attenuation_db,
            "authorised_confirmed": self.authorised_confirmed,
            "regulatory_notice": self.regulatory_notice,
        }
