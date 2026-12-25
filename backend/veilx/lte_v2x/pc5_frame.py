"""3GPP Release 14 LTE-V2X PC5 Mode 4 Sidelink Frame Codec (TS 36.212 / TS 36.321).

Frame wire layout (big-endian, max 1024 bytes total to fit USRP-DBPSK PHY):
  [0:2]   MAGIC_REL14 = 0x5035 ("P5" for PC5)
  [2:4]   SLSS Timing: (dfn_10bit << 4) | subframe_4bit  (DFN 0..1023, SF 0..9)
  [4:8]   PSCCH SCI Format 1 (TS 36.212 §5.4.3.1.2, 32 bits packed):
            - priority (PPPP, 3 bits: 0..7)
            - resource_reservation (4 bits: 0..15)
            - freq_resource_loc (8 bits: 0..255)
            - time_gap (4 bits: 0..15)
            - mcs (5 bits: 0..31)
            - retransmission_idx (1 bit)
            - reserved (7 bits)
  [8:15]  MAC SL-SCH Header (TS 36.321 §6.1.6):
            - version_lcid (1 byte: (0x1 << 5) | (lcid & 0x1F))  [0x1 = Rel-14]
            - src_l2_id (3 bytes: 24-bit Source Layer-2 ID)
            - dst_l2_id (3 bytes: 24-bit Destination Layer-2 ID)
  [15:17] TB Payload Length (uint16, 1..980)
  [17:17+N] PSSCH Transport Block Payload (Secured CAM/DENM or V2V Chat)
  [17+N:20+N] 3GPP CRC-24A (3 bytes, poly 0x1864CFB per TS 36.212 §5.1.1)
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any, Dict, Optional

PC5_MAGIC = 0x5035  # "P5"
PC5_REL14_VERSION = 0x1
LCID_ITS_V2X = 0x01      # Secured CAM / DENM
LCID_V2V_CHAT = 0x02     # V2V Text / Control Chat
MAX_PC5_PAYLOAD = 980    # 20 bytes header+CRC + 980 <= 1000 < 1024

_CRC24A_POLY = 0x1864CFB


def crc24a(data: bytes) -> int:
    """Compute 3GPP TS 36.212 §5.1.1 24-bit CRC-24A."""
    crc = 0
    for b in data:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= _CRC24A_POLY
    return crc & 0xFFFFFF


@dataclass
class PC5Rel14Frame:
    dfn: int                        # Direct Frame Number (0..1023)
    subframe: int                   # Subframe (0..9)
    priority: int                   # PPPP (0..7; lower = higher priority)
    resource_reservation: int       # 0..15 (e.g. 1 = 100 ms)
    freq_resource_loc: int          # Subchannel location (0..255)
    time_gap: int                   # SF gap (0..15)
    mcs: int                        # MCS index (0..31)
    retransmission_idx: int         # 0 or 1
    src_l2_id: int                  # 24-bit Source Layer-2 ID
    dst_l2_id: int                  # 24-bit Destination Layer-2 ID
    lcid: int                       # Logical Channel ID (1=ITS V2X, 2=V2V Chat)
    payload: bytes                  # Transport Block payload
    crc24a_ok: bool = True

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "release": "3GPP Rel-14 LTE-V2X PC5 (Mode 4)",
            "dfn": self.dfn,
            "subframe": self.subframe,
            "sci_format": "SCI Format 1",
            "priority_pppp": self.priority,
            "resource_reservation": self.resource_reservation,
            "freq_resource_loc": self.freq_resource_loc,
            "time_gap": self.time_gap,
            "mcs": self.mcs,
            "retransmission_idx": self.retransmission_idx,
            "src_l2_id": f"0x{self.src_l2_id:06X}",
            "dst_l2_id": f"0x{self.dst_l2_id:06X}",
            "lcid": self.lcid,
            "tb_bytes": len(self.payload),
            "crc24a_ok": self.crc24a_ok,
        }


def encode_pc5_rel14_frame(frame: PC5Rel14Frame) -> bytes:
    """Pack a 3GPP Release 14 LTE-V2X PC5 frame with SCI Format 1, MAC L2 IDs, and CRC-24A."""
    if len(frame.payload) > MAX_PC5_PAYLOAD:
        raise ValueError(f"PC5 payload too large ({len(frame.payload)} > {MAX_PC5_PAYLOAD} bytes)")

    slss = ((frame.dfn & 0x3FF) << 4) | (frame.subframe & 0x0F)
    sci1 = (
        ((frame.priority & 0x07) << 29)
        | ((frame.resource_reservation & 0x0F) << 25)
        | ((frame.freq_resource_loc & 0xFF) << 17)
        | ((frame.time_gap & 0x0F) << 13)
        | ((frame.mcs & 0x1F) << 8)
        | ((frame.retransmission_idx & 0x01) << 7)
    )
    ver_lcid = ((PC5_REL14_VERSION & 0x07) << 5) | (frame.lcid & 0x1F)
    src_b = (frame.src_l2_id & 0xFFFFFF).to_bytes(3, "big")
    dst_b = (frame.dst_l2_id & 0xFFFFFF).to_bytes(3, "big")

    body = (
        struct.pack(">HHIB", PC5_MAGIC, slss, sci1, ver_lcid)
        + src_b
        + dst_b
        + struct.pack(">H", len(frame.payload))
        + frame.payload
    )
    c24 = crc24a(body)
    return body + c24.to_bytes(3, "big")


def decode_pc5_rel14_frame(raw: bytes) -> Optional[PC5Rel14Frame]:
    """Parse and CRC-24A verify a 3GPP Release 14 LTE-V2X PC5 frame."""
    if len(raw) < 20:
        return None
    magic, slss, sci1, ver_lcid = struct.unpack(">HHIB", raw[:9])
    if magic != PC5_MAGIC:
        return None
    version = (ver_lcid >> 5) & 0x07
    if version != PC5_REL14_VERSION:
        return None

    src_l2_id = int.from_bytes(raw[9:12], "big")
    dst_l2_id = int.from_bytes(raw[12:15], "big")
    (tb_len,) = struct.unpack(">H", raw[15:17])
    if tb_len > MAX_PC5_PAYLOAD or len(raw) < 17 + tb_len + 3:
        return None

    body = raw[: 17 + tb_len]
    rx_c24 = int.from_bytes(raw[17 + tb_len : 20 + tb_len], "big")
    if crc24a(body) != rx_c24:
        return None

    return PC5Rel14Frame(
        dfn=(slss >> 4) & 0x3FF,
        subframe=slss & 0x0F,
        priority=(sci1 >> 29) & 0x07,
        resource_reservation=(sci1 >> 25) & 0x0F,
        freq_resource_loc=(sci1 >> 17) & 0xFF,
        time_gap=(sci1 >> 13) & 0x0F,
        mcs=(sci1 >> 8) & 0x1F,
        retransmission_idx=(sci1 >> 7) & 0x01,
        src_l2_id=src_l2_id,
        dst_l2_id=dst_l2_id,
        lcid=ver_lcid & 0x1F,
        payload=bytes(raw[17 : 17 + tb_len]),
        crc24a_ok=True,
    )
