"""VEIL-X End-to-End Tests: Vehicle Sim, CAN Gateway, ASN.1 UPER CAM/DENM, PKI Security, Plausibility, Safety & API."""

import tempfile
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.veilx.config import ExecutionMode
from backend.veilx.engine import VeilXEngine
from backend.veilx.its_messages.cam_denm import (
    DENMMessage,
    cam_from_vehicle_state,
    decode_cam_uper,
    decode_denm_uper,
    encode_cam_uper,
    encode_denm_uper,
)
from backend.veilx.vehicle.simulator import VehicleSimulator, VehicleState


def test_cam_and_denm_uper_roundtrip():
    st = VehicleState("Vehicle-A", 1001, x_m=120.0, y_m=-1.8, heading_deg=45.5, speed_mps=22.34, accel_mps2=-3.2, emergency_brake=True)
    cam = cam_from_vehicle_state(st)
    encoded = encode_cam_uper(cam)
    decoded = decode_cam_uper(encoded)
    assert decoded.station_id == 1001
    assert abs(decoded.speed_mps - 22.34) < 0.02
    assert abs(decoded.heading_deg - 45.5) < 0.2
    assert decoded.emergency_brake_engaged is True

    denm = DENMMessage(1001, 1001, 7, 100000, 100000, 0, 12.8448, 77.6632, 1, 15, 99, 1)
    d_enc = encode_denm_uper(denm)
    d_dec = decode_denm_uper(d_enc)
    assert d_dec.cause_code == 99
    assert d_dec.sub_cause_code == 1
    assert d_dec.sequence_number == 7


def test_veilx_all_adversarial_security_attacks():
    eng = VeilXEngine()
    attacks = [
        "valid_signed_cam",
        "modified_payload",
        "invalid_signature",
        "unknown_certificate",
        "expired_certificate",
        "revoked_certificate",
        "replay_message",
        "malformed_asn1",
        "invalid_can_frame",
        "can_rate_abuse",
        "out_of_range_speed",
        "permission_denied",
    ]
    for atk in attacks:
        res = eng.run_attack_test(atk)
        assert res["passed"] is True, f"Attack test {atk} failed: {res}"


def test_veilx_scenarios_and_real_pc5_honesty():
    eng = VeilXEngine()
    # REAL_PC5 must refuse to fake LTE-V2X on Windows
    with pytest.raises(RuntimeError):
        eng.pc5.set_mode(ExecutionMode.REAL_PC5)

    # Scenario 2: Emergency braking -> EMERGENCY WARNING
    eng.apply_scenario("emergency_braking")
    snap = eng.snapshot()
    assert snap["vehicle_a"]["emergency_brake"] is True

    # Scenario 7: Signed false telemetry -> valid sig, AUTHENTIC_BUT_SUSPICIOUS
    eng.apply_scenario("signed_false_telemetry")
    cam = cam_from_vehicle_state(eng.sim_a.state)
    cam.speed_mps = 38.0
    sec = eng.pki.sign_message(eng.pki.veh_a, 36, encode_cam_uper(cam))
    eng._process_secured_v2x(sec, "SIMULATED")
    # Second message 0.2s later with stationary position -> speed mismatch caught
    import time
    time.sleep(0.1)
    sec2 = eng.pki.sign_message(eng.pki.veh_a, 36, encode_cam_uper(cam))
    res2 = eng._process_secured_v2x(sec2, "SIMULATED")
    assert res2["security_valid"] is True
    assert res2["plausibility"]["classification"] == "AUTHENTIC_BUT_SUSPICIOUS"


def test_veilx_api_routes():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    app = create_app(db_path=tmp.name)
    with TestClient(app) as client:
        assert client.get("/api/veilx/state").status_code == 200
        assert client.get("/api/veilx/scenarios").status_code == 200
        assert client.post("/api/veilx/scenario", json={"scenario_id": "intersection_collision"}).status_code == 200
        r = client.post("/api/veilx/security/attack", json={"attack_type": "replay_message"})
        assert r.status_code == 200
        assert r.json()["passed"] is True
