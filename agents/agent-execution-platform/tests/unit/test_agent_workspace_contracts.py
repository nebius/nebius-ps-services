"""Authoring wire-contract regressions, not execution or authorization evidence."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.contracts import ContractRegistry

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = json.loads((ROOT / "docs/contracts/fixtures/agent-authoring.json").read_bytes())
CASES = FIXTURES["schemas"]

# These public inputs and retained bindings separate authoring, selection and
# admission. Keep explicit coverage instead of silently testing a smaller catalog.
BOUNDARIES = {
    "AgentProfileReference",
    "AgentReferenceSelection",
    "AgentModelSettings",
    "AgentSafeguards",
    "AgentToolComponentSelection",
    "AgentToolInstallationReference",
    "AgentToolSetupContext",
    "AgentToolSetupWrite",
    "AgentToolSetupRecord",
    "AgentStartRequest",
    "AgentStartAdmit",
    "AgentStartReceipt",
    "WorkspaceCapabilitySelectionUpdate",
    "WorkspaceCapabilitySelection",
    "WorkspaceAgentAttachmentCreate",
    "WorkspaceAgentAttachmentUpdate",
    "WorkspaceAgentAttachment",
    "WorkspaceCapabilityBinding",
    "WorkspaceExecutionBinding",
}
WRITES = {
    "prepare_agent_start": "AgentStartRequest",
    "admit_agent_start": "AgentStartAdmit",
    "save_agent_tool_setup": "AgentToolSetupWrite",
    "update_workspace_capability_selection": "WorkspaceCapabilitySelectionUpdate",
}
CLIENT_BOUNDARIES = {
    "AgentProfileReference",
    "AgentReferenceSelection",
    "AgentModelSettings",
    "AgentSafeguards",
    "AgentToolComponentSelection",
    "AgentToolInstallationReference",
    "AgentToolSetupContext",
    "AgentToolSetupWrite",
    "AgentToolSetupRecord",
    "WorkspaceCapabilitySelection",
    "WorkspaceAgentAttachmentCreate",
    "WorkspaceAgentAttachmentUpdate",
    "WorkspaceAgentAttachment",
    "WorkspaceExecutionBinding",
}


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_original_authoring_examples_at_product_registry(registry, case):
    value = copy.deepcopy(case["value"])
    if case["valid"]:
        assert registry.validate(case["definition"], value) is value
    else:
        with pytest.raises(ValueError):
            registry.validate(case["definition"], value)
    assert value == case["value"]


def test_required_boundaries_have_positive_and_negative_examples():
    for name in BOUNDARIES:
        assert {row["valid"] for row in CASES if row["definition"] == name} == {True, False}


def test_authoring_schema_mirrors_and_public_client_definitions(registry):
    canonical = json.loads((ROOT / "docs/contracts/schemas/domain.schema.json").read_bytes())
    deployed = json.loads(
        (ROOT / "deployment/src/aep_deployment/data/domain.schema.json").read_bytes()
    )
    client = json.loads((ROOT / "frontend/src/lib/generated/runtime.schema.json").read_bytes())
    assert registry.schema == canonical == deployed
    assert BOUNDARIES.intersection(client["$defs"]) == CLIENT_BOUNDARIES
    for name in BOUNDARIES:
        assert canonical["$defs"][name]["additionalProperties"] is False
    for name in CLIENT_BOUNDARIES:
        assert client["$defs"][name] == canonical["$defs"][name]


@pytest.mark.parametrize("operation_id,definition", WRITES.items())
def test_start_and_setup_commands_keep_scoped_idempotent_contract(operation_id, definition):
    api = json.loads((ROOT / "docs/contracts/openapi.json").read_bytes())
    candidates = [
        (path, method, operation)
        for path, methods in api["paths"].items()
        for method, operation in methods.items()
        if isinstance(operation, dict) and operation.get("operationId") == operation_id
    ]
    assert len(candidates) == 1
    path, method, operation = candidates[0]
    assert path.startswith("/v1/tenants/{tenant_id}/projects/{application_project_id}/")
    assert method in {"post", "put"}
    assert operation["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "schemas/domain.schema.json#/$defs/" + definition
    }
    parameters = {row["name"]: row for row in operation["parameters"]}
    for name in ("Idempotency-Key", "X-CSRF-Token", "X-AEP-Contract-Identity"):
        assert parameters[name]["required"] is True
        assert parameters[name]["in"] == "header"
    access = json.loads((ROOT / "src/ai_support/data/current-human-access.json").read_bytes())
    # The operation policy remains the authority owner; wire declarations alone
    # cannot confer either permission or an effective workspace binding.
    entries = [row for row in access["api_operations"] if row["operation_id"] == operation_id]
    assert len(entries) == 1
    assert entries[0]["scope"] == "project"
    assert entries[0]["path"] == path
    assert entries[0]["method"] == method
    expected_permissions = {
        "prepare_agent_start": {"project.agents.read", "project.runs.create"},
        "admit_agent_start": {"project.runs.create", "project.models.use", "project.agents.read"},
        "save_agent_tool_setup": {"project.agents.manage"},
        "update_workspace_capability_selection": {"project.workspaces.tools.configure"},
    }
    assert set(entries[0]["permissions"]) == expected_permissions[operation_id]
    assert entries[0]["permission_match"] == "all"
