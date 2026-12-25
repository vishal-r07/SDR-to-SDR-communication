"""Central VEIL-X configuration, explicit radio modes, and provenance definitions."""

from __future__ import annotations

import warnings
from enum import Enum
from typing import Dict, Optional
from pydantic import BaseModel


class ExecutionMode(str, Enum):
    SIMULATION_ONLY = "SIMULATION_ONLY"
    RAW_SDR_DIAGNOSTIC = "RAW_SDR_DIAGNOSTIC"
    VEILX_SECURE_RAW_SDR = "VEILX_SECURE_RAW_SDR"
    LTE_V2X_PC5_MODE4 = "LTE_V2X_PC5_MODE4"
    V2N_CLOUD = "V2N_CLOUD"
    # Deprecated alias kept only for safe migration; mapped to LTE_V2X_PC5_MODE4
    REAL_PC5 = "REAL_PC5"


RadioMode = ExecutionMode

RADIO_MODE_LABELS: Dict[ExecutionMode, str] = {
    ExecutionMode.SIMULATION_ONLY: "Simulated",
    ExecutionMode.RAW_SDR_DIAGNOSTIC: "Raw SDR link",
    ExecutionMode.VEILX_SECURE_RAW_SDR: "Secure VEIL-X raw SDR link — custom PHY",
    ExecutionMode.LTE_V2X_PC5_MODE4: "LTE-V2X PC5 Mode 4",
    ExecutionMode.V2N_CLOUD: "V2N cloud",
    ExecutionMode.REAL_PC5: "LTE-V2X PC5 Mode 4",
}


def normalize_radio_mode(mode: ExecutionMode | str) -> ExecutionMode:
    """Normalize mode string/enum and emit deprecation warning for legacy REAL_PC5."""
    val = mode.value if isinstance(mode, ExecutionMode) else str(mode).upper()
    if val == "REAL_PC5":
        warnings.warn(
            "ExecutionMode.REAL_PC5 is deprecated; use ExecutionMode.LTE_V2X_PC5_MODE4.",
            DeprecationWarning,
            stacklevel=2,
        )
        return ExecutionMode.LTE_V2X_PC5_MODE4
    return ExecutionMode(val)


class RadioPC5Config(BaseModel):
    mode: ExecutionMode = ExecutionMode.SIMULATION_ONLY
    tx_device_serial: str = "AUTO_DETECT"
    rx_device_serial: str = "AUTO_DETECT"
    technology: str = "CUSTOM_DBPSK_RAW_SDR"
    release: Optional[int] = None
    duplex_mode: str = "HALF_DUPLEX"
    center_frequency_hz: Optional[float] = None
    channel_bandwidth_hz: Optional[float] = None
    sample_rate_hz: Optional[float] = None
    clock_source: str = "INTERNAL"
    time_source: str = "INTERNAL"
    tx_enabled: bool = False
    rx_enabled: bool = False
    sidelink_mode: Optional[int] = None
    resource_pool: str = "UNCONFIGURED"
    synchronization: str = "PILOT_SYNC64_CUSTOM"
    environment: str = "SIMULATION_OR_CONDUCTED"
