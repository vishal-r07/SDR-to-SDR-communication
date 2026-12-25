"""Receiver service: continuous IQ capture, demodulation, packet decoding, and file reconstruction."""

from __future__ import annotations

import base64
import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
import numpy as np

from backend.dsp.metrics import compute_signal_metrics
from backend.hardware.base import StreamDirection
from backend.hardware.manager import HardwareManager
from backend.modem import create_modem
from backend.modem.base import ModemConfig
from backend.packet.chunker import FileChunk, FileReassembler
from backend.packet.protocol import Packet, PayloadType, SequenceTracker

logger = logging.getLogger("sdr.receiver")


@dataclass
class RxTelemetry:
    status: str = "idle"  # idle | receiving | error
    signal_detected: bool = False
    received_packets: int = 0
    valid_packets: int = 0
    invalid_packets: int = 0
    crc_failures: int = 0
    duplicate_packets: int = 0
    missing_sequences: List[int] = field(default_factory=list)
    rssi_dbfs: Optional[float] = None
    noise_floor_dbfs: Optional[float] = None
    snr_db: Optional[float] = None
    cfo_hz_est: Optional[float] = None
    overflows: int = 0
    reconstructed_bytes: int = 0
    last_error: Optional[str] = None
    spectrum_freqs_hz: List[float] = field(default_factory=list)
    spectrum_db: List[float] = field(default_factory=list)
    waveform_i: List[float] = field(default_factory=list)
    waveform_q: List[float] = field(default_factory=list)
    constellation: List[Dict[str, float]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "signal_detected": self.signal_detected,
            "received_packets": self.received_packets,
            "valid_packets": self.valid_packets,
            "invalid_packets": self.invalid_packets,
            "crc_failures": self.crc_failures,
            "duplicate_packets": self.duplicate_packets,
            "missing_sequences": self.missing_sequences[:50],
            "rssi_dbfs": self.rssi_dbfs,
            "noise_floor_dbfs": self.noise_floor_dbfs,
            "snr_db": self.snr_db,
            "cfo_hz_est": self.cfo_hz_est,
            "overflows": self.overflows,
            "reconstructed_bytes": self.reconstructed_bytes,
            "last_error": self.last_error,
            "spectrum_freqs_hz": self.spectrum_freqs_hz,
            "spectrum_db": self.spectrum_db,
            "waveform_i": self.waveform_i,
            "waveform_q": self.waveform_q,
            "constellation": self.constellation,
        }


