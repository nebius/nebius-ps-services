"""Closed migration inventory and its actual ordered execution owner."""

import importlib
import json
from dataclasses import FrozenInstanceError
from importlib.resources import files

import pytest

from ai_support.db.application_migrations import migrate_application
from ai_support.db.migration_inventory import RESOURCE, application_inventory, parse_inventory


def document():
    return json.loads(files("ai_support").joinpath(RESOURCE).read_bytes())


@pytest.mark.parametrize(
    "fault",
    [
        "extra",
        "domain",
        "target",
        "bool",
        "missing",
        "reorder",
        "duplicate",
        "entrypoint",
        "source",
        "traversal",
        "duplicate_source",
        "extra_unit",
    ],
)
def test_rejects_ambiguous_or_unsupported_inventory(fault):
    value = document()
    unit = value["units"][0]
    if fault == "extra":
        value["command"] = "arbitrary"
    elif fault == "domain":
        value["domain"] = "knowledge_db"
    elif fault == "target":
        value["target_version"] = 57
    elif fault == "bool":
        unit["version"] = True
    elif fault == "missing":
        value["units"].pop()
    elif fault == "reorder":
        value["units"][:2] = value["units"][1::-1]
    elif fault == "duplicate":
        value["units"][1]["entrypoint"] = unit["entrypoint"]
    elif fault == "entrypoint":
        unit["entrypoint"] = "os:system"
    elif fault == "source":
        unit["source_paths"] = ["ai_support/other.py"]
    elif fault == "traversal":
        unit["source_paths"].append("ai_support/../outside.py")
    elif fault == "duplicate_source":
        unit["source_paths"] *= 2
    else:
        unit["arguments"] = []
    with pytest.raises(ValueError):
        parse_inventory(json.dumps(value).encode())


def test_immutable_description_and_no_sql_import():
    inventory = application_inventory()
    assert tuple(u.version for u in inventory) == tuple(range(1, 57))
    assert inventory[0].entrypoint == "ai_support.db.foundation_migration:migrate_foundation"
    assert (
        inventory[-1].entrypoint
        == "ai_support.native_profiles.review_evidence_migration:migrate_project_configuration_evidence"
    )
    with pytest.raises(FrozenInstanceError):
        inventory[0].version = 4


def test_actual_dispatch_order_and_failure_stops_later_units(monkeypatch):
    calls = []
    arguments = (object(), object(), object())
    for unit in application_inventory():
        module, name = unit.entrypoint.split(":")

        def record(*args, version=unit.version):
            assert args == arguments
            calls.append(version)
            if version == 4:
                raise RuntimeError("declared migration failure")

        monkeypatch.setattr(importlib.import_module(module), name, record)
    with pytest.raises(RuntimeError, match="declared migration failure"):
        migrate_application(*arguments)
    assert calls == [1, 2, 3, 4]
