"""Resource context projection over modeled C-20 decisions and launch originals."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from tests.fixtures.task_context import documents

from ai_support.contracts import canonical_json, strict_json
from ai_support.task_context.records import WorkingStateError
from ai_support.task_context.resource_view import ResourceSnapshot, project_resource

NOW = datetime(2026, 1, 1, tzinfo=UTC)
STOP = NOW + timedelta(seconds=3)
EXPIRES = NOW + timedelta(seconds=5)


def stamp(value):
    return value.isoformat().replace("+00:00", "Z")


def snapshot(launch, **changes):
    record = {
        "decision_id": "decision",
        "revision": 2,
        "binding": launch["binding"],
        "resource_generation": 4,
        "policy_digest": launch["resource_policy_digest"],
        "profile_id": "bounded",
        "runtime_binding_id": launch["runtime_binding_id"],
        "reservation_ids": launch["resource_reservation_ids"],
        "observation_ids": ["private-observation"],
        "state": "normal",
        "reason_codes": ["within_bounds"],
        "allowed_work_classes": ["model"],
        "expires_at": stamp(EXPIRES),
        "stop_deadline": None,
        "containment_state": "running",
    } | changes
    return ResourceSnapshot(
        decision=canonical_json(record),
        decision_id="decision",
        revision=2,
        resource_generation=4,
        profile_id="bounded",
        observation_age_ms=3,
        ranked_reasons=tuple(record["reason_codes"]),
        stop_limit=None,
    )


@pytest.mark.parametrize(
    "state,work,action",
    [
        ("normal", ["model", "tool"], "continue"),
        ("warning", ["model"], "reduce"),
        ("shedding", ["existing_bounded", "cleanup"], "reduce"),
        ("draining", ["checkpoint"], "stop"),
        ("unknown", ["diagnosis"], "wait"),
        ("suspended", [], "reconcile"),
    ],
)
def test_task_view_is_bounded_and_preserves_authoritative_permissions(state, work, action):
    launch = documents().launch
    timed = state in ("unknown", "draining")
    current = snapshot(
        launch,
        state=state,
        allowed_work_classes=work,
        reason_codes=["within_bounds"] if state == "normal" else ["memory_pressure"],
        stop_deadline=stamp(STOP) if timed else None,
        containment_state="quiescent" if state == "suspended" else "running",
    )
    current = replace(current, stop_limit=STOP if timed else None)
    view = project_resource(current, launch, NOW)
    assert view == {
        "decision_id": "decision",
        "revision": 2,
        "state": state,
        "reason_codes": list(current.ranked_reasons),
        "observation_age_ms": 3,
        "allowed_work_classes": work,
        "next_action": action,
    }
    assert len(canonical_json(view)) <= 1024


@pytest.mark.parametrize(
    "change",
    [
        {"decision_id": "different"},
        {"revision": 3},
        {"resource_generation": 5},
        {"policy_digest": "f" * 64},
        {"profile_id": "foreign"},
        {"runtime_binding_id": "other"},
        {"reservation_ids": ["not-held"]},
        {"observation_ids": []},
        {"state": "warning", "observation_ids": []},
        {"expires_at": stamp(NOW)},
        {"state": "shedding", "allowed_work_classes": ["model"]},
        {"state": "unknown", "allowed_work_classes": ["tool"]},
        {"state": "draining", "allowed_work_classes": ["existing_bounded"]},
        {"state": "suspended", "allowed_work_classes": ["existing_bounded"]},
    ],
)
def test_stale_overbroad_or_substituted_decision_blocks(change):
    launch = documents().launch
    with pytest.raises(WorkingStateError):
        project_resource(snapshot(launch, **change), launch, NOW)


def test_binding_and_authorized_severity_order():
    launch = documents().launch
    reasons = [
        "memory_pressure",
        "storage_pressure",
        "cpu_pressure",
        "control_latency",
        "pid_pressure",
    ]
    state = snapshot(launch, state="warning", reason_codes=reasons)
    ranked = tuple(reversed(reasons))
    state = replace(state, ranked_reasons=ranked, observation_age_ms=3600001)
    view = project_resource(state, launch, NOW)
    assert view["reason_codes"] == list(ranked[:4])
    assert view["observation_age_ms"] is None
    decision = strict_json(state.decision)
    decision["binding"]["task_id"] = "other-task"
    for invalid in (
        replace(state, decision=canonical_json(decision)),
        replace(state, ranked_reasons=ranked[:-1]),
        replace(state, ranked_reasons=("identity_mismatch", *ranked[1:])),
        replace(state, observation_age_ms=False),
        replace(state, revision=2.0),
    ):
        with pytest.raises(WorkingStateError):
            project_resource(invalid, launch, NOW)


@pytest.mark.parametrize("state", ["draining", "unknown"])
def test_cannot_extend_visibility_or_stop_deadline(state):
    launch = documents().launch
    current = snapshot(
        launch,
        state=state,
        allowed_work_classes=["cleanup"],
        reason_codes=["missing_observation"],
        stop_deadline=stamp(STOP),
    )
    for limit, now in [(None, NOW), (NOW, NOW), (STOP, STOP)]:
        with pytest.raises(WorkingStateError):
            project_resource(replace(current, stop_limit=limit), launch, now)
