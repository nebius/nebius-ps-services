"""Private global ceiling claims, their joins, and original signed-byte custody."""

import copy
import dataclasses
import inspect
import json
import threading
import traceback

import pytest
from tests.fixtures.global_budget import global_budget_policy
from tests.unit.test_configuration_assembly import configuration, reference_candidate, sha
from tests.unit.test_configuration_assembly import inputs as inputs
from tests.unit.test_configuration_assembly import native_inputs as native_inputs
from tests.unit.test_configuration_budget_artifacts import HookBytes
from tests.unit.test_configuration_budget_artifacts import content as tenant_content
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_foundation_contract import DIMENSIONS, budget_policy

from ai_support import configuration_artifacts as facade
from ai_support import configuration_budget_artifacts as owner
from ai_support.contracts import ContractRegistry, canonical_json, strict_json

LIMIT = 1024 * 1024
MAX = 2**53 - 1


def content(policy=None, tenant=None):
    tenant = budget_policy() if tenant is None else tenant
    arguments = tenant_content(tenant)
    observed = owner._check_tenant_budget_policy(**arguments)
    raw = canonical_json(global_budget_policy(tenant) if policy is None else policy)
    arguments.pop("raw_tenant_budget_policy")
    arguments.update(
        raw_global_budget_policy=raw,
        tenant_budget_policy=observed,
        profile_bytes=canonical_json(
            {"spec": {"project_execution": {"global_budget_policy_digest": sha(raw)}}}
        ),
    )
    return arguments


def test_private_immutable_content_observation_has_no_runtime_authority():
    arguments = content()
    before = copy.deepcopy(arguments)
    result = owner._check_global_budget_policy(**arguments)
    assert result.policy_bytes == arguments["raw_global_budget_policy"]
    assert result.policy_sha256 == sha(result.policy_bytes)
    assert result.qualified_for_runtime is False
    assert "fixture-global-authority" not in repr(result)
    assert not hasattr(result, "artifact_id")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.policy_bytes = b"changed"
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert arguments == before


@pytest.mark.parametrize("value", [0, MAX])
def test_closed_dimensions_support_zero_and_safe_maximum(value):
    tenant = budget_policy()
    for row in tenant["dimensions"]:
        row["tenant_limit"] = value
        row["domain_allocations"] = {"application_db": value, "knowledge_db": 0, "memory_db": 0}
    policy = global_budget_policy(tenant)
    policy.update(revision=MAX, global_limits=dict.fromkeys(DIMENSIONS, value))
    assert (
        owner._check_global_budget_policy(**content(policy, tenant)).qualified_for_runtime is False
    )


@pytest.mark.parametrize("field", ["revision", *DIMENSIONS])
@pytest.mark.parametrize("value", [True, 1.0, -1, MAX + 1])
def test_reject_nonexact_or_unsafe_numbers(field, value):
    arguments = content()
    policy = strict_json(arguments["raw_global_budget_policy"])
    (policy if field == "revision" else policy["global_limits"])[field] = value
    arguments["raw_global_budget_policy"] = json.dumps(
        policy, sort_keys=True, separators=(",", ":")
    ).encode()
    with pytest.raises(ValueError, match="^configuration_global_budget_content$"):
        owner._check_global_budget_policy(**arguments)


@pytest.mark.parametrize(
    "case", ["missing_dimension", "extra_dimension", "extra_id", "zero_revision", "missing_id"]
)
def test_closed_shape(case):
    policy = global_budget_policy(budget_policy())
    if case == "missing_dimension":
        policy["global_limits"].pop(DIMENSIONS[0])
    elif case == "extra_dimension":
        policy["global_limits"]["extra"] = 0
    elif case == "extra_id":
        policy["policy_id"] = "private-sentinel"
    elif case == "zero_revision":
        policy["revision"] = 0
    else:
        policy.pop("authority_id")
    with pytest.raises(ValueError, match="^configuration_global_budget_content$") as error:
        owner._check_global_budget_policy(**content(policy))
    assert "private-sentinel" not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize("field", ["authority_id", "deployment_id", "window_id"])
