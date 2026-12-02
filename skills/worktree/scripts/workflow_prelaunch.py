"""Prove untouched allocations and own counted prelaunch helper adoption."""
from pathlib import Path

from workflow_state import WorkflowError, digest, read, write
from workflow_validation import digest as basis_digest

CONTEXT = "workflow/prelaunch-context-v1"
REVIEW = "workflow/prelaunch-helper-review-v1"
FINDING = "workflow/prelaunch-source-finding-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("PRELAUNCH_INVALID", message)


def unarmed(state):
    require(state.get("status") == "assigned" and type(state.get("attempt")) is int
            and state["attempt"] == 0 and state.get("worker_session_hash_history") == []
            and type(state.get("heartbeat_sequence")) is int and state["heartbeat_sequence"] == 0
            and all(state.get(k) is None for k in (
                "dispatched_at", "dispatched_clock", "reserved_native_session_sha256", "worker_session_hash",
                "worker_started_at", "worker_started_clock", "last_heartbeat_at", "last_heartbeat_clock",
                "heartbeat_phase", "finish_intent", "result_digest", "commit")),
            "helper adoption requires an untouched, never-dispatched assignment")


def require_unissued(run, key, task, state, coordinator):
    """Read-only proof for recovery readiness; caller holds project/execution locks.

    The task-claims owner must authenticate inventory before this check. Keep
    allocation, assignment, capacity and attempt records intact for ordinary arm.
    """
    import workflow_execution as e
    from workflow_continuation import _candidate
    execution, wave, task_id = key
    unarmed(state)
    assignment = read(e.assignment_path(run, *key))
    e._validate_assignment_handoff(run, execution, coordinator, assignment, task)
    root = e.execution_dir(run, execution)
    materialized = root / "candidate-preservation/materializations" / assignment["assignment_digest"]
    require(not materialized.exists() and not materialized.is_symlink(),
            "unissued allocation has candidate materialization")
    # A crash can publish a native reservation or result before task-state
    # projection. Never infer absence of effects from that projection alone.
    folders = [root / name for name in ("results", "worker-results", "admissions", "sessions",
                                        "recoveries", "terminations")]
    folders += [run / "factory/native-launches", run / "factory/sessions",
                run / "task-acceptance/operations", run / "task-acceptance/receipts",
                root / "validation/operations", root / "validation/receipts"]
    for folder in folders:
        for path in folder.rglob("*.json"):
            value = read(path)
            for identity in (value, value.get("target", {})):
                require(identity.get("assignment_digest") != assignment["assignment_digest"]
                        and not (identity.get("execution_id") == execution and identity.get("task_id") == task_id),
                        "unissued allocation has worker effects or a native reservation")
    for checkout, expected_head, expected_branch, common in (
        (Path(assignment["worktree"]), assignment["base_head"], assignment["branch"], assignment["git_common_dir"]),
        (Path(coordinator["integration_worktree"]), coordinator["integration_head"],
         coordinator["integration_branch"], coordinator["git_common_dir"]),
    ):
        registration = e.worktrees(checkout).get(checkout)
        require(registration is not None and registration.get("HEAD") == expected_head
                and registration.get("branch") == "refs/heads/" + expected_branch
                and str(e.git_common_dir(checkout)) == common
                and e.head(checkout) == expected_head and e.branch(checkout) == expected_branch
                and e.clean(checkout), "unissued allocation checkout changed")
        _candidate(checkout)  # Also rejects hidden tracked changes/index flags.


