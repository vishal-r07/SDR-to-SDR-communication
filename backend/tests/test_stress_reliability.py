"""Phase 7 tests: Sustained stress, large file transfer, binary input rejection, and safe shutdown."""

import os
import time
import tempfile
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.transmitter.service import parse_binary_input


def test_binary_input_strict_validation():
    assert parse_binary_input("hex", "48 45 4C 4C 4F") == b"HELLO"
    assert parse_binary_input("base64", "U0RS") == b"SDR"
    assert parse_binary_input("byte_array", "[0x41, 66, 0x43]") == b"ABC"

    with pytest.raises(ValueError):
        parse_binary_input("hex", "48 4")  # odd nibbles
    with pytest.raises(ValueError):
        parse_binary_input("hex", "ZZZZ")  # non-hex
    with pytest.raises(ValueError):
        parse_binary_input("base64", "!!!invalid!!!")
    with pytest.raises(ValueError):
        parse_binary_input("byte_array", "256, 1")


def test_large_file_transfer_and_sha256_over_api_loopback():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    app = create_app(db_path=tmp.name)

    with TestClient(app) as client:
        client.get("/api/devices?include_simulated=true")
        client.post("/api/devices/connect", json={"serial": "SIM-TX-001", "role": "tx"})
        client.post("/api/devices/connect", json={"serial": "SIM-RX-002", "role": "rx"})
        client.post(
            "/api/configure",
            json={
                "center_freq_hz": 915000000,
                "sample_rate_hz": 1000000,
                "bandwidth_hz": 1000000,
                "tx_gain_db": 30,
                "rx_gain_db": 30,
                "modulation": "GFSK",
                "samples_per_symbol": 8,
                "inter_packet_ms": 5,
            },
        )
        client.post("/api/receiver/start")

        payload = os.urandom(3500)
        r = client.post(
            "/api/transmit/file",
            files={"file": ("stress_test.bin", payload, "application/octet-stream")},
            data={"use_fec": "false"},
        )
        assert r.status_code == 200
        tx_sha = r.json()["sha256"]

        matched_file = None
        for _ in range(40):
            pkts = client.get("/api/receiver/packets").json()
            files = pkts["files"]
            if files and files[0]["complete"]:
                matched_file = files[0]
                break
            time.sleep(0.15)

        assert matched_file is not None
        assert matched_file["integrity_ok"] is True
        assert matched_file["actual_sha256"] == tx_sha
        client.post("/api/receiver/stop")
