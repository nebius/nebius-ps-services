"""Current task-writer exclusions over existing frozen plans and reservations.

Callers hold the project transition lock. This owner reads existing records;
it creates no claim lifecycle and never releases an uncertain reservation.
"""
from dataclasses import asdict
from pathlib import Path

from workflow_state import WorkflowError, read


def _require(condition, message):
    if not condition:
        raise WorkflowError("RECOVERY_REQUIRED", message)


def _assignment(run, key, state):
    """Resolve selected ownership while preserving the original task-row provenance."""
    import workflow_execution as e
    from workflow_support_revision import revision_for_path, revision_path
    execution, wave_id, task_id = key
    original_path = e.execution_dir(run, execution) / "assignments" / wave_id / (task_id + ".json")
    original = read(original_path)
    selected_path = e.assignment_path(run, *key)
    selected = read(selected_path)
    _require(selected.get("run_dir") == str(run)
             and tuple(selected.get(name) for name in ("execution_id", "wave_id", "task_id")) == key,
             "task claim assignment is foreign")
    e._validate_assignment_record(selected)
    _require(state.get("assignment_digest") == original.get("assignment_digest")
             or state.get("status") == "planned" and state.get("assignment_digest") is None,
             "task claim assignment differs from task state")
    current, current_path = selected, selected_path
    seen = set()
    while current_path != original_path:
        _require(len(seen) < 64 and current_path not in seen,
                 "task claim support ancestry is missing or cyclic")
        receipt, prior, revised = revision_for_path(run, execution, current_path)
        _require(current_path == revision_path(run, execution, receipt) and revised == current,
                 "task claim support publication changed")
        seen.add(current_path)
        if receipt.get("kind") == "stopped-baseline":
            # Claims follow each selected predecessor. The ultimate blocked
            # issuer remains a separate provenance path for result readers.
            current_path = Path(receipt["previous_assignment_path"])
            current = read(current_path)
        else:
            current_path = Path(receipt["old_assignment_path"])
            current = prior
    _require(current == original, "task claim support ancestry does not reach its original assignment")
    return selected


def _wave(run, execution, wave_id, coordinator, *, retiring=frozenset()):
    import workflow_execution as e
    e._require_id(execution, e.EXECUTION_ID_RE, "execution ID")
    e._require_id(wave_id, e.WAVE_ID_RE, "wave ID")
    value = read(e.wave_path(run, execution, wave_id))
    _require(value.get("schema") == e.WAVE_SCHEMA and value.get("execution_id") == execution
             and value.get("wave_id") == wave_id and wave_id in coordinator["wave_ids"],
             "task claim belongs to a foreign wave")
    for name in ("task_ids", "ready_task_ids", "active_task_ids", "admitted_task_ids"):
        ids = value.get(name)
        _require(isinstance(ids, list) and all(isinstance(item, str) and e.TASK_ID_RE.fullmatch(item) for item in ids)
                 and len(ids) == len(set(ids)) and set(ids) <= set(value["task_ids"]),
                 "task claim wave membership is invalid")
    groups = [set(value[name]) for name in ("ready_task_ids", "active_task_ids", "admitted_task_ids")]
    _require(not any(left & right for i, left in enumerate(groups) for right in groups[i + 1:]),
             "task claim has contradictory wave membership")
    if value.get("status") == "superseded":
        from workflow_reconcile import validate_retained_wave
        _require(not groups[0] and not groups[1]
                 and value.get("superseded_task_ids") == value["task_ids"],
                 "superseded task claim membership changed")
        validate_retained_wave(run, execution, value)
    else:
        _require(set().union(*groups) == set(value["task_ids"]), "task claim wave partition is incomplete")
        for task_id in value["ready_task_ids"]:
            state = read(e.task_path(run, execution, wave_id, task_id))
            _require(state.get("status") == "planned" and state.get("assignment_digest") is None
                     and not e.assignment_path(run, execution, wave_id, task_id).exists(),
                     "ready task claim hides an allocated writer")
        for task_id in value["admitted_task_ids"]:
            state = read(e.task_path(run, execution, wave_id, task_id))
            assignment = _assignment(run, (execution, wave_id, task_id), state)
            result = read(e.result_path(run, execution, wave_id, task_id))
            admitted = read(e.execution_dir(run, execution) / "admissions" / (task_id + ".json"))
            stopped_projection = ((execution, wave_id, task_id) in retiring and state.get("status") == "superseded")
            _require((state.get("status") == "finished" or stopped_projection)
                     and admitted.get("schema") == "workflow/result-admission-v1"
                     and admitted.get("task_id") == task_id
                     and admitted.get("assignment_digest") == result.get("assignment_digest") == assignment["assignment_digest"]
                     and admitted.get("basis_sha256") == result.get("basis_sha256") == assignment["basis_sha256"]
                     and result.get("schema") == e.RESULT_SCHEMA and result.get("owner") == assignment["owner"]
                     and result.get("status") in {"implemented", "verified_no_change"}
                     and all(result.get(name) == assignment[name] for name in ("execution_id", "wave_id", "task_id"))
                     and type(result.get("attempt")) is int and result["attempt"] == state.get("attempt")
                     and result.get("worker_session_hash") == state.get("worker_session_hash")
                     and admitted.get("result_digest") == state.get("result_digest") == result.get("result_digest")
                     == e.sha256_json({k: v for k, v in result.items() if k != "result_digest"}),
                     "admitted task claim lost its ordinary admission")
    return value, coordinator


