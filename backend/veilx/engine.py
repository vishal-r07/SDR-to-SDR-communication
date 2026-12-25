"""VEIL-X Event-Driven Orchestrator: Vehicles, CAN, CAM/DENM, Security, Scenarios, and Attack Console."""

from __future__ import annotations

import collections
import csv
from datetime import datetime
import io
import json
import queue
import threading
import time
import uuid
from typing import Any, Callable, Deque, Dict, List, Optional

import numpy as np

from backend.hardware.base import DriverType, RadioConfig, StreamDirection
from backend.modem.usrp_dbpsk import DEFAULT_SAMPLE_RATE, detect_and_decode, modulate_packet
from backend.veilx.config import ExecutionMode, RADIO_MODE_LABELS
from backend.veilx.its_messages.cam_denm import (
    CAMMessage,
    DENMMessage,
    ITS_EPOCH_UNIX_OFFSET_MS,
    SCHEMA_PROFILE,
    cam_from_vehicle_state,
    decode_cam_uper,
    decode_denm_uper,
    encode_cam_uper,
    encode_denm_uper,
)
from backend.veilx.lte_v2x.pc5_adapter import PC5StackAdapter
from backend.veilx.lte_v2x.pc5_frame import (
    LCID_ITS_V2X,
    LCID_V2V_CHAT,
    PC5Rel14Frame,
    decode_pc5_rel14_frame,
    encode_pc5_rel14_frame,
)
from backend.veilx.safety.collision import SafetyDecisionEngine, SafetyEvaluation
from backend.veilx.safety.rf_gate import RFSafetyGateState
from backend.veilx.security.pki import ITS_AID_CAM, ITS_AID_DENM, LabPKI
from backend.veilx.security.plausibility import PhysicalPlausibilityEngine, PlausibilityAssessment
from backend.veilx.security.private_session import PrivateSessionManager
from backend.veilx.transport.raw_frame import (
    MSG_TYPE_DIAG_CHAT,
    MSG_TYPE_PUBLIC_CAM,
    MSG_TYPE_PUBLIC_DENM,
    VEILXRawFrame,
    decode_veilx_raw_frame,
    encode_veilx_raw_frame,
)
from backend.veilx.v2n.cloud_client import V2NDiagnosticsPlane
from backend.veilx.vehicle.can_gateway import CANFrame, CANSignalGateway
from backend.veilx.vehicle.simulator import VehicleSimulator, VehicleState


SCENARIO_CATALOG: List[Dict[str, str]] = [
    {"id": "normal_driving", "name": "1. Normal Driving", "desc": "Vehicle A leads Vehicle B in same lane with periodic CAM."},
    {"id": "emergency_braking", "name": "2. Emergency Braking", "desc": "Vehicle A applies emergency brake -> CAM + DENM -> Vehicle B warning."},
    {"id": "opposing_overtaking", "name": "3. Overtaking / Opposing", "desc": "Vehicle A and B travel in opposing directions in adjacent/shared path."},
    {"id": "intersection_collision", "name": "4. Intersection Collision", "desc": "Vehicle A (Eastbound) and Vehicle B (Northbound) converge at intersection."},
    {"id": "replayed_emergency", "name": "5. Replayed Emergency Message", "desc": "Captured DENM/CAM replayed -> rejected by replay cache."},
    {"id": "invalid_signature", "name": "6. Invalid Signature", "desc": "Tampered CAM payload -> ECDSA P-256 verification fails."},
    {"id": "signed_false_telemetry", "name": "7. Signed False Telemetry", "desc": "Stationary Vehicle A signs high-speed CAM -> valid sig, suspicious plausibility."},
    {"id": "link_interruption", "name": "8. Link Interruption", "desc": "Receiver link disabled -> Vehicle B message age rises, no fake updates."},
]


