"""Tests for USRP-DBPSK Pilot+SYNC64 modem, 1-USRP TDD HardwareManager, and /api/usrp-link endpoints."""

import numpy as np
from fastapi.testclient import TestClient

from backend.dsp.filters import apply_channel_impairments
from backend.hardware.base import RadioConfig
from backend.hardware.manager import HardwareManager
from backend.main import create_app
from backend.modem import create_modem
from backend.modem.base import ModemConfig
from backend.modem.usrp_dbpsk import DEFAULT_SAMPLE_RATE, detect_and_decode, modulate_packet
from backend.packet.protocol import PacketCodec, PayloadType


def test_usrp_dbpsk_modem_cfo_and_noise_recovery():
    cfg = ModemConfig(modulation="USRP-DBPSK", samples_per_symbol=8, sample_rate_hz=DEFAULT_SAMPLE_RATE)
    modem = create_modem(cfg)
    payload = b"USRP-2900 C-V2X LINK TEST 866MHZ"
    frame = PacketCodec.encode(seq_id=7, payload_type=PayloadType.TEXT, payload=payload)
    iq = modem.modulate(frame)

    rx = apply_channel_impairments(
        iq,
        sample_rate_hz=DEFAULT_SAMPLE_RATE,
        snr_db=16.0,
        cfo_hz=9500.0,
        timing_offset_samples=3.2,
        amplitude_scale=0.25,
        seed=42,
    )
    res = modem.demodulate(rx)
    assert res.sync_detections == 1
    assert len(res.packets) == 1
    assert res.packets[0].seq_id == 7
    assert res.packets[0].payload == payload
    assert res.cfo_hz_est is not None and abs(res.cfo_hz_est - 9500.0) < 1000.0


def test_friend_wire_format_interoperability_and_multi_burst():
    p1 = modulate_packet(11, b"HELLO FROM FRIEND LAPTOP")
    p2 = modulate_packet(12, b"SECOND BURST IN SAME WINDOW")
    gap = np.zeros(4000, dtype=np.complex64)
    combined = np.concatenate([gap, p1, gap, p2, gap])

    rx = apply_channel_impairments(
        combined,
        sample_rate_hz=DEFAULT_SAMPLE_RATE,
        snr_db=18.0,
        cfo_hz=-7200.0,
        seed=9,
    )

    pkts = detect_and_decode(rx, sample_rate=DEFAULT_SAMPLE_RATE)
    assert [p["seq"] for p in pkts] == [11, 12]
    assert [p["payload"] for p in pkts] == [b"HELLO FROM FRIEND LAPTOP", b"SECOND BURST IN SAME WINDOW"]

    # Also verify USRPDBPSKModem decodes friend-format packets
    modem = create_modem(ModemConfig(modulation="USRP-DBPSK", samples_per_symbol=8, sample_rate_hz=DEFAULT_SAMPLE_RATE))
    res = modem.demodulate(rx)
    assert len(res.packets) == 2
    assert res.packets[0].payload == b"HELLO FROM FRIEND LAPTOP"
    assert res.packets[1].payload == b"SECOND BURST IN SAME WINDOW"


def test_hardware_manager_tdd_both_and_single_role(monkeypatch):
    monkeypatch.setenv("SDR_ALLOW_MOCK_DEVICES", "true")
    mgr = HardwareManager()
    mgr.discover_devices(include_simulated=True)

    # 1-USRP TDD mode: same device assigned as 'both'
    mgr.connect("SIM-TX-001", role="both")
    assert mgr.is_tdd_single() is True
    assert mgr.get_tx_device().info.serial == "SIM-TX-001"
    assert mgr.get_rx_device().info.serial == "SIM-TX-001"

    cfg = RadioConfig(center_freq_hz=866e6, sample_rate_hz=500e3, bandwidth_hz=500e3, gain_db=30, antenna="TX/RX")
    res = mgr.configure_pair(cfg, cfg)
    assert res["tdd_single"] is True
    assert res["actual_tx"]["center_freq_hz"] == 866e6
    assert res["actual_rx"]["center_freq_hz"] == 866e6
    mgr.close_all()


def test_usrp_link_api_lifecycle(tmp_path):
    app = create_app(db_path=str(tmp_path / "test_usrp_link.db"))
    with TestClient(app) as client:
        r = client.post(
            "/api/usrp-link/start",
            json={
                "role": "both",
                "freq_mhz": 866.0,
                "tx_gain": 30.0,
                "rx_gain": 30.0,
                "include_simulated": True,
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["state"]["status"] == "online"
        assert data["state"]["freq_mhz"] == 866.0

        r_cfg = client.post("/api/usrp-link/config", json={"freq_mhz": 5890.0, "tx_gain": 35.0, "rx_gain": 32.0})
        assert r_cfg.status_code == 200
        assert r_cfg.json()["state"]["freq_mhz"] == 5890.0

        r_send = client.post("/api/usrp-link/send", json={"message": "C-V2X TEST", "repeats": 1})
        assert r_send.status_code == 200
        assert r_send.json()["entry"]["msg"] == "C-V2X TEST"

        r_stop = client.post("/api/usrp-link/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["state"]["status"] == "offline"
