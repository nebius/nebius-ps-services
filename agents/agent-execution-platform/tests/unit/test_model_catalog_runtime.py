"""Closed protected startup inputs; no fabricated catalog or execution authority."""

import copy
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.fixtures.lifecycle_identity import Issuer, protected
from tests.fixtures.lifecycle_identity import remove_lifecycle_material as remove_lifecycle_material
from tests.unit.test_model_credential_policy import startup

from ai_support.login_credentials import KubernetesRuntime
from ai_support.model_connections.catalog_policy import CatalogApprovals
from ai_support.model_connections.credential_policy import hash_document
from ai_support.model_gateway import catalog_runtime as runtime


@pytest.fixture
def inputs(tmp_path):
    deployment, staging = startup(project="project")
    deployment["spec"]["services"][-1]["endpoint"] = "https://model.example.invalid/v1/"
    staging["deployment_profile_sha256"] = hash_document(deployment)
    catalog = {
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
                "deadline_seconds": 1,
                "max_response_bytes": 10000,
                "max_models": 100,
                "max_pending_checks": 1,
            }
        ],
    }
    documents = dict(
        zip(("deployment", "staging", "catalog"), (deployment, staging, catalog), strict=True)
    )
    paths = {name: tmp_path / (name + ".json") for name in documents}
    for name, document in documents.items():
        protected(paths[name], json.dumps(document).encode())
    config = {
        "deployment_profile_file": str(paths["deployment"]),
        "staging_approvals_file": str(paths["staging"]),
        "catalog_approvals_file": str(paths["catalog"]),
        "control": {
            "origin": "https://control.example.invalid",
            "certificate_file": str(tmp_path / "control-certificate.pem"),
            "key_file": str(tmp_path / "control-key.pem"),
            "ca_file": str(tmp_path / "control-ca.pem"),
        },
        "custody": {
            "api_origin": "https://custody.example.invalid",
            "namespace": "custody-fixture",
            "ca_file": str(tmp_path / "custody-ca.pem"),
            "token_file": str(tmp_path / "token"),
        },
        "deployment_id": "deployment",
        "environment_id": "environment",
        "registration_id": "registration",
        "expected_designation_revision": 1,
        "expected_boot_epoch": 0,
        "poll_interval_seconds": 0.05,
    }
    paths["config"] = tmp_path / "runtime.json"
    protected(paths["config"], json.dumps(config).encode())
    return SimpleNamespace(config=config, documents=documents, paths=paths)


def save(inputs, key="config"):
    value = inputs.config if key == "config" else inputs.documents[key]
    protected(inputs.paths[key], json.dumps(value).encode())


def reject(inputs):
    with pytest.raises(ValueError, match="^Invalid catalog gateway configuration$"):
        runtime.load_catalog_runtime(inputs.paths["config"])


def test_actual_original_policy_joins_and_detached_runtime(inputs):
    result = runtime.load_catalog_runtime(inputs.paths["config"])
    assert result.poll_interval_seconds == 0.05
    policy = result.gateway_inputs["approvals"]
    custody = result.gateway_inputs["custody_runtime"]
    assert type(policy) is CatalogApprovals and type(custody) is KubernetesRuntime
    selected = policy.resolve(
        "tenant", "project", {"environment_id": "environment", "provider_profile_id": "provider"}
    )
    original = selected.record
    assert original["endpoint"] == "https://model.example.invalid/v1/models"
    assert original["provider_project_id"] == "aiproject-fixture"
    assert result.gateway_inputs["deployment_id"] == "deployment"
    assert result.gateway_inputs["expected_designation_revision"] == 1
    assert result.gateway_inputs["expected_boot_epoch"] == 0
    assert custody.api_origin == inputs.config["custody"]["api_origin"]
    assert custody.token_file == Path(inputs.config["custody"]["token_file"])
    assert not custody.token_file.exists()  # The loader never retrieves credential material.
    assert "control.example" not in repr(result) and "BEGIN CERTIFICATE" not in repr(result)
    with pytest.raises(TypeError):
        result.gateway_inputs["deployment_id"] = "other"
    inputs.documents["catalog"]["approvals"][0]["provider_project_id"] = "changed"
    save(inputs, "catalog")
    assert selected.record == original


