"""Base modem interface and common bit/byte utilities."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import numpy as np

from backend.packet.protocol import Packet


def bytes_to_bits(data: bytes) -> np.ndarray:
    """Convert bytes to MSB-first bit array (0/1 uint8)."""
    arr = np.frombuffer(data, dtype=np.uint8)
    return np.unpackbits(arr, bitorder="big")


def bits_to_bytes(bits: np.ndarray) -> bytes:
    """Convert MSB-first bit array (0/1) to bytes (truncates trailing partial byte)."""
    n_bytes = len(bits) // 8
    if n_bytes == 0:
        return b""
    packed = np.packbits(bits[: n_bytes * 8].astype(np.uint8), bitorder="big")
    return packed.tobytes()


@dataclass
class ModemConfig:
    modulation: str = "GFSK"
    samples_per_symbol: int = 8
    sample_rate_hz: float = 1_000_000.0
    bt: float = 0.5
    modulation_index: float = 0.5
    rolloff: float = 0.35
    amplitude: float = 0.7

    @property
    def symbol_rate_hz(self) -> float:
        return self.sample_rate_hz / float(self.samples_per_symbol)


@dataclass
class DemodResult:
    packets: List[Packet] = field(default_factory=list)
    sync_detections: int = 0
    crc_failures: int = 0
    decode_errors: List[str] = field(default_factory=list)
    cfo_hz_est: Optional[float] = None
    constellation_points: List[Dict[str, float]] = field(default_factory=list)
    consumed_samples: int = 0


class BaseModem(ABC):
    name: str = "BASE"

    def __init__(self, config: ModemConfig):
        self.config = config

    @abstractmethod
    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        """Modulate a complete framed packet (starting with PREAMBLE+SYNC_WORD) into complex64 IQ."""

    @abstractmethod
    def demodulate(self, iq: np.ndarray) -> DemodResult:
        """Demodulate complex64 IQ samples and extract all valid/invalid packets."""
