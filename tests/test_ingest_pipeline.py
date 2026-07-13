"""Tests for the ingestion pipeline."""
from __future__ import annotations

import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from labdata.db.models import (
    Instrument,
    RawFile,
    Sample,
)
from labdata.db.session import session_scope
from labdata.ingest.hash import hash_file
from labdata.ingest.pipeline import ingest_file, ingest_path
from labdata.parser_config.loader import load_configs_from_dir


@pytest.fixture
def configs_dir(project_root: Path) -> Path:
    return project_root / "configs" / "parsers"


@pytest.fixture
def configs(configs_dir: Path):
    return load_configs_from_dir(configs_dir)


@pytest.fixture
def isolated_mzml(tiny_mzml_path: Path, tmp_path: Path) -> Path:
    """Copy the fixture mzML to a unique temp path so tests don't collide
    on the unique content_hash constraint."""
    target = tmp_path / "tiny.mzML"
    shutil.copy(tiny_mzml_path, target)
    return target


def test_ingest_file_persists_record(isolated_mzml: Path, configs, clean_db):
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        s.commit()
    assert result.status == "ingested"
    assert result.file_id is not None
    assert result.content_hash is not None

    with session_scope() as s:
        raw = s.get(RawFile, result.file_id)
        assert raw is not None
        assert raw.file_format == "mzML"
        assert raw.original_name == isolated_mzml.name
        stored_path = Path(raw.path)
        assert stored_path.is_file()
        assert stored_path != isolated_mzml
        assert hash_file(stored_path) == result.content_hash
        assert raw.size_bytes > 0
        assert raw.instrument_id is not None
        assert raw.parser_config_id is not None
        assert raw.acquired_at is not None

        keys = {m.key for m in raw.metadata_entries}
        assert {
            "instrument_model",
            "acquired_at",
            "ionization_polarity",
            "ms_level",
            "sample_name",
        } <= keys

        by_key = {m.key: m for m in raw.metadata_entries}
        assert by_key["instrument_model"].value_text == "Q Exactive Plus"
        assert by_key["ms_level"].value_numeric == 1
        assert by_key["acquired_at"].value_datetime is not None
        assert by_key["ionization_polarity"].value_text == "positive"
        assert by_key["instrument_model"].ontology_term_id is not None

        instrument = s.get(Instrument, raw.instrument_id)
        assert instrument.model == "Q Exactive Plus"

        sample = s.query(Sample).filter_by(file_id=raw.id).one()
        assert sample.name == "Sample_42"


def test_ingest_keeps_managed_copy_after_source_is_removed(
    isolated_mzml: Path, configs, clean_db
):
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)

    isolated_mzml.unlink()

    with session_scope() as s:
        raw = s.get(RawFile, result.file_id)
        assert raw is not None
        assert Path(raw.path).is_file()
        assert raw.original_name == "tiny.mzML"


def test_ingest_file_is_idempotent(isolated_mzml: Path, configs, clean_db):
    with session_scope() as s:
        r1 = ingest_file(s, isolated_mzml, configs)
        s.commit()
    assert r1.status == "ingested"

    with session_scope() as s:
        r2 = ingest_file(s, isolated_mzml, configs)
    assert r2.status == "duplicate"
    assert r2.file_id == r1.file_id


def test_concurrent_ingest_creates_one_file(
    isolated_mzml: Path, configs, clean_db
):
    def ingest_once():
        with session_scope() as session:
            return ingest_file(session, isolated_mzml, configs)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: ingest_once(), range(4)))

    assert [result.status for result in results].count("ingested") == 1
    assert [result.status for result in results].count("duplicate") == 3
    with session_scope() as session:
        assert session.query(RawFile).count() == 1


def test_ingest_file_no_config(tmp_path: Path, configs, clean_db):
    unknown = tmp_path / "garbage.bin"
    unknown.write_bytes(b"\x00\x01\x02\x03")
    with session_scope() as s:
        result = ingest_file(s, unknown, configs)
    assert result.status == "no_config"


def test_ingest_path_directory(tmp_path: Path, tiny_mzml_path: Path, configs_dir: Path, clean_db):
    target = tmp_path / "data"
    target.mkdir()
    shutil.copy(tiny_mzml_path, target / "a.mzML")
    shutil.copy(tiny_mzml_path, target / "b.mzML")

    with session_scope() as s:
        results = ingest_path(s, target, configs_dir, recursive=False, pattern="*.mzML")
    statuses = [r.status for r in results]
    # Both files have identical content, so the second is detected as a duplicate.
    assert statuses.count("ingested") == 1
    assert statuses.count("duplicate") == 1


def test_ingest_creates_ontology_link(isolated_mzml: Path, configs, clean_db):
    with session_scope() as s:
        result = ingest_file(s, isolated_mzml, configs)
        s.commit()
    with session_scope() as s:
        raw = s.get(RawFile, result.file_id)
        model_meta = next(m for m in raw.metadata_entries if m.key == "instrument_model")
        assert model_meta.ontology_term is not None
        assert model_meta.ontology_term.ontology == "PSI-MS"
        assert model_meta.ontology_term.term_id == "MS:1000031"
