"""Tests for the Phase 3 UI: search Summary column, has_extractions filter,
and the file-detail Extractions section.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from labdata.db.models import Extraction
from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.app import create_app


def _ingest(tmp_path: Path, project_root: Path, name: str):
    """Copy a fixture to a unique path and ingest it; return file_id."""
    target = tmp_path / name
    shutil.copy(project_root / "tests" / "fixtures" / name, target)
    configs = load_configs_from_dir(project_root / "configs" / "parsers")
    with session_scope() as s:
        r = ingest_file(s, target, configs)
        s.commit()
        return r.file_id


# Search page --------------------------------------------------------------


def test_search_results_show_summary_column(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        # The new Summary column header is present.
        assert "<th>Summary</th>" in r.text
        # And the headline from spectrum_stats is rendered in the pill.
        assert "1 spectra" in r.text


def test_search_summary_uses_primary_extractor(
    clean_db, tmp_path: Path, project_root: Path
):
    """For mzML the primary extractor is spectrum_stats. The summary
    column should prefer that headline over the (often empty) precursor
    one."""
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/")
        assert r.status_code == 200
        # The results table should contain the spectrum_stats headline,
        # not a precursor one.
        assert "1 spectra" in r.text
        assert "0 precursors" not in r.text


def test_search_has_extractions_filter(
    clean_db, tmp_path: Path, project_root: Path
):
    """has_extractions=true returns only files with extractions; off
    returns everything."""
    _ingest(tmp_path, project_root, "tiny.mzML")
    mzxml_id = _ingest(tmp_path, project_root, "tiny.mzXML")

    app = create_app()
    with TestClient(app) as client:
        # No filter: both files show up.
        r = client.get("/")
        assert r.status_code == 200
        # Strip the results table to count rows
        rows = r.text.count("<tr>")
        assert rows >= 2

        # With has_extractions=true: still both (both have extractions).
        r = client.get("/?has_extractions=true")
        assert r.text.count("1 spectra") >= 2  # both mzML and mzXML show "1 spectra"

        # Simulate a file with no extractions: delete the extraction rows
        # for the mzXML file and confirm the filter excludes it.
        with session_scope() as s:
            s.query(Extraction).filter_by(file_id=mzxml_id).delete()
            s.commit()
        r = client.get("/?has_extractions=true")
        # mzML still present.
        assert "1 spectra" in r.text
        # mzXML is no longer in the results table.
        results = _results_table_html(r.text)
        assert "mzXML" not in results

        r = client.get("/")
        # Without the filter, both files are still there.
        results = _results_table_html(r.text)
        assert "mzML" in results
        assert "mzXML" in results


def test_search_partial_carries_summary(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/search/partial")
        assert r.status_code == 200
        assert "1 spectra" in r.text
        assert "<th>Summary</th>" in r.text


# File detail --------------------------------------------------------------


def test_file_detail_shows_extractions_section(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/files/1")
        assert r.status_code == 200
        # The Extractions section heading is present.
        assert "Extractions" in r.text
        # Both extractors are rendered (spectrum_stats + precursor_summary).
        assert "spectrum_stats" in r.text
        assert "precursor_summary" in r.text
        # The summary pill with the headline is in the detail card.
        assert "summary-pill" in r.text
        # The version pill is rendered.
        assert "v1" in r.text


def test_file_detail_extractions_pretty_printed(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/files/1")
        assert r.status_code == 200
        # The pretty-printed JSON for spectrum_stats is in the page.
        # It should contain the ms_level_counts key.
        assert "ms_level_counts" in r.text
        assert "spectrum_count" in r.text


def test_file_detail_no_extractions_message(
    clean_db, tmp_path: Path, project_root: Path
):
    """Files with no extractions still render the section, with a
    helpful prompt."""
    file_id = _ingest(tmp_path, project_root, "tiny.mzML")
    # Wipe the extractions.
    with session_scope() as s:
        s.query(Extraction).filter_by(file_id=file_id).delete()
        s.commit()
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{file_id}")
        assert r.status_code == 200
        assert "No extractions yet" in r.text
        assert "labdata extract run" in r.text


# Export endpoints ---------------------------------------------------------


def test_extractions_json_endpoint(
    clean_db, tmp_path: Path, project_root: Path
):
    file_id = _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{file_id}/extractions.json")
        assert r.status_code == 200
        body = r.json()
        assert body["file_id"] == file_id
        assert body["file_format"] == "mzML"
        # Both extractors are present.
        extractor_names = {e["extractor"] for e in body["extractions"]}
        assert {"spectrum_stats", "precursor_summary"} <= extractor_names
        # Each extraction has the expected keys.
        for ext in body["extractions"]:
            assert set(ext) >= {
                "extractor",
                "version",
                "headline",
                "computed_at",
                "data",
            }
            assert ext["version"] == 1
        # The spectrum_stats data has ms_level_counts.
        spectrum = next(
            e for e in body["extractions"] if e["extractor"] == "spectrum_stats"
        )
        assert "ms_level_counts" in spectrum["data"]
        assert spectrum["data"]["spectrum_count"] == 1


def test_extractions_json_404(clean_db):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/files/99999/extractions.json")
        assert r.status_code == 404


def test_extractions_csv_endpoint(
    clean_db, tmp_path: Path, project_root: Path
):
    file_id = _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{file_id}/extractions.csv")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        # CSV is text/csv;charset=utf-8 in the Response
        assert 'attachment; filename="file_' in r.headers.get("content-disposition", "")
        text = r.text
        # Header row
        assert text.startswith(
            "file_id,extractor,version,computed_at,headline,key,value"
        )
        # The spectrum_count and a numeric value should be in the body.
        assert "spectrum_count" in text
        assert "1" in text  # the value of spectrum_count for the mzML fixture


def test_extractions_csv_404(clean_db):
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/files/99999/extractions.csv")
        assert r.status_code == 404


def test_extractions_csv_handles_nested_keys(
    clean_db, tmp_path: Path, project_root: Path
):
    """The flattener should produce dotted keys for nested dicts and
    indexed keys for lists."""
    file_id = _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{file_id}/extractions.csv")
        assert r.status_code == 200
        text = r.text
        # ms_level_counts is a dict, so its keys should be flattened with
        # a dotted path.
        assert "ms_level_counts.1" in text


def test_extractions_csv_empty_file(
    clean_db, tmp_path: Path, project_root: Path
):
    """A file with no extractions returns just the CSV header."""
    file_id = _ingest(tmp_path, project_root, "tiny.mzML")
    with session_scope() as s:
        s.query(Extraction).filter_by(file_id=file_id).delete()
        s.commit()
    app = create_app()
    with TestClient(app) as client:
        r = client.get(f"/files/{file_id}/extractions.csv")
        assert r.status_code == 200
        text = r.text.strip()
        assert text == "file_id,extractor,version,computed_at,headline,key,value"


def test_file_detail_shows_download_buttons(
    clean_db, tmp_path: Path, project_root: Path
):
    _ingest(tmp_path, project_root, "tiny.mzML")
    app = create_app()
    with TestClient(app) as client:
        r = client.get("/files/1")
        assert r.status_code == 200
        assert "/files/1/extractions.json" in r.text
        assert "/files/1/extractions.csv" in r.text
        # Both labels visible.
        assert "Download JSON" in r.text
        assert "Download CSV" in r.text


# Helpers ------------------------------------------------------------------


def _results_table_html(full_page: str) -> str:
    start = full_page.find('<table class="results-table">')
    end = full_page.find("</table>", start) + len("</table>")
    return full_page[start:end]
