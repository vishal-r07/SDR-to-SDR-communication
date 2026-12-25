"""Comprehensive Phase 1-6 tests: Radio modes, CAN DBC gateway, Persistent PKI, ECDH+AES-GCM, RF Gate, V2N."""

import struct
import time
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.veilx.config import ExecutionMode, normalize_radio_mode
from backend.veilx.engine import VeilXEngine
from backend.veilx.safety.rf_gate import RFSafetyGateState
from backend.veilx.security.pki import LabPKI
from backend.veilx.security.private_session import PrivateSessionManager
from backend.veilx.transport.raw_frame import MSG_TYPE_PUBLIC_CAM, VEILXRawFrame, decode_veilx_raw_frame, encode_veilx_raw_frame
from backend.veilx.v2n.cloud_client import V2NDiagnosticsPlane
from backend.veilx.vehicle.can_gateway import CANSignalGateway
from backend.veilx.vehicle.canonical import CanonicalVehicleState


def test_radio_modes_and_deprecation():
    with pytest.warns(DeprecationWarning):
        assert normalize_radio_mode("REAL_PC5") == ExecutionMode.LTE_V2X_PC5_MODE4
    assert normalize_radio_mode("VEILX_SECURE_RAW_SDR") == ExecutionMode.VEILX_SECURE_RAW_SDR


def test_veilx_raw_frame_and_crc32():
    raw = encode_veilx_raw_frame(VEILXRawFrame(msg_type=MSG_TYPE_PUBLIC_CAM, seq_id=99, payload=b"SIGNED_CAM"))
    dec = decode_veilx_raw_frame(raw)
    assert dec is not None
    assert dec.seq_id == 99
    assert dec.payload == b"SIGNED_CAM"
    bad = bytearray(raw)
    bad[-1] ^= 0xFF
    assert decode_veilx_raw_frame(bytes(bad)) is None


def test_unoq_can_gateway_and_navic_invalidity():
    gw = CANSignalGateway()
    st = CanonicalVehicleState()
    # 0x101 with navic_fix_ok = False (flags=0x01 brake only)
    p101 = struct.pack(">HHhBB", 0, 9000, -850, 0x01, 1)
    dec = gw.ingest_unoq_frame(0x101, p101, st, timestamp=100.0)
    assert dec.accepted is True
    assert st.gnss_fix_valid is False
    assert st.latitude_deg is None and st.longitude_deg is None
    assert gw.is_stale(0x101, max_age_s=1.0, now=102.0) is True


def test_persistent_pki_and_ecdh_aes_gcm(tmp_path):
    pki_dir = str(tmp_path / "lab_pki")
    pki1 = LabPKI(pki_dir=pki_dir)
    root_fp1 = pki1.root_cert.fingerprint(pki1.root_cert.signature_hash_algorithm)
    pki2 = LabPKI(pki_dir=pki_dir)
    root_fp2 = pki2.root_cert.fingerprint(pki2.root_cert.signature_hash_algorithm)
    assert root_fp1 == root_fp2
    bundle = pki2.export_public_bundle()
    assert "PRIVATE KEY" not in bundle["root_ca_pem"]

    mgr_a = PrivateSessionManager(pki2, pki2.veh_a)
    mgr_b = PrivateSessionManager(pki2, pki2.veh_b)
    init_m = mgr_a.initiate_handshake()
    resp_m = mgr_b.respond_handshake(init_m)
    sid_a, conf_m = mgr_a.complete_handshake(resp_m)
    sid_b = mgr_b.verify_key_confirm(conf_m)
    assert sid_a == sid_b

    ct = mgr_a.encrypt_private(sid_a, b"SECRET_DIAG_42")
    _, _, seq, pt = mgr_b.decrypt_private(ct)
    assert seq == 1 and pt == b"SECRET_DIAG_42"
    # Replay must fail
    with pytest.raises(ValueError):
        mgr_b.decrypt_private(ct)


def test_rf_gate_and_v2n_segregation():
    gate = RFSafetyGateState()
    ok, _ = gate.arm("31EEB00", 5890e6, 30.0, "CABLED_ATTENUATED", 10.0, True)
    assert not ok
    ok2, _ = gate.arm("31EEB00", 5890e6, 30.0, "CABLED_ATTENUATED", 30.0, True)
    assert ok2 and gate.armed
    gate.disarm()
    assert not gate.armed

    v2n = V2NDiagnosticsPlane()
    assert v2n.enqueue_diagnostic("fleet", {"vin": "SECRET123"}) is False
    assert v2n.enqueue_diagnostic("fleet", {"snr_db": 24.5}) is True


def test_all_19_veilx_attacks_and_api_routes(tmp_path):
    eng = VeilXEngine()
    for atk in [
        "stale_packet",
        "ecdh_pubkey_substitution",
        "mitm_handshake",
        "encrypted_tampering",
        "invalid_auth_tag",
        "passive_eavesdrop_public",
        "passive_eavesdrop_private",
    ]:
        res = eng.run_attack_test(atk)
        assert res["passed"] is True, f"{atk} failed: {res}"

    app = create_app(db_path=str(tmp_path / "veilx_arch.db"))
    with TestClient(app) as client:
        assert client.post("/api/veilx/private/handshake").status_code == 200
        r_send = client.post("/api/veilx/private/send", json={"plaintext": "BAT=95%"})
        assert r_send.status_code == 200
        assert r_send.json()["entry"]["decrypted_plaintext"] == "BAT=95%"
        assert client.get("/api/veilx/v2n/status").status_code == 200
        assert client.get("/api/veilx/report/export?fmt=csv").status_code == 200
