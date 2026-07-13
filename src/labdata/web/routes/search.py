"""Search routes."""
from __future__ import annotations

from collections.abc import Generator
from datetime import datetime
from math import isfinite
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import Float, and_, case, cast, distinct, exists, func, or_, select
from sqlalchemy.orm import Query as SAQuery
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from labdata.db.models import (
    Extraction,
    FileMetadata,
    Instrument,
    OntologyTerm,
    RawFile,
)
from labdata.web.analytics import METRICS, METRICS_BY_ID
from labdata.web.deps import templates

router = APIRouter()


def _get_session(request: Request) -> Generator[Session, None, None]:
    session_factory = request.app.state.session_factory
    s = session_factory()
    try:
        yield s
    finally:
        s.close()


SessionDep = Annotated[Session, Depends(_get_session)]


class SearchParams(BaseModel):
    """Validated search parameters shared by full and HTMX responses."""

    q: str = ""
    instrument_id: int | None = None
    file_format: str | None = None
    ontology_term_id: int | None = None
    acquired_from: datetime | None = None
    acquired_to: datetime | None = None
    has_extractions: bool = False
    metric: str | None = None
    metric_min: float | None = None
    metric_max: float | None = None
    page: int = 1
    page_size: int = 25


def _search_params(
    q: str = Query("", max_length=500, description="Full-text query on metadata values"),
    instrument_id: int | None = None,
    file_format: str | None = None,
    ontology_term_id: int | None = None,
    acquired_from: datetime | None = None,
    acquired_to: datetime | None = None,
    has_extractions: bool = Query(False, description="Only files with at least one extraction"),
    metric: str | None = Query(None, description="Allowlisted extraction metric identifier"),
    metric_min: float | None = Query(None, description="Inclusive extraction metric minimum"),
    metric_max: float | None = Query(None, description="Inclusive extraction metric maximum"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
) -> SearchParams:
    if metric is not None and metric not in METRICS_BY_ID:
        raise HTTPException(status_code=422, detail="Unknown extraction metric")
    if metric is None and (metric_min is not None or metric_max is not None):
        raise HTTPException(status_code=422, detail="A metric is required for range bounds")
    if metric_min is not None and metric_max is not None and metric_min > metric_max:
        raise HTTPException(status_code=422, detail="Metric minimum cannot exceed maximum")
    if any(value is not None and not isfinite(value) for value in (metric_min, metric_max)):
        raise HTTPException(status_code=422, detail="Metric bounds must be finite numbers")
    return SearchParams(
        q=q,
        instrument_id=instrument_id,
        file_format=file_format,
        ontology_term_id=ontology_term_id,
        acquired_from=acquired_from,
        acquired_to=acquired_to,
        has_extractions=has_extractions,
        metric=metric,
        metric_min=metric_min,
        metric_max=metric_max,
        page=page,
        page_size=page_size,
    )


SearchParamsDep = Annotated[SearchParams, Depends(_search_params)]


#: Which extractor is the "primary headline" for each file format. Used
#: to surface a single headline in the search Summary column when more
#: than one extraction is available.
PRIMARY_EXTRACTOR_BY_FORMAT: dict[str, str] = {
    "mzML": "spectrum_stats",
    "mzXML": "spectrum_stats",
    "mzData": "spectrum_stats",
    "imzML": "spectrum_stats",
    "MGF": "mgf_summary",
    "mzIdentML": "peptide_id_summary",
    "mzTab": "mztab_summary",
    "JCAMP-DX": "jcamp_summary",
    "netCDF-AIA": "netcdf_summary",
    "FCS": "fcs_summary",
    "mzMLb": "",
}


def _headline_for(file: RawFile) -> str:
    """Pick the most informative headline for a file.

    Strategy: prefer the primary extractor for the file's format; if it
    has no headline (or no extraction), fall back to the first non-empty
    headline from any extraction. Returns "" if no headlines.
    """
    primary = PRIMARY_EXTRACTOR_BY_FORMAT.get(file.file_format)
    by_extractor: dict[str, str] = {
        e.extractor: e.headline for e in file.extractions if e.headline
    }
    if primary and primary in by_extractor:
        return by_extractor[primary]
    for headline in by_extractor.values():
        return headline
    return ""


@router.get("/", response_class=HTMLResponse)
def search(
    request: Request,
    session: SessionDep,
    params: SearchParamsDep,
) -> HTMLResponse:
    files, total = _search_results(session, params)
    facets = _facets(session)
    context = {
        "request": request,
        "files": files,
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "page_count": (total + params.page_size - 1) // params.page_size if total else 0,
        "q": params.q,
        "filters": {
            "instrument_id": params.instrument_id,
            "file_format": params.file_format,
            "ontology_term_id": params.ontology_term_id,
            "acquired_from": params.acquired_from,
            "acquired_to": params.acquired_to,
            "has_extractions": params.has_extractions,
            "metric": params.metric,
            "metric_min": params.metric_min,
            "metric_max": params.metric_max,
        },
        "facets": facets,
        "extraction_metrics": METRICS,
    }
    return templates.TemplateResponse(request, "search.html", context)


@router.get("/search/partial", response_class=HTMLResponse)
def search_partial(
    request: Request,
    session: SessionDep,
    params: SearchParamsDep,
) -> HTMLResponse:
    """Return just the results table (HTMX partial)."""
    files, total = _search_results(session, params)
    context = {
        "request": request,
        "files": files,
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "page_count": (total + params.page_size - 1) // params.page_size if total else 0,
    }
    return templates.TemplateResponse(request, "_results.html", context)


def _search_results(session: Session, params: SearchParams) -> tuple[list[RawFile], int]:
    """Execute the shared filtered and paginated file query."""
    base_q = session.query(RawFile).options(
        joinedload(RawFile.instrument),
        joinedload(RawFile.parser_config),
        selectinload(RawFile.extractions),
    )
    base_q = _apply_filters(
        session,
        base_q,
        q=params.q,
        instrument_id=params.instrument_id,
        file_format=params.file_format,
        ontology_term_id=params.ontology_term_id,
        acquired_from=params.acquired_from,
        acquired_to=params.acquired_to,
        has_extractions=params.has_extractions,
        metric=params.metric,
        metric_min=params.metric_min,
        metric_max=params.metric_max,
    )
    total = base_q.with_entities(func.count(distinct(RawFile.id))).scalar() or 0
    files = (
        base_q.order_by(RawFile.acquired_at.desc().nullslast(), RawFile.id.desc())
        .offset((params.page - 1) * params.page_size)
        .limit(params.page_size)
        .all()
    )
    return files, total


def _apply_filters(
    session: Session,
    query: SAQuery[RawFile],
    *,
    q: str,
    instrument_id: int | None,
    file_format: str | None,
    ontology_term_id: int | None,
    acquired_from: datetime | None,
    acquired_to: datetime | None,
    has_extractions: bool = False,
    metric: str | None = None,
    metric_min: float | None = None,
    metric_max: float | None = None,
) -> SAQuery[RawFile]:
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
    if has_extractions:
        # EXISTS subquery: at least one Extraction row for this file.
        query = query.filter(exists().where(Extraction.file_id == RawFile.id))
    if metric:
        definition = METRICS_BY_ID[metric]
        latest_extraction = aliased(Extraction)
        latest_version = (
            select(func.max(latest_extraction.version))
            .where(
                latest_extraction.file_id == RawFile.id,
                latest_extraction.extractor == definition.extractor,
            )
            .correlate(RawFile)
            .scalar_subquery()
        )
        json_value = Extraction.data[definition.key]
        numeric_value = case(
            (func.jsonb_typeof(json_value) == "number", cast(json_value.astext, Float)),
            else_=None,
        )
        metric_conditions = [
            Extraction.file_id == RawFile.id,
            Extraction.extractor == definition.extractor,
            Extraction.version == latest_version,
            func.jsonb_typeof(json_value) == "number",
        ]
        if metric_min is not None:
            metric_conditions.append(numeric_value >= metric_min)
        if metric_max is not None:
            metric_conditions.append(numeric_value <= metric_max)
        query = query.filter(exists().where(and_(*metric_conditions)))
    if q:
        ts_query = func.websearch_to_tsquery("simple", q)
        query = query.filter(
            or_(
                RawFile.search_vector.op("@@")(ts_query),
                exists().where(
                    FileMetadata.file_id == RawFile.id,
                    FileMetadata.search_vector.op("@@")(ts_query),
                )
            )
        )
    return query


def _facets(session: Session) -> dict[str, Any]:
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
    files_with_extractions = (
        session.query(func.count(distinct(Extraction.file_id))).scalar() or 0
    )
    return {
        "instruments": instruments,
        "formats": formats,
        "terms": terms,
        "files_with_extractions": files_with_extractions,
    }
