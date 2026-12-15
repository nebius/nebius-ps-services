"""Selected budget bytes: pure semantics and original-byte authenticated facade."""

import copy
import dataclasses
import inspect
import json
import threading
import traceback

import pytest
from tests.unit.test_configuration_assembly import (
    configuration,
    reference_candidate,
    runtime_resource,
    sha,
)
from tests.unit.test_configuration_assembly import inputs as inputs
from tests.unit.test_configuration_assembly import native_inputs as native_inputs
from tests.unit.test_configuration_permission_assembly import resign
from tests.unit.test_configuration_project_partitions import partition
from tests.unit.test_foundation_contract import budget_policy

from ai_support import configuration_artifacts as facade
from ai_support import configuration_budget_artifacts as owner
from ai_support.configuration import compile_tenant_budget
from ai_support.contracts import DATA, ContractRegistry, canonical_json, strict_json

LIMIT = 1024 * 1024
MAX = 2**53 - 1


def content(policy=None):
    policy = budget_policy() if policy is None else policy
    raw = canonical_json(policy)
    schema = (DATA / "schemas/domain.schema.json").read_bytes()
    return {
        "profile_bytes": canonical_json(
            {"spec": {"project_execution": {"tenant_budget_policy_digest": sha(raw)}}}
        ),
        "raw_manifest": canonical_json(
            {"artifacts": [{"artifact_id": "generic-policy", "digest": "a" * 64}]}
        ),
        "raw_tenant_budget_policy": raw,
        "schema_snapshot": (strict_json(schema, max_bytes=2 * LIMIT), {}, schema),
        "expected_deployment_id": policy["deployment_id"],
    }


def test_pure_exact_content_immutable_unqualified_observations():
    arguments = content()
    before = copy.deepcopy(arguments)
    result = owner._check_tenant_budget_policy(**arguments)
    assert not hasattr(result, "artifact_id")
    assert result.policy_bytes == arguments["raw_tenant_budget_policy"]
    assert result.policy_sha256 == sha(result.policy_bytes)
    assert result.qualified_for_runtime is False
    assert "fixture-tenant" not in repr(result)
    assert not hasattr(result, "dependency_closure_verified")
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.policy_bytes = b"changed"
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    assert arguments == before


def test_private_budget_needs_no_public_release_carrier():
    arguments = content()
    manifest = strict_json(arguments["raw_manifest"])
    manifest["artifacts"] = manifest["artifacts"][:1]
    arguments["raw_manifest"] = canonical_json(manifest)
    result = owner._check_tenant_budget_policy(**arguments)
    assert result.policy_bytes == arguments["raw_tenant_budget_policy"]
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize("value", [0, MAX])
def test_zero_and_maximum_valid_limits(value):
    policy = budget_policy()
    policy["revision"] = MAX
    for row in policy["dimensions"]:
        row["tenant_limit"] = value
        row["domain_allocations"] = {"application_db": value, "knowledge_db": 0, "memory_db": 0}
    assert compile_tenant_budget(policy)["revision"] == MAX
    assert owner._check_tenant_budget_policy(**content(policy)).policy_sha256 == sha(
        canonical_json(policy)
    )


@pytest.mark.parametrize(
    "field", ["revision", "tenant_limit", "application_db", "knowledge_db", "memory_db"]
)
@pytest.mark.parametrize("value", [True, False, 1.0, -1, MAX + 1, float("inf"), float("nan"), "1"])
def test_direct_compiler_and_content_reject_nonexact_or_unsafe_integers(field, value):
    policy = budget_policy()
    if field == "revision":
        policy[field] = value
    elif field == "tenant_limit":
        policy["dimensions"][0][field] = value
    else:
        policy["dimensions"][0]["domain_allocations"][field] = value
    with pytest.raises(ValueError):
        compile_tenant_budget(policy)
    arguments = content()
    arguments["raw_tenant_budget_policy"] = json.dumps(policy).encode()
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$"):
        owner._check_tenant_budget_policy(**arguments)


