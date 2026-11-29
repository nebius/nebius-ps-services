"""Explicit one-way adoption of a quiescent historical execution's phase state.

This changes phase ownership only. It grants no basis, task, policy, repair or
acceptance authority, and never supplies a legacy fallback to current readers.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import workflow_phase as phase
from workflow_state import try_lock, WorkflowError, atomic_bytes, digest, lock, read, write

SCHEMA = "workflow/phase-upgrade-v1"
REVIEW = "workflow/phase-upgrade-helper-review-v1"
FOLLOWUP_REVIEW = "workflow/completed-basis-followup-review-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("PHASE_UPGRADE_INVALID", message)


def _bytes(run, relative):
    from project_specs_lib.source_bundle import read_source
    from project_specs_lib.contracts import ProjectSpecError
    try:
        return read_source(run, relative, limit=4 * 1024 * 1024)
    except ProjectSpecError as error:
        raise WorkflowError(error.code, str(error)) from error


def _inventory(run):
    """Retain identities, not copies of all historical records in one receipt."""
    files = {}
    for name in ("execution", "bases", "repairs", "delivery", "objective-impact/execution"):
        for path in sorted((run / name).rglob("*.json")):
            require(len(files) < 4096, "upgrade history inventory exceeds its bound")
            relative = path.relative_to(run).as_posix()
            files[relative] = hashlib.sha256(_bytes(run, relative)).hexdigest()
    for relative in ("run.json", "objective.json", "execution-policy.json"):
        files[relative] = hashlib.sha256(_bytes(run, relative)).hexdigest()
    phase._bounded(files)
    return files


def _quiescent(run, execution):
    import workflow_execution as engine
    from workflow_objectives import _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    _writers_quiescent(run)
    require_released(run)
    require_quiescent(run)
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator["status"] in {"integrated", "done"} and coordinator.get("active_wave") is None,
            "phase upgrade requires an integrated or completed execution")
    for path in (run / "execution").glob("*/coordinator.json"):
        value = read(path)
        require(path.parent.name == execution or value.get("status") == "done",
                "another historical execution has not completed")
    if coordinator["status"] == "done":
        from workflow_delivery import verify_completion
        verify_completion(run, read(run / "delivery" / execution / "completion.json"))
    else:
        integration = Path(coordinator["integration_worktree"])
        require(engine.clean(integration) and engine.head(integration) == coordinator["integration_head"]
                and engine.branch(integration) == coordinator["integration_branch"],
                "integrated candidate identity changed")
        for wave_id in coordinator["wave_ids"]:
            require(engine._wave_satisfied(run, execution, coordinator, wave_id),
                    "historical wave is not satisfied")
    return coordinator


def _helpers(run, execution, coordinator, review_path, checkpoint_sha256):
    import workflow_impact as impact
    from workflow_support_revision import _basis, _helper_delta
    pointer = read(impact._basis_path(run, execution))
    require(pointer.get("schema") == "workflow/execution-basis-pointer-v2"
            and pointer.get("path") == f"bases/{execution}/{pointer.get('sha256')}.json",
            "selected historical basis pointer is invalid")
    old = read(run / pointer["path"])
    require(impact.canonical_digest(old) == pointer["sha256"], "historical basis changed")
    current = _basis(run, execution, coordinator, old)
    changed = _helper_delta(old, current)
    review = read(review_path)
    expected = {"schema": REVIEW, "execution_id": execution,
                "checkpoint_sha256": checkpoint_sha256, "basis_sha256": pointer["sha256"],
                "files": changed}
    require(review == expected, "phase upgrade requires the exact reviewed helper delta")
    return {"old_basis": pointer, "current_basis_sha256": impact.canonical_digest(current),
            "identities": current["identities"], "review": review,
            "review_path": str(review_path), "review_sha256": digest(review)}


def verify(run, execution, identity):
    require(isinstance(identity, str) and phase.SHA.fullmatch(identity), "upgrade identity is invalid")
    value = read(run / "phase/upgrades" / (identity + ".json"))
    require(value.get("schema") == SCHEMA and value.get("execution_id") == execution
            and value.get("run_id") == run.name and digest(value) == identity
            and read(run / "phase-upgrade-intent.json") == value
            and read(run / "phase/upgrade.json") == {"sha256": identity}
            and read(run / "phase/upgrade-complete.json") == {"sha256": identity},
            "phase upgrade is incomplete or changed")
    return value


def observe_completed_basis(run, execution, assignment, upgrade_sha256, *, followup_review=None, admitted=None):
    """Prove an explicit helper-only successor of a finished task's old basis.

