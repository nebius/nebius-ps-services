"""Review controller-owned hook history without executing or granting authority.

The caller owns the transaction and authenticates the history, current head,
containment receipts, reservation inventory and external outcomes together.
This component checks their correspondence. It cannot supply those originals.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import ClassVar

from ai_support.extensions.package_validation import _metadata
from ai_support.resource_recovery import RecoveryContainment
from ai_support.task_context.inputs import decode, digest, integer, public, require, sha, text
from ai_support.wire_time import instant_key

_ATTEMPT_FIELDS = frozenset(
    {"attempt_id", "attempt_number", "containment_id", "deadline", "resource_reservation_ids"}
)


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class HookHead:
    manifest_sha256: str
    invocation_sha256: str
    binding: bytes
    effective_bundle_digest: str
    package_digest: str
    installation_id: str
    activation_revision: int
    role_id: str
    event_id: str
    recursion_depth: int
    event_current: bool
    authorized: bool
    deadline: str
    prior_result_sha256: str | None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class Attempt:
    invocation: bytes
    started_at: str
    observation: str
    observed_at: str
    reconciled_at: str | None
    containment_id: str
    containment: RecoveryContainment | None
    reservations: tuple[bytes, ...]
    effect_ids: tuple[str, ...]
    effects: tuple[bytes, ...]
    inventory_complete: bool
    result: bytes | None


@dataclass(frozen=True, slots=True)
class Decision:
    status: str
    hold_reservations: bool
    outcome: str | None = None
    dispatch_allowed: ClassVar[bool] = False
    release_reservations: ClassVar[bool] = False
    qualified_for_runtime: ClassVar[bool] = False
    core_authorization_required: ClassVar[bool] = True


def _time(value):
    return instant_key(text(value))


def _timeout(start, milliseconds):
    # Keep the entire sub-millisecond suffix, including leading zeroes.
    seconds, fraction = start
    carry, part = divmod(int((fraction + "000")[:3]) + milliseconds, 1000)
    return seconds + carry, (f"{part:03d}" + fraction[3:]).rstrip("0")


def _fresh(seen, field, value):
    key = field, value
    require(key not in seen)
    seen.add(key)


def _resources(row, invocation, seen):
    binding = invocation["binding"]
    expected = set(invocation["resource_reservation_ids"])
    for identifier in expected:
        _fresh(seen, "reservation", identifier)
    require(type(row.reservations) is tuple and len(row.reservations) <= len(expected))
    proof = row.containment
    settled = False
    owner = None
    if proof is not None:
        require(type(proof) is RecoveryContainment)
        _fresh(seen, "receipt", text(proof.receipt_id))
        _fresh(seen, "receipt_digest", digest(proof.receipt_sha256))
        owner = text(proof.runtime_binding_id), integer(proof.resource_generation, 1)
        _fresh(seen, "runtime", owner)
        require(text(proof.state) in ("running", "stopping", "quiescent", "unknown"))
        require(text(proof.predecessor_fence_status) in ("proven", "unproven", "unknown"))
        settled = proof.state == "quiescent" and proof.predecessor_fence_status == "proven"
    policy = None
    for raw in row.reservations:
        reservation = public("RunResourceReservation", decode(raw))
        identifier = reservation["reservation_id"]
        require(identifier in expected)
        expected.remove(identifier)
        require(reservation["binding"] == binding)
        require(reservation["lease_epoch"] == binding["execution_epoch"])
        require(reservation["run_id"] == binding["run_id"])
        require(reservation["consumed"] + reservation["uncertain"] <= reservation["reserved"])
        current_policy = reservation["profile_id"], reservation["policy_digest"]
        require(policy is None or policy == current_policy)
        policy = current_policy
        runtime = reservation["runtime_binding_id"]
        generation = reservation["resource_generation"]
        if runtime is None:
            settled = False
        else:
            require(owner is None or (runtime, generation) == owner)
            owner = runtime, generation
            if reservation["resource_scope"] == "runtime":
                require(reservation["scope_binding_id"] == runtime)
            elif reservation["resource_scope"] == "run":
                settled &= reservation["scope_binding_id"] == binding["run_id"]
            else:
                # Runtime exit alone cannot settle a different resource owner.
                settled = False
        settled &= reservation["state"] in ("active", "draining") and reservation["uncertain"] == 0
    return settled and not expected


def _effects(row, start, end, until):
    require(type(row.effect_ids) is tuple and len(row.effect_ids) <= 100)
    expected = {text(identifier) for identifier in row.effect_ids}
    require(len(expected) == len(row.effect_ids))
    require(type(row.effects) is tuple and len(row.effects) <= len(expected))
    settled = True
    for raw in row.effects:
        action = public("ActionOutcome", decode(raw))
        identifier = action["effect_id"]
        require(identifier in expected)
        expected.remove(identifier)
        submitted, reconciled = action["submitted_at"], action["reconciled_at"]
        if submitted is not None:
            require(start <= _time(submitted) < end)
        if reconciled is not None:
            require(submitted is not None and _time(submitted) <= _time(reconciled) <= until)
        settled &= (
            submitted is not None
            and reconciled is not None
            and action["execution_state"] in ("succeeded", "failed")
            and action["reconciliation_status"] == "resolved"
            and not action["cleanup_pending"]
        )
    return settled and not expected


def _outcome(row, invocation, manifest, observed, end):
    observation = text(row.observation)
    if observation != "completed":
        require(observation in ("failed", "lost_completion", "timeout") and row.result is None)
        require(observation != "timeout" or observed >= end)
        return None
    require(observed < end)
    result = public("HookResult", decode(row.result, maximum=manifest["max_output_bytes"]))
    _metadata(result)
    require(result["mode"] == manifest["mode"])
    for field in ("attempt_id", "invocation_id", "input_digest"):
        require(result[field] == invocation[field])
    return result["outcome"]


def _current(head, invocation, manifest):
    require(type(head.event_current) is bool and type(head.authorized) is bool)
    return all(
        (
            head.authorized,
            head.event_current,
            public("Binding", decode(head.binding)) == invocation["binding"],
            text(head.role_id) in manifest["eligible_role_ids"],
            text(head.event_id) == invocation["event_id"],
            text(head.installation_id) == invocation["installation_id"],
            integer(head.activation_revision, 1) == invocation["activation_revision"],
            digest(head.package_digest) == invocation["package_digest"],
            digest(head.effective_bundle_digest) == invocation["effective_bundle_digest"],
        )
    )


def _inspect(raw, history, head, now):
    require(type(head) is HookHead)
    manifest = public("HookManifest", decode(raw))
    _metadata(manifest)
    require(sha(raw) == digest(head.manifest_sha256))
    parts = manifest["entrypoint"].split("/")
    require(
        all(
            part not in (".", "..") and re.fullmatch(r"[a-zA-Z0-9_.-]+", part) is not None
            for part in parts
        )
    )
    require(integer(head.recursion_depth) <= manifest["max_recursion_depth"])
    require(type(history) is tuple and 1 <= len(history) <= manifest["max_retries"] + 1)
    limit = _time(head.deadline)
    identity = previous = None
    seen: set[tuple] = set()
    for number, row in enumerate(history, 1):
        require(type(row) is Attempt and type(row.inventory_complete) is bool)
        invocation = public("HookInvocation", decode(row.invocation))
        require(invocation["attempt_number"] == number)
        require(invocation["hook_id"] == manifest["hook_id"])
        require(invocation["event"] in manifest["events"])
        require(invocation["input_schema_digest"] == manifest["input_schema_digest"])
        require(invocation["containment_id"] == text(row.containment_id))
        for field in ("attempt_id", "containment_id"):
            _fresh(seen, field, invocation[field])
        fixed = {key: value for key, value in invocation.items() if key not in _ATTEMPT_FIELDS}
        require(identity is None or identity == fixed)
        identity = fixed

        start, observed, end = (
            _time(row.started_at),
            _time(row.observed_at),
            _time(invocation["deadline"]),
        )
        require(previous is None or previous <= start)
        require(start < end <= min(limit, _timeout(start, manifest["timeout_ms"])))
        require(start <= observed <= now)
        previous = None if row.reconciled_at is None else _time(row.reconciled_at)
        require(previous is None or observed <= previous <= now)
        outcome = _outcome(row, invocation, manifest, observed, end)
        resources = _resources(row, invocation, seen)
        effects = _effects(row, start, min(end, observed), previous or now)
        settled = row.inventory_complete and previous is not None and resources and effects
        if number < len(history):
            require(settled and outcome is None and not row.effect_ids)

    require(sha(row.invocation) == digest(head.invocation_sha256))
    if head.prior_result_sha256 is not None:
        require(row.result is not None and sha(row.result) == digest(head.prior_result_sha256))
    if not _current(head, invocation, manifest):
        return Decision("fenced", not settled)
    exhausted = now >= limit or len(history) > manifest["max_retries"]
    if not settled:
        return Decision("unresolved" if exhausted else "reconcile", True)
    if row.effect_ids:
        return Decision("effect_recorded", False)
    if outcome is not None and head.prior_result_sha256 is not None:
        return Decision("replay", False, outcome)
    if outcome is not None and now < limit:
        return Decision("result", False, outcome)
    return Decision("failed" if exhausted else "retry_review", False)


def inspect_delivery(
    *, manifest: bytes, history: tuple[Attempt, ...], head: HookHead, now: str
) -> Decision:
    """Inspect one pinned invocation chain. No decision permits a launch or release."""
    try:
        return _inspect(manifest, history, head, _time(now))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Invalid hook recovery") from None
