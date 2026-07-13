"""Cross-file analytics dashboard route."""
from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from labdata.web.analytics import analytics_snapshot
from labdata.web.deps import templates

router = APIRouter()


def _get_session(request: Request) -> Generator[Session, None, None]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


SessionDep = Annotated[Session, Depends(_get_session)]


@router.get("/analytics", response_class=HTMLResponse)
def analytics_dashboard(request: Request, session: SessionDep) -> HTMLResponse:
    snapshot = analytics_snapshot(session)
    return templates.TemplateResponse(
        request,
        "analytics.html",
        {"request": request, "analytics": snapshot},
    )
