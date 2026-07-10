"""Shared dependencies and template setup for the web layer."""
from __future__ import annotations

from pathlib import Path

from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _format_dt(value, fmt: str = "%Y-%m-%d %H:%M") -> str:
    if value is None:
        return ""
    return value.strftime(fmt)


def _short_hash(value: str | None, length: int = 12) -> str:
    if not value:
        return ""
    return value[:length]


templates.env.filters["format_dt"] = _format_dt
templates.env.filters["short_hash"] = _short_hash
