"""DBC-style CAN signal generator and CAN Security Gateway (allowlist, range, rate, consistency)."""

from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from backend.veilx.vehicle.canonical import CanonicalVehicleState
from backend.veilx.vehicle.simulator import VehicleState


# Simplified DBC-compatible CAN ID definitions (aligned with config/can/veilx_vehicle.dbc)
CAN_DBC_SPEC: Dict[int, Dict[str, Any]] = {
    0x050: {"name": "UNOQ_MASTER_CMD", "dlc": 4, "period_ms": 100, "signals": ["drive_mode", "load_cmd", "navic_cmd", "headlight_cmd", "siren_cmd"]},
    0x101: {"name": "POWERTRAIN_STATUS", "dlc": 8, "period_ms": 20, "signals": ["speed_cms", "heading_cdeg", "accel_cms2", "flags", "category"]},
    0x102: {"name": "DYNAMICS_GNSS_POS", "dlc": 8, "period_ms": 20, "signals": ["latitude_1e6", "longitude_1e6"]},
    0x103: {"name": "BODY_ALT_DIM_NAVIC", "dlc": 8, "period_ms": 50, "signals": ["altitude_dm", "length_dm", "width_dm", "navic_sats", "active_mode"]},
    0x201: {"name": "BODY_LIGHTS", "dlc": 4, "period_ms": 100, "signals": ["headlight_on", "warning_led_state", "emergency_siren", "fault_code"]},
}


@dataclass
class CANFrame:
    can_id: int
    dlc: int
    payload: bytes
    timestamp: float
    source: str = "SIMULATED_ECU"
    provenance: str = "SIMULATED"


@dataclass
class CANGatewayDecision:
    can_id: int
    accepted: bool
    reason: str
    mode: str = "INLINE_GATEWAY"  # vs PASSIVE_MONITOR
    timestamp: float = field(default_factory=time.time)


