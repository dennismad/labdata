"""Ingestion history, run detail, and retry routes."""
from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload, selectinload

from labdata.config.settings import get_settings
from labdata.db.models import IngestionItem, IngestionRun
from labdata.ingest.tracking import ingest_uploaded_files_tracked, retry_item_tracked
from labdata.web.deps import templates
from labdata.web.uploads import UploadTooLargeError, discard_staged_upload, stage_upload

router = APIRouter(prefix="/ingestion")


def _get_session(request: Request) -> Generator[Session, None, None]:
    session_factory = request.app.state.session_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(_get_session)]


@router.get("/runs", response_class=HTMLResponse)
def ingestion_runs(
    request: Request,
    session: SessionDep,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
) -> HTMLResponse:
    total = session.query(IngestionRun).count()
    runs = (
        session.query(IngestionRun)
        .order_by(IngestionRun.started_at.desc(), IngestionRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return templates.TemplateResponse(
        request,
        "ingestion_runs.html",
        {
            "request": request,
            "runs": runs,
            "total": total,
            "page": page,
            "page_count": (total + page_size - 1) // page_size if total else 0,
        },
    )


@router.post("/upload")
def upload_file(
    session: SessionDep,
    files: Annotated[list[UploadFile], File()],
    run_extractions: Annotated[str | None, Form()] = None,
) -> RedirectResponse:
    """Stage and synchronously ingest one browser-uploaded file batch."""
    settings = get_settings()
    staged: list[tuple[Path, str]] = []
    try:
        if len(files) > settings.upload_max_files:
            raise HTTPException(
                status_code=413,
                detail=f"Upload contains more than {settings.upload_max_files} files",
            )
        for upload in files:
            staged_path = stage_upload(
                upload.file,
                upload.filename,
                settings.storage_root,
                settings.upload_max_bytes,
            )
            staged.append((staged_path, staged_path.name))
    except UploadTooLargeError as exc:
        for path, _ in staged:
            discard_staged_upload(path, settings.storage_root)
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        for path, _ in staged:
            discard_staged_upload(path, settings.storage_root)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        for path, _ in staged:
            discard_staged_upload(path, settings.storage_root)
        raise HTTPException(status_code=507, detail="Could not stage uploaded file") from exc
    finally:
        for upload in files:
            upload.file.close()

    staged_uploads = [(path, name) for path, name in staged]
    try:
        run, results = ingest_uploaded_files_tracked(
            session,
            staged_uploads,
            settings.parsers_dir,
            run_extractions=run_extractions is not None,
        )
    except Exception:
        for path, _ in staged_uploads:
            discard_staged_upload(path, settings.storage_root)
        raise
    for (path, _), result in zip(staged_uploads, results, strict=True):
        if result.file_id is not None:
            discard_staged_upload(path, settings.storage_root)
    return RedirectResponse(url=f"/ingestion/runs/{run.id}", status_code=303)


@router.get("/runs/{run_id}", response_class=HTMLResponse)
def ingestion_run_detail(
    request: Request, session: SessionDep, run_id: int
) -> HTMLResponse:
    run = (
        session.query(IngestionRun)
        .options(
            selectinload(IngestionRun.items).joinedload(IngestionItem.file),
            selectinload(IngestionRun.items).joinedload(IngestionItem.retry_of),
        )
        .filter(IngestionRun.id == run_id)
        .one_or_none()
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Ingestion run not found")
    items = sorted(run.items, key=lambda item: item.id)
    return templates.TemplateResponse(
        request,
        "ingestion_run_detail.html",
        {"request": request, "run": run, "items": items},
    )


@router.post("/items/{item_id}/retry")
def retry_ingestion_item(session: SessionDep, item_id: int) -> RedirectResponse:
    item = (
        session.query(IngestionItem)
        .options(joinedload(IngestionItem.run))
        .filter(IngestionItem.id == item_id)
        .one_or_none()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Ingestion item not found")
    if item.status not in {"error", "no_config", "ingested_with_errors"}:
        raise HTTPException(status_code=409, detail="Only failed or skipped items can be retried")

    run, _ = retry_item_tracked(session, item, get_settings().parsers_dir)
    return RedirectResponse(url=f"/ingestion/runs/{run.id}", status_code=303)
