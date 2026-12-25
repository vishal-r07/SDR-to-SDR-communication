"""Backend configuration and RF safety constants."""

from __future__ import annotations

import os
from pathlib import Path
from pydantic import BaseModel


class Settings(BaseModel):
    host: str = os.getenv("SDR_HOST", "127.0.0.1")
    port: int = int(os.getenv("SDR_PORT", "8000"))
    db_path: str = os.getenv("SDR_DB_PATH", "backend/data/sdr_platform.db")
    max_upload_bytes: int = int(os.getenv("SDR_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
    default_center_freq_hz: float = float(os.getenv("SDR_DEFAULT_CENTER_FREQ_HZ", "915000000"))
    default_sample_rate_hz: float = float(os.getenv("SDR_DEFAULT_SAMPLE_RATE_HZ", "1000000"))
    uhd_bin_dir: str = os.getenv("SDR_UHD_BIN_DIR", r"C:\Program Files\UHD\bin")
    allow_mock_devices: bool = os.getenv("SDR_ALLOW_MOCK_DEVICES", "false").lower() == "true"

    @property
    def db_file(self) -> Path:
        p = Path(self.db_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