class ReceiverService:
    """Continuous RX IQ capture, demodulation, and packet/file reconstruction service."""

    def __init__(self, hw_manager: HardwareManager):
        self.hw = hw_manager
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.telemetry = RxTelemetry()
        self._seq_tracker = SequenceTracker()
        self._file_reasm = FileReassembler()
        self._packets_log: List[Dict[str, Any]] = []
        self._reconstructed_text_chunks: List[bytes] = []
        self._reconstructed_binary_chunks: List[bytes] = []
        self._reconstructed_files: Dict[str, Dict[str, Any]] = {}
        self._telemetry_cb: Optional[Callable[[Dict[str, Any]], None]] = None
        self._packet_cb: Optional[Callable[[Dict[str, Any]], None]] = None

    def set_callbacks(
        self,
        telemetry_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
        packet_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self._telemetry_cb = telemetry_cb
        self._packet_cb = packet_cb

    def reset_session(self) -> None:
        with self._lock:
            self._seq_tracker.reset()
            self._file_reasm.reset()
            self._packets_log.clear()
            self._reconstructed_text_chunks.clear()
            self._reconstructed_binary_chunks.clear()
            self._reconstructed_files.clear()
            prev_status = self.telemetry.status
            self.telemetry = RxTelemetry(status=prev_status)

    def start(self, modem_cfg: ModemConfig) -> None:
        rx_dev = self.hw.get_rx_device()
        if rx_dev is None:
            raise RuntimeError("No RX SDR device connected and assigned.")
        if not rx_dev.is_connected():
            raise RuntimeError("RX SDR device is disconnected.")

        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self.telemetry.status = "receiving"
            self.telemetry.last_error = None
            self._thread = threading.Thread(
                target=self._rx_worker,
                args=(modem_cfg,),
                daemon=True,
                name="sdr-rx-worker",
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)
        rx_dev = self.hw.get_rx_device()
        if rx_dev:
            try:
                rx_dev.stop_rx()
            except Exception:
                pass
        self.telemetry.status = "idle"
        if self._telemetry_cb:
            try:
                self._telemetry_cb(self.telemetry.to_dict())
            except Exception:
                pass

    def _rx_worker(self, modem_cfg: ModemConfig) -> None:
        rx_dev = self.hw.get_rx_device()
        if rx_dev is None:
            self.telemetry.status = "error"
            self.telemetry.last_error = "RX device missing."
            return

        modem = create_modem(modem_cfg)
        ring = np.zeros(0, dtype=np.complex64)
        max_ring = int(modem_cfg.sample_rate_hz * 0.5)  # 0.5s rolling window
        block_size = 32768

        try:
            rx_dev.start_rx()
            while not self._stop_event.is_set():
                iq, overflow = rx_dev.recv_samples(block_size, timeout_s=0.25)
                if overflow:
                    self.telemetry.overflows = rx_dev.get_stream_status(StreamDirection.RX).overflows
                if len(iq) == 0:
                    continue

                # Update live RF metrics from real captured IQ
                metrics = compute_signal_metrics(iq, modem_cfg.sample_rate_hz)
                self.telemetry.signal_detected = bool(metrics["signal_detected"])
                self.telemetry.rssi_dbfs = metrics["rssi_dbfs"]
                self.telemetry.noise_floor_dbfs = metrics["noise_floor_dbfs"]
                self.telemetry.snr_db = metrics["snr_db"]
                self.telemetry.spectrum_freqs_hz = metrics["spectrum_freqs_hz"]
                self.telemetry.spectrum_db = metrics["spectrum_db"]
                self.telemetry.waveform_i = metrics["waveform_i"]
                self.telemetry.waveform_q = metrics["waveform_q"]
                if metrics["constellation"]:
                    self.telemetry.constellation = metrics["constellation"]

                # Only run full demodulator when energy is above noise floor or buffer has residual
                ring = np.concatenate([ring, iq])
                if len(ring) > max_ring:
                    ring = ring[-max_ring:]

                env_ring = np.abs(ring)
                med_env = float(np.median(env_ring)) if len(env_ring) else 0.0
                if self.telemetry.signal_detected or float(np.max(env_ring)) > max(0.05, med_env * 2.5):
                    demod = modem.demodulate(ring)
                    if demod.cfo_hz_est is not None:
                        self.telemetry.cfo_hz_est = demod.cfo_hz_est
                    if demod.constellation_points:
                        self.telemetry.constellation = demod.constellation_points

                    if demod.crc_failures > 0:
                        self.telemetry.crc_failures += demod.crc_failures
                        self.telemetry.invalid_packets += demod.crc_failures
                        self.telemetry.received_packets += demod.crc_failures

                    if demod.packets:
                        for pkt in demod.packets:
                            self._handle_decoded_packet(pkt)
                        # Advance ring buffer only past consumed samples so partial trailing packets are preserved
                        if demod.consumed_samples > 0:
                            ring = ring[demod.consumed_samples :]
                        else:
                            ring = np.zeros(0, dtype=np.complex64)

                if self._telemetry_cb:
                    try:
                        self._telemetry_cb(self.telemetry.to_dict())
                    except Exception:
                        pass
                time.sleep(0.01)
        except Exception as exc:
            logger.exception("RX worker failure: %s", exc)
            self.telemetry.status = "error"
            self.telemetry.last_error = str(exc)
        finally:
            try:
                rx_dev.stop_rx()
            except Exception:
                pass

    def _handle_decoded_packet(self, pkt: Packet) -> None:
        with self._lock:
            self.telemetry.received_packets += 1
            self.telemetry.valid_packets += 1
            is_new = self._seq_tracker.record(pkt.seq_id)
            self.telemetry.duplicate_packets = self._seq_tracker.duplicates
            self.telemetry.missing_sequences = self._seq_tracker.missing_sequences()

            entry = {
                "timestamp": time.time(),
                "seq_id": pkt.seq_id,
                "payload_type": pkt.payload_type.name,
                "length": len(pkt.payload),
                "crc_valid": pkt.crc_valid,
                "duplicate": not is_new,
                "preview": pkt.payload[:64].decode("utf-8", errors="replace") if pkt.payload_type == PayloadType.TEXT else pkt.payload[:32].hex(),
            }
            self._packets_log.append(entry)
            if len(self._packets_log) > 500:
                self._packets_log = self._packets_log[-500:]

            if is_new:
                if pkt.payload_type == PayloadType.TEXT:
                    self._reconstructed_text_chunks.append(pkt.payload)
                    self.telemetry.reconstructed_bytes += len(pkt.payload)
                elif pkt.payload_type == PayloadType.BINARY:
                    self._reconstructed_binary_chunks.append(pkt.payload)
                    self.telemetry.reconstructed_bytes += len(pkt.payload)
                elif pkt.payload_type == PayloadType.FILE_CHUNK:
                    try:
                        chunk = FileChunk.unpack(pkt.payload)
                        rf = self._file_reasm.add_chunk(chunk)
                        self.telemetry.reconstructed_bytes += len(chunk.data)
                        self._reconstructed_files[rf.transfer_id] = {
                            "transfer_id": rf.transfer_id,
                            "filename": rf.filename,
                            "total_chunks": rf.total_chunks,
                            "received_chunks": rf.received_chunks,
                            "total_size": rf.total_size,
                            "expected_sha256": rf.expected_sha256,
                            "actual_sha256": rf.actual_sha256,
                            "integrity_ok": rf.integrity_ok,
                            "complete": rf.complete,
                            "data_base64": base64.b64encode(rf.data).decode("ascii") if rf.data is not None else None,
                        }
                    except Exception as exc:
                        logger.warning("Failed to unpack FILE_CHUNK: %s", exc)

        if self._packet_cb:
            try:
                self._packet_cb(entry)
            except Exception:
                pass

    def get_packets_and_reconstruction(self) -> Dict[str, Any]:
        with self._lock:
            text_bytes = b"".join(self._reconstructed_text_chunks)
            bin_bytes = b"".join(self._reconstructed_binary_chunks)
            return {
                "packets": list(self._packets_log[::-1]),
                "reconstructed_text": text_bytes.decode("utf-8", errors="replace"),
                "reconstructed_text_sha256": hashlib.sha256(text_bytes).hexdigest() if text_bytes else None,
                "reconstructed_binary_hex": bin_bytes.hex(),
                "reconstructed_binary_sha256": hashlib.sha256(bin_bytes).hexdigest() if bin_bytes else None,
                "files": list(self._reconstructed_files.values()),
            }
