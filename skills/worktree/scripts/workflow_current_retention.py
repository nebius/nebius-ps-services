"""Protected physical evidence owned by an admitted current-contract generation.

This retains stopped historical workers. It never deletes resources, releases
capacity, creates a sealed revision, or certifies historical task acceptance.
"""
from pathlib import Path

import workflow_current_revalidation as current
import workflow_execution as engine
import workflow_protected_retention as protected
import workflow_unresolved_recovery as recovery
from workflow_state import digest, read


def require(condition, message):
    if not condition:
        raise engine.ExecutionError("RETIREMENT_REQUIRED", message)


def _generation(run, execution, generation):
    """Replay the existing immutable generation and counted authority owners."""
    import workflow_factory as factory
    intent = current._intent(run, execution, generation)
    root = current._root(run, execution, generation)
    admitted = read(root / "complete.json")
    attempt = read(root / "dispatch.json")["attempt"]
    owner = recovery._owner()
    classification = owner._load_classification(run, execution, attempt["classification_id"])
    authority = current.authority(run, execution, classification, attempt["dispatch_id"])
    require(admitted.get("schema") == current.SCHEMA + "/admitted"
            and admitted.get("generation") == generation
            and admitted.get("intent_sha256") == intent["sha256"]
            and admitted.get("dispatch_id") == attempt["dispatch_id"]
            and read(run / "repairs" / execution / "dispatches" / (attempt["dispatch_id"] + ".json")) == attempt,
            "current-contract retention lost its admitted generation")
    events = [row for row in recovery.history(run, execution) if row["sha256"] == admitted["recovery_sha256"]]
    require(len(events) == 1 and events[0]["action"] == "revalidate"
            and events[0]["payload"]["generation"] == generation
            and events[0]["payload"]["result"]["attempt"] == attempt,
            "current-contract retention lost its immutable recovery event")
    require(factory.binding(run, execution, current=False, reference=digest(admitted["binding"]))
            == admitted["binding"], "current-contract retention generation binding changed")
    return intent, admitted, authority


def _native(run, execution, assignment, state, path, identity, *, hash_record=digest):
    require(path.absolute().parent == engine.execution_dir(run, execution) / "terminations",
            "retained termination escapes its execution")
    value = read(path)
    require(hash_record(value) == identity and value.get("schema") == "workflow/worker-termination-v1"
            and value.get("assignment_digest") == assignment["assignment_digest"]
            and value.get("worker_session_hash") == state.get("worker_session_hash")
            and value.get("status") == "terminated" and value.get("native_handle")
            and value.get("observation") and isinstance(value.get("observer_session_hash"), str)
            and recovery.HASH.fullmatch(value["observer_session_hash"]),
            "current-contract retained writer lacks exact historical native termination")
    return value


def _stopped(run, execution, generation, intent, assignment, state, wave):
    from workflow_reconcile import validate_retained_wave
    key = wave["wave_id"] + "/" + assignment["task_id"]
    stopped = intent["retained"].get("stopped_writers", {}).get("tasks", {}).get(key)
    require(isinstance(stopped, dict) and wave.get("current_contract_revision_id") == generation
            and wave.get("status") == "superseded" and not wave.get("integrated_task_ids")
            and state.get("status") == "superseded"
            and digest({**state, "status": "running"}) == stopped["state_sha256"]
            and engine.assignment_path(run, execution, wave["wave_id"], assignment["task_id"])
            == run / stopped["assignment_path"] and digest(assignment) == stopped["assignment_sha256"],
            "current-contract superseded writer changed")
    retention = validate_retained_wave(run, execution, wave)
    rows = [row for row in retention["assignments"] if row["task_id"] == assignment["task_id"]]
    require(len(rows) == 1, "current-contract retained membership changed")
    proof = read(run / rows[0]["proof_path"])
    expected = {"schema": "workflow/writer-reconciliation-v1", "execution_id": execution,
                "wave_id": wave["wave_id"], "task_id": assignment["task_id"],
                "assignment_digest": assignment["assignment_digest"], "basis_sha256": assignment["basis_sha256"],
                "termination_sha256": stopped["termination_sha256"], "retained_worktree": assignment["worktree"],
                "retained_branch": assignment["branch"], "disposition": "superseded", "prior_status": "running",
                "current_contract_revision_id": generation}
    require(proof == expected, "current-contract writer reconciliation changed")
    observation = _native(run, execution, assignment, state, run / stopped["termination_path"],
                          stopped["termination_sha256"])
    return observation, {"kind": "stopped", "proof_sha256": digest(proof),
                         "retention_sha256": digest(retention)}


