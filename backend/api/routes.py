"""FastAPI REST & WebSocket router for the Dual-SDR Communication Platform."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response

from backend.config import settings
from backend.database.db import Database
from backend.diagnostics.system import LogBuffer, get_host_diagnostics
from backend.hardware.base import RadioConfig
from backend.hardware.manager import HardwareManager
from backend.models import (
    ArmRequest,
    ConfigureRequest,
    DeviceConnectRequest,
    DeviceDisconnectRequest,
    SafetyConfirmRequest,
    TransmitBinaryRequest,
    TransmitTextRequest,
    ValidationRunRequest,
)
from backend.modem import SUPPORTED_MODULATIONS
from backend.modem.base import ModemConfig
from backend.receiver.service import ReceiverService
from backend.transmitter.service import TransmitterService
from backend.validation.engine import ValidationEngine
from backend.validation.report import (
    export_report_csv,
    export_report_html,
    export_report_json,
    export_report_pdf,
)


class PlatformState:
    """Shared backend application state container."""

    def __init__(self, db_path: Optional[str] = None):
        self.db = Database(db_path=db_path)
        self.logs = LogBuffer()
        self.hw = HardwareManager()
        self.tx = TransmitterService(self.hw)
        self.rx = ReceiverService(self.hw)
        self.validator = ValidationEngine(self.hw)

        self.active_config = ConfigureRequest(
            center_freq_hz=settings.default_center_freq_hz,
            sample_rate_hz=settings.default_sample_rate_hz,
            bandwidth_hz=settings.default_sample_rate_hz,
            tx_gain_db=30.0,
            rx_gain_db=30.0,
            modulation="GFSK",
            samples_per_symbol=8,
        )

    def current_modem_config(self) -> ModemConfig:
        return ModemConfig(
            modulation=self.active_config.modulation,
            samples_per_symbol=self.active_config.samples_per_symbol,
            sample_rate_hz=self.active_config.sample_rate_hz,
            bt=self.active_config.bt,
            rolloff=self.active_config.rolloff,
        )

    def log_event(self, level: str, category: str, message: str) -> None:
        self.logs.log(level, category, message)
        self.db.add_log(level, category, message)


def create_router(state: PlatformState, hub) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/health")
    def health():
        return {
            "status": "ok",
            "supported_modulations": SUPPORTED_MODULATIONS,
            "hardware": state.hw.status_snapshot(),
            "tx": state.tx.telemetry.to_dict(),
            "rx": state.rx.telemetry.to_dict(),
            "active_config": state.active_config.model_dump(),
        }

    @router.get("/diagnostics")
    def diagnostics():
        return {
            "host": get_host_diagnostics(),
            "drivers": state.hw.get_driver_diagnostics(),
            "hardware": state.hw.status_snapshot(),
        }

    @router.get("/devices")
    def list_devices(include_simulated: bool = Query(default=False)):
        devices = state.hw.discover_devices(include_simulated=include_simulated)
        state.log_event("INFO", "hardware", f"Discovered {len(devices)} SDR device(s) (include_simulated={include_simulated}).")
        return {
            "devices": [d.to_dict() for d in devices],
            "snapshot": state.hw.status_snapshot(),
        }

    @router.get("/devices/{serial}/capabilities")
    def device_capabilities(serial: str):
        try:
            caps = state.hw.get_capabilities(serial)
            return {"serial": serial, "capabilities": caps.to_dict()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/devices/connect")
    def connect_device(req: DeviceConnectRequest):
        try:
            info, caps = state.hw.connect(req.serial, role=req.role)
            state.log_event("INFO", "hardware", f"Connected SDR {req.serial} ({info.model}) role={req.role}.")
            hub.publish("hardware", state.hw.status_snapshot())
            return {"device": info.to_dict(), "capabilities": caps.to_dict(), "snapshot": state.hw.status_snapshot()}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except (ValueError, RuntimeError) as exc:
            state.log_event("ERROR", "hardware", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/devices/disconnect")
    def disconnect_device(req: DeviceDisconnectRequest):
        state.hw.disconnect(req.serial)
        state.log_event("INFO", "hardware", f"Disconnected SDR {req.serial}.")
        hub.publish("hardware", state.hw.status_snapshot())
        return {"disconnected": req.serial, "snapshot": state.hw.status_snapshot()}

    @router.post("/safety/confirm")
    def confirm_safety(req: SafetyConfirmRequest):
        state.hw.safety.cabled_attenuated_confirmed = req.cabled_attenuated_confirmed
        state.hw.safety.attenuation_db = req.attenuation_db
        state.hw.safety.tx_max_power_dbm = req.tx_max_power_dbm
        state.hw.safety.rx_max_input_dbm = req.rx_max_input_dbm
        state.hw.safety.authorized_frequency_confirmed = req.authorized_frequency_confirmed
        ok, msg = state.hw.safety.is_rf_path_safe()
        if not ok:
            state.hw.safety.armed = False
        state.log_event("INFO" if ok else "WARNING", "safety", msg)
        hub.publish("hardware", state.hw.status_snapshot())
        return {"rf_path_safe": ok, "message": msg, "snapshot": state.hw.status_snapshot()}

    @router.post("/configure")
    def configure_radios(req: ConfigureRequest):
        if req.modulation.upper() not in SUPPORTED_MODULATIONS:
            raise HTTPException(status_code=400, detail=f"Unsupported modulation: {req.modulation}")
        state.active_config = req
        state.db.save_rf_config(req.model_dump())

        tx_cfg = RadioConfig(
            center_freq_hz=req.center_freq_hz,
            sample_rate_hz=req.sample_rate_hz,
            bandwidth_hz=req.bandwidth_hz,
            gain_db=req.tx_gain_db,
        )
        rx_cfg = RadioConfig(
            center_freq_hz=req.center_freq_hz,
            sample_rate_hz=req.sample_rate_hz,
            bandwidth_hz=req.bandwidth_hz,
            gain_db=req.rx_gain_db,
            antenna=req.rx_antenna,
        )
        try:
            hw_res = state.hw.configure_pair(tx_cfg, rx_cfg)
            state.log_event("INFO", "rf", f"Configured TX/RX @ {req.center_freq_hz/1e6:.3f} MHz, {req.sample_rate_hz/1e6:.3f} MSps, {req.modulation}.")
            hub.publish("hardware", state.hw.status_snapshot())
            return {"status": "configured", "hardware_result": hw_res, "config": req.model_dump()}
        except (ValueError, RuntimeError) as exc:
            state.log_event("WARNING", "rf", f"Configuration validation/apply issue: {exc}")
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmitter/arm")
    def arm_transmitter(req: ArmRequest):
        try:
            res = state.tx.arm(req.armed)
            state.log_event("INFO", "tx", f"Transmitter armed={req.armed}")
            hub.publish("hardware", state.hw.status_snapshot())
            return res
        except RuntimeError as exc:
            state.log_event("ERROR", "tx", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmitter/start")
    def start_transmitter():
        try:
            res = state.tx.arm(True)
            return res
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmitter/stop")
    def stop_transmitter():
        state.tx.stop()
        state.log_event("INFO", "tx", "Transmitter stopped.")
        return {"status": "stopped"}

    @router.post("/receiver/start")
    def start_receiver():
        try:
            state.rx.start(state.current_modem_config())
            state.log_event("INFO", "rx", "Receiver stream started.")
            return {"status": "receiving"}
        except RuntimeError as exc:
            state.log_event("ERROR", "rx", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/receiver/stop")
    def stop_receiver():
        state.rx.stop()
        state.log_event("INFO", "rx", "Receiver stream stopped.")
        return {"status": "stopped"}

    @router.post("/receiver/reset")
    def reset_receiver():
        state.rx.reset_session()
        return {"status": "reset"}

    @router.post("/transmit/text")
    def transmit_text(req: TransmitTextRequest):
        try:
            res = state.tx.transmit_text(
                req.text,
                state.current_modem_config(),
                use_fec=req.use_fec if req.use_fec is not None else state.active_config.use_fec,
                inter_packet_ms=req.inter_packet_ms if req.inter_packet_ms is not None else state.active_config.inter_packet_ms,
            )
            state.log_event("INFO", "tx", f"TX text started ({res['bytes']} B, {res['packets']} packets).")
            return res
        except (ValueError, RuntimeError) as exc:
            state.log_event("ERROR", "tx", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmit/binary")
    def transmit_binary(req: TransmitBinaryRequest):
        try:
            res = state.tx.transmit_binary(
                req.mode,
                req.data,
                state.current_modem_config(),
                use_fec=req.use_fec if req.use_fec is not None else state.active_config.use_fec,
                inter_packet_ms=req.inter_packet_ms if req.inter_packet_ms is not None else state.active_config.inter_packet_ms,
            )
            state.log_event("INFO", "tx", f"TX binary ({req.mode}) started ({res['bytes']} B).")
            return res
        except (ValueError, RuntimeError) as exc:
            state.log_event("ERROR", "tx", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmit/file")
    async def transmit_file(file: UploadFile = File(...), use_fec: bool = Form(default=False)):
        raw = await file.read()
        if len(raw) > settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail=f"File exceeds max upload limit ({settings.max_upload_bytes} bytes).")
        try:
            res = state.tx.transmit_file(
                file.filename or "upload.bin",
                raw,
                state.current_modem_config(),
                use_fec=use_fec,
                inter_packet_ms=state.active_config.inter_packet_ms,
            )
            state.log_event("INFO", "tx", f"TX file '{file.filename}' ({len(raw)} B, {res['packets']} chunks).")
            return res
        except (ValueError, RuntimeError) as exc:
            state.log_event("ERROR", "tx", str(exc))
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/transmit/iq")
    async def transmit_iq(file: UploadFile = File(...), sample_rate_hz: float = Form(...)):
        raw = await file.read()
        if len(raw) > settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="IQ file exceeds max upload limit.")
        try:
            res = state.tx.transmit_iq_file(raw, sample_rate_hz)
            state.log_event("INFO", "tx", f"TX raw IQ '{file.filename}' ({res['samples_sent']} samples @ {sample_rate_hz} Hz).")
            return res
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.get("/receiver/packets")
    def get_received_packets():
        return state.rx.get_packets_and_reconstruction()

    @router.post("/validation/run")
    def run_validation(req: ValidationRunRequest):
        tx_cfg = RadioConfig(
            center_freq_hz=state.active_config.center_freq_hz,
            sample_rate_hz=state.active_config.sample_rate_hz,
            bandwidth_hz=state.active_config.bandwidth_hz,
            gain_db=state.active_config.tx_gain_db,
        )
        rx_cfg = RadioConfig(
            center_freq_hz=state.active_config.center_freq_hz,
            sample_rate_hz=state.active_config.sample_rate_hz,
            bandwidth_hz=state.active_config.bandwidth_hz,
            gain_db=state.active_config.rx_gain_db,
        )
        report = state.validator.run_complete_validation(
            modem_cfg=state.current_modem_config(),
            tx_radio_cfg=tx_cfg,
            rx_radio_cfg=rx_cfg,
            stress_packets=req.stress_packets,
            stress_payload_bytes=req.stress_payload_bytes,
            progress_cb=lambda p: hub.publish("validation", p),
        )
        state.db.save_validation_report(report["test_id"], "complete", report["final_result"], report)
        state.log_event("INFO", "validation", f"Validation {report['test_id']} finished: {report['final_result']}.")
        return report

    @router.get("/validation")
    def list_validations():
        return {"reports": state.db.list_validation_reports()}

    @router.get("/validation/{test_id}")
    def get_validation(test_id: str):
        rep = state.db.get_validation_report(test_id)
        if rep is None:
            raise HTTPException(status_code=404, detail=f"Validation report '{test_id}' not found.")
        return rep

    @router.get("/validation/{test_id}/export/{fmt}")
    def export_validation(test_id: str, fmt: str):
        rep = state.db.get_validation_report(test_id)
        if rep is None:
            raise HTTPException(status_code=404, detail=f"Validation report '{test_id}' not found.")
        f = fmt.lower()
        if f == "json":
            return Response(content=export_report_json(rep), media_type="application/json", headers={"Content-Disposition": f"attachment; filename={test_id}.json"})
        if f == "csv":
            return Response(content=export_report_csv(rep), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={test_id}.csv"})
        if f == "html":
            return Response(content=export_report_html(rep), media_type="text/html", headers={"Content-Disposition": f"attachment; filename={test_id}.html"})
        if f == "pdf":
            try:
                pdf_bytes = export_report_pdf(rep)
                return Response(content=pdf_bytes, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={test_id}.pdf"})
            except RuntimeError as exc:
                raise HTTPException(status_code=501, detail=str(exc))
        raise HTTPException(status_code=400, detail="Unsupported format. Use json, csv, html, or pdf.")

    @router.get("/logs")
    def get_logs(limit: int = Query(default=200, ge=1, le=1000), level: Optional[str] = None):
        return {
            "recent": state.logs.recent(limit=limit),
            "persisted": state.db.get_logs(limit=limit, level=level),
        }

    return router
