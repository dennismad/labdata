"""Base interface for format parsers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from labdata.parser_config.schema import ExtractedValue, ParserConfigSpec


class Parser(ABC):
    """A format parser knows how to navigate a file format.

    Format parsers are reusable across many parser configs. A config for
    a Thermo Q-Exactive mzML file uses the XML parser; a config for a
    Bruker JSON export uses the JSON parser. The parser implements the
    navigation; the config declares what to look for.
    """

    @abstractmethod
    def extract(self, path: Path, config: ParserConfigSpec) -> list[ExtractedValue]:
        """Read ``path`` and return the metadata values declared in ``config``."""


class ParserError(Exception):
    """Raised when a file cannot be parsed (corrupt, wrong format, etc.)."""
