"""Protected project selection is explicit and independent of staging permission."""

import copy
import json
from pathlib import Path

import pytest
from tests.fixtures.lifecycle_identity import Issuer
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.unit.test_model_credential_policy import REGISTRY, startup

from ai_support.contracts import DATA, canonical_json
from ai_support.model_connections.catalog_policy import load_catalog_approvals
from ai_support.model_connections.credential_policy import hash_document, load_approvals
from ai_support.model_gateway.catalog_transport import CatalogTransportPolicy


@pytest.fixture
def inputs(tmp_path):
    deployment, approvals = startup(project="project")
    deployment["spec"]["services"][-1]["endpoint"] = "https://model.example.invalid/v1/"
    approvals["deployment_profile_sha256"] = hash_document(deployment)
    staging = load_approvals(approvals, deployment, REGISTRY)
    settings = {
        "schema_version": 1,
        "deployment_profile_sha256": hash_document(deployment),
        "ca_pem": Issuer(tmp_path).path.read_text(),
        "approvals": [
            {
                "tenant_id": "tenant",
                "application_project_id": "project",
                "environment_id": "environment",
                "provider_profile_id": "provider",
                "model_service_binding_id": "model-staging",
                "provider_project_id": "aiproject-fixture",
                "deadline_seconds": 10,
                "max_response_bytes": 10000,
                "max_models": 100,
                "max_pending_checks": 1,
            }
        ],
    }
    return deployment, staging, settings


def selected(snapshot, tenant="tenant", project="project", provider="provider"):
    return snapshot.resolve(
        tenant, project, {"environment_id": "environment", "provider_profile_id": provider}
    )


def test_explicit_policy_is_detached_and_binds_exact_staging_and_trust(inputs):
    deployment, staging, raw = inputs
    snapshot = load_catalog_approvals(raw, deployment, REGISTRY, staging)
    chosen = selected(snapshot)
    original = chosen.record
    assert original["staging_approval"]["deployment_profile_sha256"] == hash_document(deployment)
    assert chosen.transport.endpoint == "https://model.example.invalid/v1/models"
    assert chosen.transport.provider_project_id == "aiproject-fixture"
    raw["approvals"][0]["provider_project_id"] = "changed"
    deployment["spec"]["services"][-1]["endpoint"] = "https://other.example.invalid/v1/"
    observation = chosen.record
    observation["endpoint"] = "untrusted-mutation"
    assert selected(snapshot).record == original and chosen.record == original
    assert selected(snapshot).digest == chosen.digest
    assert "aiproject-fixture" not in repr(chosen) and "BEGIN CERTIFICATE" not in repr(snapshot)


def test_no_catalog_approval_does_not_reinterpret_staging(inputs):
    deployment, staging, _ = inputs
    assert load_catalog_approvals(None, deployment, REGISTRY, staging) is None


@pytest.mark.parametrize(
    "tenant,project,provider",
    [
        ("other", "project", "provider"),
        ("tenant", None, "provider"),
        ("tenant", "other", "provider"),
        ("tenant", "project", "other"),
    ],
)
def test_unapproved_scope_cannot_select_policy(inputs, tenant, project, provider):
    deployment, staging, raw = inputs
    with pytest.raises(ValueError, match="Catalog approval unavailable"):
        selected(
            load_catalog_approvals(raw, deployment, REGISTRY, staging), tenant, project, provider
        )


@pytest.mark.parametrize(
    "case",
    [
        "unknown",
        "duplicate",
        "version-float",
        "version-bool",
        "missing-staging",
        "wrong-deployment",
        "changed-binding",
        "wrong-binding",
        "tenant-owned",
        "bad-ca",
        "empty-bad-ca",
        "deadline-float",
        "deadline-bool",
        "deadline-zero",
        "too-long",
        "too-many-models",
        "too-many-pending",
        "oversized-body",
        "project-query",
        "control",
        "base-path",
        "unsafe-destination",
    ],
)
def test_malformed_or_unbound_configuration_fails_before_io(inputs, case):
    deployment, staging, raw = inputs
    row = raw["approvals"][0]
    if case == "unknown":
        raw["authority"] = True
    elif case == "duplicate":
        raw["approvals"].append(copy.deepcopy(row))
    elif case == "version-float":
        raw["schema_version"] = 1.0
    elif case == "version-bool":
        raw["schema_version"] = True
    elif case == "missing-staging":
        staging = None
    elif case == "wrong-deployment":
        raw["deployment_profile_sha256"] = "0" * 64
    elif case == "changed-binding":
        deployment["spec"]["services"][-1]["residency"] = "changed"
    elif case == "wrong-binding":
        row["model_service_binding_id"] = "unknown"
    elif case == "tenant-owned":
        row["application_project_id"] = None
    elif case in {"bad-ca", "empty-bad-ca"}:
        raw["ca_pem"] = "invalid"
        if case == "empty-bad-ca":
            raw["approvals"] = []
    elif case == "deadline-float":
        row["deadline_seconds"] = 1.0
    elif case == "deadline-bool":
        row["deadline_seconds"] = True
    elif case == "deadline-zero":
        row["deadline_seconds"] = 0
    elif case == "too-long":
        row["deadline_seconds"] = 31
    elif case == "too-many-models":
        row["max_models"] = 1001
    elif case == "too-many-pending":
        row["max_pending_checks"] = 11
    elif case == "oversized-body":
        row["max_response_bytes"] = 2097153
    elif case == "project-query":
        row["provider_project_id"] = "project&override=true"
    elif case == "control":
        row["provider_profile_id"] += "\n"
    elif case == "base-path":
        deployment["spec"]["services"][-1]["endpoint"] += "other"
    elif case == "unsafe-destination":
        deployment["spec"]["services"][-1]["endpoint"] = "http://model.example.invalid/v1/"
    with pytest.raises(ValueError, match="Invalid catalog approvals"):
        load_catalog_approvals(raw, deployment, REGISTRY, staging)


def test_serialized_duplicates_and_canonical_mirror(inputs):
    deployment, staging, raw = inputs
    encoded = canonical_json(raw)
    valid = load_catalog_approvals(encoded, deployment, REGISTRY, staging)
    assert selected(valid).transport.max_models == 100
    with pytest.raises(ValueError, match="Invalid catalog approvals"):
        load_catalog_approvals(
            encoded[:-1] + b',"schema_version":1}', deployment, REGISTRY, staging
        )
    canonical = (
        Path(__file__).resolve().parents[2]
        / "docs/contracts/schemas/model-catalog-approvals.schema.json"
    )
    assert (
        canonical.read_bytes()
        == (DATA / "schemas/model-catalog-approvals.schema.json").read_bytes()
    )
    assert json.loads(canonical.read_bytes())["additionalProperties"] is False


@pytest.mark.parametrize(
    "destination",
    [
        "http://localhost/v1/models",
        "https://user:pass@localhost/v1/models",
        "https://localhost/v1/models?next=bad",
        "https://localhost/v1/models#x",
        "https://localhost/v1/models/",
        "https://localhost:0/v1/models",
        "https://localhost:65536/v1/models",
        "https://local\\host/v1/models",
        "https://localhost/%76%31/models",
    ],
)
def test_transport_destination_has_one_canonical_shape(inputs, destination):
    with pytest.raises(ValueError, match="Invalid catalog destination"):
        CatalogTransportPolicy(
            destination, "aiproject-fixture", inputs[2]["ca_pem"].encode(), 1, 1000, 100
        )
