#!/usr/bin/env python3
"""UNO Q #2 — Vehicle B Edge Agent (2 GB RAM optimized, standalone).

Pipeline:
  USRP-2900 #2 -> 500 kSps DBPSK Pilot+SYNC64 Demod -> VEILXRawFrame (CRC-32)
    -> LabPKI ECDSA P-256 Verify + Freshness + Replay Cache
    -> VEILX_LAB_CAM / DENM Decode -> PhysicalPlausibilityEngine
    -> SafetyDecisionEngine (local HMI warning, works without laptop/cloud)
  + Lightweight HTTP status endpoint on :8762 for Laptop Engineering Console.
"""

from __future__ import annotations

import argparse
import collections
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import queue
import sys
import threading
import time
from typing import Any, Deque, Dict

import numpy as np

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "unoq_v2v"))

from backend.veilx.its_messages.cam_denm import decode_cam_uper, decode_denm_uper
from backend.veilx.safety.collision import SafetyDecisionEngine
from backend.veilx.security.pki import ITS_AID_CAM, ITS_AID_DENM, LabPKI
from backend.veilx.security.plausibility import PhysicalPlausibilityEngine
from backend.veilx.transport.raw_frame import decode_veilx_raw_frame
from backend.veilx.vehicle.simulator import VehicleState
from pc5_lite import SAMPLE_RATE, detect_and_decode


