"""Pydantic schemas for parser configuration JSON files."""
from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class FieldType(StrEnum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    DATETIME = "datetime"


class DetectionRules(BaseModel):
    """Rules for identifying files that this config applies to."""

    model_config = ConfigDict(extra="forbid")

    extensions: list[str] = Field(default_factory=list)
    magic_bytes: str | None = None
    magic_bytes_offset: int = 0
    content_type: str | None = None
    max_size_bytes: int | None = None

    def matches(self, *, path: str, content_head: bytes, content_type: str | None) -> bool:
        if self.extensions:
            lower = path.lower()
            if not any(lower.endswith(ext.lower()) for ext in self.extensions):
                return False
        if self.magic_bytes is not None:
            offset = self.magic_bytes_offset
            needle = self.magic_bytes.encode("utf-8")
            if content_head[offset : offset + len(needle)] != needle:
                return False
        return self.content_type is None or content_type == self.content_type


class FieldExtraction(BaseModel):
    """One metadata field to extract from a file.

    Exactly one selector must be set. The parser that matches the config's
    ``format_parser`` will interpret it.
    """

    model_config = ConfigDict(extra="forbid")

    key: str
    type: FieldType = FieldType.STRING
    xpath: str | None = None
    jsonpath: str | None = None
    regex: str | None = None
    # netcdf: name of a global attribute or variable. Returns scalar.
    netcdf_path: str | None = None
    # fcs: name of a keyword in the TEXT segment, e.g. "$SRC".
    fcs_keyword: str | None = None
    # For regex: which capture group to use. Defaults to 1.
    regex_group: int = 1
    # If set, the matched raw value is looked up in this map and the
    # corresponding value is stored instead. Useful for cvParam accession
    # codes where the field is the term_id itself.
    value_map: dict[str, str] | None = None
    # Ontology: store the raw value AND link it to this term.
    ontology_term: str | None = None
    # OR: ontology terms keyed by raw value (for "this value means THIS term").
    ontology_term_map: dict[str, str] | None = None
    # Collect all matches instead of just the first.
    multi: bool = False
    # Coercion hints
    datetime_format: str | None = None
    # Static fallback
    default: Any = None
    required: bool = False

    @model_validator(mode="after")
    def _exactly_one_selector(self) -> FieldExtraction:
        selectors = [
            self.xpath,
            self.jsonpath,
            self.regex,
            self.netcdf_path,
            self.fcs_keyword,
        ]
        if sum(s is not None for s in selectors) != 1:
            raise ValueError(
                f"FieldExtraction {self.key!r} must have exactly one of "
                "xpath, jsonpath, regex, netcdf_path, or fcs_keyword"
            )
        if self.regex is not None:
            try:
                re.compile(self.regex)
            except re.error as e:
                raise ValueError(f"FieldExtraction {self.key!r} has invalid regex: {e}") from e
        return self


class ParserConfigSpec(BaseModel):
    """A parser configuration: how to detect a file and what to extract from it."""

    model_config = ConfigDict(extra="forbid")

    id: str
    description: str | None = None
    format: str
    format_parser: Literal["xml", "json", "text", "netcdf", "fcs"]
    detection: DetectionRules
    fields: list[FieldExtraction]
    # Optional: namespace map for xpath (e.g. {"mzml": "http://psi.hupo.org/ms/mzml"})
    namespaces: dict[str, str] | None = None
    # For XML: root context selector so xpath rules are relative.
    root_xpath: str | None = None
    # For text: path is read as one or more lines; this controls how.
    text_encoding: str = "utf-8"
    # If true, parse will fail loudly if a required field is missing.
    strict: bool = False
    version: int = 1


class ExtractedValue(BaseModel):
    """A single value extracted from a file."""

    model_config = ConfigDict(extra="forbid")

    key: str
    value: str | int | float | datetime
    ontology_term: str | None = None  # the term_id, e.g. "MS:1000031"
