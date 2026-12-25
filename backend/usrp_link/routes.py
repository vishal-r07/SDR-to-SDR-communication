"""FastAPI router for the NI USRP-2900 Wireless Link Dashboard."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.usrp_link.service import USRPWirelessLinkService


class UsrpLinkStartRequest(BaseModel):
    role: str = Field(default="both", pattern="^(both|tx|rx)$")
    tx_serial: str = "auto"
    rx_serial: str = "auto"
    freq_mhz: float = Field(default=866.0, ge=70.0, le=6000.0)
    tx_gain: float = Field(default=30.0, ge=0.0, le=75.0)
    rx_gain: float = Field(default=30.0, ge=0.0, le=70.0)
    include_simulated: bool = False


class UsrpLinkConfigRequest(BaseModel):
    freq_mhz: float = Field(default=866.0, ge=70.0, le=6000.0)
    tx_gain: float = Field(default=30.0, ge=0.0, le=75.0)
    rx_gain: float = Field(default=30.0, ge=0.0, le=70.0)


class UsrpLinkSendRequest(BaseModel):
    message: str
    repeats: int = Field(default=3, ge=1, le=10)


def create_usrp_link_router(link_service: USRPWirelessLinkService) -> APIRouter:
    router = APIRouter(prefix="/api/usrp-link", tags=["USRP Wireless Link"])

    @router.get("/state")
    def get_state():
        return link_service.snapshot()

    @router.post("/start")
    def start_link(req: UsrpLinkStartRequest):
        try:
            state = link_service.start(
                role=req.role,
                tx_serial=req.tx_serial,
                rx_serial=req.rx_serial,
                freq_mhz=req.freq_mhz,
                tx_gain=req.tx_gain,
                rx_gain=req.rx_gain,
                include_simulated=req.include_simulated,
            )
            return {"ok": True, "state": state}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/stop")
    def stop_link():
        link_service.stop()
        return {"ok": True, "state": link_service.snapshot()}

    @router.post("/config")
    def update_config(req: UsrpLinkConfigRequest):
        try:
            state = link_service.update_config(req.freq_mhz, req.tx_gain, req.rx_gain)
            return {"ok": True, "state": state}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/send")
    def send_message(req: UsrpLinkSendRequest):
        try:
            entry = link_service.send_message(req.message, repeats=req.repeats)
            return {"ok": True, "entry": entry}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/clear")
    def clear_logs():
        link_service.clear_logs()
        return {"ok": True}

    return router
