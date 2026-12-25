"""NI USRP-2900 proven DBPSK PHY modem with lag-32 pilot autocorrelation, FFT CFO recovery, and SYNC64."""

from __future__ import annotations

import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from backend.modem.base import BaseModem, DemodResult, ModemConfig, bits_to_bytes, bytes_to_bits
from backend.packet.protocol import PREAMBLE_BYTES, SYNC_WORD_BYTES, Packet, PacketCodec, PayloadType

DEFAULT_SAMPLE_RATE = 500_000.0
DEFAULT_SPS = 8
DEFAULT_ROLLOFF = 0.35
RRC_SPAN_SYMBOLS = 8

# Known 64-bit PN sync word (fixed deterministic BPSK +1/-1 sequence)
_SYNC_BITS = np.array(
    [
        1, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 1, 0, 0, 0,
        1, 0, 1, 1, 1, 1, 0, 0, 0, 1, 1, 1, 0, 1, 0, 0,
        1, 1, 0, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1, 1, 0, 0,
        0, 0, 1, 1, 0, 1, 1, 1, 1, 0, 1, 0, 0, 0, 1, 1,
    ],
    dtype=np.uint8,
)
SYNC_SYMBOLS = (2.0 * _SYNC_BITS - 1.0).astype(np.complex64)

# 16x repetition of [1, 1j, -1, -1j] -> clean +fs/(4*SPS) = +15.625 kHz pilot @ 500 kSps
PILOT_UNIT = np.array([1.0, 1.0j, -1.0, -1.0j], dtype=np.complex64)
PILOT_REPS = 16
PILOT_SYMBOLS = np.tile(PILOT_UNIT, PILOT_REPS)


def rrc_taps_usrp(
    sps: int = DEFAULT_SPS,
    span_symbols: int = RRC_SPAN_SYMBOLS,
    beta: float = DEFAULT_ROLLOFF,
) -> np.ndarray:
    n = span_symbols * sps + 1
    t = np.arange(-(n // 2), (n // 2) + 1, dtype=np.float64) / float(sps)
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 + beta * (4.0 / np.pi - 1.0)
        elif beta > 0.0 and abs(abs(4.0 * beta * ti) - 1.0) < 1e-9:
            a = (1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * beta))
            b = (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * beta))
            h[i] = (beta / np.sqrt(2.0)) * (a + b)
        else:
            num = np.sin(np.pi * ti * (1.0 - beta)) + 4.0 * beta * ti * np.cos(np.pi * ti * (1.0 + beta))
            den = np.pi * ti * (1.0 - (4.0 * beta * ti) ** 2)
            h[i] = num / den
    h /= np.sqrt(np.sum(h**2))
    return h.astype(np.float32)


def pack_frame_bytes(seq: int, payload: bytes) -> bytes:
    """Wire-compatible packet framing for NI USRP-2900 link (>HH seq, len + payload + >I CRC32)."""
    if len(payload) > 1024:
        raise ValueError("Payload too large (max 1024 bytes)")
    hdr = struct.pack(">HH", seq & 0xFFFF, len(payload))
    body = hdr + payload
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack(">I", crc)


def unpack_frame_bytes(frame: bytes) -> Optional[Tuple[int, bytes]]:
    if len(frame) < 8:
        return None
    seq, length = struct.unpack(">HH", frame[:4])
    expected_total = 4 + length + 4
    if length > 1024 or len(frame) < expected_total:
        return None
    body = frame[: 4 + length]
    (rx_crc,) = struct.unpack(">I", frame[4 + length : expected_total])
    calc_crc = zlib.crc32(body) & 0xFFFFFFFF
    if rx_crc != calc_crc:
        return None
    return seq, bytes(frame[4 : 4 + length])


