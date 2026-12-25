"""Laboratory Test PKI, ETSI TS 103 097 / IEEE 1609.2-aligned signing, verification, and replay protection.

NOTE: This is a laboratory test PKI using NIST P-256 (ECDSA + SHA-256), NOT the Indian national V2X trust infrastructure.
Keys are generated dynamically in memory (never hardcoded or committed).
"""

from __future__ import annotations

import collections
import hashlib
import os
from pathlib import Path
import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


ITS_AID_CAM = 36
ITS_AID_DENM = 37
ITS_AID_ECDH_HANDSHAKE = 38
ITS_AID_PRIVATE_DIAG = 39
SECURED_PROTO_VER = 3

# Wire envelope: version(B) | its_aid(I) | gen_time_us(Q) | hashed_id8(8s) | payload_len(H)
SEC_HDR_STRUCT = struct.Struct(">BIQ8sH")


@dataclass
class StationCredential:
    name: str
    station_id: int
    private_key: ec.EllipticCurvePrivateKey
    certificate: x509.Certificate
    hashed_id8: bytes
    allowed_aids: Set[int] = field(default_factory=lambda: {ITS_AID_CAM, ITS_AID_DENM})


@dataclass
class SecurityVerifyResult:
    valid: bool
    status_code: str  # VALID | INVALID_SIGNATURE | UNKNOWN_CERT | EXPIRED_CERT | REVOKED_CERT | REPLAY_DETECTED | STALE_MESSAGE | PERMISSION_DENIED | MALFORMED
    signer_id8_hex: str
    signer_name: Optional[str]
    its_aid: Optional[int]
    generation_time_us: Optional[int]
    message_age_ms: Optional[float]
    verify_latency_ms: float
    reason: str
    payload: bytes = b""


