"""Arithmetic and input-boundary proof only; no runtime qualification."""

import copy
import dataclasses
import hashlib
import json
import traceback
from pathlib import Path
from threading import Event

import pytest

from ai_support import resource_policy
from ai_support.contracts import canonical_json
from ai_support.resource_contract import load_resource_contract_schema
from ai_support.resource_policy import _compile_resource_policy

MAX = 2**53 - 1
CONTRACTS = Path(__file__).resolve().parents[2] / "docs/contracts"
RESOURCE_FIXTURES = json.loads((CONTRACTS / "fixtures/resources.json").read_text())
QUALIFICATION = RESOURCE_FIXTURES["policy"]["platform_qualification"]
DIGEST = hashlib.sha256(canonical_json(QUALIFICATION)).hexdigest()
DIMENSIONS = (
    "runtime_pods",
    "workspace_pods",
    "cpu_millicores",
    "memory_bytes",
    "ephemeral_bytes",
    "persistent_bytes",
    "pids",
    "output_bytes",
    "storage_inodes",
)


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


def policy():
    limits = {
        "runtime_pods": 1,
        "workspace_pods": 0,
        "cpu_millicores": 2000,
        "memory_bytes": 10000,
        "ephemeral_bytes": 20000,
        "persistent_bytes": 0,
        "pids": 100,
        "output_bytes": 3000,
        "storage_inodes": 500,
    }
    return {
        "schema_version": 2,
        "policy_id": "synthetic-resource-policy",
        "platform_profile_digest": DIGEST,
        "platform_qualification": copy.deepcopy(QUALIFICATION),
        "workload_profiles": [
            {
                "profile_id": "synthetic-runtime",
                "workload_class": "runtime",
                "requests": {**limits, "cpu_millicores": 500, "ephemeral_bytes": 10000},
                "limits": limits,
                "memory_watermarks": {
                    "recovery_percent": 60,
                    "warning_percent": 70,
                    "shedding_percent": 80,
                    "draining_percent": 90,
                },
                "response_reserve_bytes": 1500,
                "max_allocation_bytes_per_second": 100,
                "max_uninterruptible_allocation_bytes": 100,
                "checkpoint_guard_bytes": 200,
                "storage_reserve_bytes": 1000,
                "inode_reserve": 10,
                "pid_reserve": 5,
                "max_queue_items": 7,
                "max_stream_bytes": 3000,
                "cpu_throttled_shedding_basis_points": 2000,
                "control_latency_draining_ms": 301,
                "pressure_window_ms": 2000,
                "recovery": {
                    "metric_rules": [
                        {
                            "rule_id": "recover-" + slot["slot_id"],
                            "signal_slot": slot["slot_id"],
                            "scope": slot["scope"],
                            "metric": slot["metric"],
                            "predicate": (
                                "memory_recovery"
                                if slot["slot_id"] in {"memory-container", "memory-ancestor"}
                                else "usage_below"
                                if slot["slot_id"] in {"cpu-container", "latency-container"}
                                else "available_above"
                            ),
                            "threshold": {
                                "memory-container": None,
                                "memory-ancestor": None,
                                "memory-node": 30001,
                                "storage-container": 1001,
                                "storage-volume": 1001,
                                "inodes-container": 11,
                                "pids-container": 6,
                                "cpu-container": 1000,
                                "latency-container": 300,
                            }[slot["slot_id"]],
                        }
                        for slot in QUALIFICATION["metric_slots"]
                    ],
                    "required_pressure_conditions": ["node-pressure"],
                },
            }
        ],
        "local_sample_ms": 100,
        "node_sample_ms": 200,
        "local_stale_ms": 1000,
        "node_stale_ms": 2000,
        "decision_latency_ms": 100,
        "stop_latency_ms": 200,
        "visibility_loss_ms": 300,
        "recovery_stable_ms": 400,
        "max_clock_skew_ms": 0,
        "node_warning_available_bytes": 30000,
        "node_shedding_available_bytes": 20000,
        "node_draining_available_bytes": 10000,
        "memory_request_equals_limit": True,
        "unknown_reservations_held": True,
    }


def compile_policy(value, schema_bytes, **overrides):
    arguments = {
        "raw_policy": canonical_json(value),
        "expected_platform_profile_digest": DIGEST,
        "schema_bytes": schema_bytes,
        "cancel_event": Event(),
    }
    return _compile_resource_policy(**(arguments | overrides))


