"""Real-time RF & DSP signal metrics (power, noise floor, SNR, FFT spectrum, IQ constellation)."""

from __future__ import annotations

from typing import Dict, List
import numpy as np


def compute_signal_metrics(
    iq: np.ndarray,
    sample_rate_hz: float,
    fft_size: int = 512,
    waveform_points: int = 128,
    constellation_points: int = 128,
) -> Dict[str, object]:
    """Compute genuine measured/estimated RF metrics from captured IQ samples."""
    if len(iq) == 0:
        return {
            "rssi_dbfs": None,
            "noise_floor_dbfs": None,
            "snr_db": None,
            "peak_amplitude": 0.0,
            "signal_detected": False,
            "spectrum_freqs_hz": [],
            "spectrum_db": [],
            "waveform_i": [],
            "waveform_q": [],
            "constellation": [],
        }

    mag2 = np.abs(iq) ** 2
    mean_power = float(np.mean(mag2))
    rssi_dbfs = float(10.0 * np.log10(max(mean_power, 1e-12)))
    peak_amp = float(np.max(np.abs(iq)))

    # FFT Spectrum
    n_fft = min(fft_size, len(iq))
    seg = iq[:n_fft]
    win = np.hanning(n_fft)
    spec = np.fft.fftshift(np.fft.fft(seg * win))
    psd = np.abs(spec) ** 2 / (np.sum(win**2) + 1e-12)
    psd_db = 10.0 * np.log10(np.maximum(psd, 1e-12))
    freqs = np.fft.fftshift(np.fft.fftfreq(n_fft, d=1.0 / sample_rate_hz))

    # Noise floor estimate: 20th percentile of PSD bins; SNR = peak/median signal vs noise floor
    noise_floor_dbfs = float(np.percentile(psd_db, 20))
    peak_bin_db = float(np.max(psd_db))
    snr_est = max(0.0, peak_bin_db - noise_floor_dbfs)
    signal_detected = bool(rssi_dbfs > -55.0 and snr_est > 6.0)

    # Decimate waveform for UI charting
    step_w = max(1, len(iq) // waveform_points)
    wf = iq[::step_w][:waveform_points]

    step_c = max(1, len(iq) // constellation_points)
    cs = iq[::step_c][:constellation_points]

    return {
        "rssi_dbfs": round(rssi_dbfs, 2),
        "noise_floor_dbfs": round(noise_floor_dbfs, 2),
        "snr_db": round(snr_est, 2),
        "peak_amplitude": round(peak_amp, 4),
        "signal_detected": signal_detected,
        "spectrum_freqs_hz": [round(float(f), 1) for f in freqs],
        "spectrum_db": [round(float(v), 2) for v in psd_db],
        "waveform_i": [round(float(x.real), 4) for x in wf],
        "waveform_q": [round(float(x.imag), 4) for x in wf],
        "constellation": [{"i": round(float(x.real), 4), "q": round(float(x.imag), 4)} for x in cs],
    }
