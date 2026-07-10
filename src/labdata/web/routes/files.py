"""File detail and download routes."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session, joinedload, selectinload

from labdata.db.models import FileMetadata, RawFile
from labdata.web.deps import templates

router = APIRouter()


def _get_session(request: Request) -> Session:
    session_factory = request.app.state.session_factory
    s = session_factory()
    try:
        yield s
    finally:
        s.close()


SessionDep = Annotated[Session, Depends(_get_session)]


@router.get("/files/{file_id}", response_class=HTMLResponse)
def file_detail(request: Request, session: SessionDep, file_id: int) -> HTMLResponse:
    raw = (
        session.query(RawFile)
        .options(
            joinedload(RawFile.instrument),
            joinedload(RawFile.parser_config),
            joinedload(RawFile.metadata_entries).joinedload(FileMetadata.ontology_term),
            joinedload(RawFile.samples),
            selectinload(RawFile.extractions),
        )
        .filter(RawFile.id == file_id)
        .one_or_none()
    )
    if raw is None:
        raise HTTPException(status_code=404, detail="File not found")
    # Sort extractions by name, then version desc (newest first).
    extractions = sorted(
        raw.extractions, key=lambda e: (e.extractor, -e.version)
    )
    context = {"request": request, "file": raw, "extractions": extractions}
    return templates.TemplateResponse(request, "file_detail.html", context)


@router.get("/files/{file_id}/download")
def file_download(session: SessionDep, file_id: int) -> FileResponse:
    raw = session.get(RawFile, file_id)
    if raw is None:
        raise HTTPException(status_code=404, detail="File not found")
    path = Path(raw.path)
    if not path.exists():
        raise HTTPException(status_code=410, detail=f"File no longer on disk: {path}")
    download_name = path.name
    return FileResponse(
        path=path,
        filename=download_name,
        media_type="application/octet-stream",
    )
