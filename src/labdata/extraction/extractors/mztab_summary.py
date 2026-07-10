"""mztab_summary for mzTab.

mzTab is a TSV format: header rows start with MTD, data rows start
with PRT (protein), SML (small molecule), or PSM (peptide-spectrum
match), depending on the mode. We count rows in each section and pull
the mode / type from the metadata.

Outputs:
  version                 str | None
  mode                    str | None  (Summary, Complete, ...)
  type                    str | None  (Identification, Quantification, ...)
  protein_rows            int
  small_molecule_rows     int
  distinct_accessions     int  (best-effort from PRT row 2nd column)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from ..base import Extractor
from ..registry import register_extractor


@register_extractor
class MzTabSummaryExtractor(Extractor):
    name: ClassVar[str] = "mztab_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["mzTab"]

    def extract(self, path: Path) -> dict[str, Any]:
        metadata: dict[str, str] = {}
        prt_rows = 0
        sml_rows = 0
        accessions: set[str] = set()

        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw:
                continue
            parts = raw.split("\t")
            tag = parts[0]
            if tag == "MTD" and len(parts) >= 3:
                metadata[parts[1]] = parts[2]
            elif tag == "PRT":
                prt_rows += 1
                if len(parts) >= 2 and parts[1] and parts[1] not in ("null", "None"):
                    accessions.add(parts[1])
            elif tag == "SML":
                sml_rows += 1

        return {
            "version": metadata.get("mzTab-version"),
            "mode": metadata.get("mzTab-mode"),
            "type": metadata.get("mzTab-type"),
            "protein_rows": prt_rows,
            "small_molecule_rows": sml_rows,
            "distinct_accessions": len(accessions),
        }

    def headline(self, data: dict[str, Any]) -> str:
        prt = int(data.get("protein_rows", 0) or 0)
        sml = int(data.get("small_molecule_rows", 0) or 0)
        return f"{prt:,} proteins · {sml:,} small molecules"
