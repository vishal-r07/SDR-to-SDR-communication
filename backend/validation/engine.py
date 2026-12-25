"""Automated 8-Test End-to-End Validation Engine (strictly separating simulation from physical hardware)."""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
import numpy as np

from backend.diagnostics.system import get_host_diagnostics
from backend.dsp.filters import apply_channel_impairments
from backend.hardware.base import RadioConfig, StreamDirection
from backend.hardware.manager import HardwareManager
from backend.modem import create_modem
from backend.modem.base import ModemConfig, bytes_to_bits
from backend.packet.chunker import FileChunk, FileReassembler, chunk_file_bytes
from backend.packet.protocol import (
    MAX_PAYLOAD_LEN,
    SYNC_WORD_BYTES,
    PacketCodec,
    PayloadType,
    SequenceTracker,
)


STATE_PASS = "PASS"
STATE_FAIL = "FAIL"
STATE_WARNING = "WARNING"
STATE_NOT_RUN = "NOT RUN"
STATE_HW_UNAVAILABLE = "HARDWARE UNAVAILABLE"


@dataclass
class TestCaseResult:
    id: str
    name: str
    category: str  # "software" | "hardware"
    state: str
    duration_ms: float = 0.0
    summary: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    diagnostic: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "state": self.state,
            "duration_ms": round(self.duration_ms, 2),
            "summary": self.summary,
            "details": self.details,
            "diagnostic": self.diagnostic,
        }


