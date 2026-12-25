"""NI USRP-2900 Wireless Link Service: 1-USRP TDD, 2-USRP, TX-only, and RX-only messaging."""

from __future__ import annotations

import collections
from datetime import datetime
import logging
import queue
import threading
import time
from typing import Any, Dict, List, Optional

import numpy as np

from backend.hardware.base import DriverType, RadioConfig, StreamDirection
from backend.hardware.manager import HardwareManager
from backend.modem.usrp_dbpsk import DEFAULT_SAMPLE_RATE, detect_and_decode, modulate_packet

logger = logging.getLogger("sdr.usrp_link")


class USRPWirelessLinkService:
    """High-reliability NI USRP-2900 wireless chat/link service matching 1_both_tx_rx/dashboard.py."""

    def __init__(self, hw_manager: HardwareManager):
        self.hw = hw_manager
        self.role: str = "both"
        self.tx_serial: Optional[str] = None
        self.rx_serial: Optional[str] = None
        self.freq_hz: float = 866.0e6
        self.tx_gain: float = 30.0
        self.rx_gain: float = 30.0

        self.status: str = "offline"
        self.error: Optional[str] = None
        self.tdd_single: bool = False
        self.overruns: int = 0
        self.sent_count: int = 0
        self.rx_count: int = 0
        self.last_snr_db: Optional[float] = None
        self.last_cfo_hz: Optional[float] = None
        self.last_sync: Optional[float] = None

        self._seq: int = 1
        self._sent_log: collections.deque = collections.deque(maxlen=200)
        self._rx_log: collections.deque = collections.deque(maxlen=200)
        self._seen_keys: set = set()
        self._recent_self_sent: Dict[tuple, float] = {}

        self._lock = threading.RLock()
        self._tx_lock = threading.RLock()
        self._stop_event = threading.Event()
        self._decode_queue: queue.Queue = queue.Queue(maxsize=12)
        self._mute_rx_until: float = 0.0
        self._reset_rx_ring: bool = False

        self._rx_thread: Optional[threading.Thread] = None
        self._decode_thread: Optional[threading.Thread] = None

    def start(
        self,
        role: str = "both",
        tx_serial: str = "auto",
        rx_serial: str = "auto",
        freq_mhz: float = 866.0,
        tx_gain: float = 30.0,
        rx_gain: float = 30.0,
        include_simulated: bool = False,
    ) -> Dict[str, Any]:
        if role not in ("both", "tx", "rx"):
            raise ValueError("role must be 'both', 'tx', or 'rx'")

        self.stop()
        with self._lock:
            self.role = role
            self.freq_hz = float(np.clip(freq_mhz * 1e6, 70e6, 6000e6))
            self.tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
            self.rx_gain = float(np.clip(rx_gain, 0.0, 70.0))
            self.status = "starting"
            self.error = None
            self._stop_event.clear()
            while not self._decode_queue.empty():
                try:
                    self._decode_queue.get_nowait()
                except queue.Empty:
                    break

        try:
            devices = self.hw.discover_devices(include_simulated=include_simulated)
            uhd_serials = [d.serial for d in devices if d.driver == DriverType.UHD]
            if not uhd_serials and include_simulated:
                uhd_serials = [d.serial for d in devices if d.is_simulated]

            if not uhd_serials:
                raise RuntimeError("No NI USRP-2900 / UHD devices detected. Plug in USB 3.0 and click Start Link.")

            chosen_tx: Optional[str] = None
            chosen_rx: Optional[str] = None
            tdd = False

            if role == "both":
                if tx_serial != "auto" and rx_serial != "auto":
                    chosen_tx = tx_serial
                    chosen_rx = rx_serial
                    tdd = chosen_tx == chosen_rx
                elif len(uhd_serials) >= 2:
                    if "31EEB00" in uhd_serials and "31EEB09" in uhd_serials:
                        chosen_tx, chosen_rx = "31EEB00", "31EEB09"
                    else:
                        chosen_tx, chosen_rx = uhd_serials[0], uhd_serials[1]
                    tdd = False
                else:
                    chosen_tx = chosen_rx = uhd_serials[0]
                    tdd = True
            elif role == "tx":
                chosen_tx = uhd_serials[0] if tx_serial == "auto" else tx_serial
                tdd = False
            else:
                chosen_rx = uhd_serials[0] if rx_serial == "auto" else rx_serial
                tdd = False

            # Connect via HardwareManager
            if role == "both" and tdd and chosen_tx is not None:
                self.hw.connect(chosen_tx, role="both")
            else:
                if chosen_rx is not None:
                    self.hw.connect(chosen_rx, role="rx")
                if chosen_tx is not None:
                    self.hw.connect(chosen_tx, role="tx")

            self.tx_serial = chosen_tx
            self.rx_serial = chosen_rx
            self.tdd_single = tdd

            self._apply_radio_settings(self.freq_hz, self.tx_gain, self.rx_gain)

            rx_dev = self.hw.get_rx_device()
            if rx_dev is not None:
                rx_dev.start_rx()
                self._decode_thread = threading.Thread(target=self._decode_loop, daemon=True, name="usrp-link-decode")
                self._decode_thread.start()
                self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True, name="usrp-link-rx")
                self._rx_thread.start()

            tx_dev = self.hw.get_tx_device()
            if tx_dev is not None:
                tx_dev.start_tx()

            self.status = "online"
            return self.snapshot()
        except Exception as exc:
            self.status = "error"
            self.error = str(exc)
            raise

    def _apply_radio_settings(self, freq_hz: float, tx_gain: float, rx_gain: float) -> None:
        freq_hz = float(np.clip(freq_hz, 70e6, 6000e6))
        tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
        rx_gain = float(np.clip(rx_gain, 0.0, 70.0))

        with self._tx_lock:
            rx_dev = self.hw.get_rx_device()
            tx_dev = self.hw.get_tx_device()
            if rx_dev is not None:
                rx_dev.configure(
                    StreamDirection.RX,
                    RadioConfig(
                        center_freq_hz=freq_hz,
                        sample_rate_hz=DEFAULT_SAMPLE_RATE,
                        bandwidth_hz=DEFAULT_SAMPLE_RATE,
                        gain_db=rx_gain,
                        antenna="TX/RX",
                    ),
                )
            if tx_dev is not None:
                tx_dev.configure(
                    StreamDirection.TX,
                    RadioConfig(
                        center_freq_hz=freq_hz,
                        sample_rate_hz=DEFAULT_SAMPLE_RATE,
                        bandwidth_hz=DEFAULT_SAMPLE_RATE,
                        gain_db=tx_gain,
                        antenna="TX/RX",
                    ),
                )
            self.freq_hz = freq_hz
            self.tx_gain = tx_gain
            self.rx_gain = rx_gain

    def update_config(self, freq_mhz: float, tx_gain: float, rx_gain: float) -> Dict[str, Any]:
        if self.status != "online":
            self.freq_hz = float(np.clip(freq_mhz * 1e6, 70e6, 6000e6))
            self.tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
            self.rx_gain = float(np.clip(rx_gain, 0.0, 70.0))
            return self.snapshot()
        self._apply_radio_settings(freq_mhz * 1e6, tx_gain, rx_gain)
        return self.snapshot()

    def send_message(self, message: str, repeats: int = 3) -> Dict[str, Any]:
        tx_dev = self.hw.get_tx_device()
        if tx_dev is None or self.role == "rx":
            raise RuntimeError("Transmit is disabled in RX-only mode")
        if self.status != "online":
            raise RuntimeError(f"Radios not online (status={self.status})")
        payload = message.encode("utf-8")
        if not payload:
            raise ValueError("Message cannot be empty")
        if len(payload) > 1024:
            raise ValueError("Message too long (max 1024 bytes)")

        pad_head = np.zeros(1024, dtype=np.complex64)
        pad_tail = np.zeros(1024, dtype=np.complex64)
        repeats = max(1, min(10, int(repeats)))

        with self._tx_lock:
            with self._lock:
                seq = self._seq
                self._seq = (self._seq % 65535) + 1
                if self.tdd_single:
                    self._recent_self_sent[(seq, payload)] = time.monotonic() + 4.0
                    self._mute_rx_until = time.monotonic() + 1.0
                    self._reset_rx_ring = True

            pkt = np.concatenate([pad_head, modulate_packet(seq, payload, amp=0.55), pad_tail])
            for _ in range(repeats):
                if hasattr(tx_dev, "send_burst"):
                    tx_dev.send_burst(pkt, timeout_s=1.0)
                else:
                    tx_dev.send_samples(pkt, timeout_s=1.0)
                time.sleep(0.06)

            if self.tdd_single:
                with self._lock:
                    self._mute_rx_until = time.monotonic() + 0.15
                    self._reset_rx_ring = True

        entry = {
            "seq": seq,
            "time": datetime.now().strftime("%H:%M:%S"),
            "msg": message,
            "bytes": len(payload),
            "freq_mhz": round(self.freq_hz / 1e6, 3),
            "tx_gain": self.tx_gain,
            "repeats": repeats,
        }
        with self._lock:
            self.sent_count += 1
            self._sent_log.append(entry)
        return entry

    def clear_logs(self) -> None:
        with self._lock:
            self._sent_log.clear()
            self._rx_log.clear()
            self._seen_keys.clear()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "role": self.role,
                "tdd_single": self.tdd_single,
                "status": self.status,
                "error": self.error,
                "tx_serial": self.tx_serial or ("remote" if self.role == "rx" else None),
                "rx_serial": self.rx_serial or ("remote" if self.role == "tx" else None),
                "sample_rate_ksps": DEFAULT_SAMPLE_RATE / 1e3,
                "freq_mhz": round(self.freq_hz / 1e6, 3),
                "tx_gain": self.tx_gain,
                "rx_gain": self.rx_gain,
                "overruns": self.overruns,
                "sent_count": self.sent_count,
                "rx_count": self.rx_count,
                "last_snr_db": self.last_snr_db,
                "last_cfo_hz": self.last_cfo_hz,
                "last_sync": self.last_sync,
                "sent": list(self._sent_log),
                "received": list(self._rx_log),
            }

    def _rx_loop(self) -> None:
        chunk_samps = 16384
        window_samps = int(0.35 * DEFAULT_SAMPLE_RATE)
        overlap_samps = 40960
        ring = np.zeros(0, dtype=np.complex64)
        discard_remaining = 32768

        rx_dev = self.hw.get_rx_device()
        if rx_dev is None:
            return

        while not self._stop_event.is_set():
            try:
                chunk, overflow = rx_dev.recv_samples(chunk_samps, timeout_s=0.5)
            except Exception as exc:
                if not self._stop_event.is_set():
                    logger.warning("USRP link RX error: %s", exc)
                break

            if overflow:
                with self._lock:
                    self.overruns += 1
            if len(chunk) == 0:
                continue

            if discard_remaining > 0:
                drop = min(discard_remaining, len(chunk))
                discard_remaining -= drop
                chunk = chunk[drop:]
                if len(chunk) == 0:
                    continue

            if self.tdd_single:
                now_m = time.monotonic()
                if self._reset_rx_ring:
                    ring = np.zeros(0, dtype=np.complex64)
                    self._reset_rx_ring = False
                if now_m < self._mute_rx_until:
                    continue

            ring = np.concatenate([ring, chunk])
            if len(ring) >= window_samps:
                try:
                    self._decode_queue.put_nowait(ring.copy())
                except queue.Full:
                    pass
                ring = ring[-overlap_samps:]

    def _decode_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                win = self._decode_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            pkts = detect_and_decode(win, sample_rate=DEFAULT_SAMPLE_RATE)
            if not pkts:
                continue
            now = datetime.now().strftime("%H:%M:%S")
            now_m = time.monotonic()
            with self._lock:
                for p in pkts:
                    key = (p["seq"], p["payload"])
                    if key in self._recent_self_sent and now_m < self._recent_self_sent[key]:
                        continue
                    if key in self._seen_keys:
                        continue
                    self._seen_keys.add(key)
                    if len(self._seen_keys) > 500:
                        self._seen_keys.clear()
                    text = p["payload"].decode("utf-8", errors="replace")
                    snr = round(float(p["snr_db"]), 1)
                    cfo = round(float(p["cfo_hz"]), 1)
                    sync_val = round(float(p["sync_corr"]), 3)
                    self.rx_count += 1
                    self.last_snr_db = snr
                    self.last_cfo_hz = cfo
                    self.last_sync = sync_val
                    self._rx_log.append(
                        {
                            "seq": p["seq"],
                            "time": now,
                            "msg": text,
                            "bytes": len(p["payload"]),
                            "snr_db": snr,
                            "cfo_hz": cfo,
                            "sync_corr": sync_val,
                            "freq_mhz": round(self.freq_hz / 1e6, 3),
                        }
                    )

    def stop(self) -> None:
        self._stop_event.set()
        if self._rx_thread is not None and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=2.0)
        if self._decode_thread is not None and self._decode_thread.is_alive():
            self._decode_thread.join(timeout=2.0)
        rx_dev = self.hw.get_rx_device()
        if rx_dev is not None:
            try:
                rx_dev.stop_rx()
            except Exception:
                pass
        tx_dev = self.hw.get_tx_device()
        if tx_dev is not None:
            try:
                tx_dev.stop_tx()
            except Exception:
                pass
        self.status = "offline"
