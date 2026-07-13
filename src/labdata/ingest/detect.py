"""File format detection against registered parser configs."""
from __future__ import annotations

from pathlib import Path

from labdata.ingest.hash import read_magic_bytes
from labdata.parser_config.loader import load_configs_from_dir
from labdata.parser_config.schema import ParserConfigSpec


def find_matching_config(
    configs: dict[str, ParserConfigSpec], path: Path
) -> ParserConfigSpec | None:
    """Return the first parser config that matches the file, or None."""
    try:
        head = read_magic_bytes(path)
    except OSError:
        return None
    for spec in configs.values():
        limit = spec.detection.max_size_bytes
        if limit is not None and path.stat().st_size > limit:
            continue
        if spec.detection.matches(
            path=str(path), content_head=head, content_type=None
        ):
            return spec
    return None


def detect(path: Path, configs_dir: Path) -> ParserConfigSpec | None:
    """Convenience: load configs and find a match for ``path``."""
    configs = load_configs_from_dir(configs_dir)
    return find_matching_config(configs, path)
