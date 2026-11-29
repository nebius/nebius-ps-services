"""Bound frozen remaining work before an untouched final-HEAD repair cursor.

This owner never edits repair control, increments a repair budget, credits a
gate, runs a check, or creates a worker. Execution owns every task effect.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re

SCHEMA = "agentic-sdlc/prerequisite-work-v1"
POINTER = "agentic-sdlc/prerequisite-work-pointer-v1"
PERMIT = "agentic-sdlc/prerequisite-assignment-v1"
COMPLETION = "agentic-sdlc/prerequisite-work-completion-v1"
INVALIDATED = "agentic-sdlc/prerequisite-work-invalidated-v1"
MAX_TASKS = 256
SHA = re.compile(r"[0-9a-f]{64}\Z")


def _owner():
    import repair_control
    return repair_control


def _require(condition, message):
    if not condition:
        raise _owner().RepairControlError("PREREQUISITE_WORK_INVALID", message)


def _digest(value):
    return _owner()._digest(value)


def _record_digest(value):
    from workflow_state import digest
    return digest(value)


def _basis_digest(value):
    import workflow_execution as engine
    return engine.canonical_digest(value)


def _root(run, execution):
    _owner()._feature_id(execution)
    return Path(run) / "repairs" / execution / "prerequisite-work"


def _read(path, *, optional=False, read_record=None):
    path = Path(path)
    if read_record is not None:
        value = read_record(path, optional=optional)
    else:
        _require(not path.is_symlink(), "prerequisite record is symlinked")
        if optional and not path.exists():
            return None
        _require(path.is_file() and path.stat().st_size <= _owner().MAX_REPAIR_RECORD_BYTES,
                 "prerequisite record is missing or oversized")
        from workflow_state import WorkflowError, read
        try:
            value = read(path)
        except WorkflowError as error:
            raise _owner().RepairControlError(error.code, str(error)) from error
    _require(value is None and optional or isinstance(value, dict), "prerequisite record is malformed")
    return value


def _relative(run, path):
    path = Path(path)
    _require(path.is_absolute() and ".." not in path.parts and path.is_relative_to(run),
             "prerequisite input is outside its run")
    return path.relative_to(run).as_posix()


def _signed(value, schema):
    _require(isinstance(value, dict) and value.get("schema") == schema
             and isinstance(value.get("sha256"), str) and SHA.fullmatch(value["sha256"])
             and value["sha256"] == _digest({k: v for k, v in value.items() if k != "sha256"}),
             "prerequisite immutable identity changed")
    return value


def _seal(value):
    value = {**value, "sha256": _digest(value)}
    _owner()._bounded_record(value)
    _owner()._reject_sensitive(value)
    return value


def _repair_identity(control):
    # Admission freezes the complete control, including all budgets, immutable
    # lineage pointers, route history, and the byte-equivalent cursor value.
    return dict(control)


def _repair_authority(run, execution):
    owner = _owner()
    control = owner._load_control(run, execution)
    cursor = control.get("revalidation")
    _require(control["status"] == "revalidation_required" and not control["suspended_repairs"]
             and isinstance(cursor, dict) and cursor.get("status") == "pending"
             and cursor.get("cursor") == 0 and cursor.get("completed_revalidation_ids") == []
             and cursor.get("integration_commit") is None and "helper_continuation" not in cursor,
             "prerequisite work requires an untouched successful repair cursor")
    owner._verify_revalidation_authority(run, control, cursor, require_current_gate=False)
    completion = _read(run / "repairs" / execution / "completions" / (cursor["repair_dispatch_id"] + ".json"))
    _require(completion.get("schema") == "agentic-sdlc/repair-completion-v1"
             and completion.get("result") == "succeeded" and completion.get("execution_id") == execution
             and completion.get("dispatch_id") == cursor["repair_dispatch_id"]
             and completion.get("sha256") == _digest({k: v for k, v in completion.items() if k != "sha256"}),
             "prerequisite work requires the exact successful completion")
    return control, completion


def _coordinator_identity(coordinator):
    return {key: coordinator.get(key) for key in (
        "schema", "owner", "execution_id", "run_id", "coordinator_session_sha256", "project_root",
        "selected_project_root", "project_scope", "git_common_dir", "base_branch", "base_head",
        "integration_worktree", "integration_branch", "plan_path", "plan_digest", "wave_ids", "task_waves",
        "validation_plan_sha256", "policy_sha256", "factory_epoch",
    )}


def _quiescent(run, execution, coordinator):
    import workflow_execution as engine
    from workflow_resources import active_leases
    from workflow_validation import require_quiescent
    require_quiescent(run, execution)
    _require(not any(item.get("execution_id") == execution for item in active_leases(run)),
             "prerequisite work requires released execution runtime leases")
    for wave_id in coordinator["wave_ids"]:
        wave = _read(engine.wave_path(run, execution, wave_id))
        _require(not wave.get("active_task_ids"), "prerequisite work requires drained workers")
    integration = Path(coordinator["integration_worktree"])
    _require(engine.head(integration) == coordinator["integration_head"] and engine.clean(integration)
             and engine.branch(integration) == coordinator["integration_branch"],
             "prerequisite integration identity is dirty or moved")


def _scope(run, execution, coordinator):
    import workflow_execution as engine
    tasks = {task.task_id: task for task in engine.parse_locked_plan(Path(coordinator["plan_path"]).read_text())}
    _require(set(tasks) == set(coordinator["task_waves"]) and len(tasks) <= MAX_TASKS,
             "prerequisite plan task inventory changed or exceeds its bound")
    waves, selected, predecessors, prefix = {}, {}, {}, {}
    for wave_id in coordinator["wave_ids"]:
        wave_path = engine.wave_path(run, execution, wave_id)
        wave = _read(wave_path)
        if wave["status"] in {"done", "superseded"}:
            _require(not waves, "remaining work is not a frozen future suffix")
            prefix[_relative(run, wave_path)] = _record_digest(wave)
            continue
        _require(wave["status"] in {"planned", "running"} and not wave.get("active_task_ids")
                 and not wave.get("admitted_task_ids") and not wave.get("integrated_task_ids")
                 and wave.get("base_head") in {None, coordinator["integration_head"]}
                 and wave.get("integration_head") is None
                 and wave.get("ready_task_ids") == wave["task_ids"],
                 "prerequisite wave already owns work or is not resource-free")
        waves[wave_id] = list(wave["task_ids"])
        for task_id in wave["task_ids"]:
            state = _read(engine.task_path(run, execution, wave_id, task_id))
            task = tasks[task_id]
            _require(state.get("status") == "planned" and not state.get("attempt")
                     and not state.get("assignment_digest") and not state.get("dispatched_at")
                     and not state.get("worker_session_hash") and not state.get("commit")
                     and not state.get("result_digest") and not state.get("finish_intent")
                     and state.get("task") == engine._task_json(task)
                     and state.get("task_definition_digest") == engine._task_definition_digest(task)
                     and not engine.assignment_path(run, execution, wave_id, task_id).exists(),
                     "prerequisite task is changed, started, or allocated")
            selected[task_id] = {"wave_id": wave_id, "task": state["task"],
                                 "task_definition_digest": state["task_definition_digest"]}
    _require(bool(selected), "there is no frozen remaining prerequisite work")
    for entry in selected.values():
        for dependency in entry["task"]["dependencies"]:
            if dependency in selected:
                continue
            wave_id = coordinator["task_waves"].get(dependency)
            _require(wave_id is not None, "prerequisite dependency is missing")
            state = _read(engine.task_path(run, execution, wave_id, dependency))
            wave = _read(engine.wave_path(run, execution, wave_id))
            admission = run / "execution" / execution / "admissions" / (dependency + ".json")
            result_path = engine.result_path(run, execution, wave_id, dependency)
            result, admitted = _read(result_path), _read(admission)
            _require(state.get("status") == "finished" and dependency in wave.get("admitted_task_ids", [])
                     and dependency in wave.get("integrated_task_ids", []) and wave["status"] == "done"
                     and admitted.get("result_digest") == result.get("result_digest"),
                     "prerequisite predecessor has no normal completed admission")
            for path, value in ((admission, admitted), (result_path, result)):
                predecessors[_relative(run, path)] = _record_digest(value)
    return {"waves": waves, "tasks": selected, "predecessors": predecessors, "prefix": prefix}


def _input_records(run, execution, coordinator, basis):
    records = {}
    paths = [run / "objective.json", run / "objective-impact/execution" / (execution + ".json"),
             run / "bases" / execution / (_basis_digest(basis) + ".json")]
    if coordinator.get("factory_epoch") is not None:
        binding = run / "factory/bindings" / (execution + ".json")
        pointer = _read(binding)
        paths += [binding, run / "factory/binding-history" / (pointer["sha256"] + ".json"),
                  run / "factory/epoch.json",
                  run / "factory/epochs" / (coordinator["factory_epoch"]["epoch_sha256"] + ".json")]
    for path in paths:
        records[_relative(run, path)] = _record_digest(_read(path))
    return records


def _plan_files(run, coordinator):
    plan = Path(coordinator["plan_path"])
    paths = [plan, *sorted(plan.parent.glob(plan.name + ".*"))]
    _require(3 <= len(paths) <= 32 and plan.with_suffix(plan.suffix + ".lock") in paths,
             "prerequisite locked plan or sidecars are missing")
    result = {}
    for path in paths:
        _require(path.is_file() and not path.is_symlink(), "prerequisite plan input is linked or not regular")
        data = path.read_bytes()
        result[_relative(run, path)] = {"sha256": hashlib.sha256(data).hexdigest(),
            "record_sha256": _record_digest(_read(path)) if path.suffix == ".json" else None}
    _require(result[_relative(run, plan)]["sha256"] == coordinator["plan_digest"],
             "prerequisite plan differs from its admitted digest")
    return result


def _historical(run, execution, identity, *, read_record=None):
    _require(isinstance(identity, str) and SHA.fullmatch(identity), "prerequisite receipt identity is malformed")
    value = _signed(_read(_root(run, execution) / "receipts" / (identity + ".json"),
                          read_record=read_record), SCHEMA)
    _require(value["sha256"] == identity and value.get("run_dir") == str(run)
             and value.get("execution_id") == execution and isinstance(value.get("scope"), dict)
             and 0 < len(value["scope"].get("tasks", {})) <= MAX_TASKS,
             "prerequisite receipt belongs to another scope")
    saved = value["repair"]
    cursor = saved.get("revalidation", {})
    _require(saved.get("status") == "revalidation_required" and not saved.get("suspended_repairs")
             and cursor.get("cursor") == 0 and cursor.get("completed_revalidation_ids") == []
             and cursor.get("integration_commit") is None and cursor.get("status") == "pending",
             "prerequisite receipt did not freeze an untouched cursor")
    root = run / "repairs" / execution
    classification = _read(root / "classifications" / (saved["current_classification_id"] + ".json"),
                           read_record=read_record)
    dispatch = _read(root / "dispatches" / (cursor["repair_dispatch_id"] + ".json"), read_record=read_record)
    event = _read(root / "events" / (saved["current_event_id"] + ".json"), read_record=read_record)
    completion = _read(root / "completions" / (cursor["repair_dispatch_id"] + ".json"), read_record=read_record)
    _require(classification.get("classification_id") == saved["current_classification_id"]
             and classification.get("event_id") == saved["current_event_id"]
             and _digest(_owner()._identity_payload(classification, "classification_id")) == classification["classification_id"]
             and dispatch.get("dispatch_id") == cursor["repair_dispatch_id"]
             and dispatch.get("classification_id") == classification["classification_id"]
             and dispatch.get("event_id") == event.get("event_id") == saved["current_event_id"]
             and _digest(_owner()._identity_payload(event, "event_id", "blocker_key")) == event["event_id"]
             and dispatch["dispatch_id"] == _digest({key: dispatch[key] for key in (
                 "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")})
             and completion == value["repair_completion"] and completion.get("result") == "succeeded"
             and completion.get("sha256") == _digest({k: v for k, v in completion.items() if k != "sha256"}),
             "prerequisite immutable repair authority changed")
    return value


def _projection(run, execution, value, *, read_record=None):
    coordinator = _read(run / "execution" / execution / "coordinator.json", read_record=read_record)
    _require(_coordinator_identity(coordinator) == value["coordinator"],
             "prerequisite coordinator plan or epoch changed")
    for relative, identity in {**value["records"], **value["scope"]["predecessors"], **value["scope"]["prefix"]}.items():
        _require(_record_digest(_read(run / relative, read_record=read_record)) == identity,
                 "prerequisite current inputs or predecessor evidence changed")
    for relative, identity in value["plan_files"].items():
        if identity["record_sha256"] is not None:
            _require(_record_digest(_read(run / relative, read_record=read_record)) == identity["record_sha256"],
                     "prerequisite plan sidecar changed")
    finished = True
    heads = {value["initial_head"]}
    for wave_id, task_ids in value["scope"]["waves"].items():
        wave = _read(run / "execution" / execution / "waves" / (wave_id + ".json"), read_record=read_record)
        _require(wave.get("task_ids") == task_ids, "prerequisite frozen wave closure changed")
        if wave.get("status") in {"integrated", "done"}:
            heads.add(wave.get("integration_head"))
        finished = finished and wave.get("status") == "done" and not wave.get("active_task_ids")
        for task in task_ids:
            state = _read(run / "execution" / execution / "tasks" / wave_id / (task + ".json"),
                          read_record=read_record)
            bound = value["scope"]["tasks"][task]
            _require(state.get("task") == bound["task"]
                     and state.get("task_definition_digest") == bound["task_definition_digest"],
                     "prerequisite task definition changed")
            finished = finished and state.get("status") == "finished" and task in wave.get("admitted_task_ids", []) \
                and task in wave.get("integrated_task_ids", [])
    _require(coordinator.get("integration_head") in heads, "prerequisite integration moved outside its frozen work")
    return coordinator, bool(finished)


def _completed(run, value, completed, *, read_record=None):
    _signed(completed, COMPLETION)
    _require(completed.get("receipt_sha256") == value["sha256"]
             and completed.get("cursor_id") == value["repair"]["revalidation"]["cursor_id"]
             and completed.get("execution_id") == value["execution_id"]
             and isinstance(completed.get("proofs"), dict) and bool(completed["proofs"]),
             "prerequisite completion belongs to another admission")
    for relative, identity in completed["proofs"].items():
        path = run / relative
        _require(_relative(run, path) == relative and _record_digest(
            _read(path, read_record=read_record)) == identity,
            "prerequisite completed evidence changed")
    return completed


def _post_begin_readiness(run, execution, value, pointer, *, read_record=None):
    root = run / "steering/readiness" / execution
    ready = _read(root / "current.json", optional=True, read_record=read_record)
    if ready is None:
        return False
    identity = ready.get("receipt_sha256")
    _require(isinstance(identity, str) and SHA.fullmatch(identity)
             and identity == _record_digest({k: v for k, v in ready.items() if k != "receipt_sha256"})
             and _read(root / (identity + ".json"), read_record=read_record) == ready,
             "prerequisite steering receipt changed")
    projection = {key: ready[key] for key in (
        "schema", "run_id", "execution_id", "objective_sha256", "objective_revision", "plan_path",
        "coordinator_session_sha256", "inputs",
    )}
    _require(ready.get("inputs_sha256") == _record_digest(projection), "steering input identity changed")
    inputs = ready.get("inputs", {})
    for task_id, task in value["scope"]["tasks"].items():
        state = _read(run / "execution" / execution / "tasks" / task["wave_id"] / (task_id + ".json"),
                      read_record=read_record)
        assignment = state.get("assignment_digest")
        if assignment is not None:
            _require(isinstance(assignment, str) and SHA.fullmatch(assignment), "task assignment identity changed")
            path = _root(run, execution) / "assignments" / (assignment + ".json")
            permit = _read(path, optional=True, read_record=read_record)
            if permit is None or inputs.get(_relative(run, path)) != _record_digest(permit):
                return False
    return (ready.get("execution_id") == execution and ready.get("run_id") == run.name
            and ready.get("plan_path") == _relative(run, Path(value["coordinator"]["plan_path"]))
            and inputs.get(_relative(run, _root(run, execution) / "current.json")) == _record_digest(pointer)
            and inputs.get(_relative(run, _root(run, execution) / "receipts" / (value["sha256"] + ".json")))
            == _record_digest(value))


def _invalidated(run, execution, value, *, read_record=None):
    invalidated = _read(_root(run, execution) / "invalidations" / (value["sha256"] + ".json"),
                        optional=True, read_record=read_record)
    if invalidated is None:
        return False
    _signed(invalidated, INVALIDATED)
    event = _read(run / "repairs" / execution / "events" / (invalidated["event_id"] + ".json"),
                  read_record=read_record)
    _require(invalidated.get("receipt_sha256") == value["sha256"]
             and invalidated.get("cursor_id") == value["repair"]["revalidation"]["cursor_id"]
             and event.get("event_id") == invalidated["event_id"]
             and _digest(_owner()._identity_payload(event, "event_id", "blocker_key")) == event["event_id"],
             "prerequisite invalidation lost its original failure")
    return True


def _require_failure_committed(run, execution, value, *, read_record=None):
    control = _read(run / "repairs" / execution / "repair-control.json", read_record=read_record)
    cursor = control.get("revalidation") or {}
    _require(control.get("current_event_id") != value["repair"].get("current_event_id")
             and cursor.get("cursor_id") != value["repair"]["revalidation"]["cursor_id"],
             "prerequisite invalidation awaits canonical failure publication")


def observe(run, execution, *, read_record=None):
    """Bounded JSON-only projection. Hints never certify current readiness."""
    run = Path(run)
    root = _root(run, execution)
    pointer = _read(root / "current.json", optional=True, read_record=read_record)
    pending = _read(root / "prepare.json", optional=True, read_record=read_record)
    if pending is not None:
        _signed(pending, SCHEMA)
        if _invalidated(run, execution, pending, read_record=read_record):
            _require_failure_committed(run, execution, pending, read_record=read_record)
            return None
        _require(pointer is not None and pointer.get("receipt_sha256") == pending["sha256"],
                 "prerequisite admission publication is incomplete")
    if pointer is None:
        return None
    _require(set(pointer) == {"schema", "receipt_sha256"} and pointer["schema"] == POINTER,
             "prerequisite selection is malformed")
    value = _historical(run, execution, pointer["receipt_sha256"], read_record=read_record)
    _require(pending == value, "prerequisite admission preparation changed")
    control = _read(run / "repairs" / execution / "repair-control.json", read_record=read_record)
    if _invalidated(run, execution, value, read_record=read_record):
        _require_failure_committed(run, execution, value, read_record=read_record)
        return None
    completed = _read(root / "completions" / (value["sha256"] + ".json"), optional=True, read_record=read_record)
    if completed is not None:
        _completed(run, value, completed, read_record=read_record)
        return {"status": "completed", "receipt_sha256": value["sha256"],
                "cursor_id": completed["cursor_id"], "next_recommended_skill": "sdlc-create-plan",
                "phase_skills": [],
                "readiness_verified": False, "completion_ready": False,
                "task_ids": list(value["scope"]["tasks"]), "waves": value["scope"]["waves"]}
    _require(_repair_identity(control) == value["repair"],
             "prerequisite current repair changed without its immutable invalidation")
    _, finished = _projection(run, execution, value, read_record=read_record)
    ready = _post_begin_readiness(run, execution, value, pointer, read_record=read_record)
    return {"status": "active", "receipt_sha256": value["sha256"],
            "cursor_id": value["repair"]["revalidation"]["cursor_id"],
            "next_recommended_skill": ("sdlc-classify-failure" if finished else
                                       "sdlc-implement-plan" if ready else "sdlc-auto-steering"),
            "phase_skills": (["sdlc-classify-failure"] if finished else
                             ["sdlc-auto-steering", "sdlc-implement-plan"]),
            "readiness_verified": False, "completion_ready": finished,
            "task_ids": list(value["scope"]["tasks"]), "waves": value["scope"]["waves"]}


def _allocation_cursor(run, execution, read_record):
    """Authenticate only the bounded ordinary pending cursor, without live gates."""
    owner = _owner()
    root = Path(run) / "repairs" / execution

    def read(path):
        return _read(path, read_record=read_record)

    def identified(directory, identity, schema, key, *derived):
        _require(isinstance(identity, str) and SHA.fullmatch(identity), "invalid repair identity")
        value = read(root / directory / (identity + ".json"))
        _require(value.get("schema") == schema and value.get(key) == identity
                 and value.get("execution_id") == execution
                 and _digest(owner._identity_payload(value, key, *derived)) == identity,
                 "repair evidence identity changed")
        return value

    control = read(root / "repair-control.json")
    cursor, blocker = control.get("revalidation"), control.get("active_blocker")
    resumptions = control.get("resumptions")
    _require(control.get("schema") == owner.REPAIR_CONTROL_SCHEMA
             and control.get("execution_id") == execution
             and control.get("repair_policy") == owner._continuation().REPAIR_POLICY_ID
             and control.get("feature_dispatch_limit") is None
             and control.get("status") == "revalidation_required"
             and control.get("suspended_repairs") == []
             and isinstance(resumptions, dict) and len(resumptions) <= MAX_TASKS
             and all(isinstance(identity, str) and SHA.fullmatch(identity)
                     for pair in resumptions.items() for identity in pair)
             and isinstance(blocker, dict) and isinstance(cursor, dict),
             "no ordinary pending repair")
    _require(set(cursor) == {"schema", "classification_id", "repair_dispatch_id", "required",
                            "cursor_id", "status", "cursor", "completed_revalidation_ids", "integration_commit"}
             and cursor.get("schema") == "agentic-sdlc/revalidation-cursor-v2"
             and cursor.get("status") == "pending", "unsupported repair cursor")
    required, progress, completed = cursor["required"], cursor["cursor"], cursor["completed_revalidation_ids"]
    _require(isinstance(required, list) and 0 < len(required) <= len(owner.REVALIDATION_ROUTES)
             and type(progress) is int and 0 <= progress < len(required)
             and isinstance(completed, list) and len(completed) == progress
             and all(isinstance(identity, str) and SHA.fullmatch(identity) for identity in completed)
             and len(set(completed)) == len(completed)
             and (cursor["integration_commit"] is None if progress == 0 else
                  isinstance(cursor["integration_commit"], str)
                  and owner.COMMIT_RE.fullmatch(cursor["integration_commit"])),
             "repair progress is malformed")
    classification = identified("classifications", control.get("current_classification_id"),
                                owner.CLASSIFICATION_SCHEMA, "classification_id")
    event = identified("events", control.get("current_event_id"), owner.FAILURE_EVENT_SCHEMA,
                       "event_id", "blocker_key")
    invalidates = classification.get("invalidates")
    _require(isinstance(invalidates, list)
             and invalidates == [surface for surface in owner.REVALIDATION_ROUTES if surface in invalidates]
             and classification.get("status") == "routed"
             and classification.get("classification") != "CURRENT_CONTRACT_REVALIDATION"
             and classification.get("event_id") == event["event_id"]
             and classification.get("blocker_key") == event.get("blocker_key") == blocker.get("blocker_key")
             and classification.get("diagnosis_id") == control.get("current_diagnosis_id")
             and cursor["classification_id"] == classification["classification_id"]
             and required == [{"surface": surface, "next_recommended_skill": owner.REVALIDATION_ROUTES[surface]}
                              for surface in invalidates]
             and cursor["cursor_id"] == _digest({key: cursor[key] for key in
                                                ("schema", "classification_id", "repair_dispatch_id", "required")}),
             "repair cursor authority changed")
    if control.get("current_diagnosis_id") is not None:
        diagnosis = identified("diagnoses", control["current_diagnosis_id"], owner.DIAGNOSIS_SCHEMA, "diagnosis_id")
        _require(diagnosis.get("event_id") == event["event_id"]
                 and diagnosis.get("blocker_key") == event["blocker_key"], "repair diagnosis changed")

    # Inherited obligations are immutable classification references. Do not walk
    # historical suspension/resumption chains or invoke their effectful owners.
    inherited = classification.get("inherited_invalidations")
    _require(isinstance(inherited, list) and len(inherited) <= MAX_TASKS,
             "invalidation lineage is unavailable or exceeds its bound")
    expected = []
    for reference in inherited:
        _require(isinstance(reference, dict) and set(reference) == {"event_id", "classification_id", "surface"}
                 and isinstance(reference.get("surface"), str) and reference["surface"] in invalidates,
                 "invalidation lineage is malformed")
        source = identified("classifications", reference["classification_id"], owner.CLASSIFICATION_SCHEMA,
                            "classification_id")
        _require(source.get("event_id") == reference["event_id"]
                 and isinstance(source.get("invalidates"), list) and reference["surface"] in source["invalidates"],
                 "invalidation source changed")
        if reference not in expected:
            expected.append(reference)
    for surface in invalidates:
        reference = {"event_id": event["event_id"], "classification_id": classification["classification_id"],
                     "surface": surface}
        if reference not in expected:
            expected.append(reference)
    _require(control.get("invalidations") == expected, "repair obligations changed")

    dispatch_id = cursor["repair_dispatch_id"]
    _require(isinstance(dispatch_id, str) and SHA.fullmatch(dispatch_id), "invalid repair dispatch identity")
    dispatch = read(root / "dispatches" / (dispatch_id + ".json"))
    identity = {key: dispatch.get(key) for key in ("blocker_key", "ordinal", "classification_id",
                                                  "remedy_scale", "hypothesis", "evidence_reference")}
    _require(dispatch.get("dispatch_id") == dispatch_id == _digest(identity)
             and dispatch.get("event_id") == event["event_id"]
             and dispatch.get("classification_id") == classification["classification_id"]
             and dispatch.get("diagnosis_id") == control.get("current_diagnosis_id")
             and dispatch.get("blocker_key") == event["blocker_key"]
             and dispatch.get("status") == "dispatched" and dispatch.get("result") is None
             and dispatch.get("verification_reference") is None, "repair dispatch changed")
    completion = read(root / "completions" / (dispatch_id + ".json"))
    _require(set(completion) == {"schema", "execution_id", "dispatch_id", "result", "verification_reference",
                                "active_seconds_delta", "sha256"}
             and completion["schema"] == "agentic-sdlc/repair-completion-v1"
             and completion["execution_id"] == execution and completion["dispatch_id"] == dispatch_id
             and completion["result"] == "succeeded"
             and completion["sha256"] == _digest({key: value for key, value in completion.items() if key != "sha256"}),
             "repair successful completion changed")
    attempts = blocker.get("attempts")
    _require(isinstance(attempts, list) and len(attempts) <= 10 and all(isinstance(row, dict) for row in attempts)
             and blocker.get("status") == "revalidation_required" and blocker.get("stop_trigger") is None
             and type(blocker.get("total_attempts")) is int and len(attempts) <= blocker["total_attempts"] <= 10
             and type(blocker.get("active_seconds")) is int and blocker["active_seconds"] >= 0
             and type(control.get("feature_dispatches")) is int
             and control["feature_dispatches"] >= blocker["total_attempts"]
             and [row for row in attempts if row.get("dispatch_id") == dispatch_id] ==
             [{**dispatch, "status": "completed", "result": "succeeded",
               "verification_reference": completion["verification_reference"]}],
             "repair completed attempt changed")
    for index, identity in enumerate(completed):
        record = identified("revalidations", identity, owner.REVALIDATION_EVIDENCE_SCHEMA, "revalidation_id")
        _require(record.get("cursor_id") == cursor["cursor_id"]
                 and record.get("event_id") == event["event_id"]
                 and record.get("classification_id") == classification["classification_id"]
                 and record.get("repair_dispatch_id") == dispatch_id
                 and record.get("blocker_key") == event["blocker_key"]
                 and record.get("surface") == required[index]["surface"]
                 and record.get("next_recommended_skill") == required[index]["next_recommended_skill"]
                 and record.get("integration_commit") == cursor["integration_commit"],
                 "repair completed gate changed")
    return control, cursor


def allocation_prohibition(run, execution, wave_id, *, read_record=None):
    """Return a scheduling negative, never allocation or execution authority.

    Only ordinary authenticated pending revalidation is understood. Unknown,
    stale, partial or extended authority is unskippable. The caller must prove
    canonical wave membership and absence of allocations/reservations itself.
    A callback can bind all JSON reads to the scheduler's consistent snapshot.
    """
    from workflow_state import WorkflowError
    try:
        _root(run, execution)
        _require(isinstance(wave_id, str) and re.fullmatch(r"WAVE-[0-9]{3,}", wave_id), "invalid wave identity")
        control, cursor = _allocation_cursor(Path(run), execution, read_record)
        observed = observe(run, execution, read_record=read_record)
        if observed is not None:
            _require(observed.get("status") in {"active", "completed"}
                     and isinstance(observed.get("waves"), dict), "unknown prerequisite observation")
            if observed["status"] == "active" and wave_id in observed["waves"]:
                return None
        reason = ("pending_revalidation_without_prerequisite_work" if observed is None else
                  "pending_revalidation_after_prerequisite_work" if observed["status"] == "completed" else
                  "pending_revalidation_outside_prerequisite_work")
        proof = {"schema": "agentic-sdlc/allocation-prohibition-v1", "run_dir": str(run),
                 "execution_id": execution, "wave_id": wave_id, "control_sha256": _record_digest(control),
                 "cursor_id": cursor["cursor_id"], "cursor_position": cursor["cursor"],
                 "classification_id": cursor["classification_id"], "repair_dispatch_id": cursor["repair_dispatch_id"],
                 "reason": reason}
        if observed is not None:
            proof["prerequisite_work_sha256"] = observed["receipt_sha256"]
        return proof
    except (_owner().RepairControlError, WorkflowError, OSError, KeyError, TypeError, ValueError):
        # These are unavailable/malformed records, not evidence of prohibition.
        # Unexpected runtime/assertion failures remain visible to the caller.
        return None


def _live(run, execution, value, *, readiness=False):
    import workflow_execution as engine
    coordinator, _ = _projection(run, execution, value)
    engine._factory_admission(run, coordinator)
    basis = engine._verify_execution_objective_impact(run, execution, coordinator)
    _require(_basis_digest(basis) == value["basis_sha256"], "prerequisite settled basis changed")
    for relative, identity in value["plan_files"].items():
        path = run / relative
        _require(path.is_file() and not path.is_symlink()
                 and hashlib.sha256(path.read_bytes()).hexdigest() == identity["sha256"],
                 "prerequisite locked plan bytes changed")
    integration = Path(coordinator["integration_worktree"])
    _require(engine.head(integration) == coordinator["integration_head"], "prerequisite integration HEAD changed")
    if readiness:
        engine._require_steering(run, execution, Path(coordinator["plan_path"]))
    return coordinator


def _preparation(run, execution, control, cursor_id):
    root = _root(run, execution)
    pending = _read(root / "prepare.json", optional=True)
    pointer = _read(root / "current.json", optional=True)
    revoked = pending is not None and _invalidated(run, execution, _signed(pending, SCHEMA))
    if revoked:
        _require(pending["repair"]["revalidation"]["cursor_id"] != cursor_id,
                 "an invalidated prerequisite admission cannot be reactivated")
        _require_failure_committed(run, execution, pending)
    interrupted = not revoked and pending is not None and (pointer is None or pointer.get("receipt_sha256") != pending.get("sha256"))
    if interrupted:
        _signed(pending, SCHEMA)
        _require(pending.get("repair") == _repair_identity(control),
                 "interrupted prerequisite admission authority changed")
    return pending, pointer, interrupted


def begin(run, execution, cursor_id, session):
    owner = _owner()
    run = Path(run).resolve()
    owner._workflow_engine()
    from workflow_objectives import authorize_coordinator
    import workflow_execution as engine
    with owner._completion_transition_lock(run, execution, "succeeded"):
        authorize_coordinator(run, session, owner="agentic-sdlc")
        control, completion = _repair_authority(run, execution)
        _require(control["revalidation"]["cursor_id"] == cursor_id, "prerequisite cursor changed")
        root = _root(run, execution)
        pending, pointer, interrupted = _preparation(run, execution, control, cursor_id)
        existing = None if interrupted else observe(run, execution)
        if existing is not None and existing["cursor_id"] == cursor_id:
            _require(existing["status"] == "active", "completed prerequisite work cannot be readmitted")
            value = _historical(run, execution, existing["receipt_sha256"])
            _live(run, execution, value)
            return {"created": False, **existing}
        old_pointer = pointer
        if old_pointer is not None:
            previous = _historical(run, execution, old_pointer["receipt_sha256"])
            _require(previous["repair"]["revalidation"]["cursor_id"] != cursor_id,
                     "an invalidated prerequisite admission cannot be reactivated")
        coordinator = engine._load_coordinator(run, execution)
        _require(coordinator["status"] in {"tdd_sealed", "waves_running", "integrated"},
                 "prerequisite execution is not an open frozen candidate")
        engine._factory_admission(run, coordinator)
        basis = engine._verify_execution_objective_impact(run, execution, coordinator)
        if not interrupted:
            engine._require_steering(run, execution, Path(coordinator["plan_path"]))
        _quiescent(run, execution, coordinator)
        scope = _scope(run, execution, coordinator)
        value = _seal({"schema": SCHEMA, "run_dir": str(run), "execution_id": execution,
            "repair": _repair_identity(control), "repair_completion": completion,
            "coordinator": _coordinator_identity(coordinator), "initial_head": coordinator["integration_head"],
            "basis_sha256": _basis_digest(basis), "records": _input_records(run, execution, coordinator, basis),
            "plan_files": _plan_files(run, coordinator), "scope": scope})
        _require(not interrupted or pending == value, "interrupted prerequisite admission inputs changed")
        _require(not (root / "invalidations" / (value["sha256"] + ".json")).exists(),
                 "an invalidated prerequisite admission cannot be reactivated")
        owner._write_json_atomic(root / "prepare.json", value)
        owner._store_immutable(root / "receipts" / (value["sha256"] + ".json"), value, "prerequisite admission")
        owner._write_json_atomic(root / "current.json", {"schema": POINTER, "receipt_sha256": value["sha256"]})
        return {"created": True, **observe(run, execution)}


def _assignment(value, assignment):
    task = value["scope"]["tasks"].get(assignment.get("task_id"))
    _require(task is not None and assignment.get("execution_id") == value["execution_id"]
             and assignment.get("run_dir") == value["run_dir"] and assignment.get("wave_id") == task["wave_id"]
             and assignment.get("basis_sha256") == value["basis_sha256"]
             and assignment.get("plan_digest") == value["coordinator"]["plan_digest"]
             and assignment.get("write_claims") == task["task"]["write_claims"]
             and assignment.get("dependencies") == task["task"]["dependencies"]
             and assignment.get("conflict_domains") == task["task"]["conflict_domains"],
             "assignment is outside the frozen prerequisite closure")


def _permit(run, execution, assignment, *, optional=False):
    identity = assignment.get("assignment_digest")
    _require(isinstance(identity, str) and SHA.fullmatch(identity), "assignment digest is malformed")
    permit = _read(_root(run, execution) / "assignments" / (identity + ".json"), optional=optional)
    if permit is None:
        return None
    _signed(permit, PERMIT)
    value = _historical(run, execution, permit["receipt_sha256"])
    _assignment(value, assignment)
    _require(permit.get("assignment_digest") == identity and permit.get("assignment_sha256") == _record_digest(assignment)
             and permit.get("wave_id") == assignment["wave_id"] and permit.get("task_id") == assignment["task_id"],
             "prerequisite assignment permit changed")
    return permit


def require_action(run, execution, action, *, wave_id=None, task_id=None, assignment=None):
    """Called under the execution owner's lock, before its first effect."""
    run = Path(run)
    _require(action in {"allocate", "arm", "claim", "drain"}, "unknown prerequisite action")
    if action == "drain":
        return _permit(run, execution, assignment, optional=True) if assignment is not None else None
    control = _read(run / "repairs" / execution / "repair-control.json", optional=True)
    projection = observe(run, execution)
    if control is None or control.get("status") != "revalidation_required":
        # Existing ordinary repair/recovery rules remain the authority. A stale
        # prerequisite assignment may drain, but never gain a new first claim.
        if assignment is not None:
            _require(_permit(run, execution, assignment, optional=True) is None,
                     "a new failure invalidated prerequisite admission")
        pointer = _read(_root(run, execution) / "current.json", optional=True)
        if pointer is not None:
            previous = _historical(run, execution, pointer["receipt_sha256"])
            _require(wave_id not in previous["scope"]["waves"],
                     "a new failure invalidated further prerequisite allocations")
        return None
    _require(projection is not None and projection["status"] == "active",
             "pending revalidation requires its exact prerequisite admission before new work")
    value = _historical(run, execution, projection["receipt_sha256"])
    _require(wave_id in value["scope"]["waves"]
             and (task_id is None or task_id in value["scope"]["waves"][wave_id]),
             "task or wave is outside the frozen prerequisite closure")
    _live(run, execution, value, readiness=True)
    if assignment is not None:
        _assignment(value, assignment)
        _require(_permit(run, execution, assignment)["receipt_sha256"] == value["sha256"],
                 "assignment permit belongs to another continuation")
    return value


