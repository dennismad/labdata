"""jcamp_summary for JCAMP-DX files.

Lines starting with '##' are key/value metadata; the data block
(XYDATA, XYPOINTS) is large and we deliberately don't parse it. We
report header facts only.

Outputs:
  data_type              str | None
  data_points            int | None   (from ##NPOINTS / ##XYPOINTS)
  x_range                {min, max} | None
  observe_nucleus        str | None
  observe_frequency      float | None
"""
from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any, ClassVar

from ..base import Extractor
from ..registry import register_extractor

_XYPOINTS_RE = re.compile(r"^\(\s*X\s*\+\+\s*\(\s*Y\s*\.\.\s*Y\s*\)\s*\)")


def _parse_xypoints_count(spec: str) -> int | None:
    """##XYPOINTS=(X++(Y..Y)) is constant; the count is the line of data."""
    # JCAMP-DX stores the actual count in the data block, not the header.
    # The header is purely structural. We return None here and let the
    # caller read ##NPOINTS if present, or count data rows separately.
    return None


@register_extractor
class JcampSummaryExtractor(Extractor):
    name: ClassVar[str] = "jcamp_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["JCAMP-DX"]

    def extract(self, path: Path) -> dict[str, Any]:
        data_points: int | None = None
        x_factor = 1.0
        first_x: float | None = None
        last_x: float | None = None
        data_type: str | None = None
        observe_nucleus: str | None = None
        observe_frequency: float | None = None
        xydata_rows: int = 0

        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.rstrip()
            if not line.startswith("##"):
                # Inside the data block — count non-empty rows.
                if line.strip():
                    xydata_rows += 1
                continue
            if "=" not in line:
                continue
            key, _, value = line[2:].partition("=")
            value = value.strip()
            if key == "DATA TYPE":
                data_type = value
            elif key == "XFACTOR":
                with contextlib.suppress(ValueError):
                    x_factor = float(value)
            elif key == "FIRSTX":
                with contextlib.suppress(ValueError):
                    first_x = float(value) * x_factor
            elif key == "LASTX":
                with contextlib.suppress(ValueError):
                    last_x = float(value) * x_factor
            elif key == "NPOINTS":
                with contextlib.suppress(ValueError):
                    data_points = int(value)
            elif key == "XYPOINTS":
                # ##XYPOINTS=(X++(Y..Y)) — fixed form, real count comes
                # from the data block. We use the row count as a proxy.
                if data_points is None and xydata_rows > 0:
                    data_points = xydata_rows
            elif key == ".OBSERVE NUCLEUS":
                observe_nucleus = value
            elif key == ".OBSERVE FREQUENCY":
                with contextlib.suppress(ValueError):
                    observe_frequency = float(value)

        # Fallback: if no NPOINTS was found, use the row count.
        if data_points is None and xydata_rows > 0:
            data_points = xydata_rows

        x_range: dict[str, float] | None = None
        if first_x is not None and last_x is not None:
            x_range = {"min": min(first_x, last_x), "max": max(first_x, last_x)}

        return {
            "data_type": data_type,
            "data_points": data_points,
            "x_range": x_range,
            "observe_nucleus": observe_nucleus,
            "observe_frequency": observe_frequency,
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("data_points", 0) or 0)
        dt = data.get("data_type") or "spectrum"
        return f"{n:,} points · {dt}"
