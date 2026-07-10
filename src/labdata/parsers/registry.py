"""Parser registry: maps format_parser names to parser classes."""
from __future__ import annotations

from labdata.parsers.base import Parser
from labdata.parsers.fcs_parser import FCSParser
from labdata.parsers.json_parser import JsonParser
from labdata.parsers.netcdf_parser import NetCDFParser
from labdata.parsers.text_parser import TextParser
from labdata.parsers.xml_parser import XmlParser

_REGISTRY: dict[str, type[Parser]] = {
    "xml": XmlParser,
    "json": JsonParser,
    "text": TextParser,
    "netcdf": NetCDFParser,
    "fcs": FCSParser,
}


def get_parser(format_parser: str) -> Parser:
    """Return a parser instance for the given format_parser name."""
    if format_parser not in _REGISTRY:
        raise ValueError(
            f"Unknown format_parser {format_parser!r}. "
            f"Available: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[format_parser]()


def register_parser(name: str, parser_cls: type[Parser]) -> None:
    """Register a custom format parser. Useful for plugins."""
    _REGISTRY[name] = parser_cls


def available_parsers() -> list[str]:
    return sorted(_REGISTRY)