def bind_assignment(run, assignment):
    run = Path(run)
    execution = assignment["execution_id"]
    projection = observe(run, execution)
    control = _read(run / "repairs" / execution / "repair-control.json", optional=True)
    if control is None or control.get("status") != "revalidation_required":
        return None
    _require(projection is not None and projection["status"] == "active", "assignment has no prerequisite authority")
    value = _historical(run, execution, projection["receipt_sha256"])
    _live(run, execution, value)
    _assignment(value, assignment)
    permit = _seal({"schema": PERMIT, "receipt_sha256": value["sha256"],
        "assignment_digest": assignment["assignment_digest"], "assignment_sha256": _record_digest(assignment),
        "wave_id": assignment["wave_id"], "task_id": assignment["task_id"]})
    _owner()._store_immutable(_root(run, execution) / "assignments" / (assignment["assignment_digest"] + ".json"),
                             permit, "prerequisite assignment permit")
    return permit


def require_phase(run, execution, payload):
    projection = observe(Path(run), execution)
    if projection is None or projection["status"] != "active":
        return
    _require(payload.get("next_recommended_skill") in projection["phase_skills"]
             and payload.get("current_phase") == payload.get("next_recommended_skill")
             and payload.get("status") != "complete",
             "active prerequisite work requires its canonical owning phase")
    if payload["next_recommended_skill"] == "sdlc-implement-plan":
        _live(Path(run), execution, _historical(Path(run), execution, projection["receipt_sha256"]), readiness=True)


