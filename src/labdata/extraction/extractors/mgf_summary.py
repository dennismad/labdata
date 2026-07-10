"""mgf_summary extractor for Mascot Generic Format peak lists.

Outputs:
  spectrum_count          int
  total_peak_count         int
  charge_distribution     {"2": N, "3": M, ...}  (string keys)
  precursor_mz_range       {min, max} | None
  titles_sample            [str, ...]  (up to 3)
"""
from __future__ import annotations

import contextlib
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar

from ..base import Extractor
from ..registry import register_extractor


@register_extractor
class MGFSummaryExtractor(Extractor):
    name: ClassVar[str] = "mgf_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["MGF"]

    def extract(self, path: Path) -> dict[str, Any]:
        spectrum_count = 0
        total_peak_count = 0
        charge_dist: Counter[str] = Counter()
        precursor_mzs: list[float] = []
        titles: list[str] = []

        # Reusable buffer for the current block (peaks + meta lines).
        in_block = False
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line == "BEGIN IONS":
                in_block = True
                spectrum_count += 1
                continue
            if line == "END IONS":
                in_block = False
                continue
            if not in_block:
                continue
            if line.startswith("TITLE="):
                titles.append(line[len("TITLE="):])
            elif line.startswith("CHARGE="):
                val = line[len("CHARGE="):].rstrip("+-")
                if val:
                    charge_dist[val] += 1
            elif line.startswith("PEPMASS="):
                val = line[len("PEPMASS="):].split()[0]
                with contextlib.suppress(ValueError):
                    precursor_mzs.append(float(val))
            else:
                # A peak row: "mz intensity" (or "mz intensity charge" or just "mz").
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        float(parts[0])
                        float(parts[1])
                    except ValueError:
                        continue
                    total_peak_count += 1

        return {
            "spectrum_count": spectrum_count,
            "total_peak_count": total_peak_count,
            "charge_distribution": dict(charge_dist),
            "precursor_mz_range": (
                {"min": min(precursor_mzs), "max": max(precursor_mzs)}
                if precursor_mzs
                else None
            ),
            "titles_sample": titles[:3],
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("spectrum_count", 0) or 0)
        peaks = int(data.get("total_peak_count", 0) or 0)
        return f"{n:,} spectra · {peaks:,} peaks"
