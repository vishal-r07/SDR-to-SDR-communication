"""VEIL-X Lab CAM and DENM bit-level encoder/decoder (VEILX_LAB_CAM_DENM_V1).

NOTE: Uses a reduced internal lab bit-packed schema inspired by ETSI EN 302 637-2/3.
Explicitly labelled VEILX_LAB_CAM / VEILX_LAB_DENM (not full ASN.1-compiled ETSI conformance).
"""

from __future__ import annotations

SCHEMA_PROFILE = "VEILX_LAB_CAM_DENM_V1"

import math
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from backend.veilx.vehicle.simulator import VehicleState


ITS_EPOCH_UNIX_OFFSET_MS = 1072915200000  # 2004-01-01T00:00:00Z in Unix ms


class UPERBitWriter:
    """Unaligned Packed Encoding Rules (ITU-T X.691) bit writer."""

    def __init__(self):
        self._bits: List[int] = []

    def write_uint(self, value: int, bit_len: int) -> None:
        for i in range(bit_len - 1, -1, -1):
            self._bits.append((value >> i) & 1)

    def write_constrained_int(self, value: int, min_val: int, max_val: int, bit_len: int) -> None:
        clamped = max(min_val, min(max_val, value))
        self.write_uint(clamped - min_val, bit_len)

    def to_bytes(self) -> bytes:
        rem = len(self._bits) % 8
        if rem != 0:
            self._bits.extend([0] * (8 - rem))
        out = bytearray(len(self._bits) // 8)
        for i in range(len(out)):
            b = 0
            for j in range(8):
                b = (b << 1) | self._bits[i * 8 + j]
            out[i] = b
        return bytes(out)


class UPERBitReader:
    """Unaligned Packed Encoding Rules (ITU-T X.691) bit reader."""

    def __init__(self, data: bytes):
        self._bits: List[int] = []
        for byte in data:
            for i in range(7, -1, -1):
                self._bits.append((byte >> i) & 1)
        self._pos = 0

    def remaining_bits(self) -> int:
        return len(self._bits) - self._pos

    def read_uint(self, bit_len: int) -> int:
        if self._pos + bit_len > len(self._bits):
            raise ValueError("Truncated UPER bitstream.")
        val = 0
        for _ in range(bit_len):
            val = (val << 1) | self._bits[self._pos]
            self._pos += 1
        return val

    def read_constrained_int(self, min_val: int, max_val: int, bit_len: int) -> int:
        offset = self.read_uint(bit_len)
        val = min_val + offset
        if val > max_val:
            raise ValueError(f"UPER integer {val} exceeds max {max_val}.")
        return val


@dataclass
class CAMMessage:
    station_id: int
    generation_delta_time: int
    station_type: int
    latitude_deg: float
    longitude_deg: float
    altitude_m: float
    heading_deg: float
    speed_mps: float
    drive_direction: int  # 0=forward, 1=backward, 2=unavailable
    longitudinal_accel_mps2: float
    yaw_rate_dps: float
    vehicle_length_m: float
    vehicle_width_m: float
    brake_pedal_engaged: bool
    gas_pedal_engaged: bool
    emergency_brake_engaged: bool
    protocol_version: int = 2
    message_id: int = 2  # CAM

    def to_dict(self) -> Dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "message_id": self.message_id,
            "message_type": "CAM",
            "station_id": self.station_id,
            "generation_delta_time": self.generation_delta_time,
            "station_type": self.station_type,
            "latitude_deg": round(self.latitude_deg, 7),
            "longitude_deg": round(self.longitude_deg, 7),
            "altitude_m": round(self.altitude_m, 2),
            "heading_deg": round(self.heading_deg, 2),
            "speed_mps": round(self.speed_mps, 3),
            "drive_direction": self.drive_direction,
            "longitudinal_accel_mps2": round(self.longitudinal_accel_mps2, 2),
            "yaw_rate_dps": round(self.yaw_rate_dps, 2),
            "vehicle_length_m": round(self.vehicle_length_m, 1),
            "vehicle_width_m": round(self.vehicle_width_m, 1),
            "brake_pedal_engaged": self.brake_pedal_engaged,
            "gas_pedal_engaged": self.gas_pedal_engaged,
            "emergency_brake_engaged": self.emergency_brake_engaged,
        }


