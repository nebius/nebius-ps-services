"""Project a trusted current decision, without exposing observation or node identities."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from ai_support.contracts import canonical_json
from ai_support.resource_observation_candidates import _instant

from .inputs import decode, integer, public, require, text

_ACTIONS = {
    "normal": "continue",
    "warning": "reduce",
    "shedding": "reduce",
    "draining": "stop",
    "unknown": "wait",
    "suspended": "reconcile",
}


@dataclass(frozen=True, slots=True, repr=False)
class ResourceSnapshot:
    """Control-owner facts. The stop limit is the original ceiling, never a new grace."""

    decision: bytes
    decision_id: str
    revision: int
    resource_generation: int
    profile_id: str
    observation_age_ms: int | None
    ranked_reasons: tuple[str, ...]
    stop_limit: datetime | None


def project_resource(source: ResourceSnapshot, launch: dict, now: datetime) -> dict:
    """Require the current original launch and a matching C-20 head under the owner fence."""
    require(type(source) is ResourceSnapshot)
    require(type(now) is datetime and now.tzinfo is UTC and now.fold == 0)
    decision = public("ResourceDecision", decode(source.decision))
    require(
        decision["decision_id"] == text(source.decision_id, 64)
        and decision["revision"] == integer(source.revision, 1)
        and decision["resource_generation"] == integer(source.resource_generation, 1)
        and decision["profile_id"] == text(source.profile_id, 128)
        and decision["binding"] == launch["binding"]
        and decision["policy_digest"] == launch["resource_policy_digest"]
        and decision["runtime_binding_id"] == launch["runtime_binding_id"]
        and sorted(decision["reservation_ids"]) == sorted(launch["resource_reservation_ids"]),
        "input_binding_mismatch",
    )
    require(now < _instant(decision["expires_at"]), "authority_unavailable")
    state = decision["state"]
    work = decision["allowed_work_classes"]
    if state in ("normal", "warning"):
        require(bool(decision["observation_ids"]) and decision["containment_state"] == "running")
    else:
        require({"new_task", "tool", "model"}.isdisjoint(work))
    if state in ("draining", "suspended"):
        require("existing_bounded" not in work)
    if state == "suspended":
        require(decision["containment_state"] in ("unknown", "quiescent"))
    deadline = decision["stop_deadline"]
    if state in ("draining", "unknown") or deadline is not None:
        limit = source.stop_limit
        require(
            type(limit) is datetime
            and limit.tzinfo is UTC
            and limit.fold == 0
            and deadline is not None
            and now < _instant(deadline) <= limit,
            "authority_unavailable",
        )
    else:
        require(source.stop_limit is None)

    ranked = source.ranked_reasons
    require(type(ranked) is tuple and len(ranked) == len(decision["reason_codes"]))
    require(all(type(reason) is str for reason in ranked))
    require(set(ranked) == set(decision["reason_codes"]))
    require((ranked == ("within_bounds",)) if state == "normal" else "within_bounds" not in ranked)
    age = source.observation_age_ms
    if age is not None and integer(age) > 3_600_000:
        age = None
    view = {
        "decision_id": source.decision_id,
        "revision": source.revision,
        "state": state,
        "reason_codes": list(ranked[:4]),
        "observation_age_ms": age,
        "allowed_work_classes": work,
        "next_action": _ACTIONS[state],
    }
    require(len(canonical_json(view)) <= 1024, "bounded_profile_exceeded")
    return public("TaskResourceView", view)
