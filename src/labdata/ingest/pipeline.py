"""Ingestion pipeline: detect -> hash -> parse -> enrich -> persist."""
from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from labdata.config.settings import get_settings
from labdata.db.models import (
    FileMetadata,
    Instrument,
    OntologyTerm,
    ParserConfig,
    RawFile,
    Sample,
)
from labdata.ingest.detect import find_matching_config
from labdata.ingest.hash import hash_file
from labdata.ingest.storage import StorageError, store_file
from labdata.ontology.loader import get_or_create_term
from labdata.parser_config.loader import load_configs_from_dir
from labdata.parser_config.schema import ExtractedValue, ParserConfigSpec
from labdata.parsers.registry import get_parser

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from labdata.extraction.base import ExtractionOutcome


IngestStatus = Literal[
    "ingested", "ingested_with_errors", "duplicate", "no_config", "error"
]


@dataclass
class IngestResult:
    """Outcome of ingesting one file. Returned by ``ingest_file``."""

    path: Path
    status: IngestStatus
    file_id: int | None = None
    content_hash: str | None = None
    config_id: str | None = None
    values: list[ExtractedValue] = field(default_factory=list)
    error: str | None = None
    skipped_reason: str | None = None
    extraction_outcomes: list[ExtractionOutcome] = field(default_factory=list)
    duration_ms: float | None = None


def ingest_file(
    session: Session,
    path: Path,
    configs: dict[str, ParserConfigSpec],
    *,
    run_extractions: bool = True,
) -> IngestResult:
    """Ingest one file and emit a structured completion event."""
    started = time.perf_counter()
    ingest_id = uuid.uuid4().hex
    result = _ingest_file(
        session, path, configs, run_extractions=run_extractions
    )
    result.duration_ms = round((time.perf_counter() - started) * 1000, 2)
    try:
        size_bytes = path.stat().st_size
    except OSError:
        size_bytes = None
    log.info(
        "ingest complete",
        extra={
            "ingest_id": ingest_id,
            "file_name": path.name,
            "size_bytes": size_bytes,
            "outcome": result.status,
            "duration_ms": result.duration_ms,
        },
    )
    return result


def _ingest_file(
    session: Session,
    path: Path,
    configs: dict[str, ParserConfigSpec],
    *,
    run_extractions: bool = True,
) -> IngestResult:
    """Ingest a single file into the database.

    - Computes content hash; if seen, returns "duplicate".
    - Detects parser config; if no match, returns "no_config".
    - Parses, persists RawFile, FileMetadata, OntologyTerm, Sample, Instrument.
    - If ``run_extractions`` is True (default), runs registered extractors
      for the detected file format and persists the JSONB payload.
    - Returns an IngestResult.
    """
    try:
        content_hash = hash_file(path)
    except OSError as e:
        return IngestResult(path, "error", error=f"cannot read: {e}")

    existing = session.query(RawFile).filter_by(content_hash=content_hash).one_or_none()
    if existing is not None:
        return IngestResult(
            path,
            "duplicate",
            file_id=existing.id,
            content_hash=content_hash,
        )

    config = find_matching_config(configs, path)
    if config is None:
        return IngestResult(
            path,
            "no_config",
            content_hash=content_hash,
            skipped_reason="no parser config matched the file",
        )

    parser = get_parser(config.format_parser)
    try:
        values = parser.extract(path, config)
    except Exception as e:  # parser errors should not poison the rest of the run
        log.exception("parser failed for %s", path)
        return IngestResult(
            path,
            "error",
            content_hash=content_hash,
            config_id=config.id,
            error=f"parser error: {e}",
        )

    try:
        stored_path = store_file(path, get_settings().storage_root, content_hash)
    except StorageError as e:
        log.exception("managed storage failed for %s", path)
        return IngestResult(
            path,
            "error",
            content_hash=content_hash,
            config_id=config.id,
            error=f"storage error: {e}",
        )

    try:
        with session.begin_nested():
            raw_file, created = _persist(
                session,
                path=stored_path,
                original_name=path.name,
                content_hash=content_hash,
                config=config,
                values=values,
            )
    except SQLAlchemyError as e:
        log.exception("persistence failed for %s", path)
        return IngestResult(
            path,
            "error",
            content_hash=content_hash,
            config_id=config.id,
            error=f"database error: {e}",
        )

    if not created:
        return IngestResult(
            path,
            "duplicate",
            file_id=raw_file.id,
            content_hash=content_hash,
            config_id=config.id,
        )

    extraction_outcomes: list[ExtractionOutcome] = []
    if run_extractions:
        try:
            from labdata.extraction import get_extractors
            from labdata.extraction.base import run_extractors

            applicable = get_extractors(config.format)
            if applicable:
                extraction_outcomes = run_extractors(
                    session, raw_file, stored_path, applicable
                )
        except Exception as e:
            log.exception("extraction phase failed for %s", path)
            from labdata.extraction.base import ExtractionOutcome

            extraction_outcomes = [
                ExtractionOutcome(
                    extractor="extraction_phase",
                    version=0,
                    status="failed",
                    error=str(e),
                )
            ]
    status: IngestStatus = (
        "ingested_with_errors"
        if any(outcome.status == "failed" for outcome in extraction_outcomes)
        else "ingested"
    )
    return IngestResult(
        path,
        status,
        file_id=raw_file.id,
        content_hash=content_hash,
        config_id=config.id,
        values=values,
        extraction_outcomes=extraction_outcomes,
    )


