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
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from sqlalchemy.orm import Session

from labdata.db.models import Extraction, RawFile

if TYPE_CHECKING:
    pass

log = logging.getLogger(__name__)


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
    *,
    bump: bool = False,
) -> list[Extraction]:
    """Run a list of extractors against ``path`` and persist results.

    - If ``bump`` is False, an existing row with the same
      (file_id, extractor, version) is overwritten in place.
    - If ``bump`` is True, the extractor's ``version`` attribute is
      incremented on every call and a new row is inserted.
    - Exceptions are logged and swallowed so a broken extractor doesn't
      poison the rest of the pipeline.
    """
    results: list[Extraction] = []
    for extractor in extractors:
        try:
            data = extractor.extract(path)
        except Exception:
            log.exception(
                "extractor %s failed for %s", extractor.name, path
            )
            continue

        version = extractor.version + 1 if bump else extractor.version
        try:
            headline = extractor.headline(data) or None
        except Exception:
            log.exception("extractor %s.headline() failed", extractor.name)
            headline = None

        existing = (
            session.query(Extraction)
            .filter_by(
                file_id=raw_file.id,
                extractor=extractor.name,
                version=version,
            )
            .one_or_none()
        )
        if existing is not None:
            existing.data = data
            existing.headline = headline
            results.append(existing)
        else:
            row = Extraction(
                file_id=raw_file.id,
                extractor=extractor.name,
                version=version,
                headline=headline,
                data=data,
            )
            session.add(row)
            results.append(row)
    session.flush()
    return results
