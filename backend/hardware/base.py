"""Hardware abstraction layer: common SDRDevice interface and data models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import numpy as np


class DriverType(str, Enum):
    UHD = "uhd"
    SOAPY = "soapy"
    RTLSDR = "rtlsdr"
    SIMULATED = "simulated"


class StreamDirection(str, Enum):
    TX = "tx"
    RX = "rx"


class ConnectionStatus(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTED = "connected"
    STREAMING = "streaming"
    ERROR = "error"
    UNAVAILABLE = "unavailable"


@dataclass
class RangeSpec:
    min_val: float
    max_val: float
    step: float = 0.0

    def contains(self, value: float) -> bool:
        return self.min_val <= value <= self.max_val

    def to_dict(self) -> Dict[str, float]:
        return {"min": self.min_val, "max": self.max_val, "step": self.step}


@dataclass
class DeviceCapabilities:
    tx_supported: bool
    rx_supported: bool
    tx_channels: int = 0
    rx_channels: int = 0
    freq_range_hz: RangeSpec = field(default_factory=lambda: RangeSpec(70e6, 6e9))
    sample_rate_range_hz: RangeSpec = field(default_factory=lambda: RangeSpec(200e3, 61.44e6))
    bandwidth_range_hz: RangeSpec = field(default_factory=lambda: RangeSpec(200e3, 56e6))
    tx_gain_range_db: Optional[RangeSpec] = None
    rx_gain_range_db: Optional[RangeSpec] = None
    max_analog_bandwidth_hz: float = 56e6
    tx_antennas: List[str] = field(default_factory=list)
    rx_antennas: List[str] = field(default_factory=list)
    max_usb_rate_hz: float = 20e6
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tx_supported": self.tx_supported,
            "rx_supported": self.rx_supported,
            "tx_channels": self.tx_channels,
            "rx_channels": self.rx_channels,
            "freq_range_hz": self.freq_range_hz.to_dict(),
            "sample_rate_range_hz": self.sample_rate_range_hz.to_dict(),
            "bandwidth_range_hz": self.bandwidth_range_hz.to_dict(),
            "tx_gain_range_db": self.tx_gain_range_db.to_dict() if self.tx_gain_range_db else None,
            "rx_gain_range_db": self.rx_gain_range_db.to_dict() if self.rx_gain_range_db else None,
            "max_analog_bandwidth_hz": self.max_analog_bandwidth_hz,
            "tx_antennas": self.tx_antennas,
            "rx_antennas": self.rx_antennas,
            "max_usb_rate_hz": self.max_usb_rate_hz,
            "notes": self.notes,
        }


@dataclass
class DeviceInfo:
    serial: str
    name: str
    manufacturer: str
    model: str
    driver: DriverType
    driver_status: str
    usb_status: str
    is_simulated: bool = False
    connection_args: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "serial": self.serial,
            "name": self.name,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "driver": self.driver.value,
            "driver_status": self.driver_status,
            "usb_status": self.usb_status,
            "is_simulated": self.is_simulated,
            "connection_args": self.connection_args,
        }


@dataclass
class StreamStatus:
    active: bool = False
    direction: Optional[StreamDirection] = None
    sample_rate_hz: float = 0.0
    center_freq_hz: float = 0.0
    bandwidth_hz: float = 0.0
    gain_db: float = 0.0
    underruns: int = 0
    overflows: int = 0
    samples_transferred: int = 0
    last_error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "active": self.active,
            "direction": self.direction.value if self.direction else None,
            "sample_rate_hz": self.sample_rate_hz,
            "center_freq_hz": self.center_freq_hz,
            "bandwidth_hz": self.bandwidth_hz,
            "gain_db": self.gain_db,
            "underruns": self.underruns,
            "overflows": self.overflows,
            "samples_transferred": self.samples_transferred,
            "last_error": self.last_error,
        }


@dataclass
class RadioConfig:
    center_freq_hz: float
    sample_rate_hz: float
    bandwidth_hz: float
    gain_db: float
    channel: int = 0
    antenna: Optional[str] = None


class SDRDevice(ABC):
    """Abstract base class for all physical and simulated SDR devices."""

    def __init__(self, info: DeviceInfo):
        self.info = info
        self._is_open = False
        self._rx_status = StreamStatus(direction=StreamDirection.RX)
        self._tx_status = StreamStatus(direction=StreamDirection.TX)

    @classmethod
    @abstractmethod
    def discover(cls) -> List[DeviceInfo]:
        """Discover all available devices for this driver, identified by serial."""

    @abstractmethod
    def get_device_info(self) -> DeviceInfo:
        """Return stable device identification metadata."""

    @abstractmethod
    def get_capabilities(self) -> DeviceCapabilities:
        """Return actual hardware TX/RX capabilities and parameter ranges."""

    @abstractmethod
    def open(self) -> None:
        """Open exclusive handle to the SDR device."""

    @abstractmethod
    def configure(self, direction: StreamDirection, config: RadioConfig) -> RadioConfig:
        """Configure RF parameters and return actual achieved hardware settings."""

    @abstractmethod
    def set_frequency(self, direction: StreamDirection, freq_hz: float, channel: int = 0) -> float:
        """Set center frequency and return actual achieved frequency."""

    @abstractmethod
    def set_sample_rate(self, direction: StreamDirection, rate_hz: float, channel: int = 0) -> float:
        """Set sample rate and return actual achieved sample rate."""

    @abstractmethod
    def set_bandwidth(self, direction: StreamDirection, bw_hz: float, channel: int = 0) -> float:
        """Set analog bandwidth and return actual achieved bandwidth."""

    @abstractmethod
    def set_gain(self, direction: StreamDirection, gain_db: float, channel: int = 0) -> float:
        """Set RF gain and return actual achieved gain."""

    @abstractmethod
    def start_rx(self, channel: int = 0) -> None:
        """Start RX streaming."""

    @abstractmethod
    def start_tx(self, channel: int = 0) -> None:
        """Start TX streaming."""

    @abstractmethod
    def stop_rx(self) -> None:
        """Stop RX streaming safely."""

    @abstractmethod
    def stop_tx(self) -> None:
        """Stop TX streaming safely."""

    @abstractmethod
    def send_samples(self, samples: np.ndarray, timeout_s: float = 1.0) -> int:
        """Transmit complex64 IQ samples. Returns number of samples sent."""

    @abstractmethod
    def recv_samples(self, num_samples: int, timeout_s: float = 0.5) -> Tuple[np.ndarray, bool]:
        """Receive up to num_samples complex64 IQ samples. Returns (samples, overflow_detected)."""

    @abstractmethod
    def get_stream_status(self, direction: StreamDirection) -> StreamStatus:
        """Return current stream status, counters, and last error."""

    @abstractmethod
    def close(self) -> None:
        """Stop all streams and release hardware handle."""

    def is_connected(self) -> bool:
        return self._is_open

    def ping_connection(self) -> bool:
        """Verify an already-open device handle is still responsive without spawning external probes."""
        return self._is_open
