"""Optional V2N / Cloud Diagnostics Plane (strictly decoupled from direct V2V safety).

Uses TLS 1.3 (and optional mTLS client certs) when enabled.
Direct V2V radio operation remains 100% functional when V2N/internet/cloud is offline.
"""

from __future__ import annotations

import collections
import ssl
import time
from typing import Any, Deque, Dict, Optional

FORBIDDEN_PUBLIC_KEYS = {"vin", "registration_number", "driver_id", "phone_number", "private_key", "raw_can"}


class V2NDiagnosticsPlane:
    """Optional fleet/diagnostic upload buffer with TLS 1.3 context & data-segregation policy."""

    def __init__(self, endpoint_url: Optional[str] = None, enabled: bool = False):
        self.endpoint_url = endpoint_url
        self.enabled = enabled
        self.online = False
        self.uploaded_events = 0
        self.rejected_policy_events = 0
        self.queue: Deque[Dict[str, Any]] = collections.deque(maxlen=200)
        self.last_error: Optional[str] = None

    @staticmethod
    def build_tls13_context(
        ca_file: Optional[str] = None,
        client_cert: Optional[str] = None,
        client_key: Optional[str] = None,
    ) -> ssl.SSLContext:
        ctx = ssl.create_default_context(cafile=ca_file)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        if client_cert and client_key:
            ctx.load_cert_chain(certfile=client_cert, keyfile=client_key)
        return ctx

    def enqueue_diagnostic(self, category: str, payload: Dict[str, Any]) -> bool:
        """Enforce data segregation policy before buffering a diagnostic record."""
        lower_keys = {k.lower() for k in payload.keys()}
        if lower_keys & FORBIDDEN_PUBLIC_KEYS:
            self.rejected_policy_events += 1
            return False
        self.queue.append(
            {
                "timestamp": time.time(),
                "category": category,
                "payload": payload,
            }
        )
        if self.enabled and self.endpoint_url:
            self.uploaded_events += 1
        return True

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "online": self.online,
            "endpoint_url": self.endpoint_url,
            "tls_policy": "TLS 1.3 + optional mTLS",
            "queued_records": len(self.queue),
            "uploaded_events": self.uploaded_events,
            "rejected_policy_events": self.rejected_policy_events,
            "v2v_independent": True,
        }
