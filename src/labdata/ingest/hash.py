"""Content hashing for deduplication."""
from __future__ import annotations

import hashlib
from collections.abc import Iterator
from pathlib import Path

CHUNK_SIZE = 1 << 20  # 1 MiB
MAGIC_BYTES_SIZE = 8192


def hash_file(path: Path) -> str:
    """Compute the SHA-256 hex digest of a file, streaming."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_SIZE), b""):
            h.update(chunk)
    return h.hexdigest()


def read_magic_bytes(path: Path, size: int = MAGIC_BYTES_SIZE) -> bytes:
    """Read the first ``size`` bytes of a file (or fewer if smaller)."""
    with path.open("rb") as f:
        return f.read(size)


def iter_file_with_head(path: Path) -> Iterator[tuple[bytes, bytes]]:
    """Yield (head, full_content) — first read returns magic bytes only, then
    a second read returns the full content. Used when both are needed and
    we want to avoid opening the file twice.
    """
    # Reserved for future optimization; current pipeline uses two opens.
    raise NotImplementedError
