"""WebSocket connection manager for real-time hardware, TX/RX telemetry, packets, and validation."""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Dict, Set
from fastapi import WebSocket


class TelemetryHub:
    """Thread-safe WebSocket broadcaster."""

    def __init__(self):
        self._clients: Set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        with self._lock:
            self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        with self._lock:
            self._clients.discard(ws)

    async def _broadcast_async(self, payload: str) -> None:
        with self._lock:
            targets = list(self._clients)
        dead = []
        for ws in targets:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        if dead:
            with self._lock:
                for ws in dead:
                    self._clients.discard(ws)

    def publish(self, event_type: str, data: Dict[str, Any]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        msg = json.dumps({"type": event_type, "data": data})
        try:
            asyncio.run_coroutine_threadsafe(self._broadcast_async(msg), self._loop)
        except Exception:
            pass
