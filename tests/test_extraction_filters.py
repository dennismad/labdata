"""Extraction-value search filter tests."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from labdata.db.models import Extraction
from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.app import create_app


@pytest.fixture
def extraction_client(clean_db, tiny_mzml_path: Path, tmp_path: Path, project_root: Path):
    source = tmp_path / "range-filter.mzML"
    shutil.copy(tiny_mzml_path, source)
    configs = load_configs_from_dir(project_root / "configs/parsers")
    with session_scope() as session:
        result = ingest_file(session, source, configs)
        session.commit()
        assert result.file_id is not None
        file_id = result.file_id
    with TestClient(create_app()) as client:
        yield client, file_id


def test_search_page_renders_and_preserves_extraction_range(extraction_client):
    client, _ = extraction_client
    response = client.get("/?metric=spectra&metric_min=1&metric_max=5")

    assert response.status_code == 200
    assert 'name="metric"' in response.text
    assert 'value="spectra" selected' in response.text
    assert 'name="metric_min" step="any" value="1.0"' in response.text
    assert 'name="metric_max" step="any" value="5.0"' in response.text
    assert "Q Exactive Plus" in response.text


def test_search_filters_by_inclusive_extraction_range(extraction_client):
    client, _ = extraction_client

    assert "Q Exactive Plus" in client.get("/?metric=spectra&metric_min=1").text
    assert "Q Exactive Plus" in client.get("/?metric=spectra&metric_max=1").text
    assert "No files match" in client.get("/?metric=spectra&metric_min=2").text
    assert "No files match" in client.get("/?metric=spectra&metric_max=0").text


def test_metric_without_bounds_filters_to_files_with_that_metric(extraction_client):
    client, _ = extraction_client

    assert "Q Exactive Plus" in client.get("/?metric=spectra").text
    assert "No files match" in client.get("/?metric=flow_events").text


def test_partial_search_applies_extraction_range(extraction_client):
    client, _ = extraction_client

    included = client.get("/search/partial?metric=spectra&metric_min=1")
    excluded = client.get("/search/partial?metric=spectra&metric_min=2")
    assert included.status_code == 200
    assert "Q Exactive Plus" in included.text
    assert "No files match" in excluded.text


def test_search_range_uses_latest_extractor_version(extraction_client):
    client, file_id = extraction_client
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

    assert "Q Exactive Plus" in client.get("/?metric=spectra&metric_min=50").text
    assert "No files match" in client.get("/?metric=spectra&metric_max=50").text


@pytest.mark.parametrize(
    "query",
    [
        "metric=unknown",
        "metric_min=1",
        "metric=spectra&metric_min=2&metric_max=1",
        "metric=spectra&metric_min=nan",
        "metric=spectra&metric_max=inf",
    ],
)
def test_search_rejects_invalid_extraction_ranges(extraction_client, query: str):
    client, _ = extraction_client
    assert client.get(f"/?{query}").status_code == 422
    assert client.get(f"/search/partial?{query}").status_code == 422
