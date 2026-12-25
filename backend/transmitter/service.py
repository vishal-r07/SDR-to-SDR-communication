"""Transmitter service: packetizes user payloads, modulates IQ, and streams to TX SDR."""

from __future__ import annotations

import base64
import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
import numpy as np

from backend.hardware.base import StreamDirection
from backend.hardware.manager import HardwareManager
from backend.modem import create_modem
from backend.modem.base import ModemConfig
from backend.packet.chunker import chunk_file_bytes
from backend.packet.protocol import MAX_PAYLOAD_LEN, PacketCodec, PayloadType

logger = logging.getLogger("sdr.transmitter")


@dataclass
class TxTelemetry:
    status: str = "idle"  # idle | armed | transmitting | completed | error
    progress_pct: float = 0.0
    packets_transmitted: int = 0
    bytes_transmitted: int = 0
    data_rate_bps: float = 0.0
    elapsed_s: float = 0.0
    underruns: int = 0
    last_error: Optional[str] = None
    waveform_preview_i: List[float] = field(default_factory=list)
    waveform_preview_q: List[float] = field(default_factory=list)
    last_sha256: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "progress_pct": round(self.progress_pct, 1),
            "packets_transmitted": self.packets_transmitted,
            "bytes_transmitted": self.bytes_transmitted,
            "data_rate_bps": round(self.data_rate_bps, 1),
            "elapsed_s": round(self.elapsed_s, 3),
            "underruns": self.underruns,
            "last_error": self.last_error,
            "waveform_preview_i": self.waveform_preview_i,
            "waveform_preview_q": self.waveform_preview_q,
            "last_sha256": self.last_sha256,
        }


def parse_binary_input(mode: str, raw_text: str) -> bytes:
    """Strictly parse hex, base64, or byte-array input; reject invalid input."""
    text = raw_text.strip()
    if not text:
        raise ValueError("Binary input cannot be empty.")
    m = mode.lower()
    if m == "hex":
        cleaned = text.replace(" ", "").replace("0x", "").replace(",", "")
        if len(cleaned) % 2 != 0:
            raise ValueError("Hex input must have an even number of hex digits.")
        try:
            return bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid hexadecimal input: {exc}") from exc
    if m == "base64":
        try:
            return base64.b64decode(text, validate=True)
        except Exception as exc:
            raise ValueError(f"Invalid Base64 input: {exc}") from exc
    if m in ("bytes", "byte_array"):
        parts = [p.strip() for p in text.replace("[", "").replace("]", "").split(",") if p.strip()]
        vals: List[int] = []
        for p in parts:
            v = int(p, 0)
            if not (0 <= v <= 255):
                raise ValueError(f"Byte value {v} out of range 0..255.")
            vals.append(v)
        return bytes(vals)
    raise ValueError(f"Unsupported binary input format '{mode}'. Use 'hex', 'base64', or 'byte_array'.")


