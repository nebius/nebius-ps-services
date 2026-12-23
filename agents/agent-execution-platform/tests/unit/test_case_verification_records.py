"""Supplied record structure and correspondence, never authenticity or live proof."""

import copy
import hashlib
import json
import sys
from dataclasses import FrozenInstanceError

import pytest

from ai_support.contracts import canonical_json
from ai_support.deployment_control import case_verification_records as records


def artifact(name):
    return {
        "artifact_id": name,
        "tenant_id": "tenant",
        "application_project_id": "project",
        "object_version": "version-1",
        "sha256": "a" * 64,
        "bytes": 10,
        "media_type": "application/json",
        "classification": "internal",
        "lineage_id": "lineage",
    }


def documents():
    scope = dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
    )
    fixture = {
        "schema_version": 1,
        "profile": records.PROFILE,
        "fixture_manifest_id": "fixture",
        **scope,
        "registration_digest": "b" * 64,
        "worker_registration_id": "worker",
        "worker_registration_revision": 1,
        "worker_enrollment_sha256": "c" * 64,
        "worker_registration_evidence_sha256": "d" * 64,
        "temporal_policy_artifact": artifact("policy"),
        "observer_workload_id": "observer",
        "installed_release_artifact": artifact("release"),
        "deadline_seconds": 30,
    }
    selector = {
        "schema_version": 1,
        "operation_id": "operation",
        **scope,
        "expected_import_sha256": "e" * 64,
        "registration_digest": "b" * 64,
        "fixture_manifest_id": "fixture",
        "fixture_manifest_sha256": hashlib.sha256(canonical_json(fixture)).hexdigest(),
    }
    issuer = {
        "registration_id": "issuer",
        "revision": 1,
        "instance_id": "issuer-instance",
        "certificate_sha256": "f" * 64,
        "deployment_id": "deployment",
        "environment_id": "environment",
        "expires_at": "2026-12-13T12:01:00Z",
    }
    plan = {
        "schema_version": 1,
        "profile": records.PROFILE,
        "selector": selector,
        "issuer": issuer,
        "fixture": fixture,
        "desired_generation": 1,
        "recovery_generation": "recovery",
        "import_sha256": "e" * 64,
        "expires_at": "2026-12-13T12:01:00Z",
        "budget": {
            "reservation_id": "reservation",
            "root_ledger_id": "root",
            "max_tokens": 1,
            "max_tool_calls": 1,
            "max_cost_microunits": 0,
            "currency": "USD",
            "deadline": "2026-12-13T12:01:00Z",
            "max_children": 0,
            "max_parallel_children": 0,
            "max_model_steps": 1,
            "max_model_calls": 1,
        },
    }
    output = {
        "schema_version": 1,
        "profile": records.PROFILE,
        "operation_id": "operation",
        "verification_id": "verification",
        "reservation_id": "reservation",
        "attempt_id": "attempt",
        "grant_sha256": "0" * 64,
        "plan_sha256": hashlib.sha256(canonical_json(plan)).hexdigest(),
        "fixture_manifest_sha256": selector["fixture_manifest_sha256"],
        "registration_digest": "b" * 64,
        **scope,
        "issuer_registration_id": "issuer",
        "worker_registration_id": "worker",
        "observer_workload_id": "observer",
        "started_at": "2026-12-13T12:00:00Z",
        "observed_at": "2026-12-13T12:00:10Z",
        "observations": {slot: artifact(slot) for slot in records.OBSERVATIONS},
        "executor_transcript_sha256": "1" * 64,
        "status": "succeeded",
        "blocking_codes": [],
        "cleanup_status": "quiescent",
        "accounting": dict(zip(records.ACCOUNTING, (0, 0, 0, 1, 0), strict=True)),
    }
    return selector, issuer, fixture, plan, output


CLASSES = (
    records.CaseVerificationSelector,
    records.CaseVerificationIssuer,
    records.CaseVerificationFixture,
    records.CaseVerificationPlan,
    records.CaseWorkerVerificationArtifact,
)


def check(plan, output, **kwargs):
    return records.check_correspondence(
        records.CaseVerificationPlan.from_record(plan),
        records.CaseWorkerVerificationArtifact.from_record(output),
        **{
            "verification_id": "verification",
            "attempt_id": "attempt",
            "grant_sha256": "0" * 64,
            **kwargs,
        },
    )


@pytest.mark.parametrize("index", range(5))
def test_canonical_values_are_immutable_snapshots_not_capabilities(index):
    value = documents()[index]
    result = CLASSES[index].from_record(value)
    original = result.canonical_bytes
    assert result.digest == hashlib.sha256(original).hexdigest()
    assert CLASSES[index](original).record == value
    value.clear()
    result.record.clear()
    assert result.canonical_bytes == original and result.record
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        result.canonical_bytes = b"{}"
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        result.authorized = True


