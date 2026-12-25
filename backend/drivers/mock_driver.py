"""Software-only simulated SDR device pair for deterministic loopback & unit testing.

IMPORTANT: Devices from this driver ALWAYS set `is_simulated=True` and `driver=DriverType.SIMULATED`
and are NEVER reported as physical hardware.
"""

from __future__ import annotations

import collections
import threading
import time
from typing import Deque, Dict, List, Optional, Tuple
import numpy as np

from backend.config import settings
from backend.hardware.base import (
    DeviceCapabilities,
    DeviceInfo,
    DriverType,
    RadioConfig,
    RangeSpec,
    SDRDevice,
    StreamDirection,
    StreamStatus,
)


class _SimulatedRFBus:
    """Thread-safe in-memory RF channel shared between simulated TX and RX devices."""

    def __init__(self):
        self._lock = threading.Lock()
        self._buffer: Deque[np.complex64] = collections.deque(maxlen=4_000_000)
        self.noise_std: float = 0.01
        self.cfo_hz: float = 0.0
        self.tx_freq_hz: float = 915e6
        self.rx_freq_hz: float = 915e6
        self.sample_rate_hz: float = 1e6
        self._sample_index: int = 0

    def push(self, samples: np.ndarray) -> None:
        with self._lock:
            self._buffer.extend(samples.astype(np.complex64))

    def pop(self, num_samples: int) -> np.ndarray:
        with self._lock:
            avail = len(self._buffer)
            if avail == 0:
                # Return thermal noise floor when nothing is transmitting
                rng = np.random.default_rng()
                noise = (rng.normal(0, self.noise_std, num_samples) + 1j * rng.normal(0, self.noise_std, num_samples)).astype(np.complex64)
                return noise
            take = min(avail, num_samples)
            out = np.array([self._buffer.popleft() for _ in range(take)], dtype=np.complex64)
            if take < num_samples:
                pad = np.zeros(num_samples - take, dtype=np.complex64)
                out = np.concatenate([out, pad])
            if self.noise_std > 0:
                rng = np.random.default_rng()
                out = out + (rng.normal(0, self.noise_std, len(out)) + 1j * rng.normal(0, self.noise_std, len(out))).astype(np.complex64)
            freq_diff = (self.tx_freq_hz - self.rx_freq_hz) + self.cfo_hz
            if abs(freq_diff) > 1e-3:
                n = np.arange(self._sample_index, self._sample_index + len(out), dtype=np.float64)
                out = (out * np.exp(1j * 2.0 * np.pi * freq_diff * n / self.sample_rate_hz)).astype(np.complex64)
            self._sample_index += len(out)
            return out

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()
            self._sample_index = 0


_GLOBAL_SIM_BUS = _SimulatedRFBus()


