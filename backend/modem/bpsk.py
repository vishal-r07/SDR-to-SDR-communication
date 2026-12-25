"""Differential BPSK (DBPSK) modem with RRC pulse shaping and CFO recovery."""

from __future__ import annotations

import numpy as np
from scipy import signal

from backend.dsp.filters import rrc_taps
from backend.modem.base import BaseModem, DemodResult, ModemConfig, bits_to_bytes, bytes_to_bits
from backend.packet.protocol import MAX_PAYLOAD_LEN, SYNC_WORD_BYTES, PacketCodec


class BPSKModem(BaseModem):
    """RRC-filtered DBPSK modem resilient to carrier phase ambiguity."""

    name = "BPSK"

    def __init__(self, config: ModemConfig):
        super().__init__(config)
        self._sync_bits = bytes_to_bits(SYNC_WORD_BYTES).astype(np.float64) * 2.0 - 1.0

    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        sps = self.config.samples_per_symbol
        bits = bytes_to_bits(frame_bytes)
        # Differential encoding: bit 1 -> phase flip (-1), bit 0 -> no flip (+1)
        diff_syms = np.empty(len(bits) + 1, dtype=np.float64)
        diff_syms[0] = 1.0
        for i, b in enumerate(bits):
            diff_syms[i + 1] = -diff_syms[i] if b else diff_syms[i]

        upsampled = np.zeros(len(diff_syms) * sps, dtype=np.float64)
        upsampled[::sps] = diff_syms
        pad = np.zeros(8 * sps, dtype=np.float64)
        tx_in = np.concatenate([pad, upsampled, pad])

        taps = rrc_taps(sps, alpha=self.config.rolloff, span_symbols=6)
        shaped = signal.lfilter(taps, [1.0], tx_in)
        peak = np.max(np.abs(shaped))
        if peak > 0:
            shaped = shaped * (self.config.amplitude / peak)
        return shaped.astype(np.complex64)

    def demodulate(self, iq: np.ndarray) -> DemodResult:
        res = DemodResult()
        sps = self.config.samples_per_symbol
        if len(iq) < sps * 120:
            return res

        taps = rrc_taps(sps, alpha=self.config.rolloff, span_symbols=6)
        mf = signal.lfilter(taps, [1.0], iq.astype(np.complex128))

        best_matches = 0
        best_phase = 0
        best_sym_idx = -1
        best_cfo_rad = 0.0

        for p in range(sps):
            syms = mf[p::sps]
            if len(syms) < len(self._sync_bits) + 88:
                continue
            # Differential symbol product: z[k] = syms[k] * conj(syms[k-1])
            diff = syms[1:] * np.conj(syms[:-1])
            # In our encoding: bit 1 -> -1, bit 0 -> +1, so -diff.real maps 1 -> +1, 0 -> -1
            soft = -diff.real
            corr = np.correlate(soft, self._sync_bits, mode="valid")
            idx = int(np.argmax(corr))
            bits_w = (soft[idx : idx + len(self._sync_bits)] > 0).astype(np.float64) * 2.0 - 1.0
            matches = int(np.sum(bits_w == self._sync_bits))
            if matches > best_matches:
                best_matches = matches
                best_phase = p
                best_sym_idx = idx
                # Estimate residual phase rotation per symbol from differential products
                pre_start = max(0, idx - 32)
                if idx > pre_start:
                    # Squared differential removes 180-deg modulation
                    ang = np.angle(np.mean(diff[pre_start:idx] ** 2)) / 2.0
                    best_cfo_rad = ang / float(sps)

        if best_matches < 26 or best_sym_idx < 0:
            return res

        res.sync_detections = 1
        res.cfo_hz_est = round(float(best_cfo_rad * self.config.sample_rate_hz / (2.0 * np.pi)), 2)

        syms = mf[best_phase::sps]
        # Correct CFO if present
        if abs(best_cfo_rad) > 1e-6:
            n = np.arange(len(syms), dtype=np.float64)
            syms = syms * np.exp(-1j * best_cfo_rad * sps * n)

        diff = syms[1:] * np.conj(syms[:-1])
        soft = -diff.real
        start_bit = best_sym_idx + len(self._sync_bits)
        rx_bits = (soft[start_bit:] > 0).astype(np.uint8)
        rx_bytes = bits_to_bytes(rx_bits)
        pkt, err = PacketCodec.decode_frame_bytes(rx_bytes)
        if pkt is not None:
            res.packets.append(pkt)
        else:
            res.crc_failures += 1
            if err:
                res.decode_errors.append(err)

        # Constellation snapshot
        c_pts = syms[start_bit : start_bit + 128]
        norm = np.max(np.abs(c_pts)) if len(c_pts) > 0 else 1.0
        if norm > 0:
            c_pts = c_pts / norm
        res.constellation_points = [{"i": round(float(z.real), 4), "q": round(float(z.imag), 4)} for z in c_pts]
        return res