@pytest.mark.parametrize(
    "case",
    [
        "zero_revision",
        "missing_dimension",
        "duplicate_dimension",
        "overallocated",
        "execution_in_knowledge",
        "execution_in_memory",
        "extra_field",
        "missing_field",
        "extra_domain",
    ],
)
def test_shared_semantics_and_closed_shape(case):
    policy = budget_policy()
    if case == "zero_revision":
        policy["revision"] = 0
    elif case == "missing_dimension":
        policy["dimensions"].pop()
    elif case == "duplicate_dimension":
        policy["dimensions"][-1] = copy.deepcopy(policy["dimensions"][0])
    elif case == "overallocated":
        policy["dimensions"][0]["domain_allocations"]["application_db"] += 1
    elif case.startswith("execution_in_"):
        domain = case.removeprefix("execution_in_") + "_db"
        policy["dimensions"][-1]["domain_allocations"]["application_db"] -= 1
        policy["dimensions"][-1]["domain_allocations"][domain] = 1
    elif case == "extra_field":
        policy["extra"] = "private-sentinel"
    elif case == "missing_field":
        del policy["window_id"]
    else:
        policy["dimensions"][0]["domain_allocations"]["extra"] = 0
    with pytest.raises(ValueError):
        compile_tenant_budget(policy)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$") as error:
        owner._check_tenant_budget_policy(**content(policy))
    assert "private-sentinel" not in "".join(traceback.format_exception(error.value))


@pytest.mark.parametrize(
    "case",
    [
        "whitespace",
        "duplicate_key",
        "unicode_escape",
        "invalid_utf8",
        "surrogate",
        "array",
        "malformed",
        "deep",
    ],
)
def test_strict_original_canonical_bytes(case):
    arguments = content()
    raw = arguments["raw_tenant_budget_policy"]
    if case == "whitespace":
        raw += b"\n"
    elif case == "duplicate_key":
        raw = raw.replace(b'"revision":1', b'"revision":1,"revision":1')
    elif case == "unicode_escape":
        raw = raw.replace(b"fixture-tenant", b"fixture-\\u0074enant")
    else:
        raw = {
            "invalid_utf8": b"\xff",
            "surrogate": b'"\\ud800"',
            "array": b"[]",
            "malformed": b'{"private-sentinel":',
            "deep": b"[" * 1100 + b"]" * 1100,
        }[case]
    arguments["raw_tenant_budget_policy"] = raw
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$") as error:
        owner._check_tenant_budget_policy(**arguments)
    assert "private-sentinel" not in "".join(traceback.format_exception(error.value))


class HookBytes(bytes):
    def __len__(self):
        pytest.fail("byte subclass hook reached")


@pytest.mark.parametrize(
    "value",
    [b"", b"x" * (LIMIT + 1), "{}", bytearray(b"{}"), memoryview(b"{}"), HookBytes(b"{}")],
    ids=["empty", "oversize", "text", "mutable", "view", "subclass"],
)
def test_content_bounds_precede_copy_capture_and_crypto(inputs, monkeypatch, value):
    monkeypatch.setattr(facade, "_snapshot_model_artifacts", lambda *_: pytest.fail("copied"))
    monkeypatch.setattr(facade, "_assemble_configuration", lambda **_: pytest.fail("crypto"))
    with pytest.raises(ValueError, match="^configuration_tenant_budget_bytes$"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            raw_tenant_budget_policy=value,
            raw_global_budget_policy=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )
    arguments = content()
    arguments["raw_tenant_budget_policy"] = value
    with pytest.raises(ValueError, match="^configuration_tenant_budget_bytes$"):
        owner._check_tenant_budget_policy(**arguments)


def test_exact_byte_limit_reaches_content_validation(monkeypatch):
    arguments = content()
    arguments["raw_tenant_budget_policy"] = b"x" * LIMIT
    seen = []
    original = owner.strict_json

    def parse(raw):
        seen.append(len(raw))
        return original(raw)

    monkeypatch.setattr(owner, "strict_json", parse)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$"):
        owner._check_tenant_budget_policy(**arguments)
    assert seen[-1] == LIMIT


