"""Pure descriptions of the fixed product-owned domain migration sequences."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources import files

from ai_support.contracts import strict_json
from ai_support.deployment_control.installation_domain_profiles import domain_profile

RESOURCE = "data/application-migrations.json"
_ENTRY = re.compile(r"ai_support(?:\.[a-z][a-z0-9_]*)+:[a-z][a-z0-9_]*")
_PATH = re.compile(r"ai_support/(?:[a-z][a-z0-9_]*/)*[a-z_][a-z0-9_]*\.py")


@dataclass(frozen=True, slots=True)
class MigrationUnit:
    version: int
    entrypoint: str
    source_paths: tuple[str, ...]


def parse_inventory(raw: bytes, domain: str = "application_db") -> tuple[MigrationUnit, ...]:
    """Validate data only; this function never imports a migration or runs SQL."""
    profile = domain_profile(domain)
    value = strict_json(raw, max_bytes=64 * 1024)
    if (
        type(value) is not dict
        or set(value) != {"format", "domain", "target_version", "units"}
        or value["format"] != profile.inventory_format
        or value["domain"] != profile.domain
        or type(value["target_version"]) is not int
        or value["target_version"] != profile.target_version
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
    if domain != "application_db" and tuple(result[:2]) != (
        MigrationUnit(
            1,
            "ai_support.db.foundation_migration:migrate_domain_records",
            ("ai_support/db/foundation_migration.py",),
        ),
        MigrationUnit(
            2,
            "ai_support.domain_budgets.migration:migrate_" + profile.key + "_budgets",
            ("ai_support/domain_budgets/migration.py", "ai_support/domain_budgets/transitions.py"),
        ),
    ):
        raise ValueError("domain_migration_inventory")
    if domain != "application_db":
        # M3 shares the historical M67 enrollment closure, never a later
        # application successor. Missing or substituted M67 fails closed.
        enrollment = [unit for unit in application_inventory() if unit.version == 67]
        if (
            len(enrollment) != 1
            or enrollment[0].entrypoint
            != "ai_support.domain_budgets.enrollment_forward:migrate_application_enrollment"
            or result[2].entrypoint
            != "ai_support.domain_budgets.enrollment_forward:migrate_" + profile.key + "_enrollment"
            or result[2].source_paths != enrollment[0].source_paths
        ):
            raise ValueError("domain_migration_inventory")
    return tuple(result)


def application_inventory() -> tuple[MigrationUnit, ...]:
    return parse_inventory(files("ai_support").joinpath(RESOURCE).read_bytes())


def domain_inventory(domain: str) -> tuple[MigrationUnit, ...]:
    profile = domain_profile(domain)
    return parse_inventory(
        files("ai_support").joinpath(profile.inventory_resource).read_bytes(), domain
    )
