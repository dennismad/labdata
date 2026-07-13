"""Ingestion history, run detail, and retry routes."""
from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload, selectinload

from labdata.config.settings import get_settings
from labdata.db.models import IngestionItem, IngestionRun
from labdata.ingest.tracking import retry_item_tracked
from labdata.web.deps import templates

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