def _persist(
    session: Session,
    *,
    path: Path,
    original_name: str,
    content_hash: str,
    config: ParserConfigSpec,
    values: list[ExtractedValue],
) -> tuple[RawFile, bool]:
    parser_config_row = _get_or_create_parser_config_row(session, config)
    instrument_row = _get_or_create_instrument(session, values)
    acquired_at = _find_acquired_at(values)

    statement = (
        insert(RawFile)
        .values(
            path=str(path),
            original_name=original_name,
            content_hash=content_hash,
            size_bytes=path.stat().st_size,
            file_format=config.format,
            instrument_id=instrument_row.id if instrument_row else None,
            parser_config_id=parser_config_row.id,
            acquired_at=acquired_at,
        )
        .on_conflict_do_nothing(index_elements=[RawFile.content_hash])
        .returning(RawFile.id)
    )
    raw_file_id = session.execute(statement).scalar_one_or_none()
    if raw_file_id is None:
        existing = session.query(RawFile).filter_by(content_hash=content_hash).one()
        return existing, False
    raw_file = session.get(RawFile, raw_file_id)
    if raw_file is None:  # defensive: RETURNING always identifies a row
        raise RuntimeError("raw-file upsert returned no ORM row")

    sample_name = _find_first_text(values, "sample_name")
    if sample_name:
        session.add(
            Sample(
                file_id=raw_file.id,
                name=sample_name,
                properties={},
            )
        )

    for value in values:
        term_row = _ontology_term_for(session, value)
        session.add(
            FileMetadata(
                file_id=raw_file.id,
                key=value.key,
                value_text=_text_for(value),
                value_numeric=_numeric_for(value),
                value_datetime=_datetime_for(value),
                ontology_term_id=term_row.id if term_row else None,
            )
        )
    session.flush()
    return raw_file, True


def _text_for(v: ExtractedValue) -> str | None:
    return v.value if isinstance(v.value, str) else None


def _numeric_for(v: ExtractedValue) -> float | int | None:
    return v.value if isinstance(v.value, (int, float)) and not isinstance(v.value, bool) else None


def _datetime_for(v: ExtractedValue) -> datetime | None:
    return v.value if isinstance(v.value, datetime) else None


def _ontology_term_for(session: Session, value: ExtractedValue) -> OntologyTerm | None:
    """Map an extracted value's ontology_term to an OntologyTerm row.

    ``value.ontology_term`` is the full ``ONTOLOGY:TERM_ID`` string from
    the parser config (e.g. ``PSI-MS:1000031``). The DB stores the
    ontology name and the term accession as separate fields.
    """
    if not value.ontology_term:
        return None
    if ":" not in value.ontology_term:
        return None
    ontology, term_id = value.ontology_term.split(":", 1)
    if not ontology or not term_id:
        return None
    return get_or_create_term(
        session,
        ontology=ontology,
        term_id=term_id,
        label=value.key,
    )


def _get_or_create_parser_config_row(
    session: Session, config: ParserConfigSpec
) -> ParserConfig:
    statement = (
        insert(ParserConfig)
        .values(
            name=config.id,
            format=config.format,
            format_parser=config.format_parser,
            detection_json=config.detection.model_dump(),
            config_json={"fields": [f.model_dump() for f in config.fields]},
            version=config.version,
        )
        .on_conflict_do_nothing(constraint="uq_parser_configs_name_version")
        .returning(ParserConfig.id)
    )
    row_id = session.execute(statement).scalar_one_or_none()
    if row_id is not None:
        row = session.get(ParserConfig, row_id)
        if row is not None:
            return row
    return session.query(ParserConfig).filter_by(name=config.id, version=config.version).one()


def _get_or_create_instrument(
    session: Session, values: list[ExtractedValue]
) -> Instrument | None:
    by_key = {v.key: v for v in values}
    model = by_key.get("instrument_model")
    if model is None:
        return None
    statement = (
        insert(Instrument)
        .values(vendor="unknown", model=str(model.value))
        .on_conflict_do_nothing(constraint="uq_instruments_vendor_model")
        .returning(Instrument.id)
    )
    row_id = session.execute(statement).scalar_one_or_none()
    if row_id is not None:
        row = session.get(Instrument, row_id)
        if row is not None:
            return row
    return session.query(Instrument).filter_by(vendor="unknown", model=str(model.value)).one()


def _find_acquired_at(values: list[ExtractedValue]) -> datetime | None:
    for v in values:
        if v.key == "acquired_at" and isinstance(v.value, datetime):
            return v.value
    return None


def _find_first_text(values: list[ExtractedValue], key: str) -> str | None:
    for v in values:
        if v.key == key and isinstance(v.value, str):
            return v.value
    return None


def ingest_path(
    session: Session,
    path: Path,
    configs_dir: Path,
    *,
    recursive: bool = True,
    pattern: str = "*",
    run_extractions: bool = True,
) -> list[IngestResult]:
    """Ingest a single file or every matching file in a directory."""
    configs = load_configs_from_dir(configs_dir)
    results: list[IngestResult] = []
    if path.is_file():
        results.append(
            ingest_file(session, path, configs, run_extractions=run_extractions)
        )
    elif path.is_dir():
        iterator = path.rglob(pattern) if recursive else path.glob(pattern)
        for p in sorted(iterator):
            if p.is_file():
                results.append(
                    ingest_file(session, p, configs, run_extractions=run_extractions)
                )
    return results
