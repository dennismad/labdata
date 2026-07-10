"""Shared pytest configuration and fixtures."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"
PROJECT_ROOT = Path(__file__).parent.parent
TEST_DATABASE_URL = os.environ.get(
    "LABDATA_TEST_DATABASE_URL",
    "postgresql+psycopg://labdata:labdata@localhost:5433/labdata",
)

# Make the tests package importable so the make_fixtures script can be
# imported as a module.
sys.path.insert(0, str(Path(__file__).parent))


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