def context(run, execution, wave, task, session, *, resuming=None):
    """Pure observation; caller holds project/execution locks."""
    import workflow_execution as e
    import workflow_support_revision as support
    from workflow_objectives import authorize_coordinator
    from workflow_task_claims import inventory
    from workflow_resources import active_leases
    from workflow_validation import require_quiescent
    run = Path(run).absolute()
    owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
    from workflow_factory import active
    require(active(run), "prelaunch helper adoption requires an active software factory")
    c = e._load_coordinator(run, execution)
    e._factory_admission(run, c)
    require(c["status"] == "waves_running" and c.get("active_wave") == wave,
            "prelaunch context requires its allocated current wave")
    require_quiescent(run)
    require(not active_leases(run), "prelaunch runtime leases must be released")
    key = (execution, wave, task)
    _tasks, active, reserved, _waves = inventory(run)
    require(active == {key} and reserved <= {key}, "prelaunch helper adoption requires the sole allocation")
    selected = e.assignment_path(run, *key)
    original = Path(resuming["old_assignment_path"]) if resuming else selected
    if resuming:
        revised = support._root(run, execution) / resuming["revision_id"] / "assignment.json"
        require(selected in {original, revised}, "prelaunch assignment selection changed")
    assignment = read(original)
    e._validate_assignment_record(assignment)
    require(all(assignment[n] == v for n, v in zip(("execution_id", "wave_id", "task_id"), key))
            and assignment["run_dir"] == str(run), "prelaunch assignment is foreign")
    state = read(e.task_path(run, *key))
    unarmed(state)
    root = e.execution_dir(run, execution)
    for path in root.glob("tasks/*/*.json"):
        if path != e.task_path(run, *key):
            peer = read(path)
            require(peer["status"] == "planned" and peer.get("assignment_digest") is None
                    and peer.get("attempt") == 0 and not peer.get("worker_session_hash_history"),
                    "prelaunch helper adoption cannot rewrite an execution with earlier workers")
    require(list(root.glob("assignments/*/*.json")) == [root / "assignments" / wave / (task + ".json")],
            "prelaunch context contains other original assignments")
    for folder in ("results", "worker-results", "admissions", "sessions", "recoveries", "terminations"):
        require(not list((root / folder).rglob("*.json")), "prelaunch context already has worker effects")
    for path in (run / "factory/native-launches").glob("*.json"):
        record = read(path)
        require(record.get("execution_id") != execution, "prelaunch context already reserved a native launch")
    for path in (run / "factory/sessions").glob("*.json"):
        require(read(path).get("execution_id") != execution, "prelaunch context already has a native claim")
    integration, worker = Path(c["integration_worktree"]), Path(assignment["worktree"])
    require(e.head(integration) == c["integration_head"] and e.branch(integration) == c["integration_branch"]
            and str(e.git_common_dir(integration)) == c["git_common_dir"] and e.clean(integration),
            "prelaunch integration changed")
    require(e.head(worker) == assignment["base_head"] and e.branch(worker) == assignment["branch"]
            and str(e.git_common_dir(worker)) == assignment["git_common_dir"] and e.clean(worker),
            "prelaunch worker changed before claim")
    e._validate_assignment_handoff(run, execution, c, assignment, e._task_plan_from_state(state))
    old = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
    require(basis_digest(old) == assignment["basis_sha256"], "prelaunch basis changed")
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    allowed = {assignment["basis_sha256"]}
    if resuming:
        allowed.add(resuming["new_basis_sha256"])
    require(pointer.get("sha256") in allowed and pointer == {
        "schema": "workflow/execution-basis-pointer-v2", "sha256": pointer["sha256"],
        "path": f"bases/{execution}/{pointer['sha256']}.json"}, "prelaunch basis is no longer selected")
    candidate = support._candidate(c, assignment)
    value = {"schema": CONTEXT, "run_dir": str(run), "execution_id": execution, "wave_id": wave,
             "task_id": task, "coordinator_session_sha256": owner["coordinator_session_sha256"],
             "coordinator": c, "wave": read(e.wave_path(run, execution, wave)), "task_state": state,
             "old_assignment_path": str(original), "old_assignment_sha256": digest(assignment),
             "old_basis_sha256": basis_digest(old), "candidate": candidate}
    new = support._basis(run, execution, c, old)
    return {"context": value, "helper_delta": support._helper_delta(old, new)}


