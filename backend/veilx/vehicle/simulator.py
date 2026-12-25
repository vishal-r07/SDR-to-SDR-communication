"""Independent Vehicle A & Vehicle B continuous physics simulators (bicycle kinematics)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class VehicleState:
    vehicle_id: str
    station_id: int
    x_m: float = 0.0
    y_m: float = 0.0  # lane offset in meters (lane 1 = -1.8, lane 2 = +1.8)
    heading_deg: float = 0.0  # 0 = +X (East), 90 = +Y (North)
    speed_mps: float = 15.0
    target_speed_mps: float = 15.0
    accel_mps2: float = 0.0
    lateral_accel_mps2: float = 0.0
    steering_deg: float = 0.0
    yaw_rate_dps: float = 0.0
    accelerator_pct: float = 30.0
    brake_pct: float = 0.0
    brake_lamp: bool = False
    emergency_brake: bool = False
    left_indicator: bool = False
    right_indicator: bool = False
    wheel_rot_rad: float = 0.0
    engine_rpm: float = 1800.0
    length_m: float = 4.5
    width_m: float = 1.9
    origin_lat_deg: float = 12.8448  # IIIT Bangalore campus ref
    origin_lon_deg: float = 77.6632

    @property
    def latitude_deg(self) -> float:
        return self.origin_lat_deg + (self.y_m / 111_111.0)

    @property
    def longitude_deg(self) -> float:
        cos_lat = math.cos(math.radians(self.origin_lat_deg))
        return self.origin_lon_deg + (self.x_m / (111_111.0 * max(0.1, cos_lat)))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "vehicle_id": self.vehicle_id,
            "station_id": self.station_id,
            "x_m": round(self.x_m, 3),
            "y_m": round(self.y_m, 3),
            "latitude_deg": round(self.latitude_deg, 7),
            "longitude_deg": round(self.longitude_deg, 7),
            "heading_deg": round(self.heading_deg % 360.0, 2),
            "speed_mps": round(self.speed_mps, 3),
            "speed_kmh": round(self.speed_mps * 3.6, 2),
            "target_speed_mps": round(self.target_speed_mps, 3),
            "accel_mps2": round(self.accel_mps2, 3),
            "lateral_accel_mps2": round(self.lateral_accel_mps2, 3),
            "steering_deg": round(self.steering_deg, 2),
            "yaw_rate_dps": round(self.yaw_rate_dps, 2),
            "accelerator_pct": round(self.accelerator_pct, 1),
            "brake_pct": round(self.brake_pct, 1),
            "brake_lamp": self.brake_lamp,
            "emergency_brake": self.emergency_brake,
            "left_indicator": self.left_indicator,
            "right_indicator": self.right_indicator,
            "wheel_rot_rad": round(self.wheel_rot_rad, 3),
            "engine_rpm": round(self.engine_rpm, 0),
            "length_m": self.length_m,
            "width_m": self.width_m,
            "provenance": "SIMULATED",
        }


class VehicleSimulator:
    """Deterministic continuous-time vehicle simulator (one instance per vehicle)."""

    WHEELBASE_M = 2.7
    WHEEL_RADIUS_M = 0.33
    MAX_ACCEL_MPS2 = 3.5
    MAX_BRAKE_MPS2 = -8.5

    def __init__(self, state: VehicleState):
        self.state = state

    def step(self, dt_s: float) -> VehicleState:
        s = self.state
        if dt_s <= 0:
            return s

        if s.emergency_brake:
            s.brake_pct = 100.0
            s.accelerator_pct = 0.0
            s.accel_mps2 = self.MAX_BRAKE_MPS2 if s.speed_mps > 0.05 else 0.0
        else:
            err = s.target_speed_mps - s.speed_mps
            raw_a = max(self.MAX_BRAKE_MPS2, min(self.MAX_ACCEL_MPS2, err * 1.4))
            if abs(err) < 0.05 and s.target_speed_mps == 0.0:
                raw_a = 0.0
                s.speed_mps = 0.0
            s.accel_mps2 = raw_a
            if raw_a > 0.1:
                s.accelerator_pct = min(100.0, (raw_a / self.MAX_ACCEL_MPS2) * 100.0)
                s.brake_pct = 0.0
            elif raw_a < -0.2:
                s.accelerator_pct = 0.0
                s.brake_pct = min(100.0, (-raw_a / abs(self.MAX_BRAKE_MPS2)) * 100.0)
            else:
                s.accelerator_pct = 10.0 if s.speed_mps > 0.5 else 0.0
                s.brake_pct = 0.0

        s.brake_lamp = s.brake_pct > 5.0 or s.emergency_brake
        s.speed_mps = max(0.0, min(45.0, s.speed_mps + s.accel_mps2 * dt_s))

        # Bicycle kinematics
        steer_rad = math.radians(max(-35.0, min(35.0, s.steering_deg)))
        yaw_rate_rad = (s.speed_mps / self.WHEELBASE_M) * math.tan(steer_rad)
        s.yaw_rate_dps = math.degrees(yaw_rate_rad)
        s.lateral_accel_mps2 = s.speed_mps * yaw_rate_rad
        s.heading_deg = (s.heading_deg + s.yaw_rate_dps * dt_s) % 360.0

        hdg_rad = math.radians(s.heading_deg)
        s.x_m += s.speed_mps * math.cos(hdg_rad) * dt_s
        s.y_m += s.speed_mps * math.sin(hdg_rad) * dt_s

        # Wrap road loop [0..400m] for continuous testing unless intersection mode
        if s.x_m > 400.0:
            s.x_m -= 400.0
        elif s.x_m < -50.0:
            s.x_m += 400.0

        s.wheel_rot_rad = (s.wheel_rot_rad + (s.speed_mps / self.WHEEL_RADIUS_M) * dt_s) % (2.0 * math.pi)
        s.engine_rpm = 800.0 + (s.speed_mps * 95.0) + (s.accelerator_pct * 18.0)
        return s
