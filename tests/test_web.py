"""End-to-end web tests using FastAPI's TestClient."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.app import create_app


@pytest.fixture
def client(clean_db, tiny_mzml_path: Path, tmp_path: Path, project_root: Path):
    """Build a TestClient with a freshly-ingested file."""
    # Copy the fixture to a stable path the test can reference
    stable = tmp_path / "stable.mzML"
    shutil.copy(tiny_mzml_path, stable)
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        result = ingest_file(s, stable, configs)
        s.commit()
        file_id = result.file_id
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client, file_id, stable


def test_search_page_renders(client):
    test_client, _, _ = client
    response = test_client.get("/")
    assert response.status_code == 200
    assert "LabData" in response.text
    assert "Q Exactive Plus" in response.text


def test_search_filters_by_query(client):
    test_client, _, _ = client
    response = test_client.get("/?q=Exactive")
    assert response.status_code == 200
    assert "Q Exactive Plus" in response.text


def test_search_no_match(client):
    test_client, _, _ = client
    response = test_client.get("/?q=NonexistentValue123")
    assert response.status_code == 200
    assert "No files match" in response.text


def test_search_partial_endpoint(client):
    test_client, _, _ = client
    response = test_client.get("/search/partial")
    assert response.status_code == 200
    assert "results-table" in response.text


def test_file_detail_page(client):
    test_client, file_id, _ = client
    response = test_client.get(f"/files/{file_id}")
    assert response.status_code == 200
    assert "Q Exactive Plus" in response.text
    assert "Sample_42" in response.text
    assert "PSI-MS:1000031" in response.text


def test_file_detail_404(client):
    test_client, _, _ = client
    response = test_client.get("/files/99999")
    assert response.status_code == 404


def test_file_download(client):
    test_client, file_id, original_path = client
    response = test_client.get(f"/files/{file_id}/download")
    assert response.status_code == 200
    assert int(response.headers["content-length"]) == original_path.stat().st_size
    assert response.content[:5] == b"<?xml"
