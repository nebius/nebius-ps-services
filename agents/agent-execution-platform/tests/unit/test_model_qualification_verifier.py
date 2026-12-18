"""Synthetic predicates only; genuine live C10/target authority is not faked."""

import copy
import hashlib
import importlib.util
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations import qualification_probe as owner
from ai_support.model_configurations import qualification_store as store
from ai_support.model_configurations.policy import candidate_digest, source_pins


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Lifecycle:
    target_pid: int = 101
    target_pgid: int = 101
    executor_pid: int = 102
    executor_pgid: int = 102
    target_quiescent: bool = True
    executor_quiescent: bool = True
    listener_closed: bool = True
    observation_eof: bool = True


def inputs():
    definitions = ContractRegistry().schema["$defs"]

    def constants(name):
        return {
            key: copy.deepcopy(value["const"])
            for key, value in definitions[name]["properties"].items()
            if "const" in value
        }

    sdk = constants("SDKRuntimePolicy")
    sdk.update(max_turns=1, dependency_closure_sha256="a" * 64, capability_closure_sha256="b" * 64)
    policy = constants("ModelExecutionPolicy")
    policy.update(
        policy_id="policy",
        runtime_digest="c" * 64,
        client_tool_manifest_artifact_id="tools",
        client_tool_manifest_sha256=sha(b"[]"),
        sdk_policy=sdk,
    )
    schema = {"type": "object"}
    artifacts = {
        "request": canonical_json(schema),
        "event": canonical_json(schema),
        "policy": canonical_json(policy),
        "tools": b"[]",
    }
    wire = {
        "wire_contract_id": "wire",
        "protocol": "responses",
        "provider_revision": "revision",
        "schema_dialect": "json-schema-2020-12",
        "runtime_digest": "c" * 64,
        "supports_stable_request_id": False,
        "supports_remote_cancel": False,
        "evidence_record_id": "fixture",
        "max_request_bytes": 65536,
        "max_response_events": 2,
        "max_response_bytes": 1048576,
        "max_event_bytes": 65536,
        "max_argument_bytes": 65536,
        "max_json_depth": 32,
    }
    for role, identity in (
        ("request_schema", "request"),
        ("event_schema", "event"),
        ("execution_policy", "policy"),
    ):
        wire[role + "_artifact_id"], wire[role + "_sha256"] = identity, sha(artifacts[identity])
    settings = {
        "model_profile_id": "model",
        "provider_profile_id": "provider",
        "provider_revision": "revision",
        "connection_id": "connection",
        "connection_grant_id": None,
        "purpose": "general",
        "max_output_tokens": 10,
        "max_cost_microunits": 0,
        "deadline_seconds": 30,
        "cache_policy": None,
    }
    model = {
        "profile_id": "model",
        "binding_id": "target",
        "wire_contract_id": "wire",
        "model_id": "synthetic",
        "provider_revision": "revision",
        "protocol": "responses",
        "max_output_tokens": 10,
        "max_cost_microunits": 0,
        "deadline_seconds": 30,
    }
    service = {
        "binding_id": "target",
        "kind": "model",
        "endpoint": "https://127.0.0.1:12991/v1/responses",
        "secret_refs": [],
    }
    auth = {
        "profile_id": "anonymous",
        "auth_profile": "none",
        "credential_scheme": "none",
        "target": {"kind": "model_provider", "definition_id": "distinct-explicit-target"},
        "allowed_destination_binding_ids": ["target"],
    }
    usage = {
        "availability": "complete",
        "total_input_tokens": 2,
        "uncached_input_tokens": 2,
        "cache_read_input_tokens": 0,
        "cache_write_input_tokens": 0,
        "cache_write_breakdown": [],
        "output_tokens": 3,
        "billing_basis": "token",
        "pricing_revision": "synthetic-zero-cost-v1",
        "provider_receipt_ref": "synthetic-receipt",
        "billed_cost_microunits": 0,
    }
    request = canonical_json(
        {
            "model": "synthetic",
            "stream": True,
            "input": "Public synthetic input.",
            "tools": [],
            "store": False,
            "background": False,
            "truncation": "disabled",
            "max_output_tokens": 10,
        }
    )
    response = b"".join(
        b"event: "
        + kind.encode()
        + b"\ndata: "
        + canonical_json(
            {
                "type": kind,
                "response": {
                    "id": "response",
                    "model": "synthetic",
                    "status": "completed" if kind.endswith("completed") else "in_progress",
                    "output": [],
                    "error": None,
                    "usage": usage,
                },
            }
        )
        + b"\n\n"
        for kind in ("response.created", "response.completed")
    )
    manifest = {
        "schema_version": 1,
        "fixture_manifest_id": "fixture",
        "profile": owner.PROFILE,
        "model_profile_id": "model",
        "target_scope_id": "target-scope",
        "target_binding_id": "target",
        "tenant_id": "tenant",
        "application_project_id": "project",
        "endpoint": service["endpoint"],
        "ca_sha256": "d" * 64,
        "request_sha256": sha(request),
        "expectation_sha256": "e" * 64,
        "implementation_sha256": "f" * 64,
        "executor_sha256": "a" * 64,
        "provider_profile_id": "provider",
        "authentication_profile_id": "anonymous",
        "authentication_profile_sha256": sha(canonical_json(auth)),
        "authentication_target": auth["target"],
        "wire_contract_sha256": sha(canonical_json(wire)),
        "response_sha256": sha(response),
    }
    attempt = {
        "attempt_id": "attempt",
        "operation_id": "operation",
        "verification_id": "verification",
        "reservation_id": "reservation",
        "request_id": "request",
        "fixture_manifest_id": "fixture",
        "target_binding_id": "target",
        "request_sha256": sha(request),
    }
    now = datetime.now(UTC)
    deadline = (now + timedelta(minutes=2)).isoformat()
    grant = {
        "verification_id": "verification",
        "deployment_id": "deployment",
        "environment_id": "environment",
        "release_manifest_digest": "f" * 64,
        "configuration_digest": "e" * 64,
        "desired_generation": 1,
        "deployment_lock_id": "lock",
        "recovery_generation": "generation",
        "fixture_manifest_id": "fixture",
        "allowed_tenant_ids": ["tenant"],
        "allowed_target_scope_ids": ["target-scope"],
        "authority_scope": "staged_verification",
        "ordinary_intake": False,
        "expires_at": deadline,
        "budget": {
            "reservation_id": "reservation",
            "root_ledger_id": "ledger",
            "max_tokens": 100,
            "max_tool_calls": 1,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": deadline,
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 100,
        },
    }
    transcript = {
        "schema_version": 1,
        **{
            key: attempt[key]
            for key in (
                "operation_id",
                "verification_id",
                "reservation_id",
                "request_id",
                "fixture_manifest_id",
                "target_binding_id",
            )
        },
        "executor_implementation_sha256": "a" * 64,
        "method": "POST",
        "request_sha256": sha(request),
        "response_sha256": sha(response),
        "attempted_sends": 1,
        "outcome": "completed",
        "http_status": 200,
        "request_bytes": len(request),
        "response_bytes": len(response),
        "started_at": (now - timedelta(seconds=2)).isoformat(),
        "finished_at": (now - timedelta(seconds=1)).isoformat(),
        "usage": None,
        "failure_code": None,
    }
    target = {
        "schema_version": 1,
        **{key: attempt[key] for key in attempt if key != "request_sha256"},
        "implementation_sha256": "f" * 64,
        "requests": [
            {
                "method": "POST",
                "path": "/v1/responses",
                "request_sha256": sha(request),
                "request_bytes": len(request),
                "response_sha256": sha(response),
                "response_bytes": len(response),
                "http_status": 200,
            }
        ],
        "emitted_usage": usage,
    }
    imported = SimpleNamespace(
        profile_bytes=canonical_json({"spec": {"model_profiles": [model], "services": [service]}}),
        registry_bytes=canonical_json(
            {"model_wire_contracts": [wire], "authentication_profiles": [auth]}
        ),
        artifact_bytes_by_id=tuple(artifacts.items()),
        runtime_lock_sha256="a" * 64,
        reference={
            "desired_revision": {"configuration_digest": "e" * 64, "generation": 1},
            "release_manifest_digest": "f" * 64,
        },
    )
    plan = SimpleNamespace(
        imported=imported,
        selected_settings_bytes=canonical_json(settings),
        fixture_manifest_bytes=canonical_json(manifest),
        request_bytes=request,
    )
    raw = SimpleNamespace(
        request_bytes=request,
        response_bytes=response,
        executor_transcript_bytes=canonical_json(transcript),
        target_observation_bytes=canonical_json(target),
    )
    reservation = {"reservation_id": "reservation", "grant_sha256": sha(canonical_json(grant))}
    return dict(
        plan=plan,
        attempt=attempt,
        raw=raw,
        lifecycle=Lifecycle(),
        target_bytes=((request, response),),
        accounting={
            "grant": grant,
            "reservation": reservation,
            "state": "claimed",
            "reservation_revision": 3,
            "settled_cost_microunits": None,
        },
    )


