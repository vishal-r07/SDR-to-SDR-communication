"""Honest VEIL-X Custom Raw SDR Frame Codec (replaces misleading PC5_MAGIC/SCI labels).

Wire layout (big-endian, max 1024 bytes for 500 kSps USRP-DBPSK custom PHY):
  [0:2]   MAGIC = 0x5658 ("VX" for VEIL-X Raw Frame)
  [2]     VERSION = 0x02
  [3]     MSG_TYPE (1=PUBLIC_CAM, 2=PUBLIC_DENM, 3=ECDH_HANDSHAKE, 4=PRIVATE_AEAD, 5=DIAG_CHAT)
  [4:6]   SEQ_ID (uint16)
  [6:14]  TX_TIMESTAMP_MS (uint64)
  [14:16] PAYLOAD_LEN (uint16, 1..980)
  [16:16+N] PAYLOAD (signed or AEAD-encrypted VEIL-X envelope)
  [16+N:20+N] CRC-32 (4 bytes, accidental error detection ONLY — NOT cryptographic auth)
"""

from __future__ import annotations

import struct
import time
import zlib
from dataclasses import dataclass
from typing import Any, Dict, Optional

VX_RAW_MAGIC = 0x5658  # "VX"
VX_RAW_VERSION = 0x02

MSG_TYPE_PUBLIC_CAM = 0x01
MSG_TYPE_PUBLIC_DENM = 0x02
MSG_TYPE_ECDH_HANDSHAKE = 0x03
MSG_TYPE_PRIVATE_AEAD = 0x04
MSG_TYPE_DIAG_CHAT = 0x05

MAX_RAW_PAYLOAD = 980
_HDR_STRUCT = struct.Struct(">HBBHQH")


@dataclass
class VEILXRawFrame:
    msg_type: int
    seq_id: int
    payload: bytes
    tx_timestamp_ms: int = 0
    version: int = VX_RAW_VERSION
    crc32_ok: bool = True

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "protocol": "VEILX_CUSTOM_RAW_SDR_V2",
            "phy": "500 kSps DBPSK Pilot+SYNC64 (Custom PHY, NOT LTE-V2X)",
            "msg_type": self.msg_type,
            "seq_id": self.seq_id,
            "tx_timestamp_ms": self.tx_timestamp_ms,
            "payload_bytes": len(self.payload),
            "crc32_ok": self.crc32_ok,
        }


def encode_veilx_raw_frame(frame: VEILXRawFrame) -> bytes:
    if len(frame.payload) > MAX_RAW_PAYLOAD:
        raise ValueError(f"Payload too large ({len(frame.payload)} > {MAX_RAW_PAYLOAD} bytes)")
    ts_ms = frame.tx_timestamp_ms or int(time.time() * 1000)
    hdr = _HDR_STRUCT.pack(
        VX_RAW_MAGIC,
        frame.version & 0xFF,
        frame.msg_type & 0xFF,
        frame.seq_id & 0xFFFF,
        ts_ms,
        len(frame.payload),
    )
    body = hdr + frame.payload
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack(">I", crc)


def decode_veilx_raw_frame(raw: bytes) -> Optional[VEILXRawFrame]:
    if len(raw) < _HDR_STRUCT.size + 4:
        return None
    magic, ver, msg_type, seq_id, ts_ms, plen = _HDR_STRUCT.unpack(raw[: _HDR_STRUCT.size])
    if magic != VX_RAW_MAGIC or ver != VX_RAW_VERSION:
        return None
    if plen > MAX_RAW_PAYLOAD or len(raw) < _HDR_STRUCT.size + plen + 4:
        return None
    body = raw[: _HDR_STRUCT.size + plen]
    (rx_crc,) = struct.unpack(">I", raw[_HDR_STRUCT.size + plen : _HDR_STRUCT.size + plen + 4])
    if (zlib.crc32(body) & 0xFFFFFFFF) != rx_crc:
        return None
    return VEILXRawFrame(
        msg_type=msg_type,
        seq_id=seq_id,
        payload=bytes(raw[_HDR_STRUCT.size : _HDR_STRUCT.size + plen]),
        tx_timestamp_ms=ts_ms,
        version=ver,
        crc32_ok=True,
    )
