"""RTL-SDR (RX-only) driver adapter."""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple
import numpy as np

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

logger = logging.getLogger("sdr.driver.rtlsdr")


def _try_import_rtlsdr():
    try:
        from rtlsdr import RtlSdr  # type: ignore
        return RtlSdr
    except Exception:
        return None


class RTLSDRDevice(SDRDevice):
    """RX-only driver adapter for RTL2832U / RTL-SDR dongles."""

    def __init__(self, info: DeviceInfo):
        super().__init__(info)
        self._rtl_cls = _try_import_rtlsdr()
        self._sdr = None

    @classmethod
    def driver_availability(cls) -> Tuple[bool, str]:
        if _try_import_rtlsdr() is not None:
            return True, "available (pyrtlsdr)"
        return False, "unavailable: librtlsdr.dll or pyrtlsdr not available"

    @classmethod
    def discover(cls) -> List[DeviceInfo]:
        rtl_cls = _try_import_rtlsdr()
        if rtl_cls is None:
            return []
        devices: List[DeviceInfo] = []
        try:
            serials = rtl_cls.get_device_serial_addresses()
            for idx, serial in enumerate(serials):
                name = rtl_cls.get_device_name(idx)
                devices.append(
                    DeviceInfo(
                        serial=str(serial),
                        name=f"RTL-SDR ({serial})",
                        manufacturer="Realtek / RTL-SDR",
                        model=str(name),
                        driver=DriverType.RTLSDR,
                        driver_status="available (pyrtlsdr)",
                        usb_status="connected",
                        is_simulated=False,
                        connection_args={"serial": str(serial), "index": str(idx)},
                    )
                )
        except Exception as exc:
            logger.debug("RTL-SDR discovery failed: %s", exc)
        return devices

    def get_device_info(self) -> DeviceInfo:
        return self.info

    def get_capabilities(self) -> DeviceCapabilities:
        return DeviceCapabilities(
            tx_supported=False,
            rx_supported=True,
            tx_channels=0,
            rx_channels=1,
            freq_range_hz=RangeSpec(24.0e6, 1766.0e6),
            sample_rate_range_hz=RangeSpec(225e3, 3.2e6),
            bandwidth_range_hz=RangeSpec(225e3, 3.2e6),
            tx_gain_range_db=None,
            rx_gain_range_db=RangeSpec(0.0, 49.6),
            max_analog_bandwidth_hz=2.4e6,
            tx_antennas=[],
            rx_antennas=["RX"],
            max_usb_rate_hz=2.4e6,
            notes=["RTL-SDR is strictly RX-only; cannot be assigned as transmitter."],
        )

    def open(self) -> None:
        if self._is_open:
            return
        if self._rtl_cls is None:
            raise RuntimeError("RTL-SDR driver is not available.")
        idx = self._rtl_cls.get_device_index_by_serial(self.info.serial)
        self._sdr = self._rtl_cls(device_index=idx)
        self._is_open = True

    def configure(self, direction: StreamDirection, config: RadioConfig) -> RadioConfig:
        if direction == StreamDirection.TX:
            raise RuntimeError("RTL-SDR is RX-only and cannot be configured for TX.")
        r = self.set_sample_rate(direction, config.sample_rate_hz)
        f = self.set_frequency(direction, config.center_freq_hz)
        g = self.set_gain(direction, config.gain_db)
        self._rx_status.sample_rate_hz = r
        self._rx_status.center_freq_hz = f
        self._rx_status.bandwidth_hz = r
        self._rx_status.gain_db = g
        return RadioConfig(center_freq_hz=f, sample_rate_hz=r, bandwidth_hz=r, gain_db=g)

    def set_frequency(self, direction: StreamDirection, freq_hz: float, channel: int = 0) -> float:
        if direction == StreamDirection.TX:
            raise RuntimeError("RTL-SDR does not support TX.")
        self._sdr.center_freq = freq_hz
        return float(self._sdr.center_freq)

    def set_sample_rate(self, direction: StreamDirection, rate_hz: float, channel: int = 0) -> float:
        if direction == StreamDirection.TX:
            raise RuntimeError("RTL-SDR does not support TX.")
        self._sdr.sample_rate = rate_hz
        return float(self._sdr.sample_rate)

    def set_bandwidth(self, direction: StreamDirection, bw_hz: float, channel: int = 0) -> float:
        return float(self._sdr.sample_rate)

    def set_gain(self, direction: StreamDirection, gain_db: float, channel: int = 0) -> float:
        if direction == StreamDirection.TX:
            raise RuntimeError("RTL-SDR does not support TX.")
        self._sdr.gain = gain_db
        return float(self._sdr.gain)

    def start_rx(self, channel: int = 0) -> None:
        if not self._is_open:
            raise RuntimeError("RTL-SDR device is not open.")
        self._rx_status.active = True

    def start_tx(self, channel: int = 0) -> None:
        raise RuntimeError("RTL-SDR is RX-only and does not support TX.")

    def stop_rx(self) -> None:
        self._rx_status.active = False

    def stop_tx(self) -> None:
        self._tx_status.active = False

    def send_samples(self, samples: np.ndarray, timeout_s: float = 1.0) -> int:
        raise RuntimeError("RTL-SDR is RX-only and cannot transmit samples.")

    def recv_samples(self, num_samples: int, timeout_s: float = 0.5) -> Tuple[np.ndarray, bool]:
        if not self._rx_status.active:
            raise RuntimeError("RX stream is not active.")
        iq = self._sdr.read_samples(num_samples).astype(np.complex64)
        self._rx_status.samples_transferred += len(iq)
        return iq, False

    def get_stream_status(self, direction: StreamDirection) -> StreamStatus:
        return self._tx_status if direction == StreamDirection.TX else self._rx_status

    def close(self) -> None:
        self.stop_rx()
        if self._sdr is not None:
            self._sdr.close()
            self._sdr = None
        self._is_open = False