class TransmitterService:
    """Threaded TX streamer with RF safety enforcement."""

    def __init__(self, hw_manager: HardwareManager):
        self.hw = hw_manager
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.telemetry = TxTelemetry()
        self._telemetry_cb: Optional[Callable[[Dict[str, Any]], None]] = None
        self._seq_counter = 0

    def set_telemetry_callback(self, cb: Callable[[Dict[str, Any]], None]) -> None:
        self._telemetry_cb = cb

    def _emit(self) -> None:
        if self._telemetry_cb:
            try:
                self._telemetry_cb(self.telemetry.to_dict())
            except Exception:
                pass

    def arm(self, armed: bool) -> Dict[str, Any]:
        if armed:
            ok, msg = self.hw.safety.is_rf_path_safe()
            tx_dev = self.hw.get_tx_device()
            if tx_dev is not None and not tx_dev.info.is_simulated and not ok:
                raise RuntimeError(f"Cannot arm physical TX: {msg}")
        self.hw.safety.armed = armed
        self.telemetry.status = "armed" if armed else "idle"
        self._emit()
        return {"armed": armed, "status": self.telemetry.status}

    def _next_seq(self) -> int:
        s = self._seq_counter
        self._seq_counter = (self._seq_counter + 1) & 0xFFFFFFFF
        return s

    def _ensure_tx_ready(self) -> None:
        tx_dev = self.hw.get_tx_device()
        if tx_dev is None:
            raise RuntimeError("No TX SDR device connected and assigned.")
        if not tx_dev.is_connected():
            raise RuntimeError("TX SDR device is disconnected.")
        if not tx_dev.info.is_simulated:
            ok, msg = self.hw.safety.is_rf_path_safe()
            if not ok:
                raise RuntimeError(f"RF Safety check failed: {msg}")
            if not self.hw.safety.armed:
                raise RuntimeError("Transmitter is not armed. Arm transmitter before transmitting.")

    def transmit_frames(
        self,
        frames: List[bytes],
        modem_cfg: ModemConfig,
        inter_packet_ms: float = 20.0,
        raw_byte_count: int = 0,
        sha256_hex: Optional[str] = None,
    ) -> None:
        self._ensure_tx_ready()
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("Transmitter is already busy.")
            self._stop_event.clear()
            modem = create_modem(modem_cfg)
            self.telemetry = TxTelemetry(
                status="transmitting",
                progress_pct=0.0,
                last_sha256=sha256_hex,
            )
            self._thread = threading.Thread(
                target=self._tx_worker,
                args=(frames, modem, modem_cfg, inter_packet_ms, raw_byte_count),
                daemon=True,
                name="sdr-tx-worker",
            )
            self._thread.start()

    def _tx_worker(
        self,
        frames: List[bytes],
        modem,
        modem_cfg: ModemConfig,
        inter_packet_ms: float,
        raw_byte_count: int,
    ) -> None:
        tx_dev = self.hw.get_tx_device()
        if tx_dev is None:
            self.telemetry.status = "error"
            self.telemetry.last_error = "TX device missing."
            self._emit()
            return

        t0 = time.monotonic()
        try:
            tx_dev.start_tx()
            total = max(1, len(frames))
            gap_samples = int((inter_packet_ms / 1000.0) * modem_cfg.sample_rate_hz)
            silence = np.zeros(max(64, gap_samples), dtype=np.complex64)

            for idx, frame in enumerate(frames):
                if self._stop_event.is_set():
                    break
                iq = modem.modulate(frame)
                if idx == 0:
                    step = max(1, len(iq) // 128)
                    prev = iq[::step][:128]
                    self.telemetry.waveform_preview_i = [round(float(z.real), 4) for z in prev]
                    self.telemetry.waveform_preview_q = [round(float(z.imag), 4) for z in prev]

                # Stream in 16k-sample chunks (with burst start/end markers for UHD TDD switching)
                if hasattr(tx_dev, "send_burst") and len(iq) <= 65536:
                    pad = np.zeros(1024, dtype=np.complex64)
                    with self.hw.tx_lock:
                        tx_dev.send_burst(np.concatenate([pad, iq, pad]))
                else:
                    chunk_sz = 16384
                    for off in range(0, len(iq), chunk_sz):
                        if self._stop_event.is_set():
                            break
                        tx_dev.send_samples(iq[off : off + chunk_sz])
                    tx_dev.send_samples(silence)
                if inter_packet_ms > 0 and hasattr(tx_dev, "send_burst"):
                    time.sleep(inter_packet_ms / 1000.0)

                self.telemetry.packets_transmitted = idx + 1
                self.telemetry.progress_pct = ((idx + 1) / total) * 100.0
                elapsed = max(1e-6, time.monotonic() - t0)
                self.telemetry.elapsed_s = elapsed
                approx_bytes = int(raw_byte_count * ((idx + 1) / total)) if raw_byte_count else (idx + 1) * len(frame)
                self.telemetry.bytes_transmitted = approx_bytes
                self.telemetry.data_rate_bps = (approx_bytes * 8.0) / elapsed
                self.telemetry.underruns = tx_dev.get_stream_status(StreamDirection.TX).underruns
                self._emit()

            self.telemetry.status = "completed" if not self._stop_event.is_set() else "idle"
            self.telemetry.progress_pct = 100.0 if self.telemetry.status == "completed" else self.telemetry.progress_pct
        except Exception as exc:
            logger.exception("TX worker error: %s", exc)
            self.telemetry.status = "error"
            self.telemetry.last_error = str(exc)
        finally:
            try:
                tx_dev.stop_tx()
            except Exception:
                pass
            self._emit()

    def transmit_text(self, text: str, modem_cfg: ModemConfig, use_fec: bool = False, inter_packet_ms: float = 20.0) -> Dict[str, Any]:
        data = text.encode("utf-8")
        sha_hex = hashlib.sha256(data).hexdigest()
        max_chunk = 512 if use_fec else MAX_PAYLOAD_LEN
        slices = [data[i : i + max_chunk] for i in range(0, len(data), max_chunk)] or [b""]
        frames = [
            PacketCodec.encode(self._next_seq(), PayloadType.TEXT, s, use_fec=use_fec)
            for s in slices
        ]
        self.transmit_frames(frames, modem_cfg, inter_packet_ms=inter_packet_ms, raw_byte_count=len(data), sha256_hex=sha_hex)
        return {"packets": len(frames), "bytes": len(data), "sha256": sha_hex}

    def transmit_binary(
        self, mode: str, raw_input: str, modem_cfg: ModemConfig, use_fec: bool = False, inter_packet_ms: float = 20.0
    ) -> Dict[str, Any]:
        data = parse_binary_input(mode, raw_input)
        sha_hex = hashlib.sha256(data).hexdigest()
        max_chunk = 512 if use_fec else MAX_PAYLOAD_LEN
        slices = [data[i : i + max_chunk] for i in range(0, len(data), max_chunk)]
        frames = [
            PacketCodec.encode(self._next_seq(), PayloadType.BINARY, s, use_fec=use_fec)
            for s in slices
        ]
        self.transmit_frames(frames, modem_cfg, inter_packet_ms=inter_packet_ms, raw_byte_count=len(data), sha256_hex=sha_hex)
        return {"packets": len(frames), "bytes": len(data), "sha256": sha_hex}

    def transmit_file(
        self, filename: str, file_bytes: bytes, modem_cfg: ModemConfig, use_fec: bool = False, inter_packet_ms: float = 25.0
    ) -> Dict[str, Any]:
        max_chunk = 450 if use_fec else 800
        chunks, sha_hex = chunk_file_bytes(filename, file_bytes, max_chunk_payload=max_chunk)
        frames = [
            PacketCodec.encode(self._next_seq(), PayloadType.FILE_CHUNK, c.pack(), use_fec=use_fec)
            for c in chunks
        ]
        self.transmit_frames(frames, modem_cfg, inter_packet_ms=inter_packet_ms, raw_byte_count=len(file_bytes), sha256_hex=sha_hex)
        return {"packets": len(frames), "bytes": len(file_bytes), "sha256": sha_hex, "filename": filename}

    def transmit_iq_file(self, iq_bytes: bytes, sample_rate_hz: float) -> Dict[str, Any]:
        """Direct raw complex64 (.cfile) IQ transmission mode, separate from digital packet mode."""
        self._ensure_tx_ready()
        if len(iq_bytes) % 8 != 0:
            raise ValueError("Raw .cfile IQ data length must be a multiple of 8 bytes (complex64).")
        iq = np.frombuffer(iq_bytes, dtype=np.complex64)
        peak = float(np.max(np.abs(iq))) if len(iq) else 0.0
        if peak > 1.0:
            iq = (iq / peak * 0.9).astype(np.complex64)

        tx_dev = self.hw.get_tx_device()
        tx_dev.set_sample_rate(StreamDirection.TX, sample_rate_hz)
        tx_dev.start_tx()
        try:
            sent = tx_dev.send_samples(iq)
        finally:
            tx_dev.stop_tx()
        return {"samples_sent": sent, "sample_rate_hz": sample_rate_hz}

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        tx_dev = self.hw.get_tx_device()
        if tx_dev:
            try:
                tx_dev.stop_tx()
            except Exception:
                pass
        if self.telemetry.status == "transmitting":
            self.telemetry.status = "idle"
            self._emit()
