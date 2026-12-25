#!/usr/bin/env python3
"""UNO Q #1 — Vehicle A Edge Agent (2 GB RAM optimized, standalone).

Pipeline:
  CAN (/dev/ttyHS1 or can0) / --sim-vehicle
    -> CANSignalGateway (allowlist, DLC, range, rate, NavIC validity)
    -> CanonicalVehicleState -> VEILX_LAB_CAM / DENM
    -> LabPKI ECDSA P-256 Sign (or ECDH + AES-256-GCM Private Diagnostic)
    -> RFSafetyGate (no auto TX without explicit arming)
    -> VEILXRawFrame + Custom 500 kSps DBPSK PHY -> USRP-2900 #1
  + Lightweight HTTP status/control endpoint on :8761 for Laptop Console.
"""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys
import threading
import time
from typing import Any, Dict

import numpy as np

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "unoq_v2v"))

from backend.veilx.its_messages.cam_denm import CAMMessage, ITS_EPOCH_UNIX_OFFSET_MS, encode_cam_uper
from backend.veilx.safety.rf_gate import RFSafetyGateState
from backend.veilx.security.pki import ITS_AID_CAM, LabPKI
from backend.veilx.security.private_session import PrivateSessionManager
from backend.veilx.transport.raw_frame import MSG_TYPE_PUBLIC_CAM, VEILXRawFrame, encode_veilx_raw_frame
from backend.veilx.vehicle.can_gateway import CANSignalGateway
from backend.veilx.vehicle.canonical import CanonicalVehicleState
from pc5_lite import SAMPLE_RATE, modulate_packet


class VehicleAAgent:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.pki = LabPKI(pki_dir=args.pki_dir)
        self.priv_mgr = PrivateSessionManager(self.pki, self.pki.veh_a)
        self.can_gw = CANSignalGateway(inline_blocking=True)
        self.canonical = CanonicalVehicleState(station_id=1001, provenance="SIMULATED" if args.sim_vehicle else "CAN_HARDWARE")
        self.rf_gate = RFSafetyGateState(freq_hz=args.freq, tx_gain_db=args.tx_gain, attenuation_db=args.attenuation_db)
        self.seq = 1
        self.tx_count = 0
        self.last_error: str | None = None
        self.usrp = None
        self.tx_stream = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

        if args.arm_conducted:
            ok, msg = self.rf_gate.arm(
                radio_serial=args.serial,
                freq_hz=args.freq,
                tx_gain_db=args.tx_gain,
                test_mode="CABLED_ATTENUATED",
                attenuation_db=args.attenuation_db,
                authorised_confirmed=True,
            )
            if not ok:
                raise RuntimeError(msg)

    def open_radio(self) -> None:
        if self.args.no_radio:
            return
        import uhd

        addr = "type=b200" if self.args.serial == "auto" else f"type=b200,serial={self.args.serial}"
        self.usrp = uhd.usrp.MultiUSRP(addr)
        self.usrp.set_tx_rate(SAMPLE_RATE, 0)
        self.usrp.set_tx_antenna("TX/RX", 0)
        self.usrp.set_tx_freq(uhd.libpyuhd.types.tune_request(self.args.freq), 0)
        self.usrp.set_tx_gain(self.args.tx_gain, 0)
        st_args = uhd.usrp.StreamArgs("fc32", "sc16")
        st_args.channels = [0]
        self.tx_stream = self.usrp.get_tx_stream(st_args)

    def run_loop(self) -> None:
        uhd = None
        if not self.args.no_radio:
            import uhd as _uhd
            uhd = _uhd

        period_s = 1.0 / max(0.5, self.args.rate_hz)
        pad = np.zeros(1024, dtype=np.complex64)

        while not self._stop.is_set():
            t0 = time.monotonic()
            if self.args.sim_vehicle:
                self.canonical.speed_mps = 18.0
                self.canonical.heading_deg = 90.0
                self.canonical.generation_time_ms = int(time.time() * 1000)

            if self.rf_gate.armed and self.canonical.gnss_fix_valid and self.canonical.latitude_deg is not None:
                its_ms = max(0, int(time.time() * 1000) - ITS_EPOCH_UNIX_OFFSET_MS)
                cam = CAMMessage(
                    station_id=self.canonical.station_id,
                    generation_delta_time=its_ms % 65536,
                    station_type=self.canonical.station_category,
                    latitude_deg=self.canonical.latitude_deg,
                    longitude_deg=self.canonical.longitude_deg,
                    altitude_m=self.canonical.altitude_m or 0.0,
                    heading_deg=self.canonical.heading_deg,
                    speed_mps=self.canonical.speed_mps,
                    drive_direction=self.canonical.drive_direction,
                    longitudinal_accel_mps2=self.canonical.longitudinal_accel_mps2,
                    yaw_rate_dps=self.canonical.yaw_rate_dps,
                    vehicle_length_m=self.canonical.vehicle_length_m,
                    vehicle_width_m=self.canonical.vehicle_width_m,
                    brake_pedal_engaged=self.canonical.brake_active,
                    gas_pedal_engaged=self.canonical.speed_mps > 0.5,
                    emergency_brake_engaged=self.canonical.emergency_brake,
                )
                signed = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, encode_cam_uper(cam))
                raw_frame = encode_veilx_raw_frame(
                    VEILXRawFrame(msg_type=MSG_TYPE_PUBLIC_CAM, seq_id=self.seq, payload=signed)
                )
                if self.tx_stream is not None:
                    md = uhd.types.TXMetadata()
                    md.start_of_burst = True
                    md.end_of_burst = True
                    iq = np.concatenate([pad, modulate_packet(self.seq, raw_frame, amp=0.55), pad])[None, :]
                    self.tx_stream.send(iq, md, timeout=1.0)
                    self.rf_gate.tx_active = True
                self.tx_count += 1
                self.seq = (self.seq % 65535) + 1

            dt = time.monotonic() - t0
            if dt < period_s:
                self._stop.wait(period_s - dt)

    def snapshot(self) -> Dict[str, Any]:
        return {
            "node": "Vehicle-A (UNO Q #1)",
            "radio_mode": "VEILX_SECURE_RAW_SDR" if self.rf_gate.armed else "SIMULATION_ONLY",
            "tx_count": self.tx_count,
            "rf_gate": self.rf_gate.to_dict(),
            "canonical": self.canonical.model_dump(),
            "can_gateway": {"passed": self.can_gw.passed_count, "blocked": self.can_gw.blocked_count},
            "last_error": self.last_error,
        }