def test_preserves_all_bounds_exact_vectors_and_canonical_input(schema_bytes):
    value = policy()
    before = copy.deepcopy(value)
    result = compile_policy(value, schema_bytes)
    profile = result.profiles[0]
    for key, expected in value.items():
        if key == "platform_qualification":
            assert json.loads(result.platform_qualification_json) == expected
        elif key != "workload_profiles":
            assert getattr(result, key) == expected
    for key, expected in value["workload_profiles"][0].items():
        actual = getattr(profile, key)
        if key == "recovery":
            actual = {
                "metric_rules": [dataclasses.asdict(rule) for rule in actual.metric_rules],
                "required_pressure_conditions": list(actual.required_pressure_conditions),
            }
        elif type(expected) is dict:
            actual = dict(actual)
        assert actual == expected
    assert profile.required_reserve_bytes == 560
    assert (
        profile.recovery_usage_bytes,
        profile.warning_usage_bytes,
        profile.shedding_usage_bytes,
        profile.draining_usage_bytes,
    ) == (6000, 7000, 8000, 8500)
    assert value == before
    assert result.policy_json == canonical_json(value)
    assert result.policy_sha256 == hashlib.sha256(result.policy_json).hexdigest()
    assert (
        result.input_fingerprint
        == hashlib.sha256(
            canonical_json(
                {
                    "version": 1,
                    "kind": "resource-policy-compilation-v1",
                    "value": {
                        "policy": value,
                        "expected_platform_profile_digest": DIGEST,
                        "schema_sha256": hashlib.sha256(schema_bytes).hexdigest(),
                    },
                }
            )
        ).hexdigest()
    )
    assert compile_policy(value, schema_bytes) == result


def test_all_results_are_immutable_detached_and_explicitly_unqualified(schema_bytes):
    value = policy()
    result = compile_policy(value, schema_bytes)
    profile = result.profiles[0]
    value["workload_profiles"][0]["limits"]["memory_bytes"] = 1
    assert dict(profile.limits)["memory_bytes"] == 10000
    for record in (result, profile):
        assert not record.qualified_for_runtime
        assert not hasattr(record, "__dict__")
        assert "synthetic" not in repr(record)
        with pytest.raises(dataclasses.FrozenInstanceError):
            record.qualified_for_runtime = True
        with pytest.raises(ValueError, match="init=False"):
            dataclasses.replace(record, qualified_for_runtime=True)
    with pytest.raises(TypeError):
        profile.requests[0] = ("runtime_pods", 5)


@pytest.mark.parametrize("dimension", DIMENSIONS)
def test_each_resource_dimension_requires_request_no_greater_than_limit(schema_bytes, dimension):
    value = policy()
    profile = value["workload_profiles"][0]
    profile["requests"][dimension] = profile["limits"][dimension] + 1
    with pytest.raises(ValueError, match="^resource_policy_quantities$"):
        compile_policy(value, schema_bytes)


def test_memory_request_must_equal_limit_even_below_it(schema_bytes):
    value = policy()
    value["workload_profiles"][0]["requests"]["memory_bytes"] -= 1
    with pytest.raises(ValueError, match="^resource_policy_quantities$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "workload_class", ("runtime", "workspace", "control", "hook", "build", "ingestion")
)
def test_preserves_each_declared_workload_class(schema_bytes, workload_class):
    value = policy()
    value["workload_profiles"][0]["workload_class"] = workload_class
    assert compile_policy(value, schema_bytes).profiles[0].workload_class == workload_class