@pytest.mark.parametrize("index", range(5))
@pytest.mark.parametrize(
    "mutation",
    ["unknown", "missing", "duplicate", "whitespace", "key_order", "escape", "size", "raw_type"],
)
def test_closed_canonical_record_bytes(index, mutation):
    value, cls = documents()[index], CLASSES[index]
    raw = canonical_json(value)
    if mutation == "unknown":
        value["authorized"] = 1
        raw = canonical_json(value)
    elif mutation == "missing":
        value.pop(next(iter(value)))
        raw = canonical_json(value)
    elif mutation == "duplicate":
        key = next(iter(value))
        raw = raw[:-1] + b"," + canonical_json(key) + b":" + canonical_json(value[key]) + b"}"
    elif mutation == "whitespace":
        raw += b"\n"
    elif mutation == "key_order":
        raw = json.dumps(value).encode()
    elif mutation == "escape":
        raw = raw.replace(b"deployment", b"\\u0064eployment", 1)
    elif mutation == "size":
        raw = b" " * (records.MAX_QUALIFICATION_BYTES + 1)
    else:
        raw = bytearray(raw)
    with pytest.raises(ValueError):
        cls(raw)


@pytest.mark.parametrize(
    "index,field",
    [
        (0, "schema_version"),
        (1, "revision"),
        (2, "worker_registration_revision"),
        (2, "deadline_seconds"),
        (3, "desired_generation"),
        (4, "schema_version"),
    ],
)
@pytest.mark.parametrize("bad", [True, 1.0, 0, -1, 2**53])
def test_exact_positive_integer_identity(index, field, bad):
    value = documents()[index]
    value[field] = bad
    with pytest.raises(ValueError):
        CLASSES[index].from_record(value)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"schema_version":1.0}',
        b'{"schema_version":NaN}',
        b'{"schema_version":Infinity}',
        b"\xff",
        b"[[[[",
    ],
)
def test_malformed_or_nonfinite_json_refuses(raw):
    with pytest.raises(ValueError):
        records.CaseVerificationSelector(raw)


def test_deep_json_refuses_with_bounded_record_error():
    depth = min(sys.getrecursionlimit() + 100, records.MAX_QUALIFICATION_BYTES // 2)
    with pytest.raises(ValueError):
        records.CaseVerificationSelector(b"[" * depth + b"]" * depth)


def test_retained_integral_float_is_never_normalized_into_version_identity():
    raw = canonical_json(documents()[0]).replace(b'"schema_version":1', b'"schema_version":1.0')
    with pytest.raises(ValueError):
        records.CaseVerificationSelector(raw)


@pytest.mark.parametrize("index", [2, 3, 4])
def test_case_profile_cannot_be_substituted_with_model_publication(index):
    value = documents()[index]
    value["profile"] = "model-publication-component-v1"
    with pytest.raises(ValueError):
        CLASSES[index].from_record(value)


@pytest.mark.parametrize("bad", ["", "a" * 129, "space id", "nul\x00", "surrogate\ud800", 3])
def test_lifecycle_identifier_bounds(bad):
    value = documents()[0]
    value["operation_id"] = bad
    with pytest.raises(ValueError):
        records.CaseVerificationSelector.from_record(value)


@pytest.mark.parametrize("bad", ["a" * 63, "A" * 64, "g" * 64, None, 0])
def test_hash_is_exact_lowercase_sha256(bad):
    value = documents()[0]
    value["expected_import_sha256"] = bad
    with pytest.raises(ValueError):
        records.CaseVerificationSelector.from_record(value)


@pytest.mark.parametrize(
    "bad",
    [
        "2026-12-13T12:01:00+00:00",
        "2026-02-30T12:01:00Z",
        "2026-12-13T12:01:00",
        "2026-12-13T12:01:00.1Z",
    ],
)
def test_strict_existing_utc_timestamp_form(bad):
    value = documents()[1]
    value["expires_at"] = bad
    with pytest.raises(ValueError):
        records.CaseVerificationIssuer.from_record(value)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("bytes", True),
        ("bytes", 10.0),
        ("bytes", -1),
        ("bytes", 2**53),
        ("sha256", "invalid"),
        ("object_version", ""),
        ("object_version", "v" * 513),
        ("tenant_id", "foreign"),
        ("application_project_id", "foreign"),
    ],
)
def test_existing_artifact_shape_scope_and_scalar_bounds(field, bad):
    value = documents()[2]
    value["temporal_policy_artifact"][field] = bad
    with pytest.raises(ValueError):
        records.CaseVerificationFixture.from_record(value)