def observe(run, execution, wave, task, session):
    import workflow_execution as e
    with e._execution_transition_lock(run, execution):
        observed = context(run, execution, wave, task, session)
        # CLI output removes private task bodies; bind the full owner observation.
        return {**observed, "context_sha256": digest(observed["context"])}


def review(run, path, observed):
    path = Path(path).absolute()
    require(path.is_relative_to(run / "context") and ".." not in path.parts,
            "prelaunch review must belong to run context")
    value = read(path)
    ctx = observed["context"]
    require(set(value) == {"schema", "context_sha256", "old_basis_sha256", "old_assignment_sha256",
                           "files", "code_review", "security_review", "checks"}
            and value["schema"] == REVIEW and value["context_sha256"] == digest(ctx)
            and value["old_basis_sha256"] == ctx["old_basis_sha256"]
            and value["old_assignment_sha256"] == ctx["old_assignment_sha256"]
            and value["files"] == observed["helper_delta"] and value["files"]
            and value["code_review"] == value["security_review"] == "passed"
            and isinstance(value["checks"], list) and value["checks"]
            and all(isinstance(row, dict) and row.get("outcome") == "passed"
                    and isinstance(row.get("command"), str) and row["command"] for row in value["checks"]),
            "prelaunch helper review is incomplete or changed")
    return value


def validate_revision(run, receipt, old, new):
    """Historical selected-assignment reader; never reopen mutable worker state."""
    import workflow_support_revision as support
    require(receipt.get("kind") == "prelaunch" and "blocked_receipt_sha256" not in receipt
            and "termination_path" not in receipt and "next_worker_session_hash" not in receipt,
            "prelaunch revision cannot manufacture recovery evidence")
    ctx = receipt["prelaunch_context"]
    require(ctx["schema"] == CONTEXT and ctx["old_assignment_path"] == receipt["old_assignment_path"]
            and ctx["old_assignment_sha256"] == digest(old)
            and ctx["old_basis_sha256"] == old["basis_sha256"]
            and receipt["prior_state"] == ctx["task_state"]
            and all(ctx[k] == receipt[k] for k in ("run_dir", "execution_id", "wave_id", "task_id")),
            "prelaunch revision changed its immutable context")
    unarmed(ctx["task_state"])
    old_basis = read(run / "bases" / receipt["execution_id"] / (old["basis_sha256"] + ".json"))
    new_basis = read(run / "bases" / receipt["execution_id"] / (new["basis_sha256"] + ".json"))
    require(receipt["review"]["schema"] == REVIEW
            and receipt["review"]["context_sha256"] == digest(ctx)
            and receipt["review"]["files"] == support._helper_delta(old_basis, new_basis),
            "prelaunch revision changed its reviewed helper closure")
    owner = support._repair_owner()
    event = owner._load_event(run, receipt["execution_id"], receipt["repair_authority"]["event_id"])
    proof = owner._prelaunch_call("historical", run, event)
    require(proof["context"] == ctx and proof["review"] == receipt["review"],
            "prelaunch revision lost its counted failure proof")
    dispatch = owner._read_json(owner._repair_root(run, receipt["execution_id"]) / "dispatches" /
                               (receipt["repair_authority"]["dispatch_id"] + ".json"))
    require(dispatch["event_id"] == event["event_id"]
            and dispatch["classification_id"] == receipt["repair_authority"]["classification_id"]
            and dispatch["status"] == "dispatched" and dispatch["result"] is None
            and owner._digest({name: dispatch.get(name) for name in (
                "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")})
            == receipt["repair_authority"]["dispatch_id"]
            and dispatch["blocker_key"] == event["blocker_key"]
            and receipt["repair_authority"]["fingerprints"] == event["fingerprints"],
            "prelaunch revision has no immutable counted dispatch")


