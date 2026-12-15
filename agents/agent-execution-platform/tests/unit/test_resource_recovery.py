"""Synthetic correspondence fixtures authenticate no runtime owner or receipt."""

import ast
import copy
import dataclasses
import hashlib
import inspect
import json
from pathlib import Path
from threading import Event

import pytest

from ai_support import resource_coverage as c3
from ai_support import resource_observation_candidates as c2
from ai_support import resource_policy as c1
from ai_support import resource_recovery as recovery
from ai_support.contracts import canonical_json
from ai_support.resource_contract import load_resource_contract_schema

ROOT = Path(__file__).resolve().parents[2]
MAX = 2**53 - 1
STAMP = "2026-01-01T00:00:00.400000Z"
HASH = "a" * 64


def sha(value):
    return hashlib.sha256(value).hexdigest()


def projection(value):
    # Independent named-field oracle, never the implementation's projection.
    if dataclasses.is_dataclass(value):
        return {f.name: projection(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if type(value) is bytes:
        return {"json": json.loads(value), "sha256": sha(value)}
    if type(value) is tuple:
        return [projection(item) for item in value]
    return value


def key_order(key):
    return canonical_json(dataclasses.asdict(key))


def seal(reg, **changes):
    reg = dataclasses.replace(reg, **changes)
    body = projection(reg)
    del body["registration_sha256"]
    return dataclasses.replace(reg, registration_sha256=sha(canonical_json(body)))


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


def policy_body():
    value = json.loads((ROOT / "docs/contracts/fixtures/resources.json").read_bytes())["policy"]
    profile = value["workload_profiles"][0]
    value["workload_profiles"] = [profile]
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
    profile.update(
        requests={**limits, "cpu_millicores": 500},
        limits=limits,
        response_reserve_bytes=1500,
        max_allocation_bytes_per_second=100,
        max_uninterruptible_allocation_bytes=100,
        checkpoint_guard_bytes=200,
        storage_reserve_bytes=1000,
        inode_reserve=10,
        pid_reserve=5,
        max_queue_items=7,
        max_stream_bytes=3000,
        control_latency_draining_ms=301,
        pressure_window_ms=2000,
    )
    thresholds = {
        "memory-container": None,
        "memory-ancestor": None,
        "memory-node": 30001,
        "storage-container": 1001,
        "storage-volume": 1001,
        "inodes-container": 11,
        "pids-container": 6,
        "cpu-container": 1000,
        "latency-container": 300,
    }
    for rule in profile["recovery"]["metric_rules"]:
        rule["threshold"] = thresholds[rule["signal_slot"]]
    value.update(
        local_sample_ms=100,
        node_sample_ms=200,
        local_stale_ms=1000,
        node_stale_ms=2000,
        decision_latency_ms=100,
        stop_latency_ms=200,
        visibility_loss_ms=300,
        recovery_stable_ms=400,
        max_clock_skew_ms=0,
        node_warning_available_bytes=30000,
        node_shedding_available_bytes=20000,
        node_draining_available_bytes=10000,
    )
    return value


def compile_body(value, schema):
    value = copy.deepcopy(value)
    value["platform_profile_digest"] = sha(canonical_json(value["platform_qualification"]))
    return c1._compile_resource_policy(
        raw_policy=canonical_json(value),
        expected_platform_profile_digest=value["platform_profile_digest"],
        schema_bytes=schema,
        cancel_event=Event(),
    )


def binding():
    return {
        "tenant_id": "tenant",
        "case_id": None,
        "generation": None,
        "task_id": "task",
        "objective_revision": 1,
        "execution_epoch": 1,
        "recovery_generation": "recovery",
        "principal_id": "principal",
        "audience_id": "audience",
        "application_project_id": "project",
        "project_authorization_revision": 1,
        "run_id": "run",
    }


def metric_interval(key, start=0, end=400, receive=400, sequence=1):
    finite, usage, available = {
        "memory-container": (10000, 5000, 5000),
        "memory-ancestor": (20000, 10000, 10000),
        "memory-node": (100000, 40000, 50000),
        "storage-container": (20000, 18000, 2000),
        "storage-volume": (20000, 18000, 2000),
        "inodes-container": (500, 480, 20),
        "pids-container": (100, 90, 10),
        "cpu-container": (None, 500, None),
        "latency-container": (None, 100, None),
    }[key.signal_slot]
    obs = {
        "observation_id": key.signal_slot + "-observation-" + str(sequence),
        "source_id": key.source_id,
        "source_incarnation": key.source_incarnation,
        "sequence": sequence,
        "source_kind": key.source_kind,
        "resource_binding_id": "resource",
        "scope": key.scope,
        "scope_uid": key.scope_uid,
        "resource_generation": 1,
        "metric": key.metric,
        "unit": key.unit,
        "observed_at": STAMP,
        "interval_ms": 400,
        "completeness": "complete",
        "usage": usage,
        "limit": finite,
        "available": available,
    }
    usage_metric = key.signal_slot in (
        "memory-container",
        "memory-ancestor",
        "cpu-container",
        "latency-container",
    )
    raw = canonical_json(obs)
    return c3.RecoveryInterval(
        key=key,
        observation_json=raw,
        observation_sha256=sha(raw),
        ingestion_receipt_id="ingestion",
        first_received_at=STAMP,
        first_received_monotonic_ms=receive,
        receive_clock_id="clock",
        covered_start_ms=start,
        covered_end_ms=end,
        max_usage=usage if usage_metric else None,
        min_available=None if usage_metric else available,
        effective_limit=None if key.signal_slot == "memory-node" else finite,
        complete=True,
        bound_method="complete_extrema",
        bound_receipt_id="bound",
        bound_receipt_sha256=HASH,
    )


def make_case(schema, body=None):
    policy = compile_body(policy_body() if body is None else body, schema)
    profile = policy.profiles[0]
    declared = json.loads(policy.platform_qualification_json)
    keys = tuple(
        sorted(
            (
                c3.RecoveryMetricKey(
                    rule_id="recover-" + slot["slot_id"],
                    signal_slot=slot["slot_id"],
                    source_id=slot["slot_id"],
                    source_incarnation="incarnation",
                    source_kind="trusted_node_adapter",
                    scope=slot["scope"],
                    scope_uid=slot["scope"] + "-uid",
                    metric=slot["metric"],
                    unit=slot["unit"],
                )
                for slot in declared["metric_slots"]
            ),
            key=key_order,
        )
    )
    condition = c3.RecoveryConditionKey(
        condition_id="node-pressure",
        source_id="memory-node",
        source_incarnation="incarnation",
        source_kind="trusted_node_adapter",
        scope="node",
        scope_uid="node-uid",
        semantics_sha256="c" * 64,
    )
    reg = seal(
        c3.RecoveryRegistration(
            binding_json=canonical_json(binding()),
            resource_binding_id="resource",
            runtime_binding_id="runtime",
            resource_generation=1,
            policy_sha256=policy.policy_sha256,
            profile_id=profile.profile_id,
            profile_sha256=profile.profile_sha256,
            platform_profile_digest=policy.platform_profile_digest,
            registration_sha256=HASH,
            receive_clock_id="clock",
            metric_keys=keys,
            condition_keys=(condition,),
            qualification_receipt_id="qualification",
            qualification_receipt_sha256=HASH,
        )
    )
    decision = {
        "decision_id": "decision",
        "revision": 1,
        "binding": binding(),
        "resource_generation": 1,
        "policy_digest": policy.policy_sha256,
        "profile_id": profile.profile_id,
        "runtime_binding_id": "runtime",
        "reservation_ids": ["reservation"],
        "observation_ids": [],
        "state": "warning",
        "reason_codes": ["memory_pressure"],
        "allowed_work_classes": ["checkpoint"],
        "expires_at": "2027-01-01T00:00:00Z",
        "stop_deadline": None,
        "containment_state": "running",
    }
    reservation = {
        "reservation_id": "reservation",
        "run_id": "run",
        "task_group_id": "group",
        "parent_reservation_id": "parent",
        "lease_epoch": 1,
        "resource_class": "memory_bytes",
        "reserved": 10000,
        "consumed": 5000,
        "uncertain": 0,
        "state": "active",
        "binding": binding(),
        "resource_generation": 1,
        "profile_id": profile.profile_id,
        "policy_digest": policy.policy_sha256,
        "creation_intent_id": "creation",
        "runtime_binding_id": "runtime",
        "release_reason": None,
        "release_receipt_id": None,
        "resource_scope": "runtime",
        "scope_binding_id": "runtime",
    }
    evidence = recovery.RecoveryEvidence(
        authority=recovery.RecoveryAuthority(
            authorization_revision=1,
            binding_sha256=sha(reg.binding_json),
            current_status="current",
            lease_continuity="continuous",
            lease_epoch=1,
            lease_expires_monotonic_ms=10000,
            lease_id="lease",
            receipt_id="authority",
            receipt_sha256=HASH,
        ),
        containment=recovery.RecoveryContainment(
            predecessor_fence_status="proven",
            receipt_id="containment",
            receipt_sha256=HASH,
            resource_generation=1,
            runtime_binding_id="runtime",
            state="running",
        ),
        condition_intervals=(
            c3.RecoveryConditionInterval(
                key=condition,
                sequence=1,
                source_evidence_sha256=HASH,
                ingestion_receipt_id="ingestion",
                first_received_at=STAMP,
                first_received_monotonic_ms=400,
                receive_clock_id="clock",
                covered_start_ms=0,
                covered_end_ms=400,
                status="clear",
                bound_receipt_id="condition-bound",
                bound_receipt_sha256=HASH,
            ),
        ),
        decision_json=canonical_json(decision),
        evaluation_id="evaluation-1",
        intervals=tuple(metric_interval(key) for key in keys),
        owner_receipt_id="owner",
        owner_receipt_sha256=HASH,
        reservation_records=(canonical_json(reservation),),
        reservation_snapshot_complete=True,
        stop=None,
    )
    return dict(
        policy=policy,
        registration=reg,
        prior=None,
        evidence=evidence,
        now=recovery.RecoveryNow(monotonic_ms=400, receive_clock_id="clock", utc=STAMP),
        schema_bytes=schema,
        cancel_event=Event(),
    )


@pytest.fixture
def case(schema_bytes):
    return make_case(schema_bytes)


def evaluate(case, **changes):
    return recovery._evaluate_resource_recovery(**(case | changes))


def edit_evidence(case, **changes):
    return case | {"evidence": dataclasses.replace(case["evidence"], **changes)}


def edit_decision(case, **changes):
    return edit_evidence(
        case, decision_json=canonical_json(json.loads(case["evidence"].decision_json) | changes)
    )


def edit_authority(case, **changes):
    return edit_evidence(case, authority=dataclasses.replace(case["evidence"].authority, **changes))


def edit_containment(case, **changes):
    case = edit_evidence(
        case, containment=dataclasses.replace(case["evidence"].containment, **changes)
    )
    return edit_decision(case, containment_state=case["evidence"].containment.state)


def edit_reservation(case, **changes):
    body = json.loads(case["evidence"].reservation_records[0]) | changes
    return edit_evidence(case, reservation_records=(canonical_json(body),))


def change_interval(interval, *, observation=None, sequence=None, **changes):
    body = json.loads(interval.observation_json)
    if observation:
        body.update(observation)
    if sequence is not None:
        body["sequence"] = sequence
        body["observation_id"] = interval.key.signal_slot + "-observation-" + str(sequence)
    raw = canonical_json(body)
    return dataclasses.replace(
        interval, observation_json=raw, observation_sha256=sha(raw), **changes
    )


def with_metrics(case, *intervals):
    return edit_evidence(
        case,
        intervals=tuple(
            sorted(
                intervals,
                key=lambda i: (key_order(i.key), json.loads(i.observation_json)["sequence"]),
            )
        ),
    )


def one_metric(case, slot="memory-container", **changes):
    return with_metrics(
        case,
        *(
            change_interval(i, **changes) if i.key.signal_slot == slot else i
            for i in case["evidence"].intervals
        ),
    )


def next_case(case, prior, *, now=800, start=400, end=800, sequence=2):
    case = with_metrics(
        case,
        *(
            change_interval(
                i,
                sequence=sequence,
                covered_start_ms=start,
                covered_end_ms=end,
                first_received_monotonic_ms=now,
            )
            for i in case["evidence"].intervals
        ),
    )
    case = edit_evidence(
        case,
        evaluation_id="evaluation-" + str(sequence),
        condition_intervals=tuple(
            dataclasses.replace(
                i,
                sequence=sequence,
                covered_start_ms=start,
                covered_end_ms=end,
                first_received_monotonic_ms=now,
            )
            for i in case["evidence"].condition_intervals
        ),
    )
    return case | {"prior": prior, "now": dataclasses.replace(case["now"], monotonic_ms=now)}


def test_complete_actual_records_and_independent_fingerprint_history(case):
    before = projection(
        tuple(case[k] for k in ("policy", "registration", "prior", "evidence", "now"))
    )
    result = evaluate(case)
    assert result.disposition == "eligible" and result.eligible_mode == "same_epoch_owner_recheck"
    assert (result.evidence_start_ms, result.evidence_end_ms) == (0, 400)
    assert result.reason_codes == ("same_epoch_eligible",)
    assert result.required_owner_actions == (
        "refresh_current_authority_and_lease",
        "verify_reservation_snapshot",
        "persist_candidate_cas",
        "recheck_before_dispatch",
    )
    assert result.expected_prior_revision == 0 and result.next_state.revision == 1
    value = {k: projection(case[k]) for k in ("policy", "registration", "prior", "evidence", "now")}
    value["schema_sha256"] = sha(case["schema_bytes"])
    expected = sha(
        canonical_json({"kind": "resource-recovery-candidate-v1", "version": 1, "value": value})
    )
    assert result.input_fingerprint == expected == result.next_state.last_input_fingerprint
    state = projection(result.next_state)
    del state["history_sha256"]
    assert result.next_state.history_sha256 == sha(
        canonical_json(
            {
                "kind": "resource-recovery-history-v1",
                "prior_history_sha256": None,
                "input_fingerprint": expected,
                "next_state": state,
            }
        )
    )
    assert before == projection(
        tuple(case[k] for k in ("policy", "registration", "prior", "evidence", "now"))
    )
    assert evaluate(case) == result
    for name in ("dispatch_allowed", "qualified_for_runtime", "release_reservations"):
        assert getattr(result, name) is False
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(result, name, True)
        with pytest.raises(ValueError, match="init=False"):
            dataclasses.replace(result, **{name: True})


def test_exact_api_identity_immutability_and_no_effect_imports():
    signature = inspect.signature(recovery._evaluate_resource_recovery)
    assert tuple(signature.parameters) == (
        "policy",
        "registration",
        "prior",
        "evidence",
        "now",
        "schema_bytes",
        "cancel_event",
    )
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in signature.parameters.values())
    for name in (
        "RecoveryRegistration",
        "RecoveryMetricKey",
        "RecoveryConditionKey",
        "RecoveryInterval",
        "RecoveryConditionInterval",
    ):
        assert getattr(recovery, name) is getattr(c3, name)
    assert recovery.CompiledResourcePolicy is c1.CompiledResourcePolicy
    for name in (
        "RecoveryAuthority",
        "RecoveryContainment",
        "RecoveryEvidence",
        "RecoveryNow",
        "RecoveryState",
        "RecoveryStop",
        "RecoveryWindow",
        "RecoveryCandidate",
    ):
        cls = getattr(recovery, name)
        assert cls.__dataclass_params__.frozen and not cls.__dataclass_params__.repr
        assert "__slots__" in cls.__dict__ and all(f.kw_only for f in dataclasses.fields(cls))
    tree = ast.parse(inspect.getsource(recovery))
    imports = {n.module for n in ast.walk(tree) if type(n) is ast.ImportFrom}
    imports |= {a.name for n in ast.walk(tree) if type(n) is ast.Import for a in n.names}
    assert not imports & {"os", "sys", "time", "socket", "subprocess", "pathlib", "requests"}
    assert "ContractRegistry" not in inspect.getsource(recovery)


@pytest.mark.parametrize(
    "slot,field,equal,safe",
    [
        ("memory-container", "max_usage", 6000, 5999),
        ("memory-ancestor", "max_usage", 12000, 11999),
        ("memory-node", "min_available", 30001, 30002),
        ("storage-container", "min_available", 1001, 1002),
        ("storage-volume", "min_available", 1001, 1002),
        ("inodes-container", "min_available", 11, 12),
        ("pids-container", "min_available", 6, 7),
        ("cpu-container", "max_usage", 1000, 999),
        ("latency-container", "max_usage", 300, 299),
    ],
)
def test_independent_strict_threshold_vectors(case, slot, field, equal, safe):
    assert evaluate(one_metric(case, slot, **{field: equal})).disposition == "unsafe"
    assert evaluate(one_metric(case, slot, **{field: safe})).disposition == "eligible"


def test_nondivisible_percentage_and_reserve_equality_are_strict(schema_bytes):
    body = policy_body()
    profile = body["workload_profiles"][0]
    profile["limits"]["memory_bytes"] = profile["requests"]["memory_bytes"] = 10001
    case = make_case(schema_bytes, body)
    case = one_metric(
        case, effective_limit=10001, observation={"limit": 10001, "usage": 5000, "available": 5001}
    )
    assert evaluate(one_metric(case, max_usage=6000)).disposition == "eligible"
    assert evaluate(one_metric(case, max_usage=6001)).disposition == "unsafe"
    case = one_metric(
        case,
        "memory-ancestor",
        effective_limit=3000,
        observation={"limit": 3000, "usage": 1000, "available": 2000},
    )
    assert evaluate(one_metric(case, "memory-ancestor", max_usage=1500)).disposition == "unsafe"
    assert evaluate(one_metric(case, "memory-ancestor", max_usage=1499)).disposition == "eligible"


@pytest.mark.parametrize("end,expected", [(399, "collecting"), (400, "eligible")])
def test_stability_duration_exact_boundary(case, end, expected):
    assert evaluate(next_case(case, None, now=400, start=0, end=end)).disposition == expected


def test_common_window_is_all_key_intersection_not_elapsed_time(case):
    case = one_metric(case, "storage-volume", covered_start_ms=1)
    result = evaluate(case)
    assert result.disposition == "collecting"
    assert (result.evidence_start_ms, result.evidence_end_ms) == (1, 400)
    assert (
        evaluate(case, now=dataclasses.replace(case["now"], monotonic_ms=500)).disposition
        == "collecting"
    )
    case = one_metric(case, "storage-volume", covered_start_ms=300)
    case = one_metric(case, "memory-ancestor", covered_end_ms=200)
    result = evaluate(case)
    assert result.disposition == "unknown" and "coverage_gap" in result.reason_codes
    assert result.evidence_start_ms is result.evidence_end_ms is None


@pytest.mark.parametrize(
    "start,expected_start,expected",
    [(399, 0, "eligible"), (400, 0, "eligible"), (401, 401, "collecting")],
)
def test_overlap_adjacency_and_one_ms_hole(case, start, expected_start, expected):
    result = evaluate(next_case(case, evaluate(case).next_state, start=start))
    assert result.disposition == expected
    assert (result.evidence_start_ms, result.evidence_end_ms) == (expected_start, 800)


def test_unsafe_to_safe_same_call_uses_only_post_unsafe_suffix(case):
    target = next(i for i in case["evidence"].intervals if i.key.signal_slot == "memory-container")
    unsafe = change_interval(target, max_usage=7000, covered_end_ms=100)
    safe = change_interval(target, sequence=2, covered_start_ms=0)
    case = with_metrics(
        case, *(i for i in case["evidence"].intervals if i is not target), unsafe, safe
    )
    result = evaluate(case)
    assert result.disposition == "collecting" and result.reason_codes == ("stable_window_pending",)
    assert (result.evidence_start_ms, result.evidence_end_ms) == (100, 400)
    assert (
        result.input_fingerprint
        != evaluate(
            with_metrics(case, *(i for i in case["evidence"].intervals if i is not unsafe))
        ).input_fingerprint
    )


def test_missing_then_new_safe_clips_to_last_evaluation(case):
    first = evaluate(case).next_state
    missing = edit_evidence(case, evaluation_id="missing", intervals=())
    cleared = evaluate(missing, prior=first).next_state
    assert all(w.safe_start_ms is None and w.last_sequence == 1 for w in cleared.metric_windows)
    result = evaluate(next_case(case, cleared, now=700, start=0, end=700))
    assert result.disposition == "collecting"
    assert (result.evidence_start_ms, result.evidence_end_ms) == (400, 700)


@pytest.mark.parametrize("age,expected", [(1000, "eligible"), (1001, "unknown")])
def test_local_freshness_boundary(case, age, expected):
    result = evaluate(case, now=dataclasses.replace(case["now"], monotonic_ms=400 + age))
    assert result.disposition == expected
    assert ("evidence_stale" in result.reason_codes) == (age == 1001)


def test_original_endpoint_cannot_be_refreshed_by_receive_pin(case):
    case = one_metric(case, first_received_monotonic_ms=1401)
    result = evaluate(case, now=dataclasses.replace(case["now"], monotonic_ms=1401))
    assert result.disposition == "unknown" and "evidence_stale" in result.reason_codes


@pytest.mark.parametrize("slot", ["memory-ancestor", "memory-node", "storage-volume"])
def test_missing_each_physical_scope_blocks_coverage(case, slot):
    case = with_metrics(case, *(i for i in case["evidence"].intervals if i.key.signal_slot != slot))
    result = evaluate(case)
    assert result.disposition == "unknown" and "evidence_missing" in result.reason_codes


@pytest.mark.parametrize(
    "status,expected,reason",
    [("present", "unsafe", "pressure_present"), ("unknown", "unknown", "evidence_incomplete")],
)
def test_pressure_condition_and_unsafe_precedence_over_missing(case, status, expected, reason):
    condition = dataclasses.replace(case["evidence"].condition_intervals[0], status=status)
    result = evaluate(edit_evidence(case, condition_intervals=(condition,), intervals=()))
    assert result.disposition == expected
    assert reason in result.reason_codes and "evidence_missing" in result.reason_codes


def test_metric_unsafe_dominates_missing_condition(case):
    result = evaluate(edit_evidence(one_metric(case, max_usage=7000), condition_intervals=()))
    assert result.disposition == "unsafe"
    assert result.reason_codes == ("evidence_missing", "metric_unsafe")


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"max_usage": None}, "schema"),
        ({"min_available": 1}, "schema"),
        ({"max_usage": 10001}, "schema"),
        ({"effective_limit": None}, "schema"),
        ({"effective_limit": 9999}, "identity"),
        ({"complete": 1}, "shape"),
        ({"covered_start_ms": 400}, "clock"),
        ({"covered_end_ms": 401}, "clock"),
        ({"first_received_monotonic_ms": 401}, "clock"),
        ({"receive_clock_id": "other"}, "clock"),
        ({"bound_method": "endpoint"}, "shape"),
        ({"first_received_at": "2026-01-01T00:00:00-01:00"}, "clock"),
    ],
)
def test_interval_shape_extrema_and_clock_fail_fast(case, changes, code):
    with pytest.raises(ValueError, match="^resource_recovery_" + code + "$"):
        evaluate(one_metric(case, **changes))


