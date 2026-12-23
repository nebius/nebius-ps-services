"""Inert full-profile parser checks; no signature/current/Run authority."""

import copy
import dataclasses
import hashlib
import json
from pathlib import Path

import pytest
from tests.unit.test_configuration_references import documents

from ai_support import configuration_asa_selections as subject
from ai_support.contracts import canonical_json, strict_json


def selection(deployment="deployment", environment="test", project="project"):
    return {
        "tenant_id": "tenant",
        "application_project_id": project,
        "deployment_id": deployment,
        "environment_id": environment,
        "revision": 1,
        "agent_definition_id": "support-root",
        "agent_revision": 2,
        "model_bindings": [
            {
                "slot_id": role,
                "role": role,
                "agent_definition_id": "support-" + role,
                "agent_revision": 2,
                "parent_slot_id": None if role == "root" else "root",
                "selection": None,
                "purpose": {
                    "root": "investigation",
                    "reviewer": "review",
                    "verifier": "verification",
                }[role],
            }
            for role in ("root", "reviewer", "verifier")
        ],
        "budget_profile_id": "support-budget",
        "expires_at": "2026-12-05T00:00:00Z",
    }


def profile():
    value, _, _ = documents()
    environment = value["spec"]["configuration_repositories"][0]["environment_id"]
    value["spec"].pop("configuration_digest", None)
    value["spec"].pop("release_manifest_digest", None)
    value["spec"]["asa_execution_selections"] = [selection(value["metadata"]["name"], environment)]
    return value, environment


def parse(value, environment):
    return subject.parse_asa_execution_selections(
        raw_payload=canonical_json(value), expected_environment_id=environment
    )


@pytest.mark.parametrize("count", [None, 0, 1, 100])
def test_optional_or_bounded_complete_entries_are_immutable(count):
    value, environment = profile()
    if count is None:
        value["spec"].pop("asa_execution_selections")
    else:
        value["spec"]["asa_execution_selections"] = [
            selection(value["metadata"]["name"], environment, "p" + str(i)) for i in range(count)
        ]
    before = copy.deepcopy(value)
    rows = parse(value, environment)
    assert len(rows) == (count or 0) and value == before
    for row, declared in zip(rows, value["spec"].get("asa_execution_selections", []), strict=True):
        assert row.selection_bytes == canonical_json(declared)
        assert row.selection_digest == hashlib.sha256(row.selection_bytes).hexdigest()
        assert strict_json(row.selection_bytes)["model_bindings"][0]["selection"] is None
        with pytest.raises(dataclasses.FrozenInstanceError):
            row.selection_digest = "f" * 64


@pytest.mark.parametrize(
    "fault",
    [
        "null",
        "over",
        "duplicate",
        "different-duplicate",
        "deployment",
        "environment",
        "unselected",
        "slot",
        "role",
        "missing-root",
        "root-parent",
        "missing-parent",
        "cycle",
        "root-definition",
        "root-revision",
        "bool",
        "float",
        "oversized-int",
        "purpose",
        "selection",
        "date",
        "extra",
        "nul",
        "oversized-text",
    ],
)
def test_malformed_or_ambiguous_whole_inventory_refuses(fault):
    value, environment = profile()
    rows = value["spec"]["asa_execution_selections"]
    row, bindings = rows[0], rows[0]["model_bindings"]
    if fault == "null":
        value["spec"]["asa_execution_selections"] = None
    elif fault == "over":
        value["spec"]["asa_execution_selections"] = [
            selection(value["metadata"]["name"], environment, str(i)) for i in range(101)
        ]
    elif fault in {"duplicate", "different-duplicate"}:
        rows.append(copy.deepcopy(row))
        if fault == "different-duplicate":
            rows[1]["revision"] += 1
    elif fault in {"deployment", "environment"}:
        row[fault + "_id"] = "foreign"
    elif fault == "unselected":
        rows.append({"tenant_id": "another", "application_project_id": "unselected"})
    elif fault == "slot":
        bindings[1]["slot_id"] = bindings[0]["slot_id"]
    elif fault == "role":
        bindings.append({**bindings[1], "slot_id": "another-reviewer"})
    elif fault == "missing-root":
        del bindings[0]
    elif fault == "root-parent":
        bindings[0]["parent_slot_id"] = "reviewer"
    elif fault == "missing-parent":
        bindings[1]["parent_slot_id"] = "missing"
    elif fault == "cycle":
        bindings[1]["parent_slot_id"], bindings[2]["parent_slot_id"] = "verifier", "reviewer"
    elif fault == "root-definition":
        bindings[0]["agent_definition_id"] = "substitution"
    elif fault == "root-revision":
        bindings[0]["agent_revision"] += 1
    elif fault == "bool":
        row["revision"] = True
    elif fault == "float":
        row["revision"] = 1.5
    elif fault == "oversized-int":
        bindings[0]["agent_revision"] = 2**53
    elif fault == "purpose":
        bindings[1]["purpose"] = "general"
    elif fault == "selection":
        bindings[1]["selection"] = {"current": True}
    elif fault == "date":
        row["expires_at"] = "2026-01-01"
    elif fault == "extra":
        row["current"] = True
    elif fault == "nul":
        row["tenant_id"] = "bad\x00value"
    else:
        row["budget_profile_id"] = "x" * 513
    with pytest.raises(ValueError, match="asa_selection_rejected"):
        if fault == "oversized-int":
            # Deliver the invalid integer to the parser; the canonical producer
            # correctly refuses to serialize it before that boundary.
            subject.parse_asa_execution_selections(
                raw_payload=json.dumps(value, separators=(",", ":"), sort_keys=True).encode(),
                expected_environment_id=environment,
            )
        else:
            parse(value, environment)


