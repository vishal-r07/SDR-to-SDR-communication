"""SoapySDR driver adapter."""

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

logger = logging.getLogger("sdr.driver.soapy")


def _try_import_soapy():
    try:
        import SoapySDR  # type: ignore
        return SoapySDR
    except Exception:
        return None


class SoapyDevice(SDRDevice):
    """Driver adapter for SoapySDR-supported devices (HackRF, LimeSDR, BladeRF, Pluto, etc.)."""

    def __init__(self, info: DeviceInfo):
        super().__init__(info)
        self._soapy = _try_import_soapy()
        self._dev = None
        self._rx_stream = None
        self._tx_stream = None
        self._caps: Optional[DeviceCapabilities] = None

    @classmethod
    def driver_availability(cls) -> Tuple[bool, str]:
        if _try_import_soapy() is not None:
            return True, "available (SoapySDR)"
        return False, "unavailable: SoapySDR Python bindings not installed"

    @classmethod
    def discover(cls) -> List[DeviceInfo]:
        soapy = _try_import_soapy()
        if soapy is None:
            return []
        devices: List[DeviceInfo] = []
        try:
            results = soapy.Device.enumerate()
            for idx, r in enumerate(results):
                d = dict(r)
                serial = d.get("serial") or d.get("device_id") or f"SOAPY-{idx}"
                driver_name = d.get("driver", "soapy")
                model = d.get("product") or d.get("label") or driver_name
                devices.append(
                    DeviceInfo(
                        serial=str(serial),
                        name=d.get("label") or f"{driver_name} ({serial})",
                        manufacturer=d.get("manufacturer", driver_name),
                        model=str(model),
                        driver=DriverType.SOAPY,
                        driver_status=f"available (SoapySDR:{driver_name})",
                        usb_status="connected",
                        is_simulated=False,
                        connection_args={str(k): str(v) for k, v in d.items()},
                    )
                )
        except Exception as exc:
            logger.warning("SoapySDR enumerate failed: %s", exc)
        return devices

    def get_device_info(self) -> DeviceInfo:
        return self.info

    def get_capabilities(self) -> DeviceCapabilities:
        if self._caps is not None:
            return self._caps
        if self._dev is not None and self._soapy is not None:
            tx_ch = self._dev.getNumChannels(self._soapy.SOAPY_SDR_TX)
            rx_ch = self._dev.getNumChannels(self._soapy.SOAPY_SDR_RX)
            rx_freqs = self._dev.getFrequencyRange(self._soapy.SOAPY_SDR_RX, 0)
            rx_rates = self._dev.getSampleRateRange(self._soapy.SOAPY_SDR_RX, 0)
            rx_gain = self._dev.getGainRange(self._soapy.SOAPY_SDR_RX, 0)
            tx_gain = self._dev.getGainRange(self._soapy.SOAPY_SDR_TX, 0) if tx_ch > 0 else None
            self._caps = DeviceCapabilities(
                tx_supported=tx_ch > 0,
                rx_supported=rx_ch > 0,
                tx_channels=tx_ch,
                rx_channels=rx_ch,
                freq_range_hz=RangeSpec(rx_freqs[0].minimum(), rx_freqs[-1].maximum()) if rx_freqs else RangeSpec(70e6, 6e9),
                sample_rate_range_hz=RangeSpec(rx_rates[0].minimum(), rx_rates[-1].maximum()) if rx_rates else RangeSpec(200e3, 20e6),
                tx_gain_range_db=RangeSpec(tx_gain.minimum(), tx_gain.maximum()) if tx_gain else None,
                rx_gain_range_db=RangeSpec(rx_gain.minimum(), rx_gain.maximum()) if rx_gain else None,
            )
            return self._caps
        return DeviceCapabilities(tx_supported=True, rx_supported=True, tx_channels=1, rx_channels=1)

    def open(self) -> None:
        if self._is_open:
            return
        if self._soapy is None:
            raise RuntimeError("SoapySDR is not installed.")
        self._dev = self._soapy.Device(self.info.connection_args)
        self._is_open = True

    def configure(self, direction: StreamDirection, config: RadioConfig) -> RadioConfig:
        r = self.set_sample_rate(direction, config.sample_rate_hz, config.channel)
        f = self.set_frequency(direction, config.center_freq_hz, config.channel)
        b = self.set_bandwidth(direction, config.bandwidth_hz, config.channel)
        g = self.set_gain(direction, config.gain_db, config.channel)
        status = self._tx_status if direction == StreamDirection.TX else self._rx_status
        status.sample_rate_hz, status.center_freq_hz, status.bandwidth_hz, status.gain_db = r, f, b, g
        return RadioConfig(center_freq_hz=f, sample_rate_hz=r, bandwidth_hz=b, gain_db=g, channel=config.channel)

    def _dir(self, direction: StreamDirection) -> int:
        return self._soapy.SOAPY_SDR_TX if direction == StreamDirection.TX else self._soapy.SOAPY_SDR_RX

    def set_frequency(self, direction: StreamDirection, freq_hz: float, channel: int = 0) -> float:
        d = self._dir(direction)
        self._dev.setFrequency(d, channel, freq_hz)
        return float(self._dev.getFrequency(d, channel))

    def set_sample_rate(self, direction: StreamDirection, rate_hz: float, channel: int = 0) -> float:
        d = self._dir(direction)
        self._dev.setSampleRate(d, channel, rate_hz)
        return float(self._dev.getSampleRate(d, channel))

    def set_bandwidth(self, direction: StreamDirection, bw_hz: float, channel: int = 0) -> float:
        d = self._dir(direction)
        self._dev.setBandwidth(d, channel, bw_hz)
        return float(self._dev.getBandwidth(d, channel))

    def set_gain(self, direction: StreamDirection, gain_db: float, channel: int = 0) -> float:
        d = self._dir(direction)
        self._dev.setGain(d, channel, gain_db)
        return float(self._dev.getGain(d, channel))

    def start_rx(self, channel: int = 0) -> None:
        self._rx_stream = self._dev.setupStream(self._soapy.SOAPY_SDR_RX, self._soapy.SOAPY_SDR_CF32, [channel])
        self._dev.activateStream(self._rx_stream)
        self._rx_status.active = True

    def start_tx(self, channel: int = 0) -> None:
        if not self.get_capabilities().tx_supported:
            raise RuntimeError("Device does not support TX.")
        self._tx_stream = self._dev.setupStream(self._soapy.SOAPY_SDR_TX, self._soapy.SOAPY_SDR_CF32, [channel])
        self._dev.activateStream(self._tx_stream)
        self._tx_status.active = True

    def stop_rx(self) -> None:
        self._rx_status.active = False
        if self._dev and self._rx_stream:
            self._dev.deactivateStream(self._rx_stream)
            self._dev.closeStream(self._rx_stream)
            self._rx_stream = None

    def stop_tx(self) -> None:
        self._tx_status.active = False
        if self._dev and self._tx_stream:
            self._dev.deactivateStream(self._tx_stream)
            self._dev.closeStream(self._tx_stream)
            self._tx_stream = None

    def send_samples(self, samples: np.ndarray, timeout_s: float = 1.0) -> int:
        buf = np.ascontiguousarray(samples, dtype=np.complex64)
        sr = self._dev.writeStream(self._tx_stream, [buf], len(buf), timeoutUs=int(timeout_s * 1e6))
        sent = max(0, int(sr.ret))
        self._tx_status.samples_transferred += sent
        if sent < len(buf):
            self._tx_status.underruns += 1
        return sent

    def recv_samples(self, num_samples: int, timeout_s: float = 0.5) -> Tuple[np.ndarray, bool]:
        buf = np.empty(num_samples, dtype=np.complex64)
        sr = self._dev.readStream(self._rx_stream, [buf], num_samples, timeoutUs=int(timeout_s * 1e6))
        recvd = max(0, int(sr.ret))
        overflow = sr.ret == self._soapy.SOAPY_SDR_OVERFLOW
        if overflow:
            self._rx_status.overflows += 1
        self._rx_status.samples_transferred += recvd
        return buf[:recvd], overflow

    def get_stream_status(self, direction: StreamDirection) -> StreamStatus:
        return self._tx_status if direction == StreamDirection.TX else self._rx_status

    def close(self) -> None:
        self.stop_rx()
        self.stop_tx()
        self._dev = None
        self._is_open = False
