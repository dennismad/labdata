"""Loader for parser configuration JSON files."""
from __future__ import annotations

import json
from pathlib import Path

from labdata.parser_config.schema import ParserConfigSpec


def load_configs_from_dir(directory: Path) -> dict[str, ParserConfigSpec]:
    """Load all parser configs from a directory of JSON files.

    Returns a dict keyed by config id. Later files with the same id
    override earlier ones. A duplicate id with a different schema raises.
    """
    configs: dict[str, ParserConfigSpec] = {}
    if not directory.exists():
        return configs
    for path in sorted(directory.glob("*.json")):
        spec = load_config(path)
        if spec.id in configs:
            existing = configs[spec.id]
            if existing.model_dump() == spec.model_dump():
                continue
            raise ValueError(
                f"Duplicate parser config id {spec.id!r} in {path} "
                f"(already defined as {existing.id} v{existing.version})"
            )
        configs[spec.id] = spec
    return configs


def load_config(path: Path) -> ParserConfigSpec:
    """Load and validate a single parser config from a JSON file."""
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return ParserConfigSpec.model_validate(data)
