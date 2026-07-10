"""Generate tiny binary test fixtures that can't be hand-edited.

Run directly to (re)generate the fixtures::

    python tests/make_fixtures.py
"""
from __future__ import annotations

import struct
from pathlib import Path

import netCDF4
import numpy as np

# netCDF (AIA/ANDI) ---------------------------------------------------------


def make_tiny_cdf(path: Path) -> None:
    """Write a minimal AIA/ANDI-style netCDF file with global attributes
    and a tiny fake chromatogram."""
    ds = netCDF4.Dataset(str(path), "w", format="NETCDF4")
    ds.experiment_title = "Test GC-MS run"
    ds.instrument_manufacturer = "Agilent"
    ds.instrument_model = "7890B-5977B"
    ds.operator = "Dennis"
    ds.sample_id = "STD-001"
    ds.acquisition_date = "2026-04-20T11:30:00Z"
    ds.injection_volume = 1.0
    ds.createDimension("point", 5)
    t = ds.createVariable("scan_time", "f8", ("point",))
    t[:] = np.array([0.0, 0.5, 1.0, 1.5, 2.0])
    intensity = ds.createVariable("total_intensity", "f8", ("point",))
    intensity[:] = np.array([100.0, 250.0, 400.0, 250.0, 100.0])
    ds.close()


# FCS 3.1 --------------------------------------------------------------------


HEADER = "FCS3.1"  # 6 bytes; bytes 6-9 are spare


def _header_segment(text_start: int, text_end: int, data_start: int, data_end: int) -> bytes:
    """Build the 58-byte FCS header."""
    def f(n: int) -> bytes:
        return str(n).rjust(8).encode("ascii")

    h = HEADER.encode("ascii")
    h += b" " * 4  # 4 bytes of spare (positions 6-9)
    h += f(text_start) + f(text_end)  # 10..25
    h += f(data_start) + f(data_end)  # 26..41
    h += f(0) + f(0)  # ANALYSIS empty
    assert len(h) == 58, f"header is {len(h)} bytes, expected 58"
    return h


def make_tiny_fcs(path: Path) -> None:
    """Write a minimal FCS 3.1 file with a small TEXT segment and float data."""
    delimiter = ";"
    keywords = [
        "$SRC=Sample_42",
        "$EXP=Test experiment",
        "$INST=BD Biosciences",
        "$MOD=LSRFortessa",
        "$DATE=20-Apr-2026",
        "$BTIM=11:30:00",
        "$ETIM=12:15:00",
        "$TOT=10000",
        "$PAR=4",
        "$MODE=L",
        "$BYTEORD=1,2,3,4",
        "$DATATYPE=F",
    ]
    text = (delimiter + delimiter.join(keywords)).encode("ascii")
    data = struct.pack("<ffff", 100.0, 200.0, 300.0, 400.0)

    text_start = 58
    text_end = text_start + len(text) - 1
    data_start = text_end + 1
    data_end = data_start + len(data) - 1

    header = _header_segment(text_start, text_end, data_start, data_end)

    with path.open("wb") as f:
        f.write(header)
        f.write(text)
        f.write(data)


if __name__ == "__main__":
    fixtures = Path(__file__).parent / "fixtures"
    fixtures.mkdir(exist_ok=True)
    cdf_target = fixtures / "tiny.cdf"
    fcs_target = fixtures / "tiny.fcs"
    make_tiny_cdf(cdf_target)
    make_tiny_fcs(fcs_target)
    print(f"wrote {cdf_target}")
    print(f"wrote {fcs_target}")
