"""Text/regex-based format parser (mzData-style, custom tab-delimited, etc.)."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

from labdata.parser_config.schema import (
    ExtractedValue,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.base import Parser, ParserError


class TextParser(Parser):
    """Parser for text files. Reads the whole file and applies regexes.

    Suitable for small text-based metadata files. For mzData (XML) prefer
    the XML parser.
    """

    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        self._enforce_size(path, config)
        try:
            content = path.read_text(encoding=config.text_encoding, errors="replace")
        except OSError as e:
            raise ParserError(f"Failed to read {path}: {e}") from e

        results: list[ExtractedValue] = []
        for field in config.fields:
            if field.regex is None:
                continue
            results.extend(self._extract_field(content, field, config))
        return results

    def _extract_field(
        self, content: str, field: FieldExtraction, config: ParserConfigSpec
    ) -> list[ExtractedValue]:
        regex = field.regex
        if regex is None:
            return []
        try:
            pattern = re.compile(regex, re.MULTILINE)
        except re.error as e:
            raise ParserError(
                f"Field {field.key!r} has invalid regex: {e}"
            ) from e

        if field.multi:
            raw_matches = [m.group(field.regex_group) for m in pattern.finditer(content)]
        else:
            m = pattern.search(content)
            raw_matches = [m.group(field.regex_group)] if m else []

        if not raw_matches or all(r is None or r == "" for r in raw_matches):
            if field.required and config.strict:
                raise ParserError(
                    f"Required field {field.key!r} (regex {field.regex!r}) not found"
                )
            if field.default is not None:
                raw_matches = [field.default]
            else:
                return []

        values: list[ExtractedValue] = []
        for raw in raw_matches:
            if raw is None or raw == "":
                continue
            value, ontology_term = self._apply_maps(raw, field)
            if value is None:
                continue
            coerced = self._coerce_typed(value, field)
            if coerced is None:
                continue
            values.append(
                ExtractedValue(
                    key=field.key,
                    value=coerced,
                    ontology_term=ontology_term,
                )
            )
        return values

    def _apply_maps(self, raw: str, field: FieldExtraction) -> tuple[str | None, str | None]:
        text = raw.strip()
        if not text:
            return None, None
        if field.value_map is not None and text in field.value_map:
            text = field.value_map[text]
        ontology_term: str | None = field.ontology_term
        if field.ontology_term_map is not None and text in field.ontology_term_map:
            ontology_term = field.ontology_term_map[text]
        return text, ontology_term

    def _coerce_typed(
        self, text: str, field: FieldExtraction
    ) -> str | int | float | datetime | None:
        if field.type == FieldType.STRING:
            return text
        if field.type == FieldType.INT:
            try:
                return int(text)
            except ValueError:
                return None
        if field.type == FieldType.FLOAT:
            try:
                return float(text)
            except ValueError:
                return None
        if field.type == FieldType.DATETIME:
            return self._parse_datetime(text, field.datetime_format)
        return text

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
