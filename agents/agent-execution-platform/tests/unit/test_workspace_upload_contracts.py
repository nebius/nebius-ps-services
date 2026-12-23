"""Public upload shapes and revision reads; custody equality belongs to the API owner."""

import copy
import json
from pathlib import Path

import pytest

from ai_support.contracts import ContractRegistry

PROJECT = Path(__file__).resolve().parents[2]
CONTRACTS = PROJECT / "docs/contracts"
WORKSPACE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}"
STATES = ("staged", "uploaded", "scanning", "ready", "blocked", "expired")


def admission(state):
    request = {
        "display_name": "notes.txt",
        "media_type": "text/plain",
        "bytes": 12,
        "sha256": "a" * 64,
        "purpose": "task_input",
    }
    return {
        "tenant_id": "tenant-example",
        "application_project_id": "project-example",
        "cloud_workspace_id": "workspace-example",
        "upload_id": "upload-example",
        "state": state,
        "expires_at": "2026-12-04T20:00:00Z",
        "staging_artifact_id": "artifact-example",
        "file_id": "file-example" if state == "ready" else None,
        "ready_artifact": {
            "artifact_id": "artifact-example",
            "tenant_id": "tenant-example",
            "application_project_id": "project-example",
            "object_version": "opaque-custody-example",
            "sha256": request["sha256"],
            "bytes": request["bytes"],
            "media_type": request["media_type"],
            "classification": "private",
            "lineage_id": "lineage-example",
        }
        if state == "ready"
        else None,
        "blocking_codes": [],
        "admitted_request": request,
        "admitted_request_digest": "b" * 64,
        "initiating_principal_id": "principal-example",
    }


@pytest.fixture(params=["docs/contracts", "src/ai_support/data"])
def registry(request):
    return ContractRegistry(PROJECT / request.param)


@pytest.mark.parametrize("state", STATES)
def test_exact_upload_state_projection(registry, state):
    value = admission(state)
    assert registry.validate("UploadAdmission", value) == value
    for field in ("file_id", "ready_artifact"):
        missing = copy.deepcopy(value)
        del missing[field]
        with pytest.raises(ValueError):
            registry.validate("UploadAdmission", missing)
        wrong = copy.deepcopy(value)
        wrong[field] = None if state == "ready" else admission("ready")[field]
        with pytest.raises(ValueError):
            registry.validate("UploadAdmission", wrong)


@pytest.mark.parametrize(
    "field,value",
    [("bytes", -1), ("sha256", "invalid"), ("object_version", ""), ("bucket", "private")],
)
def test_ready_projection_uses_existing_strict_artifact(registry, field, value):
    document = admission("ready")
    document["ready_artifact"][field] = value
    with pytest.raises(ValueError):
        registry.validate("UploadAdmission", document)


def test_domain_schema_mirrors_are_exact():
    canonical = (CONTRACTS / "schemas/domain.schema.json").read_bytes()
    for mirror in (
        "src/ai_support/data/schemas/domain.schema.json",
        "deployment/src/aep_deployment/data/domain.schema.json",
    ):
        assert (PROJECT / mirror).read_bytes() == canonical


def test_revision_get_is_authorized_observation_in_existing_workspace_namespace():
    paths = json.loads((CONTRACTS / "openapi.json").read_text())["paths"]
    route = paths[WORKSPACE + "/revisions/{revision_id}"]
    assert set(route) == {"get"}
    operation = route["get"]
    assert operation["operationId"] == "get_workspace_revision"
    assert operation["security"] == [{"session": []}]
    assert operation["x-access-scope"] == "project"
    assert operation["x-access-permissions"] == ["project.workspaces.read"]
    assert operation["x-access-match"] == "all"
    assert "requestBody" not in operation and "x-idempotency" not in operation
    assert {(p["in"], p["name"]) for p in operation["parameters"]} == {
        ("path", name)
        for name in ("tenant_id", "application_project_id", "workspace_id", "revision_id")
    }
    assert all(p["required"] for p in operation["parameters"])
    response = operation["responses"]["200"]
    assert response["content"]["application/json"]["schema"] == {
        "$ref": "schemas/domain.schema.json#/$defs/WorkspaceRevision"
    }
    assert response["headers"]["Cache-Control"]["schema"] == {"const": "no-store"}
    assert {
        p["name"] for p in paths[WORKSPACE + "/files"]["get"]["parameters"] if p["in"] == "query"
    } == {"limit", "cursor"}
    assert not any(
        p["in"] == "query" for p in paths[WORKSPACE + "/files/{id}/content"]["get"]["parameters"]
    )


def test_revision_manifest_identity_stays_opaque_string():
    schema = json.loads((CONTRACTS / "schemas/domain.schema.json").read_text())
    identity = schema["$defs"]["WorkspaceRevision"]["properties"]["manifest_artifact_id"]
    assert identity["type"] == "string"
    assert "$ref" not in identity


def test_revision_read_has_exact_packaged_permission_mapping():
    source = (CONTRACTS / "human-access.json").read_bytes()
    assert (PROJECT / "src/ai_support/data/current-human-access.json").read_bytes() == source
    mappings = json.loads(source)["api_operations"]
    matches = [row for row in mappings if row["operation_id"] == "get_workspace_revision"]
    assert matches == [
        {
            "path": WORKSPACE + "/revisions/{revision_id}",
            "method": "get",
            "operation_id": "get_workspace_revision",
            "scope": "project",
            "permissions": ["project.workspaces.read"],
            "permission_match": "all",
        }
    ]
