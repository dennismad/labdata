"""XML-based format parser (mzML, mzXML, mzData, ...)."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lxml import etree

from labdata.parser_config.schema import (
    ExtractedValue,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.base import Parser, ParserError


class XmlParser(Parser):
    """Generic XML parser.

    For each field, evaluates its xpath relative to the config's
    ``root_xpath`` (if set) or the document root. Selectors use
    ``local-name()`` to be namespace-agnostic, which is the common case
    for mzML/mzXML/mzData.

    For very large XML files, future work can switch to lxml.iterparse
    with a path-driven walker. For v1 we load the whole tree; mzML
    metadata blocks are typically small relative to spectrum data, and
    the default config does not require traversing into spectrumList.
    """

    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        self._enforce_size(path, config)
        try:
            parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
            tree = etree.parse(str(path), parser)
        except etree.XMLSyntaxError as e:
            raise ParserError(f"Failed to parse {path} as XML: {e}") from e

        root = tree.getroot()
        if config.root_xpath:
            matches = root.xpath(config.root_xpath, namespaces=config.namespaces)
            if not matches:
                if config.strict:
                    raise ParserError(
                        f"root_xpath {config.root_xpath!r} matched no elements in {path}"
                    )
                return []
            context = matches[0]
        else:
            context = root

        results: list[ExtractedValue] = []
        for field in config.fields:
            if field.xpath is None:
                # Cross-format fields (e.g. file name) are handled by the
                # caller. Skip here.
                continue
            results.extend(self._extract_field(context, field, config))
        return results

    def _extract_field(
        self, context: Any, field: FieldExtraction, config: ParserConfigSpec
    ) -> list[ExtractedValue]:
        raw_matches = context.xpath(field.xpath, namespaces=config.namespaces)
        if not raw_matches:
            if field.required and config.strict:
                raise ParserError(
                    f"Required field {field.key!r} (xpath {field.xpath!r}) "
                    f"not found in {context}"
                )
            if field.default is not None:
                raw_matches = [field.default]
            else:
                return []
        if not field.multi:
            raw_matches = raw_matches[:1]

        values: list[ExtractedValue] = []
        for raw in raw_matches:
            value = self._coerce(raw, field)
            if value is None:
                continue
            value_str, ontology_term = self._apply_maps(value, field)
            if value_str is None:
                continue
            coerced = self._coerce_typed(value_str, field, original=value)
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
    ) -> tuple[str | None, str | None]:
        text = self._to_text(raw)
        if text is None:
            return None, None
        if field.value_map is not None and text in field.value_map:
            text = field.value_map[text]
        ontology_term: str | None = field.ontology_term
        if field.ontology_term_map is not None and text in field.ontology_term_map:
            ontology_term = field.ontology_term_map[text]
        return text, ontology_term

    @staticmethod
    def _to_text(raw: Any) -> str | None:
        if raw is None:
            return None
        if isinstance(raw, bool):
            return "true" if raw else "false"
        if isinstance(raw, (int, float)):
            return str(raw)
        return str(raw).strip() or None

    def _coerce_typed(
        self, text: str, field: FieldExtraction, *, original: Any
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

    def _coerce(self, raw: Any, field: FieldExtraction) -> Any:
        # For type datetime with an explicit format, defer to the typed step.
        if field.type == FieldType.DATETIME and isinstance(raw, str) and not field.datetime_format:
            return raw  # let typed step try ISO 8601
        return raw

    @staticmethod
    def _parse_datetime(text: str, fmt: str | None) -> datetime | None:
        if not text:
            return None
        if fmt:
            try:
                return datetime.strptime(text, fmt).replace(tzinfo=UTC)
            except ValueError:
                return None
        # Try ISO 8601 with optional fractional seconds and Z suffix.
        for candidate in (text, text.replace("Z", "+00:00")):
            try:
                dt = datetime.fromisoformat(candidate)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt
            except ValueError:
                continue
        return None