@dataclass
class DENMMessage:
    station_id: int
    originating_station_id: int
    sequence_number: int
    detection_time_ms: int
    reference_time_ms: int
    termination: int  # 0=none, 1=cancellation, 2=negation
    latitude_deg: float
    longitude_deg: float
    relevance_distance: int  # 0=lessThan50m..7=unavailable
    validity_duration_s: int
    cause_code: int  # e.g. 99=dangerousSituation, 97=collisionRisk, 94=stationaryVehicle
    sub_cause_code: int  # e.g. 1=emergencyElectronicBrakeLights
    information_quality: int = 7
    protocol_version: int = 2
    message_id: int = 1  # DENM

    def to_dict(self) -> Dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "message_id": self.message_id,
            "message_type": "DENM",
            "station_id": self.station_id,
            "originating_station_id": self.originating_station_id,
            "sequence_number": self.sequence_number,
            "detection_time_ms": self.detection_time_ms,
            "reference_time_ms": self.reference_time_ms,
            "termination": self.termination,
            "latitude_deg": round(self.latitude_deg, 7),
            "longitude_deg": round(self.longitude_deg, 7),
            "relevance_distance": self.relevance_distance,
            "validity_duration_s": self.validity_duration_s,
            "cause_code": self.cause_code,
            "sub_cause_code": self.sub_cause_code,
            "information_quality": self.information_quality,
        }


def cam_from_vehicle_state(state: VehicleState, timestamp_ms: Optional[int] = None) -> CAMMessage:
    ts_ms = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
    its_ms = max(0, ts_ms - ITS_EPOCH_UNIX_OFFSET_MS)
    return CAMMessage(
        station_id=state.station_id,
        generation_delta_time=its_ms % 65536,
        station_type=5,  # passengerCar
        latitude_deg=state.latitude_deg,
        longitude_deg=state.longitude_deg,
        altitude_m=920.0,  # Bengaluru elevation approx
        heading_deg=state.heading_deg % 360.0,
        speed_mps=state.speed_mps,
        drive_direction=0,
        longitudinal_accel_mps2=state.accel_mps2,
        yaw_rate_dps=state.yaw_rate_dps,
        vehicle_length_m=state.length_m,
        vehicle_width_m=state.width_m,
        brake_pedal_engaged=state.brake_pct > 5.0,
        gas_pedal_engaged=state.accelerator_pct > 5.0,
        emergency_brake_engaged=state.emergency_brake,
    )


def encode_cam_uper(cam: CAMMessage) -> bytes:
    w = UPERBitWriter()
    w.write_uint(cam.protocol_version, 8)
    w.write_uint(cam.message_id, 8)
    w.write_uint(cam.station_id & 0xFFFFFFFF, 32)
    w.write_uint(cam.generation_delta_time & 0xFFFF, 16)
    w.write_uint(cam.station_type & 0xFF, 8)

    lat_raw = int(round(cam.latitude_deg * 1e7))
    lon_raw = int(round(cam.longitude_deg * 1e7))
    alt_raw = int(round(cam.altitude_m * 100))
    w.write_constrained_int(lat_raw, -900000000, 900000001, 31)
    w.write_constrained_int(lon_raw, -1800000000, 1800000001, 32)
    w.write_constrained_int(10, 0, 4095, 12)  # semiMajorConfidence (10 cm)
    w.write_constrained_int(10, 0, 4095, 12)  # semiMinorConfidence
    w.write_constrained_int(0, 0, 3601, 12)   # semiMajorOrientation
    w.write_constrained_int(alt_raw, -100000, 800001, 20)
    w.write_uint(1, 4)  # altitudeConfidence

    hdg_raw = int(round((cam.heading_deg % 360.0) * 10.0))
    spd_raw = int(round(cam.speed_mps * 100.0))
    w.write_constrained_int(hdg_raw, 0, 3601, 12)
    w.write_constrained_int(10, 1, 127, 7)
    w.write_constrained_int(spd_raw, 0, 16383, 14)
    w.write_constrained_int(10, 1, 127, 7)
    w.write_constrained_int(cam.drive_direction, 0, 2, 2)
    w.write_constrained_int(int(round(cam.vehicle_length_m * 10)), 1, 1023, 10)
    w.write_constrained_int(int(round(cam.vehicle_width_m * 10)), 1, 62, 6)
    w.write_constrained_int(int(round(cam.longitudinal_accel_mps2 * 10)), -160, 161, 9)
    w.write_constrained_int(10, 0, 102, 7)
    w.write_constrained_int(int(round(cam.yaw_rate_dps * 100)), -32766, 32767, 16)

    accel_ctrl = (
        (1 if cam.brake_pedal_engaged else 0)
        | ((1 if cam.gas_pedal_engaged else 0) << 1)
        | ((1 if cam.emergency_brake_engaged else 0) << 2)
    )
    w.write_uint(accel_ctrl, 7)
    return w.to_bytes()