def _integrated(run, execution, intent, authority, coordinator, assignment, state, wave):
    from workflow_validation import verify_failed_wave_receipt
    require(wave.get("status") == "failed" and state.get("status") == "finished"
            and wave["wave_id"] == intent["retained"]["coordinator"].get("active_wave")
            and assignment["task_id"] in wave.get("admitted_task_ids", [])
            and assignment["task_id"] in wave.get("integrated_task_ids", [])
            and engine._validated_wave_failure(run, execution, wave) == authority
            and wave["combined_failure"]["validation_failure"] == intent["failed_validation"]
            and engine._wave_satisfied(run, execution, coordinator, wave["wave_id"]),
            "current-contract failed wave lacks its exact corrective resolution")
    failed = verify_failed_wave_receipt(run, execution, intent["failed_validation"])
    result = read(engine.result_path(run, execution, wave["wave_id"], assignment["task_id"]))
    engine._validate_result_record(result, assignment)
    require(state.get("result_digest") == result["result_digest"]
            == failed["target"]["inputs"][assignment["task_id"]]
            and result.get("worker_session_hash") == state.get("worker_session_hash"),
            "current-contract retained result changed")
    admission = read(engine.execution_dir(run, execution) / "admissions" / (assignment["task_id"] + ".json"))
    require(set(admission) == {"schema", "task_id", "assignment_digest", "basis_sha256", "result_digest",
                               "termination_path", "termination_sha256"}
            and admission["schema"] == "workflow/result-admission-v1"
            and admission["task_id"] == assignment["task_id"]
            and admission["assignment_digest"] == assignment["assignment_digest"]
            and admission["basis_sha256"] == assignment["basis_sha256"]
            and admission["result_digest"] == result["result_digest"],
            "current-contract historical result admission changed")
    observation = _native(run, execution, assignment, state, Path(admission["termination_path"]),
                          admission["termination_sha256"], hash_record=engine.sha256_json)
    return observation, {"kind": "integrated-failed", "proof_sha256": digest(admission),
                         "result_sha256": digest(result), "failure_sha256": digest(wave["combined_failure"]),
                         "resolution_sha256": digest(wave["failure_resolution"])}


def _context(run, execution, wave_id, task_id, *, generation=None):
    from workflow_continuation import _candidate
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_revision_retirement import _identity
    coordinator = engine._load_coordinator(run, execution)
    generation = generation or coordinator.get("current_contract_generation")
    intent, admitted, authority = _generation(run, execution, generation)
    assignment_path = engine.assignment_path(run, execution, wave_id, task_id)
    assignment = read(assignment_path)
    engine._validate_assignment_record(assignment)
    state = read(engine.task_path(run, execution, wave_id, task_id))
    engine._validate_task_liveness(state)
    wave = read(engine.wave_path(run, execution, wave_id))
    require(assignment.get("run_dir") == str(run)
            and tuple(assignment.get(k) for k in ("execution_id", "wave_id", "task_id"))
            == (execution, wave_id, task_id) and wave_id in coordinator["wave_ids"]
            and wave.get("execution_id") == execution and wave.get("wave_id") == wave_id
            and task_id in wave["task_ids"] and not wave.get("active_task_ids")
            and not wave.get("ready_task_ids"), "current-contract retained assignment membership changed")
    require_released(run, assignment)
    require_quiescent(run, execution, wave_id=wave_id, task_id=task_id)
    saved = read(run / intent["retained"]["snapshot"])["snapshot"]
    require(digest(saved) == intent["retained"]["candidate_sha256"], "current-contract frozen snapshot changed")
    worker = saved["workers"].get(str(assignment_path.relative_to(run)))
    require(isinstance(worker, dict) and worker["assignment_sha256"] == digest(assignment),
            "current-contract frozen worker assignment changed")
    worktree = run / "worktrees" / execution / "waves" / wave_id / task_id
    branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run.name)}/"
              f"{engine._safe_id(execution)}/{engine._safe_id(wave_id)}/{engine._safe_id(task_id)}")
    repo = Path(coordinator["git_root"])
    require(assignment["worktree"] == str(worktree) and assignment["branch"] == branch
            and Path(assignment["git_common_dir"]) == engine.git_common_dir(repo),
            "current-contract retained resource identity changed")
    _identity(repo, worktree, branch, worker["candidate"]["head"])
    require(_candidate(worktree) == worker["candidate"], "current-contract frozen worker content changed")
    if wave.get("current_contract_revision_id") is not None:
        observation, proof = _stopped(run, execution, generation, intent, assignment, state, wave)
    else:
        observation, proof = _integrated(run, execution, intent, authority, coordinator, assignment, state, wave)
    binding = {"assignment_digest": assignment["assignment_digest"], "current_contract_generation": generation,
               "generation_intent_sha256": intent["sha256"], "generation_admission_sha256": digest(admitted),
               "frozen_worker_sha256": digest(worker), "state_sha256": digest(state), "history": proof,
               "termination_sha256": digest(observation), "worktree": str(worktree), "branch": branch,
               "head": worker["candidate"]["head"], "git_common_dir": assignment["git_common_dir"]}
    path = engine.execution_dir(run, execution) / "retired-workers" / assignment["assignment_digest"] / "retained.json"
    return assignment, state, observation, path, binding, repo


