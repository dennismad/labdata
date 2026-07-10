"""Database engine, session factory, and dependency-injection helpers."""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from labdata.config.settings import get_settings


def make_engine(url: str | None = None, *, echo: bool = False) -> Engine:
    """Build a SQLAlchemy engine from a URL (defaults to settings)."""
    return create_engine(
        url or get_settings().database_url,
        echo=echo,
        future=True,
        pool_pre_ping=True,
    )


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)
    return _SessionLocal


def get_session() -> Generator[Session, None, None]:
    """FastAPI-style session dependency."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """Context manager that commits on success, rolls back on error."""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_for_tests() -> None:
    """Clear cached engine/factory. Tests call this after monkey-patching settings."""
    global _engine, _SessionLocal
    _engine = None
    _SessionLocal = None
