"""Tests for the ontology browser page and the term-pill update."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.app import create_app

pytestmark = pytest.mark.usefixtures("loaded_ontologies")


@pytest.fixture
def ingested(clean_db, tiny_mzml_path: Path, tmp_path: Path, project_root: Path):
    """Ingest the mzML fixture so there's an ontology-linked file to view."""
    target = tmp_path / "tiny.mzML"
    shutil.copy(tiny_mzml_path, target)
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        r = ingest_file(s, target, configs)
        s.commit()
        return r.file_id


def test_ontology_page_renders(project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/ontology")
        assert r.status_code == 200
        assert "Ontology browser" in r.text
        # Bundled ontologies appear
        assert "PSI-MS" in r.text
        assert "UO" in r.text


def test_ontology_page_filter_by_ontology(project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/ontology?ontology=PSI-MS")
        assert r.status_code == 200
        # The bundled instrument_model term is in PSI-MS
        assert "instrument model" in r.text
        assert "MS:1000031" in r.text
        # UO terms are filtered out
        assert "second" not in r.text  # UO:0000010


def test_ontology_page_focus_highlights_term(project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/ontology?ontology=PSI-MS&focus=MS:1000031")
        assert r.status_code == 200
        assert "<tr" in r.text
        # The focused section should appear at the top
        focus_idx = r.text.find('class="term-focus"')
        list_idx = r.text.find('class="term-list"')
        assert focus_idx > 0
        assert list_idx > 0
        assert focus_idx < list_idx


def test_file_detail_ontology_pill_shows_label(ingested, project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{ingested}")
        assert r.status_code == 200
        # The label appears inline, not just in title attribute
        assert "instrument model" in r.text
        # Term ID uses the full PSI-MS accession format
        assert "MS:1000031" in r.text
        # details/summary element wraps the pill
        assert '<details class="term-details">' in r.text
        # Definition shows in the popover content
        assert "mass spectrometer" in r.text


def test_ontology_nav_link_present():
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert 'href="/ontology"' in r.text