def _task(run, key, wave, coordinator):
    import workflow_execution as e
    execution, wave_id, task_id = key
    _require(task_id in wave["task_ids"] and coordinator["task_waves"].get(task_id) == wave_id,
             "task claim is absent from its frozen wave")
    state = read(e.task_path(run, *key))
    task = e._task_plan_from_state(state)
    _require(state.get("wave_id") == wave_id and task.task_id == task_id
             and state.get("task_definition_digest") == e._task_definition_digest(task),
             "task claim definition changed")
    assignment_file = e.assignment_path(run, *key)
    assignment = read(assignment_file) if assignment_file.exists() else None
    if assignment is None:
        _require(state.get("status") == "planned" and state.get("assignment_digest") is None,
                 "allocated task claim lost its assignment")
        plan_path, plan_digest = Path(coordinator["plan_path"]), coordinator["plan_digest"]
    else:
        assignment = _assignment(run, key, state)
        basis = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
        plan_path, plan_digest = Path(basis["plan_path"]), basis["plan_digest"]
        expected = {"write_claims": [asdict(item) for item in task.write_claims],
                    "conflict_domains": list(task.conflict_domains), "dependencies": list(task.dependencies)}
        _require(all(assignment.get(name) == value for name, value in expected.items()),
                 "task claim assignment changed its frozen ownership")
    _require(plan_path.parent == run / "plans" and not plan_path.is_symlink()
             and e.sha256_bytes(plan_path.read_bytes()) == plan_digest,
             "task claim frozen plan changed")
    frozen_tasks = e.parse_locked_plan(plan_path.read_text())
    from workflow_resource_scopes import verify
    verify(run, execution, plan_path, frozen_tasks)
    frozen = [item for item in frozen_tasks if item.task_id == task_id]
    _require(len(frozen) == 1 and task == frozen[0], "task claim is not the exact frozen task")
    return task, state


