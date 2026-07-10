"""Tests for the additional parser configs (mzData, imzML, MGF, mzIdentML, mzTab, JCAMP-DX, mzMLb sidecar)."""
from __future__ import annotations

from pathlib import Path

from labdata.ingest.detect import detect
from labdata.parser_config.loader import load_config
from labdata.parsers.registry import get_parser


def _load(name: str, project_root: Path) -> object:
    return load_config(project_root / "configs" / "parsers" / f"{name}.json")


# mzData ---------------------------------------------------------------------


def test_mzdata_config_loads(project_root: Path):
    cfg = _load("mzdata_default", project_root)
    assert cfg.format == "mzData"
    assert cfg.format_parser == "xml"


def test_mzdata_detection(project_root: Path, tmp_path: Path, tiny_mzml_path: Path):
    import shutil

    target = tmp_path / "test.mzData"
    shutil.copy(tiny_mzml_path, target)  # copy of mzML — magic bytes still match
    cfg = detect(target, project_root / "configs" / "parsers")
    assert cfg is not None
    assert cfg.id == "mzdata_default"


def test_mzdata_extraction(project_root: Path):
    cfg = _load("mzdata_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.mzData"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["instrument_model"].value == "Waters Q-Tof micro"
    assert by_key["ionization_type"].value == "electrospray ionization"
    assert by_key["ionization_polarity"].value == "positive"
    assert by_key["ms_level"].value == 1
    assert by_key["sample_name"].value == "SA-007"
    assert by_key["software_name"].value == "ProteoWizard"


# imzML ----------------------------------------------------------------------


def test_imzml_config_loads(project_root: Path):
    cfg = _load("imzml_default", project_root)
    assert cfg.format == "imzML"


def test_imzml_extraction(project_root: Path):
    cfg = _load("imzml_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.imzML"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["instrument_model"].value == "Bruker timsTOF"
    assert by_key["sample_name"].value == "Tissue_Slide_3"
    assert by_key["pixel_x"].value == 10
    assert by_key["pixel_y"].value == 20


# MGF ------------------------------------------------------------------------


def test_mgf_config_loads(project_root: Path):
    cfg = _load("mgf_default", project_root)
    assert cfg.format == "MGF"
    assert cfg.format_parser == "text"


def test_mgf_extraction(project_root: Path):
    cfg = _load("mgf_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.mgf"
    values = parser.extract(fixture, cfg)
    by_key: dict[str, list] = {}
    for v in values:
        by_key.setdefault(v.key, []).append(v)
    assert len(by_key["title"]) == 3
    assert by_key["title"][0].value.startswith("Sample 1, scan 100")
    assert len(by_key["precursor_mz"]) == 3
    assert by_key["precursor_mz"][0].value == 524.27
    assert len(by_key["charge"]) == 3
    assert by_key["charge"][0].value == 2


# mzIdentML ------------------------------------------------------------------


def test_mzidentml_config_loads(project_root: Path):
    cfg = _load("mzidentml_default", project_root)
    assert cfg.format == "mzIdentML"


def test_mzidentml_extraction(project_root: Path):
    cfg = _load("mzidentml_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.mzid"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["software_name"].value == "Mascot"
    assert by_key["software_version"].value == "2.6.0"
    assert by_key["search_database"].value == "UniProtKB"


# mzTab ----------------------------------------------------------------------


def test_mztab_config_loads(project_root: Path):
    cfg = _load("mztab_default", project_root)
    assert cfg.format == "mzTab"
    assert cfg.format_parser == "text"


def test_mztab_extraction(project_root: Path):
    cfg = _load("mztab_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.mzTab"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["mztab_version"].value == "1.0.0"
    assert by_key["mztab_mode"].value == "Summary"
    assert by_key["mztab_type"].value == "Identification"
    assert by_key["software"].value == "Mascot"
    assert by_key["software_version"].value == "2.6.0"
    assert by_key["instrument"].value == "Q Exactive Plus"
    assert by_key["sample_species"].value == "Homo sapiens"
    assert by_key["contact_name"].value == "Dennis Madsen"


# JCAMP-DX -------------------------------------------------------------------


def test_jcamp_config_loads(project_root: Path):
    cfg = _load("jcamp_dx_default", project_root)
    assert cfg.format == "JCAMP-DX"
    assert cfg.format_parser == "text"


def test_jcamp_extraction(project_root: Path):
    cfg = _load("jcamp_dx_default", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.jdx"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["title"].value == "test NMR spectrum"
    assert by_key["data_type"].value == "NMR SPECTRUM"
    assert by_key["origin"].value == "Bruker"
    assert by_key["spectrometer"].value == "AVANCE 600"
    assert by_key["observe_frequency"].value == 600.13
    assert by_key["observe_nucleus"].value == "^1H"


# mzMLb sidecar JSON ---------------------------------------------------------


def test_mzmlb_sidecar_config_loads(project_root: Path):
    cfg = _load("mzmlb_sidecar", project_root)
    assert cfg.format == "mzMLb"
    assert cfg.format_parser == "json"


def test_mzmlb_sidecar_extraction(project_root: Path):
    cfg = _load("mzmlb_sidecar", project_root)
    parser = get_parser(cfg.format_parser)
    fixture = project_root / "tests" / "fixtures" / "tiny.mzMLb.json"
    values = parser.extract(fixture, cfg)
    by_key = {v.key: v for v in values}
    assert by_key["instrument_model"].value == "Q Exactive Plus"
    assert by_key["ionization_polarity"].value == "positive"
    assert by_key["scan_count"].value == 1234
    assert by_key["sample_name"].value == "Sample_001"
    assert by_key["acquired_at"].value.year == 2026
    assert by_key["acquired_at"].value.month == 4
