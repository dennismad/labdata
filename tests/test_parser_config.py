"""Tests for parser_config schema and loader."""
from __future__ import annotations

from pathlib import Path

import pytest

from labdata.parser_config.loader import load_config, load_configs_from_dir
from labdata.parser_config.schema import (
    DetectionRules,
    FieldExtraction,
    FieldType,
    ParserConfigSpec,
)
from labdata.parsers.base import ParserError
from labdata.parsers.text_parser import TextParser


def test_detection_matches_extension():
    rules = DetectionRules(extensions=[".mzML", ".mzml"])
    assert rules.matches(path="foo.mzML", content_head=b"", content_type=None)
    assert rules.matches(path="FOO.MZML", content_head=b"", content_type=None)
    assert not rules.matches(path="foo.raw", content_head=b"", content_type=None)


def test_detection_matches_magic_bytes():
    rules = DetectionRules(magic_bytes="<?xml", magic_bytes_offset=0)
    assert rules.matches(path="x", content_head=b"<?xml foo", content_type=None)
    assert not rules.matches(path="x", content_head=b"<!DOCTYPE html", content_type=None)


def test_detection_combines_rules():
    rules = DetectionRules(extensions=[".mzML"], magic_bytes="<?xml")
    assert rules.matches(path="a.mzML", content_head=b"<?xml", content_type=None)
    assert not rules.matches(path="a.mzML", content_head=b"<html>", content_type=None)
    assert not rules.matches(path="a.raw", content_head=b"<?xml", content_type=None)


def test_field_extraction_requires_exactly_one_selector():
    with pytest.raises(ValueError, match="exactly one of"):
        FieldExtraction(key="x")
    with pytest.raises(ValueError, match="exactly one of"):
        FieldExtraction(key="x", xpath="//a", jsonpath="$.a")
    FieldExtraction(key="x", xpath="//a")
    FieldExtraction(key="x", jsonpath="$.a")
    FieldExtraction(key="x", regex=r"\d+")


def test_field_extraction_rejects_invalid_regex():
    with pytest.raises(ValueError, match="invalid regex"):
        FieldExtraction(key="x", regex="(")


def test_field_extraction_coercion_hints():
    f = FieldExtraction(
        key="ts",
        xpath="//ts",
        type=FieldType.DATETIME,
        datetime_format="%Y-%m-%d",
    )
    assert f.datetime_format == "%Y-%m-%d"


def test_load_config_from_file(tiny_mzml_path, project_root):
    cfg_path = project_root / "configs" / "parsers" / "mzml_default.json"
    if not cfg_path.exists():
        pytest.skip(f"missing {cfg_path}")
    spec = load_config(cfg_path)
    assert spec.id == "mzml_default"
    assert spec.format_parser == "xml"
    assert len(spec.fields) > 0
    assert any(f.xpath for f in spec.fields)


def test_load_configs_from_dir(project_root):
    parser_dir = project_root / "configs" / "parsers"
    if not parser_dir.exists() or not list(parser_dir.glob("*.json")):
        pytest.skip("no parser configs present")
    configs = load_configs_from_dir(parser_dir)
    assert "mzml_default" in configs


def test_parser_enforces_configured_size_limit(tmp_path: Path):
    source = tmp_path / "oversize.txt"
    source.write_text("1234")
    config = ParserConfigSpec(
        id="limited",
        format="text",
        format_parser="text",
        detection=DetectionRules(max_size_bytes=3),
        fields=[FieldExtraction(key="number", regex=r"(\d+)")],
    )

    with pytest.raises(ParserError, match="exceeds configured parser limit"):
        TextParser().extract(source, config)
