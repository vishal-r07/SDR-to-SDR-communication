"""Ultra-lightweight 2GB-RAM optimized PHY + 3GPP Rel-14 LTE-V2X PC5 Mode 4 codec.

Zero heavy dependencies: uses ONLY Python stdlib + numpy.
"""

from __future__ import annotations

import json
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SAMPLE_RATE = 500_000.0
SPS = 8
ROLLOFF = 0.35
RRC_SPAN_SYMBOLS = 8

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
_SYNC_CONJ = np.conj(SYNC_SYMBOLS)

PILOT_UNIT = np.array([1.0, 1.0j, -1.0, -1.0j], dtype=np.complex64)
PILOT_SYMBOLS = np.tile(PILOT_UNIT, 16)
PILOT_TONE_HZ = SAMPLE_RATE / (4.0 * SPS)  # +15625.0 Hz

# Precompute RRC taps & FFT frequency grid once to minimize per-burst allocations on 2GB RAM SBCs
def _make_rrc(sps: int = SPS, span_symbols: int = RRC_SPAN_SYMBOLS, beta: float = ROLLOFF) -> np.ndarray:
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


RRC_FILTER = _make_rrc()
_N_FFT = 4096  # Half of 8192 -> 2x faster & lower RAM on 2GB SBC (122 Hz bin resolution)
_FFT_FREQS = np.fft.fftshift(np.fft.fftfreq(_N_FFT, d=1.0 / SAMPLE_RATE))

# ---------------------------------------------------------------------------
# 3GPP Release 14 LTE-V2X PC5 Mode 4 Frame Codec (TS 36.212 / TS 36.321)
# ---------------------------------------------------------------------------
PC5_MAGIC = 0x5035
PC5_REL14_VERSION = 0x1
LCID_ITS_V2X = 0x01
_CRC24A_POLY = 0x1864CFB