def modulate_usrp_iq(
    frame_bytes: bytes,
    sps: int = DEFAULT_SPS,
    rolloff: float = DEFAULT_ROLLOFF,
    amp: float = 0.55,
) -> np.ndarray:
    """Modulate arbitrary frame bytes into Pilot + SYNC64 + DBPSK + RRC complex64 IQ."""
    bits = bytes_to_bits(frame_bytes)
    diff_syms = np.empty(len(bits), dtype=np.complex64)
    prev = SYNC_SYMBOLS[-1]
    for i, bit in enumerate(bits):
        step = 1.0 if bit == 1 else -1.0
        prev = prev * step
        diff_syms[i] = prev

    all_syms = np.concatenate([PILOT_SYMBOLS, SYNC_SYMBOLS, diff_syms])
    up = np.zeros(len(all_syms) * sps, dtype=np.complex64)
    up[::sps] = all_syms
    rrc_filt = rrc_taps_usrp(sps=sps, beta=rolloff)
    shaped = np.convolve(up, rrc_filt, mode="full").astype(np.complex64)

    peak = float(np.max(np.abs(shaped)))
    if peak > 0.0:
        shaped = shaped * np.float32(amp / peak)

    guard = np.zeros(64, dtype=np.complex64)
    return np.concatenate([guard, shaped, guard])


def modulate_packet(seq: int, payload: bytes, amp: float = 0.55) -> np.ndarray:
    """Wire-compatible packet modulator matching 1_both_tx_rx/phy_modem.py."""
    return modulate_usrp_iq(pack_frame_bytes(seq, payload), amp=amp)