def _revision_retirement(run, prepared, declared):
    """Authenticate exact stopped writers before reading partial projections."""
    import workflow_execution as e
    from workflow_revision import _directory, _read
    from workflow_reconcile import observe_termination, validate_retained_wave
    from workflow_state import digest
    _require(isinstance(prepared, dict), "retired revision proof is missing")
    execution, wave_id = prepared.get("execution_id"), prepared.get("wave_id")
    _require((execution, wave_id) in declared, "retiring revision wave is unknown")
    receipt = _read(_directory(run, execution, prepared.get("revision_id"), "test") / "prepare.json",
                    "workflow/test-revision-prepare-v1")
    wave = read(e.wave_path(run, execution, wave_id))
    _require(receipt == prepared and receipt.get("helper_adoption") is None
             and not wave.get("integrated_task_ids")
             and wave["status"] not in {"integrating", "integrated", "done", "failed"},
             "retiring revision does not bind an exact unmerged test wave")
    if wave["status"] == "superseded":
        _require(wave.get("test_revision_id") == receipt["revision_id"], "retired revision identity changed")
        retained = validate_retained_wave(run, execution, wave)
        _require({row["task_id"] for row in retained["assignments"]}
                 == {row["task_id"] for row in receipt["writers"]}, "retired revision writer set changed")
    result = set()
    for row in receipt["writers"]:
        key = (execution, wave_id, row["task_id"])
        assignment, state, observed = observe_termination(run, *key, Path(row["termination_path"]))
        proof = run / row["proof_path"]
        _require(state["status"] in {row["proof"]["prior_status"], "superseded"}
                 and (proof.exists() and read(proof) == row["proof"]
                      or not proof.exists() and state["status"] == row["proof"]["prior_status"])
                 and (wave["status"] != "superseded" or state["status"] == "superseded")
                 and row["proof"]["assignment_digest"] == assignment["assignment_digest"]
                 and row["proof"]["termination_sha256"] == digest(observed),
                 "retired revision writer termination changed")
        e._validate_assignment_record(assignment)
        result.add(key)
    return result


def inventory(run, *, retiring_revision=None):
    """Resolve every active/reserved writer, including interrupted transitions."""
    import workflow_execution as e
    run = Path(run)
    waves, active, declared = {}, set(), set()
    coordinators = {}
    deferred = set()
    for path in sorted((run / "execution").glob("*/coordinator.json")):
        execution = path.parent.name
        coordinator = e._load_coordinator(run, execution)
        ids = coordinator.get("wave_ids")
        _require(coordinator.get("execution_id") == execution and isinstance(ids, list)
                 and all(isinstance(item, str) and e.WAVE_ID_RE.fullmatch(item) for item in ids)
                 and len(ids) == len(set(ids)) and isinstance(coordinator.get("task_waves"), dict),
                 "task claim coordinator inventory is invalid")
        coordinators[execution] = coordinator
        from workflow_unresolved_recovery import frozen, require_execution_open
        if coordinator.get("status") == "deferred" or frozen(run, execution):
            from workflow_continuation import verify_deferred
            verify_deferred(run, execution)
            deferred.add(execution)
        else:
            require_execution_open(run, execution)
        declared.update((execution, wave_id) for wave_id in ids)
    actual = {(path.parents[1].name, path.stem) for path in (run / "execution").glob("*/waves/*.json")}
    _require(actual == declared, "task claim wave inventory differs from its coordinator")
    retiring = _revision_retirement(run, retiring_revision, declared) if retiring_revision is not None else set()
    mappings = {execution: {} for execution in coordinators}
    for identity in sorted(declared):
        wave, coordinator = _wave(run, *identity, coordinators[identity[0]], retiring=retiring)
        waves[identity] = (wave, coordinator)
        for task_id in wave["task_ids"]:
            _require(task_id not in mappings[identity[0]], "task claim appears in multiple waves")
            mappings[identity[0]][task_id] = identity[1]
        if identity[0] not in deferred:
            active.update((*identity, task) for task in wave["active_task_ids"])
    _require(all(coordinators[key]["task_waves"] == value for key, value in mappings.items()),
             "task claim mapping differs from its coordinator")
    retired = {key for key in retiring if waves[key[:2]][0]["status"] == "superseded"}
    reserved = set()
    shared = e.validate_run(run)[0].get("shared_admission")
    if shared:
        from workflow_projects import _capacity
        row = _capacity(run.parent.parent.parent)[1]["runs"].get(str(run))
        _require(row is not None and row["admitted"], "shared task claim owner is missing")
        for value in row["workers"]:
            if value.startswith("diagnostic/"):
                continue
            key = tuple(value.split("/"))
            _require(len(key) == 3 and key[:2] in waves, "shared task reservation has an unknown owner")
            e._require_id(key[2], e.TASK_ID_RE, "task ID")
            if key not in retired:
                reserved.add(key)
        _require(active <= reserved, "active task lost its shared worker reservation")
        _require(all("/".join(key) in row["worktrees"] for key in active | reserved | retired),
                 "task claim lost its shared physical worktree reservation")
    tasks, states = {}, {}
    from workflow_capacity import digest, policy
    for execution, wave_id in sorted({key[:2] for key in active | reserved}):
        path = run / "resource-reservations" / f"{execution}-{wave_id}.json"
        _require(path.is_file() and not path.is_symlink(), "task claim lost its whole-wave reservation")
        _require(read(path) == {"schema": "workflow/wave-reservation-v1", "execution_id": execution,
                               "wave_id": wave_id, "task_ids": waves[(execution, wave_id)][0]["task_ids"],
                               "policy_sha256": digest(policy(run, execution_id=execution))},
                 "task claim whole-wave reservation changed")
    for key in sorted(active | reserved):
        wave, coordinator = waves[key[:2]]
        tasks[key], states[key] = _task(run, key, wave, coordinator)
        if key not in active:
            if key[2] in wave["admitted_task_ids"]:
                _require(states[key]["status"] == "finished"
                         or key in retiring and states[key]["status"] == "superseded",
                         "admitted task claim is not finished")
            else:
                _require(key[2] in wave["ready_task_ids"] and states[key]["status"] == "planned",
                         "interrupted task reservation cannot be reconciled")
    return tasks, active, reserved, waves


