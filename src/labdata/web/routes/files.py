"""File detail and download routes."""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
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


@router.get("/files/{file_id}/extractions.json")
def file_extractions_json(session: SessionDep, file_id: int) -> JSONResponse:
    """Return all extractions for a file as a single JSON document.

    The shape is stable so a downstream notebook can read it without
    scraping the HTML::

        {
          "file_id": <int>,
          "file_path": "...",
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
        "file_path": raw.path,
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
