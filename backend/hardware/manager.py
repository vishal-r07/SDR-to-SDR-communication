"""Hardware Manager: discovery, serial-number binding, role assignment, and USB health monitoring."""

from __future__ import annotations

import logging
import threading
import time
from typing import Dict, List, Optional, Tuple

from backend.drivers.mock_driver import SimulatedSDRDevice
from backend.drivers.rtlsdr_driver import RTLSDRDevice
from backend.drivers.soapy_driver import SoapyDevice
from backend.drivers.uhd_driver import UHDDevice
from backend.hardware.base import (
    DeviceCapabilities,
    DeviceInfo,
    DriverType,
    RadioConfig,
    SDRDevice,
    StreamDirection,
)
from backend.hardware.safety import SafetyVerificationState, validate_device_config

logger = logging.getLogger("sdr.hardware.manager")


class HardwareManager:
    """Manages discovered SDR devices, exclusive serial-based connections, and TX/RX roles."""

    def __init__(self):
        self._lock = threading.RLock()
        self.tx_lock = threading.RLock()
        self._discovered: Dict[str, DeviceInfo] = {}
        self._connected: Dict[str, SDRDevice] = {}
        self._tx_serial: Optional[str] = None
        self._rx_serial: Optional[str] = None
        self.safety = SafetyVerificationState()
        self._monitor_stop = threading.Event()
        self._monitor_thread: Optional[threading.Thread] = None
        self._disconnect_callbacks = []

    def is_tdd_single(self) -> bool:
        with self._lock:
            return self._tx_serial is not None and self._tx_serial == self._rx_serial

    def get_driver_diagnostics(self) -> Dict[str, Dict[str, object]]:
        uhd_ok, uhd_msg = UHDDevice.driver_availability()
        soapy_ok, soapy_msg = SoapyDevice.driver_availability()
        rtl_ok, rtl_msg = RTLSDRDevice.driver_availability()
        return {
            "uhd": {"available": uhd_ok, "status": uhd_msg},
            "soapy": {"available": soapy_ok, "status": soapy_msg},
            "rtlsdr": {"available": rtl_ok, "status": rtl_msg},
        }

    def discover_devices(self, include_simulated: bool = False) -> List[DeviceInfo]:
        found: List[DeviceInfo] = []
        found.extend(UHDDevice.discover())
        found.extend(SoapyDevice.discover())
        found.extend(RTLSDRDevice.discover())
        if include_simulated:
            # Explicitly requested simulation devices (kept separate from physical hardware)
            from backend.config import settings
            prev = settings.allow_mock_devices
            settings.allow_mock_devices = True
            try:
                found.extend(SimulatedSDRDevice.discover())
            finally:
                settings.allow_mock_devices = prev
        else:
            found.extend(SimulatedSDRDevice.discover())

        with self._lock:
            merged = {d.serial: d for d in found}
            # Preserve already-connected devices (e.g. open WinUSB B200 handles hidden from external uhd_find_devices)
            for serial, dev in self._connected.items():
                if serial not in merged:
                    merged[serial] = dev.get_device_info()
            self._discovered = merged
        return list(self._discovered.values())

    def _instantiate(self, info: DeviceInfo) -> SDRDevice:
        if info.driver == DriverType.UHD:
            return UHDDevice(info)
        if info.driver == DriverType.SOAPY:
            return SoapyDevice(info)
        if info.driver == DriverType.RTLSDR:
            return RTLSDRDevice(info)
        if info.driver == DriverType.SIMULATED:
            return SimulatedSDRDevice(info)
        raise ValueError(f"Unsupported driver type: {info.driver}")

    def connect(self, serial: str, role: Optional[str] = None) -> Tuple[DeviceInfo, DeviceCapabilities]:
        with self._lock:
            info = self._discovered.get(serial)
            if info is None:
                self.discover_devices()
                info = self._discovered.get(serial)
            if info is None:
                raise KeyError(f"SDR with serial '{serial}' not found.")

            if serial not in self._connected:
                dev = self._instantiate(info)
                dev.open()
                self._connected[serial] = dev
            else:
                dev = self._connected[serial]

            caps = dev.get_capabilities()
            if role == "both":
                if not (caps.tx_supported and caps.rx_supported):
                    raise ValueError(f"Device '{serial}' ({info.model}) must support both TX and RX for TDD mode.")
                self._tx_serial = serial
                self._rx_serial = serial
            elif role == "tx":
                if not caps.tx_supported:
                    raise ValueError(f"Device '{serial}' ({info.model}) is RX-only and cannot be assigned as TX.")
                if self._rx_serial == serial:
                    raise ValueError(f"Device '{serial}' is already assigned as RX; use separate SDRs for TX and RX.")
                self._tx_serial = serial
            elif role == "rx":
                if not caps.rx_supported:
                    raise ValueError(f"Device '{serial}' ({info.model}) does not support RX.")
                if self._tx_serial == serial:
                    raise ValueError(f"Device '{serial}' is already assigned as TX; use separate SDRs for TX and RX.")
                self._rx_serial = serial

            return info, caps

    def assign_role(self, serial: str, role: str) -> None:
        with self._lock:
            dev = self._connected.get(serial)
            if dev is None:
                raise RuntimeError(f"Device '{serial}' is not connected.")
            caps = dev.get_capabilities()
            if role == "both":
                if not (caps.tx_supported and caps.rx_supported):
                    raise ValueError(f"Device '{serial}' ({dev.info.model}) must support both TX and RX for TDD mode.")
                self._tx_serial = serial
                self._rx_serial = serial
            elif role == "tx":
                if not caps.tx_supported:
                    raise ValueError(f"Device '{serial}' is RX-only and cannot be assigned as TX.")
                if self._rx_serial == serial:
                    raise ValueError(f"Device '{serial}' is already assigned as RX.")
                self._tx_serial = serial
            elif role == "rx":
                if not caps.rx_supported:
                    raise ValueError(f"Device '{serial}' does not support RX.")
                if self._tx_serial == serial:
                    raise ValueError(f"Device '{serial}' is already assigned as TX.")
                self._rx_serial = serial
            else:
                raise ValueError("Role must be 'tx', 'rx', or 'both'.")

    def disconnect(self, serial: str) -> None:
        with self._lock:
            dev = self._connected.pop(serial, None)
            if dev is not None:
                try:
                    dev.close()
                except Exception as exc:
                    logger.warning("Error closing device %s: %s", serial, exc)
            if self._tx_serial == serial:
                self._tx_serial = None
                self.safety.armed = False
            if self._rx_serial == serial:
                self._rx_serial = None

    def get_device(self, serial: str) -> Optional[SDRDevice]:
        with self._lock:
            return self._connected.get(serial)

    def get_tx_device(self) -> Optional[SDRDevice]:
        with self._lock:
            return self._connected.get(self._tx_serial) if self._tx_serial else None

    def get_rx_device(self) -> Optional[SDRDevice]:
        with self._lock:
            return self._connected.get(self._rx_serial) if self._rx_serial else None

    def get_capabilities(self, serial: str) -> DeviceCapabilities:
        with self._lock:
            if serial in self._connected:
                return self._connected[serial].get_capabilities()
            info = self._discovered.get(serial)
            if info is None:
                raise KeyError(f"SDR '{serial}' not found.")
            return self._instantiate(info).get_capabilities()

    def configure_pair(self, tx_cfg: RadioConfig, rx_cfg: RadioConfig) -> Dict[str, object]:
        with self._lock:
            tx_dev = self.get_tx_device()
            rx_dev = self.get_rx_device()
            if tx_dev is None and rx_dev is None:
                raise RuntimeError("At least one TX or RX device must be connected and assigned before configuring.")

            warnings: List[str] = []
            errors: List[str] = []
            actual_tx = None
            actual_rx = None

            if tx_dev is not None:
                tx_check = validate_device_config(
                    tx_dev.get_capabilities(), StreamDirection.TX, tx_cfg, self.safety.cabled_attenuated_confirmed
                )
                errors.extend(tx_check.errors)
                warnings.extend(tx_check.warnings)

            if rx_dev is not None:
                rx_check = validate_device_config(
                    rx_dev.get_capabilities(), StreamDirection.RX, rx_cfg, self.safety.cabled_attenuated_confirmed
                )
                errors.extend(rx_check.errors)
                warnings.extend(rx_check.warnings)

            if errors:
                raise ValueError("; ".join(errors))

            if tx_dev is not None:
                actual_tx = tx_dev.configure(StreamDirection.TX, tx_cfg).__dict__
            if rx_dev is not None:
                actual_rx = rx_dev.configure(StreamDirection.RX, rx_cfg).__dict__

            return {
                "actual_tx": actual_tx,
                "actual_rx": actual_rx,
                "tdd_single": self.is_tdd_single(),
                "warnings": warnings,
            }

    def register_disconnect_callback(self, cb) -> None:
        self._disconnect_callbacks.append(cb)

    def start_usb_monitor(self, interval_s: float = 3.0) -> None:
        if self._monitor_thread and self._monitor_thread.is_alive():
            return
        self._monitor_stop.clear()
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, args=(interval_s,), daemon=True, name="usb-monitor"
        )
        self._monitor_thread.start()

    def stop_usb_monitor(self) -> None:
        self._monitor_stop.set()
        if self._monitor_thread:
            self._monitor_thread.join(timeout=2.0)

    def _monitor_loop(self, interval_s: float) -> None:
        while not self._monitor_stop.wait(interval_s):
            with self._lock:
                connected_items = [
                    (s, d) for s, d in self._connected.items() if not d.info.is_simulated
                ]
            for serial, dev in connected_items:
                try:
                    if not dev.ping_connection():
                        logger.error("Unexpected USB disconnection detected for SDR %s!", serial)
                        self.disconnect(serial)
                        for cb in self._disconnect_callbacks:
                            try:
                                cb(serial)
                            except Exception:
                                pass
                except Exception as exc:
                    logger.debug("USB monitor ping error for %s: %s", serial, exc)

    def status_snapshot(self) -> Dict[str, object]:
        with self._lock:
            return {
                "discovered": [d.to_dict() for d in self._discovered.values()],
                "connected": list(self._connected.keys()),
                "tx_serial": self._tx_serial,
                "rx_serial": self._rx_serial,
                "tx_status": self._connected[self._tx_serial].get_stream_status(StreamDirection.TX).to_dict()
                if self._tx_serial and self._tx_serial in self._connected
                else None,
                "rx_status": self._connected[self._rx_serial].get_stream_status(StreamDirection.RX).to_dict()
                if self._rx_serial and self._rx_serial in self._connected
                else None,
                "safety": {
                    "cabled_attenuated_confirmed": self.safety.cabled_attenuated_confirmed,
                    "attenuation_db": self.safety.attenuation_db,
                    "required_min_attenuation_db": self.safety.required_min_attenuation_db(),
                    "authorized_frequency_confirmed": self.safety.authorized_frequency_confirmed,
                    "armed": self.safety.armed,
                    "rf_path_safe": self.safety.is_rf_path_safe()[0],
                    "rf_path_message": self.safety.is_rf_path_safe()[1],
                },
                "drivers": self.get_driver_diagnostics(),
            }

    def close_all(self) -> None:
        self.stop_usb_monitor()
        with self._lock:
            for serial in list(self._connected.keys()):
                self.disconnect(serial)