def test_artifact_preserves_existing_utf8_512_character_fields():
    value = documents()[2]
    value["temporal_policy_artifact"]["object_version"] = "é" * 512
    assert records.CaseVerificationFixture.from_record(value).record == value


@pytest.mark.parametrize(
    "field,bad",
    [
        ("max_tokens", 0),
        ("max_tool_calls", 0),
        ("max_model_steps", 0),
        ("max_model_calls", 0),
        ("max_model_calls", 10001),
        ("max_children", 1),
        ("max_parallel_children", 1),
        ("max_cost_microunits", -1),
        ("max_cost_microunits", True),
        ("max_model_calls", 1.0),
        ("currency", "EUR"),
        ("deadline", "2026-12-13T12:01:01Z"),
    ],
)
def test_budget_capacity_remains_complete_bounded_and_child_free(field, bad):
    value = documents()[3]
    value["budget"][field] = bad
    with pytest.raises(ValueError):
        records.CaseVerificationPlan.from_record(value)


def test_no_omitted_model_call_ceiling_or_inferred_capacity():
    value = documents()[3]
    value["budget"].pop("max_model_calls")
    with pytest.raises(ValueError):
        records.CaseVerificationPlan.from_record(value)


@pytest.mark.parametrize(
    "change",
    [
        "import",
        "scope",
        "fixture_digest",
        "registration",
        "fixture_id",
        "issuer_scope",
        "stale_issuer",
        "issuer_worker",
        "issuer_observer",
        "duration",
    ],
)
def test_plan_internal_correspondence(change):
    value = documents()[3]
    if change == "import":
        value["import_sha256"] = "0" * 64
    elif change == "scope":
        value["selector"]["tenant_id"] = "foreign"
    elif change == "fixture_digest":
        value["fixture"]["installed_release_artifact"]["object_version"] = "changed"
    elif change == "registration":
        value["selector"]["registration_digest"] = "0" * 64
    elif change == "fixture_id":
        value["selector"]["fixture_manifest_id"] = "foreign"
    elif change == "issuer_scope":
        value["issuer"]["environment_id"] = "foreign"
    elif change == "stale_issuer":
        value["issuer"]["expires_at"] = "2026-12-13T12:00:59Z"
    elif change == "issuer_worker":
        value["issuer"]["registration_id"] = "worker"
    elif change == "issuer_observer":
        value["issuer"]["instance_id"] = "observer"
    else:
        value["fixture"]["deadline_seconds"] = 61
    with pytest.raises(ValueError):
        records.CaseVerificationPlan.from_record(value)


@pytest.mark.parametrize("slot", records.OBSERVATIONS)
def test_success_cannot_hide_missing_observations(slot):
    value = documents()[4]
    value["observations"][slot] = None
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)
    value.update(status="blocked", blocking_codes=["qualification_unavailable"])
    result = records.CaseWorkerVerificationArtifact.from_record(value)
    assert result.record["observations"][slot] is None


@pytest.mark.parametrize("field", records.ACCOUNTING)
def test_unknown_accounting_remains_null_and_needs_explicit_blocker(field):
    value = documents()[4]
    value["accounting"][field] = None
    value.update(status="blocked", blocking_codes=["qualification_unavailable"])
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)
    value["blocking_codes"] = ["qualification_unavailable", "qualification_usage_unknown"]
    assert (
        records.CaseWorkerVerificationArtifact.from_record(value).record["accounting"][field]
        is None
    )


@pytest.mark.parametrize("field", records.ACCOUNTING)
def test_known_violations_are_preserved_under_failed_with_specific_blocker(field):
    value = documents()[4]
    value["accounting"][field] = 2
    code = (
        "qualification_budget_exceeded"
        if field == "verification_calls"
        else "qualification_effects_observed"
    )
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)
    value.update(status="blocked", blocking_codes=[code])
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)
    value["status"] = "failed"
    assert (
        records.CaseWorkerVerificationArtifact.from_record(value).record["accounting"][field] == 2
    )


def test_missing_transcript_and_cleanup_are_not_a_success_assertion():
    value = documents()[4]
    value.update(
        executor_transcript_sha256=None,
        cleanup_status="reconciliation_required",
        status="failed",
        blocking_codes=["qualification_unavailable"],
    )
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)
    value["blocking_codes"] = ["qualification_cleanup_unresolved", "qualification_unavailable"]
    assert (
        records.CaseWorkerVerificationArtifact.from_record(value).record[
            "executor_transcript_sha256"
        ]
        is None
    )