class VeilXEngine:
    """Core VEIL-X simulation, V2X messaging, security, and safety engine."""

    def __init__(self, hw_manager=None):
        self.hw = hw_manager
        self.pc5 = PC5StackAdapter(hw_manager)
        self.pki = LabPKI()
        self.priv_a = PrivateSessionManager(self.pki, self.pki.veh_a)
        self.priv_b = PrivateSessionManager(self.pki, self.pki.veh_b)
        self.active_private_session_id: Optional[bytes] = None
        self.private_messages_log: Deque[Dict[str, Any]] = collections.deque(maxlen=50)
        self.rf_gate = RFSafetyGateState()
        self.v2n = V2NDiagnosticsPlane(enabled=False)
        self.can_a = CANSignalGateway(inline_blocking=True)
        self.can_b = CANSignalGateway(inline_blocking=True)
        self.plausibility = PhysicalPlausibilityEngine()

        self.sim_a = VehicleSimulator(VehicleState("Vehicle-A", 1001, x_m=90.0, y_m=-1.8, speed_mps=18.0, target_speed_mps=18.0))
        self.sim_b = VehicleSimulator(VehicleState("Vehicle-B", 1002, x_m=30.0, y_m=-1.8, speed_mps=20.0, target_speed_mps=20.0))

        self.running = False
        self.link_interrupted = False
        self.active_scenario = "normal_driving"
        self.denm_seq = 0
        self.tx_count = 0
        self.rx_count = 0
        self.decode_ok_count = 0
        self.sec_fail_count = 0
        self.replay_reject_count = 0

        self.last_rx_cam: Optional[CAMMessage] = None
        self.last_rx_denm: Optional[DENMMessage] = None
        self.last_rx_time_s: Optional[float] = None
        self.last_sec_valid: bool = False
        self.last_plausibility = PlausibilityAssessment("INSUFFICIENT_EVIDENCE", ["Waiting for V2X messages."])
        self.last_safety = SafetyDecisionEngine.evaluate(self.sim_b.state, None, None, False, "INSUFFICIENT_EVIDENCE", None)
        self.last_captured_secured: Optional[bytes] = None

        self.packets: Deque[Dict[str, Any]] = collections.deque(maxlen=150)
        self.security_events: Deque[Dict[str, Any]] = collections.deque(maxlen=150)
        self.attack_results: Deque[Dict[str, Any]] = collections.deque(maxlen=50)
        self.latencies_ms: Deque[float] = collections.deque(maxlen=200)

        self._lock = threading.RLock()
        self._stop_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ws_cb: Optional[Callable[[Dict[str, Any]], None]] = None

        # 2-SDR V2V (LTE-V2X PC5 Rel-14 over USRP-DBPSK) state
        self.sdr_active = False
        self.sdr_status = "offline"
        self.sdr_error: Optional[str] = None
        self.sdr_tx_serial: Optional[str] = None
        self.sdr_rx_serial: Optional[str] = None
        self.sdr_tdd_single = False
        self.sdr_freq_hz = 5890.0e6
        self.sdr_tx_gain = 30.0
        self.sdr_rx_gain = 30.0
        self.sdr_overruns = 0
        self.sdr_last_snr_db: Optional[float] = None
        self.sdr_last_cfo_hz: Optional[float] = None
        self.sdr_last_sync: Optional[float] = None
        self.pc5_tx_frames = 0
        self.pc5_rx_frames = 0
        self.pc5_crc24_failures = 0
        self.last_pc5_frame: Optional[Dict[str, Any]] = None
        self.pc5_tx_log: Deque[Dict[str, Any]] = collections.deque(maxlen=80)
        self.v2v_chat_sent: Deque[Dict[str, Any]] = collections.deque(maxlen=150)
        self.v2v_chat_rx: Deque[Dict[str, Any]] = collections.deque(maxlen=150)
        self._sdr_seq = 1
        self._sdr_tx_lock = threading.RLock()
        self._sdr_stop_evt = threading.Event()
        self._sdr_decode_queue: queue.Queue = queue.Queue(maxsize=16)
        self._sdr_seen_keys: set = set()
        self._sdr_recent_self: Dict[tuple, float] = {}
        self._sdr_mute_until = 0.0
        self._sdr_reset_ring = False
        self._sdr_rx_thread: Optional[threading.Thread] = None
        self._sdr_decode_thread: Optional[threading.Thread] = None
        self._sim_tick = 0

    def set_ws_callback(self, cb: Callable[[Dict[str, Any]], None]) -> None:
        self._ws_cb = cb

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            self.running = True
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="veilx-sim-loop")
            self._thread.start()

    def pause(self) -> None:
        self.running = False
        self._stop_evt.set()

    # ------------------------------------------------------------------
    # 2-SDR V2V (3GPP Rel-14 LTE-V2X PC5 over USRP-DBPSK) Transport
    # ------------------------------------------------------------------
    def start_sdr_v2v(
        self,
        freq_mhz: float = 5890.0,
        tx_gain: float = 30.0,
        rx_gain: float = 30.0,
        include_simulated: bool = False,
        prefer_simulated: bool = False,
    ) -> Dict[str, Any]:
        if self.hw is None:
            raise RuntimeError("HardwareManager is not attached to VeilXEngine.")

        self.stop_sdr_v2v()
        self.sdr_freq_hz = float(np.clip(freq_mhz * 1e6, 70e6, 6000e6))
        self.sdr_tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
        self.sdr_rx_gain = float(np.clip(rx_gain, 0.0, 70.0))
        self.sdr_status = "starting"
        self.sdr_error = None
        self._sdr_stop_evt.clear()
        while not self._sdr_decode_queue.empty():
            try:
                self._sdr_decode_queue.get_nowait()
            except queue.Empty:
                break

        try:
            devices = self.hw.discover_devices(include_simulated=include_simulated or prefer_simulated)
            if prefer_simulated:
                uhd_serials = [d.serial for d in devices if d.is_simulated]
            else:
                uhd_serials = [d.serial for d in devices if d.driver == DriverType.UHD]
                if not uhd_serials and include_simulated:
                    uhd_serials = [d.serial for d in devices if d.is_simulated]
            if not uhd_serials:
                raise RuntimeError("No NI USRP-2900 / UHD devices detected. Plug in 1 or 2 USRPs via USB 3.0.")

            if len(uhd_serials) >= 2:
                if "31EEB00" in uhd_serials and "31EEB09" in uhd_serials:
                    tx_s, rx_s = "31EEB00", "31EEB09"
                else:
                    tx_s, rx_s = uhd_serials[0], uhd_serials[1]
                tdd = False
                self.hw.connect(tx_s, role="tx")
                self.hw.connect(rx_s, role="rx")
            else:
                tx_s = rx_s = uhd_serials[0]
                tdd = True
                self.hw.connect(tx_s, role="both")

            self.sdr_tx_serial = tx_s
            self.sdr_rx_serial = rx_s
            self.sdr_tdd_single = tdd
            self._apply_sdr_radio_settings(self.sdr_freq_hz, self.sdr_tx_gain, self.sdr_rx_gain)

            rx_dev = self.hw.get_rx_device()
            tx_dev = self.hw.get_tx_device()
            if rx_dev is not None:
                rx_dev.start_rx()
            if tx_dev is not None:
                tx_dev.start_tx()

            self._sdr_decode_thread = threading.Thread(target=self._sdr_decode_loop, daemon=True, name="veilx-pc5-decode")
            self._sdr_decode_thread.start()
            self._sdr_rx_thread = threading.Thread(target=self._sdr_rx_loop, daemon=True, name="veilx-pc5-rx")
            self._sdr_rx_thread.start()

            self.sdr_active = True
            self.sdr_status = "online"
            self.pc5.status.mode = ExecutionMode.VEILX_SECURE_RAW_SDR
            self.pc5.status.sdr_detected = True
            self.pc5.status.rf_frontend_configured = True
            self.pc5.status.stack_name = RADIO_MODE_LABELS[ExecutionMode.VEILX_SECURE_RAW_SDR]
            return self.snapshot()
        except Exception as exc:
            self.sdr_active = False
            self.sdr_status = "error"
            self.sdr_error = str(exc)
            raise

    def _apply_sdr_radio_settings(self, freq_hz: float, tx_gain: float, rx_gain: float) -> None:
        freq_hz = float(np.clip(freq_hz, 70e6, 6000e6))
        tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
        rx_gain = float(np.clip(rx_gain, 0.0, 70.0))
        with self._sdr_tx_lock:
            rx_dev = self.hw.get_rx_device() if self.hw else None
            tx_dev = self.hw.get_tx_device() if self.hw else None
            if rx_dev is not None:
                rx_dev.configure(
                    StreamDirection.RX,
                    RadioConfig(
                        center_freq_hz=freq_hz,
                        sample_rate_hz=DEFAULT_SAMPLE_RATE,
                        bandwidth_hz=DEFAULT_SAMPLE_RATE,
                        gain_db=rx_gain,
                        antenna="TX/RX",
                    ),
                )
            if tx_dev is not None:
                tx_dev.configure(
                    StreamDirection.TX,
                    RadioConfig(
                        center_freq_hz=freq_hz,
                        sample_rate_hz=DEFAULT_SAMPLE_RATE,
                        bandwidth_hz=DEFAULT_SAMPLE_RATE,
                        gain_db=tx_gain,
                        antenna="TX/RX",
                    ),
                )
            self.sdr_freq_hz = freq_hz
            self.sdr_tx_gain = tx_gain
            self.sdr_rx_gain = rx_gain

    def update_sdr_config(self, freq_mhz: float, tx_gain: float, rx_gain: float) -> Dict[str, Any]:
        if not self.sdr_active:
            self.sdr_freq_hz = float(np.clip(freq_mhz * 1e6, 70e6, 6000e6))
            self.sdr_tx_gain = float(np.clip(tx_gain, 0.0, 75.0))
            self.sdr_rx_gain = float(np.clip(rx_gain, 0.0, 70.0))
            return self.snapshot()
        self._apply_sdr_radio_settings(freq_mhz * 1e6, tx_gain, rx_gain)
        return self.snapshot()

    def stop_sdr_v2v(self) -> Dict[str, Any]:
        self.sdr_active = False
        self._sdr_stop_evt.set()
        if self._sdr_rx_thread is not None and self._sdr_rx_thread.is_alive():
            self._sdr_rx_thread.join(timeout=2.0)
        if self._sdr_decode_thread is not None and self._sdr_decode_thread.is_alive():
            self._sdr_decode_thread.join(timeout=2.0)
        if self.hw is not None:
            rx_dev = self.hw.get_rx_device()
            tx_dev = self.hw.get_tx_device()
            if rx_dev is not None:
                try:
                    rx_dev.stop_rx()
                except Exception:
                    pass
            if tx_dev is not None:
                try:
                    tx_dev.stop_tx()
                except Exception:
                    pass
        self.sdr_status = "offline"
        self.pc5.set_mode(ExecutionMode.SIMULATION_ONLY)
        return self.snapshot()

    def _transmit_pc5_frame(self, pc5_frame: PC5Rel14Frame, repeats: int = 1) -> int:
        tx_dev = self.hw.get_tx_device() if self.hw else None
        if tx_dev is None or not self.sdr_active:
            raise RuntimeError("2-SDR V2V link is not online.")

        pc5_bytes = encode_pc5_rel14_frame(pc5_frame)
        pad = np.zeros(1024, dtype=np.complex64)
        with self._sdr_tx_lock:
            seq = self._sdr_seq
            self._sdr_seq = (self._sdr_seq % 65535) + 1
            if self.sdr_tdd_single:
                self._sdr_recent_self[(seq, pc5_bytes)] = time.monotonic() + 4.0
                self._sdr_mute_until = time.monotonic() + 0.35
                self._sdr_reset_ring = True

            pkt = np.concatenate([pad, modulate_packet(seq, pc5_bytes, amp=0.55), pad])
            for _ in range(repeats):
                if hasattr(tx_dev, "send_burst"):
                    tx_dev.send_burst(pkt, timeout_s=1.0)
                else:
                    tx_dev.send_samples(pkt, timeout_s=1.0)
                if tx_dev.info.is_simulated:
                    # Feed simulated IQ directly through the same detect_and_decode + PC5 pipeline
                    try:
                        self._sdr_decode_queue.put_nowait(np.concatenate([np.zeros(4000, dtype=np.complex64), pkt, np.zeros(4000, dtype=np.complex64)]))
                    except queue.Full:
                        pass
                if repeats > 1:
                    time.sleep(0.05)

            if self.sdr_tdd_single:
                self._sdr_mute_until = time.monotonic() + 0.12
                self._sdr_reset_ring = True

        self.pc5_tx_frames += 1
        return seq

    def _log_pc5_tx(self, seq: int, msg_type: str, summary: str, frame: PC5Rel14Frame) -> None:
        with self._lock:
            self.pc5_tx_log.appendleft(
                {
                    "seq": seq,
                    "time": datetime.now().strftime("%H:%M:%S.%f")[:-3],
                    "msg_type": msg_type,
                    "summary": summary,
                    "pc5": frame.to_summary_dict(),
                }
            )

    def send_v2v_chat(self, message: str, sender: str = "Vehicle-A", repeats: int = 3) -> Dict[str, Any]:
        payload = message.encode("utf-8")
        if not payload:
            raise ValueError("Chat message cannot be empty.")
        dfn = int((time.time() * 100) % 1024)
        subframe = int((time.time() * 1000) % 10)
        src_id = self.sim_a.state.station_id if sender == "Vehicle-A" else self.sim_b.state.station_id
        frame = PC5Rel14Frame(
            dfn=dfn,
            subframe=subframe,
            priority=3,
            resource_reservation=1,
            freq_resource_loc=4,
            time_gap=1,
            mcs=7,
            retransmission_idx=0,
            src_l2_id=src_id,
            dst_l2_id=0xFFFFFF,
            lcid=LCID_V2V_CHAT,
            payload=payload,
        )
        seq = self._transmit_pc5_frame(frame, repeats=max(1, min(5, repeats)))
        entry = {
            "seq": seq,
            "time": datetime.now().strftime("%H:%M:%S"),
            "sender": sender,
            "msg": message,
            "freq_mhz": round(self.sdr_freq_hz / 1e6, 3),
            "repeats": repeats,
            "pc5": frame.to_summary_dict(),
        }
        with self._lock:
            self.v2v_chat_sent.appendleft(entry)
        return entry

    def clear_v2v_chat(self) -> None:
        with self._lock:
            self.v2v_chat_sent.clear()
            self.v2v_chat_rx.clear()
            self._sdr_seen_keys.clear()

    def _sdr_rx_loop(self) -> None:
        chunk_samps = 16384
        window_samps = int(0.35 * DEFAULT_SAMPLE_RATE)
        overlap_samps = 40960
        ring = np.zeros(0, dtype=np.complex64)
        discard_remaining = 32768
        rx_dev = self.hw.get_rx_device() if self.hw else None
        if rx_dev is None:
            return

        while not self._sdr_stop_evt.is_set():
            try:
                chunk, overflow = rx_dev.recv_samples(chunk_samps, timeout_s=0.5)
            except Exception:
                break
            if overflow:
                self.sdr_overruns += 1
            if len(chunk) == 0:
                continue
            if discard_remaining > 0:
                drop = min(discard_remaining, len(chunk))
                discard_remaining -= drop
                chunk = chunk[drop:]
                if len(chunk) == 0:
                    continue
            if self.sdr_tdd_single:
                now_m = time.monotonic()
                if self._sdr_reset_ring:
                    ring = np.zeros(0, dtype=np.complex64)
                    self._sdr_reset_ring = False
                if now_m < self._sdr_mute_until:
                    continue
            ring = np.concatenate([ring, chunk])
            if len(ring) >= window_samps:
                try:
                    self._sdr_decode_queue.put_nowait(ring.copy())
                except queue.Full:
                    pass
                ring = ring[-overlap_samps:]

    def _sdr_decode_loop(self) -> None:
        while not self._sdr_stop_evt.is_set():
            try:
                win = self._sdr_decode_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            pkts = detect_and_decode(win, sample_rate=DEFAULT_SAMPLE_RATE)
            if not pkts:
                continue
            now_str = datetime.now().strftime("%H:%M:%S")
            now_m = time.monotonic()
            for p in pkts:
                key = (p["seq"], p["payload"])
                if key in self._sdr_recent_self and now_m < self._sdr_recent_self[key]:
                    continue
                if key in self._sdr_seen_keys:
                    continue
                self._sdr_seen_keys.add(key)
                if len(self._sdr_seen_keys) > 500:
                    self._sdr_seen_keys.clear()

                pc5_f = decode_pc5_rel14_frame(p["payload"])
                if pc5_f is None:
                    self.pc5_crc24_failures += 1
                    continue

                snr = round(float(p["snr_db"]), 1)
                cfo = round(float(p["cfo_hz"]), 1)
                sync_val = round(float(p["sync_corr"]), 3)
                with self._lock:
                    self.pc5_rx_frames += 1
                    self.sdr_last_snr_db = snr
                    self.sdr_last_cfo_hz = cfo
                    self.sdr_last_sync = sync_val
                    self.last_pc5_frame = pc5_f.to_summary_dict()
                    # Custom DBPSK PHY: mark app_packet_decoded, never fake LTE-V2X PSCCH/SCI/PSSCH flags
                    self.pc5.status.app_packet_decoded = True

                    if pc5_f.lcid == LCID_ITS_V2X:
                        res = self._process_secured_v2x(pc5_f.payload, source_label="VEILX_SECURE_RAW_SDR")
                        self.pc5.status.cam_denm_decoded = bool(res.get("app_decode_ok"))
                        self.pc5.status.security_verified = bool(res.get("security_valid"))
                    elif pc5_f.lcid == LCID_V2V_CHAT:
                        text = pc5_f.payload.decode("utf-8", errors="replace")
                        self.v2v_chat_rx.appendleft(
                            {
                                "seq": p["seq"],
                                "time": now_str,
                                "msg": text,
                                "snr_db": snr,
                                "cfo_hz": cfo,
                                "sync_corr": sync_val,
                                "freq_mhz": round(self.sdr_freq_hz / 1e6, 3),
                                "pc5": pc5_f.to_summary_dict(),
                            }
                        )

    def reset(self) -> None:
        with self._lock:
            self.apply_scenario(self.active_scenario)
            self.plausibility.reset()
            self.packets.clear()
            self.security_events.clear()
            self.tx_count = 0
            self.rx_count = 0
            self.decode_ok_count = 0
            self.sec_fail_count = 0
            self.replay_reject_count = 0
            self.last_rx_cam = None
            self.last_rx_denm = None
            self.last_rx_time_s = None
            self.link_interrupted = False

    def apply_scenario(self, scenario_id: str) -> Dict[str, Any]:
        with self._lock:
            self.active_scenario = scenario_id
            self.link_interrupted = False
            self.last_rx_denm = None
            self.plausibility.reset()

            if scenario_id == "normal_driving":
                self.sim_a.state = VehicleState("Vehicle-A", 1001, x_m=90.0, y_m=-1.8, heading_deg=0.0, speed_mps=18.0, target_speed_mps=18.0)
                self.sim_b.state = VehicleState("Vehicle-B", 1002, x_m=30.0, y_m=-1.8, heading_deg=0.0, speed_mps=20.0, target_speed_mps=20.0)
            elif scenario_id == "emergency_braking":
                self.sim_a.state = VehicleState("Vehicle-A", 1001, x_m=85.0, y_m=-1.8, heading_deg=0.0, speed_mps=20.0, target_speed_mps=0.0, emergency_brake=True)
                self.sim_b.state = VehicleState("Vehicle-B", 1002, x_m=45.0, y_m=-1.8, heading_deg=0.0, speed_mps=22.0, target_speed_mps=22.0)
            elif scenario_id == "opposing_overtaking":
                self.sim_a.state = VehicleState("Vehicle-A", 1001, x_m=160.0, y_m=-1.8, heading_deg=180.0, speed_mps=18.0, target_speed_mps=18.0)
                self.sim_b.state = VehicleState("Vehicle-B", 1002, x_m=40.0, y_m=-1.8, heading_deg=0.0, speed_mps=18.0, target_speed_mps=18.0)
            elif scenario_id == "intersection_collision":
                self.sim_a.state = VehicleState("Vehicle-A", 1001, x_m=60.0, y_m=0.0, heading_deg=0.0, speed_mps=15.0, target_speed_mps=15.0)
                self.sim_b.state = VehicleState("Vehicle-B", 1002, x_m=120.0, y_m=-60.0, heading_deg=90.0, speed_mps=15.0, target_speed_mps=15.0)
            elif scenario_id == "signed_false_telemetry":
                self.sim_a.state = VehicleState("Vehicle-A", 1001, x_m=80.0, y_m=-1.8, heading_deg=0.0, speed_mps=0.0, target_speed_mps=0.0)
                self.sim_b.state = VehicleState("Vehicle-B", 1002, x_m=30.0, y_m=-1.8, heading_deg=0.0, speed_mps=15.0, target_speed_mps=15.0)
            elif scenario_id == "link_interruption":
                self.link_interrupted = True
            return self.snapshot()

    def _process_secured_v2x(self, secured_bytes: bytes, source_label: str = "SIMULATION_ONLY") -> Dict[str, Any]:
        now_s = time.time()
        self.rx_count += 1
        sec_res = self.pki.verify_message(secured_bytes)

        cam_obj: Optional[CAMMessage] = None
        denm_obj: Optional[DENMMessage] = None
        app_decode_ok = False
        app_err: Optional[str] = None

        if sec_res.valid:
            try:
                if sec_res.its_aid == ITS_AID_CAM:
                    cam_obj = decode_cam_uper(sec_res.payload)
                    app_decode_ok = True
                    self.decode_ok_count += 1
                elif sec_res.its_aid == ITS_AID_DENM:
                    denm_obj = decode_denm_uper(sec_res.payload)
                    app_decode_ok = True
                    self.decode_ok_count += 1
            except Exception as exc:
                app_err = str(exc)
        else:
            self.sec_fail_count += 1
            if sec_res.status_code in ("REPLAY_DETECTED", "STALE_MESSAGE"):
                self.replay_reject_count += 1

        plaus = self.plausibility.evaluate(sec_res, cam_obj, now_s)
        self.last_plausibility = plaus
        self.last_sec_valid = sec_res.valid

        if sec_res.valid and cam_obj is not None:
            self.last_rx_cam = cam_obj
            self.last_rx_time_s = now_s
        if sec_res.valid and denm_obj is not None:
            self.last_rx_denm = denm_obj

        if sec_res.message_age_ms is not None and sec_res.valid:
            self.latencies_ms.append(max(0.1, sec_res.message_age_ms))

        rejected_at: Optional[str] = None
        if not sec_res.valid:
            if sec_res.status_code in ("REPLAY_DETECTED", "STALE_MESSAGE"):
                rejected_at = "FRESHNESS_REPLAY_CHECK"
            else:
                rejected_at = "SECURITY_VERIFICATION"
        elif not app_decode_ok:
            rejected_at = "APPLICATION_DECODE"
        elif plaus.classification == "AUTHENTIC_BUT_SUSPICIOUS":
            rejected_at = "PLAUSIBILITY_CHECK"

        pkt_entry = {
            "id": uuid.uuid4().hex[:8],
            "timestamp": now_s,
            "provenance": source_label,
            "radio_mode": self.pc5.status.mode.value,
            "schema_profile": SCHEMA_PROFILE,
            "message_type": "CAM" if sec_res.its_aid == ITS_AID_CAM else ("DENM" if sec_res.its_aid == ITS_AID_DENM else "UNKNOWN"),
            "payload_hex": sec_res.payload.hex() if sec_res.payload else secured_bytes[:32].hex(),
            "decoded": cam_obj.to_dict() if cam_obj else (denm_obj.to_dict() if denm_obj else None),
            "signer_id8": sec_res.signer_id8_hex,
            "signer_name": sec_res.signer_name,
            "message_age_ms": sec_res.message_age_ms,
            "security_status": sec_res.status_code,
            "security_valid": sec_res.valid,
            "verify_latency_ms": sec_res.verify_latency_ms,
            "plausibility": plaus.to_dict(),
            "app_decode_ok": app_decode_ok,
            "stages": {
                "rf_received": True,
                "frame_decoded": True,
                "integrity_passed": True,
                "security_verified": sec_res.valid,
                "freshness_passed": sec_res.status_code not in ("REPLAY_DETECTED", "STALE_MESSAGE"),
                "app_decoded": app_decode_ok,
                "plausibility_passed": plaus.classification == "PLAUSIBLE",
                "rejected_at": rejected_at,
            },
            "error": app_err or (None if sec_res.valid else sec_res.reason),
        }
        self.packets.appendleft(pkt_entry)

        if not sec_res.valid or plaus.classification == "AUTHENTIC_BUT_SUSPICIOUS":
            self.security_events.appendleft(
                {
                    "timestamp": now_s,
                    "type": sec_res.status_code if not sec_res.valid else plaus.classification,
                    "signer": sec_res.signer_name or sec_res.signer_id8_hex,
                    "detail": sec_res.reason if not sec_res.valid else "; ".join(plaus.reasons),
                }
            )
        return pkt_entry

    def _loop(self) -> None:
        dt = 0.1  # 10 Hz / 100 ms CAM cycle
        while not self._stop_evt.wait(dt):
            with self._lock:
                self.sim_a.step(dt)
                self.sim_b.step(dt)

                # CAN generation & gateway inspection for Vehicle A
                frames_a = self.can_a.generate_frames(self.sim_a.state)
                for fr in frames_a:
                    self.can_a.inspect_and_filter(fr)

                # Generate CAM UPER
                cam = cam_from_vehicle_state(self.sim_a.state)
                if self.active_scenario == "signed_false_telemetry":
                    cam.speed_mps = 38.0  # Stationary Vehicle A signs false 136.8 km/h telemetry!

                uper_cam = encode_cam_uper(cam)
                secured_cam = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper_cam)
                self.last_captured_secured = secured_cam
                self.tx_count += 1
                self._sim_tick += 1

                if not self.link_interrupted:
                    if self.sdr_active:
                        # Transmit real 3GPP Rel-14 LTE-V2X PC5 frames over SDR at 5 Hz (every 200ms)
                        if self._sim_tick % 2 == 0:
                            dfn = int((time.time() * 100) % 1024)
                            sf = int((time.time() * 1000) % 10)
                            pc5_cam = PC5Rel14Frame(
                                dfn=dfn,
                                subframe=sf,
                                priority=5,
                                resource_reservation=1,
                                freq_resource_loc=2,
                                time_gap=1,
                                mcs=7,
                                retransmission_idx=0,
                                src_l2_id=self.sim_a.state.station_id,
                                dst_l2_id=0xFFFFFF,
                                lcid=LCID_ITS_V2X,
                                payload=secured_cam,
                            )
                            try:
                                seq = self._transmit_pc5_frame(pc5_cam, repeats=1)
                                self._log_pc5_tx(
                                    seq,
                                    "CAM",
                                    f"Pos ({cam.latitude_deg:.5f}, {cam.longitude_deg:.5f}) · {cam.speed_mps * 3.6:.1f} km/h · Hdg {cam.heading_deg:.0f}° · Brake: {'ON' if cam.emergency_brake_engaged else 'OFF'}",
                                    pc5_cam,
                                )
                            except Exception:
                                pass

                            if self.sim_a.state.emergency_brake and self.sim_a.state.speed_mps > 0.5:
                                self.denm_seq = (self.denm_seq + 1) & 0xFFFF
                                its_ms = max(0, int(time.time() * 1000) - ITS_EPOCH_UNIX_OFFSET_MS)
                                denm = DENMMessage(
                                    station_id=self.sim_a.state.station_id,
                                    originating_station_id=self.sim_a.state.station_id,
                                    sequence_number=self.denm_seq,
                                    detection_time_ms=its_ms,
                                    reference_time_ms=its_ms,
                                    termination=0,
                                    latitude_deg=self.sim_a.state.latitude_deg,
                                    longitude_deg=self.sim_a.state.longitude_deg,
                                    relevance_distance=1,
                                    validity_duration_s=10,
                                    cause_code=99,
                                    sub_cause_code=1,
                                )
                                sec_denm = self.pki.sign_message(self.pki.veh_a, ITS_AID_DENM, encode_denm_uper(denm))
                                self.tx_count += 1
                                pc5_denm = PC5Rel14Frame(
                                    dfn=dfn,
                                    subframe=(sf + 1) % 10,
                                    priority=1,
                                    resource_reservation=1,
                                    freq_resource_loc=6,
                                    time_gap=1,
                                    mcs=7,
                                    retransmission_idx=0,
                                    src_l2_id=self.sim_a.state.station_id,
                                    dst_l2_id=0xFFFFFF,
                                    lcid=LCID_ITS_V2X,
                                    payload=sec_denm,
                                )
                                try:
                                    d_seq = self._transmit_pc5_frame(pc5_denm, repeats=1)
                                    self._log_pc5_tx(
                                        d_seq,
                                        "DENM",
                                        f"EMERGENCY BRAKE ALERT (Cause 99/1) · Seq #{self.denm_seq} · {self.sim_a.state.speed_mps * 3.6:.1f} km/h",
                                        pc5_denm,
                                    )
                                except Exception:
                                    pass
                    elif self.pc5.status.mode == ExecutionMode.SIMULATION_ONLY:
                        self._process_secured_v2x(secured_cam, "SIMULATED")

                        # Event-triggered DENM on emergency braking
                        if self.sim_a.state.emergency_brake and self.sim_a.state.speed_mps > 0.5:
                            self.denm_seq = (self.denm_seq + 1) & 0xFFFF
                            its_ms = max(0, int(time.time() * 1000) - ITS_EPOCH_UNIX_OFFSET_MS)
                            denm = DENMMessage(
                                station_id=self.sim_a.state.station_id,
                                originating_station_id=self.sim_a.state.station_id,
                                sequence_number=self.denm_seq,
                                detection_time_ms=its_ms,
                                reference_time_ms=its_ms,
                                termination=0,
                                latitude_deg=self.sim_a.state.latitude_deg,
                                longitude_deg=self.sim_a.state.longitude_deg,
                                relevance_distance=1,
                                validity_duration_s=10,
                                cause_code=99,
                                sub_cause_code=1,
                            )
                            sec_denm = self.pki.sign_message(self.pki.veh_a, ITS_AID_DENM, encode_denm_uper(denm))
                            self.tx_count += 1
                            self._process_secured_v2x(sec_denm, "SIMULATED")

                # Update Vehicle B Safety Decision Engine
                age_ms = ((time.time() - self.last_rx_time_s) * 1000.0) if self.last_rx_time_s else None
                self.last_safety = SafetyDecisionEngine.evaluate(
                    self.sim_b.state,
                    self.last_rx_cam,
                    self.last_rx_denm,
                    self.last_sec_valid,
                    self.last_plausibility.classification,
                    age_ms,
                )
                snap = self.snapshot()
            if self._ws_cb:
                try:
                    self._ws_cb(snap)
                except Exception:
                    pass

    def run_attack_test(self, attack_type: str) -> Dict[str, Any]:
        """Execute one of the 14 adversarial security / CAN / plausibility test cases."""
        with self._lock:
            now = time.time()
            cam = cam_from_vehicle_state(self.sim_a.state)
            uper = encode_cam_uper(cam)
            expected = ""
            actual = ""
            mechanism = ""
            passed = False

            if attack_type == "valid_signed_cam":
                sec = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper)
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "VALID", res["security_status"], "ECDSA P-256 + PKI"
                passed = res["security_valid"] is True
            elif attack_type == "modified_payload":
                sec = bytearray(self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper))
                sec[25] ^= 0xFF
                res = self._process_secured_v2x(bytes(sec), "ATTACK_TEST")
                expected, actual, mechanism = "INVALID_SIGNATURE", res["security_status"], "ECDSA P-256 signature check"
                passed = res["security_status"] == "INVALID_SIGNATURE"
            elif attack_type == "invalid_signature":
                sec = bytearray(self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper))
                sec[-3] ^= 0xAA
                res = self._process_secured_v2x(bytes(sec), "ATTACK_TEST")
                expected, actual, mechanism = "INVALID_SIGNATURE", res["security_status"], "ECDSA P-256 signature check"
                passed = res["security_status"] == "INVALID_SIGNATURE"
            elif attack_type == "unknown_certificate":
                rogue = self.pki.issue_station_credential("Rogue-Unit", 9999)
                self.pki.certs_by_id8.pop(rogue.hashed_id8, None)
                sec = self.pki.sign_message(rogue, ITS_AID_CAM, uper)
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "UNKNOWN_CERT", res["security_status"], "Trust store lookup"
                passed = res["security_status"] == "UNKNOWN_CERT"
            elif attack_type == "expired_certificate":
                exp_cred = self.pki.issue_station_credential("Expired-Veh", 8888, expired=True)
                sec = self.pki.sign_message(exp_cred, ITS_AID_CAM, uper)
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "EXPIRED_CERT", res["security_status"], "X.509 validity window"
                passed = res["security_status"] == "EXPIRED_CERT"
            elif attack_type == "revoked_certificate":
                rev_cred = self.pki.issue_station_credential("Revoked-Veh", 7777)
                self.pki.revoke(rev_cred.hashed_id8)
                sec = self.pki.sign_message(rev_cred, ITS_AID_CAM, uper)
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "REVOKED_CERT", res["security_status"], "CRL check"
                passed = res["security_status"] == "REVOKED_CERT"
            elif attack_type == "replay_message":
                sec = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper)
                self._process_secured_v2x(sec, "ATTACK_TEST")
                res2 = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "REPLAY_DETECTED", res2["security_status"], "Bounded replay cache"
                passed = res2["security_status"] == "REPLAY_DETECTED"
            elif attack_type == "malformed_asn1":
                sec = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, b"\x02\x02\xff\x00")
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "DECODE_ERROR", "DECODE_ERROR" if not res["app_decode_ok"] else "OK", "UPER bit decoder"
                passed = not res["app_decode_ok"]
            elif attack_type == "invalid_can_frame":
                dec = self.can_a.inspect_and_filter(CANFrame(0x7FF, 8, b"\x00" * 8, now))
                expected, actual, mechanism = "BLOCKED", "BLOCKED" if not dec.accepted else "ACCEPTED", "CAN ID allowlist"
                passed = not dec.accepted
            elif attack_type == "can_rate_abuse":
                self.can_a.inspect_and_filter(CANFrame(0x101, 8, b"\x00" * 8, now))
                dec = self.can_a.inspect_and_filter(CANFrame(0x101, 8, b"\x00" * 8, now + 0.0005))
                expected, actual, mechanism = "BLOCKED", "BLOCKED" if not dec.accepted else "ACCEPTED", "CAN inter-arrival rate monitor"
                passed = not dec.accepted
            elif attack_type == "out_of_range_speed":
                import struct
                bad_p = struct.pack(">HHBB2x", 35000, 3000, 10, 0)  # 350 km/h
                dec = self.can_a.inspect_and_filter(CANFrame(0x101, 8, bad_p, now + 0.05))
                expected, actual, mechanism = "BLOCKED", "BLOCKED" if not dec.accepted else "ACCEPTED", "CAN signal range check"
                passed = not dec.accepted
            elif attack_type == "permission_denied":
                no_denm = self.pki.issue_station_credential("CAM-Only", 6666, allowed_aids={ITS_AID_CAM})
                its_ms = max(0, int(now * 1000) - ITS_EPOCH_UNIX_OFFSET_MS)
                denm = DENMMessage(6666, 6666, 1, its_ms, its_ms, 0, 12.84, 77.66, 1, 10, 99, 1)
                sec = self.pki.sign_message(no_denm, ITS_AID_DENM, encode_denm_uper(denm))
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "PERMISSION_DENIED", res["security_status"], "ITS-AID authorization check"
                passed = res["security_status"] == "PERMISSION_DENIED"
            elif attack_type == "stale_packet":
                old_us = int((now - 10.0) * 1_000_000)
                sec = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper, gen_time_us=old_us)
                res = self._process_secured_v2x(sec, "ATTACK_TEST")
                expected, actual, mechanism = "STALE_MESSAGE", res["security_status"], "Message freshness window (3s)"
                passed = res["security_status"] == "STALE_MESSAGE"
            elif attack_type == "ecdh_pubkey_substitution":
                init_pkt = self.priv_a.initiate_handshake()
                tampered = bytearray(init_pkt)
                tampered[40] ^= 0x55
                try:
                    self.priv_b.respond_handshake(bytes(tampered))
                    actual, passed = "ACCEPTED", False
                except ValueError:
                    actual, passed = "REJECTED", True
                expected, mechanism = "REJECTED", "ECDSA-signed ECDH transcript"
            elif attack_type == "mitm_handshake":
                rogue = self.pki.issue_station_credential("MITM-Attacker", 9001)
                self.pki.certs_by_id8.pop(rogue.hashed_id8, None)
                from backend.veilx.security.private_session import PrivateSessionManager
                rogue_mgr = PrivateSessionManager(self.pki, rogue)
                rogue_init = rogue_mgr.initiate_handshake()
                try:
                    self.priv_b.respond_handshake(rogue_init)
                    actual, passed = "ACCEPTED", False
                except ValueError:
                    actual, passed = "REJECTED_UNKNOWN_CERT", True
                expected, mechanism = "REJECTED_UNKNOWN_CERT", "Mutual cert + ECDSA handshake auth"
            elif attack_type in ("encrypted_tampering", "invalid_auth_tag"):
                sid = self.establish_private_session()["session_id_bytes"]
                ct = bytearray(self.priv_a.encrypt_private(sid, b"DIAG:OIL_TEMP=92C"))
                ct[-1 if attack_type == "invalid_auth_tag" else -20] ^= 0xFF
                try:
                    self.priv_b.decrypt_private(bytes(ct))
                    actual, passed = "DECRYPTED", False
                except ValueError:
                    actual, passed = "AUTH_TAG_REJECTED", True
                expected, mechanism = "AUTH_TAG_REJECTED", "AES-256-GCM AEAD tag"
            elif attack_type == "passive_eavesdrop_public":
                sec = self.pki.sign_message(self.pki.veh_a, ITS_AID_CAM, uper)
                ver = self.pki.verify_message(sec)
                cam_obs = decode_cam_uper(ver.payload)
                # Observer reads public CAM by design, but cannot forge a signature with Veh A's key
                expected, actual, mechanism = "READABLE_NOT_FORGEABLE", f"READ_SPEED={cam_obs.speed_mps:.1f}m/s", "Public safety broadcast (signed, unencrypted)"
                passed = ver.valid and cam_obs.station_id == self.sim_a.state.station_id
            elif attack_type == "passive_eavesdrop_private":
                sid = self.establish_private_session()["session_id_bytes"]
                secret_msg = b"PRIVATE_DIAG:BATTERY_SOH=94%;FAULT=NONE"
                ct = self.priv_a.encrypt_private(sid, secret_msg)
                # Sequential passive observer without session key sees ciphertext, not plaintext
                obs_sees_plaintext = secret_msg in ct
                expected, actual, mechanism = "CIPHERTEXT_ONLY", f"PLAINTEXT_EXPOSED={obs_sees_plaintext}", "AES-256-GCM confidentiality"
                passed = not obs_sees_plaintext
            else:
                raise ValueError(f"Unknown attack_type: {attack_type}")

            record = {
                "attack_id": f"ATK-{uuid.uuid4().hex[:6].upper()}",
                "attack_type": attack_type,
                "timestamp": now,
                "target": "Vehicle-B",
                "expected": expected,
                "actual": actual,
                "passed": passed,
                "mechanism": mechanism,
            }
            self.attack_results.appendleft(record)
            return record

    def establish_private_session(self) -> Dict[str, Any]:
        """Run full 4-step authenticated ECDH P-256 + HKDF-SHA-256 + KeyConfirm handshake."""
        init_msg = self.priv_a.initiate_handshake()
        resp_msg = self.priv_b.respond_handshake(init_msg)
        sid, conf_msg = self.priv_a.complete_handshake(resp_msg)
        self.priv_b.verify_key_confirm(conf_msg)
        self.active_private_session_id = sid
        return {
            "session_id": sid.hex(),
            "session_id_bytes": sid,
            "state": "ESTABLISHED",
            "cipher_suite": "ECDH-P256-HKDF-SHA256-AES256GCM",
        }

    def send_private_diagnostic(self, plaintext: str) -> Dict[str, Any]:
        """Encrypt private diagnostic payload with AES-256-GCM and decrypt on Vehicle B."""
        if self.active_private_session_id is None:
            self.establish_private_session()
        assert self.active_private_session_id is not None
        ct_pkt = self.priv_a.encrypt_private(self.active_private_session_id, plaintext.encode("utf-8"), msg_type=1)
        sid, msg_type, seq, dec = self.priv_b.decrypt_private(ct_pkt)
        entry = {
            "timestamp": time.time(),
            "session_id": sid.hex(),
            "seq": seq,
            "ciphertext_hex": ct_pkt.hex()[:80] + "...",
            "decrypted_plaintext": dec.decode("utf-8", errors="replace"),
            "observer_view": "CIPHERTEXT_ONLY (AES-256-GCM authenticated)",
        }
        self.private_messages_log.appendleft(entry)
        return entry

    def export_report(self, fmt: str = "json") -> str:
        snap = self.snapshot()
        if fmt.lower() == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["attack_id", "attack_type", "expected", "actual", "passed", "mechanism", "timestamp"])
            for r in snap["attack_results"]:
                w.writerow([r["attack_id"], r["attack_type"], r["expected"], r["actual"], r["passed"], r["mechanism"], r["timestamp"]])
            return buf.getvalue()
        return json.dumps(
            {
                "generated_at": datetime.utcnow().isoformat() + "Z",
                "radio_mode": snap["pc5"]["mode"],
                "provenance": snap["analytics"]["provenance"],
                "analytics": snap["analytics"],
                "rf_gate": snap["rf_gate"],
                "private_session": snap["private_session"],
                "attack_results": snap["attack_results"],
            },
            indent=2,
        )

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            lats = sorted(self.latencies_ms)
            p50 = lats[len(lats) // 2] if lats else None
            p95 = lats[int(len(lats) * 0.95)] if len(lats) >= 20 else (lats[-1] if lats else None)
            pdr = (self.decode_ok_count / self.tx_count) if self.tx_count > 0 else None
            return {
                "running": self.running,
                "active_scenario": self.active_scenario,
                "link_interrupted": self.link_interrupted,
                "pc5": self.pc5.status.to_dict(),
                "vehicle_a": self.sim_a.state.to_dict(),
                "vehicle_b": self.sim_b.state.to_dict(),
                "received_vehicle_a": self.last_rx_cam.to_dict() if self.last_rx_cam else None,
                "received_denm": self.last_rx_denm.to_dict() if self.last_rx_denm else None,
                "plausibility": self.last_plausibility.to_dict(),
                "safety": self.last_safety.to_dict(),
                "can_gateway": {
                    "passed": self.can_a.passed_count,
                    "blocked": self.can_a.blocked_count,
                    "recent_blocks": self.can_a.audit_log[-10:][::-1],
                },
                "analytics": {
                    "tx_count": self.tx_count,
                    "rx_count": self.rx_count,
                    "decode_ok_count": self.decode_ok_count,
                    "sec_fail_count": self.sec_fail_count,
                    "replay_reject_count": self.replay_reject_count,
                    "pdr": round(pdr, 4) if pdr is not None else None,
                    "latency_p50_ms": round(p50, 2) if p50 is not None else None,
                    "latency_p95_ms": round(p95, 2) if p95 is not None else None,
                    "provenance": "SIMULATED" if self.pc5.status.mode == ExecutionMode.SIMULATION_ONLY else "MEASURED",
                },
                "recent_packets": list(self.packets)[:30],
                "security_events": list(self.security_events)[:30],
                "attack_results": list(self.attack_results)[:20],
                "sdr_link": {
                    "active": self.sdr_active,
                    "status": self.sdr_status,
                    "error": self.sdr_error,
                    "tx_serial": self.sdr_tx_serial,
                    "rx_serial": self.sdr_rx_serial,
                    "tdd_single": self.sdr_tdd_single,
                    "freq_mhz": round(self.sdr_freq_hz / 1e6, 3),
                    "tx_gain": self.sdr_tx_gain,
                    "rx_gain": self.sdr_rx_gain,
                    "sample_rate_ksps": DEFAULT_SAMPLE_RATE / 1e3,
                    "overruns": self.sdr_overruns,
                    "last_snr_db": self.sdr_last_snr_db,
                    "last_cfo_hz": self.sdr_last_cfo_hz,
                    "last_sync": self.sdr_last_sync,
                    "pc5_tx_frames": self.pc5_tx_frames,
                    "pc5_rx_frames": self.pc5_rx_frames,
                    "pc5_crc24_failures": self.pc5_crc24_failures,
                    "last_pc5_frame": self.last_pc5_frame,
                    "tx_log": list(self.pc5_tx_log)[:40],
                },
                "v2v_chat": {
                    "sent": list(self.v2v_chat_sent)[:50],
                    "received": list(self.v2v_chat_rx)[:50],
                },
                "rf_gate": self.rf_gate.to_dict(),
                "private_session": self.priv_a.summary(),
                "private_messages": list(self.private_messages_log)[:20],
                "v2n": self.v2n.status(),
                "pki": self.pki.export_public_bundle(),
            }