def test_multiple_helpers_and_offset_time_preserve_declared_semantics():
    value, environment = profile()
    row = value["spec"]["asa_execution_selections"][0]
    row["expires_at"] = "2026-12-05T01:00:00+01:00"
    for i in range(2):
        row["model_bindings"].append(
            {
                **row["model_bindings"][0],
                "slot_id": "helper" + str(i),
                "role": "helper",
                "parent_slot_id": "root",
            }
        )
    assert strict_json(parse(value, environment)[0].selection_bytes) == row


@pytest.mark.parametrize("temperature", [None, 0, 0.5, 1.25, 2])
def test_explicit_model_settings_preserve_existing_numeric_domain(temperature):
    value, environment = profile()
    row = value["spec"]["asa_execution_selections"][0]
    row["model_bindings"][0]["selection"] = {
        "configuration_id": "model-configuration",
        "caching": {
            "option_id": "cache-option",
            "capability_digest": "a" * 64,
            "policy_digest": "b" * 64,
        },
        "settings": {
            "reasoning_effort": "medium",
            "temperature": temperature,
            "max_output_tokens": 1000,
        },
        "settings_capability_digest": "c" * 64,
    }
    assert parse(value, environment)[0].selection_bytes == canonical_json(row)


@pytest.mark.parametrize(
    "raw", [b"{}", b"null", b"[]", b"{" + b" " * 1024**2 + b"}", b'{"spec":{},"spec":{}}']
)
def test_complete_bounded_payload_required(raw):
    with pytest.raises(ValueError, match="asa_selection_rejected"):
        subject.parse_asa_execution_selections(raw_payload=raw, expected_environment_id="test")


def test_noncanonical_payload_refuses_without_changing_digest_domain():
    value, environment = profile()
    with pytest.raises(ValueError, match="asa_selection_rejected"):
        subject.parse_asa_execution_selections(
            raw_payload=json.dumps(value).encode(), expected_environment_id=environment
        )


def test_three_schema_mirrors_and_optional_exact_property():
    root = Path(__file__).resolve().parents[2]
    paths = [
        root / name
        for name in (
            "docs/contracts/schemas/domain.schema.json",
            "src/ai_support/data/schemas/domain.schema.json",
            "deployment/src/aep_deployment/data/domain.schema.json",
        )
    ]
    assert len({path.read_bytes() for path in paths}) == 1
    spec = json.loads(paths[0].read_bytes())["$defs"]["DeploymentProfile"]["properties"]["spec"]
    assert "asa_execution_selections" not in spec["required"]
    assert spec["properties"]["asa_execution_selections"] == {
        "type": "array",
        "items": {"$ref": "#/$defs/AsaExecutionSelection"},
        "maxItems": 100,
        "uniqueItems": True,
    }