def require_gates_available(run, execution):
    projection = observe(Path(run), execution)
    _require(projection is None or projection["status"] != "active",
             "finish prerequisite work before gate credit, sealing or promotion")


def invalidate_for_failure(run, execution, event, control):
    """Failure owner calls before replacing control; an exact replay is inert."""
    run = Path(run)
    root = _root(run, execution)
    pointer = _read(root / "current.json", optional=True)
    pending = _read(root / "prepare.json", optional=True)
    if pointer is None and pending is None:
        return
    if pending is not None and (pointer is None or pointer.get("receipt_sha256") != pending.get("sha256")):
        value = _signed(pending, SCHEMA)
        _require(value.get("run_dir") == str(run) and value.get("execution_id") == execution,
                 "prerequisite preparation belongs to another run")
    else:
        value = _historical(run, execution, pointer["receipt_sha256"])
    if _read(root / "completions" / (value["sha256"] + ".json"), optional=True) is not None:
        return
    prior = _read(root / "invalidations" / (value["sha256"] + ".json"), optional=True)
    if prior is not None:
        _signed(prior, INVALIDATED)
        return
    _require(_repair_identity(control) == value["repair"], "prerequisite failure predecessor changed")
    # Preserve an interrupted preparation before a future admission may replace
    # its selector. No publication marker or task authority is manufactured.
    _owner()._store_immutable(root / "receipts" / (value["sha256"] + ".json"), value,
                             "invalidated prerequisite preparation")
    invalidated = _seal({"schema": INVALIDATED, "receipt_sha256": value["sha256"],
        "cursor_id": value["repair"]["revalidation"]["cursor_id"], "event_id": event["event_id"]})
    _owner()._store_immutable(root / "invalidations" / (value["sha256"] + ".json"), invalidated,
                             "prerequisite failure invalidation")


