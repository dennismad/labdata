"""Tests for the medium-format parsers (netCDF, FCS)."""
from __future__ import annotations

from pathlib import Path

import pytest

from labdata.parser_config.loader import load_config
from labdata.parsers.fcs_parser import FCSParser
from labdata.parsers.netcdf_parser import NetCDFParser
from labdata.parsers.registry import get_parser


def _load(name: str, project_root: Path):
    return load_config(project_root / "configs" / "parsers" / f"{name}.json")


# netCDF ---------------------------------------------------------------------


def test_netcdf_config_loads(project_root: Path):
    cfg = _load("netcdf_aia_default", project_root)
    assert cfg.format_parser == "netcdf"
    assert any(f.netcdf_path for f in cfg.fields)


def test_netcdf_parser_registered():
    assert isinstance(get_parser("netcdf"), NetCDFParser)


def test_netcdf_extraction(tiny_cdf_path: Path, project_root: Path):
    cfg = _load("netcdf_aia_default", project_root)
    values = NetCDFParser().extract(tiny_cdf_path, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["experiment_title"].value == "Test GC-MS run"
    assert by_key["instrument_manufacturer"].value == "Agilent"
    assert by_key["instrument_model"].value == "7890B-5977B"
    assert by_key["operator"].value == "Dennis"
    assert by_key["sample_id"].value == "STD-001"
    assert by_key["injection_volume"].value == 1.0
    assert by_key["acquisition_date"].value.year == 2026
    assert by_key["acquisition_date"].value.month == 4


# FCS ------------------------------------------------------------------------


def test_fcs_config_loads(project_root: Path):
    cfg = _load("fcs_default", project_root)
    assert cfg.format_parser == "fcs"
    assert any(f.fcs_keyword for f in cfg.fields)


def test_fcs_parser_registered():
    assert isinstance(get_parser("fcs"), FCSParser)


def test_fcs_extraction(tiny_fcs_path: Path, project_root: Path):
    cfg = _load("fcs_default", project_root)
    values = FCSParser().extract(tiny_fcs_path, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["sample_name"].value == "Sample_42"
    assert by_key["experiment_name"].value == "Test experiment"
    assert by_key["instrument_vendor"].value == "BD Biosciences"
    assert by_key["instrument_model"].value == "LSRFortessa"
    assert by_key["acquisition_date"].value.year == 2026
    assert by_key["acquisition_date"].value.month == 4
    assert by_key["total_events"].value == 10000
    assert by_key["parameter_count"].value == 4


def test_fcs_handles_missing_keyword(tiny_fcs_path: Path, project_root: Path):
    """A field whose keyword isn't in the file should be skipped, not error."""
    from labdata.parser_config.schema import DetectionRules, FieldExtraction, ParserConfigSpec

    extra_cfg = ParserConfigSpec(
        id="fcs_extra",
        format="FCS",
        format_parser="fcs",
        detection=DetectionRules(extensions=[".fcs"]),
        fields=[
            FieldExtraction(key="does_not_exist", fcs_keyword="$NONESUCH", type="string"),
        ],
    )
    values = FCSParser().extract(tiny_fcs_path, extra_cfg)
    assert values == []


def test_fcs_handles_malformed_header(tmp_path: Path):
    """A file that doesn't look like FCS at all should raise a clear error."""
    bad = tmp_path / "not_fcs.fcs"
    bad.write_bytes(b"not an fcs file at all")
    with pytest.raises(Exception) as excinfo:
        FCSParser().extract(bad, _load("fcs_default", Path(__file__).parent.parent))
    assert "FCS" in str(excinfo.value) or "header" in str(excinfo.value).lower()