@pytest.mark.parametrize("family", ["policy:aep-policy", "schema:aep-schema", "image:aep-api"])
def test_private_digest_is_refused_in_every_public_family(family):
    arguments = content()
    manifest = strict_json(arguments["raw_manifest"])
    manifest["artifacts"].append(
        {
            "artifact_id": "published-private-content",
            "catalog_id": family,
            "digest": sha(arguments["raw_tenant_budget_policy"]),
        }
    )
    arguments["raw_manifest"] = canonical_json(manifest)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_public_artifact$"):
        owner._check_tenant_budget_policy(**arguments)


@pytest.mark.parametrize("case", ["deployment", "digest"])
def test_scope_and_selected_digest(case):
    arguments = content()
    if case == "deployment":
        arguments["expected_deployment_id"] = "independently-expected-other"
    else:
        arguments["profile_bytes"] = canonical_json(
            {"spec": {"project_execution": {"tenant_budget_policy_digest": "b" * 64}}}
        )
    with pytest.raises(ValueError, match="^configuration_tenant_budget_" + case + "$"):
        owner._check_tenant_budget_policy(**arguments)


def test_captured_schema_without_fresh_registry(monkeypatch):
    arguments = content()

    def forbidden(*_args, **_kwargs):
        pytest.fail("fresh schema entry point reached")

    monkeypatch.setattr(ContractRegistry, "__init__", forbidden)
    assert owner._check_tenant_budget_policy(**arguments).qualified_for_runtime is False
    arguments["schema_snapshot"][0]["$defs"]["TenantBudgetPolicy"]["properties"]["revision"][
        "minimum"
    ] = 2
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$"):
        owner._check_tenant_budget_policy(**arguments)


def test_required_raw_input_no_public_authority_overrides(inputs):
    assert (
        inspect.signature(facade.verify_configuration_references)
        .parameters["raw_tenant_budget_policy"]
        .default
        is inspect.Parameter.empty
    )
    with pytest.raises(TypeError, match="raw_tenant_budget_policy"):
        facade.verify_configuration_references(
            raw_registry=b"{}",
            artifact_bytes_by_id={},
            workload_identity_artifact_bytes_by_id={},
            raw_permission_catalog=b"{}",
            **inputs,
            cancel_event=threading.Event(),
        )
    for field in (
        "tenant_budget_policy",
        "schema_snapshot",
        "budget_artifact_id",
        "verified_budget",
        "expected_tenant_id",
    ):
        with pytest.raises(TypeError, match="unexpected keyword"):
            facade.verify_configuration_references(
                raw_registry=b"{}",
                artifact_bytes_by_id={},
                workload_identity_artifact_bytes_by_id={},
                raw_permission_catalog=b"{}",
                raw_tenant_budget_policy=b"{}",
                raw_global_budget_policy=b"{}",
                **inputs,
                **{field: object()},
                cancel_event=threading.Event(),
            )


