"""End-to-end tests: ingest each format, search, view, download."""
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
def two_ingested(clean_db, tiny_mzml_path: Path, tiny_mzxml_path: Path, tmp_path: Path, project_root: Path):
    """Ingest one mzML and one mzXML into a clean DB."""
    mzml = tmp_path / "a.mzML"
    shutil.copy(tiny_mzml_path, mzml)
    mzxml = tmp_path / "b.mzXML"
    shutil.copy(tiny_mzxml_path, mzxml)
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        r1 = ingest_file(s, mzml, configs)
        r2 = ingest_file(s, mzxml, configs)
        s.commit()
    return r1.file_id, r2.file_id, configs


def test_end_to_end_search_then_detail_then_download(two_ingested, project_root: Path):
    mzml_id, mzxml_id, _ = two_ingested
    app = create_app()
    with TestClient(app) as client:
        # Search page lists both in the results table
        r = client.get("/")
        assert r.status_code == 200
        results_html = _results_table_html(r.text)
        assert "Xevo G2-XS" in results_html
        assert "Q Exactive Plus" in results_html

        # Filter by format - only mzML in the results table
        r = client.get("/?file_format=mzML")
        assert r.status_code == 200
        results_html = _results_table_html(r.text)
        assert "Q Exactive Plus" in results_html
        assert "Xevo G2-XS" not in results_html

        # Filter by query
        r = client.get("/?q=Exactive")
        assert r.status_code == 200
        results_html = _results_table_html(r.text)
        assert "Q Exactive Plus" in results_html
        assert "Xevo G2-XS" not in results_html

        # mzXML detail page
        r = client.get(f"/files/{mzxml_id}")
        assert r.status_code == 200
        assert "Xevo G2-XS" in r.text
        assert "Waters" in r.text
        assert "positive" in r.text

        # Download
        r = client.get(f"/files/{mzml_id}/download")
        assert r.status_code == 200
        assert r.content[:5] == b"<?xml"


def _results_table_html(full_page: str) -> str:
    """Extract just the results table portion so we can assert against it."""
    start = full_page.find('<table class="results-table">')
    end = full_page.find("</table>", start) + len("</table>")
    return full_page[start:end]


# Multi-format E2E: every supported format in one go ------------------------------


@pytest.fixture
def all_formats_ingested(clean_db, tmp_path: Path, project_root: Path):
    """Ingest one file of every supported format. Returns dict of {format: file_id}."""
    fixtures = project_root / "tests" / "fixtures"
    cases = {
        "mzml":   ("tiny.mzML",     "Q Exactive Plus"),
        "mzxml":  ("tiny.mzXML",    "Xevo G2-XS"),
        "mzdata": ("tiny.mzData",   "Waters Q-Tof micro"),
        "imzml":  ("tiny.imzML",    "Bruker timsTOF"),
        "mgf":    ("tiny.mgf",      None),  # MGF has no instrument field
        "mzid":   ("tiny.mzid",     "Mascot"),
        "mztab":  ("tiny.mzTab",    "Q Exactive Plus"),
        "jcamp":  ("tiny.jdx",      None),
        "mzmlb":  ("tiny.mzMLb.json", "Q Exactive Plus"),
        "netcdf": ("tiny.cdf",      "7890B-5977B"),
        "fcs":    ("tiny.fcs",      "LSRFortessa"),
    }
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    results: dict[str, int] = {}
    with session_scope() as s:
        for fmt, (name, _) in cases.items():
            target = tmp_path / name
            shutil.copy(fixtures / name, target)
            r = ingest_file(s, target, configs)
            assert r.status == "ingested", f"{fmt} failed: {r.error}"
            results[fmt] = r.file_id
        s.commit()
    return results


def test_all_formats_ingest_and_search(all_formats_ingested, project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        results_html = _results_table_html(r.text)
        # Every expected instrument (from formats that capture one) shows up
        # in the results table.
        expected_in_results = {
            "Q Exactive Plus",   # mzml, mztab, mzmlb
            "Xevo G2-XS",        # mzxml
            "Waters Q-Tof micro",  # mzdata
            "Bruker timsTOF",    # imzml
            "7890B-5977B",       # netcdf
            "LSRFortessa",       # fcs
        }
        for label in expected_in_results:
            assert label in results_html, f"{label!r} missing from search results"

        # The total should be 11 files
        assert f"{len(all_formats_ingested)} files" in r.text

        # Formats without an instrument field (Mascot is a search engine
        # stored as metadata) are still findable via the full-text search.
        r = client.get("/?q=Mascot")
        assert r.status_code == 200
        assert "mzIdentML" in _results_table_html(r.text)


def test_all_formats_appear_in_format_facet(all_formats_ingested, project_root: Path):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        for fmt in ["mzML", "mzXML", "mzData", "imzML", "MGF", "mzIdentML",
                    "mzTab", "JCAMP-DX", "mzMLb", "netCDF-AIA", "FCS"]:
            assert f">{fmt}<" in r.text or f">{fmt} (" in r.text, f"{fmt} not in format facet"
