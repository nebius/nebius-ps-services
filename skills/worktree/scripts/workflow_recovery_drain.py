"""Exact issued-worker completion, without allocation, retry or integration."""
from dataclasses import dataclass
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path

import workflow_hq as hq
from workflow_state import read

_SEAL = object()
_ACTIVE = ContextVar("issued_worker_recovery", default=None)


def historical_catalog(run, execution):
    """Only exact issued-worker reads use its retained producer helper bundle."""
    cap = _ACTIVE.get()
    if cap is None:
        return None
    hq.require(cap.run == run and cap.target[0] == execution, "recovery basis escapes its issued worker")
    check(cap, run, *cap.target)
    from workflow_runtime import binding
    return Path(binding(run)["catalog"])


@contextmanager
def _issued_basis(cap):
    token = _ACTIVE.set(cap)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def check(cap, run, execution, wave, task):
    hq.require(type(cap) is _Drain and cap.seal is _SEAL, "foreign recovery drain capability")
    return cap.check(run, execution, wave, task)


def snapshot(run):
    import workflow_execution as engine
    _, active, reserved, _ = recovery_inventory(run)
    rows = {}
    for key in sorted(active | reserved):
        state = read(engine.task_path(run, *key))
        if state.get("dispatched_at") is None:
            continue
        assignment = read(engine.assignment_path(run, *key))
        engine._validate_assignment_record(assignment)
        rows["/".join(key)] = {"assignment_digest": assignment["assignment_digest"],
                              "attempt": state["attempt"] + (state["status"] == "assigned"),
                              "worker_session_hash": state.get("worker_session_hash") or
                                                     state.get("reserved_native_session_sha256"),
                              "readiness": (hq.digest(read(run / "steering/readiness" / key[0] / "current.json"))
                                            if (run / "steering/readiness" / key[0] / "current.json").exists() else None)}
    return rows


def recovery_inventory(run):
    """Inspect retained claims before pin adoption, never grant writer effects."""
    from workflow_runtime import _RECORD_INSPECTION, adoption_pending
    from workflow_task_claims import inventory
    from workflow_state import lock
    with lock(run.parent):
        if not adoption_pending(run):
            return inventory(run)
        token = _RECORD_INSPECTION.set(run)
        try:
            result = inventory(run)
            hq.require(not result[1] and not result[2],
                       "retained unpinned writers must finish before coordinator replacement or historical closure")
            return result
        finally:
            _RECORD_INSPECTION.reset(token)


@contextmanager
def settled_allocations(run):
    """Hold owner locks while finish proves every allocation is stopped or unissued."""
    from workflow_state import try_lock
    from workflow_task_claims import inventory
    from workflow_prelaunch import require_unissued
    from workflow_validation import require_quiescent
    import workflow_execution as engine
    with ExitStack() as locks:
        # The caller holds the project lock, so this execution set cannot grow.
        coordinators = sorted((run / "execution").glob("*/coordinator.json"))
        for path in coordinators:
            locks.enter_context(try_lock(path.parent))
        require_quiescent(run)
        if not coordinators:
            from workflow_projects import _capacity
            row = _capacity(run.parents[2])[1]["runs"].get(str(run))
            entries = set((run / "execution").glob("*"))
            hq.require(not entries or entries == {run / "execution/interop.json"},
                       "recovery without executions has retained allocations")
            if entries:
                from workflow_interop import load, validate_contract_lease
                record, _ = hq.objectives.validate_run(run)
                lease = load(run)
                hq.require(lease is not None and lease["mode"] == "managed" and not lease["released"]
                           and lease["promoted_head"] is None and lease["source_integration_head"] is None
                           and lease["initial_head"] == record["source_head"], "prephase intake lease changed")
                validate_contract_lease(run, Path(record["project_root"]), record["source_head"])
            hq.require(not any((run / "resource-reservations").rglob("*.json"))
                       and not any((run / "factory/native-launches").glob("*.json"))
                       and not any((run / "factory/sessions").glob("*.json"))
                       and (row is None or not any(row[name] for name in (
                           "workers", "worktrees", "waiting_waves", "active_waves"))),
                       "recovery without executions has retained allocations")
            # Fresh HQ intake defers admission until ordinary coordinator resume.
            yield
            return
        tasks, active, reserved, waves = inventory(run)
        hq.require(reserved <= active, "recovery cannot settle a partial preparation reservation")
        for key in sorted(active):
            require_unissued(run, key, tasks[key], read(engine.task_path(run, *key)), waves[key[:2]][1])
        yield


