"""FastAPI app factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from labdata.config.settings import get_settings
from labdata.db.session import get_session_factory
from labdata.web.deps import STATIC_DIR
from labdata.web.routes import files as files_routes
from labdata.web.routes import ontology as ontology_routes
from labdata.web.routes import search as search_routes

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    settings.configs_dir.mkdir(parents=True, exist_ok=True)
    app.state.session_factory = get_session_factory()
    log.info("LabData web app ready")
    yield


def create_app() -> FastAPI:
    get_settings()  # validate env at startup
    app = FastAPI(
        title="LabData",
        description="Search and browse laboratory raw data files.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(search_routes.router)
    app.include_router(files_routes.router)
    app.include_router(ontology_routes.router)
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app