def test_independent_predicate_joins_distinct_explicit_auth_ids_actual_bytes_and_usage():
    values = inputs()
    report = strict_json(owner._verify_observations(**values))
    assert report["status"] == "succeeded" and report["observed_request_count"] == 1
    assert report["observed_effect_count"] == 0 and report["usage"]["billed_cost_microunits"] == 0
    assert values["accounting"]["settled_cost_microunits"] is None


@pytest.mark.parametrize("change", ["depth", "request-hash", "model", "tokens", "persistence"])
def test_listener_free_plan_refuses_invalid_request_before_dispatch(change):
    plan = inputs()["plan"]
    assert owner.validate_probe_plan(plan)["settings"]["max_output_tokens"] == 10
    request = strict_json(plan.request_bytes)
    if change == "request-hash":
        plan.request_bytes += b" "
    elif change == "depth":
        request["input"] = [
            {"role": "user", "content": [{"type": "input_text", "text": "Synthetic."}]}
        ]
        plan.request_bytes = canonical_json(request)
        registry = strict_json(plan.imported.registry_bytes)
        registry["model_wire_contracts"][0]["max_json_depth"] = 2
        manifest = strict_json(plan.fixture_manifest_bytes)
        manifest["request_sha256"] = sha(plan.request_bytes)
        manifest["wire_contract_sha256"] = sha(canonical_json(registry["model_wire_contracts"][0]))
        plan.imported.registry_bytes = canonical_json(registry)
        plan.fixture_manifest_bytes = canonical_json(manifest)
    else:
        if change == "model":
            request["model"] = "foreign"
        elif change == "tokens":
            request["max_output_tokens"] = 9
        else:
            request["store"] = True
        plan.request_bytes = canonical_json(request)
        manifest = strict_json(plan.fixture_manifest_bytes)
        manifest["request_sha256"] = sha(plan.request_bytes)
        plan.fixture_manifest_bytes = canonical_json(manifest)
    with pytest.raises(ValueError):
        owner.validate_probe_plan(plan)


