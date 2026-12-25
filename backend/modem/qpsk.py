"""Differential QPSK (DQPSK) modem with RRC pulse shaping."""

from __future__ import annotations

import numpy as np
from scipy import signal

from backend.dsp.filters import rrc_taps
from backend.modem.base import BaseModem, DemodResult, ModemConfig, bits_to_bytes, bytes_to_bits
from backend.packet.protocol import SYNC_WORD_BYTES, PacketCodec


# Gray-coded DQPSK phase increments: (b0, b1) -> delta phase
_DQPSK_PHASE_MAP = {
    (0, 0): 0.0,
    (0, 1): np.pi / 2.0,
    (1, 1): np.pi,
    (1, 0): -np.pi / 2.0,
}


class QPSKModem(BaseModem):
    """RRC-filtered DQPSK modem (2 bits/symbol)."""

    name = "QPSK"

    def __init__(self, config: ModemConfig):
        super().__init__(config)
        self._sync_bits = bytes_to_bits(SYNC_WORD_BYTES).astype(np.float64) * 2.0 - 1.0

    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        sps = self.config.samples_per_symbol
        bits = bytes_to_bits(frame_bytes)
        if len(bits) % 2 != 0:
            bits = np.append(bits, 0)

        n_syms = len(bits) // 2
        syms = np.empty(n_syms + 1, dtype=np.complex128)
        syms[0] = 1.0 + 0j
        phase = 0.0
        for k in range(n_syms):
            dphi = _DQPSK_PHASE_MAP[(int(bits[2 * k]), int(bits[2 * k + 1]))]
            phase += dphi
            syms[k + 1] = np.exp(1j * phase)

        upsampled = np.zeros(len(syms) * sps, dtype=np.complex128)
        upsampled[::sps] = syms
        pad = np.zeros(8 * sps, dtype=np.complex128)
        tx_in = np.concatenate([pad, upsampled, pad])

        taps = rrc_taps(sps, alpha=self.config.rolloff, span_symbols=6)
        shaped = signal.lfilter(taps, [1.0], tx_in)
        peak = np.max(np.abs(shaped))
        if peak > 0:
            shaped = shaped * (self.config.amplitude / peak)
        return shaped.astype(np.complex64)

    def _diff_to_bits(self, diff: np.ndarray) -> np.ndarray:
        # Rotate by +pi/4 so quadrants align with Gray-coded phase increments:
        # 0 -> (+, +), +pi/2 -> (-, +), pi -> (-, -), -pi/2 -> (+, -)
        rot = diff * np.exp(1j * (np.pi / 4.0))
        b0 = (rot.imag < 0).astype(np.uint8)
        # Wait: let's check exact signs:
        # 0 rad -> exp(j*pi/4): real>0, imag>0 -> (0, 0)
        # +pi/2 -> exp(j*3pi/4): real<0, imag>0 -> (0, 1)
        # pi -> exp(-j*3pi/4): real<0, imag<0 -> (1, 1)
        # -pi/2 -> exp(-j*pi/4): real>0, imag<0 -> (1, 0)
        # Thus b0 = 1 when imag < 0, b1 = 1 when real < 0!
        b1 = (rot.real < 0).astype(np.uint8)
        bits = np.empty(len(diff) * 2, dtype=np.uint8)
        bits[0::2] = b0
        bits[1::2] = b1
        return bits

    def demodulate(self, iq: np.ndarray) -> DemodResult:
        res = DemodResult()
        sps = self.config.samples_per_symbol
        if len(iq) < sps * 80:
            return res

        taps = rrc_taps(sps, alpha=self.config.rolloff, span_symbols=6)
        mf = signal.lfilter(taps, [1.0], iq.astype(np.complex128))

        best_matches = 0
        best_phase = 0
        best_bit_idx = -1

        for p in range(sps):
            syms = mf[p::sps]
            if len(syms) < 60:
                continue
            diff = syms[1:] * np.conj(syms[:-1])
            bits = self._diff_to_bits(diff).astype(np.float64) * 2.0 - 1.0
            if len(bits) < len(self._sync_bits) + 88:
                continue
            corr = np.correlate(bits, self._sync_bits, mode="valid")
            idx = int(np.argmax(corr))
            matches = int(round((corr[idx] + len(self._sync_bits)) / 2.0))
            if matches > best_matches:
                best_matches = matches
                best_phase = p
                best_bit_idx = idx

        if best_matches < 26 or best_bit_idx < 0:
            return res

        res.sync_detections = 1
        syms = mf[best_phase::sps]
        diff = syms[1:] * np.conj(syms[:-1])
        bits = self._diff_to_bits(diff)
        start_bit = best_bit_idx + len(self._sync_bits)
        rx_bytes = bits_to_bytes(bits[start_bit:])
        pkt, err = PacketCodec.decode_frame_bytes(rx_bytes)
        if pkt is not None:
            res.packets.append(pkt)
        else:
            res.crc_failures += 1
            if err:
                res.decode_errors.append(err)

        c_pts = syms[:128]
        norm = np.max(np.abs(c_pts)) if len(c_pts) > 0 else 1.0
        if norm > 0:
            c_pts = c_pts / norm
        res.constellation_points = [{"i": round(float(z.real), 4), "q": round(float(z.imag), 4)} for z in c_pts]
        return res
