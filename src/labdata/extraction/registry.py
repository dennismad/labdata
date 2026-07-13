"""Registry of extractors, keyed by file format.

Pattern: declare an Extractor subclass and decorate it::

    from labdata.extraction import Extractor, register_extractor

    @register_extractor
    class MyExtractor(Extractor):
        name = "my_extractor"
        file_formats = ["mzML", "mzXML"]

        def extract(self, path):
            return {"count": 42}

        def headline(self, data):
            return f"{data['count']} things"

The registry is process-wide. The lookup function takes a ``file_format``
(and, in a future revision, a user/lab id) — keeping the per-tenant
extension point localised to this file is the design choice that
preserves backward compatibility.
"""
from __future__ import annotations

from .base import Extractor

_REGISTRY: dict[str, list[Extractor]] = {}


def register(extractor: Extractor) -> Extractor:
    """Register an extractor instance under each of its ``file_formats``."""
    if not extractor.name:
        raise ValueError("extractor.name must be set")
    if not extractor.file_formats:
        raise ValueError(f"extractor {extractor.name!r} has no file_formats")
    for fmt in extractor.file_formats:
        _REGISTRY.setdefault(fmt, []).append(extractor)
    return extractor


def register_extractor(cls: type[Extractor]) -> type[Extractor]:
    """Class decorator: instantiate and register."""
    instance = cls()
    if not instance.name:
        instance.name = cls.__name__  # type: ignore[misc]
    register(instance)
    return cls


def get_extractors(file_format: str) -> list[Extractor]:
    """Return all extractors registered for ``file_format``."""
    return list(_REGISTRY.get(file_format, []))


def available_extractors() -> list[Extractor]:
    """Return all registered extractors, deduplicated by name."""
    seen: dict[str, Extractor] = {}
    for exts in _REGISTRY.values():
        for e in exts:
            seen.setdefault(e.name, e)
    return sorted(seen.values(), key=lambda e: e.name)


def reset() -> None:
    """Clear the registry. Tests use this to isolate themselves."""
    _REGISTRY.clear()