def select(run, execution, wave_id, eligible):
    """Resume exact interrupted reservations, then filter only new candidates."""
    import workflow_execution as e
    tasks, active, reserved, waves = inventory(run)
    wave, coordinator = waves[(execution, wave_id)]
    replay = []
    for key in sorted(reserved - active):
        prior_wave = waves[key[:2]][0]
        if key[2] in prior_wave["admitted_task_ids"]:
            continue  # Admission precedes resource release; it still holds claims.
        _require(key[:2] == (execution, wave_id) and key[2] in eligible,
                 "reconcile interrupted worker reservation before new allocation")
        replay.append(key[2])
    for key in active | reserved:
        if key[:2] == (execution, wave_id):
            _require(not any(e.tasks_conflict(tasks[key], task) for other, task in tasks.items() if other != key),
                     "existing writer claims conflict; active replay cannot be filtered")
    from workflow_validation_isolation import require_worker_compatible
    for key in active | reserved:
        if key[:2] == (execution, wave_id):
            require_worker_compatible(run, key, tasks[key])
    selected, selected_tasks = [], []
    for task_id in eligible:
        key = (execution, wave_id, task_id)
        if key in active or task_id in replay:
            continue
        task, _ = _task(run, key, wave, coordinator)
        try:
            require_worker_compatible(run, key, task)
        except WorkflowError as error:
            if error.code != "VALIDATION_ISOLATION_BUSY":
                raise
            continue
        if not any(e.tasks_conflict(task, peer) for peer in tasks.values()):
            _require(not any(e.tasks_conflict(task, peer) for peer in selected_tasks),
                     "selected task claims conflict inside the frozen wave")
            selected.append(task_id)
            selected_tasks.append(task)
    return replay, selected, len(active | reserved)


def require_writer(run, execution, wave_id, task_id):
    """Require writer ownership and return the verified active set under the lock."""
    import workflow_execution as e
    tasks, active, _reserved, _waves = inventory(run)
    key = (execution, wave_id, task_id)
    _require(key in active, "task writer does not own an active claim")
    from workflow_validation_isolation import require_worker_compatible
    require_worker_compatible(run, key, tasks[key])
    _require(not any(e.tasks_conflict(tasks[key], task) for other, task in tasks.items() if other != key),
             "task writer conflicts with active or reserved ownership")
    return active
