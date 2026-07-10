"""Tests for the JSON format parser."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from labdata.parser_config.schema import (
    DetectionRules,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.json_parser import JsonParser


@pytest.fixture
def sample_json(tmp_path: Path) -> Path:
    data = {
        "instrument": {
            "model": "Waters Xevo G2-XS",
            "vendor": "Waters",
        },
        "acquisition": {
            "timestamp": "2026-04-01T08:30:00Z",
            "polarity": "positive",
        },
        "samples": [
            {"name": "WT_rep1"},
            {"name": "WT_rep2"},
        ],
    }
    p = tmp_path / "sample.json"
    p.write_text(json.dumps(data))
    return p


def _config(fields):
    return ParserConfigSpec(
        id="json_test",
        format="json",
        format_parser="json",
        detection=DetectionRules(extensions=[".json"]),
        fields=fields,
    )


def test_json_parser_extracts_nested_value(sample_json):
    cfg = _config(
        [
            FieldExtraction(
                key="model",
                jsonpath="$.instrument.model",
                type=FieldType.STRING,
            ),
        ]
    )
    values = JsonParser().extract(sample_json, cfg)
    assert len(values) == 1
    assert values[0].value == "Waters Xevo G2-XS"


def test_json_parser_parses_datetime(sample_json):
    cfg = _config(
        [
            FieldExtraction(
                key="ts",
                jsonpath="$.acquisition.timestamp",
                type=FieldType.DATETIME,
            ),
        ]
    )
    values = JsonParser().extract(sample_json, cfg)
    assert values[0].value.year == 2026


def test_json_parser_collects_multi(sample_json):
    cfg = _config(
        [
            FieldExtraction(
                key="sample_name",
                jsonpath="$.samples[*].name",
                type=FieldType.STRING,
                multi=True,
            ),
        ]
    )
    values = JsonParser().extract(sample_json, cfg)
    names = [v.value for v in values]
    assert names == ["WT_rep1", "WT_rep2"]


def test_json_parser_applies_value_map(sample_json):
    cfg = _config(
        [
            FieldExtraction(
                key="polarity_norm",
                jsonpath="$.acquisition.polarity",
                type=FieldType.STRING,
                value_map={"positive": "+", "negative": "-"},
            ),
        ]
    )
    values = JsonParser().extract(sample_json, cfg)
    assert values[0].value == "+"
