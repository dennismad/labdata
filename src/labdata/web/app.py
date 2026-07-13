"""FastAPI app factory."""
from __future__ import annotations

import logging
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from labdata import __version__
from labdata.config.settings import get_settings
from labdata.db.session import get_session_factory
from labdata.observability import configure_logging
from labdata.web.deps import STATIC_DIR
from labdata.web.routes import analytics as analytics_routes
from labdata.web.routes import files as files_routes
from labdata.web.routes import ingestion as ingestion_routes
from labdata.web.routes import ontology as ontology_routes
from labdata.web.routes import search as search_routes

log = logging.getLogger(__name__)
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    settings.configs_dir.mkdir(parents=True, exist_ok=True)
    app.state.session_factory = get_session_factory()
    log.info("LabData web app ready")
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    if not settings.allow_anonymous and settings.web_api_key is None:
        raise RuntimeError(
            "Web access is secure by default. Set LABDATA_WEB_API_KEY, or set "
            "LABDATA_ALLOW_ANONYMOUS=true explicitly for local development."
        )
    app = FastAPI(
        title="LabData",
        description="Search and browse laboratory raw data files.",
        version=__version__,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def request_observability(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        supplied_request_id = request.headers.get("x-request-id", "")
        request_id = (
            supplied_request_id
            if _REQUEST_ID.fullmatch(supplied_request_id)
            else uuid.uuid4().hex
        )
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception(
                "request failed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
            raise
        response.headers["X-Request-ID"] = request_id
        log.info(
            "request complete",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response

    @app.middleware("http")
    async def authenticate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        current = get_settings()
        if request.url.path not in {"/healthz", "/readyz"} and not current.allow_anonymous:
            expected = current.web_api_key
            authorization = request.headers.get("authorization", "")
            bearer = authorization[7:] if authorization.lower().startswith("bearer ") else ""
            supplied = bearer or request.headers.get("x-api-key", "")
            if expected is None or not secrets.compare_digest(
                supplied, expected.get_secret_value()
            ):
                return JSONResponse(
                    {"detail": "Authentication required"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/healthz", include_in_schema=False)
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", include_in_schema=False)
    def readiness() -> JSONResponse:
        from sqlalchemy import text

        current = get_settings()
        try:
            with get_session_factory()() as session:
                session.execute(text("SELECT 1"))
            if not current.parsers_dir.is_dir() or not current.ontologies_dir.is_dir():
                raise RuntimeError("configuration directories are unavailable")
        except Exception as exc:
            log.warning("readiness check failed: %s", exc)
            return JSONResponse({"status": "not ready"}, status_code=503)
        return JSONResponse({"status": "ready"})

    app.include_router(search_routes.router)
    app.include_router(analytics_routes.router)
    app.include_router(files_routes.router)
    app.include_router(ingestion_routes.router)
    app.include_router(ontology_routes.router)
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app
