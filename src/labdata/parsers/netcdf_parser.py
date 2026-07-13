"""netCDF (AIA / ANDI) parser.

netCDF is the binary container for chromatography and some mass
spectrometry data, defined by the AIA/ANDI chromatography interchange
spec. The parser opens the file with ``netCDF4`` and resolves each
field's ``netcdf_path`` against either:

- a global attribute (string by default; ``str()`` of the value)
- a variable, taking element 0 (or the scalar if 0-dim)

A ``value_map`` on the field can normalize the result before storage.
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


class NetCDFParser(Parser):
    """Generic netCDF parser."""

    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        self._enforce_size(path, config)
        try:
            import netCDF4
        except ImportError as e:
            raise ParserError(
                "netcdf4 package is required for the netcdf format_parser. "
                "Install it with `pip install netCDF4`."
            ) from e

        try:
            ds = netCDF4.Dataset(str(path), "r")
        except (OSError, Exception) as e:
            raise ParserError(f"Failed to open {path} as netCDF: {e}") from e

        with ds:
            results: list[ExtractedValue] = []
            for field in config.fields:
                if field.netcdf_path is None:
                    continue
                raw = self._lookup(ds, field.netcdf_path)
                if raw is None:
                    if field.required and config.strict:
                        raise ParserError(
                            f"Required field {field.key!r} "
                            f"(netcdf_path {field.netcdf_path!r}) not found"
                        )
                    if field.default is not None:
                        raw = field.default
                    else:
                        continue
                value, ontology_term = self._apply_maps(raw, field)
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
    def _lookup(ds: Any, path: str) -> Any:
        if path in ds.ncattrs():
            return ds.getncattr(path)
        if path in ds.variables:
            var = ds.variables[path]
            if var.shape == ():
                return var[()]
            try:
                return var[0]
            except IndexError:
                return None
        return None

    def _apply_maps(self, raw: Any, field: FieldExtraction) -> tuple[Any, str | None]:
        text = str(raw)
        if field.value_map is not None and text in field.value_map:
            text = field.value_map[text]
        ontology_term: str | None = field.ontology_term
        if field.ontology_term_map is not None and text in field.ontology_term_map:
            ontology_term = field.ontology_term_map[text]
        return text, ontology_term

    def _coerce(self, value: Any, field: FieldExtraction) -> Any:
        if field.type == FieldType.STRING:
            return str(value)
        if field.type == FieldType.INT:
            try:
                return int(float(value))
            except (ValueError, TypeError):
                return None
        if field.type == FieldType.FLOAT:
            try:
                return float(value)
            except (ValueError, TypeError):
                return None
        if field.type == FieldType.DATETIME:
            return self._parse_datetime(str(value), field.datetime_format)
        return str(value)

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
