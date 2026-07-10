"""Extraction framework: extract summary statistics and structured results
from raw data files and store them as JSONB.
"""
from __future__ import annotations

from labdata.extraction.base import Extractor, run_extractors
from labdata.extraction.registry import (
    available_extractors,
    get_extractors,
    register,
    register_extractor,
    reset,
)

__all__ = [
    "Extractor",
    "available_extractors",
    "get_extractors",
    "register",
    "register_extractor",
    "reset",
    "run_extractors",
]