@pytest.mark.parametrize(
    "dimension", ("cpu_millicores", "memory_bytes", "ephemeral_bytes", "pids", "output_bytes")
)
def test_required_limits_are_positive(schema_bytes, dimension):
    value = policy()
    profile = value["workload_profiles"][0]
    profile["requests"][dimension] = profile["limits"][dimension] = 0
    with pytest.raises(ValueError, match="^resource_policy_quantities$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("different_content", (False, True))
def test_duplicate_profile_identity_rejects(schema_bytes, different_content):
    value = policy()
    duplicate = copy.deepcopy(value["workload_profiles"][0])
    if different_content:
        duplicate["max_queue_items"] += 1
    value["workload_profiles"].append(duplicate)
    with pytest.raises(ValueError, match="^resource_policy_duplicate$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("prefix", ("local", "node"))
def test_sampling_equal_to_stale_is_valid_but_inverted_is_not(schema_bytes, prefix):
    value = policy()
    value[prefix + "_sample_ms"] = value[prefix + "_stale_ms"]
    compile_policy(value, schema_bytes)
    value[prefix + "_sample_ms"] += 1
    with pytest.raises(ValueError, match="^resource_policy_timing$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("reserve", (559, 560))
def test_exact_required_reserve_and_one_byte_shortfall(schema_bytes, reserve):
    value = policy()
    value["workload_profiles"][0]["response_reserve_bytes"] = reserve
    if reserve == 559:
        with pytest.raises(ValueError, match="^resource_policy_reserve$"):
            compile_policy(value, schema_bytes)
    else:
        result = compile_policy(value, schema_bytes).profiles[0]
        assert result.required_reserve_bytes == result.response_reserve_bytes == 560
        assert result.draining_usage_bytes == 9000


def test_fractional_byte_growth_and_percentage_thresholds_round_up(schema_bytes):
    value = policy()
    profile = value["workload_profiles"][0]
    profile["requests"]["memory_bytes"] = profile["limits"]["memory_bytes"] = 10001
    profile["max_allocation_bytes_per_second"] = 1
    profile["response_reserve_bytes"] = 303
    actual = compile_policy(value, schema_bytes).profiles[0]
    assert actual.required_reserve_bytes == 303
    assert (
        actual.recovery_usage_bytes,
        actual.warning_usage_bytes,
        actual.shedding_usage_bytes,
        actual.draining_usage_bytes,
    ) == (6001, 7001, 8001, 9001)
    profile["response_reserve_bytes"] -= 1
    with pytest.raises(ValueError, match="^resource_policy_reserve$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("field", ("local_stale_ms", "node_stale_ms"))
def test_worst_observation_age_is_maximum_of_both_sources(schema_bytes, field):
    value = policy()
    value[field] = 3001
    assert compile_policy(value, schema_bytes).profiles[0].required_reserve_bytes == 661


@pytest.mark.parametrize("field", ("visibility_loss_ms", "decision_latency_ms", "stop_latency_ms"))
def test_each_latency_contributes_to_reserve(schema_bytes, field):
    value = policy()
    value[field] += 1
    assert compile_policy(value, schema_bytes).profiles[0].required_reserve_bytes == 561


@pytest.mark.parametrize("reserve", (10000, 10001))
def test_no_remaining_memory_range_rejects(schema_bytes, reserve):
    value = policy()
    value["workload_profiles"][0]["response_reserve_bytes"] = reserve
    with pytest.raises(ValueError, match="^resource_policy_reserve$"):
        compile_policy(value, schema_bytes)


def test_byte_reserve_cannot_collapse_shedding_into_drainage(schema_bytes):
    value = policy()
    value["workload_profiles"][0]["response_reserve_bytes"] = 2000
    with pytest.raises(ValueError, match="^resource_policy_watermarks$"):
        compile_policy(value, schema_bytes)


def test_rounded_boundaries_must_still_be_strictly_ordered(schema_bytes):
    value = policy()
    profile = value["workload_profiles"][0]
    profile.update(
        response_reserve_bytes=1,
        max_allocation_bytes_per_second=0,
        max_uninterruptible_allocation_bytes=0,
        checkpoint_guard_bytes=1,
        max_stream_bytes=1,
    )
    profile["requests"]["memory_bytes"] = profile["limits"]["memory_bytes"] = 9
    with pytest.raises(ValueError, match="^resource_policy_watermarks$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "field,limit",
    (
        ("storage_reserve_bytes", "ephemeral_bytes"),
        ("inode_reserve", "storage_inodes"),
        ("pid_reserve", "pids"),
    ),
)
def test_storage_inode_and_pid_reserves_leave_positive_range(schema_bytes, field, limit):
    value = policy()
    profile = value["workload_profiles"][0]
    # V2 also needs a strictly higher recovery floor below capacity.
    profile[field] = profile["limits"][limit] - 2
    metric = {
        "storage_reserve_bytes": "storage_bytes",
        "inode_reserve": "storage_inodes",
        "pid_reserve": "pids",
    }[field]
    for rule in profile["recovery"]["metric_rules"]:
        if rule["metric"] == metric:
            rule["threshold"] = profile[field] + 1
    assert getattr(compile_policy(value, schema_bytes).profiles[0], field) == profile[field]
    profile[field] = profile["limits"][limit]
    with pytest.raises(ValueError, match="^resource_policy_reserve$"):
        compile_policy(value, schema_bytes)


def test_stream_cap_cannot_exceed_memory(schema_bytes):
    value = policy()
    profile = value["workload_profiles"][0]
    profile["max_stream_bytes"] = profile["limits"]["memory_bytes"]
    assert compile_policy(value, schema_bytes).profiles[0].max_stream_bytes == 10000
    profile["max_stream_bytes"] += 1
    with pytest.raises(ValueError, match="^resource_policy_reserve$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "left,right",
    (
        ("recovery_percent", "warning_percent"),
        ("warning_percent", "shedding_percent"),
        ("shedding_percent", "draining_percent"),
    ),
)
def test_percentages_must_be_strictly_ordered(schema_bytes, left, right):
    value = policy()
    watermarks = value["workload_profiles"][0]["memory_watermarks"]
    watermarks[left] = watermarks[right]
    with pytest.raises(ValueError, match="^resource_policy_watermarks$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "left,right",
    (
        ("node_warning_available_bytes", "node_shedding_available_bytes"),
        ("node_shedding_available_bytes", "node_draining_available_bytes"),
    ),
)
def test_node_available_boundaries_decrease_strictly(schema_bytes, left, right):
    value = policy()
    value[left] = value[right]
    with pytest.raises(ValueError, match="^resource_policy_watermarks$"):
        compile_policy(value, schema_bytes)


def test_safe_integer_limits_use_arbitrary_precision_intermediates(schema_bytes):
    value = policy()
    for key in (
        "local_sample_ms",
        "node_sample_ms",
        "local_stale_ms",
        "node_stale_ms",
        "decision_latency_ms",
        "stop_latency_ms",
        "visibility_loss_ms",
    ):
        value[key] = 1
    profile = value["workload_profiles"][0]
    profile["requests"] = dict.fromkeys(DIMENSIONS, MAX)
    profile["limits"] = dict.fromkeys(DIMENSIONS, MAX)
    profile.update(
        max_allocation_bytes_per_second=MAX,
        max_uninterruptible_allocation_bytes=0,
        checkpoint_guard_bytes=1,
        response_reserve_bytes=36028797018965,
        max_stream_bytes=MAX,
    )
    actual = compile_policy(value, schema_bytes).profiles[0]
    assert actual.required_reserve_bytes == 36028797018965
    assert (
        actual.recovery_usage_bytes,
        actual.warning_usage_bytes,
        actual.shedding_usage_bytes,
        actual.draining_usage_bytes,
    ) == (5404319552844595, 6305039478318694, 7205759403792793, 8106479329266892)


@pytest.mark.parametrize("allocation,code", ((MAX - 1, "reserve"), (MAX, "overflow")))
def test_final_derived_safe_integer_limit_and_overflow(schema_bytes, allocation, code):
    value = policy()
    profile = value["workload_profiles"][0]
    profile.update(
        max_allocation_bytes_per_second=0,
        max_uninterruptible_allocation_bytes=allocation,
        checkpoint_guard_bytes=1,
        response_reserve_bytes=MAX,
    )
    profile["requests"]["memory_bytes"] = profile["limits"]["memory_bytes"] = MAX
    with pytest.raises(ValueError, match="^resource_policy_" + code + "$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "path",
    (
        ("schema_version",),
        ("local_sample_ms",),
        ("workload_profiles", 0, "limits", "runtime_pods"),
        ("workload_profiles", 0, "memory_watermarks", "recovery_percent"),
        ("workload_profiles", 0, "max_queue_items"),
    ),
)
def test_boolean_is_never_an_integer(schema_bytes, path):
    value = policy()
    target = value
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = True
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("field", ("memory_request_equals_limit", "unknown_reservations_held"))
def test_integer_is_never_a_boolean_policy_flag(schema_bytes, field):
    value = policy()
    value[field] = 1
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize(
    "raw,code",
    (
        (b"", "bytes"),
        (b"x" * (1024 * 1024 + 1), "bytes"),
        (bytearray(b"{}"), "bytes"),
        (b"{", "json"),
        (b"{" + b'"x":1,"x":2}', "json"),
        (b'{"x":NaN}', "json"),
        (b'"\\ud800"', "json"),
        (b"\xff", "json"),
        (b"[]", "schema"),
        (b"{}\n", "canonical"),
        (b"[" * 34 + b"0" + b"]" * 34, "json"),
        (b"[" + b"0," * 100000 + b"0]", "json"),
        (b'{"x":9007199254740992}', "json"),
        (b'{"x":1.0}', "canonical"),
    ),
)
def test_bounded_strict_canonical_json_envelope(schema_bytes, raw, code):
    with pytest.raises(ValueError, match="^resource_policy_" + code + "$"):
        compile_policy(policy(), schema_bytes, raw_policy=raw)


@pytest.mark.parametrize(
    "mutation",
    (
        "unknown",
        "missing",
        "profiles_empty",
        "profiles_overflow",
        "negative",
        "queue_overflow",
        "pressure_overflow",
        "flag_false",
    ),
)
def test_exact_closed_schema_rejects_malformed_or_out_of_range_fields(schema_bytes, mutation):
    value = policy()
    if mutation == "unknown":
        value["untrusted"] = "content-must-not-escape"
    elif mutation == "missing":
        del value["recovery_stable_ms"]
    elif mutation == "profiles_empty":
        value["workload_profiles"] = []
    elif mutation == "profiles_overflow":
        value["workload_profiles"] = [
            {**copy.deepcopy(value["workload_profiles"][0]), "profile_id": str(i)}
            for i in range(33)
        ]
    elif mutation == "flag_false":
        value["unknown_reservations_held"] = False
    else:
        key, amount = {
            "negative": ("max_allocation_bytes_per_second", -1),
            "queue_overflow": ("max_queue_items", 100001),
            "pressure_overflow": ("pressure_window_ms", 60001),
        }[mutation]
        value["workload_profiles"][0][key] = amount
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(value, schema_bytes)


@pytest.mark.parametrize("digest", ("e" * 64, "D" * 64, "d" * 64 + "\n", "", None, 1))
def test_platform_pin_is_exact_and_validated(schema_bytes, digest):
    with pytest.raises(ValueError, match="^resource_policy_digest$"):
        compile_policy(policy(), schema_bytes, expected_platform_profile_digest=digest)


def test_every_profile_shape_is_validated_before_ordinary_denial(schema_bytes):
    value = policy()
    value["local_sample_ms"] = 1001
    other = copy.deepcopy(value["workload_profiles"][0])
    other.update(profile_id="other", extra=True)
    value["workload_profiles"].append(other)
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(value, schema_bytes, expected_platform_profile_digest="e" * 64)


def test_exact_schema_pin_prevents_replacement_or_remote_resolution(schema_bytes):
    mutated = json.loads(schema_bytes)
    mutated["$defs"]["ResourceManagementPolicy"] = {"$ref": "https://example.invalid/schema"}
    for raw in (
        b"{}",
        schema_bytes + b"\n",
        b"[" + schema_bytes[1:],
        bytearray(schema_bytes),
        json.dumps(mutated).encode(),
    ):
        with pytest.raises(ValueError, match="^resource_policy_schema$"):
            compile_policy(policy(), raw)


def test_thirty_two_unique_profiles_are_retained_in_supplied_order(schema_bytes):
    value = policy()
    value["workload_profiles"] = [
        {**copy.deepcopy(value["workload_profiles"][0]), "profile_id": str(i)} for i in range(32)
    ]
    result = compile_policy(value, schema_bytes)
    assert tuple(profile.profile_id for profile in result.profiles) == tuple(map(str, range(32)))
    value["workload_profiles"].reverse()
    assert compile_policy(value, schema_bytes).input_fingerprint != result.input_fingerprint


def test_fingerprint_binds_retained_non_arithmetic_bound(schema_bytes):
    value = policy()
    before = compile_policy(value, schema_bytes)
    value["recovery_stable_ms"] += 1
    after = compile_policy(value, schema_bytes)
    assert before.profiles == after.profiles
    assert before.input_fingerprint != after.input_fingerprint
    assert before.policy_sha256 != after.policy_sha256


def test_cancellation_before_and_during_compilation_propagates(schema_bytes, monkeypatch):
    cancelled = Event()
    cancelled.set()
    with pytest.raises(RuntimeError, match="^resource_policy_cancelled$"):
        compile_policy(policy(), schema_bytes, cancel_event=cancelled)
    cancelled.clear()
    original = resource_policy._compile_profile

    def complete_then_cancel(*args):
        result = original(*args)
        cancelled.set()
        return result

    monkeypatch.setattr(resource_policy, "_compile_profile", complete_then_cancel)
    with pytest.raises(RuntimeError, match="^resource_policy_cancelled$"):
        compile_policy(policy(), schema_bytes, cancel_event=cancelled)


@pytest.mark.parametrize("event", (None, True, "cancel"))
def test_invalid_cancellation_shape_is_sanitized(schema_bytes, event):
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(policy(), schema_bytes, cancel_event=event)


def test_errors_do_not_render_source_content_or_parser_context(schema_bytes):
    marker = "content-must-not-escape"
    with pytest.raises(ValueError) as caught:
        compile_policy(policy(), schema_bytes, raw_policy=("{" + marker).encode())
    rendered = "".join(traceback.format_exception(caught.value))
    assert str(caught.value) == "resource_policy_json"
    assert marker not in rendered
    assert "JSONDecodeError" not in rendered


def test_compilation_performs_no_filesystem_or_network_io(schema_bytes, monkeypatch):
    value = policy()

    def forbidden(*args, **kwargs):
        raise AssertionError("unexpected I/O")

    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    monkeypatch.setattr("socket.socket", forbidden)
    assert compile_policy(value, schema_bytes).qualified_for_runtime is False


def declaration_digest(value):
    value["platform_profile_digest"] = hashlib.sha256(
        canonical_json(value["platform_qualification"])
    ).hexdigest()


def test_byte_and_schema_valid_owners_return_identical_complete_results(schema_bytes, monkeypatch):
    from ai_support.contracts import ContractRegistry

    value = policy()
    ContractRegistry().validate("ResourceManagementPolicy", value)
    byte_result = compile_policy(value, schema_bytes)

    def forbidden(*args, **kwargs):
        raise AssertionError("reducer must not reopen schema or byte validation")

    monkeypatch.setattr(resource_policy, "_validate_schema", forbidden)
    monkeypatch.setattr("builtins.open", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)
    for event in (None, Event()):
        result = resource_policy._compile_validated_resource_policy(
            policy=value, cancel_event=event
        )
        assert result == byte_result
        assert result.input_fingerprint == byte_result.input_fingerprint
        assert result.policy_json == canonical_json(value)
        assert result.platform_qualification_json == canonical_json(value["platform_qualification"])
        profile = result.profiles[0]
        assert profile.profile_json == canonical_json(value["workload_profiles"][0])
        assert profile.profile_sha256 == hashlib.sha256(profile.profile_json).hexdigest()
        assert tuple(dataclasses.asdict(rule) for rule in profile.recovery.metric_rules) == tuple(
            value["workload_profiles"][0]["recovery"]["metric_rules"]
        )


def test_nested_recovery_and_qualification_are_detached_and_immutable(schema_bytes):
    value = policy()
    result = compile_policy(value, schema_bytes)
    expected = copy.deepcopy(result)
    profile = result.profiles[0]
    for record in (profile.recovery, *profile.recovery.metric_rules):
        assert not hasattr(record, "__dict__")
        assert "recover-" not in repr(record)
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(record, dataclasses.fields(record)[0].name, None)
    value["workload_profiles"][0]["recovery"]["metric_rules"][0]["rule_id"] = "changed"
    value["workload_profiles"][0]["recovery"]["required_pressure_conditions"].clear()
    value["platform_qualification"]["bound_methods"][0]["evidence_ids"].clear()
    assert result == expected


@pytest.mark.parametrize("change", ["recovery", "qualification", "stable"])
def test_all_recovery_inputs_change_content_fingerprint(schema_bytes, change):
    value = policy()
    before = compile_policy(value, schema_bytes)
    if change == "recovery":
        value["workload_profiles"][0]["recovery"]["metric_rules"][2]["threshold"] += 1
    elif change == "qualification":
        value["platform_qualification"]["bound_methods"][0]["measurement_error"] += 1
        declaration_digest(value)
    else:
        value["recovery_stable_ms"] += 1
    after = compile_policy(
        value, schema_bytes, expected_platform_profile_digest=value["platform_profile_digest"]
    )
    assert before.policy_json != after.policy_json
    assert before.policy_sha256 != after.policy_sha256
    assert before.input_fingerprint != after.input_fingerprint
    assert (before.profiles[0].profile_sha256 != after.profiles[0].profile_sha256) is (
        change == "recovery"
    )


@pytest.mark.parametrize(
    "path",
    [
        ("platform_qualification", "version"),
        ("platform_qualification", "bound_methods", 0, "measurement_error"),
        ("platform_qualification", "evidence_refs", 0, "bytes"),
        ("workload_profiles", 0, "recovery", "metric_rules", 2, "threshold"),
    ],
)
@pytest.mark.parametrize("bad", [True, 1.0, 1.5, -1, 2**53])
def test_schema_valid_reducer_never_coerces_nested_numeric_values(path, bad):
    value = policy()
    target = value
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = bad
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        resource_policy._compile_validated_resource_policy(policy=value, cancel_event=None)


@pytest.mark.parametrize("bad", ["a\x00b", "\ud800"])
def test_reducer_rejects_invalid_strings_without_rendering_them(bad):
    value = policy()
    value["platform_qualification"]["platform_tuple"]["kernel_release"] = bad
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        resource_policy._compile_validated_resource_policy(policy=value, cancel_event=None)


def test_reducer_refuses_conversion_hooks_and_preserves_cancellation():
    class Foreign(dict):
        def items(self):
            pytest.fail("caller hook executed")

    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        resource_policy._compile_validated_resource_policy(
            policy=Foreign(policy()), cancel_event=None
        )
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^resource_policy_cancelled$"):
        resource_policy._compile_validated_resource_policy(policy=policy(), cancel_event=event)
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        resource_policy._compile_validated_resource_policy(policy=policy(), cancel_event=False)


@pytest.mark.parametrize(
    "case,code",
    [
        ("slot_duplicate", "duplicate"),
        ("condition_duplicate", "duplicate"),
        ("method_duplicate", "duplicate"),
        ("evidence_duplicate", "duplicate"),
        ("rule_duplicate", "duplicate"),
        ("rule_key_duplicate", "duplicate"),
        ("missing_rule", "schema"),
        ("foreign_slot", "schema"),
        ("wrong_scope", "schema"),
        ("missing_condition", "schema"),
        ("foreign_condition", "schema"),
        ("foreign_method", "schema"),
        ("condition_method", "schema"),
        ("foreign_evidence", "schema"),
        ("cpu_growth", "schema"),
        ("inline_digest", "digest"),
    ],
)
def test_qualification_and_recovery_references_are_complete(schema_bytes, case, code):
    value = policy()
    declaration = value["platform_qualification"]
    recovery = value["workload_profiles"][0]["recovery"]
    if case.endswith("_duplicate") and case.split("_")[0] in {
        "slot",
        "condition",
        "method",
        "evidence",
    }:
        group, field = {
            "slot": ("metric_slots", "bound_method_id"),
            "condition": ("pressure_conditions", "semantics_sha256"),
            "method": ("bound_methods", "measurement_error"),
            "evidence": ("evidence_refs", "bytes"),
        }[case.split("_")[0]]
        row = copy.deepcopy(declaration[group][0])
        row[field] = 1 if type(row[field]) is int else "a" * 64
        declaration[group].append(row)
    elif case == "rule_duplicate":
        recovery["metric_rules"][1]["rule_id"] = recovery["metric_rules"][0]["rule_id"]
    elif case == "rule_key_duplicate":
        row = dict(recovery["metric_rules"][0], rule_id="other-rule")
        recovery["metric_rules"].append(row)
    elif case == "missing_rule":
        recovery["metric_rules"].pop()
    elif case == "foreign_slot":
        recovery["metric_rules"][0]["signal_slot"] = "foreign"
    elif case == "wrong_scope":
        recovery["metric_rules"][0]["scope"] = "ancestor"
    elif case == "missing_condition":
        recovery["required_pressure_conditions"] = []
    elif case == "foreign_condition":
        recovery["required_pressure_conditions"] = ["foreign"]
    elif case == "foreign_method":
        declaration["metric_slots"][0]["bound_method_id"] = "foreign"
    elif case == "condition_method":
        declaration["pressure_conditions"][0]["bound_method_id"] = "fixture-extrema"
    elif case == "foreign_evidence":
        declaration["bound_methods"][0]["evidence_ids"] = ["foreign"]
    elif case == "cpu_growth":
        declaration["bound_methods"][0].update(
            kind="qualified_growth_bound", maximum_change_per_second=1, maximum_burst=0
        )
    declaration_digest(value)
    if case == "inline_digest":
        value["platform_profile_digest"] = "a" * 64
    with pytest.raises(ValueError, match="^resource_policy_" + code + "$"):
        compile_policy(
            value, schema_bytes, expected_platform_profile_digest=value["platform_profile_digest"]
        )


@pytest.mark.parametrize(
    "index,value,code",
    [
        (2, 30000, "reserve"),
        (3, 1000, "reserve"),
        (3, 20000, "reserve"),
        (4, 1000, "reserve"),
        (5, 10, "reserve"),
        (6, 5, "reserve"),
        (7, 2000, "watermarks"),
        (8, 301, "watermarks"),
    ],
)
def test_recovery_threshold_equalities_are_unsafe(schema_bytes, index, value, code):
    source = policy()
    source["workload_profiles"][0]["recovery"]["metric_rules"][index]["threshold"] = value
    with pytest.raises(ValueError, match="^resource_policy_" + code + "$"):
        compile_policy(source, schema_bytes)


def test_noncontainer_capacity_and_empty_conditions_remain_unqualified(schema_bytes):
    value = policy()
    value["workload_profiles"][0]["recovery"]["metric_rules"][4]["threshold"] = 20001
    value["platform_qualification"]["pressure_conditions"] = []
    value["workload_profiles"][0]["recovery"]["required_pressure_conditions"] = []
    declaration_digest(value)
    assert (
        compile_policy(
            value, schema_bytes, expected_platform_profile_digest=value["platform_profile_digest"]
        ).qualified_for_runtime
        is False
    )


@pytest.mark.parametrize("case", ["v1", "missing_qualification", "missing_recovery"])
def test_no_legacy_or_incomplete_policy_path(schema_bytes, case):
    value = policy()
    if case == "v1":
        value["schema_version"] = 1
    elif case == "missing_qualification":
        del value["platform_qualification"]
    else:
        del value["workload_profiles"][0]["recovery"]
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(value, schema_bytes)


POLICY_CASES = [
    case
    for case in RESOURCE_FIXTURES["cases"]
    if any(change["path"][0] == "policy" for change in case["mutations"])
]


@pytest.mark.parametrize("case", POLICY_CASES, ids=lambda case: case["name"])
def test_independent_oracle_acceptance_and_exact_derived_arithmetic(schema_bytes, case, monkeypatch):
    monkeypatch.syspath_prepend(Path(__file__).resolve().parents[2] / "tools/design-validation/src")
    from aep_design_validation.predicates.resource_validation import policy_errors

    state = {"policy": copy.deepcopy(RESOURCE_FIXTURES["policy"])}
    for change in case["mutations"]:
        if change["path"][0] != "policy":
            continue  # Original observation freshness is outside policy admission.
        target = state
        for key in change["path"][:-1]:
            target = target[key]
        target[change["path"][-1]] = copy.deepcopy(change["value"])
    value = state["policy"]
    before = copy.deepcopy(value)
    if policy_errors(value, json.loads(schema_bytes)):
        with pytest.raises(ValueError, match="^resource_policy_"):
            compile_policy(
                value,
                schema_bytes,
                expected_platform_profile_digest=value["platform_profile_digest"],
            )
    else:
        result = compile_policy(
            value, schema_bytes, expected_platform_profile_digest=value["platform_profile_digest"]
        )
        duration = max(value["local_stale_ms"], value["node_stale_ms"]) + sum(
            value[key] for key in ("visibility_loss_ms", "decision_latency_ms", "stop_latency_ms")
        )
        for original, compiled in zip(value["workload_profiles"], result.profiles, strict=True):
            product = original["max_allocation_bytes_per_second"] * duration
            quotient, remainder = divmod(product, 1000)
            assert (
                compiled.required_reserve_bytes
                == quotient
                + bool(remainder)
                + original["max_uninterruptible_allocation_bytes"]
                + original["checkpoint_guard_bytes"]
            )
            boundaries = []
            for key in (
                "recovery_percent",
                "warning_percent",
                "shedding_percent",
                "draining_percent",
            ):
                quotient, remainder = divmod(
                    original["limits"]["memory_bytes"] * original["memory_watermarks"][key], 100
                )
                boundaries.append(quotient + bool(remainder))
            boundaries[-1] = min(
                boundaries[-1],
                original["limits"]["memory_bytes"] - original["response_reserve_bytes"],
            )
            assert tuple(boundaries) == (
                compiled.recovery_usage_bytes,
                compiled.warning_usage_bytes,
                compiled.shedding_usage_bytes,
                compiled.draining_usage_bytes,
            )
    assert value == before


def test_same_length_semantically_equal_schema_still_refuses(schema_bytes):
    original = schema_bytes
    changed = original.replace(b"{\n", b"{ ", 1)
    assert len(changed) == len(original) and changed != original
    assert json.loads(changed) == json.loads(original)
    with pytest.raises(ValueError, match="^resource_policy_schema$"):
        compile_policy(policy(), changed)