@pytest.mark.parametrize("value", ["", "x" * 513, "bad\x00id"])
def test_identity_bounds(field, value):
    policy = global_budget_policy(budget_policy())
    policy[field] = value
    with pytest.raises(ValueError, match="^configuration_global_budget_content$"):
        owner._check_global_budget_policy(**content(policy))


@pytest.mark.parametrize(
    "case", ["whitespace", "duplicate", "array", "invalid_utf8", "surrogate", "deep"]
)
def test_strict_canonical_original_bytes(case):
    arguments = content()
    raw = arguments["raw_global_budget_policy"]
    if case == "whitespace":
        raw += b"\n"
    elif case == "duplicate":
        raw = raw.replace(b'"revision":1', b'"revision":1,"revision":1')
    else:
        raw = {
            "array": b"[]",
            "invalid_utf8": b"\xff",
            "surrogate": b'"\\ud800"',
            "deep": b"[" * 1100 + b"]" * 1100,
        }[case]
    arguments["raw_global_budget_policy"] = raw
    with pytest.raises(ValueError, match="^configuration_global_budget_content$"):
        owner._check_global_budget_policy(**arguments)


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HookBytes(b"{}")],
    ids=["empty", "oversize", "text", "mutable", "view", "subclass"],
)
def test_bounds_precede_copy_and_crypto(inputs, monkeypatch, value):
    monkeypatch.setattr(facade, "_snapshot_model_artifacts", lambda *_: pytest.fail("copied"))
    monkeypatch.setattr(facade, "_assemble_configuration", lambda **_: pytest.fail("crypto"))
    with pytest.raises(ValueError, match="^configuration_global_budget_bytes$"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            raw_global_budget_policy=value,
            **inputs,
            cancel_event=threading.Event(),
        )
    arguments = content()
    arguments["raw_global_budget_policy"] = value
    with pytest.raises(ValueError, match="^configuration_global_budget_bytes$"):
        owner._check_global_budget_policy(**arguments)


@pytest.mark.parametrize("case", ["deployment", "window", "digest", "tenant_limit"])
def test_private_policy_joins(case):
    policy = global_budget_policy(budget_policy())
    if case in {"deployment", "window"}:
        policy[case + "_id"] = "foreign"
    elif case == "tenant_limit":
        policy["global_limits"][DIMENSIONS[0]] = 0
    arguments = content(policy)
    if case == "digest":
        arguments["profile_bytes"] = canonical_json(
            {"spec": {"project_execution": {"global_budget_policy_digest": "b" * 64}}}
        )
    with pytest.raises(ValueError, match="^configuration_global_budget_" + case + "$"):
        owner._check_global_budget_policy(**arguments)


def test_uses_captured_schema_and_independent_revisions(monkeypatch):
    arguments = content()
    monkeypatch.setattr(ContractRegistry, "__init__", lambda *_: pytest.fail("fresh schema"))
    policy = strict_json(arguments["raw_global_budget_policy"])
    policy["revision"] = 9
    arguments = content(policy)
    assert owner._check_global_budget_policy(**arguments).qualified_for_runtime is False
    arguments["schema_snapshot"][0]["$defs"]["GlobalBudgetCapacityPolicy"]["properties"][
        "revision"
    ]["minimum"] = 10
    with pytest.raises(ValueError, match="^configuration_global_budget_content$"):
        owner._check_global_budget_policy(**arguments)


def test_required_input_without_authority_overrides(inputs):
    assert (
        inspect.signature(facade.verify_configuration_references)
        .parameters["raw_global_budget_policy"]
        .default
        is inspect.Parameter.empty
    )
    with pytest.raises(TypeError, match="raw_global_budget_policy"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )


