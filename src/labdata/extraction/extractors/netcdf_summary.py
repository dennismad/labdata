"""netcdf_summary for AIA/ANDI netCDF files.

Reads global attributes and key variables. The netCDF4 module is the
only piece of this extractor that needs a third-party dep; if it's
not installed the runner will see an ImportError, log it, and skip.

Outputs:
  scan_count              int | None   (size of the 'point' dimension)
  variable_names          [str, ...]
  retention_time_range    {min, max, unit} | None
  intensity_range         {min, max} | None
  acquisition_date        str | None
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, ClassVar

from ..base import Extractor
from ..registry import register_extractor

log = logging.getLogger(__name__)


@register_extractor
class NetCDFSummaryExtractor(Extractor):
    name: ClassVar[str] = "netcdf_summary"
    version: ClassVar[int] = 1
    file_formats: ClassVar[list[str]] = ["netCDF-AIA"]

    def extract(self, path: Path) -> dict[str, Any]:
        try:
            import netCDF4
        except ImportError as e:
            raise RuntimeError(
                "netcdf4 package is required for the netcdf_summary extractor; "
                "install with `pip install netCDF4`."
            ) from e

        with netCDF4.Dataset(str(path), "r") as ds:
            variable_names = list(ds.variables.keys())
            scan_count: int | None = None
            if "point" in ds.dimensions:
                scan_count = int(ds.dimensions["point"].size)

            rt_range: dict[str, Any] | None = None
            for candidate in ("scan_time", "retention_time", "time"):
                if candidate in ds.variables:
                    arr = ds.variables[candidate][:]
                    unit = getattr(ds.variables[candidate], "units", "minute") or "minute"
                    rt_range = {
                        "min": float(arr.min()),
                        "max": float(arr.max()),
                        "unit": unit,
                    }
                    break

            intensity_range: dict[str, Any] | None = None
            for candidate in ("total_intensity", "intensity", "tic"):
                if candidate in ds.variables:
                    arr = ds.variables[candidate][:]
                    intensity_range = {
                        "min": float(arr.min()),
                        "max": float(arr.max()),
                    }
                    break

            acq_date: str | None = None
            if "acquisition_date" in ds.ncattrs():
                acq_date = str(ds.getncattr("acquisition_date"))

        return {
            "scan_count": scan_count,
            "variable_names": variable_names,
            "retention_time_range": rt_range,
            "intensity_range": intensity_range,
            "acquisition_date": acq_date,
        }

    def headline(self, data: dict[str, Any]) -> str:
        n = int(data.get("scan_count", 0) or 0)
        return f"{n:,} scans"