@pytest.mark.parametrize("interval", [0.05, 1, 1.5, 30])
def test_exact_allowed_intervals(inputs, interval):
    inputs.config["poll_interval_seconds"] = interval
    save(inputs)
    assert runtime.load_catalog_runtime(inputs.paths["config"]).poll_interval_seconds == interval


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_designation_revision", True),
        ("expected_designation_revision", 1.0),
        ("expected_designation_revision", 0),
        ("expected_designation_revision", 2**53),
        ("expected_boot_epoch", False),
        ("expected_boot_epoch", 0.0),
        ("expected_boot_epoch", -1),
        ("expected_boot_epoch", 2**53),
        ("poll_interval_seconds", True),
        ("poll_interval_seconds", "1"),
        ("poll_interval_seconds", 0),
        ("poll_interval_seconds", 30.001),
        ("poll_interval_seconds", float("nan")),
        ("poll_interval_seconds", float("inf")),
        ("deployment_id", "invalid identity"),
        ("environment_id", "unapproved"),
        ("registration_id", ""),
        ("registration_id", False),
    ],
)
def test_invalid_lifecycle_and_scope_inputs(inputs, field, value):
    inputs.config[field] = value
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize(
    "field",
    [
        "deployment_profile_file",
        "staging_approvals_file",
        "catalog_approvals_file",
        "control",
        "custody",
        "deployment_id",
        "environment_id",
        "registration_id",
        "expected_designation_revision",
        "expected_boot_epoch",
        "poll_interval_seconds",
    ],
)
def test_each_required_field_is_present(inputs, field):
    del inputs.config[field]
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize(
    "owner,field",
    [
        (None, "boot_receipt"),
        (None, "database_url"),
        (None, "schema_version"),
        ("control", "proxy"),
        ("custody", "token"),
    ],
)
def test_unknown_fields_cannot_supply_authority_or_credentials(inputs, owner, field):
    target = inputs.config if owner is None else inputs.config[owner]
    target[field] = "untrusted-field"
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize(
    "owner,field",
    [
        ("control", "origin"),
        ("control", "certificate_file"),
        ("control", "key_file"),
        ("control", "ca_file"),
        ("custody", "api_origin"),
        ("custody", "namespace"),
        ("custody", "ca_file"),
        ("custody", "token_file"),
    ],
)
def test_nested_references_are_required(inputs, owner, field):
    del inputs.config[owner][field]
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize(
    "value",
    [
        "relative.json",
        "",
        "/tmp/../input",
        "//tmp/input",
        "/tmp/input/",
        "/tmp/./input",
        "/tmp/line\ninput",
        None,
        1,
    ],
)
def test_malformed_file_references_fail_before_read(inputs, value):
    inputs.config["staging_approvals_file"] = value
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize("owner,field", [("control", "key_file"), ("custody", "token_file")])
def test_credential_references_must_be_absolute(inputs, owner, field):
    inputs.config[owner][field] = "relative"
    save(inputs)
    reject(inputs)


@pytest.mark.parametrize("name", ["config", "deployment", "staging", "catalog"])
def test_each_input_rejects_duplicate_keys(inputs, name):
    path = inputs.paths[name]
    raw = path.read_bytes()
    duplicate = (
        "deployment_id"
        if name == "config"
        else ("kind" if name == "deployment" else "schema_version")
    )
    protected(path, raw[:-1] + (',"' + duplicate + '":1}').encode())
    reject(inputs)


@pytest.mark.parametrize("name", ["config", "deployment", "staging", "catalog"])
def test_each_input_has_a_byte_limit(inputs, name):
    maximum = 65536 if name == "config" else 2097152
    protected(inputs.paths[name], b" " * (maximum + 1))
    reject(inputs)


@pytest.mark.parametrize("name", ["config", "deployment", "staging", "catalog"])
def test_each_input_is_owned_and_protected(inputs, name):
    inputs.paths[name].chmod(0o640)
    reject(inputs)


@pytest.mark.parametrize("name", ["config", "deployment", "staging", "catalog"])
def test_each_input_rejects_symlink_leaf(inputs, name, tmp_path):
    original = inputs.paths[name]
    retained = tmp_path / (name + "-original.json")
    original.rename(retained)
    original.symlink_to(retained)
    reject(inputs)


def test_nonregular_input_is_rejected_without_blocking(inputs):
    path = inputs.paths["catalog"]
    path.unlink()
    os.mkfifo(path, 0o600)
    try:
        reject(inputs)
    finally:
        path.unlink()


def test_foreign_owner_is_rejected(inputs, monkeypatch):
    expected = os.geteuid()
    monkeypatch.setattr(os, "geteuid", lambda: expected + 1)
    reject(inputs)


@pytest.mark.parametrize("name", ["config", "deployment", "staging", "catalog"])
def test_final_reread_rejects_changed_original_inputs(inputs, monkeypatch, name):
    original_read = runtime.protected_read
    selected = inputs.paths[name]
    changed = False

    def read(path, limit):
        nonlocal changed
        raw = original_read(path, limit)
        if path == selected and not changed:
            changed = True
            protected(path, raw + b" ")
        return raw

    monkeypatch.setattr(runtime, "protected_read", read)
    reject(inputs)
    assert changed


@pytest.mark.parametrize(
    "case", ["missing-staging", "wrong-deployment", "wrong-binding", "serialized-policy"]
)
def test_original_approval_chain_cannot_be_replaced(inputs, case):
    if case == "missing-staging":
        inputs.documents["staging"] = None
        save(inputs, "staging")
    elif case == "wrong-deployment":
        inputs.documents["catalog"]["deployment_profile_sha256"] = "0" * 64
        save(inputs, "catalog")
    elif case == "wrong-binding":
        inputs.documents["staging"]["approvals"][0]["model_service_binding_id"] = "unknown"
        save(inputs, "staging")
    else:
        valid = runtime.load_catalog_runtime(inputs.paths["config"])
        policy = valid.gateway_inputs["approvals"].resolve(
            "tenant",
            "project",
            {"environment_id": "environment", "provider_profile_id": "provider"},
        )
        inputs.documents["catalog"] = copy.deepcopy(policy.record)
        save(inputs, "catalog")
    reject(inputs)
