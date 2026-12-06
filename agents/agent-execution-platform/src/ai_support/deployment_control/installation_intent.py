"""Private exact-head reservation consumer, never installation-origin authority."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from threading import Event

from .installation_git import InstallationGit
from .installation_intent_state import IntentError, original_state, require


@dataclass(frozen=True, slots=True)
class ReservationObservation:
    outcome: str
    operation_id: str
    candidate_commit: str | None


def _reserve(state, git):
    head = git.fetch()
    phase = state.value["phase"]
    if phase in ("bound", "prepared"):
        if head != state.value["expected_head"]:
            return "conflict"
        candidate = git.candidate()
        if phase == "bound":
            state.update("prepared", candidate)
        else:
            require(state.value["candidate_commit"] == candidate)
        state.update("dispatched", candidate)
        # Dispatch has occurred; even a refusal needs observation.
        with suppress(IntentError):
            git.push(candidate)
        head = git.fetch()
    candidate = state.value["candidate_commit"]
    # Reconstruct the original deterministic candidate from its exact parent,
    # not a caller-supplied receipt or matching remote blob.
    require(git.candidate() == candidate)
    if not git.observed(head, candidate):
        return "unknown"
    if state.value["phase"] == "dispatched":
        state.update("observed", candidate)
    return "observed"


def reserve_intent(root, key, *, cancel_event):
    """Consume preexisting original state; uncertainty never causes another push.

    Invoke in an owned blocking thread only if its async caller joins that thread
    after cancellation. Retain GitCleanupPending.owner until cleanup completes.
    No public CLI/API or installation admission calls this unqualified producer.
    """
    require(type(cancel_event) is Event)
    with original_state(root, key) as state, InstallationGit(state, cancel_event) as git:
        try:
            outcome = _reserve(state, git)
        except IntentError:
            if state.value["phase"] not in ("dispatched", "observed"):
                raise
            outcome = "unknown"
    # Result admission follows process, workspace and lock cleanup. Cancellation
    # cannot turn an observed remote effect into a permission to try again.
    try:
        git._check(git.deadline)
    except IntentError:
        if state.value["phase"] not in ("dispatched", "observed"):
            raise
        outcome = "unknown"
    return ReservationObservation(
        outcome, state.value["intent"]["operation_id"], state.value["candidate_commit"]
    )