class VehicleBAgent:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.pki = LabPKI(pki_dir=args.pki_dir)
        self.plausibility = PhysicalPlausibilityEngine()
        self.veh_b_state = VehicleState("Vehicle-B", 1002, x_m=30.0, y_m=-1.8, speed_mps=18.0)

        self.rx_frames = 0
        self.valid_sig_count = 0
        self.rejected_sig_count = 0
        self.last_rx_time: float | None = None
        self.last_safety = SafetyDecisionEngine.evaluate(self.veh_b_state, None, None, False, "INSUFFICIENT_EVIDENCE", None)
        self.recent_events: Deque[Dict[str, Any]] = collections.deque(maxlen=40)

        self._stop = threading.Event()
        self._decode_q: queue.Queue = queue.Queue(maxsize=4)
        self._seen: Deque[tuple] = collections.deque(maxlen=128)
        self.usrp = None
        self.rx_stream = None

    def open_radio(self) -> None:
        if self.args.no_radio:
            return
        import uhd

        addr = "type=b200" if self.args.serial == "auto" else f"type=b200,serial={self.args.serial}"
        self.usrp = uhd.usrp.MultiUSRP(addr)
        self.usrp.set_rx_rate(SAMPLE_RATE, 0)
        self.usrp.set_rx_antenna("TX/RX", 0)
        self.usrp.set_rx_freq(uhd.libpyuhd.types.tune_request(self.args.freq), 0)
        self.usrp.set_rx_gain(self.args.rx_gain, 0)
        st_args = uhd.usrp.StreamArgs("fc32", "sc16")
        st_args.channels = [0]
        self.rx_stream = self.usrp.get_rx_stream(st_args)

    def _decode_worker(self) -> None:
        while not self._stop.is_set():
            try:
                win = self._decode_q.get(timeout=0.25)
            except queue.Empty:
                continue
            for p in detect_and_decode(win, sample_rate=SAMPLE_RATE):
                key = (p["seq"], p["payload"])
                if key in self._seen:
                    continue
                self._seen.append(key)

                vx = decode_veilx_raw_frame(p["payload"])
                if vx is None:
                    continue
                self.rx_frames += 1

                sec = self.pki.verify_message(vx.payload)
                if not sec.valid:
                    self.rejected_sig_count += 1
                    self.recent_events.appendleft(
                        {"time": time.time(), "stage": "SECURITY_REJECTED", "status": sec.status_code, "reason": sec.reason}
                    )
                    continue

                self.valid_sig_count += 1
                self.last_rx_time = time.time()
                cam = decode_cam_uper(sec.payload) if sec.its_aid == ITS_AID_CAM else None
                denm = decode_denm_uper(sec.payload) if sec.its_aid == ITS_AID_DENM else None
                plaus = self.plausibility.evaluate(sec, cam, self.last_rx_time)
                self.last_safety = SafetyDecisionEngine.evaluate(
                    self.veh_b_state, cam, denm, True, plaus.classification, sec.message_age_ms
                )
                self.recent_events.appendleft(
                    {
                        "time": self.last_rx_time,
                        "stage": "SAFETY_EVALUATED",
                        "snr_db": round(float(p["snr_db"]), 1),
                        "cfo_hz": round(float(p["cfo_hz"]), 1),
                        "plausibility": plaus.classification,
                        "warning": self.last_safety.warning_level,
                    }
                )
                print(
                    f"[VEH-B] RX #{vx.seq_id} | SNR={p['snr_db']:.1f}dB | {sec.status_code} | "
                    f"Plaus={plaus.classification} | Safety={self.last_safety.warning_level}"
                )

    def run_loop(self) -> None:
        threading.Thread(target=self._decode_worker, daemon=True).start()
        if self.rx_stream is None:
            while not self._stop.is_set():
                self._stop.wait(0.5)
            return

        import uhd

        chunk_samps = 16384
        win_samps = int(0.30 * SAMPLE_RATE)
        overlap = 32768
        buf = np.empty((1, chunk_samps), dtype=np.complex64)
        ring = np.zeros(0, dtype=np.complex64)
        md = uhd.types.RXMetadata()
        cmd = uhd.types.StreamCMD(uhd.types.StreamMode.start_cont)
        cmd.stream_now = True
        self.rx_stream.issue_stream_cmd(cmd)
        discard = 32768

        try:
            while not self._stop.is_set():
                got = self.rx_stream.recv(buf, md, timeout=0.5)
                if md.error_code != uhd.types.RXMetadataErrorCode.none or got <= 0:
                    continue
                c = buf[0, :got]
                if discard > 0:
                    d = min(discard, len(c))
                    discard -= d
                    c = c[d:]
                    if len(c) == 0:
                        continue
                ring = np.concatenate([ring, c])
                if len(ring) >= win_samps:
                    try:
                        self._decode_q.put_nowait(ring.copy())
                    except queue.Full:
                        pass
                    ring = ring[-overlap:]
        finally:
            try:
                self.rx_stream.issue_stream_cmd(uhd.types.StreamCMD(uhd.types.StreamMode.stop_cont))
            except Exception:
                pass

    def snapshot(self) -> Dict[str, Any]:
        age_ms = ((time.time() - self.last_rx_time) * 1000.0) if self.last_rx_time else None
        return {
            "node": "Vehicle-B (UNO Q #2)",
            "radio_mode": "VEILX_SECURE_RAW_SDR",
            "rx_frames": self.rx_frames,
            "valid_sig_count": self.valid_sig_count,
            "rejected_sig_count": self.rejected_sig_count,
            "last_message_age_ms": round(age_ms, 1) if age_ms is not None else None,
            "safety": self.last_safety.to_dict(),
            "recent_events": list(self.recent_events)[:15],
        }


def main() -> None:
    p = argparse.ArgumentParser(description="VEIL-X Vehicle B Edge Agent (UNO Q #2)")
    p.add_argument("--serial", default="auto")
    p.add_argument("--freq", type=float, default=866.0e6)
    p.add_argument("--rx-gain", type=float, default=55.0)
    p.add_argument("--http-port", type=int, default=8762)
    p.add_argument("--pki-dir", default=os.path.join(REPO_ROOT, "backend", "data", "lab_pki"))
    p.add_argument("--no-radio", action="store_true")
    args = p.parse_args()

    agent = VehicleBAgent(args)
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

    srv = ThreadingHTTPServer(("0.0.0.0", args.http_port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"[VEH-B] Listening on :{args.http_port} | freq={args.freq/1e6:.2f} MHz | rx_gain={args.rx_gain} dB")
    try:
        agent.run_loop()
    except KeyboardInterrupt:
        pass
    finally:
        agent._stop.set()
        srv.shutdown()


if __name__ == "__main__":
    main()