class SimulatedSDRDevice(SDRDevice):
    """Explicitly marked simulated SDR device for software loopback testing."""

    def __init__(self, info: DeviceInfo, bus: Optional[_SimulatedRFBus] = None):
        super().__init__(info)
        self._bus = bus or _GLOBAL_SIM_BUS
        self._rx_only = info.connection_args.get("rx_only", "false") == "true"

    @classmethod
    def discover(cls) -> List[DeviceInfo]:
        if not settings.allow_mock_devices:
            return []
        return [
            DeviceInfo(
                serial="SIM-TX-001",
                name="Simulated SDR Transceiver (TX/RX)",
                manufacturer="Software Simulation",
                model="SIM-SDR-TRX",
                driver=DriverType.SIMULATED,
                driver_status="simulated (software-only)",
                usb_status="virtual",
                is_simulated=True,
                connection_args={"rx_only": "false"},
            ),
            DeviceInfo(
                serial="SIM-RX-002",
                name="Simulated SDR Receiver (RX)",
                manufacturer="Software Simulation",
                model="SIM-SDR-RX",
                driver=DriverType.SIMULATED,
                driver_status="simulated (software-only)",
                usb_status="virtual",
                is_simulated=True,
                connection_args={"rx_only": "false"},
            ),
        ]

    def get_device_info(self) -> DeviceInfo:
        return self.info

    def get_capabilities(self) -> DeviceCapabilities:
        return DeviceCapabilities(
            tx_supported=not self._rx_only,
            rx_supported=True,
            tx_channels=0 if self._rx_only else 1,
            rx_channels=1,
            freq_range_hz=RangeSpec(70e6, 6.0e9),
            sample_rate_range_hz=RangeSpec(200e3, 10.0e6),
            bandwidth_range_hz=RangeSpec(200e3, 10.0e6),
            tx_gain_range_db=None if self._rx_only else RangeSpec(0.0, 89.0, 0.5),
            rx_gain_range_db=RangeSpec(0.0, 76.0, 1.0),
            max_analog_bandwidth_hz=10.0e6,
            tx_antennas=[] if self._rx_only else ["TX/RX"],
            rx_antennas=["RX2"],
            max_usb_rate_hz=10.0e6,
            notes=["Software-simulated SDR device. Do NOT treat as physical RF validation."],
        )

    def open(self) -> None:
        self._bus.clear()
        self._is_open = True

    def configure(self, direction: StreamDirection, config: RadioConfig) -> RadioConfig:
        if direction == StreamDirection.TX and self._rx_only:
            raise RuntimeError("Simulated RX-only device does not support TX.")
        r = self.set_sample_rate(direction, config.sample_rate_hz, config.channel)
        f = self.set_frequency(direction, config.center_freq_hz, config.channel)
        b = self.set_bandwidth(direction, config.bandwidth_hz, config.channel)
        g = self.set_gain(direction, config.gain_db, config.channel)
        st = self._tx_status if direction == StreamDirection.TX else self._rx_status
        st.sample_rate_hz, st.center_freq_hz, st.bandwidth_hz, st.gain_db = r, f, b, g
        return RadioConfig(center_freq_hz=f, sample_rate_hz=r, bandwidth_hz=b, gain_db=g, channel=config.channel)

    def set_frequency(self, direction: StreamDirection, freq_hz: float, channel: int = 0) -> float:
        if direction == StreamDirection.TX:
            self._bus.tx_freq_hz = freq_hz
        else:
            self._bus.rx_freq_hz = freq_hz
        return float(freq_hz)

    def set_sample_rate(self, direction: StreamDirection, rate_hz: float, channel: int = 0) -> float:
        self._bus.sample_rate_hz = rate_hz
        return float(rate_hz)

    def set_bandwidth(self, direction: StreamDirection, bw_hz: float, channel: int = 0) -> float:
        return float(bw_hz)

    def set_gain(self, direction: StreamDirection, gain_db: float, channel: int = 0) -> float:
        return float(gain_db)

    def start_rx(self, channel: int = 0) -> None:
        if not self._is_open:
            raise RuntimeError("Device not open.")
        self._rx_status.active = True

    def start_tx(self, channel: int = 0) -> None:
        if self._rx_only:
            raise RuntimeError("Device is RX-only.")
        if not self._is_open:
            raise RuntimeError("Device not open.")
        self._tx_status.active = True

    def stop_rx(self) -> None:
        self._rx_status.active = False

    def stop_tx(self) -> None:
        self._tx_status.active = False

    def send_samples(self, samples: np.ndarray, timeout_s: float = 1.0) -> int:
        if not self._tx_status.active:
            raise RuntimeError("TX stream is not active.")
        self._bus.push(samples)
        self._tx_status.samples_transferred += len(samples)
        return len(samples)

    def recv_samples(self, num_samples: int, timeout_s: float = 0.5) -> Tuple[np.ndarray, bool]:
        if not self._rx_status.active:
            raise RuntimeError("RX stream is not active.")
        time.sleep(0.005)
        out = self._bus.pop(num_samples)
        self._rx_status.samples_transferred += len(out)
        return out, False

    def get_stream_status(self, direction: StreamDirection) -> StreamStatus:
        return self._tx_status if direction == StreamDirection.TX else self._rx_status

    def close(self) -> None:
        self.stop_rx()
        self.stop_tx()
        self._is_open = False
