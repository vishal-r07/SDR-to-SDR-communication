"""UHD (Ettus USRP) driver adapter supporting native `uhd` Python API and `uhd.dll` C-API."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
from typing import Dict, List, Optional, Tuple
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

logger = logging.getLogger("sdr.driver.uhd")


def _try_import_python_uhd():
    try:
        import uhd  # type: ignore
        return uhd
    except Exception:
        return None


def _configure_uhd_dll_prototypes(dll) -> None:
    """Bind exact Win64 C-API argtypes/restype to prevent ctypes ABI mismatches."""
    c_err = ctypes.c_int
    c_vp = ctypes.c_void_p
    c_vp_p = ctypes.POINTER(ctypes.c_void_p)
    c_sz = ctypes.c_size_t
    c_sz_p = ctypes.POINTER(ctypes.c_size_t)
    c_dbl = ctypes.c_double
    c_dbl_p = ctypes.POINTER(ctypes.c_double)

    dll.uhd_usrp_make.argtypes = [c_vp_p, ctypes.c_char_p]
    dll.uhd_usrp_make.restype = c_err
    dll.uhd_usrp_free.argtypes = [c_vp_p]
    dll.uhd_usrp_free.restype = c_err

    dll.uhd_usrp_set_tx_freq.argtypes = [c_vp, ctypes.c_void_p, c_sz, ctypes.c_void_p]
    dll.uhd_usrp_set_tx_freq.restype = c_err
    dll.uhd_usrp_get_tx_freq.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_tx_freq.restype = c_err
    dll.uhd_usrp_set_rx_freq.argtypes = [c_vp, ctypes.c_void_p, c_sz, ctypes.c_void_p]
    dll.uhd_usrp_set_rx_freq.restype = c_err
    dll.uhd_usrp_get_rx_freq.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_rx_freq.restype = c_err

    dll.uhd_usrp_set_tx_rate.argtypes = [c_vp, c_dbl, c_sz]
    dll.uhd_usrp_set_tx_rate.restype = c_err
    dll.uhd_usrp_get_tx_rate.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_tx_rate.restype = c_err
    dll.uhd_usrp_set_rx_rate.argtypes = [c_vp, c_dbl, c_sz]
    dll.uhd_usrp_set_rx_rate.restype = c_err
    dll.uhd_usrp_get_rx_rate.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_rx_rate.restype = c_err

    dll.uhd_usrp_set_tx_bandwidth.argtypes = [c_vp, c_dbl, c_sz]
    dll.uhd_usrp_set_tx_bandwidth.restype = c_err
    dll.uhd_usrp_get_tx_bandwidth.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_tx_bandwidth.restype = c_err
    dll.uhd_usrp_set_rx_bandwidth.argtypes = [c_vp, c_dbl, c_sz]
    dll.uhd_usrp_set_rx_bandwidth.restype = c_err
    dll.uhd_usrp_get_rx_bandwidth.argtypes = [c_vp, c_sz, c_dbl_p]
    dll.uhd_usrp_get_rx_bandwidth.restype = c_err

    dll.uhd_usrp_set_tx_gain.argtypes = [c_vp, c_dbl, c_sz, ctypes.c_char_p]
    dll.uhd_usrp_set_tx_gain.restype = c_err
    dll.uhd_usrp_get_tx_gain.argtypes = [c_vp, c_sz, ctypes.c_char_p, c_dbl_p]
    dll.uhd_usrp_get_tx_gain.restype = c_err
    dll.uhd_usrp_set_rx_gain.argtypes = [c_vp, c_dbl, c_sz, ctypes.c_char_p]
    dll.uhd_usrp_set_rx_gain.restype = c_err
    dll.uhd_usrp_get_rx_gain.argtypes = [c_vp, c_sz, ctypes.c_char_p, c_dbl_p]
    dll.uhd_usrp_get_rx_gain.restype = c_err
    dll.uhd_usrp_set_rx_antenna.argtypes = [c_vp, ctypes.c_char_p, c_sz]
    dll.uhd_usrp_set_rx_antenna.restype = c_err
    if hasattr(dll, "uhd_usrp_set_tx_antenna"):
        dll.uhd_usrp_set_tx_antenna.argtypes = [c_vp, ctypes.c_char_p, c_sz]
        dll.uhd_usrp_set_tx_antenna.restype = c_err

    dll.uhd_rx_streamer_make.argtypes = [c_vp_p]
    dll.uhd_rx_streamer_make.restype = c_err
    dll.uhd_rx_streamer_free.argtypes = [c_vp_p]
    dll.uhd_rx_streamer_free.restype = c_err
    dll.uhd_usrp_get_rx_stream.argtypes = [c_vp, ctypes.c_void_p, c_vp]
    dll.uhd_usrp_get_rx_stream.restype = c_err
    dll.uhd_rx_streamer_issue_stream_cmd.argtypes = [c_vp, ctypes.c_void_p]
    dll.uhd_rx_streamer_issue_stream_cmd.restype = c_err
    dll.uhd_rx_streamer_recv.argtypes = [c_vp, c_vp_p, c_sz, c_vp_p, c_dbl, ctypes.c_bool, c_sz_p]
    dll.uhd_rx_streamer_recv.restype = c_err

    dll.uhd_tx_streamer_make.argtypes = [c_vp_p]
    dll.uhd_tx_streamer_make.restype = c_err
    dll.uhd_tx_streamer_free.argtypes = [c_vp_p]
    dll.uhd_tx_streamer_free.restype = c_err
    dll.uhd_usrp_get_tx_stream.argtypes = [c_vp, ctypes.c_void_p, c_vp]
    dll.uhd_usrp_get_tx_stream.restype = c_err
    dll.uhd_tx_streamer_send.argtypes = [c_vp, c_vp_p, c_sz, c_vp_p, c_dbl, c_sz_p]
    dll.uhd_tx_streamer_send.restype = c_err

    dll.uhd_rx_metadata_make.argtypes = [c_vp_p]
    dll.uhd_rx_metadata_make.restype = c_err
    dll.uhd_rx_metadata_free.argtypes = [c_vp_p]
    dll.uhd_rx_metadata_free.restype = c_err
    dll.uhd_rx_metadata_error_code.argtypes = [c_vp, ctypes.POINTER(ctypes.c_int)]
    dll.uhd_rx_metadata_error_code.restype = c_err

    dll.uhd_tx_metadata_make.argtypes = [c_vp_p, ctypes.c_bool, ctypes.c_int64, c_dbl, ctypes.c_bool, ctypes.c_bool]
    dll.uhd_tx_metadata_make.restype = c_err
    dll.uhd_tx_metadata_free.argtypes = [c_vp_p]
    dll.uhd_tx_metadata_free.restype = c_err


def _try_load_uhd_dll():
    bin_dir = settings.uhd_bin_dir
    dll_path = os.path.join(bin_dir, "uhd.dll")
    if not os.path.exists(dll_path):
        return None
    try:
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(bin_dir)
        dll = ctypes.CDLL(dll_path)
        _configure_uhd_dll_prototypes(dll)
        return dll
    except Exception as exc:
        logger.warning("Failed to load uhd.dll from %s: %s", dll_path, exc)
        return None


class _TuneResult(ctypes.Structure):
    _fields_ = [
        ("clipped_rf_freq", ctypes.c_double),
        ("target_rf_freq", ctypes.c_double),
        ("actual_rf_freq", ctypes.c_double),
        ("target_dsp_freq", ctypes.c_double),
        ("actual_dsp_freq", ctypes.c_double),
    ]


class _TuneRequest(ctypes.Structure):
    _fields_ = [
        ("target_freq", ctypes.c_double),
        ("rf_freq_policy", ctypes.c_int),
        ("rf_freq", ctypes.c_double),
        ("dsp_freq_policy", ctypes.c_int),
        ("dsp_freq", ctypes.c_double),
        ("args", ctypes.c_char_p),
    ]


class _StreamArgs(ctypes.Structure):
    _fields_ = [
        ("cpu_format", ctypes.c_char_p),
        ("otw_format", ctypes.c_char_p),
        ("args", ctypes.c_char_p),
        ("channel_list", ctypes.POINTER(ctypes.c_size_t)),
        ("n_channels", ctypes.c_int),
    ]


class _StreamCmd(ctypes.Structure):
    _fields_ = [
        ("stream_mode", ctypes.c_int),
        ("num_samps", ctypes.c_size_t),
        ("stream_now", ctypes.c_bool),
        ("time_spec_full_secs", ctypes.c_int64),
        ("time_spec_frac_secs", ctypes.c_double),
    ]


UHD_STREAM_MODE_START_CONTINUOUS = 97
UHD_STREAM_MODE_STOP_CONTINUOUS = 111
UHD_TUNE_POLICY_AUTO = 65


def _parse_uhd_find_output(output: str) -> List[Dict[str, str]]:
    """Parse `uhd_find_devices` stdout into device attribute dicts."""
    devices: List[Dict[str, str]] = []
    current: Dict[str, str] = {}
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if line.startswith("-- UHD Device"):
            if current:
                devices.append(current)
                current = {}
            continue
        if ":" in line and not line.startswith("["):
            key, val = line.split(":", 1)
            current[key.strip().lower()] = val.strip()
    if current:
        devices.append(current)
    return devices


class UHDDevice(SDRDevice):
    """Driver implementation for Ettus Research / NI USRP devices via UHD."""

    def __init__(self, info: DeviceInfo):
        super().__init__(info)
        self._py_uhd = _try_import_python_uhd()
        self._dll = None if self._py_uhd else _try_load_uhd_dll()
        self._usrp = None
        self._rx_streamer = None
        self._tx_streamer = None
        self._rx_meta = ctypes.c_void_p()
        self._tx_meta = ctypes.c_void_p()
        self._caps: Optional[DeviceCapabilities] = None

    @classmethod
    def driver_availability(cls) -> Tuple[bool, str]:
        if _try_import_python_uhd() is not None:
            return True, "available (python-uhd)"
        dll = _try_load_uhd_dll()
        if dll is not None:
            return True, "available (uhd.dll C-API)"
        return False, "unavailable: neither python-uhd nor uhd.dll found"

    @classmethod
    def discover(cls) -> List[DeviceInfo]:
        avail, status_str = cls.driver_availability()
        if not avail:
            return []

        devices: List[DeviceInfo] = []
        py_uhd = _try_import_python_uhd()
        if py_uhd is not None:
            try:
                found = py_uhd.find("")
                for dev in found:
                    d = dict(dev)
                    serial = d.get("serial", "UNKNOWN")
                    model = d.get("product") or d.get("type", "USRP")
                    devices.append(
                        DeviceInfo(
                            serial=serial,
                            name=d.get("name") or f"Ettus {model} ({serial})",
                            manufacturer="Ettus Research / NI",
                            model=model,
                            driver=DriverType.UHD,
                            driver_status=status_str,
                            usb_status="connected",
                            is_simulated=False,
                            connection_args={"serial": serial, "type": d.get("type", "")},
                        )
                    )
                return devices
            except Exception as exc:
                logger.warning("python-uhd find failed: %s", exc)

        # Fallback: run uhd_find_devices.exe
        exe = os.path.join(settings.uhd_bin_dir, "uhd_find_devices.exe")
        if not os.path.exists(exe):
            exe = "uhd_find_devices"
        try:
            proc = subprocess.run([exe], capture_output=True, text=True, timeout=8)
            parsed = _parse_uhd_find_output(proc.stdout + "\n" + proc.stderr)
            for d in parsed:
                serial = d.get("serial", "")
                if not serial:
                    continue
                model = d.get("product") or d.get("type", "USRP")
                devices.append(
                    DeviceInfo(
                        serial=serial,
                        name=d.get("name") or f"Ettus {model} ({serial})",
                        manufacturer="Ettus Research / NI",
                        model=model,
                        driver=DriverType.UHD,
                        driver_status=status_str,
                        usb_status="connected",
                        is_simulated=False,
                        connection_args={"serial": serial, "type": d.get("type", "")},
                    )
                )
        except Exception as exc:
            logger.debug("uhd_find_devices invocation failed: %s", exc)
        return devices

    def get_device_info(self) -> DeviceInfo:
        return self.info

    def get_capabilities(self) -> DeviceCapabilities:
        if self._caps is not None:
            return self._caps

        model_upper = self.info.model.upper()
        # Default B200/B210/B205mini specs; refined if device is opened or probed
        if "B200" in model_upper or "B205" in model_upper or "B210" in model_upper:
            chans = 2 if "B210" in model_upper else 1
            caps = DeviceCapabilities(
                tx_supported=True,
                rx_supported=True,
                tx_channels=chans,
                rx_channels=chans,
                freq_range_hz=RangeSpec(70e6, 6.0e9),
                sample_rate_range_hz=RangeSpec(200e3, 61.44e6),
                bandwidth_range_hz=RangeSpec(200e3, 56.0e6),
                tx_gain_range_db=RangeSpec(0.0, 89.75, 0.25),
                rx_gain_range_db=RangeSpec(0.0, 76.0, 1.0),
                max_analog_bandwidth_hz=56.0e6,
                tx_antennas=["TX/RX"],
                rx_antennas=["RX2", "TX/RX"],
                max_usb_rate_hz=10.0e6,
                notes=["Ettus B2xx USB 3.0 transceiver; minimum 30 dB attenuation required for TX->RX loopback."],
            )
        else:
            caps = DeviceCapabilities(
                tx_supported=True,
                rx_supported=True,
                tx_channels=1,
                rx_channels=1,
                freq_range_hz=RangeSpec(50e6, 6.0e9),
                sample_rate_range_hz=RangeSpec(200e3, 25.0e6),
                bandwidth_range_hz=RangeSpec(200e3, 40.0e6),
                tx_gain_range_db=RangeSpec(0.0, 31.5, 0.5),
                rx_gain_range_db=RangeSpec(0.0, 31.5, 0.5),
                max_analog_bandwidth_hz=40.0e6,
                tx_antennas=["TX/RX"],
                rx_antennas=["RX2", "TX/RX"],
                max_usb_rate_hz=10.0e6,
            )
        self._caps = caps
        return caps

    def _check_uhd_err(self, err: int, context: str) -> None:
        if err != 0:
            raise RuntimeError(f"UHD C-API error ({err}) during {context}")

    def open(self) -> None:
        if self._is_open:
            return
        args = f"serial={self.info.serial}"
        if self._py_uhd is not None:
            self._usrp = self._py_uhd.usrp.MultiUSRP(args)
            self._is_open = True
            return

        if self._dll is None:
            raise RuntimeError("Cannot open USRP: UHD driver DLL is not loaded.")

        handle = ctypes.c_void_p()
        err = self._dll.uhd_usrp_make(ctypes.byref(handle), args.encode("utf-8"))
        self._check_uhd_err(err, f"uhd_usrp_make({args})")
        self._usrp = handle
        self._is_open = True

    def configure(self, direction: StreamDirection, config: RadioConfig) -> RadioConfig:
        if not self._is_open:
            raise RuntimeError("Device must be opened before configuring.")
        actual_rate = self.set_sample_rate(direction, config.sample_rate_hz, config.channel)
        actual_freq = self.set_frequency(direction, config.center_freq_hz, config.channel)
        actual_bw = self.set_bandwidth(direction, config.bandwidth_hz, config.channel)
        actual_gain = self.set_gain(direction, config.gain_db, config.channel)
        if direction == StreamDirection.RX and config.antenna:
            if self._py_uhd is not None:
                self._usrp.set_rx_antenna(config.antenna, config.channel)
            elif self._dll is not None:
                err = self._dll.uhd_usrp_set_rx_antenna(self._usrp, config.antenna.encode("utf-8"), ctypes.c_size_t(config.channel))
                self._check_uhd_err(err, f"set_rx_antenna({config.antenna})")
        elif direction == StreamDirection.TX:
            tx_ant = config.antenna or "TX/RX"
            if self._py_uhd is not None:
                self._usrp.set_tx_antenna(tx_ant, config.channel)
            elif self._dll is not None and hasattr(self._dll, "uhd_usrp_set_tx_antenna"):
                err = self._dll.uhd_usrp_set_tx_antenna(self._usrp, tx_ant.encode("utf-8"), ctypes.c_size_t(config.channel))
                self._check_uhd_err(err, f"set_tx_antenna({tx_ant})")
        status = self._tx_status if direction == StreamDirection.TX else self._rx_status
        status.sample_rate_hz = actual_rate
        status.center_freq_hz = actual_freq
        status.bandwidth_hz = actual_bw
        status.gain_db = actual_gain
        return RadioConfig(
            center_freq_hz=actual_freq,
            sample_rate_hz=actual_rate,
            bandwidth_hz=actual_bw,
            gain_db=actual_gain,
            channel=config.channel,
            antenna=config.antenna,
        )

    def set_frequency(self, direction: StreamDirection, freq_hz: float, channel: int = 0) -> float:
        if self._py_uhd is not None:
            req = self._py_uhd.types.TuneRequest(freq_hz)
            if direction == StreamDirection.TX:
                self._usrp.set_tx_freq(req, channel)
                return float(self._usrp.get_tx_freq(channel))
            self._usrp.set_rx_freq(req, channel)
            return float(self._usrp.get_rx_freq(channel))

        req = _TuneRequest(
            target_freq=freq_hz,
            rf_freq_policy=UHD_TUNE_POLICY_AUTO,
            rf_freq=0.0,
            dsp_freq_policy=UHD_TUNE_POLICY_AUTO,
            dsp_freq=0.0,
            args=b"",
        )
        res = _TuneResult()
        if direction == StreamDirection.TX:
            err = self._dll.uhd_usrp_set_tx_freq(self._usrp, ctypes.byref(req), ctypes.c_size_t(channel), ctypes.byref(res))
            self._check_uhd_err(err, "set_tx_freq")
            out = ctypes.c_double()
            self._dll.uhd_usrp_get_tx_freq(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
            return float(out.value)
        err = self._dll.uhd_usrp_set_rx_freq(self._usrp, ctypes.byref(req), ctypes.c_size_t(channel), ctypes.byref(res))
        self._check_uhd_err(err, "set_rx_freq")
        out = ctypes.c_double()
        self._dll.uhd_usrp_get_rx_freq(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
        return float(out.value)

    def set_sample_rate(self, direction: StreamDirection, rate_hz: float, channel: int = 0) -> float:
        if self._py_uhd is not None:
            if direction == StreamDirection.TX:
                self._usrp.set_tx_rate(rate_hz, channel)
                return float(self._usrp.get_tx_rate(channel))
            self._usrp.set_rx_rate(rate_hz, channel)
            return float(self._usrp.get_rx_rate(channel))

        if direction == StreamDirection.TX:
            err = self._dll.uhd_usrp_set_tx_rate(self._usrp, ctypes.c_double(rate_hz), ctypes.c_size_t(channel))
            self._check_uhd_err(err, "set_tx_rate")
            out = ctypes.c_double()
            self._dll.uhd_usrp_get_tx_rate(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
            return float(out.value)
        err = self._dll.uhd_usrp_set_rx_rate(self._usrp, ctypes.c_double(rate_hz), ctypes.c_size_t(channel))
        self._check_uhd_err(err, "set_rx_rate")
        out = ctypes.c_double()
        self._dll.uhd_usrp_get_rx_rate(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
        return float(out.value)

    def set_bandwidth(self, direction: StreamDirection, bw_hz: float, channel: int = 0) -> float:
        if self._py_uhd is not None:
            if direction == StreamDirection.TX:
                self._usrp.set_tx_bandwidth(bw_hz, channel)
                return float(self._usrp.get_tx_bandwidth(channel))
            self._usrp.set_rx_bandwidth(bw_hz, channel)
            return float(self._usrp.get_rx_bandwidth(channel))

        if direction == StreamDirection.TX:
            err = self._dll.uhd_usrp_set_tx_bandwidth(self._usrp, ctypes.c_double(bw_hz), ctypes.c_size_t(channel))
            self._check_uhd_err(err, "set_tx_bandwidth")
            out = ctypes.c_double()
            self._dll.uhd_usrp_get_tx_bandwidth(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
            return float(out.value)
        err = self._dll.uhd_usrp_set_rx_bandwidth(self._usrp, ctypes.c_double(bw_hz), ctypes.c_size_t(channel))
        self._check_uhd_err(err, "set_rx_bandwidth")
        out = ctypes.c_double()
        self._dll.uhd_usrp_get_rx_bandwidth(self._usrp, ctypes.c_size_t(channel), ctypes.byref(out))
        return float(out.value)

    def set_gain(self, direction: StreamDirection, gain_db: float, channel: int = 0) -> float:
        if self._py_uhd is not None:
            if direction == StreamDirection.TX:
                self._usrp.set_tx_gain(gain_db, channel)
                return float(self._usrp.get_tx_gain(channel))
            self._usrp.set_rx_gain(gain_db, channel)
            return float(self._usrp.get_rx_gain(channel))

        if direction == StreamDirection.TX:
            err = self._dll.uhd_usrp_set_tx_gain(self._usrp, ctypes.c_double(gain_db), ctypes.c_size_t(channel), b"")
            self._check_uhd_err(err, "set_tx_gain")
            out = ctypes.c_double()
            self._dll.uhd_usrp_get_tx_gain(self._usrp, ctypes.c_size_t(channel), b"", ctypes.byref(out))
            return float(out.value)
        err = self._dll.uhd_usrp_set_rx_gain(self._usrp, ctypes.c_double(gain_db), ctypes.c_size_t(channel), b"")
        self._check_uhd_err(err, "set_rx_gain")
        out = ctypes.c_double()
        self._dll.uhd_usrp_get_rx_gain(self._usrp, ctypes.c_size_t(channel), b"", ctypes.byref(out))
        return float(out.value)

    def start_rx(self, channel: int = 0) -> None:
        if not self._is_open:
            raise RuntimeError("Device is not open.")
        if self._py_uhd is not None:
            st_args = self._py_uhd.usrp.StreamArgs("fc32", "sc16")
            st_args.channels = [channel]
            self._rx_streamer = self._usrp.get_rx_stream(st_args)
            cmd = self._py_uhd.types.StreamCMD(self._py_uhd.types.StreamMode.start_cont)
            cmd.stream_now = True
            self._rx_streamer.issue_stream_cmd(cmd)
        else:
            if not self._rx_streamer:
                rx_h = ctypes.c_void_p()
                self._check_uhd_err(self._dll.uhd_rx_streamer_make(ctypes.byref(rx_h)), "rx_streamer_make")
                ch = (ctypes.c_size_t * 1)(channel)
                sargs = _StreamArgs(b"fc32", b"sc16", b"", ch, 1)
                self._check_uhd_err(self._dll.uhd_usrp_get_rx_stream(self._usrp, ctypes.byref(sargs), rx_h), "get_rx_stream")
                self._rx_streamer = rx_h
                self._check_uhd_err(self._dll.uhd_rx_metadata_make(ctypes.byref(self._rx_meta)), "rx_metadata_make")
            cmd = _StreamCmd(UHD_STREAM_MODE_START_CONTINUOUS, 0, True, 0, 0.0)
            self._check_uhd_err(self._dll.uhd_rx_streamer_issue_stream_cmd(self._rx_streamer, ctypes.byref(cmd)), "issue_stream_cmd")
        self._rx_status.active = True

    def start_tx(self, channel: int = 0) -> None:
        if not self._is_open:
            raise RuntimeError("Device is not open.")
        if self._py_uhd is not None:
            st_args = self._py_uhd.usrp.StreamArgs("fc32", "sc16")
            st_args.channels = [channel]
            self._tx_streamer = self._usrp.get_tx_stream(st_args)
        else:
            if not self._tx_streamer:
                tx_h = ctypes.c_void_p()
                self._check_uhd_err(self._dll.uhd_tx_streamer_make(ctypes.byref(tx_h)), "tx_streamer_make")
                ch = (ctypes.c_size_t * 1)(channel)
                sargs = _StreamArgs(b"fc32", b"sc16", b"", ch, 1)
                self._check_uhd_err(self._dll.uhd_usrp_get_tx_stream(self._usrp, ctypes.byref(sargs), tx_h), "get_tx_stream")
                self._tx_streamer = tx_h
                self._check_uhd_err(self._dll.uhd_tx_metadata_make(ctypes.byref(self._tx_meta), False, 0, 0.0, False, False), "tx_metadata_make")
        self._tx_status.active = True

    def stop_rx(self) -> None:
        self._rx_status.active = False
        if self._rx_streamer is None:
            return
        try:
            if self._py_uhd is not None:
                cmd = self._py_uhd.types.StreamCMD(self._py_uhd.types.StreamMode.stop_cont)
                self._rx_streamer.issue_stream_cmd(cmd)
            else:
                cmd = _StreamCmd(UHD_STREAM_MODE_STOP_CONTINUOUS, 0, True, 0, 0.0)
                self._dll.uhd_rx_streamer_issue_stream_cmd(self._rx_streamer, ctypes.byref(cmd))
        except Exception as exc:
            self._rx_status.last_error = str(exc)

    def stop_tx(self) -> None:
        self._tx_status.active = False

    def send_samples(
        self,
        samples: np.ndarray,
        timeout_s: float = 1.0,
        start_of_burst: bool = False,
        end_of_burst: bool = False,
    ) -> int:
        if not self._tx_status.active or self._tx_streamer is None:
            raise RuntimeError("TX stream is not active.")
        buf = np.ascontiguousarray(samples, dtype=np.complex64)
        if self._py_uhd is not None:
            md = self._py_uhd.types.TXMetadata()
            md.start_of_burst = start_of_burst
            md.end_of_burst = end_of_burst
            sent = int(self._tx_streamer.send(buf[None, :], md, timeout_s))
            self._tx_status.samples_transferred += sent
            if sent < len(buf):
                self._tx_status.underruns += 1
            return sent

        tx_meta = self._tx_meta
        temp_meta = None
        if start_of_burst or end_of_burst:
            temp_meta = ctypes.c_void_p()
            self._check_uhd_err(
                self._dll.uhd_tx_metadata_make(
                    ctypes.byref(temp_meta),
                    False,
                    0,
                    0.0,
                    bool(start_of_burst),
                    bool(end_of_burst),
                ),
                "tx_metadata_make(burst)",
            )
            tx_meta = temp_meta

        try:
            ptrs = (ctypes.c_void_p * 1)(buf.ctypes.data)
            items_sent = ctypes.c_size_t(0)
            err = self._dll.uhd_tx_streamer_send(
                self._tx_streamer,
                ptrs,
                ctypes.c_size_t(len(buf)),
                ctypes.byref(tx_meta),
                ctypes.c_double(timeout_s),
                ctypes.byref(items_sent),
            )
            self._check_uhd_err(err, "tx_streamer_send")
            sent = int(items_sent.value)
            self._tx_status.samples_transferred += sent
            if sent < len(buf):
                self._tx_status.underruns += 1
            return sent
        finally:
            if temp_meta is not None:
                self._dll.uhd_tx_metadata_free(ctypes.byref(temp_meta))

    def send_burst(self, samples: np.ndarray, timeout_s: float = 1.0) -> int:
        """Send a complete RF burst with start_of_burst=True and end_of_burst=True."""
        return self.send_samples(samples, timeout_s=timeout_s, start_of_burst=True, end_of_burst=True)

    def recv_samples(self, num_samples: int, timeout_s: float = 0.5) -> Tuple[np.ndarray, bool]:
        if not self._rx_status.active or self._rx_streamer is None:
            raise RuntimeError("RX stream is not active.")
        buf = np.empty(num_samples, dtype=np.complex64)
        overflow = False
        if self._py_uhd is not None:
            md = self._py_uhd.types.RXMetadata()
            recvd = int(self._rx_streamer.recv(buf, md, timeout_s))
            if md.error_code == self._py_uhd.types.RXMetadataErrorCode.overflow:
                overflow = True
                self._rx_status.overflows += 1
            self._rx_status.samples_transferred += recvd
            return buf[:recvd], overflow

        ptrs = (ctypes.c_void_p * 1)(buf.ctypes.data)
        items_recvd = ctypes.c_size_t(0)
        err = self._dll.uhd_rx_streamer_recv(
            self._rx_streamer,
            ptrs,
            ctypes.c_size_t(num_samples),
            ctypes.byref(self._rx_meta),
            ctypes.c_double(timeout_s),
            False,
            ctypes.byref(items_recvd),
        )
        self._check_uhd_err(err, "rx_streamer_recv")
        err_code = ctypes.c_int(0)
        self._dll.uhd_rx_metadata_error_code(self._rx_meta, ctypes.byref(err_code))
        if err_code.value == 1:  # UHD_RX_METADATA_ERROR_CODE_TIMEOUT
            return buf[:0], False
        if err_code.value == 8:  # UHD_RX_METADATA_ERROR_CODE_OVERFLOW
            overflow = True
            self._rx_status.overflows += 1
        recvd = int(items_recvd.value)
        self._rx_status.samples_transferred += recvd
        return buf[:recvd], overflow

    def get_stream_status(self, direction: StreamDirection) -> StreamStatus:
        return self._tx_status if direction == StreamDirection.TX else self._rx_status

    def ping_connection(self) -> bool:
        if not self._is_open or self._usrp is None:
            return False
        try:
            if self._py_uhd is not None:
                _ = self._usrp.get_rx_rate(0)
                return True
            if self._dll is not None:
                out = ctypes.c_double()
                err = self._dll.uhd_usrp_get_rx_rate(self._usrp, ctypes.c_size_t(0), ctypes.byref(out))
                return err == 0
        except Exception:
            return False
        return self._is_open

    def close(self) -> None:
        self.stop_rx()
        self.stop_tx()
        if self._dll is not None and self._usrp is not None:
            try:
                if self._rx_streamer:
                    self._dll.uhd_rx_streamer_free(ctypes.byref(self._rx_streamer))
                if self._tx_streamer:
                    self._dll.uhd_tx_streamer_free(ctypes.byref(self._tx_streamer))
                if self._rx_meta:
                    self._dll.uhd_rx_metadata_free(ctypes.byref(self._rx_meta))
                if self._tx_meta:
                    self._dll.uhd_tx_metadata_free(ctypes.byref(self._tx_meta))
                self._dll.uhd_usrp_free(ctypes.byref(self._usrp))
            except Exception as exc:
                logger.warning("Error closing UHD handle: %s", exc)
        self._usrp = None
        self._rx_streamer = None
        self._tx_streamer = None
        self._is_open = False
