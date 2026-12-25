"""File and large-payload chunking, reassembly, and SHA-256 integrity verification."""

from __future__ import annotations

import hashlib
import struct
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# Chunk header inside PayloadType.FILE_CHUNK:
#   transfer_id (8B ASCII/bytes) | chunk_idx (H=2B) | total_chunks (H=2B) |
#   total_size (I=4B) | filename_len (B=1B) | filename (N bytes UTF-8) |
#   sha256_prefix (16B or full 32B) -> let's store full 32B SHA-256!
CHUNK_META_FIXED = struct.Struct(">8sHHIB32s")


@dataclass
class FileChunk:
    transfer_id: str
    chunk_index: int
    total_chunks: int
    total_size: int
    filename: str
    file_sha256: bytes
    data: bytes

    def pack(self) -> bytes:
        tid_bytes = self.transfer_id.encode("ascii", errors="replace")[:8].ljust(8, b"\x00")
        fname_bytes = self.filename.encode("utf-8")[:120]
        header = CHUNK_META_FIXED.pack(
            tid_bytes,
            self.chunk_index,
            self.total_chunks,
            self.total_size,
            len(fname_bytes),
            self.file_sha256,
        )
        return header + fname_bytes + self.data

    @classmethod
    def unpack(cls, raw: bytes) -> "FileChunk":
        if len(raw) < CHUNK_META_FIXED.size:
            raise ValueError("Chunk payload too short for metadata header.")
        tid_b, idx, total_chunks, total_size, fname_len, sha_b = CHUNK_META_FIXED.unpack(
            raw[: CHUNK_META_FIXED.size]
        )
        offset = CHUNK_META_FIXED.size
        if len(raw) < offset + fname_len:
            raise ValueError("Chunk payload truncated inside filename.")
        filename = raw[offset : offset + fname_len].decode("utf-8", errors="replace")
        data = raw[offset + fname_len :]
        return cls(
            transfer_id=tid_b.rstrip(b"\x00").decode("ascii", errors="replace"),
            chunk_index=idx,
            total_chunks=total_chunks,
            total_size=total_size,
            filename=filename,
            file_sha256=sha_b,
            data=data,
        )


def chunk_file_bytes(
    filename: str,
    file_bytes: bytes,
    max_chunk_payload: int = 800,
    transfer_id: Optional[str] = None,
) -> Tuple[List[FileChunk], str]:
    """Split file bytes into FileChunk objects and return (chunks, hex_sha256)."""
    sha_hex = hashlib.sha256(file_bytes).hexdigest()
    sha_raw = hashlib.sha256(file_bytes).digest()
    tid = (transfer_id or uuid.uuid4().hex[:8])[:8]
    fname_len = len(filename.encode("utf-8")[:120])
    overhead = CHUNK_META_FIXED.size + fname_len
    data_per_chunk = max(64, max_chunk_payload - overhead)

    total_size = len(file_bytes)
    if total_size == 0:
        chunks = [
            FileChunk(
                transfer_id=tid,
                chunk_index=0,
                total_chunks=1,
                total_size=0,
                filename=filename,
                file_sha256=sha_raw,
                data=b"",
            )
        ]
        return chunks, sha_hex

    slices = [file_bytes[i : i + data_per_chunk] for i in range(0, total_size, data_per_chunk)]
    total_chunks = len(slices)
    chunks = [
        FileChunk(
            transfer_id=tid,
            chunk_index=i,
            total_chunks=total_chunks,
            total_size=total_size,
            filename=filename,
            file_sha256=sha_raw,
            data=s,
        )
        for i, s in enumerate(slices)
    ]
    return chunks, sha_hex


@dataclass
class ReassembledFile:
    transfer_id: str
    filename: str
    total_chunks: int
    received_chunks: int
    total_size: int
    expected_sha256: str
    actual_sha256: Optional[str]
    integrity_ok: bool
    complete: bool
    data: Optional[bytes] = None


class FileReassembler:
    """Reassembles incoming FileChunk packets and verifies SHA-256."""

    def __init__(self):
        self._transfers: Dict[str, Dict] = {}

    def add_chunk(self, chunk: FileChunk) -> ReassembledFile:
        entry = self._transfers.setdefault(
            chunk.transfer_id,
            {
                "filename": chunk.filename,
                "total_chunks": chunk.total_chunks,
                "total_size": chunk.total_size,
                "expected_sha256": chunk.file_sha256.hex(),
                "chunks": {},
            },
        )
        if chunk.chunk_index not in entry["chunks"]:
            entry["chunks"][chunk.chunk_index] = chunk.data

        complete = len(entry["chunks"]) == entry["total_chunks"]
        data: Optional[bytes] = None
        actual_sha: Optional[str] = None
        integrity_ok = False

        if complete:
            ordered = [entry["chunks"][i] for i in range(entry["total_chunks"])]
            data = b"".join(ordered)
            actual_sha = hashlib.sha256(data).hexdigest()
            integrity_ok = (actual_sha == entry["expected_sha256"]) and (len(data) == entry["total_size"])

        return ReassembledFile(
            transfer_id=chunk.transfer_id,
            filename=entry["filename"],
            total_chunks=entry["total_chunks"],
            received_chunks=len(entry["chunks"]),
            total_size=entry["total_size"],
            expected_sha256=entry["expected_sha256"],
            actual_sha256=actual_sha,
            integrity_ok=integrity_ok,
            complete=complete,
            data=data,
        )

    def reset(self) -> None:
        self._transfers.clear()