def decode_cam_uper(data: bytes) -> CAMMessage:
    r = UPERBitReader(data)
    ver = r.read_uint(8)
    mid = r.read_uint(8)
    if mid != 2:
        raise ValueError(f"Expected CAM messageID=2, got {mid}.")
    sid = r.read_uint(32)
    gdt = r.read_uint(16)
    stype = r.read_uint(8)

    lat_raw = r.read_constrained_int(-900000000, 900000001, 31)
    lon_raw = r.read_constrained_int(-1800000000, 1800000001, 32)
    _ = r.read_constrained_int(0, 4095, 12)
    _ = r.read_constrained_int(0, 4095, 12)
    _ = r.read_constrained_int(0, 3601, 12)
    alt_raw = r.read_constrained_int(-100000, 800001, 20)
    _ = r.read_uint(4)

    hdg_raw = r.read_constrained_int(0, 3601, 12)
    _ = r.read_constrained_int(1, 127, 7)
    spd_raw = r.read_constrained_int(0, 16383, 14)
    _ = r.read_constrained_int(1, 127, 7)
    ddir = r.read_constrained_int(0, 2, 2)
    vlen_raw = r.read_constrained_int(1, 1023, 10)
    vwid_raw = r.read_constrained_int(1, 62, 6)
    lacc_raw = r.read_constrained_int(-160, 161, 9)
    _ = r.read_constrained_int(0, 102, 7)
    yaw_raw = r.read_constrained_int(-32766, 32767, 16)
    accel_ctrl = r.read_uint(7)

    return CAMMessage(
        protocol_version=ver,
        message_id=mid,
        station_id=sid,
        generation_delta_time=gdt,
        station_type=stype,
        latitude_deg=lat_raw / 1e7,
        longitude_deg=lon_raw / 1e7,
        altitude_m=alt_raw / 100.0,
        heading_deg=hdg_raw / 10.0,
        speed_mps=spd_raw / 100.0,
        drive_direction=ddir,
        longitudinal_accel_mps2=lacc_raw / 10.0,
        yaw_rate_dps=yaw_raw / 100.0,
        vehicle_length_m=vlen_raw / 10.0,
        vehicle_width_m=vwid_raw / 10.0,
        brake_pedal_engaged=bool(accel_ctrl & 1),
        gas_pedal_engaged=bool(accel_ctrl & 2),
        emergency_brake_engaged=bool(accel_ctrl & 4),
    )


def encode_denm_uper(denm: DENMMessage) -> bytes:
    w = UPERBitWriter()
    w.write_uint(denm.protocol_version, 8)
    w.write_uint(denm.message_id, 8)
    w.write_uint(denm.station_id & 0xFFFFFFFF, 32)
    w.write_uint(denm.originating_station_id & 0xFFFFFFFF, 32)
    w.write_uint(denm.sequence_number & 0xFFFF, 16)
    w.write_uint(denm.detection_time_ms & 0x3FFFFFFFFFF, 42)
    w.write_uint(denm.reference_time_ms & 0x3FFFFFFFFFF, 42)
    w.write_constrained_int(denm.termination, 0, 2, 2)
    w.write_constrained_int(int(round(denm.latitude_deg * 1e7)), -900000000, 900000001, 31)
    w.write_constrained_int(int(round(denm.longitude_deg * 1e7)), -1800000000, 1800000001, 32)
    w.write_constrained_int(denm.relevance_distance, 0, 7, 3)
    w.write_constrained_int(denm.validity_duration_s, 0, 86400, 17)
    w.write_constrained_int(denm.information_quality, 0, 7, 3)
    w.write_uint(denm.cause_code & 0xFF, 8)
    w.write_uint(denm.sub_cause_code & 0xFF, 8)
    return w.to_bytes()


def decode_denm_uper(data: bytes) -> DENMMessage:
    r = UPERBitReader(data)
    ver = r.read_uint(8)
    mid = r.read_uint(8)
    if mid != 1:
        raise ValueError(f"Expected DENM messageID=1, got {mid}.")
    sid = r.read_uint(32)
    orig_sid = r.read_uint(32)
    seq = r.read_uint(16)
    det_t = r.read_uint(42)
    ref_t = r.read_uint(42)
    term = r.read_constrained_int(0, 2, 2)
    lat_raw = r.read_constrained_int(-900000000, 900000001, 31)
    lon_raw = r.read_constrained_int(-1800000000, 1800000001, 32)
    rel_dist = r.read_constrained_int(0, 7, 3)
    val_dur = r.read_constrained_int(0, 86400, 17)
    iq = r.read_constrained_int(0, 7, 3)
    cc = r.read_uint(8)
    scc = r.read_uint(8)
    return DENMMessage(
        protocol_version=ver,
        message_id=mid,
        station_id=sid,
        originating_station_id=orig_sid,
        sequence_number=seq,
        detection_time_ms=det_t,
        reference_time_ms=ref_t,
        termination=term,
        latitude_deg=lat_raw / 1e7,
        longitude_deg=lon_raw / 1e7,
        relevance_distance=rel_dist,
        validity_duration_s=val_dur,
        cause_code=cc,
        sub_cause_code=scc,
        information_quality=iq,
    )
