"""Counted, quiescent helper-only recovery without rewriting old assignments."""

from pathlib import Path
import json
import re

from workflow_state import WorkflowError, digest, read, write
from workflow_impact import canonical_digest as basis_digest

SCHEMA = "workflow/support-helper-revision-v1"
REVIEW = "workflow/support-helper-review-v1"
POINTER = "workflow/current-assignment-v1"
PENDING = "helper_revision_pending"
QUALIFICATION = "workflow/support-helper-qualification-failure-v1"
EXCLUSIVE = "workflow/remaining-exclusive-v1"
HASH = re.compile(r"[0-9a-f]{64}\Z")


def require(condition, message):
    if not condition:
        raise WorkflowError("SUPPORT_REVISION_INVALID", message)


def _root(run, execution):
    import workflow_execution as engine
    return engine.execution_dir(run, execution) / "helper-revisions"


def _pointer(run, execution, wave, task):
    import workflow_execution as engine
    engine._require_id(wave, engine.WAVE_ID_RE, "wave ID")
    engine._require_id(task, engine.TASK_ID_RE, "task ID")
    return engine.execution_dir(run, execution) / "current-assignments" / wave / (task + ".json")


def _admitted_peer(run, execution, wave, task, *, admitted=None):
    """Verify original owner records; historical reads do not select a new basis."""
    import workflow_execution as engine
    from workflow_task_claims import _assignment
    from workflow_worker_results import read_receipt
    if admitted is None:
        state = read(engine.task_path(run, execution, wave, task))
        assignment = _assignment(run, (execution, wave, task), state)
        path = engine.assignment_path(run, execution, wave, task)
    else:
        require(isinstance(admitted, dict) and set(admitted) == {
            "assignment_path", "assignment_sha256", "state", "result_sha256", "admission_sha256",
            "acceptance_sha256", "termination_path", "termination_sha256"}, "admitted peer proof is invalid")
        state = admitted["state"]
        require(isinstance(state, dict), "admitted peer state is invalid")
        require(isinstance(admitted["assignment_path"], str), "peer assignment path is invalid")
        path = Path(admitted["assignment_path"])
        original = engine.execution_dir(run, execution) / "assignments" / wave / (task + ".json")
        require(path == original or (path == _root(run, execution) / path.parent.name / "assignment.json"
                                    and HASH.fullmatch(path.parent.name)), "peer assignment escaped its owner")
        assignment = read(path)
    engine._validate_assignment_record(assignment)
    require(all(assignment[name] == value for name, value in {
        "run_dir": str(run), "execution_id": execution, "wave_id": wave, "task_id": task}.items()),
        "admitted peer belongs to another task")
    result = read(engine.result_path(run, execution, wave, task))
    engine._validate_result_record(result, assignment)
    _, received = read_receipt(assignment, state)
    admission = read(engine.execution_dir(run, execution) / "admissions" / (task + ".json"))
    termination_path = Path(received["termination_path"])
    termination = read(termination_path)
    require(state.get("status") == "finished" and state.get("wave_id") == wave
            and state.get("task", {}).get("task_id") == task
            and state.get("attempt") == result.get("attempt")
            and state.get("worker_session_hash") == result.get("worker_session_hash")
            and state.get("result_digest") == result["result_digest"]
            and result["assignment_digest"] == assignment["assignment_digest"]
            and admission == {"schema": "workflow/result-admission-v1", "task_id": task,
                "assignment_digest": assignment["assignment_digest"], "result_digest": result["result_digest"],
                "termination_sha256": engine.sha256_json(termination), "termination_path": str(termination_path),
                "basis_sha256": assignment["basis_sha256"]}, "peer lacks exact ordinary admission")
    value = {"assignment_path": str(path), "assignment_sha256": digest(assignment), "state": state,
             "result_sha256": digest(result), "admission_sha256": digest(admission),
             "acceptance_sha256": result["task_acceptance_receipt_sha256"],
             "termination_path": str(termination_path), "termination_sha256": digest(termination)}
    require(admitted is None or admitted == value, "immutable admitted peer proof changed")
    return value


def _pending_inventory(run, execution, wave, task, identity):
    """Replay only the exact pointer-before-publication cut under its owner lock."""
    import workflow_execution as engine
    from workflow_task_claims import _wave
    from workflow_capacity import policy, digest as policy_digest
    root = _root(run, execution) / identity
    intent = read(root / "intent.json")
    receipt, _, assignment = _revision(run, execution, identity)
    require(not (root / "published.json").exists()
            and all(receipt.get(name) == value for name, value in intent.items())
            and intent.get("revision_id") == identity
            and receipt["wave_id"] == wave and receipt["task_id"] == task
            and read(_pointer(run, execution, wave, task)) == {
                "schema": POINTER, "revision_id": identity, "receipt_sha256": receipt["receipt_sha256"]}
            and read(engine.task_path(run, execution, wave, task)) == {**intent["prior_state"], "status": PENDING},
            "unpublished helper pointer does not match its exact pending intent")
    coordinators = {p.parent.name: engine._load_coordinator(run, p.parent.name)
                    for p in (run / "execution").glob("*/coordinator.json")}
    for key, value in coordinators.items():
        ids = value.get("wave_ids")
        require(value.get("execution_id") == key and isinstance(ids, list)
                and all(isinstance(item, str) and engine.WAVE_ID_RE.fullmatch(item) for item in ids)
                and len(ids) == len(set(ids)) and isinstance(value.get("task_waves"), dict),
                "pending helper coordinator inventory changed")
    declared = {(key, wave_id) for key, value in coordinators.items() for wave_id in value["wave_ids"]}
    actual = {(p.parents[1].name, p.stem) for p in (run / "execution").glob("*/waves/*.json")}
    require(actual == declared, "pending helper wave inventory changed")
    waves = {key: _wave(run, *key, coordinators[key[0]]) for key in sorted(declared)}
    mappings = {key: {} for key in coordinators}
    for (key, wave_id), (value, _) in waves.items():
        for member in value["task_ids"]:
            require(member not in mappings[key], "pending helper task appears in multiple waves")
            mappings[key][member] = wave_id
    require(all(coordinators[key]["task_waves"] == value for key, value in mappings.items()),
            "pending helper task mapping differs from its coordinator")
    from workflow_unresolved_recovery import frozen, require_execution_open
    from workflow_continuation import verify_deferred
    deferred = set()
    for key in coordinators:
        if frozen(run, key):
            verify_deferred(run, key)
            deferred.add(key)
        else:
            require_execution_open(run, key)
    active = {(*key, member) for key, (value, _) in waves.items() if key[0] not in deferred
              for member in value["active_task_ids"]}
    reserved = set()
    if engine.validate_run(run)[0].get("shared_admission"):
        from workflow_projects import _capacity
        row = _capacity(run.parent.parent.parent)[1]["runs"].get(str(run))
        require(row is not None and row["admitted"], "pending helper shared reservation owner is missing")
        reserved = {tuple(value.split("/")) for value in row["workers"]}
        require(active <= reserved and all("/".join(key) in row["worktrees"] for key in active | reserved),
                "pending helper reservation lost its physical owner")
    reservation = read(run / "resource-reservations" / f"{execution}-{wave}.json")
    require(reservation == {"schema": "workflow/wave-reservation-v1", "execution_id": execution,
        "wave_id": wave, "task_ids": waves[(execution, wave)][0]["task_ids"],
        "policy_sha256": policy_digest(policy(run, execution_id=execution))}, "pending helper wave reservation changed")
    engine._validate_assignment_record(assignment)
    return active, reserved, waves


