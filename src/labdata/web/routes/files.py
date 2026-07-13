"""File detail and download routes."""
from __future__ import annotations

import csv
import io
import logging
from collections.abc import Generator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from sqlalchemy.orm import Session, joinedload, selectinload

from labdata.config.settings import get_settings
from labdata.db.models import FileMetadata, RawFile
from labdata.web.deps import templates
from labdata.web.metadata_corrections import (
    CorrectionError,
    UnchangedCorrectionError,
    apply_metadata_correction,
    metadata_input_value,
    metadata_kind,
)

router = APIRouter()
log = logging.getLogger(__name__)


def _get_session(request: Request) -> Generator[Session, None, None]:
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
            selectinload(RawFile.metadata_revisions),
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
    revisions = sorted(
        raw.metadata_revisions, key=lambda revision: (revision.created_at, revision.id), reverse=True
    )
    context = {
        "request": request,
        "file": raw,
        "extractions": extractions,
        "metadata_revisions": revisions,
    }
    return templates.TemplateResponse(request, "file_detail.html", context)


@router.get("/metadata/{metadata_id}/edit", response_class=HTMLResponse)
def edit_metadata_form(
    request: Request, session: SessionDep, metadata_id: int
) -> HTMLResponse:
    entry = session.get(FileMetadata, metadata_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Metadata entry not found")
    return templates.TemplateResponse(
        request,
        "metadata_edit.html",
        {
            "request": request,
            "entry": entry,
            "value_kind": metadata_kind(entry),
            "current_value": metadata_input_value(entry),
        },
    )


@router.post("/metadata/{metadata_id}/edit")
def edit_metadata(
    request: Request,
    session: SessionDep,
    metadata_id: int,
    value: Annotated[str, Form(max_length=10_000)],
    reason: Annotated[str, Form(min_length=3, max_length=1_000)],
) -> RedirectResponse:
    entry = session.get(FileMetadata, metadata_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Metadata entry not found")
    settings = get_settings()
    actor = "anonymous-web" if settings.allow_anonymous else "authenticated-api-key"
    request_id = str(getattr(request.state, "request_id", "unknown"))
    try:
        apply_metadata_correction(
            session,
            entry,
            raw_value=value,
            reason=reason,
            actor=actor,
            request_id=request_id,
        )
    except UnchangedCorrectionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except CorrectionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    session.commit()
    log.info(
        "metadata corrected",
        extra={
            "request_id": request_id,
            "file_id": entry.file_id,
            "metadata_id": entry.id,
            "metadata_key": entry.key,
        },
    )
    return RedirectResponse(
        url=f"/files/{entry.file_id}#metadata-{entry.id}", status_code=303
    )


@router.get("/files/{file_id}/download")
def file_download(session: SessionDep, file_id: int) -> FileResponse:
    raw = session.get(RawFile, file_id)
    if raw is None:
        raise HTTPException(status_code=404, detail="File not found")
    storage_root = get_settings().storage_root.resolve()
    path = Path(raw.path).resolve()
    if not path.is_relative_to(storage_root):
        log.warning("blocked download outside managed root for file_id=%s", raw.id)
        raise HTTPException(status_code=403, detail="File is outside managed storage")
    if not path.is_file():
        raise HTTPException(status_code=410, detail="Managed file is unavailable")
    download_name = raw.original_name
    log.info("raw file downloaded file_id=%s", raw.id)
    return FileResponse(
        path=path,
        filename=download_name,
        media_type="application/octet-stream",
    )


@router.get("/files/{file_id}/extractions.json")
def file_extractions_json(session: SessionDep, file_id: int) -> JSONResponse:
    """Return all extractions for a file as a single JSON document.

    The shape is stable so a downstream notebook can read it without
    scraping the HTML::

        {
          "file_id": <int>,
          "file_name": "...",
          "file_format": "...",
          "extractions": [
            {"extractor": ..., "version": ..., "headline": ...,
             "computed_at": ..., "data": {...}}, ...
          ]
        }
    """
    raw = session.get(RawFile, file_id)
    if raw is None:
        raise HTTPException(status_code=404, detail="File not found")
    extractions = sorted(
        raw.extractions, key=lambda e: (e.extractor, -e.version)
    )
    payload = {
        "file_id": raw.id,
        "file_name": raw.original_name,
        "file_format": raw.file_format,
        "extractions": [
            {
                "extractor": e.extractor,
                "version": e.version,
                "headline": e.headline,
                "computed_at": e.computed_at.isoformat()
                if e.computed_at
                else None,
                "data": e.data,
            }
            for e in extractions
        ],
    }
    return JSONResponse(payload)


@router.get("/files/{file_id}/extractions.csv")
def file_extractions_csv(session: SessionDep, file_id: int) -> Response:
    """Return all extractions for a file as flat CSV.

    The JSONB ``data`` column is flattened to ``key, value`` rows where
    ``key`` is a dotted path (``ms_level_counts.1``) and ``value`` is
    rendered as a string. Files with no extractions return just the
    header row.
    """
    raw = session.get(RawFile, file_id)
    if raw is None:
        raise HTTPException(status_code=404, detail="File not found")
    extractions = sorted(
        raw.extractions, key=lambda e: (e.extractor, -e.version)
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["file_id", "extractor", "version", "computed_at", "headline", "key", "value"]
    )
    for e in extractions:
        computed = e.computed_at.isoformat() if e.computed_at else ""
        if not e.data:
            writer.writerow(
                [raw.id, e.extractor, e.version, computed, e.headline or "", "", ""]
            )
            continue
        for key, value in _flatten(e.data):
            writer.writerow(
                [raw.id, e.extractor, e.version, computed, e.headline or "", key, value]
            )

    filename = f"file_{raw.id}_extractions.csv"
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _flatten(data: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Recursively flatten a JSONB value to ``(dotted_key, string_value)``.

    - dicts: recurse with the dotted key as new prefix.
    - lists: index each element (``mods.0``, ``mods.1``).
    - everything else: stringify.
    """
    out: list[tuple[str, str]] = []
    if isinstance(data, dict):
        for k, v in data.items():
            key = f"{prefix}.{k}" if prefix else str(k)
            out.extend(_flatten(v, key))
    elif isinstance(data, list):
        for i, v in enumerate(data):
            key = f"{prefix}.{i}" if prefix else str(i)
            out.extend(_flatten(v, key))
    else:
        out.append((prefix, "" if data is None else str(data)))
    return out
