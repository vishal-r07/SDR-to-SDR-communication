"""RawSdrTransport: custom 500 kSps DBPSK Pilot+SYNC64 PHY transport over NI USRP-2900."""

from __future__ import annotations

import collections
import queue
import threading
import time
from typing import Any, Deque, Dict, List, Optional

import numpy as np

from backend.hardware.base import DriverType, RadioConfig, StreamDirection
from backend.hardware.manager import HardwareManager
from backend.modem.usrp_dbpsk import DEFAULT_SAMPLE_RATE, detect_and_decode, modulate_packet
from backend.veilx.config import ExecutionMode
from backend.veilx.transport.base import RadioTransport, ReceivedTransportFrame
from backend.veilx.transport.raw_frame import VEILXRawFrame, decode_veilx_raw_frame, encode_veilx_raw_frame


class RawSdrTransport(RadioTransport):
    """Physical USRP-2900 (or simulated fallback) custom DBPSK raw SDR transport."""

    def __init__(
        self,
        hw_manager: HardwareManager,
        mode: ExecutionMode = ExecutionMode.VEILX_SECURE_RAW_SDR,
        freq_hz: float = 866.0e6,
        tx_gain_db: float = 30.0,
        rx_gain_db: float = 30.0,
        include_simulated: bool = False,
    ):
        self.hw = hw_manager
        self.mode = mode
        self.freq_hz = freq_hz
        self.tx_gain_db = tx_gain_db
        self.rx_gain_db = rx_gain_db
        self.include_simulated = include_simulated

        self.tx_serial: Optional[str] = None
        self.rx_serial: Optional[str] = None
        self.tdd_single = False
        self.active = False

        self._seq = 1
        self._tx_lock = threading.RLock()
        self._rx_lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._decode_q: queue.Queue = queue.Queue(maxsize=12)
        self._rx_out: Deque[ReceivedTransportFrame] = collections.deque(maxlen=128)
        self._seen: Deque[tuple] = collections.deque(maxlen=256)
        self._recent_self: Dict[tuple, float] = {}
        self._mute_until = 0.0
        self._reset_ring = False

        self.tx_frames = 0
        self.rx_frames = 0
        self.crc_failures = 0
        self.overruns = 0
        self.last_snr_db: Optional[float] = None
        self.last_cfo_hz: Optional[float] = None
        self.last_sync: Optional[float] = None
        self._rx_thread: Optional[threading.Thread] = None
        self._dec_thread: Optional[threading.Thread] = None

    def start(self) -> None:
        devices = self.hw.discover_devices(include_simulated=self.include_simulated)
        uhd_serials = [d.serial for d in devices if d.driver == DriverType.UHD]
        if not uhd_serials and self.include_simulated:
            uhd_serials = [d.serial for d in devices if d.is_simulated]
        if not uhd_serials:
            raise RuntimeError("No NI USRP-2900 / UHD devices detected.")

        if len(uhd_serials) >= 2:
            self.tx_serial, self.rx_serial = uhd_serials[0], uhd_serials[1]
            self.tdd_single = False
            self.hw.connect(self.tx_serial, role="tx")
            self.hw.connect(self.rx_serial, role="rx")
        else:
            self.tx_serial = self.rx_serial = uhd_serials[0]
            self.tdd_single = True
            self.hw.connect(self.tx_serial, role="both")

        rx_dev = self.hw.get_rx_device()
        tx_dev = self.hw.get_tx_device()
        if rx_dev is not None:
            rx_dev.configure(
                StreamDirection.RX,
                RadioConfig(self.freq_hz, DEFAULT_SAMPLE_RATE, DEFAULT_SAMPLE_RATE, self.rx_gain_db, antenna="TX/RX"),
            )
            rx_dev.start_rx()
        if tx_dev is not None:
            tx_dev.configure(
                StreamDirection.TX,
                RadioConfig(self.freq_hz, DEFAULT_SAMPLE_RATE, DEFAULT_SAMPLE_RATE, self.tx_gain_db, antenna="TX/RX"),
            )
            tx_dev.start_tx()

        self._stop_evt.clear()
        self._dec_thread = threading.Thread(target=self._decode_loop, daemon=True, name="raw-sdr-decode")
        self._dec_thread.start()
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True, name="raw-sdr-rx")
        self._rx_thread.start()
        self.active = True

    def send_frame(self, payload: bytes, msg_type: int = 1, repeats: int = 1) -> int:
        tx_dev = self.hw.get_tx_device()
        if tx_dev is None or not self.active:
            raise RuntimeError("RawSdrTransport is not active.")
        now_ms = int(time.time() * 1000)
        with self._tx_lock:
            seq = self._seq
            self._seq = (self._seq % 65535) + 1
            raw_frame = encode_veilx_raw_frame(
                VEILXRawFrame(msg_type=msg_type, seq_id=seq, payload=payload, tx_timestamp_ms=now_ms)
            )
            if self.tdd_single:
                self._recent_self[(seq, raw_frame)] = time.monotonic() + 3.0
                self._mute_until = time.monotonic() + 0.30
                self._reset_ring = True

            pad = np.zeros(1024, dtype=np.complex64)
            pkt = np.concatenate([pad, modulate_packet(seq, raw_frame, amp=0.55), pad])
            for _ in range(max(1, repeats)):
                if hasattr(tx_dev, "send_burst"):
                    tx_dev.send_burst(pkt, timeout_s=1.0)
                else:
                    tx_dev.send_samples(pkt, timeout_s=1.0)
                if tx_dev.info.is_simulated:
                    try:
                        self._decode_q.put_nowait(
                            np.concatenate([np.zeros(4000, dtype=np.complex64), pkt, np.zeros(4000, dtype=np.complex64)])
                        )
                    except queue.Full:
                        pass
                if repeats > 1:
                    time.sleep(0.05)

            if self.tdd_single:
                self._mute_until = time.monotonic() + 0.12
                self._reset_ring = True

            self.tx_frames += 1
            return seq

    def _rx_loop(self) -> None:
        rx_dev = self.hw.get_rx_device()
        if rx_dev is None:
            return
        chunk_samps = 16384
        win_samps = int(0.30 * DEFAULT_SAMPLE_RATE)
        overlap_samps = 32768
        ring = np.zeros(0, dtype=np.complex64)
        discard = 32768

        while not self._stop_evt.is_set():
            try:
                chunk, overflow = rx_dev.recv_samples(chunk_samps, timeout_s=0.5)
            except Exception:
                break
            if overflow:
                self.overruns += 1
            if len(chunk) == 0:
                continue
            if discard > 0:
                drop = min(discard, len(chunk))
                discard -= drop
                chunk = chunk[drop:]
                if len(chunk) == 0:
                    continue
            if self.tdd_single:
                if self._reset_ring:
                    ring = np.zeros(0, dtype=np.complex64)
                    self._reset_ring = False
                if time.monotonic() < self._mute_until:
                    continue
            ring = np.concatenate([ring, chunk])
            if len(ring) >= win_samps:
                try:
                    self._decode_q.put_nowait(ring.copy())
                except queue.Full:
                    pass
                ring = ring[-overlap_samps:]

    def _decode_loop(self) -> None:
        rx_dev = self.hw.get_rx_device()
        prov = "SIMULATED" if (rx_dev is not None and rx_dev.info.is_simulated) else "MEASURED"
        serial = self.rx_serial or "UNKNOWN"

        while not self._stop_evt.is_set():
            try:
                win = self._decode_q.get(timeout=0.25)
            except queue.Empty:
                continue
            pkts = detect_and_decode(win, sample_rate=DEFAULT_SAMPLE_RATE)
            now_m = time.monotonic()
            for p in pkts:
                key = (p["seq"], p["payload"])
                if key in self._recent_self and now_m < self._recent_self[key]:
                    continue
                if key in self._seen:
                    continue
                self._seen.append(key)

                vx = decode_veilx_raw_frame(p["payload"])
                if vx is None:
                    self.crc_failures += 1
                    continue

                snr = round(float(p["snr_db"]), 1)
                cfo = round(float(p["cfo_hz"]), 1)
                sync = round(float(p["sync_corr"]), 3)
                self.rx_frames += 1
                self.last_snr_db = snr
                self.last_cfo_hz = cfo
                self.last_sync = sync

                with self._rx_lock:
                    self._rx_out.append(
                        ReceivedTransportFrame(
                            payload=vx.payload,
                            provenance=prov,
                            radio_mode=self.mode,
                            radio_mode_label=self.mode_label,
                            device_serial=serial,
                            tx_timestamp_ms=vx.tx_timestamp_ms,
                            rx_timestamp_ms=int(time.time() * 1000),
                            snr_db=snr,
                            cfo_hz=cfo,
                            sync_corr=sync,
                            crc_ok=True,
                            extra={"msg_type": vx.msg_type, "seq_id": vx.seq_id},
                        )
                    )

    def poll_received(self, max_items: int = 16) -> List[ReceivedTransportFrame]:
        out: List[ReceivedTransportFrame] = []
        with self._rx_lock:
            while self._rx_out and len(out) < max_items:
                out.append(self._rx_out.popleft())
        return out

    def get_metrics(self) -> Dict[str, Any]:
        rx_dev = self.hw.get_rx_device()
        prov = "SIMULATED" if (rx_dev is not None and rx_dev.info.is_simulated) else "MEASURED"
        return {
            "active": self.active,
            "mode": self.mode.value,
            "mode_label": self.mode_label,
            "provenance": prov,
            "tx_serial": self.tx_serial,
            "rx_serial": self.rx_serial,
            "tdd_single": self.tdd_single,
            "freq_mhz": round(self.freq_hz / 1e6, 3),
            "sample_rate_ksps": DEFAULT_SAMPLE_RATE / 1e3,
            "tx_frames": self.tx_frames,
            "rx_frames": self.rx_frames,
            "crc_failures": self.crc_failures,
            "overruns": self.overruns,
            "last_snr_db": self.last_snr_db,
            "last_cfo_hz": self.last_cfo_hz,
            "last_sync": self.last_sync,
        }

    def close(self) -> None:
        self.active = False
        self._stop_evt.set()
        if self._rx_thread and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=2.0)
        if self._dec_thread and self._dec_thread.is_alive():
            self._dec_thread.join(timeout=2.0)
        rx_dev = self.hw.get_rx_device()
        tx_dev = self.hw.get_tx_device()
        if rx_dev:
            try:
                rx_dev.stop_rx()
            except Exception:
                pass
        if tx_dev:
            try:
                tx_dev.stop_tx()
            except Exception:
                pass