The caller still verifies original finish, acceptance, admission and termination.
This proof cannot authorize worker claim, retry or reuse of the old assignment.
An explicit follow-on review can bind later helper-only settlement without
rewriting the original phase adoption or treating old assignments as current.
"""
    import workflow_impact as impact
    import workflow_execution as engine
    from workflow_support_revision import _helper_delta
    intent = verify(run, execution, upgrade_sha256)
    helpers = intent["helpers"]
    old_sha = helpers["old_basis"]["sha256"]
    new_sha = helpers["current_basis_sha256"]
    require(assignment.get("execution_id") == execution and assignment.get("run_dir") == str(run)
            and assignment.get("basis_sha256") == old_sha, "finished assignment is outside the reviewed phase upgrade")
    old = read(run / "bases" / execution / (old_sha + ".json"))
    new = read(run / "bases" / execution / (new_sha + ".json"))
    require(impact.canonical_digest(old) == old_sha and impact.canonical_digest(new) == new_sha
            and new["identities"] == helpers["identities"]
            and _helper_delta(old, new) == helpers["review"]["files"],
            "completed basis transition exceeds the reviewed helper delta")
    proof = {"schema": "workflow/completed-basis-upgrade-proof-v1", "execution_id": execution,
             "phase_upgrade_sha256": upgrade_sha256, "assignment_digest": assignment["assignment_digest"],
             "old_basis_sha256": old_sha, "new_basis_sha256": new_sha,
             "helper_review_sha256": helpers["review_sha256"]}
    if followup_review is not None:
        require(isinstance(followup_review, dict)
                and set(followup_review) == {"schema", "execution_id", "phase_upgrade_sha256",
                                             "assignment_digest", "from_basis_sha256", "to_basis_sha256", "files"}
                and isinstance(followup_review["to_basis_sha256"], str)
                and phase.SHA.fullmatch(followup_review["to_basis_sha256"]),
                "completed helper follow-on review is malformed")
        target_sha = followup_review["to_basis_sha256"]
        target = read(run / "bases" / execution / (target_sha + ".json"))
        require(impact.canonical_digest(target) == target_sha, "completed helper target basis changed")
        changed = _helper_delta(new, target)
        expected = {"schema": FOLLOWUP_REVIEW, "execution_id": execution,
                    "phase_upgrade_sha256": upgrade_sha256, "assignment_digest": assignment["assignment_digest"],
                    "from_basis_sha256": new_sha, "to_basis_sha256": target_sha, "files": changed}
        require(changed and followup_review == expected,
                "completed helper follow-on review does not bind the exact allowed delta")
        phase._bounded(expected)
        proof.update(phase_basis_sha256=new_sha, new_basis_sha256=target_sha,
                     followup_review=expected, followup_review_sha256=digest(expected))
        new, new_sha = target, target_sha
    phase._bounded(proof)
    if admitted is not None:
        require(admitted == proof, "historical completed-basis proof changed")
        return proof
    coordinator = _quiescent(run, execution)
    selected = read(impact._basis_path(run, execution))
    require(selected == {"schema": "workflow/execution-basis-pointer-v2",
                         "path": f"bases/{execution}/{new_sha}.json", "sha256": new_sha}
            and impact.verify_execution(run, execution, coordinator["plan_digest"],
                                        Path(coordinator["selected_project_root"])) == new,
            "completed-basis proof requires normal current helper settlement")
    state = read(engine.task_path(run, execution, assignment["wave_id"], assignment["task_id"]))
    require(state.get("status") == "finished", "completed-basis proof cannot renew an unfinished worker")
    return proof


def adopt(run, execution, *, expected_checkpoint_sha256, expected_coordinator_sha256, review_path, session):
    """Observe exact old state, journal it, then select only the new phase owner."""
    from workflow_objectives import authorize_coordinator
    selected = phase.root(run, execution)
    review_path = Path(review_path).absolute()
    require(review_path.is_relative_to(run) and review_path == review_path.resolve(strict=True),
            "helper review must belong to this private run without aliases")
    with lock(run.parent), try_lock(run / "execution" / execution):
        run_record, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        pointer = run / "phase/upgrade.json"
        journal = run / "phase-upgrade-intent.json"
        if journal.exists():
            intent = read(journal)
            identity = digest(intent)
            require(intent.get("schema") == SCHEMA and intent.get("run_id") == run.name
                    and intent["execution_id"] == execution
                    and intent["checkpoint_sha256"] == expected_checkpoint_sha256
                    and intent["coordinator_sha256"] == expected_coordinator_sha256
                    and intent["helpers"]["review_path"] == str(review_path), "upgrade replay inputs changed")
            if (run / "phase/upgrade-complete.json").exists():
                verify(run, execution, identity)
                return phase.current(run, execution)
        else:
            phase._pristine(run)
            coordinator = _quiescent(run, execution)
            require(digest(coordinator) == expected_coordinator_sha256, "upgrade coordinator changed")
            old = read(run / "current-state.json")
            require(digest(old) == expected_checkpoint_sha256 and old.get("state_version") == 2
                    and old.get("current_execution") == execution and old.get("status") in {"running", "complete"}
                    and old.get("needs_human") is False and not run_record.get("fence"),
                    "old phase is stale, paused, blocked or foreign")
            latest = read(run / "checkpoints/latest.json")
            require(latest.get("checkpoint_id") == old.get("checkpoint_id")
                    and latest.get("path") == f"checkpoints/{old['checkpoint_id']}.json"
                    and read(run / latest["path"]) == old, "old checkpoint publication is incomplete")
            fingerprints = {}
            for item in old.get("fingerprint_ids", []):
                require(isinstance(item, str) and ":sha256:" in item, "old fingerprint is malformed")
                name, value = item.split(":", 1)
                require(name not in fingerprints and phase.SHA.fullmatch(value.removeprefix("sha256:")),
                        "old fingerprints contain duplicates or invalid digests")
                fingerprints[name] = value
            require({"requirements", "design", "plan", "basis"} <= fingerprints.keys(),
                    "old phase lacks required fingerprints")
            helpers = _helpers(run, execution, coordinator, review_path, expected_checkpoint_sha256)
            require(fingerprints["basis"] == "sha256:" + helpers["old_basis"]["sha256"],
                    "old phase does not describe the selected historical basis")
            steering = read(run / "steering/auto-steering.json")
            require(steering.get("current_execution") == execution and steering.get("run_id") == run.name,
                    "old steering belongs to another execution")
            ledger = _bytes(run, "STEERING.md").decode("utf-8")
            target = {**old, "schema": phase.STATE_SCHEMA, "state_version": 3}
            phase._validate_state(run, execution, target)
            global_state = {**old, "current_execution": None, "current_phase": "sdlc-coordinator",
                            "next_recommended_skill": "sdlc-coordinator", "status": "running",
                            "checkpoint_id": f"checkpoint-{int(old['checkpoint_id'].removeprefix('checkpoint-')) + 1:04}"}
            intent = {"schema": SCHEMA, "run_id": run.name, "execution_id": execution,
                      "checkpoint_sha256": expected_checkpoint_sha256, "coordinator_sha256": expected_coordinator_sha256,
                      "objective_sha256": objective["revisions"][-1]["sha256"], "helpers": helpers,
                      "before": old, "latest_before": latest, "after": target, "global_after": global_state,
                      "fingerprints": fingerprints, "steering": steering, "ledger": ledger, "history": _inventory(run)}
            phase._bounded(intent)
            identity = digest(intent)
            phase._immutable(journal, intent)
        # Every replay revalidates all unaffected state before writing projections.
        coordinator = _quiescent(run, execution)
        require(digest(coordinator) == expected_coordinator_sha256 and _inventory(run) == intent["history"]
                and objective["revisions"][-1]["sha256"] == intent["objective_sha256"]
                and _helpers(run, execution, coordinator, review_path, expected_checkpoint_sha256) == intent["helpers"],
                "upgrade history or helper closure changed")
        require(read(run / "current-state.json") in (intent["before"], intent["global_after"])
                and read(run / intent["latest_before"]["path"]) == intent["before"]
                and read(run / "steering/auto-steering.json") == intent["steering"]
                and _bytes(run, "STEERING.md").decode("utf-8") == intent["ledger"], "upgrade source changed")
        global_state = intent["global_after"]
        global_pointer = {"checkpoint_id": global_state["checkpoint_id"],
                          "path": "checkpoints/" + global_state["checkpoint_id"] + ".json"}
        require(read(run / "checkpoints/latest.json") in (intent["latest_before"], global_pointer),
                "global checkpoint pointer changed")
        phase._immutable(run / "phase/upgrades" / (identity + ".json"), intent)
        phase._immutable(pointer, {"sha256": identity})
        target = {**intent["after"], "phase_upgrade_sha256": identity}
        registration = {"schema": "workflow/phase-registration-v1", "run_id": run.name,
                        "execution_id": execution, "objective_sha256": intent["objective_sha256"], "initial": target}
        index = {"schema": phase.SCHEMA, "run_id": run.name, "executions": {
            execution: {"sha256": digest(registration), "registration": registration}}}
        phase._immutable(run / "phase/index.json", index)
        phase._immutable(selected / "registration.json", registration)
        checkpoint = {"state": target, "fingerprints": intent["fingerprints"]}
        checkpoint_path = selected / "checkpoints" / (target["checkpoint_id"] + ".json")
        phase._immutable(checkpoint_path, checkpoint)
        phase._immutable(selected / "fingerprints.json", intent["fingerprints"])
        phase._immutable(selected / "current-state.json", target)
        phase._immutable(selected / "checkpoints/latest.json", {
            "checkpoint_id": target["checkpoint_id"], "path": checkpoint_path.relative_to(run).as_posix(),
            "sha256": digest(checkpoint)})
        phase._immutable(selected / "steering/auto-steering.json", intent["steering"])
        ledger_path = selected / "STEERING.md"
        if ledger_path.exists():
            require(_bytes(run, ledger_path.relative_to(run).as_posix()).decode("utf-8") == intent["ledger"],
                    "upgraded steering ledger changed")
        else:
            atomic_bytes(ledger_path, intent["ledger"].encode(), exclusive=True)
        phase._immutable(selected / "registered.json", {"sha256": digest(registration)})
        phase._immutable(run / "checkpoints" / (global_state["checkpoint_id"] + ".json"), global_state)
        write(run / "current-state.json", global_state)
        write(run / "checkpoints/latest.json", global_pointer)
        phase._immutable(run / "phase/upgrade-complete.json", {"sha256": identity})
        return phase.current(run, execution)