class LabPKI:
    """VEIL-X Laboratory Test PKI (Software-protected keys, No HSM; NOT national V2X infrastructure)."""

    def __init__(self, pki_dir: Optional[str] = None):
        self.pki_dir = Path(pki_dir) if pki_dir else None
        self.certs_by_id8: Dict[bytes, StationCredential] = {}
        self.revoked_id8: Set[bytes] = set()
        self.replay_cache: Deque[Tuple[bytes, int, bytes]] = collections.deque(maxlen=2000)

        if self.pki_dir and (self.pki_dir / "root_ca.pem").exists() and (self.pki_dir / "root_ca.key").exists():
            self._load_root()
        else:
            now = datetime.now(timezone.utc)
            self.root_key = ec.generate_private_key(ec.SECP256R1())
            root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "VEIL-X Lab Test Root CA")])
            self.root_cert = (
                x509.CertificateBuilder()
                .subject_name(root_name)
                .issuer_name(root_name)
                .public_key(self.root_key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
                .sign(self.root_key, hashes.SHA256())
            )
            if self.pki_dir:
                self._save_pem(self.root_key, self.root_cert, "root_ca")

        self.veh_a = self._load_or_issue("veh_a", "Vehicle-A-AT", 1001)
        self.veh_b = self._load_or_issue("veh_b", "Vehicle-B-AT", 1002)

    def _save_pem(self, key: ec.EllipticCurvePrivateKey, cert: x509.Certificate, stem: str) -> None:
        assert self.pki_dir is not None
        self.pki_dir.mkdir(parents=True, exist_ok=True)
        kpath = self.pki_dir / f"{stem}.key"
        cpath = self.pki_dir / f"{stem}.pem"
        kpath.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        cpath.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        try:
            os.chmod(kpath, 0o600)
        except Exception:
            pass

    def _load_root(self) -> None:
        assert self.pki_dir is not None
        self.root_key = serialization.load_pem_private_key((self.pki_dir / "root_ca.key").read_bytes(), password=None)
        self.root_cert = x509.load_pem_x509_certificate((self.pki_dir / "root_ca.pem").read_bytes())

    def _load_or_issue(self, stem: str, name: str, station_id: int) -> StationCredential:
        if self.pki_dir and (self.pki_dir / f"{stem}.key").exists() and (self.pki_dir / f"{stem}.pem").exists():
            key = serialization.load_pem_private_key((self.pki_dir / f"{stem}.key").read_bytes(), password=None)
            cert = x509.load_pem_x509_certificate((self.pki_dir / f"{stem}.pem").read_bytes())
            id8 = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).digest()[:8]
            cred = StationCredential(
                name=name,
                station_id=station_id,
                private_key=key,
                certificate=cert,
                hashed_id8=id8,
                allowed_aids={ITS_AID_CAM, ITS_AID_DENM, ITS_AID_ECDH_HANDSHAKE, ITS_AID_PRIVATE_DIAG},
            )
            self.certs_by_id8[id8] = cred
            return cred
        cred = self.issue_station_credential(
            name,
            station_id=station_id,
            allowed_aids={ITS_AID_CAM, ITS_AID_DENM, ITS_AID_ECDH_HANDSHAKE, ITS_AID_PRIVATE_DIAG},
        )
        if self.pki_dir:
            self._save_pem(cred.private_key, cred.certificate, stem)
        return cred

    def rotate_station_credential(self, stem: str, name: str, station_id: int) -> StationCredential:
        old = self.veh_a if stem == "veh_a" else (self.veh_b if stem == "veh_b" else None)
        if old is not None:
            self.revoke(old.hashed_id8)
        new_cred = self.issue_station_credential(
            name,
            station_id=station_id,
            allowed_aids={ITS_AID_CAM, ITS_AID_DENM, ITS_AID_ECDH_HANDSHAKE, ITS_AID_PRIVATE_DIAG},
        )
        if self.pki_dir:
            self._save_pem(new_cred.private_key, new_cred.certificate, stem)
        if stem == "veh_a":
            self.veh_a = new_cred
        elif stem == "veh_b":
            self.veh_b = new_cred
        return new_cred

    def export_public_bundle(self) -> Dict[str, str]:
        """Export only public certificates (never private keys)."""
        return {
            "root_ca_pem": self.root_cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
            "veh_a_id8": self.veh_a.hashed_id8.hex(),
            "veh_b_id8": self.veh_b.hashed_id8.hex(),
            "protection": "Software-protected lab keys (no HSM)",
        }

    def issue_station_credential(
        self,
        name: str,
        station_id: int,
        valid_days: int = 7,
        expired: bool = False,
        allowed_aids: Optional[Set[int]] = None,
    ) -> StationCredential:
        now = datetime.now(timezone.utc)
        key = ec.generate_private_key(ec.SECP256R1())
        sub_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        nvb = now - timedelta(days=10 if expired else 0, minutes=5)
        nva = now - timedelta(minutes=1) if expired else now + timedelta(days=valid_days)
        cert = (
            x509.CertificateBuilder()
            .subject_name(sub_name)
            .issuer_name(self.root_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(nvb)
            .not_valid_after(nva)
            .sign(self.root_key, hashes.SHA256())
        )
        der = cert.public_bytes(serialization.Encoding.DER)
        id8 = hashlib.sha256(der).digest()[:8]
        cred = StationCredential(
            name=name,
            station_id=station_id,
            private_key=key,
            certificate=cert,
            hashed_id8=id8,
            allowed_aids=allowed_aids if allowed_aids is not None else {ITS_AID_CAM, ITS_AID_DENM, ITS_AID_ECDH_HANDSHAKE, ITS_AID_PRIVATE_DIAG},
        )
        self.certs_by_id8[id8] = cred
        return cred

    def revoke(self, hashed_id8: bytes) -> None:
        self.revoked_id8.add(hashed_id8)

    def unrevoke(self, hashed_id8: bytes) -> None:
        self.revoked_id8.discard(hashed_id8)

    def sign_message(self, cred: StationCredential, its_aid: int, payload: bytes, gen_time_us: Optional[int] = None) -> bytes:
        ts_us = gen_time_us if gen_time_us is not None else int(time.time() * 1_000_000)
        hdr = SEC_HDR_STRUCT.pack(SECURED_PROTO_VER, its_aid, ts_us, cred.hashed_id8, len(payload))
        tbs = hdr + payload
        sig = cred.private_key.sign(tbs, ec.ECDSA(hashes.SHA256()))
        return tbs + struct.pack(">H", len(sig)) + sig

    def verify_message(
        self,
        secured_bytes: bytes,
        max_age_s: float = 3.0,
        now_us: Optional[int] = None,
    ) -> SecurityVerifyResult:
        t0 = time.perf_counter()
        if len(secured_bytes) < SEC_HDR_STRUCT.size + 2:
            return SecurityVerifyResult(False, "MALFORMED", "", None, None, None, None, (time.perf_counter() - t0) * 1000, "Secured envelope too short.")

        ver, its_aid, gen_ts_us, id8, pay_len = SEC_HDR_STRUCT.unpack(secured_bytes[: SEC_HDR_STRUCT.size])
        id8_hex = id8.hex()
        if ver != SECURED_PROTO_VER:
            return SecurityVerifyResult(False, "MALFORMED", id8_hex, None, its_aid, gen_ts_us, None, (time.perf_counter() - t0) * 1000, f"Unsupported security version {ver}.")

        pay_end = SEC_HDR_STRUCT.size + pay_len
        if len(secured_bytes) < pay_end + 2:
            return SecurityVerifyResult(False, "MALFORMED", id8_hex, None, its_aid, gen_ts_us, None, (time.perf_counter() - t0) * 1000, "Truncated payload.")

        payload = secured_bytes[SEC_HDR_STRUCT.size : pay_end]
        (sig_len,) = struct.unpack(">H", secured_bytes[pay_end : pay_end + 2])
        sig = secured_bytes[pay_end + 2 : pay_end + 2 + sig_len]
        if len(sig) != sig_len:
            return SecurityVerifyResult(False, "MALFORMED", id8_hex, None, its_aid, gen_ts_us, None, (time.perf_counter() - t0) * 1000, "Truncated signature.")

        curr_us = now_us if now_us is not None else int(time.time() * 1_000_000)
        age_ms = (curr_us - gen_ts_us) / 1000.0

        cred = self.certs_by_id8.get(id8)
        if cred is None:
            return SecurityVerifyResult(False, "UNKNOWN_CERT", id8_hex, None, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, f"Unknown signer HashedId8 {id8_hex}.")

        if id8 in self.revoked_id8:
            return SecurityVerifyResult(False, "REVOKED_CERT", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, f"Certificate {cred.name} is on CRL.")

        now_dt = datetime.now(timezone.utc)
        if now_dt < cred.certificate.not_valid_before_utc or now_dt > cred.certificate.not_valid_after_utc:
            return SecurityVerifyResult(False, "EXPIRED_CERT", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, f"Certificate {cred.name} is expired or not yet valid.")

        if its_aid not in cred.allowed_aids:
            return SecurityVerifyResult(False, "PERMISSION_DENIED", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, f"Signer {cred.name} lacks ITS-AID {its_aid} permission.")

        # Verify ECDSA P-256 signature BEFORE accepting freshness
        tbs = secured_bytes[:pay_end]
        try:
            cred.certificate.public_key().verify(sig, tbs, ec.ECDSA(hashes.SHA256()))
        except Exception:
            return SecurityVerifyResult(False, "INVALID_SIGNATURE", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, "ECDSA P-256 signature verification failed.")

        # Freshness & Replay check
        if age_ms > max_age_s * 1000.0 or age_ms < -2000.0:
            return SecurityVerifyResult(False, "STALE_MESSAGE", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, f"Message age {age_ms:.1f} ms exceeds freshness window.")

        p_hash = hashlib.sha256(payload).digest()[:8]
        cache_key = (id8, gen_ts_us, p_hash)
        if cache_key in self.replay_cache:
            return SecurityVerifyResult(False, "REPLAY_DETECTED", id8_hex, cred.name, its_aid, gen_ts_us, age_ms, (time.perf_counter() - t0) * 1000, "Duplicate message detected in replay cache.")
        self.replay_cache.append(cache_key)

        return SecurityVerifyResult(
            valid=True,
            status_code="VALID",
            signer_id8_hex=id8_hex,
            signer_name=cred.name,
            its_aid=its_aid,
            generation_time_us=gen_ts_us,
            message_age_ms=round(age_ms, 2),
            verify_latency_ms=round((time.perf_counter() - t0) * 1000, 3),
            reason="ECDSA P-256 signature, certificate, and freshness verified.",
            payload=payload,
        )
