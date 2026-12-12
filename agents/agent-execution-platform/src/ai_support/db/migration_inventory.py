"""Pure description of the product-owned application migration sequence."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources import files

from ai_support.contracts import strict_json

RESOURCE = "data/application-migrations.json"
_ENTRY = re.compile(r"ai_support(?:\.[a-z][a-z0-9_]*)+:[a-z][a-z0-9_]*")
_PATH = re.compile(r"ai_support/(?:[a-z][a-z0-9_]*/)*[a-z_][a-z0-9_]*\.py")


@dataclass(frozen=True, slots=True)
class MigrationUnit:
    version: int
    entrypoint: str
    source_paths: tuple[str, ...]


def parse_inventory(raw: bytes) -> tuple[MigrationUnit, ...]:
    """Validate data only; this function never imports a migration or runs SQL."""
    value = strict_json(raw, max_bytes=64 * 1024)
    if (
        type(value) is not dict
        or set(value) != {"format", "domain", "target_version", "units"}
        or value["format"] != "aep.application-migration-inventory.v1"
        or value["domain"] != "application_db"
        or type(value["target_version"]) is not int
        or value["target_version"] != 62
        or type(value["units"]) is not list
        or len(value["units"]) != value["target_version"]
    ):
        raise ValueError("application_migration_inventory")
    result = []
    seen = set()
    for version, unit in enumerate(value["units"], 1):
        if (
            type(unit) is not dict
            or set(unit) != {"version", "entrypoint", "source_paths"}
            or type(unit["version"]) is not int
            or unit["version"] != version
            or type(unit["entrypoint"]) is not str
            or _ENTRY.fullmatch(unit["entrypoint"]) is None
            or unit["entrypoint"] in seen
            or type(unit["source_paths"]) is not list
            or not 0 < len(unit["source_paths"]) <= 128
            or any(type(p) is not str or _PATH.fullmatch(p) is None for p in unit["source_paths"])
            or unit["source_paths"] != sorted(set(unit["source_paths"]))
            or unit["entrypoint"].split(":")[0].replace(".", "/") + ".py"
            not in unit["source_paths"]
        ):
            raise ValueError("application_migration_inventory")
        seen.add(unit["entrypoint"])
        result.append(MigrationUnit(version, unit["entrypoint"], tuple(unit["source_paths"])))
    return tuple(result)


def application_inventory() -> tuple[MigrationUnit, ...]:
    return parse_inventory(files("ai_support").joinpath(RESOURCE).read_bytes())
