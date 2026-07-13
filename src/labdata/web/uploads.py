"""Safe staging for browser-uploaded raw files."""
from __future__ import annotations

import os
import shutil
import uuid
from contextlib import suppress
from pathlib import Path, PurePosixPath
from typing import BinaryIO


class UploadTooLargeError(ValueError):
    """Raised when an upload exceeds its configured byte limit."""


def safe_upload_name(filename: str | None) -> str:
    """Return a path-free upload name suitable for format detection."""
    normalized = (filename or "").replace("\\", "/")
    name = PurePosixPath(normalized).name
    if name in {"", ".", ".."} or "\x00" in name:
        raise ValueError("The uploaded file must have a valid filename")
    return name


def stage_upload(
    source: BinaryIO,
    filename: str | None,
    storage_root: Path,
    max_bytes: int,
) -> Path:
    """Stream an upload into a private, stable staging directory."""
    name = safe_upload_name(filename)
    staging_dir = storage_root / ".uploads" / uuid.uuid4().hex
    staging_dir.mkdir(parents=True, exist_ok=False)
    destination = staging_dir / name
    written = 0
    try:
        with destination.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                written += len(chunk)
                if written > max_bytes:
                    raise UploadTooLargeError(
                        f"Upload exceeds the {max_bytes}-byte limit"
                    )
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        return destination
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def discard_staged_upload(path: Path, storage_root: Path) -> None:
    """Remove a successfully archived upload and its private directory."""
    uploads_root = (storage_root / ".uploads").resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(uploads_root):
        return
    resolved.unlink(missing_ok=True)
    with suppress(OSError):
        resolved.parent.rmdir()