def test_native_original_private_bytes_and_single_schema_forwarding(native_inputs, monkeypatch):
    reference_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    check = facade._check_global_budget_policy
    calls = []

    def observe(**kwargs):
        calls.append(kwargs)
        return check(**kwargs)

    monkeypatch.setattr(facade, "_check_global_budget_policy", observe)
    result = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert len(calls) == 1
    assert calls[0]["profile_bytes"] == result.assembly.profile_bytes
    assert calls[0]["raw_manifest"] == before["raw_manifest"]
    assert calls[0]["tenant_budget_policy"] is result.tenant_budget_policy
    assert sha(calls[0]["schema_snapshot"][2]) == result.assembly.schema_sha256
    assert result.global_budget_policy.policy_bytes == before["raw_global_budget_policy"]
    assert (
        result.global_budget_policy.qualified_for_runtime is result.qualified_for_runtime is False
    )
    assert all(
        row["digest"] != result.global_budget_policy.policy_sha256
        for row in strict_json(before["raw_manifest"])["artifacts"]
    )
    assert native_inputs == before


@pytest.mark.parametrize(
    "case,expected",
    [
        ("deployment", "deployment"),
        ("window", "window"),
        ("cap", "tenant_limit"),
        ("digest", "digest"),
        ("noncanonical", "content"),
    ],
)
def test_native_signed_invalid_global_policy(native_inputs, case, expected):
    reference_candidate(native_inputs)
    policy = strict_json(native_inputs["raw_global_budget_policy"])
    if case in {"deployment", "window"}:
        policy[case + "_id"] = "foreign"
    elif case == "cap":
        policy["global_limits"][DIMENSIONS[0]] = 0
    raw = canonical_json(policy) + (b"\n" if case == "noncanonical" else b"")
    native_inputs["raw_global_budget_policy"] = raw
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["project_execution"]["global_budget_policy_digest"] = (
        "b" * 64 if case == "digest" else sha(raw)
    )
    configuration(native_inputs, profile)
    with pytest.raises(ValueError, match="^configuration_global_budget_" + expected + "$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("family", ["policy:aep-policy", "schema:aep-schema"])
def test_native_exact_private_digest_exposure_is_refused(native_inputs, family):
    reference_candidate(native_inputs)
    profile = strict_json(native_inputs["raw_payload"])
    manifest = strict_json(native_inputs["raw_manifest"])
    row = copy.deepcopy(next(row for row in manifest["artifacts"] if row["catalog_id"] == family))
    row.update(
        artifact_id="published-global-private-content",
        version="0.0.97",
        digest=sha(native_inputs["raw_global_budget_policy"]),
    )
    for evidence in row["evidence"]:
        evidence["subject_digest"] = row["digest"]
    manifest["artifacts"].append(row)
    resign(native_inputs, profile, manifest)
    with pytest.raises(ValueError, match="^configuration_global_budget_public_artifact$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_native_wrong_trust_never_reaches_global_policy(native_inputs, monkeypatch, side):
    reference_candidate(native_inputs)
    native_inputs[side + "_trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    monkeypatch.setattr(
        facade, "_check_global_budget_policy", lambda **_: pytest.fail("before trust")
    )
    with pytest.raises(ValueError, match="^(configuration|release)_"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_native_private_global_update_does_not_change_public_release(native_inputs):
    reference_candidate(native_inputs)
    before = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    public = {
        key: copy.deepcopy(value)
        for key, value in native_inputs.items()
        if key.startswith("release_") or key == "raw_manifest"
    }
    policy = strict_json(native_inputs["raw_global_budget_policy"])
    policy["revision"] += 1
    policy["global_limits"][DIMENSIONS[0]] += 1
    native_inputs["raw_global_budget_policy"] = canonical_json(policy)
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["project_execution"]["global_budget_policy_digest"] = sha(
        native_inputs["raw_global_budget_policy"]
    )
    configuration(native_inputs, profile)
    after = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert after.global_budget_policy.policy_sha256 != before.global_budget_policy.policy_sha256
    assert after.tenant_budget_policy == before.tenant_budget_policy
    assert after.assembly.release == before.assembly.release
    assert public == {key: native_inputs[key] for key in public}
    assert after.qualified_for_runtime is False