def complete(run, execution, receipt_sha256, session):
    owner = _owner()
    run = Path(run).resolve()
    owner._workflow_engine()
    import workflow_execution as engine
    from workflow_objectives import authorize_coordinator
    from workflow_resources import require_released
    from workflow_task_acceptance import verify_task
    from workflow_validation import verify_recorded_wave
    with owner._completion_transition_lock(run, execution, "succeeded"):
        authorize_coordinator(run, session, owner="agentic-sdlc")
        value = _historical(run, execution, receipt_sha256)
        root = _root(run, execution)
        saved = _read(root / "completions" / (receipt_sha256 + ".json"), optional=True)
        if saved is not None:
            _completed(run, value, saved)
            return {"created": False, "completion": saved}
        projection = observe(run, execution)
        _require(projection is not None and projection["status"] == "active"
                 and projection["receipt_sha256"] == receipt_sha256 and projection["completion_ready"],
                 "prerequisite work is incomplete or no longer current")
        coordinator = _live(run, execution, value)
        _quiescent(run, execution, coordinator)
        proofs = {}
        for wave_id, task_ids in value["scope"]["waves"].items():
            wave = _read(engine.wave_path(run, execution, wave_id))
            path, receipt = verify_recorded_wave(run, execution, wave, coordinator)
            proofs[_relative(run, path)] = _record_digest(receipt)
            for task_id in task_ids:
                assignment = _read(engine.assignment_path(run, execution, wave_id, task_id))
                permit = _permit(run, execution, assignment)
                _require(permit["receipt_sha256"] == receipt_sha256, "completed task belongs to another permit")
                proofs[_relative(run, _root(run, execution) / "assignments" /
                                 (assignment["assignment_digest"] + ".json"))] = _record_digest(permit)
                proofs[_relative(run, engine.assignment_path(run, execution, wave_id, task_id))] = _record_digest(assignment)
                state = _read(engine.task_path(run, execution, wave_id, task_id))
                result_path = engine.result_path(run, execution, wave_id, task_id)
                result = _read(result_path)
                engine._validate_result_record(result, assignment)
                require_released(run, assignment)
                accepted = verify_task(assignment, state["attempt"], result["tree"])
                _require(accepted is not None and result.get("task_acceptance_receipt_sha256") == accepted,
                         "prerequisite task has no current ordinary acceptance")
                admission_path = run / "execution" / execution / "admissions" / (task_id + ".json")
                admission = _read(admission_path)
                termination_path = Path(admission["termination_path"])
                termination = _read(termination_path)
                _require(termination_path.parent == run / "execution" / execution / "terminations"
                         and admission.get("schema") == "workflow/result-admission-v1"
                         and admission.get("assignment_digest") == assignment["assignment_digest"]
                         and admission.get("result_digest") == result["result_digest"]
                         and admission.get("termination_sha256") == engine.sha256_json(termination)
                         and termination.get("assignment_digest") == assignment["assignment_digest"]
                         and termination.get("worker_session_hash") == state.get("worker_session_hash")
                         and termination.get("status") == "terminated" and bool(termination.get("native_handle"))
                         and bool(termination.get("observation")), "prerequisite native admission changed")
                for path, record in ((result_path, result), (admission_path, admission), (termination_path, termination)):
                    proofs[_relative(run, path)] = _record_digest(record)
        completed = _seal({"schema": COMPLETION, "receipt_sha256": receipt_sha256,
            "cursor_id": value["repair"]["revalidation"]["cursor_id"],
            "execution_id": execution, "final_head": coordinator["integration_head"], "proofs": proofs})
        owner._store_immutable(root / "completions" / (receipt_sha256 + ".json"), completed,
                               "prerequisite work completion")
        return {"created": True, "completion": completed}
