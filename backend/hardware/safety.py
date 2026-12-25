"""RF Safety and Capability Validation Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from backend.hardware.base import DeviceCapabilities, RadioConfig, StreamDirection


# Protected frequency bands (Hz) where unshielded / unauthorized transmission is blocked
PROTECTED_BANDS_HZ: List[Tuple[float, float, str]] = [
    (108.0e6, 137.0e6, "Aeronautical Navigation / Airband"),
    (156.0e6, 162.05e6, "Maritime VHF Distress & Calling"),
    (243.0e6, 243.1e6, "Military Emergency Distress"),
    (406.0e6, 406.1e6, "COSPAS-SARSAT Emergency Beacon"),
    (698.0e6, 806.0e6, "Cellular 700 MHz Band"),
    (824.0e6, 865.0e6, "Cellular 850 MHz Band (Lower)"),
    (868.0e6, 894.0e6, "Cellular 850 MHz Band (Upper)"),
    (1559.0e6, 1610.0e6, "GNSS / GPS L1 Protected Band"),
    (1850.0e6, 1990.0e6, "Cellular PCS 1900 MHz Band"),
]


@dataclass
class SafetyVerificationState:
    cabled_attenuated_confirmed: bool = False
    attenuation_db: float = 30.0
    tx_max_power_dbm: float = 10.0
    rx_max_input_dbm: float = -15.0
    authorized_frequency_confirmed: bool = False
    armed: bool = False

    def required_min_attenuation_db(self) -> float:
        """Compute minimum required attenuation to protect RX LNA + Ettus 30 dB floor."""
        power_delta = self.tx_max_power_dbm - self.rx_max_input_dbm
        return max(30.0, power_delta + 5.0)  # 5 dB safety margin

    def is_rf_path_safe(self) -> Tuple[bool, str]:
        req = self.required_min_attenuation_db()
        if not self.cabled_attenuated_confirmed:
            return False, "Cabled/attenuated RF test setup has not been confirmed by user."
        if self.attenuation_db < req:
            return (
                False,
                f"Configured attenuation ({self.attenuation_db:.1f} dB) is below required minimum "
                f"({req:.1f} dB for TX {self.tx_max_power_dbm:.1f} dBm -> RX max {self.rx_max_input_dbm:.1f} dBm).",
            )
        if not self.authorized_frequency_confirmed:
            return False, "User has not confirmed authorized laboratory frequency operation."
        return True, f"RF path verified ({self.attenuation_db:.1f} dB >= {req:.1f} dB required)."


@dataclass
class ValidationCheckResult:
    valid: bool
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def check_frequency_protection(freq_hz: float, cabled_confirmed: bool) -> Tuple[bool, Optional[str]]:
    for low, high, label in PROTECTED_BANDS_HZ:
        if low <= freq_hz <= high:
            if not cabled_confirmed:
                return False, f"Frequency {freq_hz / 1e6:.3f} MHz falls in protected band ({label}) and cabled/shielded setup is not verified."
            return True, f"Warning: {freq_hz / 1e6:.3f} MHz is inside {label}; permitted ONLY in verified closed cabled/shielded test setup."
    return True, None


def validate_device_config(
    caps: DeviceCapabilities,
    direction: StreamDirection,
    config: RadioConfig,
    cabled_confirmed: bool = False,
) -> ValidationCheckResult:
    errors: List[str] = []
    warnings: List[str] = []

    if direction == StreamDirection.TX and not caps.tx_supported:
        errors.append("Selected device is RX-only and does not support transmission.")
    if direction == StreamDirection.RX and not caps.rx_supported:
        errors.append("Selected device does not support reception.")

    if not caps.freq_range_hz.contains(config.center_freq_hz):
        errors.append(
            f"Frequency {config.center_freq_hz / 1e6:.3f} MHz is outside supported hardware range "
            f"[{caps.freq_range_hz.min_val / 1e6:.3f}, {caps.freq_range_hz.max_val / 1e6:.3f}] MHz."
        )

    ok_band, band_msg = check_frequency_protection(config.center_freq_hz, cabled_confirmed)
    if not ok_band and band_msg:
        errors.append(band_msg)
    elif band_msg:
        warnings.append(band_msg)

    if not caps.sample_rate_range_hz.contains(config.sample_rate_hz):
        errors.append(
            f"Sample rate {config.sample_rate_hz / 1e6:.3f} MSps is outside supported range "
            f"[{caps.sample_rate_range_hz.min_val / 1e6:.3f}, {caps.sample_rate_range_hz.max_val / 1e6:.3f}] MSps."
        )
    elif config.sample_rate_hz > caps.max_usb_rate_hz:
        warnings.append(
            f"Sample rate {config.sample_rate_hz / 1e6:.2f} MSps exceeds conservative USB sustainable limit "
            f"({caps.max_usb_rate_hz / 1e6:.2f} MSps); underruns/overflows may occur."
        )

    if not caps.bandwidth_range_hz.contains(config.bandwidth_hz):
        warnings.append(
            f"Requested analog bandwidth {config.bandwidth_hz / 1e3:.1f} kHz is outside hardware filter range "
            f"[{caps.bandwidth_range_hz.min_val / 1e3:.1f}, {caps.bandwidth_range_hz.max_val / 1e3:.1f}] kHz; driver will clamp."
        )

    gain_range = caps.tx_gain_range_db if direction == StreamDirection.TX else caps.rx_gain_range_db
    if gain_range and not gain_range.contains(config.gain_db):
        errors.append(
            f"{direction.value.upper()} gain {config.gain_db:.1f} dB exceeds hardware range "
            f"[{gain_range.min_val:.1f}, {gain_range.max_val:.1f}] dB."
        )

    return ValidationCheckResult(valid=len(errors) == 0, warnings=warnings, errors=errors)