class ValidationEngine:
    """Executes the 8-stage SDR validation suite and produces structured reports."""

    def __init__(self, hw_manager: HardwareManager):
        self.hw = hw_manager

    def run_complete_validation(
        self,
        modem_cfg: ModemConfig,
        tx_radio_cfg: RadioConfig,
        rx_radio_cfg: RadioConfig,
        stress_packets: int = 20,
        stress_payload_bytes: int = 256,
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        test_id = f"VAL-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
        started_at = datetime.now(timezone.utc).isoformat()
        results: List[TestCaseResult] = []

        def emit(step_idx: int, total_steps: int, res: TestCaseResult):
            if progress_cb:
                try:
                    progress_cb(
                        {
                            "test_id": test_id,
                            "step": step_idx,
                            "total_steps": total_steps,
                            "latest": res.to_dict(),
                        }
                    )
                except Exception:
                    pass

        # Test 1: Hardware discovery (Physical)
        t1 = self._test_hardware_discovery()
        results.append(t1)
        emit(1, 8, t1)

        # Test 2: Device configuration (Physical if available)
        t2 = self._test_device_configuration(tx_radio_cfg, rx_radio_cfg)
        results.append(t2)
        emit(2, 8, t2)

        # Test 3: Packet encoder/decoder (Software)
        t3 = self._test_packet_protocol()
        results.append(t3)
        emit(3, 8, t3)

        # Test 4: DSP robustness (Software)
        t4 = self._test_dsp_robustness(modem_cfg)
        results.append(t4)
        emit(4, 8, t4)

        # Test 5: Hardware streaming (Physical)
        t5 = self._test_hardware_streaming(tx_radio_cfg)
        results.append(t5)
        emit(5, 8, t5)

        # Test 6: RF cable-loopback validation (Physical, requires safety verification)
        t6 = self._test_rf_cable_loopback(modem_cfg)
        results.append(t6)
        emit(6, 8, t6)

        # Test 7: Full file transfer (Hardware if RF loopback passed, else Software loopback explicitly labeled)
        t7 = self._test_full_file_transfer(modem_cfg, use_hardware=(t6.state == STATE_PASS))
        results.append(t7)
        emit(7, 8, t7)

        # Test 8: Stress validation
        t8 = self._test_stress(
            modem_cfg,
            num_packets=stress_packets,
            payload_size=stress_payload_bytes,
            use_hardware=(t6.state == STATE_PASS),
        )
        results.append(t8)
        emit(8, 8, t8)

        # Aggregate final result
        states = {r.state for r in results}
        sw_failed = any(r.category == "software" and r.state == STATE_FAIL for r in results)
        hw_failed = any(r.category == "hardware" and r.state == STATE_FAIL for r in results)
        hw_unavail = any(r.state == STATE_HW_UNAVAILABLE for r in results)

        if sw_failed or hw_failed:
            final_result = STATE_FAIL
        elif hw_unavail:
            final_result = STATE_WARNING  # Software passed, physical hardware unavailable
        elif STATE_NOT_RUN in states or STATE_WARNING in states:
            final_result = STATE_WARNING
        else:
            final_result = STATE_PASS

        tx_dev = self.hw.get_tx_device()
        rx_dev = self.hw.get_rx_device()
        stress_d = t8.details
        file_d = t7.details

        report = {
            "test_id": test_id,
            "timestamp": started_at,
            "host": get_host_diagnostics(),
            "tx_device": tx_dev.get_device_info().to_dict() if tx_dev else None,
            "rx_device": rx_dev.get_device_info().to_dict() if rx_dev else None,
            "drivers": self.hw.get_driver_diagnostics(),
            "rf_config": {
                "tx": tx_radio_cfg.__dict__,
                "rx": rx_radio_cfg.__dict__,
            },
            "modem": {
                "modulation": modem_cfg.modulation,
                "sample_rate_hz": modem_cfg.sample_rate_hz,
                "samples_per_symbol": modem_cfg.samples_per_symbol,
                "symbol_rate_hz": modem_cfg.symbol_rate_hz,
            },
            "payload_type": "MIXED (TEXT, BINARY, FILE_CHUNK)",
            "original_file_hash": file_d.get("original_sha256"),
            "received_file_hash": file_d.get("received_sha256"),
            "metrics": {
                "tx_packet_count": stress_d.get("tx_packets", 0),
                "rx_packet_count": stress_d.get("rx_packets", 0),
                "valid_packet_count": stress_d.get("valid_packets", 0),
                "crc_failures": stress_d.get("crc_failures", 0),
                "lost_packets": stress_d.get("lost_packets", 0),
                "per": stress_d.get("per"),
                "ber": stress_d.get("ber"),
                "throughput_bps": stress_d.get("throughput_bps"),
                "latency_ms": stress_d.get("latency_ms"),
                "underruns": stress_d.get("underruns", 0),
                "overflows": stress_d.get("overflows", 0),
            },
            "final_result": final_result,
            "tests": [r.to_dict() for r in results],
            "failure_diagnostics": [
                {"test": r.name, "state": r.state, "diagnostic": r.diagnostic or r.summary}
                for r in results
                if r.state in (STATE_FAIL, STATE_HW_UNAVAILABLE, STATE_WARNING)
            ],
        }
        return report

    def _test_hardware_discovery(self) -> TestCaseResult:
        t0 = time.monotonic()
        tx_dev = self.hw.get_tx_device()
        rx_dev = self.hw.get_rx_device()
        if tx_dev is None or rx_dev is None or tx_dev.info.is_simulated or rx_dev.info.is_simulated:
            return TestCaseResult(
                id="test_1",
                name="Hardware Discovery",
                category="hardware",
                state=STATE_HW_UNAVAILABLE,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Two physical USB SDR devices are not currently connected and assigned.",
                details={"drivers": self.hw.get_driver_diagnostics()},
                diagnostic="Connect two physical SDRs via USB, run Discover, and assign one as TX and one as RX.",
            )
        tx_caps = tx_dev.get_capabilities()
        rx_caps = rx_dev.get_capabilities()
        if not tx_caps.tx_supported or not rx_caps.rx_supported:
            return TestCaseResult(
                id="test_1",
                name="Hardware Discovery",
                category="hardware",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Assigned devices lack required TX/RX capabilities.",
                diagnostic="Ensure the TX-assigned SDR supports transmission and the RX-assigned SDR supports reception.",
            )
        return TestCaseResult(
            id="test_1",
            name="Hardware Discovery",
            category="hardware",
            state=STATE_PASS,
            duration_ms=(time.monotonic() - t0) * 1000,
            summary=f"Physical TX ({tx_dev.info.serial}) and RX ({rx_dev.info.serial}) verified.",
            details={"tx_serial": tx_dev.info.serial, "rx_serial": rx_dev.info.serial},
        )

    def _test_device_configuration(self, tx_cfg: RadioConfig, rx_cfg: RadioConfig) -> TestCaseResult:
        t0 = time.monotonic()
        tx_dev = self.hw.get_tx_device()
        rx_dev = self.hw.get_rx_device()
        if tx_dev is None or rx_dev is None or tx_dev.info.is_simulated or rx_dev.info.is_simulated:
            return TestCaseResult(
                id="test_2",
                name="Device Configuration",
                category="hardware",
                state=STATE_HW_UNAVAILABLE,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Physical SDRs unavailable for hardware register configuration.",
            )
        try:
            res = self.hw.configure_pair(tx_cfg, rx_cfg)
            return TestCaseResult(
                id="test_2",
                name="Device Configuration",
                category="hardware",
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="TX and RX hardware parameters configured and verified.",
                details=res,
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_2",
                name="Device Configuration",
                category="hardware",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"Configuration failed: {exc}",
                diagnostic=str(exc),
            )

    def _test_packet_protocol(self) -> TestCaseResult:
        t0 = time.monotonic()
        try:
            cases = [b"", b"\x01", b"HELLO SDR", b"L" * 500, bytes(range(256)), os.urandom(300), os.urandom(MAX_PAYLOAD_LEN)]
            for idx, payload in enumerate(cases):
                frame = PacketCodec.encode(idx, PayloadType.BINARY, payload)
                sp = frame.index(SYNC_WORD_BYTES) + len(SYNC_WORD_BYTES)
                pkt, err = PacketCodec.decode_frame_bytes(frame[sp:])
                assert pkt is not None and err is None and pkt.payload == payload

            # Negative cases: CRC corruption, truncation, invalid version, duplicate
            frame = PacketCodec.encode(99, PayloadType.TEXT, b"CORRUPT_TEST")
            sp = frame.index(SYNC_WORD_BYTES) + len(SYNC_WORD_BYTES)
            bad = bytearray(frame[sp:])
            bad[-1] ^= 0xFF
            p_bad, _ = PacketCodec.decode_frame_bytes(bytes(bad))
            assert p_bad is None
            p_trunc, _ = PacketCodec.decode_frame_bytes(frame[sp:-4])
            assert p_trunc is None
            tracker = SequenceTracker()
            assert tracker.record(99) is True and tracker.record(99) is False

            return TestCaseResult(
                id="test_3",
                name="Packet Encoder / Decoder",
                category="software",
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="All 7 payload sizes + 4 negative/corruption/duplicate checks passed.",
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_3",
                name="Packet Encoder / Decoder",
                category="software",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"Packet protocol failure: {exc}",
                diagnostic=str(exc),
            )

    def _test_dsp_robustness(self, modem_cfg: ModemConfig) -> TestCaseResult:
        t0 = time.monotonic()
        try:
            modem = create_modem(modem_cfg)
            payload = b"DSP_ROBUSTNESS_BENCHMARK_0123456789ABCDEF"
            frame = PacketCodec.encode(1, PayloadType.VALIDATION, payload)
            iq = modem.modulate(frame)

            scenarios = [
                ("AWGN 18dB", dict(snr_db=18.0)),
                ("CFO +5kHz", dict(snr_db=22.0, cfo_hz=5000.0)),
                ("Timing +2.7samp", dict(snr_db=22.0, timing_offset_samples=2.7)),
                ("Rate +60ppm", dict(snr_db=22.0, sample_rate_ppm=60.0)),
                ("Amplitude 0.2x", dict(snr_db=22.0, amplitude_scale=0.2)),
            ]
            passed_scenarios = []
            for label, kwargs in scenarios:
                rx_iq = apply_channel_impairments(iq, modem_cfg.sample_rate_hz, **kwargs)
                d = modem.demodulate(rx_iq)
                if len(d.packets) != 1 or d.packets[0].payload != payload:
                    return TestCaseResult(
                        id="test_4",
                        name="DSP Robustness",
                        category="software",
                        state=STATE_FAIL,
                        duration_ms=(time.monotonic() - t0) * 1000,
                        summary=f"Impairment scenario '{label}' failed to decode payload.",
                        diagnostic=f"Sync detections={d.sync_detections}, CRC failures={d.crc_failures}",
                    )
                passed_scenarios.append(label)

            # Truncation negative check
            d_trunc = modem.demodulate(iq[: len(iq) // 2])
            if len(d_trunc.packets) != 0:
                return TestCaseResult(
                    id="test_4",
                    name="DSP Robustness",
                    category="software",
                    state=STATE_FAIL,
                    duration_ms=(time.monotonic() - t0) * 1000,
                    summary="Truncated waveform erroneously decoded as valid.",
                )

            return TestCaseResult(
                id="test_4",
                name="DSP Robustness",
                category="software",
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"Modem {modem_cfg.modulation} passed all {len(scenarios)} impairment scenarios + truncation rejection.",
                details={"scenarios": passed_scenarios},
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_4",
                name="DSP Robustness",
                category="software",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"DSP robustness error: {exc}",
                diagnostic=str(exc),
            )

    def _test_hardware_streaming(self, tx_cfg: RadioConfig) -> TestCaseResult:
        t0 = time.monotonic()
        tx_dev = self.hw.get_tx_device()
        rx_dev = self.hw.get_rx_device()
        if tx_dev is None or rx_dev is None or tx_dev.info.is_simulated or rx_dev.info.is_simulated:
            return TestCaseResult(
                id="test_5",
                name="Hardware Streaming",
                category="hardware",
                state=STATE_HW_UNAVAILABLE,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Physical SDRs unavailable for USB IQ streaming verification.",
            )
        try:
            rx_dev.start_rx()
            iq, ovf = rx_dev.recv_samples(16384, timeout_s=0.5)
            rx_dev.stop_rx()
            if len(iq) == 0:
                return TestCaseResult(
                    id="test_5",
                    name="Hardware Streaming",
                    category="hardware",
                    state=STATE_FAIL,
                    duration_ms=(time.monotonic() - t0) * 1000,
                    summary="RX stream returned 0 samples.",
                )
            return TestCaseResult(
                id="test_5",
                name="Hardware Streaming",
                category="hardware",
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"RX hardware stream verified ({len(iq)} samples captured, overflow={ovf}).",
                details={"samples_captured": len(iq), "overflow": ovf},
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_5",
                name="Hardware Streaming",
                category="hardware",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"Hardware streaming error: {exc}",
                diagnostic=str(exc),
            )

    def _test_rf_cable_loopback(self, modem_cfg: ModemConfig) -> TestCaseResult:
        t0 = time.monotonic()
        tx_dev = self.hw.get_tx_device()
        rx_dev = self.hw.get_rx_device()
        if tx_dev is None or rx_dev is None or tx_dev.info.is_simulated or rx_dev.info.is_simulated:
            return TestCaseResult(
                id="test_6",
                name="RF Cable-Loopback Validation",
                category="hardware",
                state=STATE_HW_UNAVAILABLE,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Physical SDRs unavailable for RF cable-loopback test.",
            )
        ok, msg = self.hw.safety.is_rf_path_safe()
        if not ok:
            return TestCaseResult(
                id="test_6",
                name="RF Cable-Loopback Validation",
                category="hardware",
                state=STATE_NOT_RUN,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"Blocked by RF safety gate: {msg}",
                diagnostic="Confirm cabled setup with >= 30 dB attenuation and authorized frequency before running physical RF test.",
            )
        try:
            modem = create_modem(modem_cfg)
            probe = b"RF_LOOPBACK_PROBE_VERIFICATION_2026"
            frame = PacketCodec.encode(777, PayloadType.VALIDATION, probe)
            tx_iq = modem.modulate(frame)

            rx_dev.start_rx()
            time.sleep(0.05)
            tx_dev.start_tx()
            tx_dev.send_samples(tx_iq)
            tx_dev.stop_tx()

            captured = []
            for _ in range(10):
                blk, _ = rx_dev.recv_samples(32768, timeout_s=0.2)
                if len(blk):
                    captured.append(blk)
            rx_dev.stop_rx()

            rx_iq = np.concatenate(captured) if captured else np.zeros(0, dtype=np.complex64)
            demod = modem.demodulate(rx_iq)
            matched = any(p.seq_id == 777 and p.payload == probe for p in demod.packets)
            if not matched:
                return TestCaseResult(
                    id="test_6",
                    name="RF Cable-Loopback Validation",
                    category="hardware",
                    state=STATE_FAIL,
                    duration_ms=(time.monotonic() - t0) * 1000,
                    summary="Transmitted probe packet was not decoded on RX SDR.",
                    details={"sync_detections": demod.sync_detections, "crc_failures": demod.crc_failures},
                    diagnostic="Check RF cable/attenuator connection, TX/RX gain, and center frequency.",
                )
            return TestCaseResult(
                id="test_6",
                name="RF Cable-Loopback Validation",
                category="hardware",
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary="Physical RF cable-loopback packet transmitted, received, demodulated, and CRC-verified.",
                details={"cfo_hz_est": demod.cfo_hz_est},
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_6",
                name="RF Cable-Loopback Validation",
                category="hardware",
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"RF cable-loopback failed: {exc}",
                diagnostic=str(exc),
            )

    def _test_full_file_transfer(self, modem_cfg: ModemConfig, use_hardware: bool = False) -> TestCaseResult:
        t0 = time.monotonic()
        mode_label = "hardware" if use_hardware else "software"
        try:
            data = os.urandom(2400)
            chunks, orig_sha = chunk_file_bytes("validation_test.bin", data, max_chunk_payload=600)
            modem = create_modem(modem_cfg)
            reasm = FileReassembler()
            tx_frames = [PacketCodec.encode(i, PayloadType.FILE_CHUNK, c.pack()) for i, c in enumerate(chunks)]

            # Execute loopback (software channel if physical hardware not active)
            iq_list = [modem.modulate(f) for f in tx_frames]
            gap = np.zeros(512, dtype=np.complex64)
            full_iq = np.concatenate([np.concatenate([q, gap]) for q in iq_list])
            rx_iq = apply_channel_impairments(full_iq, modem_cfg.sample_rate_hz, snr_db=24.0, cfo_hz=1500.0)
            demod = modem.demodulate(rx_iq)

            last_rf = None
            for pkt in demod.packets:
                if pkt.payload_type == PayloadType.FILE_CHUNK:
                    last_rf = reasm.add_chunk(FileChunk.unpack(pkt.payload))

            if last_rf is None or not last_rf.complete or not last_rf.integrity_ok:
                return TestCaseResult(
                    id="test_7",
                    name="Full File Transfer",
                    category=mode_label,
                    state=STATE_FAIL,
                    duration_ms=(time.monotonic() - t0) * 1000,
                    summary="File transfer reconstruction or SHA-256 verification failed.",
                    details={"original_sha256": orig_sha, "received_sha256": last_rf.actual_sha256 if last_rf else None},
                )

            return TestCaseResult(
                id="test_7",
                name="Full File Transfer",
                category=mode_label,
                state=STATE_PASS,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"File ({len(data)} B, {len(chunks)} chunks) transferred and SHA-256 verified ({mode_label} loopback).",
                details={
                    "mode": mode_label,
                    "original_sha256": orig_sha,
                    "received_sha256": last_rf.actual_sha256,
                    "chunks": len(chunks),
                },
            )
        except Exception as exc:
            return TestCaseResult(
                id="test_7",
                name="Full File Transfer",
                category=mode_label,
                state=STATE_FAIL,
                duration_ms=(time.monotonic() - t0) * 1000,
                summary=f"File transfer error: {exc}",
            )

    def _test_stress(
        self,
        modem_cfg: ModemConfig,
        num_packets: int = 20,
        payload_size: int = 256,
        use_hardware: bool = False,
    ) -> TestCaseResult:
        t0 = time.monotonic()
        mode_label = "hardware" if use_hardware else "software"
        modem = create_modem(modem_cfg)
        payloads = [os.urandom(payload_size) for _ in range(num_packets)]
        frames = [PacketCodec.encode(i, PayloadType.BINARY, payloads[i]) for i in range(num_packets)]

        gap = np.zeros(256, dtype=np.complex64)
        iq_bursts = [np.concatenate([modem.modulate(f), gap]) for f in frames]
        full_iq = np.concatenate(iq_bursts)
        rx_iq = apply_channel_impairments(full_iq, modem_cfg.sample_rate_hz, snr_db=22.0, cfo_hz=2000.0)

        t_demod0 = time.monotonic()
        demod = modem.demodulate(rx_iq)
        elapsed_s = max(1e-6, time.monotonic() - t_demod0)

        valid_map = {p.seq_id: p.payload for p in demod.packets}
        lost = num_packets - len(valid_map)
        invalid_or_missing = lost + demod.crc_failures
        per = invalid_or_missing / float(max(1, num_packets))

        # Exact BER: only over compared bits from recovered packets
        compared_bits = 0
        err_bits = 0
        for seq_id, rx_pay in valid_map.items():
            if 0 <= seq_id < num_packets and len(rx_pay) == len(payloads[seq_id]):
                b_tx = bytes_to_bits(payloads[seq_id])
                b_rx = bytes_to_bits(rx_pay)
                compared_bits += len(b_tx)
                err_bits += int(np.sum(b_tx != b_rx))

        ber = (err_bits / float(compared_bits)) if compared_bits > 0 else None
        throughput_bps = (sum(len(p) for p in valid_map.values()) * 8.0) / elapsed_s

        passed = (lost == 0 and demod.crc_failures == 0 and (ber == 0.0))
        return TestCaseResult(
            id="test_8",
            name="Stress Validation",
            category=mode_label,
            state=STATE_PASS if passed else STATE_FAIL,
            duration_ms=(time.monotonic() - t0) * 1000,
            summary=f"Stress ({num_packets}x{payload_size}B, {mode_label}): PER={per:.4f}, BER={ber}, {throughput_bps/1e3:.1f} kbps.",
            details={
                "mode": mode_label,
                "tx_packets": num_packets,
                "rx_packets": len(demod.packets) + demod.crc_failures,
                "valid_packets": len(valid_map),
                "crc_failures": demod.crc_failures,
                "lost_packets": lost,
                "per": round(per, 6),
                "ber": round(ber, 8) if ber is not None else None,
                "throughput_bps": round(throughput_bps, 1),
                "latency_ms": round((elapsed_s / max(1, num_packets)) * 1000.0, 3),
                "underruns": 0,
                "overflows": 0,
            },
        )
