"""Tests for the text/regex format parser."""
from __future__ import annotations

from pathlib import Path

import pytest

from labdata.parser_config.schema import (
    DetectionRules,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.text_parser import TextParser


@pytest.fixture
def text_file(tmp_path: Path) -> Path:
    content = (
        "INSTRUMENT_MODEL: Q Exactive Plus\n"
        "ACQUIRED_AT: 2026-04-15T09:00:00\n"
        "SCAN_POLARITY: positive\n"
        "SAMPLE: SA-001\n"
        "MS_LEVEL: 1\n"
    )
    p = tmp_path / "metadata.txt"
    p.write_text(content)
    return p


def _config(fields):
    return ParserConfigSpec(
        id="text_test",
        format="text",
        format_parser="text",
        detection=DetectionRules(extensions=[".txt"]),
        fields=fields,
    )


def test_text_parser_extracts_string(text_file):
    cfg = _config(
        [
            FieldExtraction(
                key="model",
                regex=r"INSTRUMENT_MODEL:\s*(.+)",
                type=FieldType.STRING,
            ),
        ]
    )
    values = TextParser().extract(text_file, cfg)
    assert values[0].value == "Q Exactive Plus"


def test_text_parser_extracts_int(text_file):
    cfg = _config(
        [
            FieldExtraction(
                key="ms_level",
                regex=r"MS_LEVEL:\s*(\d+)",
                type=FieldType.INT,
            ),
        ]
    )
    values = TextParser().extract(text_file, cfg)
    assert values[0].value == 1


def test_text_parser_extracts_datetime(text_file):
    cfg = _config(
        [
            FieldExtraction(
                key="ts",
                regex=r"ACQUIRED_AT:\s*(\S+)",
                type=FieldType.DATETIME,
            ),
        ]
    )
    values = TextParser().extract(text_file, cfg)
    assert values[0].value.year == 2026
    assert values[0].value.month == 4


def test_text_parser_value_map(text_file):
    cfg = _config(
        [
            FieldExtraction(
                key="polarity_norm",
                regex=r"SCAN_POLARITY:\s*(\S+)",
                type=FieldType.STRING,
                value_map={"positive": "+", "negative": "-"},
            ),
        ]
    )
    values = TextParser().extract(text_file, cfg)
    assert values[0].value == "+"
