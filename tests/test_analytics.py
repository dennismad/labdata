"""Cross-file analytics query and dashboard tests."""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from labdata.db.models import Extraction
from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.analytics import analytics_snapshot
from labdata.web.app import create_app


def _ingest_fixture(tmp_path: Path, project_root: Path, name: str) -> int:
    source = tmp_path / name
    shutil.copy(project_root / "tests/fixtures" / name, source)
    configs = load_configs_from_dir(project_root / "configs/parsers")
    with session_scope() as session:
        result = ingest_file(session, source, configs)
        session.commit()
        assert result.file_id is not None
        return result.file_id


def test_empty_analytics_dashboard(clean_db):
    with session_scope() as session:
        snapshot = analytics_snapshot(session)
        assert snapshot.catalog.total_files == 0
        assert snapshot.catalog.total_bytes == 0
        assert snapshot.formats == []
        assert snapshot.metrics == []

    with TestClient(create_app()) as client:
        response = client.get("/analytics")
        assert response.status_code == 200
        assert "Ingest files to populate cross-file analytics" in response.text


def test_analytics_aggregates_files_formats_and_metrics(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest_fixture(tmp_path, project_root, "tiny.mzML")
    _ingest_fixture(tmp_path, project_root, "tiny.mgf")

    with session_scope() as session:
        snapshot = analytics_snapshot(session)

    assert snapshot.catalog.total_files == 2
    assert snapshot.catalog.total_bytes > 0
    assert snapshot.catalog.files_with_extractions == 2
    assert snapshot.catalog.format_count == 2
    assert {row.label: row.file_count for row in snapshot.formats} == {
        "MGF": 1,
        "mzML": 1,
    }
    metrics = {metric.label: metric for metric in snapshot.metrics}
    assert metrics["Spectra"].total == 1
    assert metrics["Spectra"].id == "spectra"
    assert metrics["Spectra"].file_count == 1
    assert metrics["MGF peaks"].total > 0


def test_analytics_uses_latest_extractor_version(
    clean_db, tmp_path: Path, project_root: Path
):
    file_id = _ingest_fixture(tmp_path, project_root, "tiny.mzML")
    with session_scope() as session:
        session.add(
            Extraction(
                file_id=file_id,
                extractor="spectrum_stats",
                version=2,
                headline="99 spectra",
                data={"spectrum_count": 99},
            )
        )
        session.commit()
        snapshot = analytics_snapshot(session)

    spectra = next(metric for metric in snapshot.metrics if metric.label == "Spectra")
    assert spectra.file_count == 1
    assert spectra.total == 99
    assert spectra.minimum == 99
    assert spectra.maximum == 99


def test_populated_analytics_page_and_navigation(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest_fixture(tmp_path, project_root, "tiny.mzML")
    with TestClient(create_app()) as client:
        response = client.get("/analytics")
        assert response.status_code == 200
        assert "Cross-file analytics" in response.text
        assert "Spectra" in response.text
        assert 'href="/?metric=spectra"' in response.text
        assert "mzML" in response.text

        search = client.get("/")
        assert 'href="/analytics"' in search.text