@pytest.mark.parametrize(
    "change",
    [
        {"bound_receipt_id": "other"},
        {"bound_receipt_sha256": "b" * 64},
        {"covered_start_ms": 1},
        {"first_received_monotonic_ms": 401},
        {"max_usage": 4999},
        {"ingestion_receipt_id": "other"},
    ],
)
def test_full_interval_replay_identity_rejects_conflicts(case, change):
    prior = evaluate(case).next_state
    later = edit_evidence(one_metric(case, **change), evaluation_id="later")
    later["now"] = dataclasses.replace(case["now"], monotonic_ms=401)
    with pytest.raises(ValueError, match="^resource_recovery_sequence$"):
        evaluate(later, prior=prior)


def test_exact_replay_never_extends_or_reconstructs_cleared_window(case):
    prior = evaluate(case).next_state
    replay = edit_evidence(case, evaluation_id="replay")
    result = evaluate(replay, prior=prior, now=dataclasses.replace(case["now"], monotonic_ms=500))
    assert (result.evidence_start_ms, result.evidence_end_ms) == (0, 400)
    cleared = evaluate(edit_evidence(replay, intervals=()), prior=prior).next_state
    result = evaluate(edit_evidence(case, evaluation_id="again"), prior=cleared)
    assert result.disposition == "unknown" and "coverage_gap" in result.reason_codes


