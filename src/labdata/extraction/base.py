"""Extractor base class and runner.

An ``Extractor`` is a small class that turns a raw data file into a JSONB
summary blob. It's registered against one or more ``file_format`` values
(via the ``file_formats`` class attribute) and invoked by the ingest
pipeline (or the ``labdata extract`` command) after the file has been
committed.

Subclass and override:

- ``name``      — short identifier, e.g. ``"spectrum_stats"``
- ``version``   — bump when the shape of ``data`` changes
- ``file_formats`` — list of file formats this extractor applies to
- ``extract(path)`` — return a dict that becomes the JSONB payload
- ``headline(data)`` — return a short string for the search Summary column

The default ``applies_to`` and the registry wiring take care of the rest.
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql import func

from labdata.db.models import Extraction, RawFile

if TYPE_CHECKING:
    pass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExtractionOutcome:
    """Structured result for one extractor invocation."""

    extractor: str
    version: int
    status: Literal["written", "failed"]
    headline: str | None = None
    error: str | None = None
    row: Extraction | None = None


class Extractor(ABC):
    """Base class for extractors. Subclass and override the hooks."""

    #: Short identifier; appears in the URL and the DB.
    name: ClassVar[str] = ""
    #: Bump when ``extract()``'s return shape changes. Old data is kept.
    version: ClassVar[int] = 1
    #: File formats this extractor applies to. The registry uses this to
    #: pick which extractors to run for a given file.
    file_formats: ClassVar[list[str]] = []

    def applies_to(self, file_format: str) -> bool:
        return file_format in self.file_formats

    @abstractmethod
    def extract(self, path: Path) -> dict[str, Any]:
        """Compute the extraction payload for ``path``. Pure function."""

    def headline(self, data: dict[str, Any]) -> str:
        """Short one-line summary for the search results page.

        Default: empty string. Override to provide a per-extractor
        headline; the data is the dict returned by ``extract()``.
        """
        return ""


def run_extractors(
    session: Session,
    raw_file: RawFile,
    path: Path,
    extractors: list[Extractor],
) -> list[ExtractionOutcome]:
    """Run a list of extractors against ``path`` and persist results.

    - ``Extractor.version`` is the payload schema/code version.
    - A rerun of the same version updates data and ``computed_at`` in place.
    - Exceptions are logged and swallowed so a broken extractor doesn't
      poison the rest of the pipeline.
    """
    results: list[ExtractionOutcome] = []
    for extractor in extractors:
        started = time.perf_counter()
        version = extractor.version
        try:
            data = extractor.extract(path)
        except Exception as exc:
            log.exception(
                "extractor %s failed for %s", extractor.name, path
            )
            results.append(
                ExtractionOutcome(
                    extractor=extractor.name,
                    version=version,
                    status="failed",
                    error=str(exc),
                )
            )
            log.info(
                "extractor complete",
                extra={
                    "file_name": path.name,
                    "extractor": extractor.name,
                    "outcome": "failed",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            continue

        headline: str | None
        headline_error: str | None
        try:
            headline = extractor.headline(data) or None
        except Exception as exc:
            log.exception("extractor %s.headline() failed", extractor.name)
            headline = None
            headline_error = str(exc)
        else:
            headline_error = None

        try:
            with session.begin_nested():
                statement = (
                    insert(Extraction)
                    .values(
                        file_id=raw_file.id,
                        extractor=extractor.name,
                        version=version,
                        headline=headline,
                        data=data,
                    )
                    .on_conflict_do_update(
                        constraint="uq_extractions_file_ext_ver",
                        set_={
                            "data": data,
                            "headline": headline,
                            "computed_at": func.now(),
                        },
                    )
                    .returning(Extraction.id)
                )
                row_id = session.execute(statement).scalar_one()
                row = session.get(Extraction, row_id)
                if row is None:  # defensive: RETURNING always identifies a row
                    raise RuntimeError("extraction upsert returned no ORM row")
        except SQLAlchemyError as exc:
            log.exception("could not persist extractor %s", extractor.name)
            results.append(
                ExtractionOutcome(
                    extractor=extractor.name,
                    version=version,
                    status="failed",
                    headline=headline,
                    error=f"database error: {exc}",
                )
            )
            continue
        results.append(
            ExtractionOutcome(
                extractor=extractor.name,
                version=version,
                status="written",
                headline=headline,
                error=f"headline error: {headline_error}" if headline_error else None,
                row=row,
            )
        )
        log.info(
            "extractor complete",
                extra={
                    "file_name": path.name,
                    "extractor": extractor.name,
                "outcome": "written",
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
    return results
