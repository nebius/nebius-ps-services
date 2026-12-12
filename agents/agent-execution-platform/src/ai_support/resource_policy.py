"""Private resource arithmetic; supplied policies never establish runtime authority."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from threading import Event

from jsonschema import Draft202012Validator
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_MAX = 2**53 - 1
_POLICY_BYTES = 1024 * 1024
_SCHEMA_BYTES = 1_327_879
_SCHEMA_SHA256 = "d7cab37278e3eb29d0d5f6d0ca341c741c367336f4f6610f652b94181ce52473"
_DIGEST = re.compile(r"[a-f0-9]{64}")
_DIMENSIONS = (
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
_WATERMARKS = ("recovery_percent", "warning_percent", "shedding_percent", "draining_percent")


@dataclass(frozen=True, slots=True, repr=False)
class CompiledRecoveryRule:
    rule_id: str
    signal_slot: str
    scope: str
    metric: str
    predicate: str
    threshold: int | None


@dataclass(frozen=True, slots=True, repr=False)
class CompiledRecovery:
    metric_rules: tuple[CompiledRecoveryRule, ...]
    required_pressure_conditions: tuple[str, ...]


@dataclass(frozen=True, slots=True, repr=False)
class CompiledResourceProfile:
    """All original bounds plus exact derived memory-usage boundaries."""

    profile_id: str
    workload_class: str
    requests: tuple[tuple[str, int], ...]
    limits: tuple[tuple[str, int], ...]
    memory_watermarks: tuple[tuple[str, int], ...]
    response_reserve_bytes: int
    required_reserve_bytes: int
    recovery_usage_bytes: int
    warning_usage_bytes: int
    shedding_usage_bytes: int
    draining_usage_bytes: int
    max_allocation_bytes_per_second: int
    max_uninterruptible_allocation_bytes: int
    checkpoint_guard_bytes: int
    storage_reserve_bytes: int
    inode_reserve: int
    pid_reserve: int
    max_queue_items: int
    max_stream_bytes: int
    cpu_throttled_shedding_basis_points: int
    control_latency_draining_ms: int
    pressure_window_ms: int
    profile_json: bytes
    profile_sha256: str
    recovery: CompiledRecovery
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class CompiledResourcePolicy:
    """Immutable arithmetic candidate; no admission or containment evidence."""

    policy_json: bytes
    policy_sha256: str
    input_fingerprint: str
    schema_version: int
    policy_id: str
    platform_profile_digest: str
    profiles: tuple[CompiledResourceProfile, ...]
    local_sample_ms: int
    node_sample_ms: int
    local_stale_ms: int
    node_stale_ms: int
    decision_latency_ms: int
    stop_latency_ms: int
    visibility_loss_ms: int
    recovery_stable_ms: int
    max_clock_skew_ms: int
    node_warning_available_bytes: int
    node_shedding_available_bytes: int
    node_draining_available_bytes: int
    memory_request_equals_limit: bool
    unknown_reservations_held: bool
    platform_qualification_json: bytes
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise ValueError("resource_policy_" + code)


def _check_cancel(cancel_event: Event | None) -> None:
    _require(cancel_event is None or type(cancel_event) is Event, "schema")
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("resource_policy_cancelled")


def _decode(raw_policy: bytes) -> dict:
    _require(type(raw_policy) is bytes and 0 < len(raw_policy) <= _POLICY_BYTES, "bytes")
    try:
        value = strict_json(raw_policy, max_bytes=_POLICY_BYTES, max_nodes=100000)
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("resource_policy_json") from None
    _require(canonical_json(value) == raw_policy, "canonical")
    _require(type(value) is dict, "schema")
    return value


def _validate_schema(policy: dict, schema_bytes: bytes, cancel_event: Event) -> None:
    _require(
        type(schema_bytes) is bytes
        and len(schema_bytes) == _SCHEMA_BYTES
        and hashlib.sha256(schema_bytes).hexdigest() == _SCHEMA_SHA256,
        "schema",
    )
    # The pinned trusted schema has its own bound; the caller's envelope does not.
    schema = json.loads(schema_bytes)
    validator = Draft202012Validator(
        {**schema, "$ref": "#/$defs/ResourceManagementPolicy"}, registry=Registry()
    )
    for error in validator.iter_errors(policy):
        _check_cancel(cancel_event)
        code = "duplicate" if error.validator == "uniqueItems" else "schema"
        raise ValueError("resource_policy_" + code) from None


def _snapshot(policy, cancel_event):
    """Detach exact native values without invoking caller conversion hooks.

    The original owner has validated the closed schema. This walk additionally
    rejects whole-valued floats, non-native containers, integer boolean flags,
    invalid strings and excessive structure before canonical serialization.
    """
    _require(type(policy) is dict, "schema")
    flags = {("memory_request_equals_limit",), ("unknown_reservations_held",)}
    pending = [(policy, ())]
    count = 0
    while pending:
        _check_cancel(cancel_event)
        value, path = pending.pop()
        count += 1
        _require(count <= 100000 and len(path) <= 32, "schema")
        if type(value) is bool:
            _require(path in flags and value is True, "schema")
        elif type(value) is int:
            _require(path not in flags and 0 <= value <= _MAX, "schema")
        elif type(value) is str:
            value.encode("utf-8", errors="strict")
            _require("\x00" not in value, "schema")
        elif type(value) is dict:
            for key, item in value.items():
                _require(type(key) is str, "schema")
                key.encode("utf-8", errors="strict")
                _require("\x00" not in key, "schema")
                pending.append((item, (*path, key)))
        elif type(value) is list:
            pending.extend((item, (*path, index)) for index, item in enumerate(value))
        else:
            _require(value is None, "schema")
    raw = canonical_json(policy)
    _require(len(raw) <= _POLICY_BYTES, "bytes")
    return json.loads(raw), raw


def _unique(rows, key):
    result = {row[key]: row for row in rows}
    _require(len(result) == len(rows), "duplicate")
    return result


def _qualification(policy, cancel_event):
    declaration = policy["platform_qualification"]
    _require(type(declaration["version"]) is int and declaration["version"] == 1, "schema")
    raw = canonical_json(declaration)
    _require(hashlib.sha256(raw).hexdigest() == policy["platform_profile_digest"], "digest")
    slots = _unique(declaration["metric_slots"], "slot_id")
    conditions = _unique(declaration["pressure_conditions"], "condition_id")
    methods = _unique(declaration["bound_methods"], "method_id")
    evidence = _unique(declaration["evidence_refs"], "evidence_id")
    for method in methods.values():
        _check_cancel(cancel_event)
        _require(set(method["evidence_ids"]) <= evidence.keys(), "schema")
    for slot in slots.values():
        _check_cancel(cancel_event)
        method = methods.get(slot["bound_method_id"])
        _require(
            method is not None
            and method["kind"] in {"complete_extrema", "qualified_growth_bound"}
            and (
                slot["metric"] not in {"cpu_throttled_basis_points", "control_latency_ms"}
                or method["kind"] == "complete_extrema"
            ),
            "schema",
        )
    for condition in conditions.values():
        _check_cancel(cancel_event)
        method = methods.get(condition["bound_method_id"])
        _require(method is not None and method["kind"] == "complete_condition_history", "schema")
    return raw, slots, conditions


def _compile_recovery(profile, policy, slots, conditions, cancel_event):
    """Check signed relations; actual non-container capacity remains unqualified."""
    recovery = profile["recovery"]
    rules = recovery["metric_rules"]
    _unique(rules, "rule_id")
    _require(
        len({(r["signal_slot"], r["scope"], r["metric"]) for r in rules}) == len(rules)
        and len(set(recovery["required_pressure_conditions"]))
        == len(recovery["required_pressure_conditions"]),
        "duplicate",
    )
    _require(
        {r["signal_slot"] for r in rules} == slots.keys()
        and set(recovery["required_pressure_conditions"]) == conditions.keys(),
        "schema",
    )
    for rule in rules:
        _check_cancel(cancel_event)
        slot = slots[rule["signal_slot"]]
        _require(all(rule[key] == slot[key] for key in ("scope", "metric")), "schema")
        metric, threshold = rule["metric"], rule["threshold"]
        if metric == "memory_bytes" and rule["scope"] == "node":
            _require(threshold > policy["node_warning_available_bytes"], "reserve")
        elif metric in {"storage_bytes", "storage_inodes", "pids"}:
            reserve, capacity = {
                "storage_bytes": ("storage_reserve_bytes", "ephemeral_bytes"),
                "storage_inodes": ("inode_reserve", "storage_inodes"),
                "pids": ("pid_reserve", "pids"),
            }[metric]
            _require(threshold > profile[reserve], "reserve")
            if rule["scope"] == "container":
                _require(threshold < profile["limits"][capacity], "reserve")
        elif metric == "cpu_throttled_basis_points":
            _require(threshold < profile["cpu_throttled_shedding_basis_points"], "watermarks")
        elif metric == "control_latency_ms":
            _require(threshold < profile["control_latency_draining_ms"], "watermarks")
    return CompiledRecovery(
        metric_rules=tuple(CompiledRecoveryRule(**rule) for rule in rules),
        required_pressure_conditions=tuple(recovery["required_pressure_conditions"]),
    )


def _ceil(numerator: int, denominator: int) -> int:
    return (numerator + denominator - 1) // denominator


def _compile_profile(
    profile: dict, response_ms: int, policy, slots, conditions, cancel_event
) -> CompiledResourceProfile:
    requests, limits = profile["requests"], profile["limits"]
    _require(
        all(requests[key] <= limits[key] for key in _DIMENSIONS)
        and requests["memory_bytes"] == limits["memory_bytes"]
        and all(
            limits[key] > 0
            for key in ("cpu_millicores", "memory_bytes", "ephemeral_bytes", "pids", "output_bytes")
        ),
        "quantities",
    )
    watermarks = profile["memory_watermarks"]
    percentages = tuple(watermarks[key] for key in _WATERMARKS)
    _require(
        all(left < right for left, right in zip(percentages[:-1], percentages[1:], strict=True)),
        "watermarks",
    )
    required_reserve = (
        _ceil(profile["max_allocation_bytes_per_second"] * response_ms, 1000)
        + profile["max_uninterruptible_allocation_bytes"]
        + profile["checkpoint_guard_bytes"]
    )
    _require(required_reserve <= _MAX, "overflow")
    memory = limits["memory_bytes"]
    reserve = profile["response_reserve_bytes"]
    _require(required_reserve <= reserve < memory, "reserve")
    recovery, warning, shedding, draining = (
        _ceil(memory * percent, 100) for percent in percentages
    )
    draining = min(draining, memory - reserve)
    _require(0 < recovery < warning < shedding < draining <= _MAX, "watermarks")
    _require(
        profile["storage_reserve_bytes"] < limits["ephemeral_bytes"]
        and profile["inode_reserve"] < limits["storage_inodes"]
        and profile["pid_reserve"] < limits["pids"]
        and profile["max_stream_bytes"] <= memory,
        "reserve",
    )
    compiled_recovery = _compile_recovery(profile, policy, slots, conditions, cancel_event)
    profile_json = canonical_json(profile)
    return CompiledResourceProfile(
        **{
            key: value
            for key, value in profile.items()
            if key not in ("requests", "limits", "memory_watermarks", "recovery")
        },
        requests=tuple((key, requests[key]) for key in _DIMENSIONS),
        limits=tuple((key, limits[key]) for key in _DIMENSIONS),
        memory_watermarks=tuple((key, watermarks[key]) for key in _WATERMARKS),
        required_reserve_bytes=required_reserve,
        recovery_usage_bytes=recovery,
        warning_usage_bytes=warning,
        shedding_usage_bytes=shedding,
        draining_usage_bytes=draining,
        profile_json=profile_json,
        profile_sha256=hashlib.sha256(profile_json).hexdigest(),
        recovery=compiled_recovery,
    )


def _compile_validated_resource_policy(
    *, policy, cancel_event: Event | None
) -> CompiledResourcePolicy:
    """Reduce an already schema-valid policy; no schema/authentication claim.

    The fixed schema hash in the fingerprint identifies this selected contract.
    Only the byte-entry prologue validates supplied schema bytes. Original
    configuration owners retain their own captured schema and authentication.
    """
    _check_cancel(cancel_event)
    try:
        policy, raw = _snapshot(policy, cancel_event)
        return _reduce(policy, raw, cancel_event)
    except (KeyError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("resource_policy_schema") from None


def _reduce(policy, raw, cancel_event):
    _require(type(policy["schema_version"]) is int and policy["schema_version"] == 2, "schema")
    _require(
        policy["memory_request_equals_limit"] is True
        and policy["unknown_reservations_held"] is True,
        "schema",
    )
    _unique(policy["workload_profiles"], "profile_id")
    _require(
        policy["local_sample_ms"] <= policy["local_stale_ms"]
        and policy["node_sample_ms"] <= policy["node_stale_ms"],
        "timing",
    )
    _require(
        policy["node_warning_available_bytes"]
        > policy["node_shedding_available_bytes"]
        > policy["node_draining_available_bytes"]
        > 0,
        "watermarks",
    )
    qualification_json, slots, conditions = _qualification(policy, cancel_event)
    response_ms = (
        max(policy["local_stale_ms"], policy["node_stale_ms"])
        + policy["visibility_loss_ms"]
        + policy["decision_latency_ms"]
        + policy["stop_latency_ms"]
    )
    profiles = []
    for profile in policy["workload_profiles"]:
        _check_cancel(cancel_event)
        profiles.append(
            _compile_profile(profile, response_ms, policy, slots, conditions, cancel_event)
        )
    fingerprint = hashlib.sha256(
        canonical_json(
            {
                "version": 1,
                "kind": "resource-policy-compilation-v1",
                "value": {
                    "policy": policy,
                    "expected_platform_profile_digest": policy["platform_profile_digest"],
                    "schema_sha256": _SCHEMA_SHA256,
                },
            }
        )
    ).hexdigest()
    _check_cancel(cancel_event)
    return CompiledResourcePolicy(
        **{
            key: value
            for key, value in policy.items()
            if key not in {"workload_profiles", "platform_qualification"}
        },
        policy_json=raw,
        policy_sha256=hashlib.sha256(raw).hexdigest(),
        input_fingerprint=fingerprint,
        profiles=tuple(profiles),
        platform_qualification_json=qualification_json,
    )


def _compile_resource_policy(
    *,
    raw_policy: bytes,
    expected_platform_profile_digest: str,
    schema_bytes: bytes,
    cancel_event: Event,
) -> CompiledResourcePolicy:
    """Validate original canonical bytes, then use the shared semantic reducer.

    Compilation observes no resource and grants no qualification or authority.
    The caller still owns original signatures and real platform evidence.
    """
    _require(type(cancel_event) is Event, "schema")
    _check_cancel(cancel_event)
    policy = _decode(raw_policy)
    _check_cancel(cancel_event)
    _validate_schema(policy, schema_bytes, cancel_event)
    _check_cancel(cancel_event)
    _require(
        type(expected_platform_profile_digest) is str
        and _DIGEST.fullmatch(expected_platform_profile_digest) is not None
        and policy["platform_profile_digest"] == expected_platform_profile_digest,
        "digest",
    )
    return _compile_validated_resource_policy(policy=policy, cancel_event=cancel_event)
