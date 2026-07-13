"""peptide_id_summary for mzIdentML.

Parses with lxml (the file is small: hundreds of KB at most) and
counts ProteinDetectionHypothesis, PeptideEvidence, and the distinct
sequences + modifications. Reports the search engine + database.

Outputs:
  protein_count          int
  peptide_count          int
  distinct_sequences     int
  modifications          [str, ...]
  search_engine          str | None
  search_database        str | None
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from lxml import etree

from ..base import Extractor
from ..registry import register_extractor


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


@register_extractor
class PeptideIdSummaryExtractor(Extractor):
    name: ClassVar[str] = "peptide_id_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["mzIdentML"]

    def extract(self, path: Path) -> dict[str, Any]:
        try:
            tree = etree.parse(str(path))
        except etree.XMLSyntaxError as e:
            return {
                "protein_count": 0,
                "peptide_count": 0,
                "distinct_sequences": 0,
                "modifications": [],
                "search_engine": None,
                "search_database": None,
                "error": f"XML parse error: {e}",
            }
        root = tree.getroot()

        proteins = [
            e for e in root.iter() if _local(e.tag) == "ProteinDetectionHypothesis"
        ]
        peptides = [
            e for e in root.iter() if _local(e.tag) == "PeptideEvidence"
        ]
        sequences = {p.get("peptide_ref") for p in peptides if p.get("peptide_ref")}

        modifications: set[str] = set()
        for element in root.iter():
            if _local(element.tag) != "Modification":
                continue
            name = element.get("name") or element.get("monoisotopicMassDelta")
            if name:
                modifications.add(name)

        software = None
        for element in root.iter():
            if _local(element.tag) == "AnalysisSoftware":
                software = element.get("name")
                break

        db_name = None
        for db in root.iter():
            if _local(db.tag) != "SearchDatabase":
                continue
            for up in db.iter():
                if _local(up.tag) == "userParam":
                    name = up.get("name")
                    if name:
                        db_name = name
                        break
            if db_name:
                break

        return {
            "protein_count": len(proteins),
            "peptide_count": len(peptides),
            "distinct_sequences": len(sequences),
            "modifications": sorted(modifications),
            "search_engine": software,
            "search_database": db_name,
        }

    def headline(self, data: dict[str, Any]) -> str:
        proteins = int(data.get("protein_count", 0) or 0)
        peptides = int(data.get("peptide_count", 0) or 0)
        return f"{proteins:,} proteins · {peptides:,} peptides"