@pytest.mark.parametrize(
    "change",
    [
        "request-bytes",
        "response-bytes",
        "target-bytes",
        "extra-request",
        "target-id",
        "target-implementation",
        "executor-implementation",
        "unknown",
        "second-send",
        "bool-send",
        "usage",
        "cleanup",
        "reservation",
        "settled",
        "grant",
        "expiry",
        "elapsed",
        "emitted-usage",
    ],
)
def test_independent_predicate_refuses_changed_effects_or_owner_facts(change):
    value = inputs()
    raw = value["raw"]
    transcript, target = (
        strict_json(raw.executor_transcript_bytes),
        strict_json(raw.target_observation_bytes),
    )
    if change == "request-bytes":
        raw.request_bytes += b" "
    elif change == "response-bytes":
        raw.response_bytes += b" "
    elif change == "target-bytes":
        value["target_bytes"] = ((b"foreign", raw.response_bytes),)
    elif change == "extra-request":
        target["requests"].append(copy.deepcopy(target["requests"][0]))
    elif change == "target-id":
        target["attempt_id"] = "foreign"
    elif change == "target-implementation":
        target["implementation_sha256"] = "0" * 64
    elif change == "executor-implementation":
        transcript["executor_implementation_sha256"] = "0" * 64
    elif change == "unknown":
        transcript["outcome"] = "unknown"
    elif change == "second-send":
        transcript["attempted_sends"] = 2
    elif change == "bool-send":
        transcript["attempted_sends"] = True
    elif change == "usage":
        transcript["usage"] = {"invented": 0}
    elif change == "cleanup":
        value["lifecycle"] = Lifecycle(target_quiescent=False)
    elif change == "reservation":
        value["accounting"]["reservation"]["reservation_id"] = "foreign"
    elif change == "settled":
        value["accounting"]["settled_cost_microunits"] = 0
    elif change == "grant":
        value["accounting"]["grant"]["allowed_target_scope_ids"] = ["foreign"]
    elif change == "expiry":
        transcript["finished_at"] = "2099-01-01T00:00:00Z"
    elif change == "elapsed":
        transcript["started_at"] = "2000-01-01T00:00:00Z"
    elif change == "emitted-usage":
        target["emitted_usage"]["output_tokens"] = 4
    raw.executor_transcript_bytes, raw.target_observation_bytes = (
        canonical_json(transcript),
        canonical_json(target),
    )
    with pytest.raises(ValueError):
        owner._verify_observations(**value)


