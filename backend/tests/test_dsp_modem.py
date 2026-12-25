"""Phase 3 tests: Digital modems and DSP robustness under controlled impairments."""

import numpy as np
import pytest

from backend.dsp.filters import apply_channel_impairments
from backend.dsp.metrics import compute_signal_metrics
from backend.modem import create_modem
from backend.modem.base import ModemConfig
from backend.packet.protocol import PacketCodec, PayloadType


@pytest.mark.parametrize("modulation", ["GFSK", "2-FSK", "BPSK", "QPSK"])
def test_all_modems_clean_loopback(modulation: str):
    cfg = ModemConfig(modulation=modulation, samples_per_symbol=8, sample_rate_hz=1_000_000.0)
    modem = create_modem(cfg)
    payload = b"HELLO SDR COMMUNICATION SYSTEM"
    frame = PacketCodec.encode(seq_id=42, payload_type=PayloadType.TEXT, payload=payload)
    iq = modem.modulate(frame)
    assert np.max(np.abs(iq)) <= 0.75  # no clipping

    res = modem.demodulate(iq)
    assert res.sync_detections >= 1
    assert res.crc_failures == 0
    assert len(res.packets) == 1
    assert res.packets[0].seq_id == 42
    assert res.packets[0].payload == payload


def test_gfsk_robustness_under_impairments():
    cfg = ModemConfig(modulation="GFSK", samples_per_symbol=8, sample_rate_hz=1_000_000.0)
    modem = create_modem(cfg)
    payload = b"RF_IMPAIRMENT_STRESS_TEST_PAYLOAD_0123456789"
    frame = PacketCodec.encode(seq_id=10, payload_type=PayloadType.TEXT, payload=payload)
    iq = modem.modulate(frame)

    # 1. AWGN (SNR 18 dB)
    rx1 = apply_channel_impairments(iq, cfg.sample_rate_hz, snr_db=18.0, seed=1)
    assert modem.demodulate(rx1).packets[0].payload == payload

    # 2. Carrier Frequency Offset (+8 kHz)
    rx2 = apply_channel_impairments(iq, cfg.sample_rate_hz, snr_db=22.0, cfo_hz=8000.0, seed=2)
    r2 = modem.demodulate(rx2)
    assert len(r2.packets) == 1
    assert r2.packets[0].payload == payload
    assert r2.cfo_hz_est is not None and abs(r2.cfo_hz_est - 8000.0) < 3500.0

    # 3. Fractional timing offset (+3.4 samples) + amplitude scaling (0.15x)
    rx3 = apply_channel_impairments(
        iq, cfg.sample_rate_hz, snr_db=22.0, timing_offset_samples=3.4, amplitude_scale=0.15, seed=3
    )
    assert modem.demodulate(rx3).packets[0].payload == payload

    # 4. Sample-rate mismatch (+80 ppm)
    rx4 = apply_channel_impairments(iq, cfg.sample_rate_hz, snr_db=22.0, sample_rate_ppm=80.0, seed=4)
    assert modem.demodulate(rx4).packets[0].payload == payload

    # 5. Packet truncation must NOT yield a valid packet
    truncated = iq[: len(iq) // 2]
    r5 = modem.demodulate(truncated)
    assert len(r5.packets) == 0


def test_signal_metrics_computation():
    cfg = ModemConfig(modulation="GFSK", samples_per_symbol=8, sample_rate_hz=1_000_000.0)
    modem = create_modem(cfg)
    frame = PacketCodec.encode(seq_id=1, payload_type=PayloadType.TEXT, payload=b"METRICS")
    iq = modem.modulate(frame)
    m = compute_signal_metrics(iq, cfg.sample_rate_hz)
    assert m["signal_detected"] is True
    assert len(m["spectrum_db"]) > 0
    assert len(m["waveform_i"]) > 0
