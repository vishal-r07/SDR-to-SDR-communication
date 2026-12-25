"""Canonical versioned VEIL-X Vehicle State model with explicit SI units."""

from __future__ import annotations

import time
from typing import Optional
from pydantic import BaseModel, Field


class CanonicalVehicleState(BaseModel):
    """Single source of truth for vehicle state across CAN, V2X facilities, safety, and UI."""

    schema_version: str = "1.0.0"
    station_id: int = 1001
    station_category: int = Field(default=5, ge=0, le=255)  # 5=passengerCar, 10=specialVehicle/emergency
    latitude_deg: Optional[float] = Field(default=12.9716, ge=-90.0, le=90.0)
    longitude_deg: Optional[float] = Field(default=77.5946, ge=-180.0, le=180.0)
    altitude_m: Optional[float] = Field(default=920.0, ge=-1000.0, le=10000.0)
    position_confidence_m: float = Field(default=2.5, ge=0.0)
    gnss_fix_valid: bool = True
    navic_satellites: int = Field(default=9, ge=0, le=32)

    speed_mps: float = Field(default=0.0, ge=0.0, le=120.0)
    heading_deg: float = Field(default=0.0, ge=0.0, lt=360.0)
    drive_direction: int = Field(default=0, ge=0, le=2)  # 0=forward, 1=backward, 2=unavailable
    longitudinal_accel_mps2: float = Field(default=0.0, ge=-20.0, le=20.0)
    yaw_rate_dps: float = Field(default=0.0, ge=-180.0, le=180.0)

    vehicle_length_m: float = Field(default=4.5, gt=0.0, le=30.0)
    vehicle_width_m: float = Field(default=1.8, gt=0.0, le=5.0)

    brake_active: bool = False
    emergency_brake: bool = False
    load_flag: bool = False
    headlight_on: bool = True
    warning_led_state: int = Field(default=0, ge=0, le=2)
    emergency_siren: bool = False
    event_state: str = "NORMAL_DRIVING"

    generation_time_ms: int = Field(default_factory=lambda: int(time.time() * 1000))
    provenance: str = "SIMULATED"  # CAN_HARDWARE | SIMULATED
