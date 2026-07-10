"""Search routes."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import distinct, func
from sqlalchemy.orm import Session, joinedload

from labdata.db.models import (
    FileMetadata,
    Instrument,
    OntologyTerm,
    RawFile,
)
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


@router.get("/", response_class=HTMLResponse)
def search(
    request: Request,
    session: SessionDep,
    q: str = Query("", description="Full-text query on metadata values"),
    instrument_id: int | None = None,
    file_format: str | None = None,
    ontology_term_id: int | None = None,
    acquired_from: datetime | None = None,
    acquired_to: datetime | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
) -> HTMLResponse:
    base_q = session.query(RawFile).options(
        joinedload(RawFile.instrument),
        joinedload(RawFile.parser_config),
    )
    base_q = _apply_filters(
        session,
        base_q,
        q=q,
        instrument_id=instrument_id,
        file_format=file_format,
        ontology_term_id=ontology_term_id,
        acquired_from=acquired_from,
        acquired_to=acquired_to,
    )
    total = base_q.with_entities(func.count(distinct(RawFile.id))).scalar() or 0
    files = (
        base_q.order_by(RawFile.acquired_at.desc().nullslast(), RawFile.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    facets = _facets(session)
    context = {
        "request": request,
        "files": files,
        "total": total,
        "page": page,
        "page_size": page_size,
        "page_count": (total + page_size - 1) // page_size if total else 0,
        "q": q,
        "filters": {
            "instrument_id": instrument_id,
            "file_format": file_format,
            "ontology_term_id": ontology_term_id,
            "acquired_from": acquired_from,
            "acquired_to": acquired_to,
        },
        "facets": facets,
    }
    return templates.TemplateResponse(request, "search.html", context)


@router.get("/search/partial", response_class=HTMLResponse)
def search_partial(
    request: Request,
    session: SessionDep,
    q: str = "",
    instrument_id: int | None = None,
    file_format: str | None = None,
    ontology_term_id: int | None = None,
    acquired_from: datetime | None = None,
    acquired_to: datetime | None = None,
    page: int = 1,
    page_size: int = 25,
) -> HTMLResponse:
    """Return just the results table (HTMX partial)."""
    base_q = session.query(RawFile).options(
        joinedload(RawFile.instrument),
        joinedload(RawFile.parser_config),
    )
    base_q = _apply_filters(
        session,
        base_q,
        q=q,
        instrument_id=instrument_id,
        file_format=file_format,
        ontology_term_id=ontology_term_id,
        acquired_from=acquired_from,
        acquired_to=acquired_to,
    )
    total = base_q.with_entities(func.count(distinct(RawFile.id))).scalar() or 0
    files = (
        base_q.order_by(RawFile.acquired_at.desc().nullslast(), RawFile.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    context = {
        "request": request,
        "files": files,
        "total": total,
        "page": page,
        "page_size": page_size,
        "page_count": (total + page_size - 1) // page_size if total else 0,
    }
    return templates.TemplateResponse(request, "_results.html", context)


def _apply_filters(
    session: Session,
    query,
    *,
    q: str,
    instrument_id: int | None,
    file_format: str | None,
    ontology_term_id: int | None,
    acquired_from: datetime | None,
    acquired_to: datetime | None,
):
    if instrument_id:
        query = query.filter(RawFile.instrument_id == instrument_id)
    if file_format:
        query = query.filter(RawFile.file_format == file_format)
    if acquired_from:
        query = query.filter(RawFile.acquired_at >= acquired_from)
    if acquired_to:
        query = query.filter(RawFile.acquired_at <= acquired_to)
    if ontology_term_id:
        query = query.filter(
            RawFile.id.in_(
                session.query(FileMetadata.file_id).filter(
                    FileMetadata.ontology_term_id == ontology_term_id
                )
            )
        )
    if q:
        like = f"%{q}%"
        query = query.filter(
            RawFile.id.in_(
                session.query(FileMetadata.file_id).filter(
                    FileMetadata.value_text.ilike(like)
                )
            )
        )
    return query


def _facets(session: Session) -> dict:
    """Compute facet counts for the sidebar."""
    instruments = (
        session.query(Instrument)
        .order_by(Instrument.vendor, Instrument.model)
        .all()
    )
    formats_rows = (
        session.query(RawFile.file_format, func.count(RawFile.id))
        .group_by(RawFile.file_format)
        .order_by(RawFile.file_format)
        .all()
    )
    formats = [(fmt, count) for fmt, count in formats_rows]
    term_rows = (
        session.query(OntologyTerm, func.count(FileMetadata.id))
        .join(FileMetadata, FileMetadata.ontology_term_id == OntologyTerm.id)
        .group_by(OntologyTerm.id)
        .order_by(func.count(FileMetadata.id).desc())
        .limit(50)
        .all()
    )
    terms = [(term, count) for term, count in term_rows]
    return {
        "instruments": instruments,
        "formats": formats,
        "terms": terms,
    }