def test_lower_unrecognized_sequence_stays_unusable_after_later_safe(case):
    initial = next_case(case, None, now=400, start=0, end=400, sequence=10)
    prior = evaluate(initial).next_state
    later = next_case(case, prior, now=800, sequence=11)
    old = case["evidence"].intervals[0]
    later = with_metrics(later, *later["evidence"].intervals, old)
    result = evaluate(later)
    assert result.disposition == "unknown" and "sequence_unresolved" in result.reason_codes
    window = next(w for w in result.next_state.metric_windows if w.key == old.key)
    assert window.last_sequence == 11 and window.safe_start_ms is None


def test_numeric_sequence_order_two_before_ten_and_duplicate_controls(case):
    item = case["evidence"].intervals[0]
    other = tuple(i for i in case["evidence"].intervals if i is not item)
    second, tenth = change_interval(item, sequence=2), change_interval(item, sequence=10)
    good = with_metrics(case, *other, second, tenth)
    assert evaluate(good).disposition == "eligible"
    with pytest.raises(ValueError, match="^resource_recovery_duplicate$"):
        evaluate(with_metrics(case, *other, second, second))
    rows = list(good["evidence"].intervals)
    a, b = rows.index(second), rows.index(tenth)
    rows[a], rows[b] = rows[b], rows[a]
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(edit_evidence(good, intervals=tuple(rows)))


