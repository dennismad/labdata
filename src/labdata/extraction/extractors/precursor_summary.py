"""precursor_summary for mzML/mzXML/mzData/imzML.

Tracks precursor m/z and isolation window info for MS2 (or higher)
spectra. Returns an empty payload if the file has no fragmentation
spectra.

Outputs:
  precursor_count          int
  precursor_mz_range        {min, max} | None
  isolation_window_count    int  (count of windows that had an explicit width)
  charge_state_distribution {"2": N, "3": M, ...}
"""
from __future__ import annotations

import contextlib
import logging
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar

from lxml import etree

from ..base import Extractor
from ..registry import register_extractor
from .spectrum_stats import _MS_LEVEL_ACC, _clear_element, _local

log = logging.getLogger(__name__)

# cvParam accessions.
_SELECTED_ION_MZ_ACC = "MS:1000744"
_ISOLATION_WINDOW_TARGET_ACC = "MS:1000827"
_ISOLATION_WINDOW_LOWER_ACC = "MS:1000828"
_CHARGE_STATE_ACC = "MS:1000041"


def _find_cv_float(elem: etree._Element, accession: str) -> float | None:
    for cv in elem.iter():
        if _local(cv.tag) == "cvParam" and cv.get("accession") == accession:
            raw = cv.get("value")
            if raw is None:
                return None
            try:
                return float(raw)
            except (TypeError, ValueError):
                return None
    return None


def _find_cv_int(elem: etree._Element, accession: str) -> int | None:
    for cv in elem.iter():
        if _local(cv.tag) == "cvParam" and cv.get("accession") == accession:
            raw = cv.get("value")
            if raw is None:
                return None
            try:
                return int(raw)
            except (TypeError, ValueError):
                return None
    return None


@register_extractor
class PrecursorSummaryExtractor(Extractor):
    name: ClassVar[str] = "precursor_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["mzML", "mzXML", "mzData", "imzML"]

    def extract(self, path: Path) -> dict[str, Any]:
        ext = path.suffix.lower()
        if ext == ".mzxml":
            return self._extract_mzxml(path)
        return self._extract_xml_like(path)

    def _extract_xml_like(self, path: Path) -> dict[str, Any]:
        precursors: list[float] = []
        charge_states: Counter[int] = Counter()
        windows = 0
        n = 0

        for _, elem in etree.iterparse(str(path), events=("end",)):
            if _local(elem.tag) != "spectrum":
                continue
            ms_level = _find_cv_int(elem, _MS_LEVEL_ACC)
            if ms_level is None or ms_level < 2:
                _clear_element(elem)
                continue
            # Look for any selectedIon m/z within this spectrum.
            for sel in elem.iter():
                if _local(sel.tag) != "selectedIon":
                    continue
                mz = _find_cv_float(sel, _SELECTED_ION_MZ_ACC)
                if mz is not None:
                    precursors.append(mz)
                    n += 1
                charge = _find_cv_int(sel, _CHARGE_STATE_ACC)
                if charge is not None:
                    charge_states[charge] += 1
            # Isolation window width: at least one of the two cv params.
            if _find_cv_float(elem, _ISOLATION_WINDOW_LOWER_ACC) is not None or _find_cv_float(
                elem, _ISOLATION_WINDOW_TARGET_ACC
            ) is not None:
                windows += 1
            _clear_element(elem)

        return {
            "precursor_count": n,
            "precursor_mz_range": (
                {"min": min(precursors), "max": max(precursors)} if precursors else None
            ),
            "isolation_window_count": windows,
            "charge_state_distribution": dict(charge_states),
        }

    def _extract_mzxml(self, path: Path) -> dict[str, Any]:
        precursors: list[float] = []
        charge_states: Counter[int] = Counter()
        n = 0

        for _, elem in etree.iterparse(str(path), events=("end",)):
            if _local(elem.tag) != "scan":
                continue
            try:
                ms_level = int(elem.get("msLevel", "0"))
            except (TypeError, ValueError):
                ms_level = 0
            if ms_level < 2:
                _clear_element(elem)
                continue
            for pmz in elem.iter():
                if _local(pmz.tag) != "precursorMz":
                    continue
                text = (pmz.text or "").strip()
                if text:
                    with contextlib.suppress(ValueError):
                        precursors.append(float(text))
                        n += 1
                charge = pmz.get("precursorCharge")
                if charge is not None:
                    with contextlib.suppress(ValueError):
                        charge_states[int(charge)] += 1
            _clear_element(elem)

        return {
            "precursor_count": n,
            "precursor_mz_range": (
                {"min": min(precursors), "max": max(precursors)} if precursors else None
            ),
            "isolation_window_count": 0,  # mzXML doesn't have an explicit isolation window
            "charge_state_distribution": dict(charge_states),
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("precursor_count", 0) or 0)
        rng = data.get("precursor_mz_range")
        if rng and rng.get("min") is not None:
            return f"{n:,} precursors \u00b7 m/z {rng['min']:.1f}-{rng['max']:.1f}"
        return f"{n:,} precursors"
