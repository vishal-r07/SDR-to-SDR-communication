"""Pydantic request and response models for the Dual-SDR REST API."""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


class DeviceConnectRequest(BaseModel):
    serial: str
    role: Optional[str] = Field(default=None, pattern="^(tx|rx|both)$")


class DeviceDisconnectRequest(BaseModel):
    serial: str


class SafetyConfirmRequest(BaseModel):
    cabled_attenuated_confirmed: bool
    attenuation_db: float = Field(ge=0.0, le=120.0)
    tx_max_power_dbm: float = 10.0
    rx_max_input_dbm: float = -15.0
    authorized_frequency_confirmed: bool


class ConfigureRequest(BaseModel):
    center_freq_hz: float = Field(gt=0)
    sample_rate_hz: float = Field(gt=0)
    bandwidth_hz: float = Field(gt=0)
    tx_gain_db: float = 30.0
    rx_gain_db: float = 30.0
    modulation: str = "GFSK"
    samples_per_symbol: int = Field(default=8, ge=2, le=64)
    bt: float = Field(default=0.5, gt=0.1, le=2.0)
    rolloff: float = Field(default=0.35, ge=0.05, le=1.0)
    packet_size: int = Field(default=512, ge=16, le=1024)
    inter_packet_ms: float = Field(default=20.0, ge=0.0, le=5000.0)
    use_fec: bool = False
    rx_antenna: str = "TX/RX"


class ArmRequest(BaseModel):
    armed: bool


class TransmitTextRequest(BaseModel):
    text: str
    use_fec: Optional[bool] = None
    inter_packet_ms: Optional[float] = None


class TransmitBinaryRequest(BaseModel):
    mode: str = Field(pattern="^(hex|base64|byte_array|bytes)$")
    data: str
    use_fec: Optional[bool] = None
    inter_packet_ms: Optional[float] = None


class ValidationRunRequest(BaseModel):
    stress_packets: int = Field(default=20, ge=1, le=500)
    stress_payload_bytes: int = Field(default=256, ge=16, le=1024)
