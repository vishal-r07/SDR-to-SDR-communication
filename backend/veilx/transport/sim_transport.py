"""In-memory SimulationTransport implementing RadioTransport with bounded queue."""

from __future__ import annotations

import collections
import threading
import time
from typing import Any, Deque, Dict, List

from backend.veilx.config import ExecutionMode
from backend.veilx.transport.base import RadioTransport, ReceivedTransportFrame
from backend.veilx.transport.raw_frame import VEILXRawFrame, decode_veilx_raw_frame, encode_veilx_raw_frame


class SimulationTransport(RadioTransport):
    """Loopback in-memory transport for SIMULATION_ONLY mode."""

    mode = ExecutionMode.SIMULATION_ONLY

    def __init__(self, maxlen: int = 128):
        self._lock = threading.Lock()
        self._seq = 1
        self._rx_queue: Deque[ReceivedTransportFrame] = collections.deque(maxlen=maxlen)
        self.tx_count = 0
        self.rx_count = 0

    def send_frame(self, payload: bytes, msg_type: int = 1, repeats: int = 1) -> int:
        with self._lock:
            seq = self._seq
            self._seq = (self._seq % 65535) + 1
            now_ms = int(time.time() * 1000)
            raw = encode_veilx_raw_frame(VEILXRawFrame(msg_type=msg_type, seq_id=seq, payload=payload, tx_timestamp_ms=now_ms))
            dec = decode_veilx_raw_frame(raw)
            self.tx_count += 1
            if dec is not None:
                self.rx_count += 1
                self._rx_queue.append(
                    ReceivedTransportFrame(
                        payload=dec.payload,
                        provenance="SIMULATED",
                        radio_mode=self.mode,
                        radio_mode_label=self.mode_label,
                        device_serial="SIMULATED-BUS",
                        tx_timestamp_ms=dec.tx_timestamp_ms,
                        rx_timestamp_ms=int(time.time() * 1000),
                        crc_ok=True,
                        extra={"msg_type": dec.msg_type, "seq_id": dec.seq_id},
                    )
                )
            return seq

    def poll_received(self, max_items: int = 16) -> List[ReceivedTransportFrame]:
        out: List[ReceivedTransportFrame] = []
        with self._lock:
            while self._rx_queue and len(out) < max_items:
                out.append(self._rx_queue.popleft())
        return out

    def get_metrics(self) -> Dict[str, Any]:
        return {
            "mode": self.mode.value,
            "mode_label": self.mode_label,
            "provenance": "SIMULATED",
            "tx_frames": self.tx_count,
            "rx_frames": self.rx_count,
        }

    def close(self) -> None:
        with self._lock:
            self._rx_queue.clear()
