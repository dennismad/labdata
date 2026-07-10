"""fcs_summary for FCS 3.0/3.1 flow cytometry files.

Reads the 58-byte header, slices the TEXT segment, parses the
key=value pairs, and reports event count, parameter count + names,
cytometer, and acquisition date.

The binary DATA segment is deliberately ignored.

Outputs:
  event_count            int
  parameter_count        int
  parameter_names        [str, ...]
  cytometer              str | None
  acquisition_date       str | None
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from ..base import Extractor
from ..registry import register_extractor


@register_extractor
class FCSSummaryExtractor(Extractor):
    name: ClassVar[str] = "fcs_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["FCS"]

    def extract(self, path: Path) -> dict[str, Any]:
        with path.open("rb") as f:
            header_text = f.read(58)

        def field(off: int, length: int) -> str:
            return header_text[off : off + length].decode("ascii", errors="replace").strip()

        try:
            text_start = int(field(10, 8))
            text_end = int(field(18, 8))
        except ValueError:
            return self._empty()

        with path.open("rb") as f:
            f.seek(text_start)
            text_bytes = f.read(text_end - text_start + 1)

        delimiter = chr(text_bytes[0]) if text_bytes else ";"
        text = text_bytes[1:].decode("ascii", errors="replace") if text_bytes else ""
        keywords: dict[str, str] = {}
        for chunk in text.split(delimiter):
            if "=" not in chunk:
                continue
            k, _, v = chunk.partition("=")
            k = k.strip().upper()
            if k:
                keywords[k] = v.strip()

        try:
            param_count = int(keywords.get("$PAR", "0"))
        except ValueError:
            param_count = 0
        try:
            event_count = int(keywords.get("$TOT", "0"))
        except ValueError:
            event_count = 0

        parameter_names: list[str] = []
        for i in range(1, param_count + 1):
            parameter_names.append(
                keywords.get(f"$P{i}S") or keywords.get(f"$P{i}N") or f"P{i}"
            )

        return {
            "event_count": event_count,
            "parameter_count": param_count,
            "parameter_names": parameter_names,
            "cytometer": keywords.get("$INST") or None,
            "acquisition_date": keywords.get("$DATE") or None,
        }

    def _empty(self) -> dict[str, Any]:
        return {
            "event_count": 0,
            "parameter_count": 0,
            "parameter_names": [],
            "cytometer": None,
            "acquisition_date": None,
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("event_count", 0) or 0)
        params = int(data.get("parameter_count", 0) or 0)
        return f"{n:,} events · {params} parameters"
