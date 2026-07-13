"""Shared pytest configuration and fixtures."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PROJECT_ROOT = Path(__file__).parent.parent
TEST_STORAGE_ROOT = Path(tempfile.gettempdir()) / "labdata-test-storage"
TEST_DATABASE_URL = os.environ.get(
    "LABDATA_TEST_DATABASE_URL",
    "postgresql+psycopg://labdata:labdata@localhost:5433/labdata_test",
)

# Make the tests package importable so the make_fixtures script can be
# imported as a module.
sys.path.insert(0, str(Path(__file__).parent))


def pytest_configure(config: pytest.Config) -> None:
    _assert_safe_test_database(TEST_DATABASE_URL)
    os.environ.setdefault("LABDATA_DATABASE_URL", TEST_DATABASE_URL)
    os.environ.setdefault("LABDATA_CONFIGS_DIR", str(PROJECT_ROOT / "configs"))
    os.environ.setdefault("LABDATA_STORAGE_ROOT", str(TEST_STORAGE_ROOT))
    os.environ.setdefault("LABDATA_ALLOW_ANONYMOUS", "true")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Label database and end-to-end tiers for selective local runs."""
    integration_modules = {
        "test_analytics.py",
        "test_auth.py",
        "test_e2e.py",
        "test_extraction.py",
        "test_extractions_ui.py",
        "test_extraction_filters.py",
        "test_extractors.py",
        "test_ingest_pipeline.py",
        "test_ingestion_history.py",
        "test_metadata_corrections.py",
        "test_ontology.py",
        "test_ontology_browser.py",
        "test_web.py",
    }
    for item in items:
        module_name = Path(str(item.path)).name
        if module_name in integration_modules:
            item.add_marker(pytest.mark.integration)
        if module_name == "test_e2e.py":
            item.add_marker(pytest.mark.e2e)


def _assert_safe_test_database(url: str) -> None:
    """Refuse destructive integration tests against a non-test database."""
    if os.environ.get("LABDATA_ALLOW_UNSAFE_TEST_DATABASE") == "1":
        return

    database = make_url(url).database or ""
    if not database.endswith("_test"):
        raise pytest.UsageError(
            "Refusing to run destructive database fixtures against "
            f"database {database!r}. Set LABDATA_TEST_DATABASE_URL to a "
            "database whose name ends in '_test'. The escape hatch "
            "LABDATA_ALLOW_UNSAFE_TEST_DATABASE=1 is intended only for "
            "disposable CI environments."
        )


@pytest.fixture(autouse=True)
def _point_at_test_db(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LABDATA_DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setenv("LABDATA_CONFIGS_DIR", str(PROJECT_ROOT / "configs"))
    monkeypatch.setenv("LABDATA_STORAGE_ROOT", str(TEST_STORAGE_ROOT))
    monkeypatch.setenv("LABDATA_ALLOW_ANONYMOUS", "true")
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
def tiny_mzdata_path() -> Path:
    return FIXTURES_DIR / "tiny.mzData"


@pytest.fixture
def tiny_imzml_path() -> Path:
    return FIXTURES_DIR / "tiny.imzML"


@pytest.fixture
def tiny_mgf_path() -> Path:
    return FIXTURES_DIR / "tiny.mgf"


@pytest.fixture
def tiny_mzid_path() -> Path:
    return FIXTURES_DIR / "tiny.mzid"


@pytest.fixture
def tiny_mztab_path() -> Path:
    return FIXTURES_DIR / "tiny.mzTab"


@pytest.fixture
def tiny_jdx_path() -> Path:
    return FIXTURES_DIR / "tiny.jdx"


@pytest.fixture
def isolated_mzml(tiny_mzml_path: Path, tmp_path: Path) -> Path:
    """Copy the fixture mzML to a unique temp path so tests don't collide
    on the unique content_hash constraint."""
    target = tmp_path / "tiny.mzML"
    shutil.copy(tiny_mzml_path, target)
    return target


@pytest.fixture
def tiny_cdf_path() -> Path:
    return FIXTURES_DIR / "tiny.cdf"


@pytest.fixture
def tiny_fcs_path() -> Path:
    return FIXTURES_DIR / "tiny.fcs"


@pytest.fixture(autouse=True)
def _ensure_binary_fixtures():
    """Generate netCDF and FCS fixtures on demand if they're missing.

    These are binary formats that can't be hand-edited, so we generate
    them from a small Python script bundled in tests/_make_fixtures.py.
    """
    from tests.make_fixtures import make_tiny_cdf, make_tiny_fcs

    cdf = FIXTURES_DIR / "tiny.cdf"
    fcs = FIXTURES_DIR / "tiny.fcs"
    if not cdf.exists():
        make_tiny_cdf(cdf)
    if not fcs.exists():
        make_tiny_fcs(fcs)


@pytest.fixture
def project_root() -> Path:
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def loaded_ontologies():
    """Load bundled reference terms explicitly for tests that need them."""
    from labdata.db.session import session_scope
    from labdata.ontology.loader import load_all

    with session_scope() as session:
        load_all(session, PROJECT_ROOT / "configs" / "ontologies")


@pytest.fixture
def clean_db(loaded_ontologies):
    """Truncate data tables before/after the test. Preserves ontology terms.

    Use this for any test that ingests or queries user data. The fixture
    runs the cleanup both before (so the test starts clean) and after (so
    subsequent tests don't see leftovers).
    """
    _assert_safe_test_database(TEST_DATABASE_URL)

    from sqlalchemy import text

    from labdata.db import session as db_session

    factory = db_session.get_session_factory()
    with factory() as s:
        s.execute(
            text(
                "TRUNCATE TABLE metadata_revisions, ingestion_items, ingestion_runs, file_metadata, samples, "
                "raw_files, instruments, parser_configs RESTART IDENTITY CASCADE"
            )
        )
        s.commit()
    yield
    with factory() as s:
        s.execute(
            text(
                "TRUNCATE TABLE metadata_revisions, ingestion_items, ingestion_runs, file_metadata, samples, "
                "raw_files, instruments, parser_configs RESTART IDENTITY CASCADE"
            )
        )
        s.commit()
