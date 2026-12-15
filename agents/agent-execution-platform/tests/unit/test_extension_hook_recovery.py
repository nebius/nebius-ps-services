"""Historical and current hook attempts. No hook process or domain action is run."""

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from tests.unit.test_resource_recovery import binding

from ai_support.contracts import canonical_json, strict_json
from ai_support.extensions.hook_recovery import Attempt, HookHead, inspect_delivery
from ai_support.resource_recovery import RecoveryContainment

ROOT = Path(__file__).parents[2]
FIXTURES = {
    row["name"]: row["value"]
    # The corpus also contains intentionally invalid numbers for unrelated negative tests.
    for row in json.loads((ROOT / "docs/contracts/fixtures/distributed.json").read_bytes())[
        "schemas"
    ]
}
MANIFEST = FIXTURES["bounded executable hook"]
HASH = "a" * 64


def digest(raw):
    return sha256(raw).hexdigest()


def at(seconds):
    return f"2026-12-12T12:00:{seconds:02d}Z"


def record(n=1, **updates):
    invoke = {
        "invocation_id": "hook-a",
        "event_id": "event",
        "event": "before-tool",
        "binding": binding(),
        "installation_id": "installed",
        "activation_revision": 3,
        "package_digest": HASH,
        "effective_bundle_digest": "b" * 64,
        "input_artifact_id": "payload",
        "input_digest": HASH,
        "hook_id": MANIFEST["hook_id"],
        "attempt_id": f"attempt-{n}",
        "attempt_number": n,
        "containment_id": f"container-{n}",
        "deadline": at(n * 10 - 2),
        "input_schema_digest": MANIFEST["input_schema_digest"],
        "resource_reservation_ids": [f"reserve-{n}"],
    }
    reservation = {
        "reservation_id": f"reserve-{n}",
        "run_id": "run",
        "task_group_id": "group",
        "parent_reservation_id": "parent",
        "lease_epoch": 1,
        "resource_class": "memory_bytes",
        "reserved": 100,
        "consumed": 10,
        "uncertain": 0,
        "state": "draining",
        "binding": binding(),
        "resource_generation": n,
        "profile_id": "profile",
        "policy_digest": HASH,
        "creation_intent_id": f"creation-{n}",
        "runtime_binding_id": f"runtime-{n}",
        "release_reason": None,
        "release_receipt_id": None,
        "resource_scope": "runtime",
        "scope_binding_id": f"runtime-{n}",
    }
    containment = RecoveryContainment(
        predecessor_fence_status="proven",
        receipt_id=f"proof-{n}",
        receipt_sha256=digest(canonical_json(["proof", n])),
        resource_generation=n,
        runtime_binding_id=f"runtime-{n}",
        state="quiescent",
    )
    return replace(
        Attempt(
            invocation=canonical_json(invoke),
            started_at=at((n - 1) * 10),
            observation="timeout",
            observed_at=at(n * 10 - 2),
            reconciled_at=at(n * 10 - 1),
            containment_id=invoke["containment_id"],
            containment=containment,
            reservations=(canonical_json(reservation),),
            effect_ids=(),
            effects=(),
            inventory_complete=True,
            result=None,
        ),
        **updates,
    )


def edit(row, **changes):
    return replace(row, invocation=canonical_json({**strict_json(row.invocation), **changes}))


def outcome(state="failed", **changes):
    return canonical_json(
        {
            "effect_id": "effect",
            "execution_state": state,
            "submitted_at": at(2),
            "reconciled_at": at(8),
            "reconciliation_status": "resolved",
            "verification_status": "not_run",
            "checks": [],
            "result_artifact_ids": [],
            "cleanup_pending": False,
            **changes,
        }
    )


def success(n=1, **changes):
    result = {**FIXTURES["bounded blocking hook result"], "attempt_id": f"attempt-{n}", **changes}
    return record(
        n, observation="completed", observed_at=at(n * 10 - 4), result=canonical_json(result)
    )


def inputs(*rows, manifest=MANIFEST, now=at(45), **head):
    history = rows or (record(),)
    raw = canonical_json(manifest)
    owner = HookHead(
        manifest_sha256=digest(raw),
        invocation_sha256=digest(history[-1].invocation),
        binding=canonical_json(binding()),
        effective_bundle_digest="b" * 64,
        package_digest=HASH,
        installation_id="installed",
        activation_revision=3,
        role_id="gpu-specialist",
        event_id="event",
        recursion_depth=0,
        event_current=True,
        authorized=True,
        deadline=at(50),
        prior_result_sha256=None,
    )
    return dict(manifest=raw, history=history, head=replace(owner, **head), now=now)


def check(*rows, **kwargs):
    result = inspect_delivery(**inputs(*rows, **kwargs))
    assert (
        result.dispatch_allowed
        is result.release_reservations
        is result.qualified_for_runtime
        is False
    )
    assert result.core_authorization_required is True
    assert "Missing required evidence" not in repr(result)
    return result


