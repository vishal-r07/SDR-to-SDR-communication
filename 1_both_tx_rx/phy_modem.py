import struct
import zlib
import numpy as np

SAMPLE_RATE = 500_000.0
SPS = 8
ROLLOFF = 0.35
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

# 16x repetition of [1, 1j, -1, -1j] -> clean +fs/(4*SPS) = +15.625 kHz pilot
PILOT_UNIT = np.array([1.0, 1.0j, -1.0, -1.0j], dtype=np.complex64)
PILOT_REPS = 16
PILOT_SYMBOLS = np.tile(PILOT_UNIT, PILOT_REPS)
PILOT_TONE_HZ = SAMPLE_RATE / (4.0 * SPS)  # +15625.0 Hz


def rrc_taps(sps: int = SPS, span_symbols: int = RRC_SPAN_SYMBOLS, beta: float = ROLLOFF) -> np.ndarray:
    n = span_symbols * sps + 1
    t = np.arange(-(n // 2), (n // 2) + 1, dtype=np.float64) / float(sps)
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = (1.0 + beta * (4.0 / np.pi - 1.0))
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


RRC_FILTER = rrc_taps()


def pack_frame_bytes(seq: int, payload: bytes) -> bytes:
    if len(payload) > 1024:
        raise ValueError("Payload too large (max 1024 bytes)")
    hdr = struct.pack(">HH", seq & 0xFFFF, len(payload))
    body = hdr + payload
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack(">I", crc)


def unpack_frame_bytes(frame: bytes):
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


def bytes_to_bits(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.uint8)
    return np.unpackbits(arr, bitorder="big")


def bits_to_bytes(bits: np.ndarray) -> bytes:
    n = (len(bits) // 8) * 8
    return np.packbits(bits[:n].astype(np.uint8), bitorder="big").tobytes()


def modulate_packet(seq: int, payload: bytes, amp: float = 0.55) -> np.ndarray:
    frame_bytes = pack_frame_bytes(seq, payload)
    bits = bytes_to_bits(frame_bytes)

    # DBPSK differential modulation anchored at the last symbol of SYNC_SYMBOLS (+1)
    diff_syms = np.empty(len(bits), dtype=np.complex64)
    prev = SYNC_SYMBOLS[-1]
    for i, bit in enumerate(bits):
        step = 1.0 if bit == 1 else -1.0
        prev = prev * step
        diff_syms[i] = prev

    all_syms = np.concatenate([PILOT_SYMBOLS, SYNC_SYMBOLS, diff_syms])
    up = np.zeros(len(all_syms) * SPS, dtype=np.complex64)
    up[::SPS] = all_syms
    shaped = np.convolve(up, RRC_FILTER, mode="full").astype(np.complex64)

    peak = float(np.max(np.abs(shaped)))
    if peak > 0.0:
        shaped = shaped * np.float32(amp / peak)

    guard = np.zeros(64, dtype=np.complex64)
    return np.concatenate([guard, shaped, guard])


def detect_and_decode(rx_iq: np.ndarray, sample_rate: float = SAMPLE_RATE, max_cfo_hz: float = 15_000.0):
    """
    Scan an RX IQ buffer using coherent lag-32 pilot autocorrelation,
    FFT CFO estimation, matched RRC filtering, 8-phase SYNC64 alignment,
    DBPSK decode, and CRC-32 verification.
    """
    results = []
    if len(rx_iq) < 2048:
        return results

    rx = rx_iq.astype(np.complex64, copy=True)
    # Remove constant RX DC offset robustly (immune to startup spikes)
    rx -= np.complex64(np.median(rx.real) + 1j * np.median(rx.imag))

    # Coherent lag-32 pilot autocorrelation (period of PILOT_UNIT = 4 * SPS = 32 samples).
    # Magnitude is invariant to CFO and rejects broadband Wi-Fi interference.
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
    noise_floor = float(np.median(mean_pwr)) + 1e-12

    metric = np.abs(sum_prod) / np.maximum(sum_pwr, 1e-12)
    hits = np.where((metric > 0.42) & (mean_pwr > max(noise_floor * 2.0, 1e-10)))[0]
    if len(hits) == 0:
        return results

    # Group contiguous hits into individual pilot peaks
    peaks = []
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

    n_pilot_samps = len(PILOT_SYMBOLS) * SPS
    for idx_i, p_idx in enumerate(peaks):
        next_limit = peaks[idx_i + 1] - 64 if idx_i + 1 < len(peaks) else len(rx)
        b_start = max(0, p_idx - 64)
        b_end = min(len(rx), next_limit, p_idx + 72_000)
        seg = rx[b_start:b_end].copy()
        if len(seg) < (len(PILOT_SYMBOLS) + len(SYNC_SYMBOLS) + 64) * SPS:
            continue

        # Local DC removal per burst
        seg -= np.mean(seg)

        # Slice pure pilot region centered from detected pilot peak
        p_off = p_idx - b_start
        p_seg = seg[p_off : min(len(seg), p_off + 432)]
        if len(p_seg) < 128:
            continue

        n_fft = 8192
        spec = np.fft.fftshift(np.fft.fft(p_seg, n=n_fft))
        freqs = np.fft.fftshift(np.fft.fftfreq(n_fft, d=1.0 / sample_rate))
        mask = (freqs >= PILOT_TONE_HZ - max_cfo_hz) & (freqs <= PILOT_TONE_HZ + max_cfo_hz)
        f_sub = freqs[mask]
        m_sub = np.abs(spec[mask])
        if len(m_sub) == 0:
            continue
        cfo_hz = float(f_sub[int(np.argmax(m_sub))] - PILOT_TONE_HZ)

        # De-rotate burst by coarse CFO
        t_idx = np.arange(len(seg), dtype=np.float64)
        seg_corr = (seg * np.exp(-1j * 2.0 * np.pi * cfo_hz / sample_rate * t_idx)).astype(np.complex64)

        # Matched filter (RRC)
        mf = np.convolve(seg_corr, RRC_FILTER, mode="same").astype(np.complex64)

        # Search all 8 symbol phases to find exact SYNC64 correlation peak
        best_score = -1.0
        best_phase = 0
        best_sym_idx = 0
        best_phase_vec = 1.0 + 0.0j

        sync_conj = np.conj(SYNC_SYMBOLS)
        n_sync = len(SYNC_SYMBOLS)

        for ph in range(SPS):
            syms = mf[ph::SPS]
            if len(syms) < n_sync + 64:
                continue
            # Normalized correlation against SYNC64
            corr = np.correlate(syms, SYNC_SYMBOLS, mode="valid")
            # Local energy in sliding window of n_sync symbols
            s_pow = np.abs(syms) ** 2
            cs = np.concatenate([[0.0], np.cumsum(s_pow, dtype=np.float64)])
            win_e = np.sqrt(np.maximum(cs[n_sync:] - cs[:-n_sync], 1e-12) * n_sync)
            norm_corr = np.abs(corr) / win_e
            idx = int(np.argmax(norm_corr))
            score = float(norm_corr[idx])
            if score > best_score:
                best_score = score
                best_phase = ph
                best_sym_idx = idx
                best_phase_vec = corr[idx]

        if best_score < 0.50:
            continue

        # Refine residual CFO using first half vs second half of SYNC64
        syms_all = mf[best_phase::SPS]
        sync_rx = syms_all[best_sym_idx : best_sym_idx + n_sync]
        h1 = np.sum(sync_rx[:32] * sync_conj[:32])
        h2 = np.sum(sync_rx[32:] * sync_conj[32:])
        dtheta_per_sym = float(np.angle(h2 * np.conj(h1)) / 32.0)
        res_cfo_hz = dtheta_per_sym * (sample_rate / SPS) / (2.0 * np.pi)
        total_cfo_hz = cfo_hz + res_cfo_hz

        # Re-correct residual CFO across payload symbols starting at end of SYNC64
        payload_start = best_sym_idx + n_sync
        pay_syms = syms_all[payload_start - 1 :].copy()
        if len(pay_syms) < 65:
            continue
        k = np.arange(len(pay_syms), dtype=np.float64)
        pay_syms *= np.exp(-1j * dtheta_per_sym * k).astype(np.complex64)

        # Normalize scale from SYNC64 RMS and estimate SNR on SYNC64
        ref_phase = np.exp(1j * np.angle(np.sum(sync_rx * sync_conj * np.exp(-1j * dtheta_per_sym * np.arange(n_sync)))))
        sync_aligned = (sync_rx * np.exp(-1j * dtheta_per_sym * np.arange(n_sync))) / ref_phase
        scale = float(np.mean(np.real(sync_aligned * sync_conj)))
        if scale <= 1e-6:
            continue
        sync_norm = sync_aligned / scale
        evm_pwr = float(np.mean(np.abs(sync_norm - SYNC_SYMBOLS) ** 2))
        snr_db = 10.0 * np.log10(1.0 / max(evm_pwr, 1e-6))

        # Differential decode on DBPSK payload (pay_syms[0] is last symbol of SYNC64)
        max_bits = min(len(pay_syms) - 1, (4 + 1024 + 4) * 8)
        diffs = pay_syms[1 : max_bits + 1] * np.conj(pay_syms[:max_bits])
        bits = (np.real(diffs) >= 0.0).astype(np.uint8)

        raw_bytes = bits_to_bytes(bits)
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
