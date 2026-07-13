"""FCS (Flow Cytometry Standard) 3.0 / 3.1 parser.

FCS files are structured in segments:
  HEADER  (58 bytes, ASCII offsets to TEXT, DATA, ANALYSIS segments)
  TEXT    (key=value;key=value;...; metadata)
  DATA    (binary, format depends on $DATATYPE / $BYTEORD)
  ANALYSIS (text, optional)

This parser reads the header, slices the TEXT segment, parses the
key=value pairs, and resolves each field's ``fcs_keyword`` to a value.
The binary DATA segment is ignored.

FCS keywords are typically prefixed with ``$`` (e.g. ``$SRC``,
``$EXP``, ``$INST``); the keyword in the config should match the
string between the ``$`` and the ``=`` sign.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from labdata.parser_config.schema import (
    ExtractedValue,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.base import Parser, ParserError


class FCSParser(Parser):
    """FCS 3.0/3.1 parser."""

    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        self._enforce_size(path, config)
        try:
            with path.open("rb") as f:
                header_text = f.read(58)
        except OSError as e:
            raise ParserError(f"Failed to read {path}: {e}") from e

        try:
            offsets = self._parse_header(header_text)
        except ValueError as e:
            raise ParserError(f"Invalid FCS header in {path}: {e}") from e

        text_start, text_end = offsets["text"]
        try:
            with path.open("rb") as f:
                f.seek(text_start)
                text_bytes = f.read(text_end - text_start + 1)
        except OSError as e:
            raise ParserError(f"Failed to read TEXT segment: {e}") from e

        keywords = self._parse_text_segment(text_bytes)

        results: list[ExtractedValue] = []
        for field in config.fields:
            if field.fcs_keyword is None:
                continue
            value = keywords.get(field.fcs_keyword.upper())
            if value is None:
                if field.required and config.strict:
                    raise ParserError(
                        f"Required FCS keyword {field.fcs_keyword!r} not found"
                    )
                if field.default is not None:
                    value = str(field.default)
                else:
                    continue
            value, ontology_term = self._apply_maps(value, field)
            if value is None:
                continue
            coerced = self._coerce(value, field)
            if coerced is None:
                continue
            results.append(
                ExtractedValue(
                    key=field.key,
                    value=coerced,
                    ontology_term=ontology_term,
                )
            )
        return results

    @staticmethod
    def _parse_header(header_text: bytes) -> dict[str, tuple[int, int]]:
        """Parse the 58-byte FCS header. Returns offsets keyed by segment."""
        if len(header_text) < 58:
            raise ValueError("header is shorter than 58 bytes")

        def field(off: int, length: int) -> str:
            return header_text[off : off + length].decode("ascii", errors="replace").strip()

        try:
            text_start = int(field(10, 8))
            text_end = int(field(18, 8))
            data_start = int(field(26, 8))
            data_end = int(field(34, 8))
            analysis_start = int(field(42, 8))
            analysis_end = int(field(50, 8))
        except ValueError as e:
            raise ValueError(f"non-numeric offset: {e}") from e
        return {
            "text": (text_start, text_end),
            "data": (data_start, data_end),
            "analysis": (analysis_start, analysis_end),
        }

    @staticmethod
    def _parse_text_segment(text_bytes: bytes) -> dict[str, str]:
        """Parse key=value;key=value;... into a dict. Keys are uppercased.

        The delimiter is taken from the leading byte of the segment, per
        the FCS 3.0+ spec; we fall back to ``;`` if it isn't recognizable.
        """
        if not text_bytes:
            return {}
        delimiter = chr(text_bytes[0])
        body = text_bytes[1:]
        text = body.decode("ascii", errors="replace")
        pairs: dict[str, str] = {}
        for chunk in text.split(delimiter):
            if "=" not in chunk:
                continue
            k, _, v = chunk.partition("=")
            k = k.strip().upper()
            if k:
                pairs[k] = v.strip()
        return pairs

    def _apply_maps(self, raw: str, field: FieldExtraction) -> tuple[str | None, str | None]:
        if field.value_map is not None and raw in field.value_map:
            raw = field.value_map[raw]
        ontology_term: str | None = field.ontology_term
        if field.ontology_term_map is not None and raw in field.ontology_term_map:
            ontology_term = field.ontology_term_map[raw]
        return raw, ontology_term

    def _coerce(self, value: str, field: FieldExtraction) -> Any:
        if field.type == FieldType.STRING:
            return value
        if field.type == FieldType.INT:
            try:
                return int(value)
            except ValueError:
                return None
        if field.type == FieldType.FLOAT:
            try:
                return float(value)
            except ValueError:
                return None
        if field.type == FieldType.DATETIME:
            return self._parse_datetime(value, field.datetime_format)
        return value

    @staticmethod
    def _parse_datetime(text: str, fmt: str | None) -> datetime | None:
        if not text:
            return None
        if fmt:
            try:
                return datetime.strptime(text, fmt).replace(tzinfo=UTC)
            except ValueError:
                return None
        for candidate in (text, text.replace("Z", "+00:00")):
            try:
                dt = datetime.fromisoformat(candidate)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt
            except ValueError:
                continue
        return None
