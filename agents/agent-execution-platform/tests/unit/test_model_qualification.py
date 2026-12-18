"""Synthetic closed-record controls; these fixtures are not qualification authority."""

import copy
import hashlib
import json

import pytest

from ai_support.contracts import canonical_json
from ai_support.model_configurations.policy import candidate_digest, source_pins
from ai_support.model_configurations.qualification import PROFILE, decode_model_qualification


def hashed(value):
    return hashlib.sha256(canonical_json(value)).hexdigest()


def qualification_record():
    settings = {
        "provider_profile_id": "provider",
        "model_profile_id": "model",
        "provider_revision": "synthetic-v1",
        "purpose": "general",
        "max_output_tokens": 100,
        "max_cost_microunits": 0,
        "deadline_seconds": 30,
        "connection_id": "connection",
        "connection_grant_id": None,
        "cache_policy": None,
    }
    connection_settings = {
        "name": "synthetic",
        "environment_id": "environment",
        "provider_profile_id": "provider",
        "provider_metadata": {
            "kind": "self_hosted",
            "locality": "synthetic-local",
            "budget_owner_ref": "budget",
        },
    }
    connection = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "connection_id": "connection",
        "revision": 1,
        "settings": connection_settings,
        "candidate_digest": hashed(connection_settings),
        "credential_connection_id": "custody",
    }
    policy = {"approval_policy_sha256": "a" * 64, "deployment_profile_sha256": "b" * 64}
    pins = source_pins(
        policy,
        tenant="tenant",
        project="project",
        environment="environment",
        settings=settings,
        connection=(1, connection_settings, "custody"),
        binding_digest="c" * 64,
    )
    project = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "environment_id": "environment",
        "configuration_id": "model-configuration",
        "revision": 1,
        "settings": settings,
        "source_pins": pins,
        "connection_id": "connection",
        "connection_revision": 1,
        "requires_credentials_manage": False,
    }
    project["candidate_digest"] = candidate_digest(
        tenant="tenant", project="project", environment="environment", settings=settings, pins=pins
    )
    desired = {
        "repository_binding_id": "repository",
        "environment_id": "environment",
        "commit_sha": "a" * 40,
        "configuration_digest": "d" * 64,
        "generation": 1,
        "review_evidence_id": "review",
    }
    grant = {
        "verification_id": "verification",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "release_manifest_digest": "e" * 64,
        "configuration_digest": "d" * 64,
        "desired_generation": 1,
        "deployment_lock_id": "lock",
        "recovery_generation": "recovery",
        "fixture_manifest_id": "fixture",
        "allowed_tenant_ids": ["tenant"],
        "allowed_target_scope_ids": ["target"],
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
        "budget": {
            "reservation_id": "reservation",
            "root_ledger_id": "ledger",
            "max_tokens": 100,
            "max_tool_calls": 1,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": "2030-01-01T01:00:00Z",
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
        "expires_at": "2030-01-01T02:00:00Z",
    }
    completion = {
        "verification_id": "verification",
        "grant_sha256": hashed(grant),
        "reservation_id": "reservation",
        "terminal_revision": 2,
        "evidence_artifact_id": "E",
        "evidence_sha256": "e" * 64,
        "transcript_sha256": "f" * 64,
        "status": "succeeded",
        "cleanup_status": "quiescent",
        "completed_at": "2030-01-01T00:01:00Z",
    }
    completion["receipt_sha256"] = hashed(completion)
    selected = {
        field: "f" * 64
        for field in (
            "model_profile_digest",
            "authentication_profile_digest",
            "wire_contract_digest",
            "execution_policy_sha256",
            "request_schema_sha256",
            "event_schema_sha256",
            "client_tool_manifest_sha256",
            "runtime_digest",
            "runtime_lock_sha256",
        )
    }
    selected.update(
        provider_binding_digest="c" * 64,
        authentication_profile_id="anonymous",
        auth_profile="none",
        credential_generation=None,
        connection_grant_id=None,
        connection_grant_revision=None,
        wire_contract_id="wire",
    )
    result = {
        "schema_version": 1,
        "qualification_profile": PROFILE,
        "operation_id": "operation",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "project_revision": project,
        "connection_revision": connection,
        "selected": selected,
        "base": {
            "desired_revision": desired,
            "profile_sha256": "b" * 64,
            "release_manifest_digest": "e" * 64,
            "schema_sha256": "f" * 64,
            "import_receipt_sha256": "f" * 64,
        },
        "grant": grant,
        "grant_sha256": hashed(grant),
        "fixture_manifest_sha256": "f" * 64,
        "target_scope_id": "target",
        "reservation": {
            "deployment_id": "deployment",
            "environment_id": "environment",
            "verification_id": "verification",
            "grant_sha256": hashed(grant),
            "reservation_id": "reservation",
            "reservation_revision": 1,
            "request_sha256": "f" * 64,
        },
        "completion": completion,
        "authority": {
            "principal_id": "principal",
            "principal_revision": 0,
            "tenant_revision": 1,
            "project_revision": 1,
            "authentication_provider_id": "idp",
            "authentication_provider_revision": 1,
            "recovery_generation": "recovery",
        },
        "executor_transcript_sha256": "f" * 64,
        "independent_observations_sha256": "f" * 64,
        "verification_rule_profile": PROFILE,
        "verifier_implementation_sha256": "f" * 64,
        "status": "succeeded",
        "blocking_codes": [],
        "admitted_at": "2030-01-01T00:00:00Z",
        "started_at": "2030-01-01T00:00:01Z",
        "completed_at": completion["completed_at"],
        "valid_until": grant["budget"]["deadline"],
        "cleanup_status": "quiescent",
    }
    result["qualification_id"] = "pmq:" + hashed(
        {
            "profile": PROFILE,
            "operation_id": "operation",
            "completion_receipt_sha256": completion["receipt_sha256"],
        }
    )
    return result


def test_closed_record_has_detached_canonical_identity_and_no_grant():
    value = qualification_record()
    raw = canonical_json(value)
    parsed = decode_model_qualification(raw)
    assert parsed.canonical_bytes == raw
    assert parsed.digest == hashlib.sha256(raw).hexdigest()
    parsed.record["project_revision"]["settings"]["purpose"] = "judging"
    assert parsed.record == value
    assert not hasattr(parsed, "qualified_for_runtime")


def test_initial_profile_rejects_managed_metadata_even_with_consistent_hashes():
    value = qualification_record()
    c, p = value["connection_revision"], value["project_revision"]
    c["settings"]["provider_metadata"] = {
        "kind": "managed",
        "region": "region",
        "provider_project_ref": "project",
        "billing_owner_ref": "billing",
    }
    c["candidate_digest"] = hashed(c["settings"])
    p["source_pins"] = source_pins(
        {
            key: p["source_pins"][key]
            for key in ("approval_policy_sha256", "deployment_profile_sha256")
        },
        tenant=p["tenant_id"],
        project=p["application_project_id"],
        environment=p["environment_id"],
        settings=p["settings"],
        connection=(c["revision"], c["settings"], c["credential_connection_id"]),
        binding_digest=value["selected"]["provider_binding_digest"],
    )
    p["candidate_digest"] = candidate_digest(
        tenant=p["tenant_id"],
        project=p["application_project_id"],
        environment=p["environment_id"],
        settings=p["settings"],
        pins=p["source_pins"],
    )
    with pytest.raises(ValueError):
        decode_model_qualification(canonical_json(value))


@pytest.mark.parametrize(
    "path,value",
    [
        (("project_revision", "tenant_id"), "foreign"),
        (("project_revision", "environment_id"), "foreign"),
        (("project_revision", "connection_id"), "foreign"),
        (("project_revision", "connection_revision"), 2),
        (("project_revision", "candidate_digest"), "0" * 64),
        (("project_revision", "source_pins", "deployment_profile_sha256"), "0" * 64),
        (("connection_revision", "candidate_digest"), "0" * 64),
        (("connection_revision", "settings", "provider_profile_id"), "foreign"),
        (("connection_revision", "credential_connection_id"), "foreign"),
        (("selected", "provider_binding_digest"), "0" * 64),
        (("selected", "auth_profile"), "bearer"),
        (("selected", "credential_generation"), 1),
        (("selected", "connection_grant_id"), "grant"),
        (("selected", "connection_grant_revision"), 1),
        (("base", "desired_revision", "configuration_digest"), "0" * 64),
        (("base", "desired_revision", "generation"), 2),
        (("base", "release_manifest_digest"), "0" * 64),
        (("grant_sha256",), "0" * 64),
        (("target_scope_id",), "foreign"),
        (("reservation", "verification_id"), "foreign"),
        (("reservation", "grant_sha256"), "0" * 64),
        (("reservation", "reservation_id"), "foreign"),
        (("completion", "transcript_sha256"), "0" * 64),
        (("completion", "cleanup_status"), "reconciliation_required"),
        (("authority", "recovery_generation"), "different"),
        (("valid_until",), "2030-01-01T02:00:00Z"),
        (("completed_at",), "2030-01-01T01:00:00Z"),
        (("started_at",), "2029-01-01T00:00:00Z"),
        (("blocking_codes",), ["qualification_unavailable"]),
        (("qualification_id",), "pmq:" + "0" * 64),
    ],
)
def test_each_owned_reference_or_execution_join_is_required(path, value):
    record = qualification_record()
    target = record
    for component in path[:-1]:
        target = target[component]
    target[path[-1]] = value
    with pytest.raises(ValueError):
        decode_model_qualification(canonical_json(record))


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.0, 2**53, "1"])
def test_revision_identity_is_not_coerced(value):
    record = qualification_record()
    record["project_revision"]["revision"] = value
    # Encode with ordinary JSON to preserve an integral floating-point lexeme.
    with pytest.raises(ValueError):
        decode_model_qualification(json.dumps(record, ensure_ascii=False).encode())


