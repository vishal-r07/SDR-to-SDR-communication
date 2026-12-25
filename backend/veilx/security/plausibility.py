"""Physical Plausibility & Misbehaviour Detection Engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from backend.veilx.its_messages.cam_denm import CAMMessage
from backend.veilx.security.pki import SecurityVerifyResult


@dataclass
class PlausibilityAssessment:
    classification: str  # TRUSTED_AND_CONSISTENT | AUTHENTIC_BUT_SUSPICIOUS | INVALID_SECURITY | STALE_OR_REPLAYED | INSUFFICIENT_EVIDENCE
    reasons: List[str] = field(default_factory=list)
    observed_speed_mps: Optional[float] = None
    claimed_speed_mps: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "classification": self.classification,
            "reasons": self.reasons,
            "observed_speed_mps": round(self.observed_speed_mps, 2) if self.observed_speed_mps is not None else None,
            "claimed_speed_mps": round(self.claimed_speed_mps, 2) if self.claimed_speed_mps is not None else None,
        }


class PhysicalPlausibilityEngine:
    """Cross-checks cryptographically valid CAM telemetry against physical kinematics."""

    def __init__(self):
        self._last_cam: Dict[int, tuple[CAMMessage, float]] = {}

    def reset(self) -> None:
        self._last_cam.clear()

    def evaluate(
        self,
        sec_res: SecurityVerifyResult,
        cam: Optional[CAMMessage],
        rx_time_s: float,
    ) -> PlausibilityAssessment:
        # Cryptographic failure ALWAYS overrides plausibility
        if not sec_res.valid:
            if sec_res.status_code in ("REPLAY_DETECTED", "STALE_MESSAGE"):
                return PlausibilityAssessment("STALE_OR_REPLAYED", [sec_res.reason])
            return PlausibilityAssessment("INVALID_SECURITY", [sec_res.reason])

        if cam is None:
            return PlausibilityAssessment("INSUFFICIENT_EVIDENCE", ["No decoded CAM telemetry."])

        reasons: List[str] = []
        observed_spd: Optional[float] = None

        if cam.speed_mps > 60.0:
            reasons.append(f"Claimed speed {cam.speed_mps:.1f} m/s exceeds plausible road vehicle range.")

        if cam.brake_pedal_engaged and cam.longitudinal_accel_mps2 > 2.5:
            reasons.append(f"Brake pedal engaged while claiming +{cam.longitudinal_accel_mps2:.1f} m/s^2 acceleration.")

        prev = self._last_cam.get(cam.station_id)
        if prev is not None:
            prev_cam, prev_t = prev
            dt = rx_time_s - prev_t
            if dt >= 0.05:
                d_lat = (cam.latitude_deg - prev_cam.latitude_deg) * 111_111.0
                cos_lat = math.cos(math.radians(cam.latitude_deg))
                d_lon = (cam.longitude_deg - prev_cam.longitude_deg) * 111_111.0 * max(0.1, cos_lat)
                dist = math.hypot(d_lat, d_lon)
                # Account for 400m wrap-around in closed-track simulation
                if dist < 250.0:
                    observed_spd = dist / dt
                    if abs(cam.speed_mps - observed_spd) > 8.0:
                        reasons.append(
                            f"Signed false telemetry: claimed speed {cam.speed_mps:.1f} m/s vs position-derived {observed_spd:.1f} m/s."
                        )
                elif dist >= 250.0 and dist < 350.0:
                    reasons.append(f"Sudden position jump ({dist:.1f} m in {dt:.2f} s).")

        self._last_cam[cam.station_id] = (cam, rx_time_s)

        if reasons:
            return PlausibilityAssessment(
                classification="AUTHENTIC_BUT_SUSPICIOUS",
                reasons=reasons,
                observed_speed_mps=observed_spd,
                claimed_speed_mps=cam.speed_mps,
            )

        return PlausibilityAssessment(
            classification="TRUSTED_AND_CONSISTENT",
            reasons=["Telemetry consistent with kinematics and local observations."],
            observed_speed_mps=observed_spd,
            claimed_speed_mps=cam.speed_mps,
        )
