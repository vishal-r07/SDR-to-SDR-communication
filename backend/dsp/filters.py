"""DSP filters, pulse shaping, and controlled channel impairment simulation."""

from __future__ import annotations

import numpy as np
from scipy import signal


def gaussian_taps(sps: int, bt: float = 0.5, span_symbols: int = 4) -> np.ndarray:
    """Generate normalized Gaussian pulse-shaping FIR taps."""
    n_taps = span_symbols * sps + 1
    t = np.linspace(-span_symbols / 2.0, span_symbols / 2.0, n_taps)
    alpha = np.sqrt(np.log(2.0) / 2.0) / bt
    taps = np.exp(-((np.pi * alpha * t) ** 2))
    taps /= np.sum(taps)
    return taps.astype(np.float64)


def rrc_taps(sps: int, alpha: float = 0.35, span_symbols: int = 6) -> np.ndarray:
    """Generate Root-Raised-Cosine (RRC) FIR filter taps."""
    n_taps = span_symbols * sps + 1
    t = np.arange(-(n_taps // 2), n_taps // 2 + 1, dtype=np.float64) / float(sps)
    h = np.zeros_like(t)
    for i, ti in enumerate(t):
        if abs(ti) < 1e-12:
            h[i] = 1.0 - alpha + (4.0 * alpha / np.pi)
        elif alpha > 0 and abs(abs(ti) - 1.0 / (4.0 * alpha)) < 1e-12:
            h[i] = (alpha / np.sqrt(2.0)) * (
                (1.0 + 2.0 / np.pi) * np.sin(np.pi / (4.0 * alpha))
                + (1.0 - 2.0 / np.pi) * np.cos(np.pi / (4.0 * alpha))
            )
        else:
            num = np.sin(np.pi * ti * (1.0 - alpha)) + 4.0 * alpha * ti * np.cos(np.pi * ti * (1.0 + alpha))
            den = np.pi * ti * (1.0 - (4.0 * alpha * ti) ** 2)
            h[i] = num / den
    h /= np.sqrt(np.sum(h**2))
    return h


def apply_channel_impairments(
    iq: np.ndarray,
    sample_rate_hz: float,
    snr_db: float | None = None,
    cfo_hz: float = 0.0,
    timing_offset_samples: float = 0.0,
    sample_rate_ppm: float = 0.0,
    amplitude_scale: float = 1.0,
    seed: int = 42,
) -> np.ndarray:
    """Apply controlled RF/channel impairments to complex IQ samples for DSP validation."""
    out = iq.astype(np.complex128, copy=True) * amplitude_scale

    # Fractional timing offset & sample-rate mismatch via cubic/linear interpolation
    if abs(timing_offset_samples) > 1e-6 or abs(sample_rate_ppm) > 1e-6:
        rate_ratio = 1.0 + sample_rate_ppm * 1e-6
        idx = np.arange(len(out), dtype=np.float64) * rate_ratio + timing_offset_samples
        valid = (idx >= 0) & (idx <= len(out) - 1)
        idx_clipped = np.clip(idx[valid], 0, len(out) - 1)
        re = np.interp(idx_clipped, np.arange(len(out)), out.real)
        im = np.interp(idx_clipped, np.arange(len(out)), out.imag)
        out = re + 1j * im

    # Carrier Frequency Offset (CFO)
    if abs(cfo_hz) > 1e-6:
        n = np.arange(len(out), dtype=np.float64)
        out *= np.exp(1j * 2.0 * np.pi * cfo_hz * n / sample_rate_hz)

    # Additive White Gaussian Noise (AWGN)
    if snr_db is not None:
        sig_power = float(np.mean(np.abs(out) ** 2))
        if sig_power > 0:
            noise_power = sig_power / (10.0 ** (snr_db / 10.0))
            sigma = np.sqrt(noise_power / 2.0)
            rng = np.random.default_rng(seed)
            noise = rng.normal(0.0, sigma, len(out)) + 1j * rng.normal(0.0, sigma, len(out))
            out += noise

    return out.astype(np.complex64)
