"""Backend API & End-to-End Integration Tests (using FastAPI TestClient)."""

import time
import tempfile
from pathlib import Path
from fastapi.testclient import TestClient

from backend.main import create_app


def _make_client():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    app = create_app(db_path=tmp.name)
    return TestClient(app)


def test_health_and_diagnostics():
    with _make_client() as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert "GFSK" in data["supported_modulations"]

        d = client.get("/api/diagnostics")
        assert d.status_code == 200
        assert "drivers" in d.json()


def test_end_to_end_text_and_file_over_simulated_sdr_pair():
    with _make_client() as client:
        # Discover simulated pair explicitly
        r = client.get("/api/devices?include_simulated=true")
        assert r.status_code == 200
        serials = {d["serial"] for d in r.json()["devices"]}
        assert "SIM-TX-001" in serials and "SIM-RX-002" in serials

        # Connect TX and RX
        assert client.post("/api/devices/connect", json={"serial": "SIM-TX-001", "role": "tx"}).status_code == 200
        assert client.post("/api/devices/connect", json={"serial": "SIM-RX-002", "role": "rx"}).status_code == 200

        # Configure
        cfg = {
            "center_freq_hz": 915000000,
            "sample_rate_hz": 1000000,
            "bandwidth_hz": 1000000,
            "tx_gain_db": 30,
            "rx_gain_db": 30,
            "modulation": "GFSK",
            "samples_per_symbol": 8,
        }
        assert client.post("/api/configure", json=cfg).status_code == 200

        # Start RX before TX
        assert client.post("/api/receiver/start").status_code == 200

        # Transmit text
        msg = "HELLO SDR COMMUNICATION SYSTEM"
        tx_res = client.post("/api/transmit/text", json={"text": msg})
        assert tx_res.status_code == 200
        tx_sha = tx_res.json()["sha256"]

        # Poll receiver for reconstructed text
        reconstructed = ""
        rx_sha = None
        for _ in range(30):
            pkts = client.get("/api/receiver/packets").json()
            reconstructed = pkts["reconstructed_text"]
            rx_sha = pkts["reconstructed_text_sha256"]
            if reconstructed == msg:
                break
            time.sleep(0.1)

        assert reconstructed == msg
        assert rx_sha == tx_sha
        client.post("/api/receiver/stop")


def test_validation_run_and_report_exports():
    with _make_client() as client:
        r = client.post("/api/validation/run", json={"stress_packets": 10, "stress_payload_bytes": 128})
        assert r.status_code == 200
        rep = r.json()
        test_id = rep["test_id"]
        # Physical hardware is unavailable, so Test 1/2/5/6 are HARDWARE UNAVAILABLE and final_result is WARNING
        assert rep["final_result"] == "WARNING"
        by_id = {t["id"]: t for t in rep["tests"]}
        assert by_id["test_1"]["state"] == "HARDWARE UNAVAILABLE"
        assert by_id["test_3"]["state"] == "PASS"
        assert by_id["test_4"]["state"] == "PASS"
        assert by_id["test_7"]["state"] == "PASS"
        assert by_id["test_8"]["state"] == "PASS"

        # Exports
        assert client.get(f"/api/validation/{test_id}/export/json").status_code == 200
        assert client.get(f"/api/validation/{test_id}/export/csv").status_code == 200
        assert client.get(f"/api/validation/{test_id}/export/html").status_code == 200
