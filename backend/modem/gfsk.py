"""GFSK (Gaussian Frequency Shift Keying) digital modem with CFO & timing recovery."""

from __future__ import annotations

from typing import List, Optional, Tuple
import numpy as np
from scipy import signal

from backend.dsp.filters import gaussian_taps
from backend.modem.base import BaseModem, DemodResult, ModemConfig, bits_to_bytes, bytes_to_bits
from backend.packet.protocol import (
    MAX_PAYLOAD_LEN,
    PREAMBLE_BYTES,
    SYNC_WORD_BYTES,
    PacketCodec,
)


class GFSKModem(BaseModem):
    """Primary GFSK modem (BT=0.5, h=0.5 default) with preamble CFO & sync-word timing recovery."""

    name = "GFSK"

    def __init__(self, config: ModemConfig):
        super().__init__(config)
        self._sync_bits = bytes_to_bits(SYNC_WORD_BYTES).astype(np.float64) * 2.0 - 1.0  # +-1

    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        sps = self.config.samples_per_symbol
        bits = bytes_to_bits(frame_bytes)
        nrz = bits.astype(np.float64) * 2.0 - 1.0  # +1 / -1

        # Pad with 8 zero-symbols before and after for filter settling
        pad = np.zeros(8 * sps, dtype=np.float64)
        upsampled = np.repeat(nrz, sps)
        shaped_in = np.concatenate([pad, upsampled, pad])

        taps = gaussian_taps(sps, bt=self.config.bt, span_symbols=4)
        freq_pulse = signal.lfilter(taps, [1.0], shaped_in)

        # Phase increment per sample: pi * h / sps * freq_pulse
        dphi = (np.pi * self.config.modulation_index / float(sps)) * freq_pulse
        phase = np.cumsum(dphi)
        iq = self.config.amplitude * np.exp(1j * phase)
        return iq.astype(np.complex64)

    def _demod_with_phase(
        self,
        soft_freq: np.ndarray,
        env: np.ndarray,
        phase_offset: int,
        sps: int,
        env_thresh: float,
    ) -> Tuple[int, float, int]:
        """Find earliest valid sync-word correlation at a given symbol sampling phase."""
        syms = soft_freq[phase_offset::sps]
        sym_env = env[phase_offset::sps]
        if len(syms) < len(self._sync_bits) + 88:
            return -1, 0.0, 0

        # Gate discriminator by signal envelope so noise samples cannot create false correlation peaks
        clipped = np.clip(syms - float(np.median(syms)), -0.6, 0.6) * (sym_env >= env_thresh)
        corr = np.correlate(clipped, self._sync_bits, mode="valid")
        max_corr = float(np.max(corr))
        if max_corr < 1.5:
            return -1, 0.0, 0
        peak_thresh = max_corr * 0.65
        candidates = np.where(corr >= max(1.5, peak_thresh))[0]
        for idx in candidates:
            idx_i = int(idx)
            if float(np.mean(sym_env[idx_i : idx_i + len(self._sync_bits)])) < env_thresh:
                continue
            pre_start = max(0, idx_i - 48)
            pre_seg = syms[pre_start:idx_i]
            dc_est = float(np.mean(pre_seg)) if len(pre_seg) >= 16 else float(np.median(syms[idx_i : idx_i + len(self._sync_bits)]))
            bits_window = (syms[idx_i : idx_i + len(self._sync_bits)] > dc_est).astype(np.float64) * 2.0 - 1.0
            matches = int(np.sum(bits_window == self._sync_bits))
            if matches >= 29:
                return idx_i, dc_est, matches
        return -1, 0.0, 0

    def _extract_bits_with_tracking(
        self,
        soft_freq: np.ndarray,
        start_sample_idx: int,
        dc_est: float,
        sps: int,
        num_bits: int,
    ) -> np.ndarray:
        """Sample bits starting at start_sample_idx with Gardner-style zero-crossing timing tracking."""
        bits = np.zeros(num_bits, dtype=np.uint8)
        pos = float(start_sample_idx)
        n_total = len(soft_freq)
        gain_mu = 0.08
        prev_sym = 0.0
        for i in range(num_bits):
            idx = int(round(pos))
            if idx < 0 or idx >= n_total:
                break
            curr = float(soft_freq[idx]) - dc_est
            bits[i] = 1 if curr > 0.0 else 0

            # Timing error detector on transitions (mid-point between previous and current symbol)
            if i > 0 and ((curr > 0) != (prev_sym > 0)):
                mid_idx = int(round(pos - sps * 0.5))
                if 0 <= mid_idx < n_total:
                    mid_val = float(soft_freq[mid_idx]) - dc_est
                    # Error pushes pos toward zero crossing at mid-point
                    err = mid_val * (1.0 if curr > prev_sym else -1.0)
                    pos -= np.clip(gain_mu * err, -0.4, 0.4)
            prev_sym = curr
            pos += float(sps)
        return bits

    def demodulate(self, iq: np.ndarray) -> DemodResult:
        res = DemodResult()
        sps = self.config.samples_per_symbol
        if len(iq) < sps * 120:
            return res

        # Quadrature FM discriminator (remove hardware DC offset first)
        x = iq.astype(np.complex128)
        x = x - np.mean(x)
        disc = np.angle(x[1:] * np.conj(x[:-1]))
        env = np.abs(x[1:])
        noise_med = float(np.median(env))
        peak_env = float(np.percentile(env, 99.5))
        if noise_med < 0.015 and peak_env < max(1e-4, noise_med * 2.5):
            return res
        env_thresh = max(1e-4, peak_env * 0.25)

        # Matched boxcar filter over ~half symbol
        filt = np.ones(max(2, sps // 2), dtype=np.float64)
        filt /= np.sum(filt)
        soft = np.convolve(disc, filt, mode="same")

        # Scan for all packets in the IQ buffer in chronological order
        cursor = 0
        max_frame_samples = (MAX_PAYLOAD_LEN * 2 + 64) * 8 * sps
        while cursor + sps * 120 < len(soft):
            window_end = min(len(soft), cursor + max_frame_samples + sps * 150)
            seg = soft[cursor:window_end]
            seg_env = env[cursor:window_end]

            best_matches = 0
            best_phase = 0
            best_sym_idx = -1
            best_dc = 0.0
            for p in range(sps):
                sym_idx, dc_est, matches = self._demod_with_phase(seg, seg_env, p, sps, env_thresh)
                if sym_idx >= 0 and (
                    best_sym_idx < 0
                    or sym_idx < best_sym_idx - 2
                    or (abs(sym_idx - best_sym_idx) <= 2 and matches > best_matches)
                ):
                    best_matches = matches
                    best_phase = p
                    best_sym_idx = sym_idx
                    best_dc = dc_est

            if best_matches < 29 or best_sym_idx < 0:
                break

            res.sync_detections += 1
            # Convert dc_est (rad/sample) to Hz: dc_est * fs / (2*pi)
            res.cfo_hz_est = round(float(best_dc * self.config.sample_rate_hz / (2.0 * np.pi)), 2)

            # Sample index of first bit AFTER sync word
            after_sync_sample = cursor + best_phase + (best_sym_idx + len(self._sync_bits)) * sps
            max_bits = (MAX_PAYLOAD_LEN * 2 + 20) * 8
            avail_bits = min(max_bits, max(0, (len(soft) - after_sync_sample) // sps + 1))
            if avail_bits < 13 * 8:
                break

            rx_bits = self._extract_bits_with_tracking(soft, after_sync_sample, best_dc, sps, avail_bits)
            rx_bytes = bits_to_bytes(rx_bits)
            pkt, err = PacketCodec.decode_frame_bytes(rx_bytes)
            if pkt is not None:
                res.packets.append(pkt)
                # Advance cursor past this decoded packet
                frame_bytes_len = 2 + (7 + len(pkt.payload) + 4) * (2 if (pkt.flags & 1) else 1)
                cursor = after_sync_sample + frame_bytes_len * 8 * sps
                res.consumed_samples = cursor
            else:
                res.crc_failures += 1
                if err:
                    res.decode_errors.append(err)
                # Advance past sync word to avoid infinite loop on same false sync
                cursor = after_sync_sample + 8 * sps

        return res
