"""Extraction framework: extract summary statistics and structured results
from raw data files and store them as JSONB.
"""
from __future__ import annotations

from .base import Extractor, run_extractors
from .registry import (
    available_extractors,
    get_extractors,
    register,
    register_extractor,
    reset,
)

# Importing the extractors sub-package has the side effect of
# registering every concrete extractor with the global registry. This
# import is at module level so any code that touches ``labdata.extraction``
# picks up the extractors. Tests that need an isolated registry call
# ``reset()`` in a fixture.
from . import extractors as _extractors  # noqa: F401

__all__ = [
    "Extractor",
    "available_extractors",
    "get_extractors",
    "register",
    "register_extractor",
    "reset",
    "run_extractors",
]