@pytest.mark.parametrize("cause", ["timeout", "lost_completion", "failed"])
def test_quiescent_failure_only_returns_to_review_with_budget(cause):
    result = check(record(observation=cause))
    assert result.status == "retry_review" and result.outcome is None
    assert result.hold_reservations is False
    assert check(record(), manifest={**MANIFEST, "max_retries": 0}).status == "failed"
    assert check(record(), now=at(50)).status == "failed"
    assert check(record(), record(2), record(3), record(4)).status == "failed"


@pytest.mark.parametrize("state", ["running", "stopping", "unknown", "quiescent"])
@pytest.mark.parametrize("fence", ["proven", "unknown", "unproven"])
def test_a_timeout_never_proves_exit(state, fence):
    row = record()
    proof = replace(row.containment, state=state, predecessor_fence_status=fence)
    result = check(replace(row, containment=proof))
    if state == "quiescent" and fence == "proven":
        assert result.status == "retry_review"
    else:
        assert result.status == "reconcile" and result.hold_reservations
        later = check(replace(row, containment=proof), now=at(52))
        assert later.status == "unresolved" and later.hold_reservations


@pytest.mark.parametrize(
    "changes",
    [
        {"authorized": False},
        {"event_current": False},
        {"effective_bundle_digest": "e" * 64},
        {"activation_revision": 4},
        {"installation_id": "changed"},
        {"package_digest": "f" * 64},
        {"role_id": "elsewhere"},
        {"event_id": "another"},
        {"binding": canonical_json({**binding(), "application_project_id": "other"})},
    ],
)
def test_stale_or_revoked_event_cannot_retry_or_publish(changes):
    for row in (record(), success()):
        result = check(row, **changes)
        assert result.status == "fenced" and result.outcome is None
    row = record(inventory_complete=False)
    assert check(row, **changes).hold_reservations


@pytest.mark.parametrize(
    "case",
    [
        "lost",
        "inventory",
        "pending",
        "submitted",
        "unknown",
        "cleanup",
        "missing",
        "unsettled",
        "failed-cleanup",
        "partial",
        "not-observed",
    ],
)
def test_uncertainty_keeps_the_original_charge(case):
    row = record(effect_ids=("effect",), effects=(outcome(),))
    if case == "lost":
        row = replace(row, containment=None)
    elif case == "inventory":
        row = replace(row, inventory_complete=False)
    elif case == "pending":
        row = replace(row, effects=(outcome(reconciliation_status="pending", reconciled_at=None),))
    elif case in ("submitted", "unknown"):
        row = replace(row, effects=(outcome(case),))
    elif case in ("cleanup", "failed-cleanup"):
        row = replace(
            row,
            effects=(
                outcome("succeeded" if case == "cleanup" else "failed", cleanup_pending=True),
            ),
        )
    elif case == "missing":
        row = replace(row, effects=())
    elif case == "partial":
        row = replace(row, reservations=())
    elif case == "unsettled":
        r = strict_json(row.reservations[0])
        row = replace(row, reservations=(canonical_json({**r, "uncertain": 1}),))
    else:
        row = replace(row, reconciled_at=None)
    decision = check(row)
    assert decision.status == "reconcile" and decision.hold_reservations
    with pytest.raises(ValueError, match="^Invalid hook recovery$"):
        check(row, record(2))


@pytest.mark.parametrize(
    "change",
    [
        {"runtime_binding_id": None},
        {"resource_scope": "run", "scope_binding_id": "other"},
        {"resource_scope": "workspace", "scope_binding_id": "unconfirmed"},
    ],
)
def test_unconfirmed_resource_scope_cannot_be_settled_by_runtime_exit(change):
    row = record()
    original = strict_json(row.reservations[0])
    row = replace(row, reservations=(canonical_json(original | change),))
    decision = check(row)
    assert decision.status == "reconcile" and decision.hold_reservations


def test_run_scope_requires_the_original_run_and_runtime():
    row = record()
    reservation = strict_json(row.reservations[0])
    reservation.update(resource_scope="run", scope_binding_id=reservation["run_id"])
    assert check(replace(row, reservations=(canonical_json(reservation),))).status == "retry_review"


def test_missing_submission_time_does_not_establish_no_send():
    action = outcome(
        "approved", submitted_at=None, reconciled_at=None, reconciliation_status="pending"
    )
    decision = check(record(effect_ids=("effect",), effects=(action,)))
    assert decision.status == "reconcile" and decision.hold_reservations


def test_effect_confirmation_never_repeats_submitted_business_work():
    row = record(effect_ids=("effect",), effects=(outcome("succeeded"),))
    assert check(row).status == "effect_recorded"
    assert check(replace(row, effects=(outcome("failed"),))).status == "effect_recorded"
    with pytest.raises(ValueError, match="^Invalid hook recovery$"):
        check(row, record(2))