def _scan_bursts_and_decode(
    rx_iq: np.ndarray,
    sample_rate: float = DEFAULT_SAMPLE_RATE,
    sps: int = DEFAULT_SPS,
    rolloff: float = DEFAULT_ROLLOFF,
    max_cfo_hz: float = 60_000.0,
) -> List[Dict[str, Any]]:
    """Detect all Pilot+SYNC64 bursts in IQ buffer, recover CFO, and return raw decoded byte arrays."""
    decoded_bursts: List[Dict[str, Any]] = []
    if len(rx_iq) < 2048:
        return decoded_bursts

    rx = rx_iq.astype(np.complex64, copy=True)
    rx -= np.complex64(np.median(rx.real) + 1j * np.median(rx.imag))

    lag = 4 * sps
    win = 400
    if len(rx) <= lag + win + 64:
        return decoded_bursts

    prod = rx[lag:] * np.conj(rx[:-lag])
    pair_pwr = 0.5 * (np.abs(rx[:-lag]) ** 2 + np.abs(rx[lag:]) ** 2)

    cs_prod = np.concatenate([[0j], np.cumsum(prod, dtype=np.complex128)])
    cs_pwr = np.concatenate([[0.0], np.cumsum(pair_pwr, dtype=np.float64)])

    sum_prod = cs_prod[win:] - cs_prod[:-win]
    sum_pwr = cs_pwr[win:] - cs_pwr[:-win]
    mean_pwr = sum_pwr / float(win)
    noise_floor = float(np.percentile(mean_pwr, 15)) + 1e-12
    pwr_thresh = 1e-10 if len(rx) < 16384 else max(noise_floor * 2.0, 1e-10)

    metric = np.abs(sum_prod) / np.maximum(sum_pwr, 1e-12)
    hits = np.where((metric > 0.42) & (mean_pwr > pwr_thresh))[0]
    if len(hits) == 0:
        return decoded_bursts

    peaks: List[int] = []
    grp_start = int(hits[0])
    prev_h = grp_start
    for h in hits[1:]:
        hi = int(h)
        if hi - prev_h > 600:
            sub = metric[grp_start : prev_h + 1]
            peaks.append(grp_start + int(np.argmax(sub)))
            grp_start = hi
        prev_h = hi
    peaks.append(grp_start + int(np.argmax(metric[grp_start : prev_h + 1])))

    pilot_tone_hz = sample_rate / (4.0 * sps)
    rrc_filt = rrc_taps_usrp(sps=sps, beta=rolloff)
    sync_conj = np.conj(SYNC_SYMBOLS)
    n_sync = len(SYNC_SYMBOLS)

    skip_until = -1
    for p_idx in peaks:
        if p_idx < skip_until:
            continue
        b_start = max(0, p_idx - 64)
        b_end = min(len(rx), p_idx + 72_000)
        seg = rx[b_start:b_end].copy()
        if len(seg) < (len(PILOT_SYMBOLS) + len(SYNC_SYMBOLS) + 64) * sps:
            continue

        seg -= np.mean(seg)

        p_off = p_idx - b_start
        p_seg = seg[p_off : min(len(seg), p_off + 432)]
        if len(p_seg) < 128:
            continue

        n_fft = 8192
        spec = np.fft.fftshift(np.fft.fft(p_seg, n=n_fft))
        freqs = np.fft.fftshift(np.fft.fftfreq(n_fft, d=1.0 / sample_rate))
        mask = (freqs >= pilot_tone_hz - max_cfo_hz) & (freqs <= pilot_tone_hz + max_cfo_hz)
        f_sub = freqs[mask]
        m_sub = np.abs(spec[mask])
        if len(m_sub) == 0:
            continue
        cfo_hz = float(f_sub[int(np.argmax(m_sub))] - pilot_tone_hz)

        t_idx = np.arange(len(seg), dtype=np.float64)
        seg_corr = (seg * np.exp(-1j * 2.0 * np.pi * cfo_hz / sample_rate * t_idx)).astype(np.complex64)
        mf = np.convolve(seg_corr, rrc_filt, mode="same").astype(np.complex64)

        best_score = -1.0
        best_phase = 0
        best_sym_idx = 0

        for ph in range(sps):
            syms = mf[ph::sps]
            if len(syms) < n_sync + 64:
                continue
            # Search SYNC64 near the pilot (within first 160 symbols) so we never lock onto a later burst
            search_syms = syms[: min(len(syms), len(PILOT_SYMBOLS) + n_sync + 48)]
            if len(search_syms) < n_sync:
                continue
            corr = np.correlate(search_syms, SYNC_SYMBOLS, mode="valid")
            s_pow = np.abs(search_syms) ** 2
            cs = np.concatenate([[0.0], np.cumsum(s_pow, dtype=np.float64)])
            win_e = np.sqrt(np.maximum(cs[n_sync:] - cs[:-n_sync], 1e-12) * n_sync)
            norm_corr = np.abs(corr) / win_e
            idx = int(np.argmax(norm_corr))
            score = float(norm_corr[idx])
            if score > best_score:
                best_score = score
                best_phase = ph
                best_sym_idx = idx

        if best_score < 0.50:
            continue

        syms_all = mf[best_phase::sps]
        sync_rx = syms_all[best_sym_idx : best_sym_idx + n_sync]
        h1 = np.sum(sync_rx[:32] * sync_conj[:32])
        h2 = np.sum(sync_rx[32:] * sync_conj[32:])
        dtheta_per_sym = float(np.angle(h2 * np.conj(h1)) / 32.0)
        res_cfo_hz = dtheta_per_sym * (sample_rate / sps) / (2.0 * np.pi)
        total_cfo_hz = cfo_hz + res_cfo_hz

        payload_start = best_sym_idx + n_sync
        pay_syms = syms_all[payload_start - 1 :].copy()
        if len(pay_syms) < 65:
            continue
        k = np.arange(len(pay_syms), dtype=np.float64)
        pay_syms *= np.exp(-1j * dtheta_per_sym * k).astype(np.complex64)

        ref_phase = np.exp(
            1j * np.angle(np.sum(sync_rx * sync_conj * np.exp(-1j * dtheta_per_sym * np.arange(n_sync))))
        )
        sync_aligned = (sync_rx * np.exp(-1j * dtheta_per_sym * np.arange(n_sync))) / ref_phase
        scale = float(np.mean(np.real(sync_aligned * sync_conj)))
        if scale <= 1e-6:
            continue
        sync_norm = sync_aligned / scale
        evm_pwr = float(np.mean(np.abs(sync_norm - SYNC_SYMBOLS) ** 2))
        snr_db = 10.0 * np.log10(1.0 / max(evm_pwr, 1e-6))

        max_bits = min(len(pay_syms) - 1, (16 + 1024 + 8) * 8)
        diffs = pay_syms[1 : max_bits + 1] * np.conj(pay_syms[:max_bits])
        bits = (np.real(diffs) >= 0.0).astype(np.uint8)
        raw_bytes = bits_to_bytes(bits)

        c_pts = (pay_syms[1 : min(len(pay_syms), 129)] / scale)
        decoded_bursts.append(
            {
                "raw_bytes": raw_bytes,
                "cfo_hz": total_cfo_hz,
                "snr_db": snr_db,
                "sync_corr": best_score,
                "constellation": [
                    {"i": round(float(z.real), 4), "q": round(float(z.imag), 4)} for z in c_pts
                ],
            }
        )

    return decoded_bursts


