"""Web authentication and managed-download boundary tests."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from labdata.config.settings import get_settings
from labdata.db.models import RawFile
from labdata.db.session import session_scope
from labdata.web.app import create_app


def test_api_key_protects_web(monkeypatch):
    monkeypatch.setenv("LABDATA_ALLOW_ANONYMOUS", "false")
    monkeypatch.setenv("LABDATA_WEB_API_KEY", "test-secret")
    get_settings.cache_clear()
    app = create_app()

    with TestClient(app) as client:
        denied = client.get("/")
        assert denied.status_code == 401
        allowed = client.get("/", headers={"Authorization": "Bearer test-secret"})
        assert allowed.status_code == 200
        assert allowed.headers["x-content-type-options"] == "nosniff"


def test_download_rejects_path_outside_storage(clean_db, tmp_path: Path):
    outside = tmp_path / "outside.raw"
    outside.write_bytes(b"secret")
    with session_scope() as session:
        raw = RawFile(
            path=str(outside),
            original_name="outside.raw",
            content_hash="0" * 64,
            size_bytes=outside.stat().st_size,
            file_format="test",
        )
        session.add(raw)
        session.flush()
        file_id = raw.id

    with TestClient(create_app()) as client:
        response = client.get(f"/files/{file_id}/download")
    assert response.status_code == 403
    assert str(outside) not in response.text
