"""Concrete extractors, one per file format.

Importing this package registers every extractor with the global
registry. The package is imported from ``labdata.extraction`` on first
use, so any code path that touches the framework picks up the
extractors.
"""
from __future__ import annotations

from .fcs_summary import FCSSummaryExtractor
from .jcamp_summary import JcampSummaryExtractor
from .mgf_summary import MGFSummaryExtractor
from .mztab_summary import MzTabSummaryExtractor
from .netcdf_summary import NetCDFSummaryExtractor
from .peptide_id_summary import (
    PeptideIdSummaryExtractor,
)
from .pixel_extent import PixelExtentExtractor
from .precursor_summary import PrecursorSummaryExtractor
from .spectrum_stats import SpectrumStatsExtractor

__all__ = [
    "FCSSummaryExtractor",
    "JcampSummaryExtractor",
    "MGFSummaryExtractor",
    "MzTabSummaryExtractor",
    "NetCDFSummaryExtractor",
    "PeptideIdSummaryExtractor",
    "PixelExtentExtractor",
    "PrecursorSummaryExtractor",
    "SpectrumStatsExtractor",
]
