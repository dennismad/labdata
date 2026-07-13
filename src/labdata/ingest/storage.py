"""Managed, content-addressed storage for ingested raw files."""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from labdata.ingest.hash import hash_file


class StorageError(RuntimeError):
    """Raised when a raw file cannot be placed safely in managed storage."""


def managed_path(storage_root: Path, content_hash: str, source: Path) -> Path:
    """Return the canonical path for a SHA-256-addressed raw file."""
    # Some format extractors use the extension to select a dialect. Keep it as
    # non-authoritative metadata after the hash; identity remains the SHA-256.
    suffix = "".join(source.suffixes)
    return storage_root / content_hash[:2] / content_hash[2:4] / f"{content_hash}{suffix}"


def store_file(source: Path, storage_root: Path, content_hash: str) -> Path:
    """Atomically copy and verify ``source`` in managed storage.

    Existing content is reused only after its hash is verified. New content is
    copied to a temporary file in the destination directory, fsynced, verified,
    and atomically renamed into place.
    """
    destination = managed_path(storage_root, content_hash, source)
    destination.parent.mkdir(parents=True, exist_ok=True)

    if destination.exists():
        if hash_file(destination) != content_hash:
            raise StorageError(f"managed file failed hash verification: {destination}")
        return destination

    temporary: Path | None = None
    try:
        with source.open("rb") as src, tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=".ingest-", delete=False
        ) as dst:
            temporary = Path(dst.name)
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())

        if hash_file(temporary) != content_hash:
            raise StorageError(f"copied file failed hash verification: {source}")
        os.replace(temporary, destination)
        temporary = None
        return destination
    except OSError as exc:
        raise StorageError(f"cannot store {source}: {exc}") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
