"""Exact stopped-writer proofs for deferral, never successful task admission."""

from pathlib import Path

from workflow_state import WorkflowError, digest, read

SCHEMA = "workflow/deferred-writers-v1"


def repair_quiescence(run):
    """Observe stopped blocked writers without deferring or admitting them.

    Repair/adoption callers hold the run transition lock. This grants only
    helper maintenance; task claims and fresh basis qualification stay fenced.
    """
    from workflow_validation import require_quiescent
    from workflow_resources import require_released
    require_quiescent(run)
    require_released(run)
    active = {path.parents[1].name for path in (run / "execution").glob("*/waves/*.json")
              if read(path).get("active_task_ids")}
    if not active:
        require_no_live_writers(run)
        return {}
    from workflow_task_claims import inventory
    from workflow_helper_cohort import _candidate
    import workflow_execution as engine
    _, writers, reserved, _ = inventory(run)
    _require(reserved <= writers, "repair cannot adopt an unstarted writer reservation")
    observer = read(run / "run.json")["coordinator_session_sha256"]
    proofs = {execution: snapshot(run, execution, observer=observer) for execution in sorted(active)}
    for execution, wave, task in sorted(writers):
        assignment = read(engine.assignment_path(run, execution, wave, task))
        _candidate(run, engine._load_coordinator(run, execution), assignment)
    return proofs


def _require(condition, message):
    if not condition:
        raise WorkflowError("WRITER_NOT_QUIESCENT", message)


def require_no_live_writers(run, *, except_wave=None):
    """Retained active membership is historical only after verified deferral."""
    from workflow_continuation import verify_deferred
    checked = set()
    for path in sorted((run / "execution").glob("*/waves/*.json")):
        if (path.parents[1].name, path.stem) == except_wave:
            continue  # The revision owner verifies every target termination itself.
        if not read(path).get("active_task_ids"):
            continue
        execution = path.parents[1].name
        if execution not in checked:
            receipt = run / "unresolved-queue/executions" / (execution + ".json")
            if not receipt.exists():
                raise WorkflowError("WRITERS_ACTIVE", "terminate and admit or defer outstanding workers")
            verify_deferred(run, execution)
            checked.add(execution)


def snapshot(run, execution, *, observer=None):
    """Bind every retained wave and each current blocked, terminated allocation."""
    import workflow_execution as engine
    from workflow_reconcile import observe_termination
    from workflow_resources import require_released
    from workflow_task_claims import _wave, _task
    from workflow_validation import require_quiescent
    from workflow_worker_results import read_receipt

    require_quiescent(run, execution)
    coordinator = engine._load_coordinator(run, execution)
    declared = coordinator["wave_ids"]
    actual = {path.stem for path in (run / "execution" / execution / "waves").glob("*.json")}
    _require(len(declared) == len(set(declared)) and actual == set(declared),
             "deferred wave inventory changed")
    waves, tasks, mapping = {}, {}, {}
    for wave_id in declared:
        wave, _ = _wave(run, execution, wave_id, coordinator)
        waves[wave_id] = digest(wave)
        for task_id in wave["task_ids"]:
            _require(task_id not in mapping, "deferred task occurs in multiple waves")
            mapping[task_id] = wave_id
        for task_id in wave["active_task_ids"]:
            key = (execution, wave_id, task_id)
            _, state = _task(run, key, wave, coordinator)
            engine._validate_task_liveness(state)
            _require(state.get("status") == "running" and state.get("finish_intent") is None,
                     "deferral needs an exact stopped blocked attempt, not an unfinished transition")
            assignment_path = engine.assignment_path(run, *key)
            assignment = read(assignment_path)
            receipt_path, receipt = read_receipt(assignment, state)
            _require(receipt["worker_result"]["status"] == "blocked",
                     "deferral cannot replace ordinary successful result admission")
            if observer is not None:
                _require(receipt["coordinator_session_hash"] == observer,
                         "deferral termination has a foreign coordinator")
                observed, current, _ = observe_termination(
                    run, *key, Path(receipt["termination_path"]))
                _require(observed == assignment and current == state,
                         "stopped writer changed during deferral observation")
            require_released(run, assignment)
            tasks[wave_id + "/" + task_id] = {
                "assignment_path": str(assignment_path.relative_to(run)),
                "assignment_sha256": digest(assignment), "state_sha256": digest(state),
                "receipt_path": str(receipt_path.relative_to(run)),
                "receipt_sha256": receipt["receipt_sha256"],
                "termination_path": str(Path(receipt["termination_path"]).relative_to(run)),
                "termination_sha256": receipt["termination_sha256"],
            }
    _require(mapping == coordinator["task_waves"], "deferred coordinator task mapping changed")
    return {"schema": SCHEMA, "execution_id": execution, "waves": waves, "tasks": tasks}


def _shared(run):
    from workflow_objectives import validate_run
    if not validate_run(run)[0].get("shared_admission"):
        return None
    from workflow_projects import _capacity
    row = _capacity(run.parent.parent.parent)[1]["runs"].get(str(run))
    _require(row is not None and row["admitted"], "deferred shared owner is missing")
    return row


def preflight(run, execution, observer, *, retained=None):
    """No effects: target stopped evidence plus ordinary peer/runtime barriers."""
    from workflow_continuation import verify_deferred
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    require_quiescent(run)
    require_released(run)
    checked = set()
    for path in sorted((run / "execution").glob("*/waves/*.json")):
        peer = path.parents[1].name
        if peer == execution or peer in checked or not read(path).get("active_task_ids"):
            continue
        receipt = run / "unresolved-queue/executions" / (peer + ".json")
        _require(receipt.exists(), "a peer writer still holds a live allocation")
        verify_deferred(run, peer)
        checked.add(peer)
    value = snapshot(run, execution, observer=observer if retained is None else None)
    if retained is not None:
        _require(value == retained, "interrupted deferral stopped evidence changed")
    row = _shared(run)
    if row is not None:
        expected = {execution + "/" + key for key in value["tasks"]}
        held = set(row["workers"])
        _require(held == expected if retained is None else held <= expected,
                 "deferral shared worker reservations do not match stopped writers")
        _require(expected <= set(row["worktrees"]), "retained worker worktree charge is missing")
    return value


def require_reconciled_capacity(run, execution, proof):
    """Read-only consumer gate; a partial release never frees a live slot."""
    row = _shared(run)
    if row is None:
        return
    prefix = execution + "/"
    _require(not any(item.startswith(prefix) for item in row["workers"])
             and not any(item.startswith(prefix) for item in row["active_waves"] + row["waiting_waves"]),
             "finish the exact deferred worker capacity reconciliation")
    expected = {execution + "/" + key for key in proof["tasks"]}
    _require(expected <= set(row["worktrees"]), "deferred worker worktree charge was lost")


def release_stopped_slots(run, execution, proof):
    """Only the deferral owner calls this after publishing its immutable fence."""
    from workflow_projects import release_resources
    from workflow_continuation import _verify_deferred
    _require(_verify_deferred(run, execution, capacity=False).get("stopped_writers") == proof,
             "stopped slot release requires its exact published deferral")
    if _shared(run) is not None:
        release_resources(run, "workers", [execution + "/" + key for key in proof["tasks"]])
