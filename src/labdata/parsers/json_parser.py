"""JSON-based format parser (mzMLb-sidecar, Waters .JSON exports, etc.)."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jsonpath_ng.ext import parse as jsonpath_parse

from labdata.parser_config.schema import (
    ExtractedValue,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.base import Parser, ParserError


class JsonParser(Parser):
    """Generic JSON parser using jsonpath-ng for path expressions."""

    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        import json

        self._enforce_size(path, config)
        try:
            with path.open("r", encoding=config.text_encoding) as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            raise ParserError(f"Failed to parse {path} as JSON: {e}") from e

        results: list[ExtractedValue] = []
        for field in config.fields:
            if field.jsonpath is None:
                continue
            results.extend(self._extract_field(data, field, config))
        return results

    def _extract_field(
        self, data: Any, field: FieldExtraction, config: ParserConfigSpec
    ) -> list[ExtractedValue]:
        try:
            expr = jsonpath_parse(field.jsonpath)
        except Exception as e:
            raise ParserError(
                f"Field {field.key!r} has invalid jsonpath {field.jsonpath!r}: {e}"
            ) from e

        matches = [m.value for m in expr.find(data)]
        if not matches:
            if field.required and config.strict:
                raise ParserError(
                    f"Required field {field.key!r} (jsonpath {field.jsonpath!r}) not found"
                )
            if field.default is not None:
                matches = [field.default]
            else:
                return []
        if not field.multi:
            matches = matches[:1]

        values: list[ExtractedValue] = []
        for raw in matches:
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

    def _apply_maps(
        self, raw: Any, field: FieldExtraction
    ) -> tuple[Any, str | None]:
        if field.value_map is not None:
            text = str(raw)
            if text in field.value_map:
                raw = field.value_map[text]
        ontology_term: str | None = field.ontology_term
        if field.ontology_term_map is not None:
            text = str(raw)
            if text in field.ontology_term_map:
                ontology_term = field.ontology_term_map[text]
        return raw, ontology_term

    def _coerce_typed(
        self, raw: Any, field: FieldExtraction
    ) -> str | int | float | datetime | None:
        if field.type == FieldType.STRING:
            return str(raw)
        if field.type == FieldType.INT:
            try:
                return int(raw)
            except (ValueError, TypeError):
                return None
        if field.type == FieldType.FLOAT:
            try:
                return float(raw)
            except (ValueError, TypeError):
                return None
        if field.type == FieldType.DATETIME:
            return self._parse_datetime(str(raw), field.datetime_format)
        return str(raw)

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
