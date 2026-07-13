"""Tests for the extraction framework (registry, runner, CLI command).

Phase 1: framework only, no concrete extractors shipped yet. The tests
register a couple of in-process test extractors to exercise the wiring.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

import pytest
from typer.testing import CliRunner

from labdata.cli import app as cli_app
from labdata.db.models import Extraction, RawFile
from labdata.db.session import session_scope
from labdata.extraction import (
    Extractor,
    available_extractors,
    get_extractors,
    register,
    reset,
)
from labdata.extraction.base import run_extractors
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir


class _ByteCountExtractor(Extractor):
    """Counts the bytes in the file and reports them as the headline."""

    name = "byte_count"
    version = 1
    file_formats = ["mzML"]

    def extract(self, path: Path) -> dict:
        return {"bytes": path.stat().st_size}

    def headline(self, data: dict) -> str:
        return f"{data['bytes']} B"


class _NoHeadlineExtractor(Extractor):
    """Extractor that doesn't override headline (default returns '')."""

    name = "no_headline"
    version = 1
    file_formats = ["mzML"]

    def extract(self, path: Path) -> dict:
        return {"ok": True}


class _BrokenExtractor(Extractor):
    name = "broken"
    file_formats = ["mzML"]

    def extract(self, path: Path) -> dict:
        raise RuntimeError("intentional")


@pytest.fixture(autouse=True)
def _clean_registry():
    """Save the global registry, isolate this test module to the two test
    extractors, then restore the registry on teardown.

    This avoids the trap of clearing built-in extractors that other
    test modules (e.g. test_extractors.py) rely on.
    """
    from labdata.extraction.registry import _REGISTRY

    snapshot = {fmt: list(exts) for fmt, exts in _REGISTRY.items()}
    reset()
    register(_ByteCountExtractor())
    register(_NoHeadlineExtractor())
    yield
    _REGISTRY.clear()
    _REGISTRY.update(snapshot)


# Registry -----------------------------------------------------------------


def test_register_via_call_appears_in_available():
    exts = available_extractors()
    names = [e.name for e in exts]
    assert "byte_count" in names
    assert "no_headline" in names
    # Sorted alphabetically
    assert names == sorted(names)


def test_register_rejects_missing_name():
    class _Bad(Extractor):
        name: ClassVar[str] = ""
        file_formats: ClassVar[list[str]] = ["mzML"]

        def extract(self, path: Path) -> dict:
            return {}

    with pytest.raises(ValueError, match="name"):
        register(_Bad())


def test_register_rejects_no_file_formats():
    class _Bad(Extractor):
        name: ClassVar[str] = "bad"
        file_formats: ClassVar[list[str]] = []

        def extract(self, path: Path) -> dict:
            return {}

    with pytest.raises(ValueError, match="file_formats"):
        register(_Bad())


def test_get_extractors_filters_by_format():
    assert len(get_extractors("mzML")) == 2
    assert get_extractors("mzXML") == []


# Runner -------------------------------------------------------------------


def test_run_extractors_persists_rows(isolated_mzml: Path, project_root: Path):
    """The runner should upsert Extraction rows for the file."""
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        s.flush()
        raw = s.get(RawFile, result.file_id)
        run_extractors(s, raw, isolated_mzml, get_extractors("mzML"))
        s.commit()
    with session_scope() as s:
        rows = s.query(Extraction).filter_by(file_id=result.file_id).all()
    assert len(rows) == 2
    by_ext = {r.extractor: r for r in rows}
    assert by_ext["byte_count"].data == {"bytes": isolated_mzml.stat().st_size}
    assert by_ext["byte_count"].headline == f"{isolated_mzml.stat().st_size} B"
    assert by_ext["no_headline"].headline is None


def test_run_extractors_idempotent_in_place(isolated_mzml: Path, project_root: Path):
    """Running twice with the same version overwrites the existing row."""
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        s.flush()
        raw = s.get(RawFile, result.file_id)
        for _ in range(2):
            run_extractors(s, raw, isolated_mzml, get_extractors("mzML"))
        s.commit()
    with session_scope() as s:
        rows = s.query(Extraction).filter_by(file_id=result.file_id).all()
    assert len(rows) == 2
    assert {r.version for r in rows} == {1}


def test_run_extractors_rerun_refreshes_same_schema_version(
    isolated_mzml: Path, project_root: Path
):
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    old_time = datetime(2000, 1, 1, tzinfo=UTC)
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        s.flush()
        raw = s.get(RawFile, result.file_id)
        run_extractors(s, raw, isolated_mzml, get_extractors("mzML"))
        s.query(Extraction).filter_by(file_id=result.file_id).update(
            {Extraction.computed_at: old_time}
        )
        run_extractors(s, raw, isolated_mzml, get_extractors("mzML"))
        s.commit()
    with session_scope() as s:
        rows = s.query(Extraction).filter_by(file_id=result.file_id).all()
    assert len(rows) == 2
    assert {row.version for row in rows} == {1}
    assert all(row.computed_at > old_time for row in rows)


def test_run_extractors_swallows_exceptions(
    isolated_mzml: Path, project_root: Path, clean_db
):
    """A broken extractor must not poison the rest of the pipeline."""
    register(_BrokenExtractor())
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        assert result.status == "ingested_with_errors"
        assert any(
            outcome.extractor == "broken" and outcome.status == "failed"
            for outcome in result.extraction_outcomes
        )
        s.flush()
        raw = s.get(RawFile, result.file_id)
        # Should not raise; the broken extractor is logged and skipped.
        run_extractors(s, raw, isolated_mzml, get_extractors("mzML"))
        s.commit()
    with session_scope() as s:
        rows = s.query(Extraction).filter_by(file_id=result.file_id).all()
    # The good extractors ran; the broken one was skipped.
    assert {r.extractor for r in rows} == {"byte_count", "no_headline"}


# CLI tests ----------------------------------------------------------------


def test_extract_list_cli():
    runner = CliRunner()
    result = runner.invoke(cli_app, ["extract", "list"])
    assert result.exit_code == 0
    assert "byte_count" in result.stdout


def test_extract_run_cli_by_file_id(isolated_mzml: Path, project_root: Path):
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        r = ingest_file(s, isolated_mzml, configs)
        s.commit()
        file_id = r.file_id
    # Ingest already ran extractors; clear so the CLI run writes fresh rows.
    with session_scope() as s:
        s.query(Extraction).filter_by(file_id=file_id).delete()
        s.commit()

    runner = CliRunner()
    result = runner.invoke(cli_app, ["extract", "run", str(file_id)])
    assert result.exit_code == 0, result.stdout
    assert "byte_count" in result.stdout
    with session_scope() as s:
        row = s.query(Extraction).filter_by(
            file_id=file_id, extractor="byte_count"
        ).one()
    assert row.extractor == "byte_count"


def test_extract_run_requires_target(clean_db):
    runner = CliRunner()
    result = runner.invoke(cli_app, ["extract", "run"])
    assert result.exit_code != 0
