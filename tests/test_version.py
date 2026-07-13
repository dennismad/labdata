"""Release metadata consistency tests."""
from __future__ import annotations

import tomllib
from pathlib import Path

from typer.testing import CliRunner

from labdata import __version__
from labdata.cli import app as cli_app
from labdata.web.app import create_app


def test_package_cli_and_api_versions_match(project_root: Path):
    with (project_root / "pyproject.toml").open("rb") as source:
        declared = tomllib.load(source)["project"]["version"]

    assert __version__ == declared
    result = CliRunner().invoke(cli_app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == f"labdata {declared}"
    assert create_app().version == declared
