"""FastAPI REST router for VEIL-X Digital Twin, Vehicle Controls, Scenarios, and Security Console."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from backend.veilx.config import ExecutionMode
from backend.veilx.engine import SCENARIO_CATALOG, VeilXEngine


class ModeRequest(BaseModel):
    mode: ExecutionMode


class VehicleControlRequest(BaseModel):
    vehicle: str  # "a" | "b"
    target_speed_mps: Optional[float] = None
    steering_deg: Optional[float] = None
    emergency_brake: Optional[bool] = None
    left_indicator: Optional[bool] = None
    right_indicator: Optional[bool] = None


class ScenarioRequest(BaseModel):
    scenario_id: str


class AttackRequest(BaseModel):
    attack_type: str


class VeilXSdrStartRequest(BaseModel):
    freq_mhz: float = 5890.0
    tx_gain: float = 30.0
    rx_gain: float = 30.0
    include_simulated: bool = False
    prefer_simulated: bool = False


class VeilXSdrConfigRequest(BaseModel):
    freq_mhz: float = 5890.0
    tx_gain: float = 30.0
    rx_gain: float = 30.0


class VeilXSdrChatRequest(BaseModel):
    message: str
    sender: str = "Vehicle-A"
    repeats: int = 3


class RFGateArmRequest(BaseModel):
    radio_serial: str
    freq_mhz: float = 866.0
    tx_gain_db: float = 30.0
    test_mode: str = "CABLED_ATTENUATED"
    attenuation_db: float = 30.0
    authorised_confirmed: bool = False


class PrivateDiagSendRequest(BaseModel):
    plaintext: str


def create_veilx_router(engine: VeilXEngine) -> APIRouter:
    router = APIRouter(prefix="/api/veilx", tags=["VEIL-X"])

    @router.get("/state")
    def get_state():
        return engine.snapshot()

    @router.get("/scenarios")
    def get_scenarios():
        return {"scenarios": SCENARIO_CATALOG}

    @router.post("/mode")
    def set_mode(req: ModeRequest):
        try:
            return engine.pc5.set_mode(req.mode)
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/sim/start")
    def start_sim():
        engine.start()
        return {"running": True}

    @router.post("/sim/pause")
    def pause_sim():
        engine.pause()
        return {"running": False}

    @router.post("/sim/reset")
    def reset_sim():
        engine.reset()
        return engine.snapshot()

    @router.post("/scenario")
    def load_scenario(req: ScenarioRequest):
        return engine.apply_scenario(req.scenario_id)

    @router.post("/vehicle/control")
    def control_vehicle(req: VehicleControlRequest):
        sim = engine.sim_a if req.vehicle.lower() == "a" else engine.sim_b
        st = sim.state
        if req.target_speed_mps is not None:
            st.target_speed_mps = max(0.0, min(45.0, req.target_speed_mps))
        if req.steering_deg is not None:
            st.steering_deg = max(-35.0, min(35.0, req.steering_deg))
        if req.emergency_brake is not None:
            st.emergency_brake = req.emergency_brake
        if req.left_indicator is not None:
            st.left_indicator = req.left_indicator
        if req.right_indicator is not None:
            st.right_indicator = req.right_indicator
        return st.to_dict()

    @router.post("/security/attack")
    def run_attack(req: AttackRequest):
        try:
            return engine.run_attack_test(req.attack_type)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/sdr/start")
    def start_sdr(req: VeilXSdrStartRequest):
        try:
            return engine.start_sdr_v2v(
                freq_mhz=req.freq_mhz,
                tx_gain=req.tx_gain,
                rx_gain=req.rx_gain,
                include_simulated=req.include_simulated,
                prefer_simulated=req.prefer_simulated,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/sdr/stop")
    def stop_sdr():
        return engine.stop_sdr_v2v()

    @router.post("/sdr/config")
    def config_sdr(req: VeilXSdrConfigRequest):
        try:
            return engine.update_sdr_config(req.freq_mhz, req.tx_gain, req.rx_gain)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/sdr/chat")
    def send_sdr_chat(req: VeilXSdrChatRequest):
        try:
            entry = engine.send_v2v_chat(req.message, sender=req.sender, repeats=req.repeats)
            return {"ok": True, "entry": entry}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/sdr/clear-chat")
    def clear_sdr_chat():
        engine.clear_v2v_chat()
        return {"ok": True}

    @router.post("/rf-gate/arm")
    def arm_rf_gate(req: RFGateArmRequest):
        ok, msg = engine.rf_gate.arm(
            radio_serial=req.radio_serial,
            freq_hz=req.freq_mhz * 1e6,
            tx_gain_db=req.tx_gain_db,
            test_mode=req.test_mode,
            attenuation_db=req.attenuation_db,
            authorised_confirmed=req.authorised_confirmed,
        )
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"ok": True, "message": msg, "rf_gate": engine.rf_gate.to_dict()}

    @router.post("/rf-gate/disarm")
    def disarm_rf_gate():
        engine.rf_gate.disarm()
        return {"ok": True, "rf_gate": engine.rf_gate.to_dict()}

    @router.post("/private/handshake")
    def private_handshake():
        res = engine.establish_private_session()
        return {"ok": True, "session_id": res["session_id"], "state": res["state"], "cipher_suite": res["cipher_suite"]}

    @router.post("/private/send")
    def private_send(req: PrivateDiagSendRequest):
        try:
            entry = engine.send_private_diagnostic(req.plaintext)
            return {"ok": True, "entry": entry}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.get("/v2n/status")
    def v2n_status():
        return engine.v2n.status()

    @router.get("/report/export")
    def export_report(fmt: str = Query(default="json")):
        content = engine.export_report(fmt=fmt)
        media = "text/csv" if fmt.lower() == "csv" else "application/json"
        return Response(content=content, media_type=media)

    return router
