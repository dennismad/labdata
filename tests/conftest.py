"""Shared pytest configuration and fixtures."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PROJECT_ROOT = Path(__file__).parent.parent
TEST_DATABASE_URL = os.environ.get(
    "LABDATA_TEST_DATABASE_URL",
    "postgresql+psycopg://labdata:labdata@localhost:5433/labdata",
)


def pytest_configure(config: pytest.Config) -> None:
    os.environ.setdefault("LABDATA_DATABASE_URL", TEST_DATABASE_URL)
    os.environ.setdefault("LABDATA_CONFIGS_DIR", str(PROJECT_ROOT / "configs"))


@pytest.fixture(autouse=True)
def _point_at_test_db(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LABDATA_DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("LABDATA_CONFIGS_DIR", str(PROJECT_ROOT / "configs"))
    from labdata.config.settings import get_settings
    from labdata.db import session as db_session

    get_settings.cache_clear()
    db_session.reset_for_tests()
    yield
    get_settings.cache_clear()
    db_session.reset_for_tests()


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR


@pytest.fixture
def tiny_mzml_path() -> Path:
    return FIXTURES_DIR / "tiny.mzML"


@pytest.fixture
def tiny_mzxml_path() -> Path:
    return FIXTURES_DIR / "tiny.mzXML"


@pytest.fixture
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture
def clean_db():
    """Truncate data tables before/after the test. Preserves ontology terms.

    Use this for any test that ingests or queries user data. The fixture
    runs the cleanup both before (so the test starts clean) and after (so
    subsequent tests don't see leftovers).
    """
    from sqlalchemy import text

    from labdata.db import session as db_session

    factory = db_session.get_session_factory()
    with factory() as s:
        s.execute(
            text(
                "TRUNCATE TABLE file_metadata, samples, raw_files, instruments, "
                "parser_configs RESTART IDENTITY CASCADE"
            )
        )
        s.commit()
    yield
    with factory() as s:
        s.execute(
            text(
                "TRUNCATE TABLE file_metadata, samples, raw_files, instruments, "
                "parser_configs RESTART IDENTITY CASCADE"
            )
        )
        s.commit()
