"""Persistent ingestion history and retry workflow tests."""
from __future__ import annotations

import shutil
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from labdata.cli import app as cli_app
from labdata.config.settings import get_settings
from labdata.db.models import IngestionItem, IngestionRun, RawFile
from labdata.db.session import session_scope
from labdata.ingest.tracking import ingest_path_tracked
from labdata.web.app import create_app
from labdata.web.uploads import discard_staged_upload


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


def test_browser_upload_ingests_and_archives_file(
    clean_db, tiny_mzml_path: Path
):
    with TestClient(create_app()) as client, tiny_mzml_path.open("rb") as source:
        response = client.post(
            "/ingestion/upload",
            files={"files": ("browser.mzML", source, "application/octet-stream")},
            data={"run_extractions": "true"},
            follow_redirects=False,
        )

        assert response.status_code == 303
        assert response.headers["location"].startswith("/ingestion/runs/")
        detail = client.get(response.headers["location"])
        assert detail.status_code == 200
        assert "browser.mzML" in detail.text
        assert "upload" in detail.text

    with session_scope() as session:
        run = session.query(IngestionRun).one()
        item = session.query(IngestionItem).one()
        raw_file = session.query(RawFile).one()
        assert run.source_type == "upload"
        assert run.source == "browser.mzML"
        assert item.status == "ingested"
        assert item.source_path == raw_file.path
        assert Path(raw_file.path).is_file()
        assert not any(
            (get_settings().storage_root / ".uploads").glob("*/browser.mzML")
        )


def test_browser_upload_retains_unmatched_file_for_retry(clean_db):
    with TestClient(create_app()) as client:
        response = client.post(
            "/ingestion/upload",
            files={"files": ("unknown.bin", b"unknown format", "application/octet-stream")},
            follow_redirects=False,
        )

    assert response.status_code == 303
    with session_scope() as session:
        item = session.query(IngestionItem).one()
        assert item.status == "no_config"
        staged_path = Path(item.source_path)
        assert staged_path.is_file()
        assert staged_path.name == "unknown.bin"
    discard_staged_upload(staged_path, get_settings().storage_root)


def test_browser_upload_enforces_size_limit(clean_db, monkeypatch):
    monkeypatch.setenv("LABDATA_UPLOAD_MAX_BYTES", "4")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/ingestion/upload",
                files={"files": ("large.mzML", b"12345", "application/octet-stream")},
            )
        assert response.status_code == 413
        assert "4-byte limit" in response.json()["detail"]
        with session_scope() as session:
            assert session.query(IngestionRun).count() == 0
    finally:
        get_settings.cache_clear()


def test_browser_upload_strips_client_paths(clean_db):
    with TestClient(create_app()) as client:
        response = client.post(
            "/ingestion/upload",
            files={"files": ("../../safe.bin", b"unknown", "application/octet-stream")},
            follow_redirects=False,
        )

    assert response.status_code == 303
    with session_scope() as session:
        run = session.query(IngestionRun).one()
        item = session.query(IngestionItem).one()
        assert run.source == "safe.bin"
        staged_path = Path(item.source_path)
        assert staged_path.name == "safe.bin"
    discard_staged_upload(staged_path, get_settings().storage_root)


def test_browser_batch_creates_one_mixed_outcome_run(
    clean_db, tiny_mzml_path: Path
):
    with TestClient(create_app()) as client, tiny_mzml_path.open("rb") as source:
        response = client.post(
            "/ingestion/upload",
            files=[
                ("files", ("batch.mzML", source, "application/octet-stream")),
                ("files", ("unknown.bin", b"unknown", "application/octet-stream")),
            ],
            data={"run_extractions": "true"},
            follow_redirects=False,
        )

    assert response.status_code == 303
    with session_scope() as session:
        run = session.query(IngestionRun).one()
        items = session.query(IngestionItem).order_by(IngestionItem.id).all()
        assert run.source == "2 browser-uploaded files"
        assert run.total_count == 2
        assert run.ingested_count == 1
        assert run.skipped_count == 1
        assert [item.status for item in items] == ["ingested", "no_config"]
        retained_path = Path(items[1].source_path)
        assert retained_path.is_file()
    discard_staged_upload(retained_path, get_settings().storage_root)


def test_browser_batch_enforces_file_count_before_staging(clean_db, monkeypatch):
    monkeypatch.setenv("LABDATA_UPLOAD_MAX_FILES", "1")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/ingestion/upload",
                files=[
                    ("files", ("one.bin", b"1", "application/octet-stream")),
                    ("files", ("two.bin", b"2", "application/octet-stream")),
                ],
            )
        assert response.status_code == 413
        assert "more than 1 files" in response.json()["detail"]
        with session_scope() as session:
            assert session.query(IngestionRun).count() == 0
    finally:
        get_settings.cache_clear()


def test_browser_batch_cleans_earlier_files_when_staging_fails(
    clean_db, monkeypatch
):
    monkeypatch.setenv("LABDATA_UPLOAD_MAX_BYTES", "4")
    get_settings.cache_clear()
    uploads_root = get_settings().storage_root / ".uploads"
    existing = {path for path in uploads_root.glob("*/*")}
    try:
        with TestClient(create_app()) as client:
            response = client.post(
                "/ingestion/upload",
                files=[
                    ("files", ("small.bin", b"123", "application/octet-stream")),
                    ("files", ("large.bin", b"12345", "application/octet-stream")),
                ],
            )
        assert response.status_code == 413
        assert {path for path in uploads_root.glob("*/*")} == existing
        with session_scope() as session:
            assert session.query(IngestionRun).count() == 0
    finally:
        get_settings.cache_clear()