def disposition(run, assignment):
    execution, wave_id, task_id = (assignment[k] for k in ("execution_id", "wave_id", "task_id"))
    path = engine.execution_dir(run, execution) / "retired-workers" / assignment["assignment_digest"] / "retained.json"
    saved = read(path)
    current_assignment, _, _, expected_path, binding, repo = _context(
        run, execution, wave_id, task_id, generation=saved.get("binding", {}).get("current_contract_generation"))
    require(current_assignment == assignment and path == expected_path,
            "current-contract retained assignment pointer changed")
    require(not any((path.parent / name).exists() for name in ("snapshot.json", "archived.json", "retired.json")),
            "current-contract retention conflicts with archive evidence")
    receipt = protected.verify(path, binding, repo, schema=protected.CURRENT_SCHEMA)
    return {"kind": "worker", "path": assignment["worktree"], "branch": assignment["branch"],
            "execution_id": execution, "assignment_digest": assignment["assignment_digest"],
            "disposition": "protected-retained", "retention_sha256": digest(receipt)}


def _inventory_binding(run, assignment):
    """Re-evaluate generation/native/candidate ownership, never a cached verdict."""
    from workflow_revision_retirement import _inventory_record, _inventory_members
    execution, wave, task = (assignment[k] for k in ("execution_id", "wave_id", "task_id"))
    path = engine.execution_dir(run, execution) / "retired-workers" / assignment["assignment_digest"] / "retained.json"
    saved = read(path)
    generation = saved.get("binding", {}).get("current_contract_generation")
    context = _context(run, execution, wave, task, generation=generation)
    if context[0] != assignment or context[3] != path:
        require(False, "current-contract inventory assignment changed")
    return {"context": context, "generation": _generation(run, execution, generation),
            "recovery_history": recovery.history(run, execution),
            "retained": _inventory_record(path), "members": _inventory_members(path.parent),
            "candidate_read_set": protected._inventory_binding(Path(assignment["worktree"])),
            "registration": engine.worktrees(context[-1]).get(Path(assignment["worktree"]).resolve())}


def retain_workers(run, execution, *, verify_only=False, session=None):
    """Existing retirement owner entry; physical trees and charges remain intact."""
    from agent_runtime import native_session_id
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    run = Path(run)
    with engine._execution_transition_lock(run, execution):
        coordinator = engine._load_coordinator(run, execution)
        generation = coordinator.get("current_contract_generation")
        if generation is None:
            return []
        intent, _, _ = _generation(run, execution, generation)
        candidates = set(intent["retained"].get("stopped_writers", {}).get("tasks", {}))
        failed_wave = intent["retained"]["coordinator"].get("active_wave")
        if not candidates and failed_wave:
            wave = read(engine.wave_path(run, execution, failed_wave))
            # A failed integrated wave must first receive ordinary correction.
            if wave.get("failure_resolution") is not None:
                candidates.update(failed_wave + "/" + task for task in wave["integrated_task_ids"])
        result = []
        for key in sorted(candidates):
            wave_id, task_id = key.split("/")
            assignment, _, _, path, binding, repo = _context(run, execution, wave_id, task_id)
            if not path.exists():
                require(not verify_only, "current-contract workers lack protected retention")
                authorize_coordinator(run, session or native_session_id(), owner="agentic-sdlc")
                _writers_quiescent(run)
                require_released(run)
                require_quiescent(run)
                protected.retain(path, binding, repo, protected.CURRENT_REASON, schema=protected.CURRENT_SCHEMA)
            result.append(disposition(run, assignment))
        return result