def test_evaluation_id_reuse_refuses_but_original_prior_replay_is_deterministic(case):
    prior = evaluate(case).next_state
    with pytest.raises(ValueError, match="^resource_recovery_sequence$"):
        evaluate(case, prior=prior)
    later = next_case(case, prior)
    assert evaluate(later) == evaluate(later)


def test_changed_limit_is_detected_after_cleared_suffix(case):
    prior = evaluate(case).next_state
    cleared = evaluate(
        edit_evidence(case, evaluation_id="missing", intervals=()), prior=prior
    ).next_state
    later = one_metric(
        next_case(case, cleared),
        "memory-ancestor",
        effective_limit=21000,
        observation={"limit": 21000, "usage": 10000, "available": 11000},
    )
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(later)


@pytest.mark.parametrize("state", ["draining", "suspended"])
def test_severe_lineage_stays_new_epoch_even_after_ordinary_decision(case, state):
    severe = edit_containment(edit_decision(case, state=state), state="quiescent")
    first = evaluate(severe)
    assert first.eligible_mode == "new_epoch_owner_recheck"
    result = evaluate(next_case(edit_decision(severe, state="warning"), first.next_state))
    assert result.next_state.origin_restriction == state
    assert result.next_state.same_epoch_disqualified and not result.next_state.lease_ever_lost
    assert result.eligible_mode == "new_epoch_owner_recheck"


def test_unknown_lease_is_sticky_without_inventing_factual_loss(case):
    unknown = edit_containment(edit_authority(case, lease_continuity="unknown"), state="quiescent")
    first = evaluate(unknown)
    assert first.eligible_mode == "new_epoch_owner_recheck"
    assert first.next_state.same_epoch_disqualified and not first.next_state.lease_ever_lost
    result = evaluate(
        next_case(edit_authority(unknown, lease_continuity="continuous"), first.next_state)
    )
    assert (
        result.eligible_mode == "new_epoch_owner_recheck" and not result.next_state.lease_ever_lost
    )


def test_normal_no_prior_and_prior_preservation(case):
    normal = edit_decision(case, state="normal")
    first = evaluate(normal)
    assert first.disposition == "unknown" and first.next_state is None
    assert "not_recovery_state" in first.reason_codes
    assert "persist_candidate_cas" not in first.required_owner_actions
    severe = evaluate(edit_containment(edit_decision(case, state="draining"), state="quiescent"))
    result = evaluate(edit_evidence(normal, evaluation_id="normal-after"), prior=severe.next_state)
    assert result.next_state.origin_restriction == "draining"
    assert result.next_state.same_epoch_disqualified
    assert all(w.safe_start_ms is None for w in result.next_state.metric_windows)


@pytest.mark.parametrize(
    "field,value",
    [
        ("registration_sha256", "b" * 64),
        ("binding_sha256", "b" * 64),
        ("resource_generation", 2),
        ("policy_sha256", "b" * 64),
        ("profile_sha256", "b" * 64),
        ("receive_clock_id", "old-clock"),
    ],
)
def test_prior_identity_change_never_relabels_state(case, field, value):
    prior = dataclasses.replace(evaluate(case).next_state, **{field: value})
    result = evaluate(edit_evidence(case, evaluation_id="new"), prior=prior)
    assert result.disposition == "unknown" and result.next_state is None
    assert result.expected_prior_revision == 1 and "identity_changed" in result.reason_codes
    assert ("clock_unresolved" in result.reason_codes) == (field == "receive_clock_id")


def stop(deadline=900, utc="2026-01-01T00:00:00.900000Z", **changes):
    return recovery.RecoveryStop(
        **(
            dict(
                deadline_monotonic_ms=deadline,
                deadline_utc=utc,
                origin_decision_id="decision",
                origin_revision=1,
                receive_clock_id="clock",
                translation_receipt_id=None,
                translation_receipt_sha256=None,
            )
            | changes
        )
    )


def with_stop(case, value):
    return edit_evidence(edit_decision(case, stop_deadline=value.deadline_utc), stop=value)


def test_future_stop_preserved_without_disqualifying_same_epoch(case):
    original = stop()
    result = evaluate(with_stop(case, original))
    assert result.eligible_mode == "same_epoch_owner_recheck"
    assert not result.next_state.same_epoch_disqualified and result.preserved_stop is original
    assert result.required_owner_actions[0] == "preserve_stop_deadline"
    later = next_case(with_stop(case, stop(1000, "2026-01-01T00:00:01Z")), result.next_state)
    assert evaluate(later).preserved_stop is original
    earlier = stop(850, "2026-01-01T00:00:00.850000Z")
    assert evaluate(with_stop(later, earlier)).preserved_stop is earlier
    absent = edit_evidence(edit_decision(later, stop_deadline=None), stop=None)
    assert evaluate(absent).preserved_stop is original


def test_stop_ordering_origin_and_missing_translation(case):
    prior = evaluate(with_stop(case, stop())).next_state
    later = next_case(case, prior)
    for invalid in (stop(800, "2026-01-01T00:00:01Z"), stop(origin_decision_id="different")):
        with pytest.raises(ValueError, match="^resource_recovery_(clock|identity)$"):
            evaluate(with_stop(later, invalid))
    for untranslatable in (stop(None), stop(receive_clock_id="old-clock")):
        result = evaluate(edit_containment(with_stop(later, untranslatable), state="quiescent"))
        assert result.disposition == "unknown" and "deadline_untranslated" in result.reason_codes
        assert result.preserved_stop is prior.stop


def test_stop_expiry_equality_new_epoch_requires_quiescence(case):
    case = with_stop(case, stop(400, STAMP))
    result = evaluate(case)
    assert result.disposition == "unknown" and "deadline_expired" in result.reason_codes
    result = evaluate(edit_containment(case, state="quiescent"))
    assert result.eligible_mode == "new_epoch_owner_recheck"
    assert result.preserved_stop.deadline_monotonic_ms == 400
    assert "obtain_initiating_user_resume" in result.required_owner_actions


@pytest.mark.parametrize("status", ["expired", "unknown"])
def test_current_authority_blocks_both_modes(case, status):
    case = edit_authority(case, current_status=status)
    assert evaluate(case).disposition == "unknown"
    severe = edit_containment(edit_decision(case, state="draining"), state="quiescent")
    assert evaluate(severe).disposition == "unknown"


def test_decision_expiry_separate_from_lost_old_lease(case):
    result = evaluate(edit_decision(case, expires_at=STAMP))
    assert result.reason_codes == ("authority_expired",)
    result = evaluate(
        edit_containment(edit_authority(case, lease_expires_monotonic_ms=400), state="quiescent")
    )
    assert result.eligible_mode == "new_epoch_owner_recheck"
    assert (
        result.reason_codes == ("lease_lost", "new_epoch_eligible")
        and result.next_state.lease_ever_lost
    )


@pytest.mark.parametrize("state", ["stopping", "quiescent", "unknown"])
def test_same_epoch_containment_requires_running(case, state):
    result = evaluate(edit_containment(case, state=state))
    assert result.disposition == "unknown" and "containment_unresolved" in result.reason_codes


@pytest.mark.parametrize("state", ["reserved", "unknown", "released"])
def test_reservations_held_but_unresolved_states_block(case, state):
    changes = {"state": state}
    if state == "released":
        changes.update(release_reason="quiescent", release_receipt_id="release")
    result = evaluate(edit_reservation(case, **changes))
    assert result.disposition == "unknown" and "reservation_unresolved" in result.reason_codes


@pytest.mark.parametrize("changes", [{"uncertain": 1}, {"runtime_binding_id": None}])
def test_reservation_uncertainty_and_null_runtime(case, changes):
    assert "reservation_unresolved" in evaluate(edit_reservation(case, **changes)).reason_codes


def test_reservation_complete_exact_set_and_conservation(case):
    assert (
        "reservation_unresolved"
        in evaluate(edit_evidence(case, reservation_records=())).reason_codes
    )
    assert (
        "reservation_unresolved"
        in evaluate(edit_evidence(case, reservation_snapshot_complete=False)).reason_codes
    )
    with pytest.raises(ValueError, match="^resource_recovery_schema$"):
        evaluate(edit_reservation(case, consumed=10000, uncertain=1))
    with pytest.raises(ValueError, match="^resource_recovery_duplicate$"):
        evaluate(edit_evidence(case, reservation_records=case["evidence"].reservation_records * 2))
    assert evaluate(edit_reservation(case, state="draining")).disposition == "eligible"


