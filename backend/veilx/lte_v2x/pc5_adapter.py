"""Honest LTE-V2X PC5 Mode 4 stack adapter and 11-point acceptance gate.

Strictly distinguishes SIMULATION_ONLY, RAW_SDR_DIAGNOSTIC, VEILX_SECURE_RAW_SDR,
LTE_V2X_PC5_MODE4, and V2N_CLOUD. Never labels custom DBPSK or simulation as LTE-V2X PC5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

from backend.veilx.config import ExecutionMode, RADIO_MODE_LABELS, normalize_radio_mode
from backend.veilx.transport.lte_pc5_transport import probe_hhi_sidelink_stack


@dataclass
class PC5PipelineStatus:
    mode: ExecutionMode = ExecutionMode.SIMULATION_ONLY
    sdr_detected: bool = False
    rf_frontend_configured: bool = False
    synchronization_acquired: bool = False
    pscch_decoded: bool = False
    sci_decoded: bool = False
    pssch_tb_decoded: bool = False
    app_packet_decoded: bool = False
    cam_denm_decoded: bool = False
    security_verified: bool = False
    real_pc5_message_received: bool = False
    stack_name: str = "UNAVAILABLE"
    unavailability_reason: Optional[str] = None
    clock_source: str = "INTERNAL"
    time_source: str = "INTERNAL"

    def evaluate(self) -> None:
        self.real_pc5_message_received = (
            self.mode == ExecutionMode.LTE_V2X_PC5_MODE4
            and self.sdr_detected
            and self.rf_frontend_configured
            and self.synchronization_acquired
            and self.pscch_decoded
            and self.sci_decoded
            and self.pssch_tb_decoded
            and self.app_packet_decoded
            and self.cam_denm_decoded
            and self.security_verified
        )

    def to_dict(self) -> Dict[str, Any]:
        self.evaluate()
        return {
            "mode": self.mode.value,
            "mode_label": RADIO_MODE_LABELS.get(self.mode, self.mode.value),
            "sdr_detected": self.sdr_detected,
            "rf_frontend_configured": self.rf_frontend_configured,
            "synchronization_acquired": self.synchronization_acquired,
            "pscch_decoded": self.pscch_decoded,
            "sci_decoded": self.sci_decoded,
            "pssch_tb_decoded": self.pssch_tb_decoded,
            "app_packet_decoded": self.app_packet_decoded,
            "cam_denm_decoded": self.cam_denm_decoded,
            "security_verified": self.security_verified,
            "real_pc5_message_received": self.real_pc5_message_received,
            "stack_name": self.stack_name,
            "unavailability_reason": self.unavailability_reason,
            "clock_source": self.clock_source,
            "time_source": self.time_source,
        }


class PC5StackAdapter:
    """Checks genuine LTE-V2X PC5 stack availability and manages transport mode."""

    def __init__(self, hw_manager=None):
        self.hw = hw_manager
        self.status = PC5PipelineStatus()
        self.check_pc5_availability()

    def check_pc5_availability(self) -> Dict[str, Any]:
        probe = probe_hhi_sidelink_stack()
        self.status.stack_name = probe["stack_name"]
        self.status.unavailability_reason = None if probe["available"] else probe["reason"]
        return self.status.to_dict()

    def set_mode(self, mode: ExecutionMode | str) -> Dict[str, Any]:
        norm_mode = normalize_radio_mode(mode)
        if norm_mode == ExecutionMode.LTE_V2X_PC5_MODE4:
            probe = probe_hhi_sidelink_stack()
            if not probe["available"]:
                raise RuntimeError(probe["reason"])

        self.status.mode = norm_mode
        if self.hw is not None:
            snap = self.hw.status_snapshot()
            self.status.sdr_detected = len(snap.get("connected", [])) >= 1

        if norm_mode != ExecutionMode.LTE_V2X_PC5_MODE4:
            # Never mark 3GPP PC5 PHY flags true outside verified LTE_V2X_PC5_MODE4
            self.status.synchronization_acquired = False
            self.status.pscch_decoded = False
            self.status.sci_decoded = False
            self.status.pssch_tb_decoded = False
            self.status.real_pc5_message_received = False

        if norm_mode == ExecutionMode.SIMULATION_ONLY:
            self.status.stack_name = "SIMULATION_ONLY"
        elif norm_mode == ExecutionMode.RAW_SDR_DIAGNOSTIC:
            self.status.stack_name = "Raw SDR link (Custom 500 kSps DBPSK)"
        elif norm_mode == ExecutionMode.VEILX_SECURE_RAW_SDR:
            self.status.stack_name = "Secure VEIL-X raw SDR link — custom PHY"
        elif norm_mode == ExecutionMode.V2N_CLOUD:
            self.status.stack_name = "V2N cloud diagnostics"

        return self.status.to_dict()
