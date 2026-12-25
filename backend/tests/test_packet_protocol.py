"""Phase 3 tests: Packet framing, CRC-32, FEC, duplicate detection, and file chunker."""

import os
import struct
import pytest

from backend.packet.chunker import FileChunk, FileReassembler, chunk_file_bytes
from backend.packet.protocol import (
    MAX_PAYLOAD_LEN,
    PREAMBLE_BYTES,
    SYNC_WORD_BYTES,
    PacketCodec,
    PayloadType,
    SequenceTracker,
)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"\x42",
        b"HELLO SDR COMMUNICATION SYSTEM",
        b"A" * 512,
        bytes(range(256)),
        os.urandom(333),
        os.urandom(MAX_PAYLOAD_LEN),
    ],
)
@pytest.mark.parametrize("use_fec", [False, True])
def test_packet_roundtrip_all_payloads(payload: bytes, use_fec: bool):
    frame = PacketCodec.encode(seq_id=7, payload_type=PayloadType.BINARY, payload=payload, use_fec=use_fec)
    sync_pos = frame.index(SYNC_WORD_BYTES) + len(SYNC_WORD_BYTES)
    pkt, err = PacketCodec.decode_frame_bytes(frame[sync_pos:])
    assert err is None
    assert pkt is not None
    assert pkt.seq_id == 7
    assert pkt.payload == payload
    assert pkt.crc_valid is True


def test_packet_rejects_oversized_payload():
    with pytest.raises(ValueError):
        PacketCodec.encode(seq_id=0, payload_type=PayloadType.BINARY, payload=b"X" * (MAX_PAYLOAD_LEN + 1))


def test_packet_corruption_and_truncation_rejected():
    frame = PacketCodec.encode(seq_id=1, payload_type=PayloadType.TEXT, payload=b"TEST DATA")
    sync_pos = frame.index(SYNC_WORD_BYTES) + len(SYNC_WORD_BYTES)
    body = bytearray(frame[sync_pos:])

    # Corrupt last byte (CRC)
    corrupted = bytearray(body)
    corrupted[-1] ^= 0xFF
    pkt, err = PacketCodec.decode_frame_bytes(bytes(corrupted))
    assert pkt is None
    assert "CRC-32 mismatch" in (err or "")

    # Truncated packet
    pkt2, err2 = PacketCodec.decode_frame_bytes(bytes(body[:-5]))
    assert pkt2 is None
    assert "Truncated" in (err2 or "")

    # Invalid version
    bad_ver = bytearray(body)
    bad_ver[0] = 0x99
    pkt3, err3 = PacketCodec.decode_frame_bytes(bytes(bad_ver))
    assert pkt3 is None
    assert "Unsupported protocol version" in (err3 or "")


def test_duplicate_and_missing_sequence_tracking():
    tracker = SequenceTracker()
    assert tracker.record(0) is True
    assert tracker.record(1) is True
    assert tracker.record(1) is False  # duplicate
    assert tracker.record(3) is True   # skipped 2
    assert tracker.duplicates == 1
    assert tracker.missing_count() == 1
    assert tracker.missing_sequences() == [2]


def test_file_chunking_reassembly_and_sha256():
    data = os.urandom(2500)
    chunks, orig_sha = chunk_file_bytes("test_payload.bin", data, max_chunk_payload=600)
    assert len(chunks) >= 4

    reasm = FileReassembler()
    # Deliver out of order + duplicate chunk 0
    order = [2, 0, 0, 3, 1] + list(range(4, len(chunks)))
    result = None
    for idx in order:
        if idx < len(chunks):
            raw = chunks[idx].pack()
            unpacked = FileChunk.unpack(raw)
            result = reasm.add_chunk(unpacked)

    assert result is not None
    assert result.complete is True
    assert result.integrity_ok is True
    assert result.actual_sha256 == orig_sha
    assert result.data == data
