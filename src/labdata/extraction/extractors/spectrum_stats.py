"""spectrum_stats extractor for the mzML/mzXML/mzData/imzML family.

Streams the file with ``lxml.iterparse`` so a multi-GB mzML never lands
in memory as a single tree (Decision 2 in tasks/extraction_plan.md).

Outputs:
  spectrum_count          int
  ms_level_counts         {"1": N, "2": M, ...}
  base_peak_intensity     float | None  (from cvParam MS:1000505 / mzXML attr)
  retention_time_range    {min, max, unit}  in minutes (mzML default unit)
  has_chromatogram        bool
"""
from __future__ import annotations

import contextlib
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar

from lxml import etree

from ..base import Extractor
from ..registry import register_extractor

log = logging.getLogger(__name__)


# cvParam accessions we care about.
_MS_LEVEL_ACC = "MS:1000511"
_SCAN_START_TIME_ACC = "MS:1000016"
_BASE_PEAK_INTENSITY_ACC = "MS:1000505"
# UO unit accessions.
_UO_SECOND = "UO:0000010"
_UO_MINUTE = "UO:0000033"

# mzXML: ISO 8601 duration like "PT0.5S", "PT1M30S".
_ISO_DURATION_RE = re.compile(
    r"^PT(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?$"
)


def _local(tag: str) -> str:
    """Strip the XML namespace from a tag like '{ns}spectrum' -> 'spectrum'."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _find_cv(elem: etree._Element, accession: str) -> etree._Element | None:
    """Return the first cvParam with the given accession under ``elem``, or None."""
    for cv in elem.iter():
        if _local(cv.tag) == "cvParam" and cv.get("accession") == accession:
            return cv
    return None


def _find_cv_int(elem: etree._Element, accession: str) -> int | None:
    cv = _find_cv(elem, accession)
    if cv is None:
        return None
    raw = cv.get("value")
    if raw is None:
        return None
    try:
        return int(raw)
    except (ValueError, TypeError):
        return None


def _find_cv_float(elem: etree._Element, accession: str) -> float | None:
    cv = _find_cv(elem, accession)
    if cv is None:
        return None
    raw = cv.get("value")
    if raw is None:
        return None
    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


def _clear_element(elem: etree._Element) -> None:
    """Free memory by clearing ``elem`` and its preceding siblings."""
    elem.clear()
    parent = elem.getparent()
    if parent is None:
        return
    while elem.getprevious() is not None:
        del parent[0]


def _iso_duration_to_minutes(s: str | None) -> float | None:
    if not s:
        return None
    m = _ISO_DURATION_RE.match(s)
    if not m:
        return None
    hours = float(m.group("hours") or 0)
    minutes = float(m.group("minutes") or 0)
    seconds = float(m.group("seconds") or 0)
    total = hours * 60 + minutes + seconds / 60.0
    return total


@register_extractor
class SpectrumStatsExtractor(Extractor):
    name: ClassVar[str] = "spectrum_stats"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["mzML", "mzXML", "mzData", "imzML"]

    def extract(self, path: Path) -> dict[str, Any]:
        ext = path.suffix.lower()
        if ext in (".mzxml",):
            return self._extract_mzxml(path)
        if ext in (".mzdata",):
            return self._extract_mzdata_like_mzml(path)
        # mzML and imzML share the cvParam-based structure.
        return self._extract_mzml_like(path)

    def _extract_mzml_like(self, path: Path) -> dict[str, Any]:
        ms_levels: Counter[int] = Counter()
        rt_values: list[float] = []
        base_peak: float | None = None
        has_chromatogram = False
        n = 0

        for _, elem in etree.iterparse(str(path), events=("end",)):
            tag = _local(elem.tag)
            if tag == "spectrum":
                n += 1
                ml = _find_cv_int(elem, _MS_LEVEL_ACC)
                if ml is not None:
                    ms_levels[ml] += 1
                rt_cv = _find_cv(elem, _SCAN_START_TIME_ACC)
                if rt_cv is not None:
                    raw = rt_cv.get("value")
                    if raw is not None:
                        try:
                            rt = float(raw)
                            unit = rt_cv.get("unitAccession")
                            if unit == _UO_SECOND:
                                rt = rt / 60.0
                            rt_values.append(rt)
                        except ValueError:
                            pass
                if base_peak is None:
                    base_peak = _find_cv_float(elem, _BASE_PEAK_INTENSITY_ACC)
                _clear_element(elem)
            elif tag == "chromatogram":
                has_chromatogram = True
                _clear_element(elem)

        return {
            "spectrum_count": n,
            "ms_level_counts": dict(ms_levels),
            "base_peak_intensity": base_peak,
            "retention_time_range": {
                "min": min(rt_values) if rt_values else None,
                "max": max(rt_values) if rt_values else None,
                "unit": "minute",
            },
            "has_chromatogram": has_chromatogram,
        }

    def _extract_mzdata_like_mzml(self, path: Path) -> dict[str, Any]:
        # mzData uses the same cvParam layout as mzML for ms level and
        # scan start time. Retention time is also surfaced via
        # spectrumInstrument/@msRetentionTime, but the cvParam form is
        # the PSI-MS-canonical source and is what we look for.
        return self._extract_mzml_like(path)

    def _extract_mzxml(self, path: Path) -> dict[str, Any]:
        ms_levels: Counter[int] = Counter()
        rt_values: list[float] = []
        base_peak: float | None = None
        n = 0

        for _, elem in etree.iterparse(str(path), events=("end",)):
            if _local(elem.tag) != "scan":
                continue
            n += 1
            try:
                ml = int(elem.get("msLevel", "0"))
            except (TypeError, ValueError):
                ml = 0
            if ml > 0:
                ms_levels[ml] += 1
            rt = _iso_duration_to_minutes(elem.get("retentionTime"))
            if rt is not None:
                rt_values.append(rt)
            if base_peak is None:
                bp_str = elem.get("basePeakIntensity")
                if bp_str is not None:
                    with contextlib.suppress(ValueError):
                        base_peak = float(bp_str)
            _clear_element(elem)

        return {
            "spectrum_count": n,
            "ms_level_counts": dict(ms_levels),
            "base_peak_intensity": base_peak,
            "retention_time_range": {
                "min": min(rt_values) if rt_values else None,
                "max": max(rt_values) if rt_values else None,
                "unit": "minute",
            },
            "has_chromatogram": False,
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("spectrum_count", 0) or 0)
        bp = data.get("base_peak_intensity")
        if bp is not None:
            return f"{n:,} spectra · base peak {bp:.2e}"
        return f"{n:,} spectra"