@pytest.mark.parametrize(
    "field", ["publication_id", "publication_digest", "Gpub", "qualified", "secret"]
)
def test_no_future_publication_or_caller_authority_fields(field):
    record = qualification_record()
    record[field] = True
    with pytest.raises(ValueError):
        decode_model_qualification(canonical_json(record))


@pytest.mark.parametrize(
    "transform",
    [
        lambda raw: raw + b"\n",
        lambda raw: b" " + raw,
        lambda raw: raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1'),
        lambda raw: raw + b" " * (256 * 1024),
        lambda raw: bytearray(raw),
    ],
)
def test_raw_input_is_canonical_bounded_concrete_and_duplicate_free(transform):
    with pytest.raises(ValueError):
        decode_model_qualification(transform(canonical_json(qualification_record())))


def test_failed_history_is_decodable_without_becoming_success():
    record = qualification_record()
    record["status"] = record["completion"]["status"] = "failed"
    record["blocking_codes"] = ["qualification_response_invalid"]
    receipt = record["completion"]
    receipt["receipt_sha256"] = hashed({k: v for k, v in receipt.items() if k != "receipt_sha256"})
    record["qualification_id"] = "pmq:" + hashed(
        {
            "profile": PROFILE,
            "operation_id": "operation",
            "completion_receipt_sha256": receipt["receipt_sha256"],
        }
    )
    original = copy.deepcopy(record)
    assert decode_model_qualification(canonical_json(record)).record == original