def _remaining_exclusive(run, execution, wave, task, *, admitted=None, pending=None):
    """Observe sole remaining ownership, or verify its frozen historical proof."""
    import workflow_execution as engine
    if admitted is None:
        from workflow_task_claims import inventory
        if pending is None:
            _, active, reserved, waves = inventory(run)
        else:
            active, reserved, waves = _pending_inventory(run, execution, wave, task, pending)
        key = execution, wave, task
        require(key[:2] in waves, "remaining task wave is absent")
        record, coordinator = waves[key[:2]]
        members = record["task_ids"]
        require(coordinator.get("active_wave") == wave and active == {key} and reserved <= {key}
                and record["active_task_ids"] == [task] and not record["ready_task_ids"]
                and set(record["admitted_task_ids"]) == set(members) - {task},
                "remaining task is not exclusively owned with every peer admitted")
        peers = {peer: _admitted_peer(run, execution, wave, peer) for peer in sorted(set(members) - {task})}
    else:
        require(isinstance(admitted, dict) and set(admitted) == {
            "schema", "run_dir", "execution_id", "wave_id", "selected_task_id", "task_ids", "peers"}
            and all(admitted.get(name) == value for name, value in {
                "schema": EXCLUSIVE, "run_dir": str(run), "execution_id": execution,
                "wave_id": wave, "selected_task_id": task}.items()), "remaining-task proof identity changed")
        members, peers = admitted["task_ids"], admitted["peers"]
        require(isinstance(peers, dict), "remaining-task peer inventory is invalid")
    require(isinstance(members, list) and 1 <= len(members) <= 64
            and all(isinstance(item, str) and engine.TASK_ID_RE.fullmatch(item) for item in members)
            and len(set(members)) == len(members) and task in members
            and set(peers) == set(members) - {task}, "remaining-task partition is invalid")
    if admitted is not None:
        for peer, proof in peers.items():
            _admitted_peer(run, execution, wave, peer, admitted=proof)
    value = {"schema": EXCLUSIVE, "run_dir": str(run), "execution_id": execution, "wave_id": wave,
             "selected_task_id": task, "task_ids": members, "peers": peers}
    require(len((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()) < 2 * 1024 * 1024,
            "remaining-task proof exceeds its bound")
    return value


def verify_admitted_peer_basis(run, execution, wave, assignment, basis):
    """Integration-only proof for admitted peers across explicit helper revisions."""
    import workflow_execution as engine
    engine._validate_assignment_record(assignment)
    require(assignment["run_dir"] == str(run) and assignment["execution_id"] == execution
            and assignment["wave_id"] == wave, "peer basis request belongs to another owner")
    peer = assignment["task_id"]
    record = read(engine.wave_path(run, execution, wave))
    require(not record["active_task_ids"] and not record["ready_task_ids"]
            and set(record["admitted_task_ids"]) == set(record["task_ids"])
            and peer in record["admitted_task_ids"], "peer basis proof requires complete ordinary admission")
    expected = _admitted_peer(run, execution, wave, peer)
    require(digest(assignment) == expected["assignment_sha256"], "peer basis request changed its admitted assignment")
    for selected_task in record["task_ids"]:
        if selected_task == peer:
            continue
        selected = read(engine.assignment_path(run, execution, wave, selected_task))
        revision = _selected_revision(run, selected)
        if revision is None or revision[0]["new_basis_sha256"] != basis_digest(basis):
            continue
        seen = set()
        while revision is not None:
            receipt, old, new = revision
            require(receipt["revision_id"] not in seen and len(seen) < 64,
                    "peer helper revision chain is cyclic or too deep")
            seen.add(receipt["revision_id"])
            require(receipt["wave_id"] == wave and receipt["task_id"] == selected_task
                    and read(_root(run, execution) / receipt["revision_id"] / "published.json")
                    == {"receipt_sha256": receipt["receipt_sha256"]}
                    and receipt.get("remaining_exclusive", {}).get("peers", {}).get(peer) == expected,
                    "published helper revision omits exact admitted peer")
            old_basis = read(run / "bases" / execution / (old["basis_sha256"] + ".json"))
            new_basis = read(run / "bases" / execution / (new["basis_sha256"] + ".json"))
            require(_helper_delta(old_basis, new_basis, unresolved="unresolved_recovery" in receipt) == receipt["review"]["files"],
                    "peer helper basis delta differs from its exact review")
            if old["basis_sha256"] == assignment["basis_sha256"]:
                return
            path = Path(receipt["old_assignment_path"])
            original = engine.execution_dir(run, execution) / "assignments" / wave / (selected_task + ".json")
            revision = None if path == original else _revision(run, execution, path.parent.name)
    require(False, "admitted peer has no complete explicit helper basis chain")


def _revision(run, execution, identity):
    from workflow_execution import sha256_json
    require(isinstance(identity, str) and HASH.fullmatch(identity), "revision identity is invalid")
    root = _root(run, execution) / identity
    value = read(root / "receipt.json")
    unsigned = {k: v for k, v in value.items() if k != "receipt_sha256"}
    require(value.get("schema") == SCHEMA and value.get("revision_id") == identity
            and value.get("run_dir") == str(run) and value.get("execution_id") == execution
            and value.get("receipt_sha256") == digest(unsigned), "revision receipt changed")
    original = Path(value["old_assignment_path"])
    base = run / "execution" / execution / "assignments" / value["wave_id"] / (value["task_id"] + ".json")
    prior_revision = original.parent.name
    require(original == base or (original == _root(run, execution) / prior_revision / "assignment.json"
                                and HASH.fullmatch(prior_revision)), "old assignment path escaped its owner")
    old = read(original)
    new = read(root / "assignment.json")
    require(digest(old) == value["old_assignment_sha256"]
            and digest(new) == value["new_assignment_sha256"], "immutable assignment changed")
    old_unsigned = {k: v for k, v in old.items() if k != "assignment_digest"}
    new_unsigned = {k: v for k, v in new.items() if k != "assignment_digest"}
    require(old.get("assignment_digest") == sha256_json(old_unsigned)
            and new.get("assignment_digest") == sha256_json(new_unsigned)
            and {k: v for k, v in old_unsigned.items() if k != "basis_sha256"}
            == {k: v for k, v in new_unsigned.items() if k != "basis_sha256"},
            "helper revision changed the task contract")
    for assignment in (old, new):
        require(all(assignment.get(k) == value[k] for k in ("run_dir", "execution_id", "wave_id", "task_id")),
                "revision assignment belongs to another task")
        basis = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
        require(basis_digest(basis) == assignment["basis_sha256"], "revision basis changed")
    require(old["basis_sha256"] == value["old_basis_sha256"]
            and new["basis_sha256"] == value["new_basis_sha256"], "revision basis identity changed")
    if value.get("kind") == "stopped-cohort":
        from workflow_helper_cohort import historical_member
        historical_member(run, value, old, new)
    if value.get("kind") == "prelaunch":
        from workflow_prelaunch import validate_revision
        validate_revision(run, value, old, new)
    if value.get("unresolved_recovery") is not None:
        from workflow_unresolved_recovery import helper_authority
        helper_authority(run, execution, value["repair_authority"], admitted=value["unresolved_recovery"])
    if "remaining_exclusive" in value:
        intent = read(root / "intent.json")
        require(all(value.get(name) == entry for name, entry in intent.items())
                and intent.get("remaining_exclusive") == value["remaining_exclusive"],
                "remaining-task receipt differs from its immutable intent")
        _remaining_exclusive(run, execution, value["wave_id"], value["task_id"], admitted=value["remaining_exclusive"])
    return value, old, new


def current_assignment_path(run, execution, wave, task, original):
    pointer = _pointer(run, execution, wave, task)
    if not pointer.exists() and not pointer.is_symlink():
        return original
    selected = read(pointer)
    if selected.get("schema") == "workflow/current-assignment-v2":
        import workflow_baseline_revision as baseline
        require(set(selected) == {"schema", "owner", "revision_id", "receipt_sha256"}
                and selected["owner"] == "baseline", "assignment pointer owner is invalid")
        receipt, _, _ = baseline.revision(run, execution, selected["revision_id"])
        require(receipt["wave_id"] == wave and receipt["task_id"] == task
                and receipt["receipt_sha256"] == selected["receipt_sha256"], "baseline assignment pointer changed")
        return baseline.current_path(run, execution, selected["revision_id"])
    require(set(selected) == {"schema", "revision_id", "receipt_sha256"}
            and selected["schema"] == POINTER, "assignment pointer is invalid")
    receipt, _, _ = _revision(run, execution, selected["revision_id"])
    require(receipt["wave_id"] == wave and receipt["task_id"] == task
            and receipt["receipt_sha256"] == selected["receipt_sha256"], "assignment pointer changed")
    return _root(run, execution) / selected["revision_id"] / "assignment.json"


def _selected_revision(run, assignment):
    pointer = _pointer(run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"])
    if not pointer.exists() and not pointer.is_symlink():
        return None
    selected = read(pointer)
    if selected.get("schema") == "workflow/current-assignment-v2":
        path = current_assignment_path(run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"], None)
        receipt, old, new = revision_for_path(run, assignment["execution_id"], path)
        require(new == assignment, "assignment is not the current baseline revision")
        return receipt, old, new
    receipt, old, new = _revision(run, assignment["execution_id"], selected["revision_id"])
    require(selected == {"schema": POINTER, "revision_id": receipt["revision_id"],
                         "receipt_sha256": receipt["receipt_sha256"]}, "assignment pointer changed")
    require(new == assignment, "assignment is not the current helper revision")
    return receipt, old, new


def revision_for_path(run, execution, path):
    """Authenticate one published assignment revision at its exact typed owner."""
    path = Path(path)
    identity = path.parent.name
    require(isinstance(identity, str) and HASH.fullmatch(identity), "revision path identity is invalid")
    if path == _root(run, execution) / identity / "assignment.json":
        value = _revision(run, execution, identity)
        require(read(path.parent / "published.json") == {"receipt_sha256": value[0]["receipt_sha256"]},
                "helper assignment publication is incomplete")
        return value
    import workflow_baseline_revision as baseline
    require(path == baseline.current_path(run, execution, identity), "assignment revision escaped its owner")
    return baseline.revision(run, execution, identity)


def revision_path(run, execution, receipt):
    """Return the canonical path after a typed revision has been authenticated."""
    identity = receipt.get("revision_id")
    require(isinstance(identity, str) and HASH.fullmatch(identity), "revision identity is invalid")
    if receipt.get("kind") == "stopped-baseline":
        require(receipt.get("schema") == "workflow/baseline-member-v1", "baseline revision schema is invalid")
        from workflow_baseline_revision import current_path
        return current_path(run, execution, identity)
    require(receipt.get("schema") == SCHEMA, "helper revision schema is invalid")
    return _root(run, execution) / identity / "assignment.json"


def stopped_revision_context(run, assignment, state):
    """Select stopped evidence through the exact current revision owner."""
    selected = _selected_revision(run, assignment)
    require(selected is not None, "stopped revision has no selected publication")
    kind = selected[0].get("kind")
    if kind == "stopped-cohort":
        from workflow_helper_cohort import pending_context
        return pending_context(run, assignment, state)
    if kind == "stopped-baseline":
        from workflow_baseline_revision import pending_context
        return pending_context(run, assignment, state)
    require(False, "selected revision does not own stopped evidence")


def prior_assignment(run, assignment, state):
    """Select immutable provenance for a blocked attempt, never current authority."""
    selected = _selected_revision(run, assignment)
    if selected is not None and state["attempt"] == selected[0]["prior_state"]["attempt"]:
        return selected[1]
    return assignment


def permits_fingerprint_transition(run, execution, event, current):
    """An exact counted helper revision can translate only the basis fingerprint."""
    import workflow_baseline_revision as baseline
    import workflow_execution as engine
    coordinator = engine._load_coordinator(run, execution)
    if baseline.permits_transition(run, execution, event, current, coordinator["integration_head"]):
        return True
    previous = event.get("fingerprints", {})
    if ("basis" not in previous or set(previous) != set(current)
            or previous["basis"] == current["basis"]
            or any(current[key] != value for key, value in previous.items() if key != "basis")):
        return False
    wave = coordinator.get("active_wave")
    if not wave:
        return False
    for task in read(engine.wave_path(run, execution, wave))["active_task_ids"]:
        assignment = read(engine.assignment_path(run, execution, wave, task))
        selected = _selected_revision(run, assignment)
        if selected is None:
            continue
        receipt, _, _ = selected
        if receipt.get("kind") == "stopped-baseline":
            # The distinct owner above authenticates the complete HEAD/basis
            # lineage; helper receipts never translate a baseline change.
            continue
        if receipt.get("kind") == "stopped-cohort":
            authority = receipt["adoption_authority"]
            if (receipt["blocked_receipt_sha256"] == authority["worker_result_receipt_sha256"]
                    and authority["event_id"] == event["event_id"]
                    and authority["worker_result_receipt_sha256"] == event["evidence_digests"].get(
                        "worker_result", "").removeprefix("sha256:")
                    and authority["fingerprints"] == previous
                    and previous["basis"] == "sha256:" + receipt["old_basis_sha256"]
                    and current == {**previous, "basis": "sha256:" + receipt["new_basis_sha256"]}):
                return True
            continue
        if (receipt["repair_authority"]["classification"] != "VALIDATION_DEFECT"
                and receipt.get("unresolved_recovery") is None):
            continue
        if (receipt["repair_authority"]["event_id"] == event["event_id"]
                and receipt["repair_authority"]["fingerprints"] == event["fingerprints"]
                and event["fingerprints"].get("basis") == "sha256:" + receipt["old_basis_sha256"]
                and current == {**event["fingerprints"], "basis": "sha256:" + receipt["new_basis_sha256"]}):
            return True
    return False


def _candidate(coordinator, assignment):
    from workflow_continuation import _candidate as fingerprint
    return {"integration": fingerprint(Path(coordinator["integration_worktree"])),
            "worker": fingerprint(Path(assignment["worktree"]))}


def _review(run, path, old, new, assignment, blocked, candidate, *, unresolved=False):
    path = path.absolute()
    require(path.is_relative_to(run / "context"), "helper review must belong to run context")
    value = read(path)
    require(set(value) == {"schema", "old_basis_sha256", "old_assignment_digest", "worker_result_receipt_sha256",
                          "candidate_sha256", "files", "code_review", "security_review", "checks"}
            and value["schema"] == REVIEW and value["old_basis_sha256"] == basis_digest(old)
            and value["old_assignment_digest"] == assignment["assignment_digest"]
            and value["worker_result_receipt_sha256"] == blocked["receipt_sha256"]
            and value["candidate_sha256"] == digest(candidate)
            and value["code_review"] == value["security_review"] == "passed"
            and isinstance(value["checks"], list) and value["checks"]
            and all(isinstance(check, dict) and check.get("outcome") == "passed"
                    and isinstance(check.get("command"), str) and check["command"] for check in value["checks"]),
            "helper review lacks exact passing evidence")
    changed = _helper_delta(old, new, unresolved=unresolved)
    require(changed and value["files"] == changed, "installed helper closure is partial, foreign or unreviewed")
    return value


def _helper_delta(old, new, *, unresolved=False, completed_test=False):
    """Observe a bounded helper-only delta; this does not approve those bytes."""
    require(type(completed_test) is bool and not (completed_test and unresolved),
            "completed test helper observation requires one exact typed mode")
    require({k: v for k, v in old.items() if k != "identities"}
            == {k: v for k, v in new.items() if k != "identities"},
            "helper revision changed objective, specifications, plan, policy or acceptance")
    before, after = old["identities"], new["identities"]
    changed = {name: {"before": before.get(name), "after": after.get(name)}
               for name in set(before) | set(after) if before.get(name) != after.get(name)}
    from workflow_runtime import identity_catalog
    catalog = identity_catalog(Path(__file__).resolve().parents[2])
    completed_test_files = {
        str(catalog / "maintain-project-specs/scripts/project_specs_lib" / name)
        for name in ("contracts.py", "targets.py", "transaction.py")
    }
    completed_test_files.add(str(catalog / "sdlc-start/SKILL.md"))
    completed_test_files.update(str(catalog / relative) for relative in (
        "implement/SKILL.md", "implement/references/implementation-loop.md",
        "sdlc-start/references/state-schema.md",
    ))
    for name, row in changed.items():
        path = Path(name)
        workflow_instruction = (path == catalog / "sdlc-implement-plan/SKILL.md"
                                and isinstance(row["before"], str) and HASH.fullmatch(row["before"]))
        completed_test_helper = (completed_test and name in completed_test_files
                                 and isinstance(row["before"], str) and HASH.fullmatch(row["before"]))
        require((any(path.is_relative_to(catalog / owner) for owner in ("worktree", "sdlc-classify-failure"))
                 or workflow_instruction or completed_test_helper
                 or unresolved and path.is_relative_to(catalog / "sdlc-start"))
                and isinstance(row["after"], str) and HASH.fullmatch(row["after"]),
                "helper revision cannot change product instructions or delete helpers")
    return changed


def _repair_owner():
    import sys
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import repair_control
    return repair_control


def _basis(run, execution, coordinator, old):
    import workflow_impact as impact
    project = Path(coordinator["selected_project_root"])
    receipt, receipt_sha = impact.verify_current(run, project, execution_id=execution)
    return impact._execution_basis(run, execution, coordinator["plan_digest"], project,
                                   receipt, receipt_sha, input_digest=old["input_dependencies_sha256"])


def _put(path, value):
    if path.exists() or path.is_symlink():
        require(read(path) == value, "immutable helper recovery evidence conflicts")
    else:
        write(path, value, exclusive=True)


def _check_existing(path, value):
    require(len((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()) <= 4 * 1024 * 1024,
            "helper recovery record exceeds its bound")
    if path.exists() or path.is_symlink():
        require(read(path) == value, "existing recovery evidence conflicts")


def authorize(run, execution, wave, task, review_path, termination_path, next_session, session):
    """Publish an exact helper revision, then use ordinary native recovery claim."""
    import workflow_execution as engine
    from workflow_objectives import authorize_coordinator
    from workflow_validation import require_quiescent
    from workflow_resources import active_leases, require_released
    from workflow_reconcile import termination, recovery_path
    from workflow_worker_results import read_receipt
    from workflow_worker_contract import launch_contract
    run = run.absolute()
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers")
        owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        require(isinstance(next_session, str) and HASH.fullmatch(next_session), "fresh native identity is required")
        review_value = read(review_path)
        identity = digest({"execution": execution, "wave": wave, "task": task, "review": digest(review_value),
                           "next_session": next_session, "coordinator": owner["coordinator_session_sha256"]})
        root = _root(run, execution) / identity
        intent_path = root / "intent.json"
        if (root / "published.json").exists():
            receipt, _, new = _revision(run, execution, identity)
            require(read(root / "published.json") == {"receipt_sha256": receipt["receipt_sha256"]},
                    "helper publication changed")
            state = read(engine.task_path(run, execution, wave, task))
            prior = receipt["prior_state"]
            if (state.get("attempt") == prior["attempt"] + 1
                    and state.get("worker_session_hash") == next_session
                    and state.get("worker_session_hash_history") == prior["worker_session_hash_history"] + [next_session]):
                require(receipt["review"] == review_value and receipt["termination_path"] == str(termination_path)
                        and digest(read(termination_path)) == receipt["termination_sha256"], "claimed revision inputs changed")
                require(_selected_revision(run, new)[0] == receipt, "claimed revision is no longer selected")
                coordinator = engine._load_coordinator(run, execution)
                engine._assert_current_assignment(run, execution, coordinator, new)
                return {"status": "RECOVERY_CLAIMED", "revision_id": identity, "attempt": state["attempt"],
                        "assignment_digest": new["assignment_digest"]}
        require_quiescent(run)
        require(not active_leases(run), "runtime leases must be released before helper revision")
        coordinator = engine._load_coordinator(run, execution)
        require(coordinator.get("active_wave") == wave, "helper revision has no current wave")
        integration = Path(coordinator["integration_worktree"])
        require(engine.head(integration) == coordinator["integration_head"]
                and engine.branch(integration) == coordinator["integration_branch"]
                and str(engine.git_common_dir(integration)) == coordinator["git_common_dir"]
                and engine.clean(integration), "integration identity or source changed")
        pointer_path = _pointer(run, execution, wave, task)
        pending_revision = (identity if intent_path.exists() and pointer_path.exists()
                            and read(pointer_path).get("revision_id") == identity
                            and not (root / "published.json").exists() else None)
        remaining = _remaining_exclusive(run, execution, wave, task, pending=pending_revision)
        if intent_path.exists() or intent_path.is_symlink():
            intent = read(intent_path)
            require(intent["revision_id"] == identity and intent["review"] == review_value
                    and intent["coordinator_session_hash"] == owner["coordinator_session_sha256"]
                    and intent.get("remaining_exclusive") == remaining, "recovery intent changed")
            old_assignment = read(Path(intent["old_assignment_path"]))
            old_state = intent["prior_state"]
            old_basis = read(run / "bases" / execution / (old_assignment["basis_sha256"] + ".json"))
            _, blocked = read_receipt(old_assignment, old_state)
            observed = read(termination_path)
            require(str(termination_path) == intent["termination_path"]
                    and digest(observed) == intent["termination_sha256"], "recovery termination changed")
        else:
            old_assignment, old_state, observed = termination(run, execution, wave, task, termination_path, session)
            require(old_state["status"] == "running" and old_state["finish_intent"] is None,
                    "helper revision requires an unfinished native task")
            _, blocked = read_receipt(old_assignment, old_state)
            require(blocked["worker_result"]["status"] == "blocked", "helper revision requires a canonical blocked receipt")
            old_basis = read(run / "bases" / execution / (old_assignment["basis_sha256"] + ".json"))
            require(basis_digest(old_basis) == old_assignment["basis_sha256"], "old basis changed")
            pointer = read(run / "objective-impact/execution" / (execution + ".json"))
            require(pointer == {"schema": "workflow/execution-basis-pointer-v2",
                                "path": f"bases/{execution}/{old_assignment['basis_sha256']}.json",
                                "sha256": old_assignment["basis_sha256"]}, "old basis is no longer selected")
            intent = {"revision_id": identity, "review": review_value, "old_assignment_path":
                      str(engine.assignment_path(run, execution, wave, task)), "prior_state": old_state,
                      "termination_path": str(termination_path), "termination_sha256": digest(observed),
                      "coordinator_session_hash": owner["coordinator_session_sha256"], "remaining_exclusive": remaining}
        current_state = read(engine.task_path(run, execution, wave, task))
        pending = {**old_state, "status": PENDING}
        require(current_state in (old_state, pending), "native writer state changed during helper revision")
        require(next_session not in old_state["worker_session_hash_history"], "helper recovery needs a fresh native session")
        for other in (run / "execution").glob("*/tasks/*/*.json"):
            require(next_session not in read(other).get("worker_session_hash_history", []), "native identity already owns a task")
        require_released(run, old_assignment)
        worker = Path(old_assignment["worktree"])
        require(engine.head(worker) == old_assignment["base_head"] and engine.branch(worker) == old_assignment["branch"]
                and str(engine.git_common_dir(worker)) == old_assignment["git_common_dir"], "worker Git identity changed")
        engine._verify_worker_paths(worker, engine._working_paths(worker),
                                    tuple(engine.WriteClaim(**v) for v in old_assignment["write_claims"]),
                                    old_assignment["project_scope"], run)
        candidate = _candidate(coordinator, old_assignment)
        new_basis = _basis(run, execution, coordinator, old_basis)
        authority = _repair_owner().worker_recovery_authority(run, execution, blocked["receipt_sha256"], coordinator["integration_head"])
        from workflow_unresolved_recovery import helper_authority
        deferred_authority = helper_authority(run, execution, authority)
        _review(run, review_path, old_basis, new_basis, old_assignment, blocked, candidate,
                unresolved=deferred_authority is not None)
        # read_receipt authenticates this basis against the exact assignment.
        # Checkpoint fingerprints are a projection, not the basis authority.
        require((authority["classification"] == "VALIDATION_DEFECT" or deferred_authority is not None)
                and blocked["basis_sha256"] == basis_digest(old_basis),
                "helper revision requires counted causal authority for the old basis")
        new_assignment = {**old_assignment, "basis_sha256": basis_digest(new_basis)}
        new_assignment["assignment_digest"] = engine.sha256_json({k: v for k, v in new_assignment.items() if k != "assignment_digest"})
        receipt = {"schema": SCHEMA, **intent, "run_dir": str(run), "execution_id": execution,
                   "wave_id": wave, "task_id": task, "old_assignment_sha256": digest(old_assignment),
                   "new_assignment_sha256": digest(new_assignment), "old_basis_sha256": basis_digest(old_basis),
                   "new_basis_sha256": basis_digest(new_basis), "candidate": candidate,
                   "repair_authority": authority, "blocked_receipt_sha256": blocked["receipt_sha256"],
                   "next_worker_session_hash": next_session}
        if deferred_authority is not None:
            receipt["unresolved_recovery"] = deferred_authority
        receipt["receipt_sha256"] = digest(receipt)
        approval = {"schema": "workflow/recovery-authorization-v2", "assignment_digest": new_assignment["assignment_digest"],
                    "attempt": old_state["attempt"], "prior_worker_session_hash": old_state["worker_session_hash"],
                    "next_worker_session_hash": next_session, "coordinator_session_hash": owner["coordinator_session_sha256"],
                    "termination_path": str(termination_path), "termination_sha256": digest(observed),
                    "worker_result_receipt_sha256": blocked["receipt_sha256"], "repair_authority": authority}
        approval_path = recovery_path(run, execution, task, old_state["attempt"], owner["coordinator_session_sha256"])
        for path, value in ((intent_path, intent), (root / "assignment.json", new_assignment),
                            (root / "receipt.json", receipt), (approval_path, approval),
                            (root / "published.json", {"receipt_sha256": receipt["receipt_sha256"]})):
            _check_existing(path, value)
        require(_candidate(coordinator, old_assignment) == candidate
                and _basis(run, execution, coordinator, old_basis) == new_basis
                and _remaining_exclusive(run, execution, wave, task, pending=pending_revision) == remaining,
                "candidate or helper closure changed before publication")
        from workflow_factory import active as factory_active
        if factory_active(run):
            from workflow_native_launch import reserve
            reserve(run, new_assignment, next_session, recovery_attempt=old_state["attempt"])
        _put(intent_path, intent)
        _put(run / "bases" / execution / (basis_digest(new_basis) + ".json"), new_basis)
        _put(root / "assignment.json", new_assignment)
        _put(root / "receipt.json", receipt)
        # Pending state fences the old session before either current projection moves.
        write(engine.task_path(run, execution, wave, task), pending)
        write(run / "objective-impact/execution" / (execution + ".json"),
              {"schema": "workflow/execution-basis-pointer-v2", "path": f"bases/{execution}/{basis_digest(new_basis)}.json",
               "sha256": basis_digest(new_basis)})
        write(_pointer(run, execution, wave, task), {"schema": POINTER, "revision_id": identity,
                                                    "receipt_sha256": receipt["receipt_sha256"]})
        _put(approval_path, approval)
        _put(root / "published.json", {"receipt_sha256": receipt["receipt_sha256"]})
        return {"revision_id": identity, "receipt_sha256": receipt["receipt_sha256"],
                "basis_sha256": basis_digest(new_basis), "assignment_digest": new_assignment["assignment_digest"],
                "launch": launch_contract(root / "assignment.json", new_assignment, recovery_attempt=old_state["attempt"],
                                          native_session_sha256=next_session)}


def require_recovery_candidate(run, assignment, state, session_hash):
    """Recheck the frozen candidate before the fresh native worker takes ownership."""
    if state["status"] not in {PENDING, "baseline_revision_pending"}:
        return
    import workflow_execution as engine
    selected = _selected_revision(run, assignment)
    require(selected is not None, "pending task has no helper revision")
    receipt, old, _ = selected
    if receipt.get("kind") in {"stopped-cohort", "stopped-baseline"}:
        stopped_revision_context(run, assignment, state)
        # Adoption supplies no next-session or recovery authority. The caller
        # still verifies the exact ordinary recovery approval and fresh claim.
        return
    require(read(_root(run, assignment["execution_id"]) / receipt["revision_id"] / "published.json")
            == {"receipt_sha256": receipt["receipt_sha256"]}, "helper publication is incomplete")
    require(state == {**receipt["prior_state"], "status": PENDING}
            and session_hash == receipt["next_worker_session_hash"], "helper recovery ownership changed")
    coordinator = engine._load_coordinator(run, assignment["execution_id"])
    require(_candidate(coordinator, old) == receipt["candidate"], "candidate changed before helper recovery")


def _qualification_record(run, reference, *, evidence=False):
    """Read bounded owner-private JSON, rejecting alternate path spellings."""
    require(isinstance(reference, str) and 0 < len(reference) <= 1024,
            "qualification reference is invalid")
    path = Path(reference)
    roots = {"context", "evidence"} if evidence else {"evidence"}
    require(not path.is_absolute() and path.parts and path.parts[0] in roots
            and not any(part in {".", ".."} for part in path.parts)
            and str(path) == reference and path.suffix == ".json",
            "qualification evidence must belong to this run")
    return read(run / path)


def verify_failed_qualification(run, execution, dispatch, reference, session, *, admitted=None):
    """Verify a failed remedy qualification, never the original oracle's result.

    Caller holds project/execution/repair locks. Historical replay checks the
    immutable admitted proof instead of requiring a later worker to stay current.
    """
    import workflow_execution as engine
    import workflow_task_acceptance as acceptance
    from workflow_objectives import authorize_coordinator
    from workflow_reconcile import observe_termination
    from workflow_resources import active_leases
    from workflow_validation import require_quiescent
    from workflow_worker_results import read_receipt

    owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
    value = _qualification_record(run, reference)
    require(set(value) == {"schema", "execution_id", "wave_id", "task_id", "dispatch_id",
                          "helper_revision_id", "worker_result_receipt_sha256", "original_oracle_status",
                          "reason", "causality", "changed_helpers", "regression_evidence",
                          "regression_evidence_sha256"}
            and value["schema"] == QUALIFICATION and value["execution_id"] == execution
            and value["dispatch_id"] == dispatch and value["original_oracle_status"] == "not_run"
            and value["reason"] == "introduced_helper_regression" and value["causality"] == "proven",
            "qualification lacks exact unsuccessful pre-oracle evidence")
    revision, _, assignment = _revision(run, execution, value["helper_revision_id"])
    wave, task = revision["wave_id"], revision["task_id"]
    require(value["wave_id"] == wave and value["task_id"] == task
            and revision["repair_authority"]["dispatch_id"] == dispatch
            and revision["repair_authority"]["classification"] == "VALIDATION_DEFECT"
            and read(_root(run, execution) / revision["revision_id"] / "published.json")
            == {"receipt_sha256": revision["receipt_sha256"]},
            "qualification does not belong to the admitted helper repair")
    changed = value["changed_helpers"]
    require(isinstance(changed, dict) and 0 < len(changed) <= 64
            and all(name in revision["review"]["files"] and row == revision["review"]["files"][name]
                    for name, row in changed.items()), "regression is not in the reviewed helper delta")
    observation = _qualification_record(run, value["regression_evidence"], evidence=True)
    require(isinstance(observation, dict) and observation
            and digest(observation) == value["regression_evidence_sha256"],
            "bounded regression evidence changed or is missing")
    if admitted is None:
        require_quiescent(run)
        require(not active_leases(run), "qualification requires released runtime leases")
        state = read(engine.task_path(run, execution, wave, task))
        engine._validate_task_liveness(state)
        selected = _selected_revision(run, assignment)
        require(selected is not None and selected[0] == revision,
                "qualification helper revision is no longer selected")
        pointer = read(run / "objective-impact/execution" / (execution + ".json"))
        require(pointer == {"schema": "workflow/execution-basis-pointer-v2",
                            "path": f"bases/{execution}/{assignment['basis_sha256']}.json",
                            "sha256": assignment["basis_sha256"]}, "qualification basis is no longer selected")
    else:
        require(isinstance(admitted, dict) and set(admitted) in ({
            "record_sha256", "helper_receipt_sha256", "blocked_receipt_sha256", "stopped_state"}, {
            "record_sha256", "helper_receipt_sha256", "blocked_receipt_sha256", "stopped_state", "remaining_exclusive"}),
            "admitted qualification proof is invalid")
        state = admitted["stopped_state"]
    prior = revision["prior_state"]
    require(state.get("status") == "running" and state.get("finish_intent") is None
            and state.get("attempt") == prior["attempt"] + 1
            and state.get("worker_session_hash") == revision["next_worker_session_hash"]
            and state.get("worker_session_hash_history") == prior["worker_session_hash_history"]
            + [revision["next_worker_session_hash"]], "qualification requires the exact fresh claimed attempt")
    _, blocked = read_receipt(assignment, state)
    require(blocked["worker_result"]["status"] == "blocked"
            and blocked["receipt_sha256"] == value["worker_result_receipt_sha256"]
            and blocked["receipt_sha256"] != revision["blocked_receipt_sha256"],
            "qualification requires the new canonical blocked result")
    if admitted is None:
        require(blocked["coordinator_session_hash"] == owner["coordinator_session_sha256"],
                "qualification termination has a foreign observer")
        observed_assignment, observed_state, _ = observe_termination(
            run, execution, wave, task, Path(blocked["termination_path"]))
        require(observed_assignment == assignment and observed_state == state,
                "qualification writer changed during termination verification")
        coordinator = engine._load_coordinator(run, execution)
        remaining = _remaining_exclusive(run, execution, wave, task)
        for path, head, branch, common in (
            (Path(coordinator["integration_worktree"]), coordinator["integration_head"],
             coordinator["integration_branch"], coordinator["git_common_dir"]),
            (Path(assignment["worktree"]), assignment["base_head"], assignment["branch"],
             assignment["git_common_dir"]),
        ):
            require(engine.head(path) == head and engine.branch(path) == branch
                    and str(engine.git_common_dir(path)) == common, "qualification Git identity changed")
        require(engine.clean(Path(coordinator["integration_worktree"]))
                and _candidate(coordinator, assignment) == revision["candidate"],
                "qualification candidate changed")
        key = acceptance._task_key(assignment, state["attempt"])
        index = acceptance._root(run) / "tasks" / (key + ".json")
        require(not index.exists() and not index.is_symlink()
                and all(read(p).get("target", {}).get("key") != key
                        for p in (acceptance._root(run) / "operations").glob("*.json")),
                "original oracle was reserved or run in this attempt")
    proof = {"record_sha256": digest(value), "helper_receipt_sha256": revision["receipt_sha256"],
             "blocked_receipt_sha256": blocked["receipt_sha256"], "stopped_state": state}
    if admitted is None:
        proof["remaining_exclusive"] = remaining
    elif "remaining_exclusive" in admitted:
        proof["remaining_exclusive"] = _remaining_exclusive(
            run, execution, wave, task, admitted=admitted["remaining_exclusive"])
    require(admitted is None or proof == admitted, "immutable qualification proof changed")
    return proof


def qualification_failure_context(run, execution, assignment, receipt_sha256, completion_sha256, session):
    """Admit stopped diagnostic intake across helper drift, never worker effects.

    The classifier holds project/execution/repair locks and binds the returned
    delta in the event. Every read rechecks current stopped proof and the exact
    completed qualification; helper adoption still needs the normal full review.
    """
    import workflow_execution as engine
    from workflow_objectives import check_dispatch
    from workflow_worker_results import read_receipt

    check_dispatch(run, allow_complete=True)
    engine._validate_assignment_record(assignment)
    selected = _selected_revision(run, assignment)
    require(selected is not None, "diagnostic intake requires a selected helper revision")
    revision = selected[0]
    dispatch = revision["repair_authority"]["dispatch_id"]
    owner = _repair_owner()
    completion = read(owner._repair_root(run, execution) / "completions" / (dispatch + ".json"))
    require(completion.get("schema") == "agentic-sdlc/repair-completion-v1"
            and completion.get("execution_id") == execution and completion.get("dispatch_id") == dispatch
            and completion.get("result") == "failed_verification"
            and completion.get("sha256") == completion_sha256
            == owner._digest({k: v for k, v in completion.items() if k != "sha256"}),
            "diagnostic intake requires the exact failed qualification completion")
    control = owner._load_control(run, execution)
    attempts = control["active_blocker"]["attempts"]
    matching = [item for item in attempts if item["dispatch_id"] == dispatch]
    require(len(matching) == 1 and matching[0]["result"] == "failed_verification"
            and matching[0]["verification_reference"] == completion["verification_reference"]
            and matching[0]["classification_id"] == revision["repair_authority"]["classification_id"]
            and matching[0]["event_id"] == revision["repair_authority"]["event_id"],
            "qualification no longer belongs to the active lifetime issue")
    event = owner._load_event(run, execution, matching[0]["event_id"])
    later = attempts[attempts.index(matching[0]) + 1:]
    require(event["blocker_key"] == control["active_blocker"]["blocker_key"]
            and (not later or (len(later) == 1 and later[0]["result"] is None
                 and later[0]["event_id"] == control["current_event_id"]
                 and later[0]["blocker_key"] == event["blocker_key"])),
            "qualification is not the latest completed attempt")
    proof = verify_failed_qualification(run, execution, dispatch, completion["verification_reference"], session)
    require(proof == completion.get("qualification") and proof["blocked_receipt_sha256"] == receipt_sha256,
            "current stopped proof differs from completed qualification")
    coordinator = engine._load_coordinator(run, execution)
    from workflow_unresolved_recovery import frozen
    require(coordinator.get("status") != "deferred"
            and not frozen(run, execution),
            "deferred execution cannot admit new failure context")
    old = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
    changed = _helper_delta(old, _basis(run, execution, coordinator, old))
    require(changed, "stopped qualification intake requires an observed helper delta")
    state = proof["stopped_state"]
    _, blocked = read_receipt(assignment, state)
    return state, blocked, {"blocker_key": event["blocker_key"],
                            "basis_sha256": assignment["basis_sha256"],
                            "pending_event_id": later[0]["event_id"] if later else None,
                            "helper_qualification": "sha256:" + completion_sha256,
                            "helper_delta": "sha256:" + digest(changed)}


def stopped_failure_context(run, execution, assignment, receipt_sha256, session, *,
                            review_path=None, admitted=None):
    """Coordinator entry to pure stopped proof; callers own locks/publication."""
    from workflow_objectives import authorize_coordinator
    authorize_coordinator(run, session, owner="agentic-sdlc")
    return observe_stopped_failure_context(run, execution, assignment, receipt_sha256,
                                          review_path=review_path, admitted=admitted)


def observe_stopped_failure_context(run, execution, assignment, receipt_sha256, *,
                                    review_path=None, admitted=None):
    """Read exact stopped diagnostic proof, without adopting or publishing state.

    Callers hold owner locks and independently establish effect authority. This
    reader also supports pre-claim verification without impersonating the
    coordinator. It never grants worker or mutation authority.
    """
    import workflow_execution as engine
    from workflow_objectives import validate_run, check_dispatch
    from workflow_reconcile import observe_termination
    from workflow_resources import active_leases, require_released
    from workflow_validation import require_quiescent
    from workflow_worker_results import read_receipt

    run = run.absolute()
    owner, _ = validate_run(run, owner="agentic-sdlc")
    check_dispatch(run)
    engine._validate_assignment_record(assignment)
    require(assignment["run_dir"] == str(run) and assignment["execution_id"] == execution,
            "stopped diagnostic assignment belongs to another execution")
    wave, task = assignment["wave_id"], assignment["task_id"]
    require(read(engine.assignment_path(run, execution, wave, task)) == assignment,
            "stopped diagnostic assignment is no longer selected")
    coordinator = engine._load_coordinator(run, execution)
    from workflow_unresolved_recovery import frozen
    require(coordinator.get("status") != "deferred"
            and not frozen(run, execution),
            "deferred execution cannot admit stopped diagnostic context")
    remaining = _remaining_exclusive(run, execution, wave, task)
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    require(pointer == {"schema": "workflow/execution-basis-pointer-v2",
                        "path": f"bases/{execution}/{assignment['basis_sha256']}.json",
                        "sha256": assignment["basis_sha256"]}, "stopped diagnostic basis is no longer selected")
    state = read(engine.task_path(run, execution, wave, task))
    engine._validate_task_liveness(state)
    require(state["status"] == "running" and state["finish_intent"] is None,
            "stopped diagnostic context requires an unfinished native task")
    _, blocked = read_receipt(assignment, state)
    require(blocked["worker_result"]["status"] == "blocked"
            and blocked["receipt_sha256"] == receipt_sha256
            and blocked["coordinator_session_hash"] == owner["coordinator_session_sha256"],
            "stopped diagnostic context requires the exact current blocked receipt")
    observed_assignment, observed_state, _ = observe_termination(
        run, execution, wave, task, Path(blocked["termination_path"]))
    require(observed_assignment == assignment and observed_state == state,
            "stopped diagnostic writer changed during termination verification")
    require_quiescent(run)
    require(not active_leases(run), "stopped diagnostic context requires released runtime leases")
    require_released(run, assignment)
    integration, worker = Path(coordinator["integration_worktree"]), Path(assignment["worktree"])
    for path, head, branch, common in (
        (integration, coordinator["integration_head"], coordinator["integration_branch"], coordinator["git_common_dir"]),
        (worker, assignment["base_head"], assignment["branch"], assignment["git_common_dir"]),
    ):
        require(engine.head(path) == head and engine.branch(path) == branch
                and str(engine.git_common_dir(path)) == common, "stopped diagnostic Git identity changed")
    require(engine.clean(integration), "stopped diagnostic integration is dirty")
    engine._verify_worker_paths(worker, engine._working_paths(worker),
                                tuple(engine.WriteClaim(**v) for v in assignment["write_claims"]),
                                assignment["project_scope"], run)
    candidate = _candidate(coordinator, assignment)
    old = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
    new = _basis(run, execution, coordinator, old)
    changed = _helper_delta(old, new)
    review = None
    if changed:
        require(isinstance(review_path, Path), "stopped helper drift requires an exact passing review")
        relative = review_path.absolute().relative_to(run) if review_path.absolute().is_relative_to(run) else None
        require(relative is not None and relative.parts and relative.parts[0] == "context" and ".." not in relative.parts
                and relative.suffix == ".json", "stopped helper review must belong to run context")
        value = _review(run, review_path, old, new, assignment, blocked, candidate)
        review = {"reference": str(relative), "sha256": digest(value)}
    else:
        require(review_path is None, "unchanged helpers cannot consume a stale review")
    proof = {"schema": "workflow/stopped-failure-context-v1", "run_dir": str(run),
             "execution_id": execution, "wave_id": wave, "task_id": task,
             "assignment_digest": assignment["assignment_digest"], "basis_sha256": assignment["basis_sha256"],
             "worker_result_receipt_sha256": blocked["receipt_sha256"],
             "coordinator_session_sha256": owner["coordinator_session_sha256"],
             "state_sha256": digest(state), "candidate_sha256": digest(candidate),
             "helper_review": review, "helper_delta_sha256": digest(changed),
             "observed_basis_sha256": basis_digest(new), "remaining_exclusive": remaining}
    require(admitted is None or proof == admitted, "frozen stopped diagnostic proof changed")
    return state, blocked, proof
