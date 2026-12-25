"""Tests for 3GPP Release 14 LTE-V2X PC5 frame codec and VEIL-X 2-SDR V2V endpoints."""

import time
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.veilx.lte_v2x.pc5_frame import (
    LCID_ITS_V2X,
    LCID_V2V_CHAT,
    PC5Rel14Frame,
    decode_pc5_rel14_frame,
    encode_pc5_rel14_frame,
)


def test_pc5_rel14_frame_roundtrip_and_crc24a():
    frame = PC5Rel14Frame(
        dfn=512,
        subframe=7,
        priority=2,
        resource_reservation=1,
        freq_resource_loc=12,
        time_gap=3,
        mcs=7,
        retransmission_idx=0,
        src_l2_id=1001,
        dst_l2_id=0xFFFFFF,
        lcid=LCID_ITS_V2X,
        payload=b"SECURED_CAM_UPER_PAYLOAD",
    )
    raw = encode_pc5_rel14_frame(frame)
    decoded = decode_pc5_rel14_frame(raw)
    assert decoded is not None
    assert decoded.dfn == 512
    assert decoded.subframe == 7
    assert decoded.priority == 2
    assert decoded.mcs == 7
    assert decoded.src_l2_id == 1001
    assert decoded.dst_l2_id == 0xFFFFFF
    assert decoded.lcid == LCID_ITS_V2X
    assert decoded.payload == b"SECURED_CAM_UPER_PAYLOAD"
    assert decoded.crc24a_ok is True

    # Corrupt 1 bit -> CRC-24A must reject
    corrupted = bytearray(raw)
    corrupted[-1] ^= 0x01
    assert decode_pc5_rel14_frame(bytes(corrupted)) is None


def test_veilx_2sdr_v2v_and_chat_endpoints(tmp_path):
    app = create_app(db_path=str(tmp_path / "test_v2v_pc5.db"))
    with TestClient(app) as client:
        r_start = client.post(
            "/api/veilx/sdr/start",
            json={"freq_mhz": 5890.0, "tx_gain": 30.0, "rx_gain": 30.0, "include_simulated": True, "prefer_simulated": True},
        )
        assert r_start.status_code == 200
        st = r_start.json()
        assert st["sdr_link"]["active"] is True
        assert st["sdr_link"]["freq_mhz"] == 5890.0

        r_chat = client.post(
            "/api/veilx/sdr/chat",
            json={"message": "EMERGENCY BRAKE AHEAD", "sender": "Vehicle-A", "repeats": 1},
        )
        assert r_chat.status_code == 200
        entry = r_chat.json()["entry"]
        assert entry["pc5"]["release"] == "3GPP Rel-14 LTE-V2X PC5 (Mode 4)"
        assert entry["pc5"]["lcid"] == LCID_V2V_CHAT

        # Wait briefly for simulated RX decode loop to process the PC5 frame
        time.sleep(0.55)
        r_state = client.get("/api/veilx/state")
        assert r_state.status_code == 200
        state_json = r_state.json()
        assert state_json["sdr_link"]["pc5_tx_frames"] >= 1
        assert state_json["sdr_link"]["pc5_rx_frames"] >= 1
        assert len(state_json["v2v_chat"]["received"]) >= 1
        assert state_json["v2v_chat"]["received"][0]["msg"] == "EMERGENCY BRAKE AHEAD"

        r_stop = client.post("/api/veilx/sdr/stop")
        assert r_stop.status_code == 200
        assert r_stop.json()["sdr_link"]["active"] is False