def main() -> None:
    p = argparse.ArgumentParser(description="VEIL-X Vehicle A Edge Agent (UNO Q #1)")
    p.add_argument("--serial", default="auto")
    p.add_argument("--freq", type=float, default=866.0e6)
    p.add_argument("--tx-gain", type=float, default=30.0)
    p.add_argument("--attenuation-db", type=float, default=30.0)
    p.add_argument("--rate-hz", type=float, default=2.0)
    p.add_argument("--http-port", type=int, default=8761)
    p.add_argument("--pki-dir", default=os.path.join(REPO_ROOT, "backend", "data", "lab_pki"))
    p.add_argument("--sim-vehicle", action="store_true")
    p.add_argument("--arm-conducted", action="store_true", help="Explicitly arm conducted RF TX (>=30dB atten)")
    p.add_argument("--no-radio", action="store_true")
    args = p.parse_args()

    agent = VehicleAAgent(args)
    agent.open_radio()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_GET(self):
            if self.path == "/status":
                raw = json.dumps(agent.snapshot()).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_response(HTTPStatus.NOT_FOUND)
            self.end_headers()

        def do_POST(self):
            if self.path == "/disarm":
                agent.rf_gate.disarm()
                self.send_response(HTTPStatus.OK)
                self.end_headers()
                return
            self.send_response(HTTPStatus.NOT_FOUND)
            self.end_headers()

    srv = ThreadingHTTPServer(("0.0.0.0", args.http_port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"[VEH-A] Running on :{args.http_port} | armed={agent.rf_gate.armed} | freq={args.freq/1e6:.2f} MHz")
    try:
        agent.run_loop()
    except KeyboardInterrupt:
        pass
    finally:
        agent._stop.set()
        agent.rf_gate.disarm()
        srv.shutdown()


if __name__ == "__main__":
    main()
