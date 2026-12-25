"""FastAPI entry point with lifecycle management, WebSocket telemetry, and safe hardware cleanup."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from backend.api.routes import PlatformState, create_router
from backend.api.ws import TelemetryHub
from backend.usrp_link.routes import create_usrp_link_router
from backend.usrp_link.service import USRPWirelessLinkService
from backend.veilx.engine import VeilXEngine
from backend.veilx.routes import create_veilx_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


def create_app(db_path: Optional[str] = None) -> FastAPI:
    state = PlatformState(db_path=db_path)
    hub = TelemetryHub()
    veilx = VeilXEngine(state.hw)
    veilx.set_ws_callback(lambda snap: hub.publish("veilx", snap))
    usrp_link = USRPWirelessLinkService(state.hw)

    state.tx.set_telemetry_callback(lambda d: hub.publish("tx", d))
    state.rx.set_callbacks(
        telemetry_cb=lambda d: hub.publish("rx", d),
        packet_cb=lambda p: hub.publish("packet", p),
    )
    state.hw.register_disconnect_callback(
        lambda serial: (
            state.tx.stop(),
            state.rx.stop(),
            state.log_event("ERROR", "hardware", f"Unexpected USB disconnection: {serial}"),
            hub.publish("error", {"message": f"SDR {serial} disconnected unexpectedly; streams stopped safely."}),
        )
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.set_loop(asyncio.get_running_loop())
        state.hw.start_usb_monitor(interval_s=3.0)
        state.log_event("INFO", "system", "Dual-SDR Communication Platform backend started.")
        yield
        veilx.pause()
        veilx.stop_sdr_v2v()
        usrp_link.stop()
        state.tx.stop()
        state.rx.stop()
        state.hw.close_all()
        state.log_event("INFO", "system", "Dual-SDR Communication Platform backend shut down safely.")

    app = FastAPI(
        title="Dual-SDR Communication & Validation Platform",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.platform = state
    app.state.hub = hub
    app.state.veilx = veilx
    app.state.usrp_link = usrp_link
    app.include_router(create_router(state, hub))
    app.include_router(create_veilx_router(veilx))
    app.include_router(create_usrp_link_router(usrp_link))

    @app.websocket("/ws/telemetry")
    async def ws_telemetry(websocket: WebSocket):
        await hub.connect(websocket)
        try:
            while True:
                # Keep-alive / client ping listener
                await websocket.receive_text()
        except WebSocketDisconnect:
            hub.disconnect(websocket)
        except Exception:
            hub.disconnect(websocket)

    return app


app = create_app()