@pytest.mark.parametrize(
    "change",
    [
        "unknown_status",
        "unknown_cleanup",
        "success_blocker",
        "failed_no_blocker",
        "unknown_code",
        "duplicate_code",
        "unsorted_code",
        "extra_observation",
        "missing_observation",
        "extra_accounting",
        "zero_verifications",
        "boolean_accounting",
        "float_accounting",
        "reversed_time",
        "long_time",
    ],
)
def test_output_contradictions_refuse(change):
    value = documents()[4]
    if change == "unknown_status":
        value["status"] = "unknown"
    elif change == "unknown_cleanup":
        value["cleanup_status"] = "complete"
    elif change == "success_blocker":
        value["blocking_codes"] = ["qualification_unavailable"]
    elif change == "failed_no_blocker":
        value["status"] = "failed"
    elif change in {"unknown_code", "duplicate_code", "unsorted_code"}:
        value["status"] = "failed"
        value["blocking_codes"] = {
            "unknown_code": ["caller_success"],
            "duplicate_code": ["qualification_unavailable"] * 2,
            "unsorted_code": ["qualification_unavailable", "qualification_evidence_mismatch"],
        }[change]
    elif change == "extra_observation":
        value["observations"]["caller_authority"] = None
    elif change == "missing_observation":
        value["observations"].pop("worker_tls")
    elif change == "extra_accounting":
        value["accounting"]["estimated"] = 0
    elif change == "zero_verifications":
        value["accounting"]["verification_calls"] = 0
    elif change == "boolean_accounting":
        value["accounting"]["model_calls"] = False
    elif change == "float_accounting":
        value["accounting"]["model_calls"] = 0.0
    elif change == "reversed_time":
        value["observed_at"] = "2026-12-13T11:59:59Z"
    else:
        value["observed_at"] = "2026-12-13T12:01:01Z"
    with pytest.raises(ValueError):
        records.CaseWorkerVerificationArtifact.from_record(value)


def test_complete_supplied_records_correspond_without_authenticating_anything():
    *_, plan, output = documents()
    assert check(plan, output, observations=copy.deepcopy(output["observations"])) is None


@pytest.mark.parametrize(
    "field",
    [
        "operation_id",
        "verification_id",
        "reservation_id",
        "attempt_id",
        "grant_sha256",
        "plan_sha256",
        "fixture_manifest_sha256",
        "registration_digest",
        "deployment_id",
        "environment_id",
        "issuer_registration_id",
        "worker_registration_id",
        "observer_workload_id",
    ],
)
def test_supplied_identity_or_digest_conflicts_refuse_correspondence(field):
    *_, plan, output = documents()
    output[field] = "9" * 64 if field.endswith(("sha256", "digest")) else "foreign"
    with pytest.raises(ValueError):
        check(plan, output)


@pytest.mark.parametrize(
    "field,bad", [("object_version", "version-2"), ("sha256", "2" * 64), ("bytes", 11)]
)
def test_provided_artifact_version_hash_and_size_compare_exactly(field, bad):
    *_, plan, output = documents()
    supplied = copy.deepcopy(output["observations"])
    supplied["worker_tls"][field] = bad
    with pytest.raises(ValueError):
        check(plan, output, observations=supplied)


@pytest.mark.parametrize("observed", ["2026-12-13T12:00:31Z", "2026-12-13T12:01:00Z"])
def test_observation_cannot_extend_fixture_or_plan_window(observed):
    *_, plan, output = documents()
    output["observed_at"] = observed
    with pytest.raises(ValueError):
        check(plan, output)


@pytest.mark.parametrize(
    "field",
    [
        "model_calls",
        "input_tokens",
        "output_tokens",
        "verification_calls",
        "billed_cost_microunits",
    ],
)
def test_supplied_plan_capacity_violation_requires_budget_blocker(field):
    *_, plan, output = documents()
    output["accounting"][field] = 2
    output.update(status="failed", blocking_codes=["qualification_effects_observed"])
    with pytest.raises(ValueError):
        check(plan, output)
    output["blocking_codes"] = ["qualification_budget_exceeded", "qualification_effects_observed"]
    assert check(plan, output) is None


def test_partial_usage_keeps_unknowns_and_known_excess_without_inferred_zero():
    *_, plan, output = documents()
    output["accounting"].update(input_tokens=3, output_tokens=None, model_calls=None)
    output.update(
        status="failed",
        blocking_codes=[
            "qualification_budget_exceeded",
            "qualification_effects_observed",
            "qualification_usage_unknown",
        ],
    )
    assert check(plan, output) is None
    saved = records.CaseWorkerVerificationArtifact.from_record(output).record["accounting"]
    assert saved["input_tokens"] == 3 and saved["output_tokens"] is None
    assert saved["model_calls"] is None
