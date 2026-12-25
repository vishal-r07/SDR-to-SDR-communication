"""SQLite persistence for RF configurations, validation reports, and structured logs."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from backend.config import settings


class Database:
    """Thread-safe SQLite wrapper."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or str(settings.db_file)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rf_configs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    config_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS validation_reports (
                    test_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    final_result TEXT NOT NULL,
                    report_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS system_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )

    def save_rf_config(self, config: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO rf_configs (created_at, config_json) VALUES (?, ?)",
                (now, json.dumps(config)),
            )

    def save_validation_report(self, test_id: str, mode: str, final_result: str, report: Dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO validation_reports (test_id, created_at, mode, final_result, report_json) VALUES (?, ?, ?, ?, ?)",
                (test_id, now, mode, final_result, json.dumps(report)),
            )

    def get_validation_report(self, test_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM validation_reports WHERE test_id = ?", (test_id,)
            ).fetchone()
            return json.loads(row["report_json"]) if row else None

    def list_validation_reports(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT test_id, created_at, mode, final_result FROM validation_reports ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_log(self, level: str, category: str, message: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO system_logs (created_at, level, category, message) VALUES (?, ?, ?, ?)",
                (now, level, category, message),
            )

    def get_logs(self, limit: int = 200, level: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if level:
                rows = conn.execute(
                    "SELECT id, created_at, level, category, message FROM system_logs WHERE level = ? ORDER BY id DESC LIMIT ?",
                    (level, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, created_at, level, category, message FROM system_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]