class CANSignalGateway:
    """Encodes vehicle state into DBC CAN frames and enforces gateway security policies."""

    def __init__(self, inline_blocking: bool = True):
        self.inline_blocking = inline_blocking
        self._last_rx_time: Dict[int, float] = {}
        self.audit_log: List[Dict[str, Any]] = []
        self.blocked_count: int = 0
        self.passed_count: int = 0

    def generate_frames(self, state: VehicleState) -> List[CANFrame]:
        now = time.time()
        # 0x101: speed (uint16 0.01 km/h), rpm (uint16), accel_pct (uint8), brake_pct (uint8), reserved (2B)
        spd_raw = max(0, min(65535, int(round(state.speed_mps * 3.6 * 100))))
        rpm_raw = max(0, min(65535, int(round(state.engine_rpm))))
        p101 = struct.pack(">HHBB2x", spd_raw, rpm_raw, int(state.accelerator_pct), int(state.brake_pct))

        # 0x102: long_accel (int16 0.01 m/s2), lat_accel (int16 0.01), yaw_rate (int16 0.01 dps), steer (int16 0.1 deg)
        p102 = struct.pack(
            ">hhhh",
            int(round(state.accel_mps2 * 100)),
            int(round(state.lateral_accel_mps2 * 100)),
            int(round(state.yaw_rate_dps * 100)),
            int(round(state.steering_deg * 10)),
        )

        # 0x103: flags byte
        flags = (
            (1 if state.brake_lamp else 0)
            | ((1 if state.left_indicator else 0) << 1)
            | ((1 if state.right_indicator else 0) << 2)
            | ((1 if state.emergency_brake else 0) << 3)
        )
        p103 = struct.pack(">B3x", flags)

        return [
            CANFrame(0x101, 8, p101, now),
            CANFrame(0x102, 8, p102, now),
            CANFrame(0x103, 4, p103, now),
        ]

    def inspect_and_filter(self, frame: CANFrame) -> CANGatewayDecision:
        mode = "INLINE_GATEWAY" if self.inline_blocking else "PASSIVE_MONITOR"
        spec = CAN_DBC_SPEC.get(frame.can_id)
        if spec is None:
            return self._record(frame.can_id, False, f"CAN ID 0x{frame.can_id:03X} not in allowlist", mode)

        if frame.dlc != spec["dlc"] or len(frame.payload) != spec["dlc"]:
            return self._record(frame.can_id, False, f"DLC mismatch (got {frame.dlc}, expected {spec['dlc']})", mode)

        # Rate check (reject flood < 2 ms)
        prev = self._last_rx_time.get(frame.can_id)
        if prev is not None and (frame.timestamp - prev) < 0.002:
            return self._record(frame.can_id, False, "CAN frame rate abuse (<2ms inter-arrival)", mode)
        self._last_rx_time[frame.can_id] = frame.timestamp

        # Signal range check on 0x101 (supports both sim >HHBB2x and UNOQ Nano >HHhBB)
        if frame.can_id == 0x101:
            spd_raw, _, accel_p, brake_p = struct.unpack(">HHBB2x", frame.payload)
            speed_kmh = spd_raw / 100.0
            if speed_kmh > 250.0 or accel_p > 100 or brake_p > 100:
                return self._record(frame.can_id, False, f"Out-of-range powertrain signal (speed={speed_kmh:.1f} km/h)", mode)

        return self._record(frame.can_id, True, "OK", mode)

    def ingest_unoq_frame(
        self,
        can_id: int,
        payload: bytes,
        canonical: CanonicalVehicleState,
        timestamp: Optional[float] = None,
    ) -> CANGatewayDecision:
        """Validate & decode real UNO Q / Nano DBC CAN frame into CanonicalVehicleState."""
        ts = timestamp if timestamp is not None else time.time()
        spec = CAN_DBC_SPEC.get(can_id)
        if spec is None:
            return self._record(can_id, False, f"CAN ID 0x{can_id:03X} not in allowlist", "INLINE_GATEWAY")
        if len(payload) < spec["dlc"]:
            return self._record(can_id, False, f"DLC mismatch for 0x{can_id:03X}", "INLINE_GATEWAY")

        prev = self._last_rx_time.get(can_id)
        if prev is not None and (ts - prev) < 0.002:
            return self._record(can_id, False, "CAN frame rate abuse (<2ms)", "INLINE_GATEWAY")
        self._last_rx_time[can_id] = ts

        if can_id == 0x101:
            spd_cms, hdg_cdeg, acc_cms2, flags, cat = struct.unpack(">HHhBB", payload[:8])
            spd_mps = spd_cms / 100.0
            hdg_deg = hdg_cdeg / 100.0
            acc_mps2 = acc_cms2 / 100.0
            if spd_mps > 120.0 or hdg_deg >= 360.0 or abs(acc_mps2) > 20.0:
                return self._record(can_id, False, "Implausible 0x101 dynamics signal", "INLINE_GATEWAY")
            canonical.speed_mps = spd_mps
            canonical.heading_deg = hdg_deg
            canonical.longitudinal_accel_mps2 = acc_mps2
            canonical.brake_active = bool(flags & 0x01)
            canonical.emergency_brake = bool(flags & 0x02)
            canonical.load_flag = bool(flags & 0x04)
            canonical.gnss_fix_valid = bool(flags & 0x08)
            if not canonical.gnss_fix_valid:
                canonical.latitude_deg = None
                canonical.longitude_deg = None
                canonical.position_confidence_m = 999.0
            canonical.station_category = 10 if cat == 5 else 5
            canonical.provenance = "CAN_HARDWARE"
            canonical.generation_time_ms = int(ts * 1000)
        elif can_id == 0x102:
            lat_1e6, lon_1e6 = struct.unpack(">ii", payload[:8])
            lat, lon = lat_1e6 / 1e6, lon_1e6 / 1e6
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                return self._record(can_id, False, "Out-of-range GNSS coordinates in 0x102", "INLINE_GATEWAY")
            if canonical.gnss_fix_valid:
                canonical.latitude_deg = lat
                canonical.longitude_deg = lon
                canonical.position_confidence_m = 2.5
        elif can_id == 0x103:
            alt_dm, len_dm, wid_dm, sats, _mode = struct.unpack(">hBBBB", payload[:6])
            canonical.altitude_m = alt_dm / 10.0
            canonical.vehicle_length_m = max(0.5, len_dm / 10.0)
            canonical.vehicle_width_m = max(0.5, wid_dm / 10.0)
            canonical.navic_satellites = min(32, sats)
            if sats == 0:
                canonical.gnss_fix_valid = False
                canonical.latitude_deg = None
                canonical.longitude_deg = None
                canonical.position_confidence_m = 999.0
        elif can_id == 0x201:
            canonical.headlight_on = bool(payload[0])
            canonical.warning_led_state = min(2, int(payload[1]))
            canonical.emergency_siren = bool(payload[2])

        return self._record(can_id, True, "OK", "INLINE_GATEWAY")

    def is_stale(self, can_id: int, max_age_s: float = 1.0, now: Optional[float] = None) -> bool:
        t = now if now is not None else time.time()
        last = self._last_rx_time.get(can_id)
        return last is None or (t - last) > max_age_s

    def _record(self, can_id: int, accepted: bool, reason: str, mode: str) -> CANGatewayDecision:
        if accepted:
            self.passed_count += 1
        else:
            self.blocked_count += 1
        dec = CANGatewayDecision(can_id=can_id, accepted=accepted, reason=reason, mode=mode)
        if not accepted:
            self.audit_log.append(
                {
                    "timestamp": dec.timestamp,
                    "can_id": f"0x{can_id:03X}",
                    "accepted": accepted,
                    "reason": reason,
                    "mode": mode,
                }
            )
            if len(self.audit_log) > 200:
                self.audit_log = self.audit_log[-200:]
        return dec
