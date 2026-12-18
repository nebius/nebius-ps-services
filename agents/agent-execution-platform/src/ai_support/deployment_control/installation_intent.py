"""Private exact-head reservation consumer, never installation-origin authority."""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from threading import Event

from .installation_git import InstallationGit
from .installation_intent_state import IntentError, original_state, require
from .installation_witness import InstallationCleanupPending, InstallationWitness, WitnessConflict


@dataclass(frozen=True, slots=True)
class ReservationObservation:
    outcome: str
    operation_id: str
    candidate_commit: str | None


def _reserve(state, git, witness):
    witness.ready()
    head = git.fetch()
    candidate = git.candidate()
    phase = state.value["phase"]
    if phase != "bound":
        require(state.value["candidate_commit"] == candidate)
    external = witness.read(candidate)
    if phase == "bound":
        if external is None and head != state.value["expected_head"]:
            return "conflict"
        state.update("prepared", candidate)
        # Only this original local transition can attempt a create-only write.
        if external is None:
            external = witness.prepare(candidate)
    if external is None:
        return "unknown"
    if external.phase == "prepared":
        if state.value["phase"] != "prepared":
            return "unknown"
        if head != state.value["expected_head"]:
            return "conflict"
        state.update("dispatched", candidate)
        fresh = witness.transition(external, candidate, "dispatched")
        if fresh is not None:
            # This ephemeral successful CAS response is the sole send permit.
            git._check(git.deadline)
            with suppress(IntentError):
                git.push(candidate)
            head = git.fetch()
            external = fresh
        else:
            external = witness.read(candidate)
    elif state.value["phase"] == "prepared":
        state.update("dispatched", candidate)
    if external is None or external.phase == "prepared":
        return "unknown"
    if not git.observed(head, candidate):
        return "unknown"
    if external.phase == "dispatched":
        external = witness.transition(external, candidate, "observed") or witness.read(candidate)
    if external is None or external.phase != "observed":
        return "unknown"
    if state.value["phase"] == "dispatched":
        state.update("observed", candidate)
    return "observed"


def _observe(state, git, witness):
    """Existing originals only; never advance local or external state."""
    require(state.value["phase"] == "observed")
    witness.ready()
    head = git.fetch()
    candidate = git.candidate()
    require(state.value["candidate_commit"] == candidate)
    external = witness.read(candidate)
    require(external is not None and external.phase == "observed")
    require(git.observed(head, candidate))
    return "observed"


def _consume(root, key, *, cancel_event, witness, observe):
    """Consume preexisting original state; uncertainty never causes another push.

    Invoke in an owned blocking thread only if its async caller joins that thread
    after cancellation. Retain InstallationCleanupPending.owner until cleanup completes.
    No public CLI/API or installation admission calls this unqualified producer.
    """
    require(type(cancel_event) is Event and type(witness) is InstallationWitness)
    witness._acquire()
    entered = False
    try:
        with original_state(root, key) as state:
            entered = True
            try:
                session = witness._bind(state, cancel_event)
                git = witness._git = InstallationGit(state, cancel_event)
                git.__enter__()
                try:
                    outcome = (
                        _observe(state, git, session) if observe else _reserve(state, git, session)
                    )
                except WitnessConflict:
                    outcome = (
                        "unknown"
                        if state.value["phase"] in ("dispatched", "observed")
                        else "conflict"
                    )
                except IntentError:
                    if state.value["phase"] not in ("dispatched", "observed"):
                        raise
                    outcome = "unknown"
            finally:
                if not witness.close():
                    raise InstallationCleanupPending(witness) from None
    finally:
        if not entered and not witness.close():
            raise InstallationCleanupPending(witness) from None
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


def reserve_intent(root, key, *, cancel_event, witness):
    """Consume existing original dispatch authority; retain uncertain cleanup."""
    return _consume(root, key, cancel_event=cancel_event, witness=witness, observe=False)


def observe_reserved_intent(root, key, *, cancel_event, witness):
    """Read an already observed reservation; missing state is never repaired.

    The result is observation metadata, not permission for any subsequent effect.
    The caller must join this blocking operation and retain uncertain cleanup.
    """
    return _consume(root, key, cancel_event=cancel_event, witness=witness, observe=True)