@pytest.mark.parametrize(
    "change",
    ["auth-target", "auth-digest", "provider", "endpoint", "runtime-lock", "artifact", "wire"],
)
def test_original_plan_selection_refuses_changed_explicit_association_and_signed_bytes(change):
    plan = inputs()["plan"]
    manifest = strict_json(plan.fixture_manifest_bytes)
    if change == "auth-target":
        manifest["authentication_target"]["definition_id"] = "provider"
    elif change == "auth-digest":
        manifest["authentication_profile_sha256"] = "0" * 64
    elif change == "provider":
        manifest["provider_profile_id"] = "foreign"
    elif change == "endpoint":
        manifest["endpoint"] = "https://127.0.0.1:12992/v1/responses"
    elif change == "runtime-lock":
        plan.imported.runtime_lock_sha256 = "0" * 64
    elif change == "artifact":
        plan.imported.artifact_bytes_by_id = (("request", b"{}"),)
    elif change == "wire":
        manifest["wire_contract_sha256"] = "0" * 64
    plan.fixture_manifest_bytes = canonical_json(manifest)
    with pytest.raises(ValueError):
        owner.selected_probe_inputs(plan)


def test_a_fabricated_owner_cannot_enter_actual_verifier():
    with pytest.raises(ValueError):
        owner.verify_model_probe(
            object(),
            deployment_id="deployment",
            environment_id="environment",
            verification_id="verification",
            reservation_id="reservation",
            operation_id="operation",
        )


