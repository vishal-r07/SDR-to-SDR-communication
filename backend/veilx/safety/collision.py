"""Vehicle B's independent Safety Decision & Collision-Risk Engine."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Optional
from backend.veilx.its_messages.cam_denm import CAMMessage, DENMMessage
from backend.veilx.vehicle.simulator import VehicleState


@dataclass
class SafetyEvaluation:
    warning_level: str  # NORMAL | CAUTION | COLLISION RISK | EMERGENCY WARNING | MESSAGE UNTRUSTED
    relative_distance_m: Optional[float]
    longitudinal_sep_m: Optional[float]
    lateral_sep_m: Optional[float]
    closing_speed_mps: Optional[float]
    ttc_s: Optional[float]
    heading_diff_deg: Optional[float]
    trajectory_conflict: bool
    message_age_ms: Optional[float]
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "warning_level": self.warning_level,
            "relative_distance_m": round(self.relative_distance_m, 2) if self.relative_distance_m is not None else None,
            "longitudinal_sep_m": round(self.longitudinal_sep_m, 2) if self.longitudinal_sep_m is not None else None,
            "lateral_sep_m": round(self.lateral_sep_m, 2) if self.lateral_sep_m is not None else None,
            "closing_speed_mps": round(self.closing_speed_mps, 2) if self.closing_speed_mps is not None else None,
            "ttc_s": round(self.ttc_s, 2) if self.ttc_s is not None else None,
            "heading_diff_deg": round(self.heading_diff_deg, 1) if self.heading_diff_deg is not None else None,
            "trajectory_conflict": self.trajectory_conflict,
            "message_age_ms": round(self.message_age_ms, 1) if self.message_age_ms is not None else None,
            "reason": self.reason,
        }


class SafetyDecisionEngine:
    """Evaluates collision risk for Vehicle B using ONLY decoded & verified V2X messages."""

    @staticmethod
    def evaluate(
        veh_b: VehicleState,
        rx_cam: Optional[CAMMessage],
        rx_denm: Optional[DENMMessage],
        security_valid: bool,
        plausibility_class: str,
        message_age_ms: Optional[float],
    ) -> SafetyEvaluation:
        if rx_cam is None:
            return SafetyEvaluation(
                warning_level="NORMAL",
                relative_distance_m=None,
                longitudinal_sep_m=None,
                lateral_sep_m=None,
                closing_speed_mps=None,
                ttc_s=None,
                heading_diff_deg=None,
                trajectory_conflict=False,
                message_age_ms=message_age_ms,
                reason="No Vehicle A telemetry received yet.",
            )

        if not security_valid or plausibility_class in ("INVALID_SECURITY", "STALE_OR_REPLAYED"):
            return SafetyEvaluation(
                warning_level="MESSAGE UNTRUSTED",
                relative_distance_m=None,
                longitudinal_sep_m=None,
                lateral_sep_m=None,
                closing_speed_mps=None,
                ttc_s=None,
                heading_diff_deg=None,
                trajectory_conflict=False,
                message_age_ms=message_age_ms,
                reason=f"Security/freshness gate rejected message ({plausibility_class}); state untrusted.",
            )

        # Convert Vehicle A lat/lon back to Vehicle B's local ENU meters
        cos_lat = math.cos(math.radians(veh_b.origin_lat_deg))
        ax_m = (rx_cam.longitude_deg - veh_b.origin_lon_deg) * 111_111.0 * max(0.1, cos_lat)
        ay_m = (rx_cam.latitude_deg - veh_b.origin_lat_deg) * 111_111.0

        dx = ax_m - veh_b.x_m
        dy = ay_m - veh_b.y_m
        dist = math.hypot(dx, dy)

        hdg_b = math.radians(veh_b.heading_deg)
        hdg_a = math.radians(rx_cam.heading_deg)
        # Longitudinal & lateral in Vehicle B's body frame
        long_sep = dx * math.cos(hdg_b) + dy * math.sin(hdg_b)
        lat_sep = -dx * math.sin(hdg_b) + dy * math.cos(hdg_b)

        hdg_diff = abs(((rx_cam.heading_deg - veh_b.heading_deg + 180.0) % 360.0) - 180.0)

        # Same-direction closing speed vs crossing/opposing trajectory check
        ttc: Optional[float] = None
        closing_speed: Optional[float] = None
        trajectory_conflict = False

        if hdg_diff < 35.0 and abs(lat_sep) < 3.0 and long_sep > 0:
            # Same-direction car-following
            closing_speed = veh_b.speed_mps - rx_cam.speed_mps
            if closing_speed > 0.2:
                ttc = long_sep / closing_speed
        else:
            # Crossing or opposing trajectory: forward 4-second lookahead minimum distance
            vbx, vby = veh_b.speed_mps * math.cos(hdg_b), veh_b.speed_mps * math.sin(hdg_b)
            vax, vay = rx_cam.speed_mps * math.cos(hdg_a), rx_cam.speed_mps * math.sin(hdg_a)
            rvx, rvy = vax - vbx, vay - vby
            rv2 = rvx * rvx + rvy * rvy
            if rv2 > 0.25:
                t_cpa = max(0.0, min(5.0, -(dx * rvx + dy * rvy) / rv2))
                min_d = math.hypot(dx + rvx * t_cpa, dy + rvy * t_cpa)
                closing_speed = -(dx * rvx + dy * rvy) / max(0.1, dist)
                if min_d < 4.0 and t_cpa > 0.0 and dist < 80.0:
                    trajectory_conflict = True
                    ttc = t_cpa

        # Stale age check
        if message_age_ms is not None and message_age_ms > 2000.0:
            return SafetyEvaluation(
                warning_level="CAUTION",
                relative_distance_m=dist,
                longitudinal_sep_m=long_sep,
                lateral_sep_m=lat_sep,
                closing_speed_mps=closing_speed,
                ttc_s=ttc,
                heading_diff_deg=hdg_diff,
                trajectory_conflict=trajectory_conflict,
                message_age_ms=message_age_ms,
                reason=f"Link degraded: last valid Vehicle A message is {message_age_ms/1000.0:.1f}s old.",
            )

        # Emergency DENM or critical TTC
        if (rx_denm is not None and rx_denm.cause_code in (97, 99) and dist < 120.0) or (
            rx_cam.emergency_brake_engaged and dist < 70.0
        ):
            return SafetyEvaluation(
                warning_level="EMERGENCY WARNING",
                relative_distance_m=dist,
                longitudinal_sep_m=long_sep,
                lateral_sep_m=lat_sep,
                closing_speed_mps=closing_speed,
                ttc_s=ttc,
                heading_diff_deg=hdg_diff,
                trajectory_conflict=trajectory_conflict,
                message_age_ms=message_age_ms,
                reason="Vehicle A emergency braking / DENM hazard ahead!",
            )

        if (ttc is not None and ttc < 2.5) or trajectory_conflict:
            return SafetyEvaluation(
                warning_level="COLLISION RISK",
                relative_distance_m=dist,
                longitudinal_sep_m=long_sep,
                lateral_sep_m=lat_sep,
                closing_speed_mps=closing_speed,
                ttc_s=ttc,
                heading_diff_deg=hdg_diff,
                trajectory_conflict=trajectory_conflict,
                message_age_ms=message_age_ms,
                reason=f"Collision risk detected (dist={dist:.1f}m, TTC={ttc:.2f}s)." if ttc else "Trajectory intersection conflict!",
            )

        if (ttc is not None and ttc < 5.0) or (dist < 25.0 and long_sep > 0):
            return SafetyEvaluation(
                warning_level="CAUTION",
                relative_distance_m=dist,
                longitudinal_sep_m=long_sep,
                lateral_sep_m=lat_sep,
                closing_speed_mps=closing_speed,
                ttc_s=ttc,
                heading_diff_deg=hdg_diff,
                trajectory_conflict=trajectory_conflict,
                message_age_ms=message_age_ms,
                reason=f"Following distance tight ({dist:.1f}m).",
            )

        return SafetyEvaluation(
            warning_level="NORMAL",
            relative_distance_m=dist,
            longitudinal_sep_m=long_sep,
            lateral_sep_m=lat_sep,
            closing_speed_mps=closing_speed,
            ttc_s=ttc,
            heading_diff_deg=hdg_diff,
            trajectory_conflict=trajectory_conflict,
            message_age_ms=message_age_ms,
            reason="Nominal separation and kinematics.",
        )
