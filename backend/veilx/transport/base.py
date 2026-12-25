"""RadioTransport abstraction separating VEIL-X application/security from physical waveforms."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from backend.veilx.config import ExecutionMode, RADIO_MODE_LABELS


@dataclass
class ReceivedTransportFrame:
    payload: bytes
    provenance: str                 # SIMULATED | MEASURED
    radio_mode: ExecutionMode
    radio_mode_label: str
    device_serial: str
    tx_timestamp_ms: Optional[int]
    rx_timestamp_ms: int
    snr_db: Optional[float] = None
    cfo_hz: Optional[float] = None
    sync_corr: Optional[float] = None
    crc_ok: bool = True
    extra: Dict[str, Any] = field(default_factory=dict)


class RadioTransport(ABC):
    """Abstract radio transport interface used by VEIL-X application & security layers."""

    mode: ExecutionMode = ExecutionMode.SIMULATION_ONLY

    @property
    def mode_label(self) -> str:
        return RADIO_MODE_LABELS[self.mode]

    @abstractmethod
    def send_frame(self, payload: bytes, msg_type: int = 1, repeats: int = 1) -> int:
        """Transmit a framed VEIL-X payload; returns sequence ID."""

    @abstractmethod
    def poll_received(self, max_items: int = 16) -> List[ReceivedTransportFrame]:
        """Non-blocking fetch of decoded frames from the transport."""

    @abstractmethod
    def get_metrics(self) -> Dict[str, Any]:
        """Return transport-level RF/link metrics with explicit provenance."""

    @abstractmethod
    def close(self) -> None:
        """Safely stop streams and release hardware handles."""