@pytest.mark.parametrize(
    "field,value",
    [
        ("run_id", "foreign"),
        ("lease_epoch", 2),
        ("resource_generation", 2),
        ("profile_id", "foreign"),
        ("policy_digest", "b" * 64),
        ("runtime_binding_id", "foreign"),
    ],
)
def test_reservation_identity_is_never_an_unknown_fallback(case, field, value):
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(edit_reservation(case, **{field: value}))


def test_full_binding_including_nullable_fields_is_joined(case):
    foreign = binding() | {"case_id": "case", "generation": 1}
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(edit_decision(case, binding=foreign))
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(edit_reservation(case, binding=binding() | {"audience_id": "other"}))


def test_complete_validation_after_normal_or_known_missing(case):
    malformed = one_metric(case, "storage-volume", min_available=MAX)
    for candidate in (
        edit_decision(malformed, state="normal"),
        edit_evidence(malformed, condition_intervals=()),
    ):
        with pytest.raises(ValueError, match="^resource_recovery_schema$"):
            evaluate(candidate)


def test_no_caller_metaclass_or_event_callbacks(case):
    markers = []

    class Meta(type):
        def __eq__(cls, other):
            markers.append("equality")
            return False

        def __hash__(cls):
            markers.append("hash")
            return 0

    class Foreign(metaclass=Meta):
        def __getattribute__(self, name):
            markers.append("attribute")
            return None

    for argument in ("policy", "registration", "prior", "evidence", "now", "cancel_event"):
        with pytest.raises(ValueError, match="^resource_recovery_shape$"):
            evaluate(case, **{argument: Foreign()})
    event = Event()
    event.is_set = lambda: markers.append("event")
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event)
    assert markers == []


@pytest.mark.parametrize(
    "base,value,field",
    [
        (str, "receipt", "owner_receipt_id"),
        (bytes, b"{}", "decision_json"),
        (tuple, (), "intervals"),
        (int, 1, "reservation_snapshot_complete"),
    ],
)
def test_native_subclasses_refuse_without_hooks(case, base, value, field):
    markers = []

    class Foreign(base):
        def __iter__(self):
            markers.append("iter")
            return iter(())

        def __str__(self):
            markers.append("str")
            return "hidden"

        def __repr__(self):
            markers.append("repr")
            return "hidden"

    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(edit_evidence(case, **{field: Foreign(value)}))
    assert markers == []


@pytest.mark.parametrize(
    "raw,code",
    [
        (b"\xff", "json"),
        (b'{"x":1,"x":2}', "json"),
        (b"{ }", "canonical"),
        (b"{}", "schema"),
        (b"x" * (1024 * 1024 + 1), "bytes"),
        (b"[" * 34 + b"0" + b"]" * 34, "json"),
    ],
)
def test_wire_documents_fail_with_fixed_diagnostics(case, raw, code):
    with pytest.raises(ValueError, match="^resource_recovery_" + code + "$"):
        evaluate(edit_evidence(case, decision_json=raw))


def test_recompile_rejects_tampered_derived_policy_and_fixed_flags(case):
    profile = case["policy"].profiles[0]
    for modified in (
        dataclasses.replace(profile, recovery_usage_bytes=6001),
        dataclasses.replace(profile, response_reserve_bytes=1499),
    ):
        with pytest.raises(ValueError, match="^resource_recovery_identity$"):
            evaluate(case, policy=dataclasses.replace(case["policy"], profiles=(modified,)))
    corrupt = dataclasses.replace(case["policy"])
    object.__setattr__(corrupt, "qualified_for_runtime", True)
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(case, policy=corrupt)


def test_cancellation_before_work_and_inside_original_compiler(case, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
        evaluate(case, cancel_event=event)
    original = c1._compile_resource_policy

    def cancel_compiler(**kwargs):
        assert kwargs["cancel_event"] is case["cancel_event"]
        kwargs["cancel_event"].set()
        return original(**kwargs)

    monkeypatch.setattr(recovery, "_compile_resource_policy", cancel_compiler)
    with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
        evaluate(case)


@pytest.mark.parametrize("fault", [RuntimeError("unrelated"), ValueError("unrelated")])
def test_unrelated_original_owner_faults_are_not_normalized(case, monkeypatch, fault):
    def broken(**_):
        raise fault

    monkeypatch.setattr(recovery, "_compile_resource_policy", broken)
    with pytest.raises(type(fault), match="^unrelated$"):
        evaluate(case)


def test_actual_c1_c2_c3_six_metric_composition_and_explicit_freshness_mapping(case):
    reg, policy = case["registration"], case["policy"]
    sources = tuple(
        c2.ObservationSource(
            source_id=k.source_id,
            source_incarnation=k.source_incarnation,
            source_kind=k.source_kind,
            scope=k.scope,
            scope_uid=k.scope_uid,
            allowed_metrics=(k.metric,),
        )
        for k in reg.metric_keys
    )
    original = c2.ObservationRegistration(
        resource_binding_id=reg.resource_binding_id,
        resource_generation=reg.resource_generation,
        receive_clock_id=reg.receive_clock_id,
        registered_sources=sources,
        required_keys=tuple(sorted({(k.scope, k.scope_uid, k.metric) for k in reg.metric_keys})),
        max_age_ms_per_scope=(
            ("ancestor", policy.local_stale_ms),
            ("container", policy.local_stale_ms),
            ("node", policy.node_stale_ms),
            ("volume", policy.local_stale_ms),
        ),
        max_clock_skew_ms=policy.max_clock_skew_ms,
    )
    assert dict(original.max_age_ms_per_scope) == {
        "ancestor": 1000,
        "container": 1000,
        "node": 2000,
        "volume": 1000,
    }
    assert original.max_clock_skew_ms == 0
    metric_proofs, clocks = [], []
    for interval in case["evidence"].intervals:
        observation = json.loads(interval.observation_json)
        correlation_id = interval.key.source_id + "-clock"
        metric_proofs.append(
            {
                "observation_id": observation["observation_id"],
                "method_id": "fixture-extrema",
                "clock_correlation_id": correlation_id,
                "source_clock_id": "source-clock",
                "source_start_ms": 0,
                "source_end_ms": 400,
                "coverage_complete": True,
                "max_usage": interval.max_usage,
                "min_available": interval.min_available,
                "effective_limit": interval.effective_limit,
                "initial_value": None,
                "terminal_value": None,
                "evidence_sha256": HASH,
            }
        )
        clocks.append(
            c3.ClockCorrelation(
                correlation_id=correlation_id,
                source_id=interval.key.source_id,
                source_incarnation=interval.key.source_incarnation,
                source_clock_id="source-clock",
                receive_clock_id="clock",
                offset_lower_ms=0,
                offset_upper_ms=0,
                valid_from_ms=0,
                valid_until_ms=1000,
                maximum_transport_lag_ms=0,
                method_id="fixture-extrema",
                evidence_sha256=HASH,
            )
        )
    clocks.append(
        dataclasses.replace(
            next(c for c in clocks if c.source_id == "memory-node"),
            correlation_id="condition-clock",
            method_id="fixture-history",
        )
    )
    batch = {
        "batch_id": "original-batch",
        "observations": [json.loads(i.observation_json) for i in case["evidence"].intervals],
        "metric_coverage": metric_proofs,
        "condition_coverage": [
            {
                "observation_id": "memory-node-observation-1",
                "condition_id": "node-pressure",
                "method_id": "fixture-history",
                "clock_correlation_id": "condition-clock",
                "source_clock_id": "source-clock",
                "source_start_ms": 0,
                "source_end_ms": 400,
                "coverage_complete": True,
                "status": "clear",
                "initial_counter": 3,
                "terminal_counter": 3,
                "evidence_sha256": HASH,
            }
        ],
    }
    raw = canonical_json(batch)
    ingestion = c2._classify_observation_batch(
        batch_json=raw,
        registration=original,
        prior=c2.ObservationReplaySnapshot(batches=(), sequence_heads=(), retained_sequences=()),
        received_at=STAMP,
        received_monotonic_ms=400,
        schema_bytes=case["schema_bytes"],
        cancel_event=Event(),
    )
    assert ingestion.disposition == "new"
    coverage = c3._classify_recovery_coverage(
        batch_json=raw,
        registration=c3.CoverageRegistration(observation=original, recovery=reg),
        observation_candidate=ingestion,
        correlations=tuple(clocks),
        qualification=c3.CoverageQualification(
            declaration_json=policy.platform_qualification_json,
            qualification_receipt_id=reg.qualification_receipt_id,
            qualification_receipt_sha256=reg.qualification_receipt_sha256,
            method_receipts=(
                c3.CoverageMethodReceipt(
                    method_id="fixture-extrema", receipt_id="bound", receipt_sha256=HASH
                ),
                c3.CoverageMethodReceipt(
                    method_id="fixture-history", receipt_id="condition-bound", receipt_sha256=HASH
                ),
            ),
        ),
        received_pins=c3.CoverageReceiveCustody(
            current=c3.CoverageIngestionInput(
                original_batch_json=raw,
                receipt_id="ingestion",
                first_receive=ingestion.received_time_pins,
                first_ingestion_candidate=ingestion,
            ),
            retained=(),
        ),
        schema_bytes=case["schema_bytes"],
        cancel_event=Event(),
    )
    assert len(coverage.intervals) == 9 and len(coverage.condition_intervals) == 1
    assert {i.key.metric for i in coverage.intervals} == {
        "memory_bytes",
        "storage_bytes",
        "storage_inodes",
        "pids",
        "cpu_throttled_basis_points",
        "control_latency_ms",
    }
    result = evaluate(
        edit_evidence(
            case, intervals=coverage.intervals, condition_intervals=coverage.condition_intervals
        )
    )
    assert result.disposition == "eligible" and result.evidence_end_ms == 400
    assert not coverage.qualified_for_runtime and not result.dispatch_allowed


def test_replay_checks_retained_limit_as_well_as_full_head_hash(case):
    prior = evaluate(case).next_state
    windows = tuple(
        dataclasses.replace(w, effective_limit=9999)
        if w.key.signal_slot == "memory-container"
        else w
        for w in prior.metric_windows
    )
    prior = dataclasses.replace(prior, metric_windows=windows)
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(edit_evidence(case, evaluation_id="replay"), prior=prior)


def test_event_dictionary_subclass_does_not_run_contains_callback(case):
    markers = []

    class Foreign(dict):
        def __contains__(self, name):
            markers.append("contains")
            return False

    event = Event()
    event.__dict__ = Foreign(event.__dict__)
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event)
    assert markers == []


