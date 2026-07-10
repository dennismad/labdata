"""pixel_extent extractor for imzML.

imzML files have per-spectrum pixel position cvParams
(MS:1000824 = pixel x, MS:1000825 = pixel y). The extractor counts
distinct pixel positions and reports the bounding box.

Outputs:
  pixel_count            int  (count of distinct (x, y) positions)
  x_range                {min, max} | None
  y_range                {min, max} | None
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from lxml import etree

from ..base import Extractor
from ..registry import register_extractor
from .spectrum_stats import _clear_element, _find_cv_float, _local

_PIXEL_X_ACC = "MS:1000824"
_PIXEL_Y_ACC = "MS:1000825"


@register_extractor
class PixelExtentExtractor(Extractor):
    name: ClassVar[str] = "pixel_extent"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["imzML"]

    def extract(self, path: Path) -> dict[str, Any]:
        xs: list[float] = []
        ys: list[float] = []
        seen: set[tuple[float, float]] = set()

        for _, elem in etree.iterparse(str(path), events=("end",)):
            if _local(elem.tag) != "spectrum":
                continue
            x = _find_cv_float(elem, _PIXEL_X_ACC)
            y = _find_cv_float(elem, _PIXEL_Y_ACC)
            if x is not None and y is not None:
                key = (x, y)
                if key not in seen:
                    seen.add(key)
                    xs.append(x)
                    ys.append(y)
            _clear_element(elem)

        return {
            "pixel_count": len(seen),
            "x_range": {"min": min(xs), "max": max(xs)} if xs else None,
            "y_range": {"min": min(ys), "max": max(ys)} if ys else None,
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("pixel_count", 0) or 0)
        xr = data.get("x_range") or {}
        yr = data.get("y_range") or {}
        if xr.get("min") is not None and yr.get("min") is not None:
            return (
                f"{n:,} pixels \u00b7 x:{xr['min']:.0f}-{xr['max']:.0f} "
                f"y:{yr['min']:.0f}-{yr['max']:.0f}"
            )
        return f"{n:,} pixels"