def authorize(run, execution, wave, task, review_path, session):
    """Append a reviewed assignment/basis revision, then normal arm/start owns launch."""
    import workflow_execution as e
    import workflow_support_revision as support
    from workflow_objectives import authorize_coordinator
    run = Path(run).absolute()
    with e._execution_transition_lock(run, execution):
        owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        review_value = read(review_path)
        identity = digest({"execution": execution, "wave": wave, "task": task,
                           "review": digest(review_value), "coordinator": owner["coordinator_session_sha256"]})
        root = support._root(run, execution) / identity
        intent_path = root / "intent.json"
        selected = support._pointer(run, execution, wave, task)
        if (root / "published.json").exists() and selected.exists():
            receipt, _, new = support._revision(run, execution, identity)
            expected = {"schema": support.POINTER, "revision_id": identity, "receipt_sha256": receipt["receipt_sha256"]}
            if read(selected) == expected:
                require(read(root / "published.json") == {"receipt_sha256": receipt["receipt_sha256"]}
                        and receipt["review"] == review_value, "prelaunch replay changed")
                return {"status": "already_selected", "revision_id": identity,
                        "basis_sha256": new["basis_sha256"], "assignment_digest": new["assignment_digest"]}
        intent = read(intent_path) if intent_path.exists() else None
        observed = context(run, execution, wave, task, session, resuming=intent)
        ctx = observed["context"]
        require(review(run, review_path, observed) == review_value, "prelaunch review changed during observation")
        rc = support._repair_owner()
        authority = rc._prelaunch_call("authority", run, execution, ctx, review_value)
        old = read(Path(ctx["old_assignment_path"]))
        old_basis = read(run / "bases" / execution / (old["basis_sha256"] + ".json"))
        new_basis = support._basis(run, execution, ctx["coordinator"], old_basis)
        new = {**old, "basis_sha256": basis_digest(new_basis)}
        new["assignment_digest"] = e.sha256_json({k: v for k, v in new.items() if k != "assignment_digest"})
        expected_intent = {"revision_id": identity, "old_assignment_path": ctx["old_assignment_path"],
                           "new_basis_sha256": new["basis_sha256"], "context": ctx, "review": review_value,
                           "repair_authority": authority}
        require(intent is None or intent == expected_intent, "prelaunch interrupted intent changed")
        receipt = {"schema": support.SCHEMA, "kind": "prelaunch", "revision_id": identity,
                   "run_dir": str(run), "execution_id": execution, "wave_id": wave, "task_id": task,
                   "old_assignment_path": ctx["old_assignment_path"], "old_assignment_sha256": digest(old),
                   "new_assignment_sha256": digest(new), "old_basis_sha256": old["basis_sha256"],
                   "new_basis_sha256": new["basis_sha256"], "prior_state": ctx["task_state"],
                   "prelaunch_context": ctx, "candidate": ctx["candidate"], "review": review_value,
                   "repair_authority": authority}
        receipt["receipt_sha256"] = digest(receipt)
        writes = [(intent_path, expected_intent),
                  (run / "bases" / execution / (new["basis_sha256"] + ".json"), new_basis),
                  (root / "assignment.json", new), (root / "receipt.json", receipt),
                  (root / "published.json", {"receipt_sha256": receipt["receipt_sha256"]})]
        for path, value in writes:
            support._check_existing(path, value)
        require(context(run, execution, wave, task, session, resuming=intent) == observed,
                "prelaunch context changed before publication")
        for path, value in writes:
            support._put(path, value)
        # Publishing the new basis first fences the old assignment. The final
        # selected pointer exposes only a fully published immutable revision.
        write(run / "objective-impact/execution" / (execution + ".json"), {
            "schema": "workflow/execution-basis-pointer-v2", "sha256": new["basis_sha256"],
            "path": f"bases/{execution}/{new['basis_sha256']}.json"})
        write(selected, {"schema": support.POINTER, "revision_id": identity,
                         "receipt_sha256": receipt["receipt_sha256"]})
        return {"status": "adopted", "revision_id": identity, "receipt_sha256": receipt["receipt_sha256"],
                "basis_sha256": new["basis_sha256"], "assignment_digest": new["assignment_digest"]}
