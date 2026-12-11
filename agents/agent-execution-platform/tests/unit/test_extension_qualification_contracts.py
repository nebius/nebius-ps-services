"""Qualification wires reject authority inflation and incomplete evidence."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.contracts import ContractRegistry


def evidence():
    return {
        "evidence_id": "evidence_one",
        "tenant_id": "tenant_one",
        "application_project_id": "project_one",
        "installation_id": "installation_one",
        "validated_revision": 3,
        "testing_revision": 4,
        "qualified_revision": 5,
        "package_digest": "1" * 64,
        "bundle_digest": "2" * 64,
        "inventory_digest": "3" * 64,
        "order_digest": "4" * 64,
        "file_count": 2,
        "skill_count": 1,
        "policy_revision": 1,
        "profile": "instruction-only-v1",
        "scope": "instruction-only-content-qualification",
        "qualified_for_runtime": False,
        "checks": [
            "carrier_custody",
            "archive_structure",
            "complete_inventory",
            "instruction_text",
            "entrypoints",
            "dependency_order",
        ],
        "not_applicable_checks": ["mcp_discovery", "script_execution", "hook_events"],
        "created_at": "2026-12-08T12:00:00Z",
    }


@pytest.mark.parametrize("project", ["project_one", None])
def test_historical_qualification_is_closed_and_profile_specific(project):
    value = evidence()
    value["application_project_id"] = project
    assert ContractRegistry().validate("ExtensionQualificationEvidence", value) == value


@pytest.mark.parametrize(
    ("key", "replacement"),
    [
        ("qualified_for_runtime", True),
        ("scope", "runtime-qualified"),
        ("profile", "executable"),
        ("bundle_digest", None),
        ("package_digest", "A" * 64),
        ("file_count", True),
        ("file_count", 501),
        ("skill_count", 0),
        ("testing_revision", 0),
        ("qualified_revision", 2**53),
        ("policy_revision", True),
        ("evidence_id", "../foreign"),
        ("checks", ["mcp_discovery"]),
        ("not_applicable_checks", []),
        ("not_applicable_checks", ["script_execution", "mcp_discovery", "hook_events"]),
        ("created_at", "not-a-timestamp"),
        ("created_at", "2026-02-30T12:00:00Z"),
        ("created_at", "2026-12-08T12:00:00"),
        ("storage_version", "private-provider-version"),
        ("files", []),
    ],
)
def test_evidence_rejects_incomplete_or_authority_inflating_metadata(key, replacement):
    value = evidence()
    value[key] = replacement
    with pytest.raises(ValueError):
        ContractRegistry().validate("ExtensionQualificationEvidence", value)


@pytest.mark.parametrize("key", list(evidence()))
def test_evidence_requires_every_binding(key):
    value = evidence()
    del value[key]
    with pytest.raises(ValueError):
        ContractRegistry().validate("ExtensionQualificationEvidence", value)


@pytest.mark.parametrize("key", ["expected_revision", "policy_revision"])
@pytest.mark.parametrize("value", [True, 0, 2**53])
def test_test_command_rejects_unsafe_cas_values(key, value):
    command = {"expected_revision": 3, "package_digest": "1" * 64, "policy_revision": 1}
    command[key] = value
    with pytest.raises(ValueError):
        ContractRegistry().validate("ExtensionRevisionCommand", command)


def test_evidence_read_contracts_require_current_scoped_visibility():
    root = Path(__file__).resolve().parents[2]
    api = json.loads((root / "docs/contracts/openapi.json").read_bytes())
    for scope, prefix, permission in (
        (
            "project",
            "/v1/tenants/{tenant_id}/projects/{application_project_id}/tools",
            "project.tools.read",
        ),
        ("tenant", "/v1/tenants/{tenant_id}/foundation", "tenant.tools.manage"),
    ):
        operation = api["paths"][prefix + "/{id}/evidence/{evidence_id}"]["get"]
        assert operation["operationId"] == f"get_{scope}_extension_qualification_evidence"
        assert operation["x-access-permissions"] == [permission]
        assert operation["security"] == [{"session": []}]
        assert all(parameter["in"] == "path" for parameter in operation["parameters"])
        success = operation["responses"]["200"]
        assert success["headers"]["Cache-Control"]["schema"] == {"const": "no-store"}
        assert success["content"]["application/json"]["schema"]["$ref"].endswith(
            "/ExtensionQualificationEvidence"
        )
        test = api["paths"][prefix + "/{id}/test"]["post"]
        assert test["x-status-operation"] == f"get_{scope}_extension"
        assert "202" in test["responses"]


def test_qualification_states_do_not_rewrite_validated_receipt_contract():
    registry = ContractRegistry()
    value = {
        "installation_id": "installation_one",
        "tenant_id": "tenant_one",
        "application_project_id": "project_one",
        "scope": "project",
        "kind": "skill",
        "revision": 3,
        "scope_revision": 3,
        "state": "validated",
        "package_digest": "1" * 64,
        "bundle_digest": None,
        "policy_revision": 1,
        "source": {
            "kind": "upload",
            "reference": "artifact_one",
            "digest": "2" * 64,
            "commit": None,
        },
        "access": {
            "eligible_role_ids": ["role_one"],
            "execution_profile_id": "instruction-only-v1",
            "credential_connection_ids": [],
            "destination_binding_ids": [],
        },
        "mandatory": False,
        "evidence_ids": [],
        "reason_code": "instruction_only_structure",
        "created_at": "2026-12-08T12:00:00Z",
        "updated_at": "2026-12-08T12:00:00Z",
        "display_name": "Example",
        "version": "1.0",
        "component_ids": ["skill_one"],
    }
    original = copy.deepcopy(value)
    assert registry.validate("ExtensionInstallation", value) == original
    value.update(state="testing", reason_code="instruction_only_testing", revision=4)
    assert registry.validate("ExtensionInstallation", value) == value
    value.update(state="ready_to_activate", reason_code="instruction_only_qualified", revision=5)
    with pytest.raises(ValueError):
        registry.validate("ExtensionInstallation", value)
    value.update(bundle_digest="2" * 64, evidence_ids=["evidence_one"])
    assert registry.validate("ExtensionInstallation", value) == value
    value["evidence_ids"].append("foreign_evidence")
    with pytest.raises(ValueError):
        registry.validate("ExtensionInstallation", value)
    assert registry.validate("ExtensionInstallation", original) == original