@pytest.mark.parametrize("outcome_name", ["continue", "deny", "request_approval"])
def test_completed_result_is_bound_to_current_attempt_and_immutable_on_replay(outcome_name):
    row = success(2, outcome=outcome_name)
    result = check(record(), row)
    assert result.status == "result" and result.outcome == outcome_name
    assert check(record(), row, prior_result_sha256=digest(row.result)).status == "replay"
    with pytest.raises(ValueError, match="Invalid hook recovery"):
        check(record(), row, prior_result_sha256="d" * 64)


def test_observational_delivery_cannot_deny_or_grant():
    manifest = {**MANIFEST, "mode": "observational"}
    result = check(success(mode="observational", outcome="observed"), manifest=manifest)
    assert result.outcome == "observed"
    for verdict in ("deny", "allow", "request_approval"):
        with pytest.raises(ValueError, match="Invalid hook recovery"):
            check(success(mode="observational", outcome=verdict), manifest=manifest)


@pytest.mark.parametrize(
    "case",
    [
        "overlap",
        "missing",
        "later",
        "current",
        "recursion",
        "schema",
        "event",
        "changed",
        "reuse",
        "reused-containment",
        "stale",
        "stale-input",
        "unknown",
        "extra",
        "expired",
        "repeated",
        "binding",
        "role",
        "reservation",
        "lease",
        "resource",
        "time",
        "deadline",
        "duplicate",
        "wrong-effect",
        "late-effect",
        "edited",
        "late-proof",
        "fake-depth",
        "whitespace",
        "empty",
        "context",
        "mode",
        "oversize",
        "reserved",
    ],
)
def test_rejects_inconsistent_histories(case):
    first = record()
    second = success(2)
    values = {}
    if case == "overlap":
        second = replace(second, started_at=at(8))
    elif case == "missing":
        first = record(2)
    elif case == "later":
        first = success()
    elif case == "current":
        values["invocation_sha256"] = "c" * 64
    elif case == "recursion":
        values["recursion_depth"] = 1
    elif case == "schema":
        second = edit(second, input_schema_digest="b" * 64)
    elif case == "event":
        first = edit(first, event="session-end")
    elif case == "changed":
        second = edit(second, input_digest="f" * 64)
    elif case == "reuse":
        second = edit(second, attempt_id="attempt-1")
    elif case == "reused-containment":
        second = edit(
            replace(second, containment_id=first.containment_id),
            containment_id=first.containment_id,
        )
    elif case == "stale":
        second = replace(second, result=success().result)
    elif case == "stale-input":
        second = success(2, input_digest="c" * 64)
    elif case == "unknown":
        second = success(2, outcome="approve")
    elif case == "extra":
        second = success(2, permission=True)
    elif case == "expired":
        second = replace(second, observed_at=at(18))
    elif case == "repeated":
        second = edit(second, attempt_number=1)
    elif case in ("binding", "role", "reservation", "lease", "resource", "reserved"):
        r = strict_json(first.reservations[0])
        key, value = {
            "binding": ("binding", {**binding(), "task_id": "other"}),
            "role": ("runtime_binding_id", "other"),
            "reservation": ("reservation_id", "other"),
            "lease": ("lease_epoch", 3),
            "resource": ("resource_generation", 2),
            "reserved": ("reserved", 2),
        }[case]
        first = replace(first, reservations=(canonical_json({**r, key: value}),))
    elif case == "time":
        first = replace(first, observed_at=at(7))
    elif case == "deadline":
        values["manifest"] = {**MANIFEST, "timeout_ms": 7999}
    elif case == "duplicate":
        first = replace(first, reservations=2 * first.reservations)
    elif case == "wrong-effect":
        first = replace(first, effect_ids=("other",), effects=(outcome(),))
    elif case == "late-effect":
        first = replace(first, effect_ids=("effect",), effects=(outcome(reconciled_at=at(11)),))
    elif case == "edited":
        first = replace(first, invocation=first.invocation + b" ")
    elif case == "late-proof":
        second = replace(second, reconciled_at=at(47))
    elif case == "fake-depth":
        values["recursion_depth"] = False
    elif case == "whitespace":
        values["manifest"] = {**MANIFEST, "entrypoint": "scripts//check.py"}
    elif case == "empty":
        second = replace(second, result=None)
    elif case == "context":
        second = replace(second, containment_id="another")
    elif case == "mode":
        second = success(2, mode="observational", outcome="observed")
    else:
        values["manifest"] = {**MANIFEST, "max_output_bytes": 15}
    with pytest.raises(ValueError, match="^Invalid hook recovery$"):
        check(first, second, **values)