def crc24a(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= _CRC24A_POLY
    return crc & 0xFFFFFF


def encode_pc5_rel14_cam(
    dfn: int,
    subframe: int,
    src_l2_id: int,
    payload: bytes,
    priority: int = 5,
    mcs: int = 7,
    dst_l2_id: int = 0xFFFFFF,
) -> bytes:
    """Pack a 3GPP Rel-14 LTE-V2X PC5 Mode 4 frame with SCI Format 1, MAC SL-SCH, and CRC-24A."""
    slss = ((dfn & 0x3FF) << 4) | (subframe & 0x0F)
    sci1 = (
        ((priority & 0x07) << 29)
        | (1 << 25)  # resource_reservation = 1 (100ms)
        | (2 << 17)  # freq_resource_loc = 2
        | (1 << 13)  # time_gap = 1
        | ((mcs & 0x1F) << 8)
    )
    ver_lcid = ((PC5_REL14_VERSION & 0x07) << 5) | (LCID_ITS_V2X & 0x1F)
    body = (
        struct.pack(">HHIB", PC5_MAGIC, slss, sci1, ver_lcid)
        + (src_l2_id & 0xFFFFFF).to_bytes(3, "big")
        + (dst_l2_id & 0xFFFFFF).to_bytes(3, "big")
        + struct.pack(">H", len(payload))
        + payload
    )
    return body + crc24a(body).to_bytes(3, "big")


def decode_pc5_rel14_cam(raw: bytes) -> Optional[Dict[str, Any]]:
    if len(raw) < 20:
        return None
    magic, slss, sci1, ver_lcid = struct.unpack(">HHIB", raw[:9])
    if magic != PC5_MAGIC or ((ver_lcid >> 5) & 0x07) != PC5_REL14_VERSION:
        return None
    src_l2_id = int.from_bytes(raw[9:12], "big")
    dst_l2_id = int.from_bytes(raw[12:15], "big")
    (tb_len,) = struct.unpack(">H", raw[15:17])
    if tb_len > 980 or len(raw) < 17 + tb_len + 3:
        return None
    body = raw[: 17 + tb_len]
    rx_c24 = int.from_bytes(raw[17 + tb_len : 20 + tb_len], "big")
    if crc24a(body) != rx_c24:
        return None
    return {
        "dfn": (slss >> 4) & 0x3FF,
        "subframe": slss & 0x0F,
        "pppp": (sci1 >> 29) & 0x07,
        "mcs": (sci1 >> 8) & 0x1F,
        "src_l2_id": f"0x{src_l2_id:06X}",
        "dst_l2_id": f"0x{dst_l2_id:06X}",
        "lcid": ver_lcid & 0x1F,
        "payload": bytes(raw[17 : 17 + tb_len]),
    }


def make_normal_driving_cam(station_id: int = 1001, speed_kmh: float = 65.0, heading_deg: float = 0.0) -> bytes:
    """Compact fixed normal-driving CAM JSON payload."""
    return json.dumps(
        {
            "type": "CAM",
            "state": "NORMAL_DRIVING",
            "id": station_id,
            "spd_kmh": round(speed_kmh, 1),
            "hdg": round(heading_deg, 1),
            "brake": False,
        },
        separators=(",", ":"),
    ).encode("utf-8")


# ---------------------------------------------------------------------------
# PHY Packet Framing & DBPSK Modulation / Demodulation
# ---------------------------------------------------------------------------
def pack_frame_bytes(seq: int, payload: bytes) -> bytes:
    if len(payload) > 1024:
        raise ValueError("Payload too large (max 1024 bytes)")
    body = struct.pack(">HH", seq & 0xFFFF, len(payload)) + payload
    return body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def unpack_frame_bytes(frame: bytes) -> Optional[Tuple[int, bytes]]:
    if len(frame) < 8:
        return None
    seq, length = struct.unpack(">HH", frame[:4])
    expected_total = 4 + length + 4
    if length > 1024 or len(frame) < expected_total:
        return None
    body = frame[: 4 + length]
    (rx_crc,) = struct.unpack(">I", frame[4 + length : expected_total])
    if rx_crc != (zlib.crc32(body) & 0xFFFFFFFF):
        return None
    return seq, bytes(frame[4 : 4 + length])


def modulate_packet(seq: int, payload: bytes, amp: float = 0.55) -> np.ndarray:
    bits = np.unpackbits(np.frombuffer(pack_frame_bytes(seq, payload), dtype=np.uint8), bitorder="big")
    diff_syms = np.empty(len(bits), dtype=np.complex64)
    prev = SYNC_SYMBOLS[-1]
    for i, bit in enumerate(bits):
        prev = prev * (1.0 if bit == 1 else -1.0)
        diff_syms[i] = prev

    all_syms = np.concatenate([PILOT_SYMBOLS, SYNC_SYMBOLS, diff_syms])
    up = np.zeros(len(all_syms) * SPS, dtype=np.complex64)
    up[::SPS] = all_syms
    shaped = np.convolve(up, RRC_FILTER, mode="full").astype(np.complex64)

    peak = float(np.max(np.abs(shaped)))
    if peak > 0.0:
        shaped *= np.float32(amp / peak)

    guard = np.zeros(64, dtype=np.complex64)
    return np.concatenate([guard, shaped, guard])


def detect_and_decode(
    rx_iq: np.ndarray,
    sample_rate: float = SAMPLE_RATE,
    max_cfo_hz: float = 60_000.0,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    if len(rx_iq) < 2048:
        return results

    rx = rx_iq.astype(np.complex64, copy=True)
    rx -= np.complex64(np.median(rx.real) + 1j * np.median(rx.imag))

    lag = 4 * SPS
    win = 400
    if len(rx) <= lag + win + 64:
        return results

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
        return results

    peaks: List[int] = []
    grp_start = int(hits[0])
    prev_h = grp_start
    for h in hits[1:]:
        hi = int(h)
        if hi - prev_h > 600:
            peaks.append(grp_start + int(np.argmax(metric[grp_start : prev_h + 1])))
            grp_start = hi
        prev_h = hi
    peaks.append(grp_start + int(np.argmax(metric[grp_start : prev_h + 1])))

    n_sync = len(SYNC_SYMBOLS)
    mask = (_FFT_FREQS >= PILOT_TONE_HZ - max_cfo_hz) & (_FFT_FREQS <= PILOT_TONE_HZ + max_cfo_hz)
    f_sub = _FFT_FREQS[mask]

    for p_idx in peaks:
        b_start = max(0, p_idx - 64)
        b_end = min(len(rx), p_idx + 24_000)
        seg = rx[b_start:b_end].copy()
        if len(seg) < (len(PILOT_SYMBOLS) + n_sync + 64) * SPS:
            continue

        seg -= np.mean(seg)
        p_off = p_idx - b_start
        p_seg = seg[p_off : min(len(seg), p_off + 432)]
        if len(p_seg) < 128:
            continue

        spec = np.fft.fftshift(np.fft.fft(p_seg, n=_N_FFT))
        m_sub = np.abs(spec[mask])
        if len(m_sub) == 0:
            continue
        cfo_hz = float(f_sub[int(np.argmax(m_sub))] - PILOT_TONE_HZ)

        t_idx = np.arange(len(seg), dtype=np.float64)
        seg_corr = (seg * np.exp(-1j * 2.0 * np.pi * cfo_hz / sample_rate * t_idx)).astype(np.complex64)
        mf = np.convolve(seg_corr, RRC_FILTER, mode="same").astype(np.complex64)

        best_score = -1.0
        best_phase = 0
        best_sym_idx = 0
        for ph in range(SPS):
            syms = mf[ph::SPS]
            if len(syms) < n_sync + 64:
                continue
            search_syms = syms[: min(len(syms), len(PILOT_SYMBOLS) + n_sync + 48)]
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

        syms_all = mf[best_phase::SPS]
        sync_rx = syms_all[best_sym_idx : best_sym_idx + n_sync]
        h1 = np.sum(sync_rx[:32] * _SYNC_CONJ[:32])
        h2 = np.sum(sync_rx[32:] * _SYNC_CONJ[32:])
        dtheta_per_sym = float(np.angle(h2 * np.conj(h1)) / 32.0)
        total_cfo_hz = cfo_hz + dtheta_per_sym * (sample_rate / SPS) / (2.0 * np.pi)

        pay_syms = syms_all[best_sym_idx + n_sync - 1 :].copy()
        if len(pay_syms) < 65:
            continue
        pay_syms *= np.exp(-1j * dtheta_per_sym * np.arange(len(pay_syms), dtype=np.float64)).astype(np.complex64)

        ref_phase = np.exp(
            1j * np.angle(np.sum(sync_rx * _SYNC_CONJ * np.exp(-1j * dtheta_per_sym * np.arange(n_sync))))
        )
        sync_aligned = (sync_rx * np.exp(-1j * dtheta_per_sym * np.arange(n_sync))) / ref_phase
        scale = float(np.mean(np.real(sync_aligned * _SYNC_CONJ)))
        if scale <= 1e-6:
            continue
        evm_pwr = float(np.mean(np.abs(sync_aligned / scale - SYNC_SYMBOLS) ** 2))
        snr_db = 10.0 * np.log10(1.0 / max(evm_pwr, 1e-6))

        max_bits = min(len(pay_syms) - 1, (4 + 1024 + 4) * 8)
        diffs = pay_syms[1 : max_bits + 1] * np.conj(pay_syms[:max_bits])
        bits = (np.real(diffs) >= 0.0).astype(np.uint8)
        n_bytes = (len(bits) // 8) * 8
        raw_bytes = np.packbits(bits[:n_bytes], bitorder="big").tobytes()

        decoded = unpack_frame_bytes(raw_bytes)
        if decoded is None:
            continue
        seq, payload = decoded
        results.append(
            {
                "seq": seq,
                "payload": payload,
                "cfo_hz": total_cfo_hz,
                "snr_db": snr_db,
                "sync_corr": best_score,
            }
        )
    return results
