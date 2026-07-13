"""Ontology browser routes."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Generator
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import distinct
from sqlalchemy.orm import Session

from labdata.db.models import OntologyTerm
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


@router.get("/ontology", response_class=HTMLResponse)
def ontology_browser(
    request: Request,
    session: SessionDep,
    ontology: str | None = Query(None, description="Filter to a single ontology (e.g. PSI-MS)"),
    focus: str | None = Query(None, description="Term id to highlight (e.g. MS:1000031)"),
) -> HTMLResponse:
    ontologies = [
        row[0]
        for row in session.query(distinct(OntologyTerm.ontology)).order_by(OntologyTerm.ontology).all()
    ]

    q = session.query(OntologyTerm)
    if ontology:
        q = q.filter(OntologyTerm.ontology == ontology)
    terms = q.order_by(OntologyTerm.ontology, OntologyTerm.term_id).all()

    focused_term: OntologyTerm | None = None
    if focus:
        # `focus` is the term_id (e.g. "MS:1000031"). If an ontology
        # filter is also set, restrict the lookup to that ontology.
        lookup = session.query(OntologyTerm).filter(OntologyTerm.term_id == focus)
        if ontology:
            lookup = lookup.filter(OntologyTerm.ontology == ontology)
        focused_term = lookup.one_or_none()

    # Stats
    total = len(terms)
    by_ontology: dict[str, int] = defaultdict(int)
    for t in terms:
        by_ontology[t.ontology] += 1
    counts = [(o, by_ontology[o]) for o in sorted(by_ontology)]

    context = {
        "request": request,
        "ontologies": ontologies,
        "ontology": ontology,
        "terms": terms,
        "counts": counts,
        "total": total,
        "focused_term": focused_term,
    }
    return templates.TemplateResponse(request, "ontology.html", context)
