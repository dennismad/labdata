"""Typed metadata correction and audit-history tests."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from labdata.db.models import FileMetadata, MetadataRevision, RawFile, Sample
from labdata.db.session import session_scope
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir
from labdata.web.app import create_app


def _ingest_mzml(tmp_path: Path, tiny_mzml_path: Path, project_root: Path) -> int:
    source = tmp_path / "correctable.mzML"
    shutil.copy(tiny_mzml_path, source)
    configs = load_configs_from_dir(project_root / "configs/parsers")
    with session_scope() as session:
        result = ingest_file(session, source, configs)
        session.commit()
        assert result.file_id is not None
        return result.file_id


def _metadata_id(file_id: int, key: str) -> int:
    with session_scope() as session:
        return session.query(FileMetadata.id).filter_by(file_id=file_id, key=key).one()[0]


def test_text_correction_updates_catalog_and_records_audit(
    clean_db, tmp_path: Path, tiny_mzml_path: Path, project_root: Path
):
    file_id = _ingest_mzml(tmp_path, tiny_mzml_path, project_root)
    metadata_id = _metadata_id(file_id, "instrument_model")

    with TestClient(create_app()) as client:
        form = client.get(f"/metadata/{metadata_id}/edit")
        assert form.status_code == 200
        assert "Q Exactive Plus" in form.text
        assert "Every correction is recorded permanently" in form.text

        response = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "Q Exactive HF-X", "reason": "Corrected from run log"},
            headers={"X-Request-ID": "correction-test"},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] == f"/files/{file_id}#metadata-{metadata_id}"

        detail = client.get(f"/files/{file_id}")
        assert "Metadata correction history" in detail.text
        assert "Corrected from run log" in detail.text
        assert "Q Exactive HF-X" in detail.text
        assert "correction-t" in detail.text

        search = client.get("/?q=HF-X")
        assert "Q Exactive HF-X" in search.text

    with session_scope() as session:
        entry = session.get(FileMetadata, metadata_id)
        raw_file = session.get(RawFile, file_id)
        revision = session.query(MetadataRevision).one()
        assert entry is not None and entry.value_text == "Q Exactive HF-X"
        assert raw_file is not None and raw_file.instrument is not None
        assert raw_file.instrument.model == "Q Exactive HF-X"
        assert revision.old_value == {"kind": "text", "value": "Q Exactive Plus"}
        assert revision.new_value == {"kind": "text", "value": "Q Exactive HF-X"}
        assert revision.actor == "anonymous-web"
        assert revision.request_id == "correction-test"


def test_integer_correction_rejects_fraction_and_noop(
    clean_db, tmp_path: Path, tiny_mzml_path: Path, project_root: Path
):
    file_id = _ingest_mzml(tmp_path, tiny_mzml_path, project_root)
    metadata_id = _metadata_id(file_id, "ms_level")

    with TestClient(create_app()) as client:
        invalid = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "1.5", "reason": "Invalid fractional level"},
        )
        assert invalid.status_code == 422
        assert "whole number" in invalid.json()["detail"]

        corrected = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "2", "reason": "Verified against source"},
            follow_redirects=False,
        )
        assert corrected.status_code == 303

        unchanged = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "2", "reason": "Same value again"},
        )
        assert unchanged.status_code == 409

    with session_scope() as session:
        entry = session.get(FileMetadata, metadata_id)
        assert entry is not None and entry.value_numeric == 2
        revisions = session.query(MetadataRevision).all()
        assert len(revisions) == 1
        assert revisions[0].old_value == {"kind": "integer", "value": 1}
        assert revisions[0].new_value == {"kind": "integer", "value": 2}


def test_datetime_correction_updates_file_acquisition_time(
    clean_db, tmp_path: Path, tiny_mzml_path: Path, project_root: Path
):
    file_id = _ingest_mzml(tmp_path, tiny_mzml_path, project_root)
    metadata_id = _metadata_id(file_id, "acquired_at")
    corrected_at = "2026-07-13T14:30:00+02:00"

    with TestClient(create_app()) as client:
        missing_timezone = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "2026-07-13T14:30:00", "reason": "Timestamp correction"},
        )
        assert missing_timezone.status_code == 422
        assert "explicit timezone" in missing_timezone.json()["detail"]

        response = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": corrected_at, "reason": "Verified instrument clock"},
            follow_redirects=False,
        )
        assert response.status_code == 303

    with session_scope() as session:
        entry = session.get(FileMetadata, metadata_id)
        raw_file = session.get(RawFile, file_id)
        expected = datetime.fromisoformat(corrected_at)
        assert entry is not None and entry.value_datetime == expected
        assert raw_file is not None and raw_file.acquired_at == expected


def test_sample_name_correction_synchronizes_sample(
    clean_db, tmp_path: Path, tiny_mzml_path: Path, project_root: Path
):
    file_id = _ingest_mzml(tmp_path, tiny_mzml_path, project_root)
    metadata_id = _metadata_id(file_id, "sample_name")

    with TestClient(create_app()) as client:
        response = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "Sample_43", "reason": "Corrected sample sheet typo"},
            follow_redirects=False,
        )
        assert response.status_code == 303

    with session_scope() as session:
        sample = session.query(Sample).filter_by(file_id=file_id).one()
        assert sample.name == "Sample_43"


def test_correction_requires_reason_and_existing_entry(
    clean_db, tmp_path: Path, tiny_mzml_path: Path, project_root: Path
):
    file_id = _ingest_mzml(tmp_path, tiny_mzml_path, project_root)
    metadata_id = _metadata_id(file_id, "instrument_model")
    with TestClient(create_app()) as client:
        missing_reason = client.post(
            f"/metadata/{metadata_id}/edit",
            data={"value": "Changed"},
        )
        assert missing_reason.status_code == 422
        assert client.get("/metadata/999999/edit").status_code == 404
        assert client.post(
            "/metadata/999999/edit",
            data={"value": "Changed", "reason": "Valid reason"},
        ).status_code == 404

    with session_scope() as session:
        assert session.query(MetadataRevision).count() == 0
