"""Persistent ingestion history and retry workflow tests."""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from labdata.cli import app as cli_app
from labdata.db.models import IngestionItem, IngestionRun
from labdata.db.session import session_scope
from labdata.ingest.tracking import ingest_path_tracked
from labdata.web.app import create_app


def test_tracked_run_records_each_file(
    clean_db, tmp_path: Path, project_root: Path
):
    source = tmp_path / "incoming"
    source.mkdir()
    shutil.copy(project_root / "tests/fixtures/tiny.mzML", source / "good.mzML")
    (source / "unknown.bin").write_bytes(b"not a known format")

    with session_scope() as session:
        run, results = ingest_path_tracked(
            session, source, project_root / "configs/parsers", recursive=False
        )
        run_id = run.id

    assert {result.status for result in results} == {"ingested", "no_config"}
    with session_scope() as session:
        stored = session.get(IngestionRun, run_id)
        assert stored is not None
        assert stored.status == "completed"
        assert stored.total_count == 2
        assert stored.ingested_count == 1
        assert stored.skipped_count == 1
        items = session.query(IngestionItem).filter_by(run_id=run_id).all()
        assert {item.status for item in items} == {"ingested", "no_config"}
        ingested = next(item for item in items if item.status == "ingested")
        assert ingested.duration_ms is not None
        assert {outcome["extractor"] for outcome in ingested.extraction_outcomes} >= {
            "spectrum_stats",
            "precursor_summary",
        }


def test_history_pages_render_run_and_errors(
    clean_db, tmp_path: Path, project_root: Path
):
    broken = tmp_path / "broken.mzML"
    broken.write_text('<?xml version="1.0"?><not-closed>')
    with session_scope() as session:
        run, _ = ingest_path_tracked(session, broken, project_root / "configs/parsers")
        run_id = run.id

    with TestClient(create_app()) as client:
        history = client.get("/ingestion/runs")
        assert history.status_code == 200
        assert f"#{run_id}" in history.text
        assert "completed with errors" in history.text

        detail = client.get(f"/ingestion/runs/{run_id}")
        assert detail.status_code == 200
        assert "parser error" in detail.text
        assert "Retry" in detail.text


def test_retry_failed_item_creates_linked_run(
    clean_db, tmp_path: Path, project_root: Path
):
    source = tmp_path / "retry.mzML"
    source.write_text('<?xml version="1.0"?><invalid>')
    with session_scope() as session:
        first_run, _ = ingest_path_tracked(
            session, source, project_root / "configs/parsers"
        )
        failed = session.query(IngestionItem).filter_by(run_id=first_run.id).one()
        failed_id = failed.id

    shutil.copy(project_root / "tests/fixtures/tiny.mzML", source)
    with TestClient(create_app()) as client:
        response = client.post(
            f"/ingestion/items/{failed_id}/retry", follow_redirects=False
        )
        assert response.status_code == 303
        retry_url = response.headers["location"]
        detail = client.get(retry_url)
        assert detail.status_code == 200
        assert "retry of item" in detail.text
        assert "ingested" in detail.text

    with session_scope() as session:
        retried = session.query(IngestionItem).filter_by(retry_of_id=failed_id).one()
        assert retried.status == "ingested"
        assert retried.file_id is not None


def test_cli_records_history(clean_db, tmp_path: Path, project_root: Path):
    source = tmp_path / "cli.mzML"
    shutil.copy(project_root / "tests/fixtures/tiny.mzML", source)

    result = CliRunner().invoke(cli_app, ["ingest", "run", str(source)])

    assert result.exit_code == 0, result.stdout
    assert "Ingestion run #" in result.stdout
    assert "History:" in result.stdout
    with session_scope() as session:
        assert session.query(IngestionRun).count() == 1
        assert session.query(IngestionItem).count() == 1
