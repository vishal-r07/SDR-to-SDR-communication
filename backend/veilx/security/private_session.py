"""Authenticated Ephemeral ECDH (P-256) + HKDF-SHA-256 + AES-256-GCM Private V2V Session.

Security properties:
  - Separate ephemeral ECDH P-256 key pairs (never reuses ECDSA signing private keys).
  - Handshake messages authenticated with ECDSA P-256 signatures via LabPKI.
  - Transcript-bound HKDF-SHA-256 derives (session_key, confirm_key, nonce_salt).
  - Explicit key confirmation before accepting encrypted private payloads.
  - Strict 96-bit monotonic nonce (4B salt + 8B counter) -> never reused under same key.
  - Replay protection (strictly increasing seq_counter) and bounded session table.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from backend.veilx.security.pki import ITS_AID_ECDH_HANDSHAKE, LabPKI, StationCredential

SESSION_PROTO_VER = 1
CIPHER_SUITE = "ECDH-P256-HKDF-SHA256-AES256GCM"
MAX_SESSIONS = 32
_PRIV_HDR = struct.Struct(">B16sBQ")  # ver(1B) | session_id(16B) | msg_type(1B) | seq_counter(8B)


@dataclass
class PrivateSessionState:
    session_id: bytes
    peer_name: str
    peer_id8_hex: str
    state: str  # INIT_SENT | CONFIRM_PENDING | ESTABLISHED | EXPIRED
    created_monotonic: float
    expires_at_monotonic: float
    session_key: Optional[bytes] = None
    confirm_key: Optional[bytes] = None
    nonce_salt: bytes = b"\x00\x00\x00\x00"
    tx_seq: int = 0
    last_rx_seq: int = -1
    eph_private: Optional[ec.EllipticCurvePrivateKey] = None
    init_nonce: bytes = b""
    init_pub_bytes: bytes = b""
    transcript_hash: bytes = b""

    def is_expired(self) -> bool:
        return time.monotonic() > self.expires_at_monotonic


class PrivateSessionManager:
    """Manages authenticated ECDH handshakes and AES-256-GCM encrypted V2V payloads."""

    def __init__(self, pki: LabPKI, local_cred: StationCredential, session_ttl_s: float = 300.0):
        self.pki = pki
        self.local_cred = local_cred
        self.session_ttl_s = session_ttl_s
        self.sessions: Dict[bytes, PrivateSessionState] = {}
        self.rejected_events: int = 0

    def _evict_if_full(self) -> None:
        now = time.monotonic()
        expired = [sid for sid, s in self.sessions.items() if now > s.expires_at_monotonic]
        for sid in expired:
            self.sessions.pop(sid, None)
        while len(self.sessions) >= MAX_SESSIONS:
            oldest = min(self.sessions.items(), key=lambda kv: kv[1].created_monotonic)[0]
            self.sessions.pop(oldest, None)

    @staticmethod
    def _derive_keys(
        shared_secret: bytes,
        session_id: bytes,
        init_nonce: bytes,
        resp_nonce: bytes,
        init_pub: bytes,
        resp_pub: bytes,
    ) -> Tuple[bytes, bytes, bytes, bytes]:
        transcript = (
            f"{SESSION_PROTO_VER}|{CIPHER_SUITE}|".encode("ascii")
            + session_id
            + init_nonce
            + resp_nonce
            + init_pub
            + resp_pub
        )
        t_hash = hashlib.sha256(transcript).digest()
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32 + 32 + 4,
            salt=t_hash,
            info=b"VEILX_ECDH_SESSION_V1",
        )
        okm = hkdf.derive(shared_secret)
        return okm[:32], okm[32:64], okm[64:68], t_hash

    def initiate_handshake(self) -> bytes:
        """Step 1 (Vehicle A): Create ephemeral ECDH keypair + nonce, sign initiation."""
        self._evict_if_full()
        sid = os.urandom(16)
        nonce_a = os.urandom(16)
        eph_a = ec.generate_private_key(ec.SECP256R1())
        pub_a = eph_a.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

        body = json.dumps(
            {
                "step": "INIT",
                "ver": SESSION_PROTO_VER,
                "suite": CIPHER_SUITE,
                "sid": sid.hex(),
                "nonce": nonce_a.hex(),
                "pub": pub_a.hex(),
            },
            separators=(",", ":"),
        ).encode("utf-8")

        now_m = time.monotonic()
        self.sessions[sid] = PrivateSessionState(
            session_id=sid,
            peer_name="PENDING",
            peer_id8_hex="",
            state="INIT_SENT",
            created_monotonic=now_m,
            expires_at_monotonic=now_m + self.session_ttl_s,
            eph_private=eph_a,
            init_nonce=nonce_a,
            init_pub_bytes=pub_a,
        )
        return self.pki.sign_message(self.local_cred, ITS_AID_ECDH_HANDSHAKE, body)

    def respond_handshake(self, signed_init: bytes) -> bytes:
        """Step 2 (Vehicle B): Verify init signature, validate ECDH key, derive keys, sign response."""
        self._evict_if_full()
        ver_res = self.pki.verify_message(signed_init, max_age_s=5.0)
        if not ver_res.valid:
            self.rejected_events += 1
            raise ValueError(f"Handshake INIT rejected: {ver_res.status_code} ({ver_res.reason})")

        obj = json.loads(ver_res.payload.decode("utf-8"))
        if obj.get("step") != "INIT" or obj.get("ver") != SESSION_PROTO_VER or obj.get("suite") != CIPHER_SUITE:
            self.rejected_events += 1
            raise ValueError("Handshake downgrade or protocol mismatch rejected.")

        sid = bytes.fromhex(obj["sid"])
        if sid in self.sessions:
            self.rejected_events += 1
            raise ValueError("Duplicate session ID rejected.")

        nonce_a = bytes.fromhex(obj["nonce"])
        pub_a_bytes = bytes.fromhex(obj["pub"])
        if len(sid) != 16 or len(nonce_a) != 16:
            raise ValueError("Invalid handshake ID or nonce length.")

        try:
            pub_a_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_a_bytes)
        except Exception as exc:
            self.rejected_events += 1
            raise ValueError(f"Malformed initiator ECDH public key: {exc}") from exc

        nonce_b = os.urandom(16)
        eph_b = ec.generate_private_key(ec.SECP256R1())
        pub_b_bytes = eph_b.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )

        shared = eph_b.exchange(ec.ECDH(), pub_a_key)
        s_key, c_key, salt, t_hash = self._derive_keys(shared, sid, nonce_a, nonce_b, pub_a_bytes, pub_b_bytes)
        mac_b = hmac.new(c_key, b"RESP_CONFIRM|" + t_hash, hashlib.sha256).digest()

        now_m = time.monotonic()
        self.sessions[sid] = PrivateSessionState(
            session_id=sid,
            peer_name=ver_res.signer_name or "PEER",
            peer_id8_hex=ver_res.signer_id8_hex,
            state="CONFIRM_PENDING",
            created_monotonic=now_m,
            expires_at_monotonic=now_m + self.session_ttl_s,
            session_key=s_key,
            confirm_key=c_key,
            nonce_salt=salt,
            transcript_hash=t_hash,
        )

        resp_body = json.dumps(
            {
                "step": "RESP",
                "ver": SESSION_PROTO_VER,
                "suite": CIPHER_SUITE,
                "sid": sid.hex(),
                "nonce": nonce_b.hex(),
                "pub": pub_b_bytes.hex(),
                "mac": mac_b.hex(),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        return self.pki.sign_message(self.local_cred, ITS_AID_ECDH_HANDSHAKE, resp_body)

    def complete_handshake(self, signed_resp: bytes) -> Tuple[bytes, bytes]:
        """Step 3 (Vehicle A): Verify RESP, derive keys, verify responder MAC, return (session_id, signed_confirm)."""
        ver_res = self.pki.verify_message(signed_resp, max_age_s=5.0)
        if not ver_res.valid:
            self.rejected_events += 1
            raise ValueError(f"Handshake RESP rejected: {ver_res.status_code} ({ver_res.reason})")

        obj = json.loads(ver_res.payload.decode("utf-8"))
        if obj.get("step") != "RESP" or obj.get("ver") != SESSION_PROTO_VER or obj.get("suite") != CIPHER_SUITE:
            self.rejected_events += 1
            raise ValueError("Handshake RESP downgrade or mismatch rejected.")

        sid = bytes.fromhex(obj["sid"])
        sess = self.sessions.get(sid)
        if sess is None or sess.state != "INIT_SENT" or sess.eph_private is None or sess.is_expired():
            self.rejected_events += 1
            raise ValueError("Unknown or expired session in RESP.")

        nonce_b = bytes.fromhex(obj["nonce"])
        pub_b_bytes = bytes.fromhex(obj["pub"])
        rx_mac_b = bytes.fromhex(obj["mac"])

        try:
            pub_b_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_b_bytes)
        except Exception as exc:
            self.rejected_events += 1
            raise ValueError(f"Malformed responder ECDH public key: {exc}") from exc

        shared = sess.eph_private.exchange(ec.ECDH(), pub_b_key)
        s_key, c_key, salt, t_hash = self._derive_keys(
            shared, sid, sess.init_nonce, nonce_b, sess.init_pub_bytes, pub_b_bytes
        )
        exp_mac_b = hmac.new(c_key, b"RESP_CONFIRM|" + t_hash, hashlib.sha256).digest()
        if not hmac.compare_digest(rx_mac_b, exp_mac_b):
            self.rejected_events += 1
            raise ValueError("Responder key confirmation MAC failed.")

        sess.eph_private = None  # Erase ephemeral private key after derivation
        sess.session_key = s_key
        sess.confirm_key = c_key
        sess.nonce_salt = salt
        sess.transcript_hash = t_hash
        sess.peer_name = ver_res.signer_name or "PEER"
        sess.peer_id8_hex = ver_res.signer_id8_hex
        sess.state = "ESTABLISHED"

        mac_a = hmac.new(c_key, b"INIT_CONFIRM|" + t_hash, hashlib.sha256).digest()
        conf_body = json.dumps(
            {"step": "CONFIRM", "ver": SESSION_PROTO_VER, "sid": sid.hex(), "mac": mac_a.hex()},
            separators=(",", ":"),
        ).encode("utf-8")
        return sid, self.pki.sign_message(self.local_cred, ITS_AID_ECDH_HANDSHAKE, conf_body)

    def verify_key_confirm(self, signed_confirm: bytes) -> bytes:
        """Step 4 (Vehicle B): Verify initiator KeyConfirm and mark session ESTABLISHED."""
        ver_res = self.pki.verify_message(signed_confirm, max_age_s=5.0)
        if not ver_res.valid:
            self.rejected_events += 1
            raise ValueError(f"KeyConfirm rejected: {ver_res.status_code}")

        obj = json.loads(ver_res.payload.decode("utf-8"))
        if obj.get("step") != "CONFIRM":
            raise ValueError("Invalid KeyConfirm step.")

        sid = bytes.fromhex(obj["sid"])
        sess = self.sessions.get(sid)
        if sess is None or sess.state != "CONFIRM_PENDING" or sess.confirm_key is None or sess.is_expired():
            self.rejected_events += 1
            raise ValueError("Unknown or expired session for KeyConfirm.")

        exp_mac_a = hmac.new(sess.confirm_key, b"INIT_CONFIRM|" + sess.transcript_hash, hashlib.sha256).digest()
        if not hmac.compare_digest(bytes.fromhex(obj["mac"]), exp_mac_a):
            self.rejected_events += 1
            raise ValueError("Initiator KeyConfirm MAC failed.")

        sess.state = "ESTABLISHED"
        return sid

    def encrypt_private(self, session_id: bytes, plaintext: bytes, msg_type: int = 1) -> bytes:
        sess = self.sessions.get(session_id)
        if sess is None or sess.state != "ESTABLISHED" or sess.session_key is None:
            raise ValueError("Private session is not established.")
        if sess.is_expired():
            sess.state = "EXPIRED"
            raise ValueError("Private session expired.")

        sess.tx_seq += 1
        hdr = _PRIV_HDR.pack(SESSION_PROTO_VER, session_id, msg_type & 0xFF, sess.tx_seq)
        nonce = sess.nonce_salt + struct.pack(">Q", sess.tx_seq)  # 4B salt + 8B monotonic counter = 96 bits
        ct_and_tag = AESGCM(sess.session_key).encrypt(nonce, plaintext, hdr)
        return hdr + nonce + ct_and_tag

    def decrypt_private(self, packet_bytes: bytes) -> Tuple[bytes, int, int, bytes]:
        """Decrypt & authenticate AES-256-GCM packet -> (session_id, msg_type, seq, plaintext)."""
        if len(packet_bytes) < _PRIV_HDR.size + 12 + 16:
            raise ValueError("Encrypted packet too short.")
        hdr = packet_bytes[: _PRIV_HDR.size]
        ver, sid, msg_type, seq = _PRIV_HDR.unpack(hdr)
        if ver != SESSION_PROTO_VER:
            raise ValueError(f"Unsupported private packet version {ver}.")

        sess = self.sessions.get(sid)
        if sess is None or sess.state != "ESTABLISHED" or sess.session_key is None:
            self.rejected_events += 1
            raise ValueError("Unknown or unestablished session ID.")
        if sess.is_expired():
            sess.state = "EXPIRED"
            self.rejected_events += 1
            raise ValueError("Private session expired.")
        if seq <= sess.last_rx_seq:
            self.rejected_events += 1
            raise ValueError(f"Replay detected on private session (seq={seq} <= {sess.last_rx_seq}).")

        rx_nonce = packet_bytes[_PRIV_HDR.size : _PRIV_HDR.size + 12]
        ct_and_tag = packet_bytes[_PRIV_HDR.size + 12 :]
        try:
            plaintext = AESGCM(sess.session_key).decrypt(rx_nonce, ct_and_tag, hdr)
        except Exception as exc:
            self.rejected_events += 1
            raise ValueError("AES-256-GCM authentication tag verification failed.") from exc

        sess.last_rx_seq = seq
        return sid, msg_type, seq, plaintext

    def summary(self) -> Dict[str, Any]:
        active = [
            {
                "session_id": s.session_id.hex(),
                "peer": s.peer_name,
                "state": "EXPIRED" if s.is_expired() else s.state,
                "tx_seq": s.tx_seq,
                "last_rx_seq": s.last_rx_seq,
            }
            for s in self.sessions.values()
        ]
        return {
            "cipher_suite": CIPHER_SUITE,
            "active_sessions": active,
            "rejected_events": self.rejected_events,
        }