def test_native_original_bytes_and_private_scope_forwarding(native_inputs, monkeypatch):
    reference_candidate(native_inputs)
    before = copy.deepcopy(native_inputs)
    original = facade._check_tenant_budget_policy
    calls = []

    def check(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(facade, "_check_tenant_budget_policy", check)
    result = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert len(calls) == 1
    assert calls[0]["expected_deployment_id"] == result.assembly.configuration.deployment_id
    assert calls[0]["profile_bytes"] == result.assembly.profile_bytes
    assert calls[0]["raw_manifest"] == before["raw_manifest"]
    assert "registry_artifact_id" not in calls[0]
    assert sha(calls[0]["schema_snapshot"][2]) == result.assembly.schema_sha256
    observation = result.tenant_budget_policy
    assert not hasattr(observation, "artifact_id")
    assert all(
        row["digest"] != observation.policy_sha256
        for row in strict_json(before["raw_manifest"])["artifacts"]
    )
    assert observation.policy_bytes == before["raw_tenant_budget_policy"]
    assert observation.policy_sha256 == sha(observation.policy_bytes)
    assert (
        result.assembly.configuration.public_key_spki_sha256
        != result.assembly.release.manifest.public_key_spki_sha256
    )
    assert result.qualified_for_runtime is observation.qualified_for_runtime is False
    assert native_inputs == before


@pytest.mark.parametrize(
    "case,expected",
    [
        ("overallocated", "content"),
        ("deployment", "deployment"),
        ("profile_digest", "digest"),
        ("noncanonical", "content"),
        ("float_revision", "content"),
    ],
)
def test_native_resigned_invalid_budget(native_inputs, monkeypatch, case, expected):
    reference_candidate(native_inputs)
    profile = strict_json(native_inputs["raw_payload"])
    manifest = strict_json(native_inputs["raw_manifest"])
    policy = strict_json(native_inputs["raw_tenant_budget_policy"])
    if case == "overallocated":
        policy["dimensions"][0]["domain_allocations"]["application_db"] += 1
    elif case == "deployment":
        policy["deployment_id"] = "foreign-deployment"
    raw = canonical_json(policy)
    if case == "noncanonical":
        raw += b"\n"
    elif case == "float_revision":
        raw = raw.replace(b'"revision":1', b'"revision":1.0')
    native_inputs["raw_tenant_budget_policy"] = raw
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = sha(raw)
    if case == "profile_digest":
        profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = "b" * 64
    configuration(native_inputs, profile)
    assert strict_json(native_inputs["raw_manifest"]) == manifest
    original = facade._protected_key.verify_blob
    verified = []

    def verify(**kwargs):
        result = original(**kwargs)
        verified.append(sha(kwargs["raw_blob"]))
        return result

    monkeypatch.setattr(facade._protected_key, "verify_blob", verify)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_" + expected + "$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert verified == [sha(native_inputs["raw_revision"]), sha(native_inputs["raw_manifest"])]


def test_native_private_update_keeps_public_release_identical(native_inputs):
    reference_candidate(native_inputs)
    policy = strict_json(native_inputs["raw_tenant_budget_policy"])
    policy["project_partitions"] = [partition(amount=1)]
    native_inputs["raw_tenant_budget_policy"] = canonical_json(policy)
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = sha(
        canonical_json(policy)
    )
    configuration(native_inputs, profile)
    release_before = {
        key: copy.deepcopy(value)
        for key, value in native_inputs.items()
        if key.startswith("release_") or key == "raw_manifest"
    }
    before = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    policy = strict_json(native_inputs["raw_tenant_budget_policy"])
    policy["revision"] += 1
    policy["project_partitions"][0]["limits"]["model_calls"] += 1
    raw = canonical_json(policy)
    native_inputs["raw_tenant_budget_policy"] = raw
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = sha(raw)
    configuration(native_inputs, profile)
    after = facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert after.tenant_budget_policy.policy_bytes == raw
    assert after.tenant_budget_policy.policy_sha256 != before.tenant_budget_policy.policy_sha256
    assert after.qualified_for_runtime is False
    assert release_before == {key: native_inputs[key] for key in release_before}
    assert before.assembly.release == after.assembly.release


@pytest.mark.parametrize("family", ["policy:aep-policy", "schema:aep-schema"])
def test_native_private_digest_in_public_release_refused(native_inputs, family):
    reference_candidate(native_inputs)
    profile = strict_json(native_inputs["raw_payload"])
    manifest = strict_json(native_inputs["raw_manifest"])
    row = copy.deepcopy(next(row for row in manifest["artifacts"] if row["catalog_id"] == family))
    row.update(
        artifact_id="published-private-content",
        version="0.0.97",
        digest=sha(native_inputs["raw_tenant_budget_policy"]),
    )
    for evidence in row["evidence"]:
        evidence["subject_digest"] = row["digest"]
    manifest["artifacts"].append(row)
    resign(native_inputs, profile, manifest)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_public_artifact$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


@pytest.mark.parametrize("side", ["configuration", "release"])
def test_native_wrong_trust_never_reaches_budget(native_inputs, monkeypatch, side):
    reference_candidate(native_inputs)
    native_inputs[side + "_trust_policy"]["trusted_keys"][0]["public_key_digest"] = "0" * 64
    monkeypatch.setattr(
        facade, "_check_tenant_budget_policy", lambda **_: pytest.fail("content before trust")
    )
    with pytest.raises(ValueError, match="^(configuration|release)_"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_native_tampered_budget_bytes(native_inputs):
    reference_candidate(native_inputs)
    policy = strict_json(native_inputs["raw_tenant_budget_policy"])
    policy["project_partitions"] = [partition()]
    native_inputs["raw_tenant_budget_policy"] = canonical_json(policy)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_digest$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_partition_payload_digest_edit_without_resigning_is_refused(native_inputs):
    reference_candidate(native_inputs)
    policy = strict_json(native_inputs["raw_tenant_budget_policy"])
    policy["project_partitions"] = [partition()]
    native_inputs["raw_tenant_budget_policy"] = canonical_json(policy)
    profile = strict_json(native_inputs["raw_payload"])
    profile["spec"]["project_execution"]["tenant_budget_policy_digest"] = sha(
        canonical_json(policy)
    )
    native_inputs["raw_payload"] = canonical_json(profile)
    with pytest.raises(ValueError):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())


def test_native_schema_captured_once_before_crypto(native_inputs, monkeypatch, tmp_path):
    reference_candidate(native_inputs)
    schema = strict_json((DATA / "schemas/domain.schema.json").read_bytes(), max_bytes=2 * LIMIT)
    schema["$defs"]["TenantBudgetPolicy"]["properties"]["revision"]["minimum"] = 2
    raw_schema = canonical_json(schema)
    (tmp_path / "schemas").mkdir()
    path = tmp_path / "schemas/domain.schema.json"
    path.write_bytes(raw_schema)
    (tmp_path / "current-human-access.json").write_bytes(
        (DATA / "current-human-access.json").read_bytes()
    )
    from ai_support import human_access_catalog

    monkeypatch.setattr(human_access_catalog, "DATA", tmp_path)
    runtime_resource(tmp_path)
    monkeypatch.setattr(facade, "DATA", tmp_path)
    # Rebuild all original signed schema and registry bindings for this snapshot.
    from tests.unit.test_configuration_assembly import release

    release(native_inputs, raw_schema)
    reference_candidate(native_inputs)
    original = facade._schemas
    captures = []

    def capture():
        snapshot = original()
        captures.append(sha(snapshot[2]))
        path.write_bytes((DATA / "schemas/domain.schema.json").read_bytes())
        return snapshot

    monkeypatch.setattr(facade, "_schemas", capture)
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$"):
        facade.verify_configuration_references(**native_inputs, cancel_event=threading.Event())
    assert captures == [sha(raw_schema)]


@pytest.mark.parametrize("fault", ["duplicate", "unsorted", "overallocated", "float", "bool"])
def test_partition_semantics_reach_existing_content_owner(fault):
    policy = budget_policy()
    rows = [
        {
            "domain": "application_db",
            "application_project_id": project,
            "limits": dict.fromkeys(("tokens", "tool_calls", "model_calls", "cost_microunits"), 1),
        }
        for project in ("a", "b")
    ]
    policy["project_partitions"] = rows
    if fault == "duplicate":
        rows[1]["application_project_id"] = "a"
        rows[1]["limits"]["tokens"] = 2
    elif fault == "unsorted":
        rows.reverse()
    elif fault == "overallocated":
        rows[0]["limits"]["tokens"] = 60
    elif fault == "float":
        rows[0]["limits"]["tokens"] = 1.0
    else:
        rows[0]["limits"]["tokens"] = True
    with pytest.raises(ValueError):
        compile_tenant_budget(policy)
    arguments = content(policy)
    if fault == "float":
        arguments["raw_tenant_budget_policy"] = arguments["raw_tenant_budget_policy"].replace(
            b'"tokens":1', b'"tokens":1.0'
        )
    with pytest.raises(ValueError, match="^configuration_tenant_budget_content$"):
        owner._check_tenant_budget_policy(**arguments)