def detect_and_decode(
    rx_iq: np.ndarray,
    sample_rate: float = DEFAULT_SAMPLE_RATE,
    max_cfo_hz: float = 15_000.0,
) -> List[Dict[str, Any]]:
    """Wire-compatible packet detector matching 1_both_tx_rx/phy_modem.py."""
    results: List[Dict[str, Any]] = []
    for burst in _scan_bursts_and_decode(rx_iq, sample_rate=sample_rate, max_cfo_hz=max_cfo_hz):
        decoded = unpack_frame_bytes(burst["raw_bytes"])
        if decoded is None:
            continue
        seq, payload = decoded
        results.append(
            {
                "seq": seq,
                "payload": payload,
                "cfo_hz": burst["cfo_hz"],
                "snr_db": burst["snr_db"],
                "sync_corr": burst["sync_corr"],
            }
        )
    return results


class USRPDBPSKModem(BaseModem):
    """BaseModem adapter for the NI USRP-2900 Pilot+SYNC64 DBPSK PHY."""

    name = "USRP-DBPSK"

    def modulate(self, frame_bytes: bytes) -> np.ndarray:
        return modulate_usrp_iq(
            frame_bytes,
            sps=self.config.samples_per_symbol,
            rolloff=self.config.rolloff,
            amp=min(self.config.amplitude, 0.55),
        )

    def demodulate(self, iq: np.ndarray) -> DemodResult:
        res = DemodResult()
        bursts = _scan_bursts_and_decode(
            iq,
            sample_rate=self.config.sample_rate_hz,
            sps=self.config.samples_per_symbol,
            rolloff=self.config.rolloff,
        )
        for burst in bursts:
            res.sync_detections += 1
            res.cfo_hz_est = round(float(burst["cfo_hz"]), 2)
            res.constellation_points = burst["constellation"]
            raw = burst["raw_bytes"]
            # Strip PacketCodec's 8-byte preamble + 4-byte sync word if present
            sync_pos = raw[:20].find(SYNC_WORD_BYTES)
            frame_body = raw[sync_pos + len(SYNC_WORD_BYTES) :] if sync_pos != -1 else raw
            pkt, err = PacketCodec.decode_frame_bytes(frame_body)
            if pkt is not None:
                res.packets.append(pkt)
            else:
                # Also accept wire-compatible friend-bundle frames (>HH + payload + >I CRC32)
                compat = unpack_frame_bytes(raw)
                if compat is not None:
                    seq, payload = compat
                    res.packets.append(
                        Packet(
                            seq_id=seq,
                            payload_type=PayloadType.TEXT,
                            payload=payload,
                        )
                    )
                else:
                    res.crc_failures += 1
                    if err:
                        res.decode_errors.append(err)
        return res