@pytest.mark.parametrize(
    "path",
    [
        ("selected", "authentication_profile_id"),
        ("selected", "wire_contract_id"),
        ("project_revision", "configuration_id"),
        ("authority", "principal_id"),
        ("authority", "authentication_provider_id"),
        ("completion", "evidence_artifact_id"),
    ],
)
@pytest.mark.parametrize("value", [None, True, 1, "", "x" * 513])
def test_private_required_identity_fields_have_exact_scalar_types(path, value):
    record = qualification_record()
    record[path[0]][path[1]] = value
    with pytest.raises(ValueError):
        decode_model_qualification(canonical_json(record))


def test_fixed_execution_profile_ceiling_is_not_the_longer_q_consumption_window():
    record = qualification_record()
    project = record["project_revision"]
    project["settings"]["deadline_seconds"] = 60
    project["candidate_digest"] = candidate_digest(
        tenant=project["tenant_id"],
        project=project["application_project_id"],
        environment=project["environment_id"],
        settings=project["settings"],
        pins=project["source_pins"],
    )
    assert (
        decode_model_qualification(canonical_json(record)).record["valid_until"]
        == "2030-01-01T01:00:00Z"
    )
    project["settings"]["deadline_seconds"] = 61
    project["candidate_digest"] = candidate_digest(
        tenant=project["tenant_id"],
        project=project["application_project_id"],
        environment=project["environment_id"],
        settings=project["settings"],
        pins=project["source_pins"],
    )
    with pytest.raises(ValueError):
        decode_model_qualification(canonical_json(record))
