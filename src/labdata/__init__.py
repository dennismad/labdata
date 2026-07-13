"""LabData package metadata."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("labdata")
except PackageNotFoundError:  # source tree imported without installation
    __version__ = "0+unknown"