def completed_record_inputs():
    """Synthetic complete joins for the pure constructor; no protected-owner proof."""
    value = inputs()
    plan = value["plan"]
    raw = value["raw"]
    report_bytes = owner._verify_observations(**value)
    report = strict_json(report_bytes)
    spec = importlib.util.spec_from_file_location(
        "q_record_fixture", Path(__file__).with_name("test_model_qualification.py")
    )
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    original = fixture.qualification_record()
    grant = value["accounting"]["grant"]
    base = copy.deepcopy(original["base"])
    base["desired_revision"].update(
        configuration_digest=grant["configuration_digest"], generation=grant["desired_generation"]
    )
    base["profile_sha256"] = sha(plan.imported.profile_bytes)
    base["release_manifest_digest"] = grant["release_manifest_digest"]
    plan.imported.reference = base
    settings = strict_json(plan.selected_settings_bytes)
    approval = {
        "deployment_profile_sha256": base["profile_sha256"],
        "approvals": [
            {
                "tenant_id": "tenant",
                "application_project_id": "project",
                "environment_id": "environment",
                "provider_profile_id": settings["provider_profile_id"],
                "model_profile_id": settings["model_profile_id"],
                "purpose": settings["purpose"],
            }
        ],
    }
    connection = copy.deepcopy(original["connection_revision"])
    selected = owner.selected_probe_inputs(plan)
    pins = source_pins(
        {
            "approval_policy_sha256": sha(canonical_json(approval)),
            "deployment_profile_sha256": base["profile_sha256"],
        },
        tenant="tenant",
        project="project",
        environment="environment",
        settings=settings,
        connection=(1, connection["settings"], connection["credential_connection_id"]),
        binding_digest=selected["selected"]["provider_binding_digest"],
    )
    project = {
        **original["project_revision"],
        "settings": settings,
        "source_pins": pins,
        "candidate_digest": candidate_digest(
            tenant="tenant",
            project="project",
            environment="environment",
            settings=settings,
            pins=pins,
        ),
    }
    authority = {**original["authority"], "recovery_generation": grant["recovery_generation"]}
    started = datetime.fromisoformat(strict_json(raw.executor_transcript_bytes)["started_at"])
    context = {
        "project_revision": project,
        "connection_revision": connection,
        "authority": authority,
        "approval_document": approval,
        "admitted_at": (started - timedelta(seconds=1)).isoformat(),
    }
    reservation = {
        "deployment_id": "deployment",
        "environment_id": "environment",
        "verification_id": "verification",
        "grant_sha256": sha(canonical_json(grant)),
        "reservation_id": "reservation",
        "reservation_revision": 1,
        "request_sha256": sha(raw.request_bytes),
    }
    completion = {
        "verification_id": "verification",
        "grant_sha256": reservation["grant_sha256"],
        "reservation_id": "reservation",
        "terminal_revision": 3,
        "evidence_artifact_id": "evidence",
        "evidence_sha256": sha(report_bytes),
        "transcript_sha256": sha(raw.executor_transcript_bytes),
        "status": "succeeded",
        "cleanup_status": "quiescent",
        "completed_at": report["observed_at"],
    }
    completion["receipt_sha256"] = sha(canonical_json(completion))
    completed = SimpleNamespace(
        report_bytes=report_bytes,
        grant=SimpleNamespace(record=grant, digest=sha(canonical_json(grant))),
        reservation=reservation,
        completion=completion,
    )
    observations = canonical_json(
        {
            "target": strict_json(raw.target_observation_bytes),
            "lifecycle": asdict(value["lifecycle"]),
        }
    )
    return dict(
        operation={"record": {"operation_id": "operation"}, "context": context},
        plan=plan,
        completed=completed,
        raw=raw,
        observations=observations,
    )


def test_completed_report_produces_q_without_future_publication_or_report_self_cycle():
    inputs = completed_record_inputs()
    q = store._qualification_record(**inputs)
    assert q.record["completion"]["evidence_sha256"] == sha(inputs["completed"].report_bytes)
    assert q.record["completion"]["evidence_sha256"] != q.digest
    assert q.record["valid_until"] == inputs["completed"].grant.record["budget"]["deadline"]
    assert "publication_id" not in q.record and "qualified_for_runtime" not in q.record


@pytest.mark.parametrize("change", ["approval", "settings", "report", "observations", "receipt"])
def test_completed_q_constructor_rejects_each_changed_retained_join(change):
    inputs = completed_record_inputs()
    if change == "approval":
        inputs["operation"]["context"]["approval_document"]["approvals"].clear()
    elif change == "settings":
        inputs["plan"].selected_settings_bytes += b" "
    elif change == "report":
        inputs["completed"].report_bytes += b" "
    elif change == "observations":
        inputs["observations"] += b" "
    else:
        inputs["completed"].completion["receipt_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        store._qualification_record(**inputs)
