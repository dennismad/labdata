"""Tests for the XML format parser against a synthetic mzML fixture."""
from __future__ import annotations

from pathlib import Path

import pytest

from labdata.parser_config.loader import load_config
from labdata.parsers.registry import get_parser
from labdata.parsers.xml_parser import XmlParser


@pytest.fixture
def mzml_config(project_root: Path):
    path = project_root / "configs" / "parsers" / "mzml_default.json"
    if not path.exists():
        pytest.skip(f"missing {path}")
    return load_config(path)


def test_xml_parser_extracts_instrument_model(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    by_key = {v.key: v for v in values}
    assert "instrument_model" in by_key
    assert by_key["instrument_model"].value == "Q Exactive Plus"
    assert by_key["instrument_model"].ontology_term == "PSI-MS:MS:1000031"


def test_xml_parser_extracts_acquired_at(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    acquired = next(v for v in values if v.key == "acquired_at")
    assert acquired.value.year == 2026
    assert acquired.value.month == 3
    assert acquired.value.day == 15


def test_xml_parser_extracts_polarity_with_value_map(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    polarity = next(v for v in values if v.key == "ionization_polarity")
    assert polarity.value == "positive"


def test_xml_parser_extracts_int_ms_level(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    ms_level = next(v for v in values if v.key == "ms_level")
    assert ms_level.value == 1
    assert isinstance(ms_level.value, int)


def test_xml_parser_extracts_sample_name(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    sample = next(v for v in values if v.key == "sample_name")
    assert sample.value == "Sample_42"


def test_xml_parser_extracts_source_format(tiny_mzml_path, mzml_config):
    parser = XmlParser()
    values = parser.extract(tiny_mzml_path, mzml_config)
    fmt = next(v for v in values if v.key == "source_format")
    assert fmt.value == "Thermo RAW format"


def test_registry_returns_xml_parser():
    p = get_parser("xml")
    assert isinstance(p, XmlParser)


def test_parser_ignores_non_xpath_fields(tmp_path, tiny_mzml_path):
    from labdata.parser_config.schema import (
        DetectionRules,
        FieldExtraction,
        FieldType,
        ParserConfigSpec,
    )

    cfg = ParserConfigSpec(
        id="test",
        format="mzML",
        format_parser="xml",
        detection=DetectionRules(extensions=[".mzML"]),
        fields=[
            FieldExtraction(
                key="instrument_model",
                xpath="//*[local-name()='cvParam'][@name='instrument model']/@value",
                type=FieldType.STRING,
            ),
            FieldExtraction(key="ignored", jsonpath="$.x"),
        ],
    )
    values = XmlParser().extract(tiny_mzml_path, cfg)
    assert all(v.key != "ignored" for v in values)
    assert any(v.key == "instrument_model" for v in values)