def test_unsupported_registered_source_reason_survives_missing_intervals(case):
    key = next(k for k in case["registration"].metric_keys if k.signal_slot == "memory-container")
    keys = tuple(
        dataclasses.replace(k, source_kind="workspace_advisory") if k == key else k
        for k in case["registration"].metric_keys
    )
    reg = seal(case["registration"], metric_keys=tuple(sorted(keys, key=key_order)))
    missing = with_metrics(case, *(i for i in case["evidence"].intervals if i.key != key))
    result = evaluate(missing, registration=reg)
    assert "qualification_unknown" in result.reason_codes
    assert "evidence_missing" in result.reason_codes and result.disposition == "unknown"


@pytest.mark.parametrize(
    "field,value",
    [
        ("rule_id", "other"),
        ("signal_slot", "other"),
        ("unit", "count"),
        ("metric", "pids"),
        ("scope", "volume"),
        ("source_kind", "unknown"),
    ],
)
def test_registered_metric_joins_are_exact(case, field, value):
    reg = case["registration"]
    keys = tuple(
        dataclasses.replace(k, **{field: value}) if k.signal_slot == "memory-container" else k
        for k in reg.metric_keys
    )
    reg = seal(reg, metric_keys=tuple(sorted(keys, key=key_order)))
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(case, registration=reg)


@pytest.mark.parametrize("slot", ["memory-ancestor", "memory-node", "storage-volume"])
def test_each_selected_rule_requires_registered_expansion(case, slot):
    reg = seal(
        case["registration"],
        metric_keys=tuple(k for k in case["registration"].metric_keys if k.signal_slot != slot),
    )
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(case, registration=reg)


def test_condition_registration_semantics_scope_and_duplicate_controls(case):
    reg = case["registration"]
    for keys in (
        (),
        (dataclasses.replace(reg.condition_keys[0], semantics_sha256="b" * 64),),
        (dataclasses.replace(reg.condition_keys[0], source_id="foreign"),),
    ):
        with pytest.raises(ValueError, match="^resource_recovery_identity$"):
            evaluate(case, registration=seal(reg, condition_keys=keys))
    with pytest.raises(ValueError, match="^resource_recovery_duplicate$"):
        evaluate(case, registration=seal(reg, condition_keys=reg.condition_keys * 2))
    with pytest.raises(ValueError, match="^resource_recovery_duplicate$"):
        evaluate(case, registration=seal(reg, metric_keys=reg.metric_keys * 2))


def test_same_uid_multiple_sources_preserved_as_required_evidence(case):
    reg = case["registration"]
    key = next(k for k in reg.metric_keys if k.signal_slot == "memory-node")
    additional = dataclasses.replace(key, source_id="second-node-source")
    reg = seal(reg, metric_keys=tuple(sorted((*reg.metric_keys, additional), key=key_order)))
    # One registered node condition assignment is enough for this same UID.
    case = with_metrics(case, *case["evidence"].intervals, metric_interval(additional))
    assert evaluate(case, registration=reg).disposition == "eligible"
    missing = with_metrics(case, *(i for i in case["evidence"].intervals if i.key != additional))
    assert "evidence_missing" in evaluate(missing, registration=reg).reason_codes
    # A second node UID requires its own condition assignment, never a global surrogate.
    other_uid = dataclasses.replace(additional, scope_uid="second-node")
    reg = seal(
        reg,
        metric_keys=tuple(
            sorted(
                tuple(k for k in reg.metric_keys if k != additional) + (other_uid,), key=key_order
            )
        ),
    )
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(case, registration=reg)


def test_registration_order_digest_and_full_snapshot_tampering(case):
    reg = case["registration"]
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, registration=seal(reg, metric_keys=tuple(reversed(reg.metric_keys))))
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(case, registration=dataclasses.replace(reg, qualification_receipt_id="changed"))
    result = evaluate(case, registration=seal(reg, qualification_receipt_id="changed"))
    assert result.input_fingerprint != evaluate(case).input_fingerprint


@pytest.mark.parametrize(
    "slot,changes,code",
    [
        ("memory-node", {"effective_limit": 100000}, "schema"),
        ("storage-container", {"min_available": None}, "schema"),
        ("storage-volume", {"max_usage": 1}, "schema"),
        ("cpu-container", {"max_usage": 10001}, "schema"),
        ("latency-container", {"effective_limit": 10000}, "schema"),
        ("memory-container", {"observation": {"available": 1}}, "schema"),
        ("memory-container", {"observation": {"source_id": "foreign"}}, "identity"),
        ("memory-container", {"observation": {"resource_generation": 2}}, "identity"),
    ],
)
def test_other_extrema_and_original_observation_constraints(case, slot, changes, code):
    with pytest.raises(ValueError, match="^resource_recovery_" + code + "$"):
        evaluate(one_metric(case, slot, **changes))


@pytest.mark.parametrize(
    "changes",
    [
        {"complete": False},
        {"observation": {"completeness": "partial"}},
        {"observation": {"usage": None}},
    ],
)
def test_partial_original_counters_and_proof_never_supply_coverage(case, changes):
    result = evaluate(one_metric(case, **changes))
    assert result.disposition == "unknown" and "evidence_incomplete" in result.reason_codes


def test_current_unknown_requires_ordinary_decision_without_losing_origin(case):
    first = evaluate(edit_decision(case, state="unknown"))
    assert first.disposition == "unknown" and "authority_unknown" in first.reason_codes
    assert first.next_state.origin_restriction == "unknown"
    assert not first.next_state.same_epoch_disqualified
    result = evaluate(next_case(case, first.next_state))
    assert result.eligible_mode == "same_epoch_owner_recheck"
    assert result.next_state.origin_restriction == "unknown"


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("revision", MAX, "overflow"),
        ("schema_version", 2, "shape"),
        ("revision", 0, "shape"),
        ("last_evaluated_monotonic_ms", 401, "clock"),
        ("origin_restriction", "normal", "shape"),
        ("lease_ever_lost", 1, "shape"),
    ],
)
def test_prior_validated_independently_before_denial(case, field, value, code):
    prior = dataclasses.replace(evaluate(case).next_state, **{field: value})
    with pytest.raises(ValueError, match="^resource_recovery_" + code + "$"):
        evaluate(
            edit_evidence(edit_decision(case, state="normal"), evaluation_id="new"), prior=prior
        )


