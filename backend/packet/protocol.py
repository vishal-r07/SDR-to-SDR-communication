"""Documented packet framing, whitening, CRC-32 validation, and duplicate detection.

Frame format (big-endian network byte order):
  PREAMBLE (8 bytes: 0xAA * 8)
  SYNC_WORD (4 bytes: 0x1ACFFC1D - CCSDS 32-bit sync marker)
  [Protected by CRC-32 below, and whitened with PRBS-9 when transmitted:]
  VERSION (1 byte: 0x01)
  FLAGS (1 byte: bit 0 = FEC Hamming(7,4) enabled, bit 1 = whitened)
  SEQUENCE_ID (4 bytes: uint32)
  LENGTH (2 bytes: uint16, 0..MAX_PAYLOAD_LEN)
  PAYLOAD_TYPE (1 byte: 1=TEXT, 2=FILE_CHUNK, 3=BINARY, 4=VALIDATION)
  PAYLOAD (LENGTH bytes)
  CRC32 (4 bytes: uint32 over VERSION..PAYLOAD)
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum
from typing import Dict, List, Optional, Set, Tuple
import numpy as np

PROTOCOL_VERSION = 0x01
PREAMBLE_BYTES = b"\xaa" * 8
SYNC_WORD = 0x1ACFFC1D
SYNC_WORD_BYTES = struct.pack(">I", SYNC_WORD)
MAX_PAYLOAD_LEN = 1024
HEADER_STRUCT = struct.Struct(">BBIBH"[:-1])  # wait: explicit >BBIB -> let's use >BBIHB
# VERSION(B=1) + FLAGS(B=1) + SEQ(I=4) + LEN(H=2) + TYPE(B=1) = 9 bytes
FRAME_HEADER_STRUCT = struct.Struct(">BBIHB")
CRC_STRUCT = struct.Struct(">I")

FLAG_FEC_HAMMING74 = 0x01
FLAG_WHITENED = 0x02


class PayloadType(IntEnum):
    TEXT = 0x01
    FILE_CHUNK = 0x02
    BINARY = 0x03
    VALIDATION = 0x04


def _prbs9_sequence(length: int) -> bytes:
    """Deterministic PRBS-9 whitening sequence (x^9 + x^5 + 1)."""
    state = 0x1FF
    out = bytearray(length)
    for i in range(length):
        byte_val = 0
        for b in range(8):
            bit = ((state >> 8) ^ (state >> 4)) & 1
            byte_val = (byte_val << 1) | (state & 1)
            state = ((state << 1) | bit) & 0x1FF
        out[i] = byte_val
    return bytes(out)


def whiten(data: bytes) -> bytes:
    seq = _prbs9_sequence(len(data))
    return bytes(a ^ b for a, b in zip(data, seq))


# Hamming(7,4) systematic lookup tables for optional lightweight FEC
_HAMMING_ENCODE = [
    ((d >> 3) & 1) << 6
    | ((d >> 2) & 1) << 5
    | ((d >> 1) & 1) << 4
    | (d & 1) << 3
    | (((d >> 3) ^ (d >> 2) ^ (d >> 1)) & 1) << 2
    | (((d >> 3) ^ (d >> 2) ^ (d & 1)) & 1) << 1
    | (((d >> 3) ^ (d >> 1) ^ (d & 1)) & 1)
    for d in range(16)
]


def hamming74_encode_bytes(data: bytes) -> bytes:
    """Encode each byte into 2 bytes (one 7-bit codeword per nibble in low 7 bits)."""
    out = bytearray(len(data) * 2)
    for i, b in enumerate(data):
        out[2 * i] = _HAMMING_ENCODE[(b >> 4) & 0x0F]
        out[2 * i + 1] = _HAMMING_ENCODE[b & 0x0F]
    return bytes(out)


def _hamming74_decode_codeword(cw: int) -> Tuple[int, bool]:
    d3 = (cw >> 6) & 1
    d2 = (cw >> 5) & 1
    d1 = (cw >> 4) & 1
    d0 = (cw >> 3) & 1
    p2 = (cw >> 2) & 1
    p1 = (cw >> 1) & 1
    p0 = cw & 1
    s2 = p2 ^ d3 ^ d2 ^ d1
    s1 = p1 ^ d3 ^ d2 ^ d0
    s0 = p0 ^ d3 ^ d1 ^ d0
    syndrome = (s2 << 2) | (s1 << 1) | s0
    corrected = False
    if syndrome != 0:
        # Map 3-bit syndrome to bit position in [d3,d2,d1,d0,p2,p1,p0]
        syndrome_to_bit = {7: 6, 6: 5, 5: 4, 3: 3, 4: 2, 2: 1, 1: 0}
        bit_pos = syndrome_to_bit.get(syndrome)
        if bit_pos is not None:
            cw ^= 1 << bit_pos
            corrected = True
    nibble = (cw >> 3) & 0x0F
    return nibble, corrected


def hamming74_decode_bytes(encoded: bytes) -> Tuple[bytes, int]:
    if len(encoded) % 2 != 0:
        raise ValueError("Hamming(7,4) encoded stream must have even byte length.")
    out = bytearray(len(encoded) // 2)
    corrections = 0
    for i in range(len(out)):
        hi, c1 = _hamming74_decode_codeword(encoded[2 * i])
        lo, c2 = _hamming74_decode_codeword(encoded[2 * i + 1])
        out[i] = (hi << 4) | lo
        corrections += int(c1) + int(c2)
    return bytes(out), corrections


@dataclass
class Packet:
    seq_id: int
    payload_type: PayloadType
    payload: bytes
    flags: int = FLAG_WHITENED
    version: int = PROTOCOL_VERSION
    crc_valid: bool = True


class PacketCodec:
    """Encoder and decoder for the Dual-SDR communication frame."""

    @staticmethod
    def encode(
        seq_id: int,
        payload_type: PayloadType,
        payload: bytes,
        use_fec: bool = False,
        use_whitening: bool = True,
    ) -> bytes:
        if len(payload) > MAX_PAYLOAD_LEN:
            raise ValueError(f"Payload length {len(payload)} exceeds MAX_PAYLOAD_LEN ({MAX_PAYLOAD_LEN}).")
        flags = 0
        if use_fec:
            flags |= FLAG_FEC_HAMMING74
        if use_whitening:
            flags |= FLAG_WHITENED

        header = FRAME_HEADER_STRUCT.pack(
            PROTOCOL_VERSION,
            flags,
            seq_id & 0xFFFFFFFF,
            len(payload),
            int(payload_type),
        )
        body = header + payload
        crc = zlib.crc32(body) & 0xFFFFFFFF
        protected = body + CRC_STRUCT.pack(crc)

        if use_whitening:
            protected = whiten(protected)
        if use_fec:
            protected = hamming74_encode_bytes(protected)

        # Uncoded 2-byte length/flags prefix after sync? No: to allow receiver to know FEC & length,
        # we encode a fixed 2-byte framing descriptor: [fec_flag (1B), whitened_len_hi, whitened_len_lo] -> 3 bytes?
        # Even simpler: keep header un-FEC'd? No, if FEC is enabled, we can compute frame_byte_len from header
        # if we transmit a tiny 2-byte mode+len prefix, OR we decode header bytes directly!
        # Let's include a 1-byte physical-layer mode byte right after SYNC_WORD: 0x00=normal, 0x01=FEC
        # Wait: keep exact documented format:
        # PREAMBLE | SYNC_WORD | VERSION | FLAGS | SEQUENCE_ID | LENGTH | PAYLOAD_TYPE | PAYLOAD | CRC32
        # To support optional whitening/FEC cleanly without breaking the documented fields:
        # Whiten/FEC ONLY [PAYLOAD + CRC32] OR keep VERSION+FLAGS unwhitened and whiten [SEQ..CRC32].
        # Keeping VERSION and FLAGS clear (or majority-voted) lets the receiver know FLAGS & LENGTH immediately!
        # Let's re-pack cleanly:
        # Clear: VERSION (1B) | FLAGS (1B) | SEQUENCE_ID (4B) | LENGTH (2B) | PAYLOAD_TYPE (1B) = 9 bytes
        # Wait: what if header itself has bit errors? CRC32 covers header+payload, so any header error is caught!
        # And if we whiten [SEQUENCE_ID..CRC32], VERSION and FLAGS are always readable.
        clear_prefix = struct.pack(">BB", PROTOCOL_VERSION, flags)
        rest = struct.pack(">IHB", seq_id & 0xFFFFFFFF, len(payload), int(payload_type)) + payload
        crc = zlib.crc32(clear_prefix + rest) & 0xFFFFFFFF
        tail = rest + CRC_STRUCT.pack(crc)
        if use_whitening:
            tail = whiten(tail)
        if use_fec:
            tail = hamming74_encode_bytes(tail)
        return PREAMBLE_BYTES + SYNC_WORD_BYTES + clear_prefix + tail

    @staticmethod
    def decode_frame_bytes(frame_after_sync: bytes) -> Tuple[Optional[Packet], Optional[str]]:
        """Decode bytes starting immediately after SYNC_WORD."""
        if len(frame_after_sync) < 2 + 7 + 4:
            return None, "Truncated packet: shorter than minimum header + CRC."

        version, flags = struct.unpack(">BB", frame_after_sync[:2])
        if version != PROTOCOL_VERSION:
            return None, f"Unsupported protocol version: 0x{version:02X}."

        use_fec = bool(flags & FLAG_FEC_HAMMING74)
        use_whitening = bool(flags & FLAG_WHITENED)
        tail = frame_after_sync[2:]

        if use_fec:
            # First decode the 7-byte header (14 FEC bytes) to learn payload length
            if len(tail) < 14:
                return None, "Truncated FEC header."
            hdr_dec, _ = hamming74_decode_bytes(tail[:14])
            if use_whitening:
                # We need whitening sequence for 7 + payload_len + 4 bytes
                hdr_unwhite = whiten(hdr_dec)
                seq_id, length, ptype_val = struct.unpack(">IHB", hdr_unwhite[:7])
            else:
                seq_id, length, ptype_val = struct.unpack(">IHB", hdr_dec[:7])
            if length > MAX_PAYLOAD_LEN:
                return None, f"Invalid payload length {length} > {MAX_PAYLOAD_LEN}."
            needed_fec_bytes = (7 + length + 4) * 2
            if len(tail) < needed_fec_bytes:
                return None, f"Truncated FEC payload: expected {needed_fec_bytes} bytes, got {len(tail)}."
            decoded_tail, _ = hamming74_decode_bytes(tail[:needed_fec_bytes])
        else:
            decoded_tail = tail

        if use_whitening:
            # Peek length from whitened first 7 bytes if not FEC
            if not use_fec:
                if len(decoded_tail) < 11:
                    return None, "Truncated packet tail."
                hdr_unwhite = whiten(decoded_tail[:7])
                seq_id, length, ptype_val = struct.unpack(">IHB", hdr_unwhite)
                if length > MAX_PAYLOAD_LEN:
                    return None, f"Invalid payload length {length} > {MAX_PAYLOAD_LEN}."
                needed = 7 + length + 4
                if len(decoded_tail) < needed:
                    return None, f"Truncated packet: expected {needed} bytes, got {len(decoded_tail)}."
                decoded_tail = whiten(decoded_tail[:needed])
            else:
                decoded_tail = whiten(decoded_tail)
        else:
            if not use_fec:
                if len(decoded_tail) < 11:
                    return None, "Truncated packet tail."
                seq_id, length, ptype_val = struct.unpack(">IHB", decoded_tail[:7])
                if length > MAX_PAYLOAD_LEN:
                    return None, f"Invalid payload length {length} > {MAX_PAYLOAD_LEN}."
                needed = 7 + length + 4
                if len(decoded_tail) < needed:
                    return None, f"Truncated packet: expected {needed} bytes, got {len(decoded_tail)}."
                decoded_tail = decoded_tail[:needed]

        payload = decoded_tail[7 : 7 + length]
        (rx_crc,) = CRC_STRUCT.unpack(decoded_tail[7 + length : 7 + length + 4])
        expected_crc = zlib.crc32(struct.pack(">BB", version, flags) + decoded_tail[: 7 + length]) & 0xFFFFFFFF
        if rx_crc != expected_crc:
            return None, f"CRC-32 mismatch (rx=0x{rx_crc:08X}, expected=0x{expected_crc:08X})."

        try:
            ptype = PayloadType(ptype_val)
        except ValueError:
            return None, f"Invalid payload type: 0x{ptype_val:02X}."

        return Packet(
            seq_id=seq_id,
            payload_type=ptype,
            payload=payload,
            flags=flags,
            version=version,
            crc_valid=True,
        ), None


class SequenceTracker:
    """Tracks received sequence IDs to detect duplicates and missing packets."""

    def __init__(self):
        self.seen: Set[int] = set()
        self.duplicates: int = 0
        self.max_seq: int = -1

    def record(self, seq_id: int) -> bool:
        """Returns True if packet is new, False if duplicate."""
        if seq_id in self.seen:
            self.duplicates += 1
            return False
        self.seen.add(seq_id)
        if seq_id > self.max_seq:
            self.max_seq = seq_id
        return True

    def missing_count(self) -> int:
        if self.max_seq < 0:
            return 0
        return max(0, (self.max_seq + 1) - len(self.seen))

    def missing_sequences(self) -> List[int]:
        if self.max_seq < 0:
            return []
        return [s for s in range(self.max_seq + 1) if s not in self.seen]

    def reset(self) -> None:
        self.seen.clear()
        self.duplicates = 0
        self.max_seq = -1
