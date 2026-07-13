"""Persistent ingestion-run tracking and retry workflows."""
from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from labdata.db.models import IngestionItem, IngestionRun
from labdata.ingest.pipeline import IngestResult, ingest_file
from labdata.parser_config.loader import load_configs_from_dir

log = logging.getLogger(__name__)


def ingest_path_tracked(
    session: Session,
    path: Path,
    configs_dir: Path,
    *,
    recursive: bool = True,
    pattern: str = "*",
    run_extractions: bool = True,
) -> tuple[IngestionRun, list[IngestResult]]:
    """Ingest a path while committing a durable run and item history."""
    if path.is_file():
        paths: Iterable[Path] = [path]
        source_type = "file"
    elif path.is_dir():
        paths = path.rglob(pattern) if recursive else path.glob(pattern)
        source_type = "directory"
    else:
        paths = []
        source_type = "missing"

    candidates = [candidate for candidate in sorted(paths) if candidate.is_file()]
    return _track_paths(
        session,
        candidates,
        configs_dir,
        source=str(path),
        source_type=source_type,
        pattern=pattern,
        recursive=recursive,
        run_extractions=run_extractions,
    )


def retry_item_tracked(
    session: Session,
    item: IngestionItem,
    configs_dir: Path,
) -> tuple[IngestionRun, list[IngestResult]]:
    """Retry one historical item as a new linked ingestion run."""
    source = Path(item.source_path)
    return _track_paths(
        session,
        [source],
        configs_dir,
        source=str(source),
        source_type="retry",
        pattern="*",
        recursive=False,
        run_extractions=True,
        retry_of_id=item.id,
    )


def ingest_uploaded_files_tracked(
    session: Session,
    uploads: list[tuple[Path, str]],
    configs_dir: Path,
    *,
    run_extractions: bool = True,
) -> tuple[IngestionRun, list[IngestResult]]:
    """Ingest staged browser uploads as one consolidated tracked run."""
    source = (
        uploads[0][1]
        if len(uploads) == 1
        else f"{len(uploads)} browser-uploaded files"
    )
    return _track_paths(
        session,
        [path for path, _ in uploads],
        configs_dir,
        source=source,
        source_type="upload",
        pattern="*",
        recursive=False,
        run_extractions=run_extractions,
    )


def _track_paths(
    session: Session,
    paths: list[Path],
    configs_dir: Path,
    *,
    source: str,
    source_type: str,
    pattern: str,
    recursive: bool,
    run_extractions: bool,
    retry_of_id: int | None = None,
) -> tuple[IngestionRun, list[IngestResult]]:
    configs = load_configs_from_dir(configs_dir)
    run = IngestionRun(
        source=source,
        source_type=source_type,
        pattern=pattern,
        recursive=recursive,
        run_extractions=run_extractions,
        status="running",
        total_count=len(paths),
    )
    session.add(run)
    session.commit()

    results: list[IngestResult] = []
    for path in paths:
        try:
            result = ingest_file(
                session, path, configs, run_extractions=run_extractions
            )
        except Exception as exc:
            session.rollback()
            log.exception("unhandled tracked ingestion failure for %s", path)
            result = IngestResult(path, "error", error=f"unhandled error: {exc}")

        source_path = result.path
        if result.file_id is not None:
            from labdata.db.models import RawFile

            raw_file = session.get(RawFile, result.file_id)
            if raw_file is not None:
                source_path = Path(raw_file.path)
        item = _item_from_result(
            run.id,
            result,
            source_path=source_path,
            retry_of_id=retry_of_id,
        )
        session.add(item)
        _increment_counts(run, result)
        session.commit()
        results.append(result)

    run.completed_at = datetime.now(UTC)
    run.status = "completed_with_errors" if run.error_count else "completed"
    session.commit()
    return run, results


def _item_from_result(
    run_id: int,
    result: IngestResult,
    *,
    source_path: Path,
    retry_of_id: int | None,
) -> IngestionItem:
    outcomes = [
        {
            "extractor": outcome.extractor,
            "version": outcome.version,
            "status": outcome.status,
            "headline": outcome.headline,
            "error": outcome.error,
        }
        for outcome in result.extraction_outcomes
    ]
    return IngestionItem(
        run_id=run_id,
        file_id=result.file_id,
        retry_of_id=retry_of_id,
        source_path=str(source_path),
        status=result.status,
        content_hash=result.content_hash,
        config_id=result.config_id,
        error=result.error,
        skipped_reason=result.skipped_reason,
        extraction_outcomes=outcomes,
        duration_ms=result.duration_ms,
    )


def _increment_counts(run: IngestionRun, result: IngestResult) -> None:
    if result.status in {"ingested", "ingested_with_errors"}:
        run.ingested_count += 1
    if result.status == "duplicate":
        run.duplicate_count += 1
    if result.status == "no_config":
        run.skipped_count += 1
    if result.status in {"error", "ingested_with_errors"}:
        run.error_count += 1