@pytest.mark.parametrize(
    "changes,code",
    [
        ({"last_sequence": None}, "shape"),
        ({"last_evidence_sha256": None}, "shape"),
        ({"safe_start_ms": None}, "shape"),
        ({"covered_end_ms": 401}, "clock"),
        ({"first_received_monotonic_ms": 401}, "clock"),
        ({"effective_limit": 0}, "shape"),
    ],
)
def test_prior_nested_window_contract(case, changes, code):
    prior = evaluate(case).next_state
    index = next(
        i for i, w in enumerate(prior.metric_windows) if w.key.signal_slot == "memory-container"
    )
    windows = list(prior.metric_windows)
    windows[index] = dataclasses.replace(windows[index], **changes)
    with pytest.raises(ValueError, match="^resource_recovery_" + code + "$"):
        evaluate(
            edit_evidence(case, evaluation_id="next"),
            prior=dataclasses.replace(prior, metric_windows=tuple(windows)),
        )


def test_never_observed_windows_are_jointly_null_and_revision_exhaustion_boundary(case):
    first = evaluate(edit_evidence(case, intervals=(), condition_intervals=()))
    for window in first.next_state.metric_windows + first.next_state.condition_windows:
        assert all(
            getattr(window, field) is None
            for field in (
                "safe_start_ms",
                "covered_end_ms",
                "last_sequence",
                "last_evidence_sha256",
                "last_ingestion_receipt_id",
                "first_received_monotonic_ms",
                "effective_limit",
            )
        )
    prior = dataclasses.replace(first.next_state, revision=MAX - 1)
    result = evaluate(next_case(case, prior))
    assert result.next_state.revision == MAX


def test_safe_integer_clock_edge_exact_arithmetic(case):
    edge = next_case(case, None, now=MAX - 1, start=MAX - 401, end=MAX - 1)
    edge = edit_authority(edge, lease_expires_monotonic_ms=MAX)
    result = evaluate(edge)
    assert result.disposition == "eligible"
    assert result.evidence_end_ms - result.evidence_start_ms == 400
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(edge, now=dataclasses.replace(edge["now"], monotonic_ms=MAX + 1))


def test_clock_regression_does_not_use_wall_time_to_repair(case):
    prior = evaluate(case).next_state
    later = next_case(case, prior, now=800, start=300, end=399)
    with pytest.raises(ValueError, match="^resource_recovery_clock$"):
        evaluate(later)
    later = next_case(case, prior)
    later = one_metric(
        later, first_received_monotonic_ms=399, covered_end_ms=399, covered_start_ms=1
    )
    with pytest.raises(ValueError, match="^resource_recovery_clock$"):
        evaluate(later)


def test_owner_receipts_tuple_order_and_history_are_fingerprinted(case):
    original = evaluate(case)
    for altered in (
        edit_evidence(case, owner_receipt_id="different"),
        edit_evidence(case, owner_receipt_sha256="b" * 64),
        edit_authority(case, receipt_id="different"),
        edit_containment(case, receipt_sha256="b" * 64),
        edit_decision(case, allowed_work_classes=["diagnosis"]),
        case | {"now": dataclasses.replace(case["now"], utc="2026-01-01T00:00:00.400001Z")},
    ):
        assert evaluate(altered).input_fingerprint != original.input_fingerprint
    first = case["evidence"].reservation_records[0]
    second = canonical_json(json.loads(first) | {"reservation_id": "second"})
    both = edit_evidence(
        edit_decision(case, reservation_ids=["reservation", "second"]),
        reservation_records=(first, second),
    )
    reversed_rows = edit_evidence(both, reservation_records=(second, first))
    assert evaluate(both).disposition == evaluate(reversed_rows).disposition == "eligible"
    assert evaluate(both).input_fingerprint != evaluate(reversed_rows).input_fingerprint
    later = next_case(case, original.next_state)
    changed = dataclasses.replace(original.next_state, history_sha256="b" * 64)
    assert (
        evaluate(later).next_state.history_sha256
        != evaluate(later, prior=changed).next_state.history_sha256
    )


def test_false_boolean_exact_numbers_and_invalid_event_flags(case):
    with pytest.raises(ValueError, match="^resource_recovery_schema$"):
        evaluate(edit_reservation(case, reserved=True))
    for flag in (1, None, object()):
        event = Event()
        event._flag = flag
        with pytest.raises(ValueError, match="^resource_recovery_shape$"):
            evaluate(case, cancel_event=event)
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=object.__new__(Event))


@pytest.mark.parametrize("value", ["", "x" * 129, "x\0y", "\ud800"])
def test_private_identity_utf8_nul_and_width(case, value):
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(edit_evidence(case, owner_receipt_id=value))


def test_count_bounds_and_repeated_byte_occurrence_accounting(case):
    for changes in (
        {"intervals": case["evidence"].intervals[:1] * 65},
        {"condition_intervals": case["evidence"].condition_intervals * 65},
        {"reservation_records": case["evidence"].reservation_records * 65},
    ):
        with pytest.raises(ValueError, match="^resource_recovery_shape$"):
            evaluate(edit_evidence(case, **changes))
    raw = canonical_json({"padding": "x" * 17000})
    with pytest.raises(ValueError, match="^resource_recovery_bytes$"):
        evaluate(edit_evidence(case, reservation_records=(raw,) * 64))
    # This direct boundary control is independent of wire schemas and duplicate semantics.
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        recovery._Snapshot(Event()).project((0,) * 100000, "tuple[int, ...]")


def test_exact_64_registered_metrics_and_intervals_supported(case):
    reg = case["registration"]
    key = next(k for k in reg.metric_keys if k.signal_slot == "memory-container")
    extras = tuple(
        dataclasses.replace(key, source_id="extra-" + str(i), scope_uid="extra-" + str(i))
        for i in range(55)
    )
    reg = seal(reg, metric_keys=tuple(sorted(reg.metric_keys + extras, key=key_order)))
    assert len(reg.metric_keys) == 64
    case = with_metrics(case, *case["evidence"].intervals, *(metric_interval(k) for k in extras))
    assert len(case["evidence"].intervals) == 64
    result = evaluate(case, registration=reg)
    assert result.disposition == "eligible" and len(result.next_state.metric_windows) == 64
    extra = dataclasses.replace(key, source_id="too-many")
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(
            case,
            registration=seal(
                reg, metric_keys=tuple(sorted(reg.metric_keys + (extra,), key=key_order))
            ),
        )


def test_cancellation_during_snapshot_reduction_and_before_return(case, monkeypatch):
    original = recovery._cancel
    calls = []

    def count(event):
        calls.append(1)
        return original(event)

    monkeypatch.setattr(recovery, "_cancel", count)
    evaluate(case)
    total = len(calls)
    for selected in (10, total - 2, total):
        count_now = 0

        def stop_at(event, selected=selected):
            nonlocal count_now
            count_now += 1
            if count_now == selected:
                event.set()
            return original(event)

        monkeypatch.setattr(recovery, "_cancel", stop_at)
        with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
            evaluate(case, cancel_event=Event())


@pytest.mark.parametrize(
    "deadline,utc",
    [
        (900, "2026-01-01T00:00:00.800000Z"),
        (900, "2026-01-01T00:00:01Z"),
        (800, "2026-01-01T00:00:00.900000Z"),
        (1000, "2026-01-01T00:00:00.900000Z"),
    ],
)
def test_stop_one_coordinate_tie_is_incomparable(case, deadline, utc):
    prior = evaluate(with_stop(case, stop())).next_state
    later = with_stop(next_case(case, prior), stop(deadline, utc))
    with pytest.raises(ValueError, match="^resource_recovery_clock$"):
        evaluate(later)


def test_stop_equal_coordinates_keep_complete_original_record_and_wall_rollback(case):
    original = stop()
    prior = evaluate(with_stop(case, original)).next_state
    proposed = dataclasses.replace(
        original, translation_receipt_id="translation", translation_receipt_sha256=HASH
    )
    later = with_stop(next_case(case, prior, now=900, start=400, end=900), proposed)
    later = edit_containment(later, state="quiescent")
    result = evaluate(later, now=dataclasses.replace(later["now"], utc="2025-01-01T00:00:00Z"))
    assert result.preserved_stop is original
    assert "deadline_expired" in result.reason_codes
    assert result.eligible_mode == "new_epoch_owner_recheck"


@pytest.mark.parametrize(
    "changes",
    [
        {"translation_receipt_id": "translation"},
        {"translation_receipt_sha256": HASH},
        {
            "deadline_monotonic_ms": None,
            "translation_receipt_id": "translation",
            "translation_receipt_sha256": HASH,
        },
        {"origin_decision_id": "x" * 65},
        {"origin_revision": 0},
    ],
)
def test_stop_closed_shape_and_translation_pair(case, changes):
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(with_stop(case, dataclasses.replace(stop(), **changes)))


def test_missing_original_stop_cannot_be_invented(case):
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(edit_decision(case, stop_deadline="2026-01-01T00:00:01Z"))
    with pytest.raises(ValueError, match="^resource_recovery_identity$"):
        evaluate(with_stop(case, stop(origin_revision=2)))