def issued_readiness(run, execution, wave, task):
    """Authenticate a pre-transfer startup grant; no new launch or attempt."""
    value = hq.current(run)
    if value is None or value["mode"] != "recovering":
        return None
    expected = value["recovery"]["drain_inventory"].get("/".join((execution, wave, task)))
    hq.require(expected is not None, "worker was not issued before coordinator recovery")
    import workflow_execution as engine
    assignment = read(engine.assignment_path(run, execution, wave, task))
    state = read(engine.task_path(run, execution, wave, task))
    hq.require(assignment["assignment_digest"] == expected["assignment_digest"]
               and state["status"] == "assigned" and state["dispatched_at"] is not None
               and state["attempt"] + 1 == expected["attempt"], "issued startup grant changed")
    from workflow_readiness import _receipt, inputs, _outputs
    receipt = _receipt(run / "steering/readiness" / execution)
    hq.require(hq.digest(receipt) == expected["readiness"], "issued steering proof changed")
    projection = inputs(run, execution)
    projection["coordinator_session_sha256"] = receipt["coordinator_session_sha256"]
    projection["inputs_sha256"] = hq.digest({k: v for k, v in projection.items() if k != "inputs_sha256"})
    hq.require({k: v for k, v in receipt.items() if k != "receipt_sha256"}
               == {**projection, **_outputs(run, projection)}, "issued worker product inputs changed")
    return receipt


@dataclass(frozen=True)
class _Drain:
    run: Path
    session: str
    generation: int
    target: tuple
    seal: object

    def check(self, run, execution, wave, task):
        hq.require(type(self) is _Drain and self.seal is _SEAL and self.run == run
                   and self.target == (execution, wave, task), "foreign recovery drain capability")
        roles = hq.authorize_recovery(run, self.session, self.generation, "drain")
        expected = roles["recovery"]["drain_inventory"].get("/".join(self.target))
        hq.require(expected is not None, "task was not issued before coordinator recovery")
        import workflow_execution as engine
        assignment = read(engine.assignment_path(run, *self.target))
        state = read(engine.task_path(run, *self.target))
        engine._validate_assignment_record(assignment)
        hq.require(assignment["assignment_digest"] == expected["assignment_digest"]
                   and state["attempt"] == expected["attempt"]
                   and (expected["worker_session_hash"] is None or
                        state["worker_session_hash"] == expected["worker_session_hash"]),
                   "issued worker identity or attempt changed")
        if expected["worker_session_hash"] is None:
            # Ordinary (non-factory) issuance predates identity reservation.
            # Authenticate the original owner's immutable first-start claim.
            identity = state["worker_session_hash"]
            hq.require(hq.objectives.SHA.fullmatch(str(identity)), "worker has not claimed its issued assignment")
            claim = read(run / "execution" / execution / "sessions" / (identity + ".json"))
            hq.require(claim == {"execution_id": execution, "wave_id": wave, "task_id": task,
                                 "worker_session_hash": identity}, "original worker startup claim differs")
        return hq.objectives.validate_run(run)

    def observer(self, run, execution, wave, task, identity):
        self.check(run, execution, wave, task)
        roles = hq.current(run)
        # Preserve old observer evidence; it remains bound to this exact issued
        # task by the termination owner's assignment/session/attempt checks.
        issuers = {row["session_sha256"] for row in roles["coordinator_history"]}
        return identity in issuers | {hq.objectives.session_hash(self.session)}


def drain(run, session, generation, candidate):
    import workflow_execution as engine
    from workflow_worker_results import ingest_result
    required = {"execution", "wave", "task", "worker_result", "termination", "message"}
    hq.require(required <= set(candidate) <= required | {"regression_oracle_evidence"},
               "invalid issued-worker drain request")
    target = tuple(candidate[k] for k in ("execution", "wave", "task"))
    cap = _Drain(run, session, generation, target, _SEAL)
    with engine._execution_transition_lock(run, target[0]), _issued_basis(cap):
        cap.check(run, *target)
        hq.require_current_verifier(run)
        termination = Path(candidate["termination"])
        from workflow_resources import active_leases, release
        assignment = read(engine.assignment_path(run, *target))
        for lease in active_leases(run):
            if lease["assignment_digest"] == assignment["assignment_digest"]:
                release(run.parents[2], engine.assignment_path(run, *target), lease["resource"], session,
                        termination=termination, recovery=cap)
        if read(run / "run.json").get("fence"):
            from workflow_reconcile import reconcile_worker
            receipt = reconcile_worker(run, *target, termination, session, recovery=cap)
            return {"status": "RETAINED", "reconciliation": receipt}
        receipt = ingest_result(run, *target, candidate["worker_result"], termination, session, recovery=cap)
        if "receipt_path" not in receipt:
            return receipt  # Existing failure/correction owner retains its outcome.
        cap.check(run, *target)
        engine.finish_task(run, *target, Path(receipt["receipt_path"]), candidate["message"],
                           termination=termination, session_identity=session,
                           regression_oracle_evidence=candidate.get("regression_oracle_evidence"), recovery=cap)
        cap.check(run, *target)
        admitted = engine.admit_task(run, *target, termination, recovery=cap)
        return {"status": "DRAINED", "admission": admitted}
