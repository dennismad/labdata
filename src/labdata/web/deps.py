"""Shared dependencies and template setup for the web layer."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi.templating import Jinja2Templates

from labdata.db.models import RawFile

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _format_dt(value: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if value is None:
        return ""
    return value.strftime(fmt)


def _short_hash(value: str | None, length: int = 12) -> str:
    if not value:
        return ""
    return value[:length]


def _headline_for_file(file: RawFile) -> str:
    """Pick the most informative headline for a file (see search route)."""
    from labdata.web.routes.search import _headline_for

    return _headline_for(file)


def _pretty_json(value: Any) -> str:
    if value is None:
        return ""
    return json.dumps(value, indent=2, default=str, sort_keys=True)


def _basename(value: str | None) -> str:
    return Path(value).name if value else ""


def _format_number(value: int | float | None) -> str:
    if value is None:
        return "0"
    numeric = float(value)
    if numeric.is_integer():
        return f"{int(numeric):,}"
    return f"{numeric:,.2f}".rstrip("0").rstrip(".")


def _format_bytes(value: int | None) -> str:
    size = float(value or 0)
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    unit = units[0]
    for candidate in units:
        unit = candidate
        if size < 1024 or candidate == units[-1]:
            break
        size /= 1024
    precision = 0 if unit == "B" else 1
    return f"{size:.{precision}f} {unit}"


templates.env.filters["format_dt"] = _format_dt
templates.env.filters["short_hash"] = _short_hash
templates.env.filters["headline"] = _headline_for_file
templates.env.filters["pretty_json"] = _pretty_json
templates.env.filters["basename"] = _basename
templates.env.filters["format_number"] = _format_number
templates.env.filters["format_bytes"] = _format_bytes