def test_unsupported_advisory_interval_is_unqualified_even_if_numeric_unsafe(case):
    reg = case["registration"]
    original = next(k for k in reg.metric_keys if k.signal_slot == "memory-container")
    advisory = dataclasses.replace(original, source_kind="workspace_advisory")
    reg = seal(
        reg,
        metric_keys=tuple(
            sorted(tuple(k for k in reg.metric_keys if k != original) + (advisory,), key=key_order)
        ),
    )
    case = with_metrics(
        case,
        *(
            change_interval(
                i, key=advisory, max_usage=7000, observation={"source_kind": "workspace_advisory"}
            )
            if i.key == original
            else i
            for i in case["evidence"].intervals
        ),
    )
    result = evaluate(case, registration=reg)
    assert result.disposition == "unknown" and result.reason_codes == ("qualification_unknown",)


def test_condition_replay_identity_and_new_clear_after_present(case):
    first = evaluate(case).next_state
    condition = case["evidence"].condition_intervals[0]
    changed = dataclasses.replace(condition, bound_receipt_id="other")
    with pytest.raises(ValueError, match="^resource_recovery_sequence$"):
        evaluate(
            edit_evidence(case, evaluation_id="again", condition_intervals=(changed,)), prior=first
        )
    present = dataclasses.replace(condition, status="present", covered_end_ms=100)
    clear = dataclasses.replace(condition, sequence=2)
    result = evaluate(edit_evidence(case, condition_intervals=(present, clear)))
    assert result.disposition == "collecting" and result.reason_codes == ("stable_window_pending",)
    assert result.evidence_start_ms == 100


@pytest.mark.parametrize("age,expected", [(2000, "eligible"), (2001, "unknown")])
def test_node_freshness_has_its_own_exact_bound(case, age, expected):
    now = 400 + age
    newer = next_case(case, None, now=now, start=0, end=now)
    node = next(i for i in case["evidence"].intervals if i.key.scope == "node")
    newer = with_metrics(
        newer, *(i for i in newer["evidence"].intervals if i.key.scope != "node"), node
    )
    newer = edit_evidence(newer, condition_intervals=case["evidence"].condition_intervals)
    result = evaluate(newer)
    assert result.disposition == expected
    assert ("evidence_stale" in result.reason_codes) == (age == 2001)


@pytest.mark.parametrize("collision_target", ["is_set", "_flag", "unrelated-key"])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_plain_event_dictionary_rejects_foreign_keys_without_callbacks(
    case, collision_target, entrypoint
):
    callbacks = []

    class ForeignKey:
        def __hash__(self):
            callbacks.append("hash")
            return hash(collision_target)

        def __eq__(self, other):
            callbacks.append("equality")
            return False

    event = Event()
    event.__dict__[ForeignKey()] = "inert"
    assert type(event) is Event and type(event.__dict__) is dict
    callbacks.clear()  # Construction is outside the product call under test.
    error = None
    try:
        evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)
    except ValueError as caught:
        error = caught
    assert not callbacks, f"Product invoked {len(callbacks)} foreign-key callbacks"
    assert error is not None and error.args == ("resource_recovery_shape",)


@pytest.mark.parametrize("is_set", [False, True])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_native_event_clear_and_set_controls_remain_exact(case, is_set, entrypoint):
    event = Event()
    if is_set:
        event.set()
        with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
            evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)
    elif entrypoint:
        assert evaluate(case, cancel_event=event).disposition == "eligible"
    else:
        assert recovery._cancel(event) is None


@pytest.mark.parametrize("shape", ["extra", "oversized", "missing_condition", "renamed_condition"])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_event_closed_state_refuses_added_deleted_or_oversized_native_keys(case, shape, entrypoint):
    event = Event()
    if shape == "extra":
        event.__dict__["extra"] = None
    elif shape == "oversized":
        event.__dict__.update(("extra-" + str(index), None) for index in range(4096))
    elif shape == "missing_condition":
        del event.__dict__["_cond"]
    else:
        event.__dict__["renamed"] = event.__dict__.pop("_cond")
    assert type(event.__dict__) is dict
    assert all(type(key) is str for key in event.__dict__)
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)


@pytest.mark.parametrize("collision_target", ["is_set", "_flag"])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_same_size_event_dictionary_hostile_key_is_rejected_without_callbacks(
    case, collision_target, entrypoint
):
    callbacks = []

    class ForeignKey:
        def __hash__(self):
            callbacks.append("hash")
            return hash(collision_target)

        def __eq__(self, other):
            callbacks.append("equality")
            return False

    event = Event()
    del event.__dict__["_cond"]
    event.__dict__[ForeignKey()] = None
    assert type(event.__dict__) is dict and len(event.__dict__) == 2
    callbacks.clear()
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)
    assert callbacks == []


@pytest.mark.parametrize("entrypoint", [False, True])
def test_cancellation_reads_no_condition_value_or_methods(case, entrypoint):
    callbacks = []

    class Uninspected:
        def __getattribute__(self, name):
            callbacks.append(name)
            raise AssertionError("Cancellation must not inspect the condition")

    event = Event()
    event.__dict__["_cond"] = Uninspected()
    if entrypoint:
        assert evaluate(case, cancel_event=event).disposition == "eligible"
    else:
        assert recovery._cancel(event) is None
    assert callbacks == []


def test_native_event_set_then_clear_preserves_original_cancellation_object(case, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
        recovery._cancel(event)
    event.clear()
    assert recovery._cancel(event) is None
    original = recovery._compile_resource_policy
    observed = []

    def original_event(**kwargs):
        observed.append(kwargs["cancel_event"] is event)
        return original(**kwargs)

    monkeypatch.setattr(recovery, "_compile_resource_policy", original_event)
    assert evaluate(case, cancel_event=event).disposition == "eligible"
    assert observed == [True]


def sparse_event(discarded, is_set=False):
    event = Event()
    if is_set:
        event.set()
    # Put the retained keys after deleted entries in an exact plain dictionary.
    state = {"discard-" + str(index): None for index in range(discarded)}
    state.update(event.__dict__)
    for index in range(discarded):
        del state["discard-" + str(index)]
    event.__dict__ = state
    assert type(state) is dict and set(state) == {"_cond", "_flag"}
    return event


@pytest.mark.parametrize("discarded", [128, 4096])
@pytest.mark.parametrize("is_set", [False, True])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_sparse_event_storage_refuses_large_retained_tables(case, discarded, is_set, entrypoint):
    event = sparse_event(discarded, is_set)
    assert len(event.__dict__) == 2 and dict.__sizeof__(event.__dict__) > 1024
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)


@pytest.mark.parametrize("entrypoint", [False, True])
def test_sparse_event_storage_hostile_key_is_rejected_without_callbacks(case, entrypoint):
    callbacks = []

    class ForeignKey:
        def __hash__(self):
            callbacks.append("hash")
            return hash("is_set")

        def __eq__(self, other):
            callbacks.append("equality")
            return False

        def __sizeof__(self):
            callbacks.append("sizeof")
            return 0

    event = Event()
    state = {"discard-" + str(index): None for index in range(4096)}
    # Convert to general-key storage while populated, before pruning its entries.
    state[ForeignKey()] = None
    state["_flag"] = False
    for index in range(4096):
        del state["discard-" + str(index)]
    event.__dict__ = state
    assert len(event.__dict__) == 2 and dict.__sizeof__(event.__dict__) > 1024
    callbacks.clear()
    with pytest.raises(ValueError, match="^resource_recovery_shape$"):
        evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)
    assert callbacks == []


@pytest.mark.parametrize("is_set", [False, True])
@pytest.mark.parametrize("entrypoint", [False, True])
def test_sparse_event_storage_within_bound_preserves_set_and_clear(case, is_set, entrypoint):
    event = sparse_event(4, is_set)
    assert len(event.__dict__) == 2 and dict.__sizeof__(event.__dict__) <= 1024
    if is_set:
        with pytest.raises(RuntimeError, match="^resource_recovery_cancelled$"):
            evaluate(case, cancel_event=event) if entrypoint else recovery._cancel(event)
    elif entrypoint:
        assert evaluate(case, cancel_event=event).disposition == "eligible"
    else:
        assert recovery._cancel(event) is None


def test_same_length_semantically_equal_schema_still_refuses(case):
    original = case["schema_bytes"]
    changed = original.replace(b"{\n", b"{ ", 1)
    assert len(changed) == len(original) and changed != original
    assert json.loads(changed) == json.loads(original)
    with pytest.raises(ValueError, match="^resource_recovery_schema$"):
        evaluate(case, schema_bytes=changed)
