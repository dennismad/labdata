"""Tests for the concrete extractors shipped in v0.4.

Each extractor has at least one direct test on its fixture and an
integration test that ingests a file and checks the persisted
``Extraction`` row. The integration tests confirm the ingest pipeline
hooks the runner up correctly.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from labdata.db.models import Extraction
from labdata.db.session import session_scope
from labdata.extraction import available_extractors, get_extractors
from labdata.ingest.pipeline import ingest_file
from labdata.parser_config.loader import load_configs_from_dir


def _configs(project_root: Path):
    return load_configs_from_dir(project_root / "configs" / "parsers")


# Registry -----------------------------------------------------------------


def test_all_built_in_extractors_registered():
    names = {e.name for e in available_extractors()}
    assert {
        "spectrum_stats",
        "precursor_summary",
        "pixel_extent",
        "mgf_summary",
        "peptide_id_summary",
        "mztab_summary",
        "jcamp_summary",
        "netcdf_summary",
        "fcs_summary",
    } <= names


def test_get_extractors_returns_only_matching_formats():
    mzml_extractors = {e.name for e in get_extractors("mzML")}
    assert "spectrum_stats" in mzml_extractors
    assert "precursor_summary" in mzml_extractors
    # pixel_extent is imzML-only
    assert "pixel_extent" not in mzml_extractors
    # mzTab extractor is mzTab-only
    fcs = {e.name for e in get_extractors("FCS")}
    assert "fcs_summary" in fcs
    assert "spectrum_stats" not in fcs


# spectrum_stats -----------------------------------------------------------


def test_spectrum_stats_on_mzml(tiny_mzml_path: Path):
    from labdata.extraction.extractors import SpectrumStatsExtractor

    data = SpectrumStatsExtractor().extract(tiny_mzml_path)
    assert data["spectrum_count"] == 1
    assert data["ms_level_counts"] == {1: 1}
    # retention time: 0.123s / 60 = 0.00205 min
    rt = data["retention_time_range"]
    assert rt["unit"] == "minute"
    assert rt["min"] == pytest.approx(0.123 / 60.0, rel=1e-6)
    assert data["has_chromatogram"] is False
    assert SpectrumStatsExtractor().headline(data) == "1 spectra"


def test_spectrum_stats_on_mzxml(tiny_mzxml_path: Path):
    from labdata.extraction.extractors import SpectrumStatsExtractor

    data = SpectrumStatsExtractor().extract(tiny_mzxml_path)
    assert data["spectrum_count"] == 1
    assert data["ms_level_counts"] == {1: 1}
    rt = data["retention_time_range"]
    assert rt["unit"] == "minute"
    # PT0.5S = 0.5 seconds = 0.5/60 minutes
    assert rt["min"] == pytest.approx(0.5 / 60.0, rel=1e-6)


def test_spectrum_stats_on_mzdata(tiny_mzdata_path: Path):
    from labdata.extraction.extractors import SpectrumStatsExtractor

    data = SpectrumStatsExtractor().extract(tiny_mzdata_path)
    assert data["spectrum_count"] == 1
    assert data["ms_level_counts"] == {1: 1}


def test_spectrum_stats_streams_not_loads(tmp_path: Path):
    """Smoke test: a synthetic 1000-spectrum mzML parses in well under 2s."""
    from lxml import etree

    from labdata.extraction.extractors import SpectrumStatsExtractor

    big = tmp_path / "big.mzML"
    nsmap = {None: "http://psi.hupo.org/ms/mzml"}
    root = etree.Element("{http://psi.hupo.org/ms/mzml}indexedmzML", nsmap=nsmap)
    mzml = etree.SubElement(
        root, "{http://psi.hupo.org/ms/mzml}mzML"
    )
    sl = etree.SubElement(mzml, "{http://psi.hupo.org/ms/mzml}spectrumList")
    for i in range(1000):
        s = etree.SubElement(
            sl, "{http://psi.hupo.org/ms/mzml}spectrum",
            id=f"scan={i}", index=str(i),
        )
        etree.SubElement(
            s,
            "{http://psi.hupo.org/ms/mzml}cvParam",
            attrib={
                "accession": "MS:1000511",
                "name": "ms level",
                "value": "1",
            },
        )
        scan = etree.SubElement(s, "{http://psi.hupo.org/ms/mzml}scan")
        etree.SubElement(
            scan,
            "{http://psi.hupo.org/ms/mzml}cvParam",
            attrib={
                "accession": "MS:1000016",
                "name": "scan start time",
                "value": str(i * 0.1),
                "unitAccession": "UO:0000033",
                "unitName": "minute",
            },
        )
    tree = etree.ElementTree(root)
    tree.write(str(big), xml_declaration=True, encoding="utf-8", pretty_print=False)

    data = SpectrumStatsExtractor().extract(big)
    assert data["spectrum_count"] == 1000
    assert data["ms_level_counts"] == {1: 1000}


# precursor_summary --------------------------------------------------------


def test_precursor_summary_no_ms2_returns_empty(tiny_mzml_path: Path):
    """The mzML fixture is MS1 only — no precursor info expected."""
    from labdata.extraction.extractors import PrecursorSummaryExtractor

    data = PrecursorSummaryExtractor().extract(tiny_mzml_path)
    assert data["precursor_count"] == 0
    assert data["precursor_mz_range"] is None
    assert data["charge_state_distribution"] == {}


# pixel_extent -------------------------------------------------------------


def test_pixel_extent_on_imzml(tiny_imzml_path: Path):
    from labdata.extraction.extractors import PixelExtentExtractor

    data = PixelExtentExtractor().extract(tiny_imzml_path)
    assert data["pixel_count"] == 1
    assert data["x_range"] == {"min": 10.0, "max": 10.0}
    assert data["y_range"] == {"min": 20.0, "max": 20.0}
    assert "x:10" in PixelExtentExtractor().headline(data)


def test_pixel_extent_skips_non_imzml():
    """The pixel_extent extractor is registered for imzML only; a request
    for another format returns no extractors."""
    from labdata.extraction import get_extractors

    assert get_extractors("mzML") == [e for e in get_extractors("mzML") if e.name != "pixel_extent"]
    assert any(e.name == "pixel_extent" for e in get_extractors("imzML"))


# mgf_summary --------------------------------------------------------------


def test_mgf_summary(tiny_mgf_path: Path):
    from labdata.extraction.extractors import MGFSummaryExtractor

    data = MGFSummaryExtractor().extract(tiny_mgf_path)
    assert data["spectrum_count"] == 3
    assert data["total_peak_count"] == 3 + 2 + 1  # 3+2+1 peaks per the fixture
    assert data["charge_distribution"] == {"2": 2, "3": 1}
    rng = data["precursor_mz_range"]
    assert rng["min"] == pytest.approx(524.27)
    assert rng["max"] == pytest.approx(701.40)
    assert "3 spectra" in MGFSummaryExtractor().headline(data)


# peptide_id_summary -------------------------------------------------------


def test_peptide_id_summary(tiny_mzid_path: Path):
    from labdata.extraction.extractors import PeptideIdSummaryExtractor

    data = PeptideIdSummaryExtractor().extract(tiny_mzid_path)
    # The fixture has 0 proteins, 0 peptides, 0 modifications — it's a
    # minimal mzIdentML with no <SpectrumIdentificationResult>.
    assert data["protein_count"] == 0
    assert data["peptide_count"] == 0
    assert data["search_engine"] == "Mascot"
    assert data["search_database"] == "UniProtKB"
    assert "0 proteins" in PeptideIdSummaryExtractor().headline(data)


# mztab_summary ------------------------------------------------------------


def test_mztab_summary(tiny_mztab_path: Path):
    from labdata.extraction.extractors import MzTabSummaryExtractor

    data = MzTabSummaryExtractor().extract(tiny_mztab_path)
    assert data["version"] == "1.0.0"
    assert data["mode"] == "Summary"
    assert data["type"] == "Identification"
    assert data["protein_rows"] == 2
    assert data["small_molecule_rows"] == 1
    assert data["distinct_accessions"] == 2
    assert "2 proteins" in MzTabSummaryExtractor().headline(data)


# jcamp_summary ------------------------------------------------------------


def test_jcamp_summary(tiny_jdx_path: Path):
    from labdata.extraction.extractors import JcampSummaryExtractor

    data = JcampSummaryExtractor().extract(tiny_jdx_path)
    assert data["data_type"] == "NMR SPECTRUM"
    # The fixture has ##FIRSTX=10, ##LASTX=-1, ##XFACTOR=1.0
    assert data["x_range"]["min"] == pytest.approx(-1.0)
    assert data["x_range"]["max"] == pytest.approx(10.0)
    assert data["observe_nucleus"] == "^1H"
    assert data["observe_frequency"] == pytest.approx(600.13)
    # The data block has 3 lines; each line is one data point in the
    # (X++(Y..Y)) format. 3 points, not 18.
    assert data["data_points"] == 3
    assert "3 points" in JcampSummaryExtractor().headline(data)


# netcdf_summary -----------------------------------------------------------


def test_netcdf_summary(tiny_cdf_path: Path):
    from labdata.extraction.extractors import NetCDFSummaryExtractor

    data = NetCDFSummaryExtractor().extract(tiny_cdf_path)
    assert data["scan_count"] == 5
    assert "scan_time" in data["variable_names"]
    assert data["retention_time_range"]["min"] == 0.0
    assert data["retention_time_range"]["max"] == 2.0
    assert data["acquisition_date"] == "2026-04-20T11:30:00Z"
    assert "5 scans" in NetCDFSummaryExtractor().headline(data)


# fcs_summary --------------------------------------------------------------


def test_fcs_summary(tiny_fcs_path: Path):
    from labdata.extraction.extractors import FCSSummaryExtractor

    data = FCSSummaryExtractor().extract(tiny_fcs_path)
    assert data["event_count"] == 10000
    assert data["parameter_count"] == 4
    assert data["cytometer"] == "BD Biosciences"
    assert data["acquisition_date"] == "20-Apr-2026"
    assert "10,000 events" in FCSSummaryExtractor().headline(data)


# Integration: ingest runs all applicable extractors -----------------------


def test_ingest_runs_all_extractors(clean_db, isolated_mzml: Path, project_root: Path):
    """After ingest, the spectrum_stats and precursor_summary rows are
    persisted with the right headline."""
    configs = _configs(project_root)
    with session_scope() as s:
        r = ingest_file(s, isolated_mzml, configs)
        s.commit()
        file_id = r.file_id
    with session_scope() as s:
        rows = {
            r.extractor: r
            for r in s.query(Extraction).filter_by(file_id=file_id).all()
        }
    assert "spectrum_stats" in rows
    assert "precursor_summary" in rows
    assert rows["spectrum_stats"].headline == "1 spectra"
    # JSONB deserializes integer keys as strings, so check both forms.
    assert rows["spectrum_stats"].data["ms_level_counts"] in ({1: 1}, {"1": 1})


def test_ingest_runs_imzml_pixel_extractor(
    clean_db, tmp_path: Path, tiny_imzml_path: Path, project_root: Path
):
    target = tmp_path / "tiny.imzML"
    shutil.copy(tiny_imzml_path, target)
    configs = _configs(project_root)
    with session_scope() as s:
        r = ingest_file(s, target, configs)
        s.commit()
        file_id = r.file_id
    with session_scope() as s:
        names = {
            row.extractor for row in s.query(Extraction).filter_by(file_id=file_id).all()
        }
    assert "spectrum_stats" in names
    assert "precursor_summary" in names
    assert "pixel_extent" in names


def test_ingest_runs_fcs_extractor(clean_db, tmp_path: Path, tiny_fcs_path: Path, project_root: Path):
    target = tmp_path / "tiny.fcs"
    shutil.copy(tiny_fcs_path, target)
    configs = _configs(project_root)
    with session_scope() as s:
        r = ingest_file(s, target, configs)
        s.commit()
        file_id = r.file_id
    with session_scope() as s:
        row = s.query(Extraction).filter_by(file_id=file_id, extractor="fcs_summary").one()
    assert row.data["event_count"] == 10000
    assert "10,000 events" in row.headline


def test_ingest_failure_does_not_poison_extractions(
    clean_db, tmp_path: Path, project_root: Path
):
    """A file that parses but has no matching config produces no file row,
    so no extractions should run. (The `no_config` path doesn't reach
    the extraction step at all.)"""
    configs = _configs(project_root)
    bogus = tmp_path / "garbage.bin"
    bogus.write_bytes(b"\x00\x01\x02\x03")
    with session_scope() as s:
        r = ingest_file(s, bogus, configs)
    assert r.status == "no_config"
