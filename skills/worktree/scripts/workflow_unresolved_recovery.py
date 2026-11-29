"""Explicit, append-only recovery of a retained unresolved execution.

The original deferral is evidence, not a renewable allowance. Diagnostic
operations use the classifier's canonical producers while all product writers
remain frozen. Only the coordinator may change this recovery projection.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
from contextvars import ContextVar
from contextlib import contextmanager

from workflow_state import try_lock, WorkflowError, digest, lock, read, write

SCHEMA = "workflow/unresolved-recovery-v1"
HASH = re.compile(r"[a-f0-9]{64}\Z")
FROZEN = frozenset({"diagnosing", "deferred"})
_operation = ContextVar("unresolved_diagnostic_operation", default=None)
_helper_basis_scope = ContextVar("unresolved_helper_basis_review", default=None)


def require(condition, message):
    if not condition:
        raise WorkflowError("UNRESOLVED_RECOVERY_INVALID", message)


def _root(run, execution):
    require(isinstance(execution, str) and re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", execution),
            "invalid recovery execution")
    return run / "unresolved-queue/recovery" / execution


def _owner():
    from workflow_support_revision import _repair_owner
    return _repair_owner()


def _put(path, value):
    require(len((json.dumps(value, sort_keys=True, indent=2) + "\n").encode()) <= 4 * 1024 * 1024,
            "recovery record exceeds its bound")
    if path.exists() or path.is_symlink():
        require(read(path) == value, "immutable recovery replay changed")
    else:
        write(path, value, exclusive=True)


def history(run, execution):
    root = _root(run, execution) / "events"
    paths = sorted(root.glob("*.json"))
    require(len(paths) <= 1000, "recovery history exceeds its bound")
    result, previous = [], None
    for number, path in enumerate(paths, 1):
        value = read(path)
        require(path.name == f"{number:06d}.json"
                and value.get("schema") == SCHEMA and value.get("execution_id") == execution
                and value.get("sequence") == number and value.get("previous") == previous
                and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"})
                and value.get("state") in {"diagnosing", "recovering", "deferred", "resolved"},
                "recovery history is incomplete or changed")
        if not result:
            require(value.get("action") == "resume" and value["state"] == "diagnosing",
                    "recovery must begin with diagnosis admission")
        else:
            require(value["action"] == "resume" or value.get("anchor_sha256") == result[-1]["anchor_sha256"],
                    "recovery anchor changed")
            transition = (result[-1]["state"], value["action"], value["state"])
            require(transition in {
                ("diagnosing", "observe", "diagnosing"),
                ("diagnosing", "admit", "recovering"),
                ("diagnosing", "revalidate", "recovering"),
                ("diagnosing", "defer", "deferred"),
                ("recovering", "defer", "deferred"),
                ("recovering", "resolve", "resolved"),
                ("deferred", "resume", "diagnosing"),
            }, "illegal recovery transition")
        result.append(value)
        previous = value["sha256"]
    return result


def current(run, execution):
    rows = history(run, execution)
    return rows[-1] if rows else None


def frozen(run, execution):
    """Historical file existence cannot permanently forbid admitted recovery."""
    from workflow_current_revalidation import activating
    if activating(run, execution):
        return False
    value = current(run, execution)
    if value is not None:
        return value["state"] in FROZEN
    return (run / "unresolved-queue/executions" / (execution + ".json")).exists()


def diagnostic_operation(run, execution):
    """Internal capability scoped to the locked, allowlisted diagnostic router."""
    return _operation.get() == (str(run.absolute()), execution)


@contextmanager
def _diagnostic_scope(run, execution):
    token = _operation.set((str(run.absolute()), execution))
    try:
        yield
    finally:
        _operation.reset(token)


def require_execution_open(run, execution):
    from workflow_current_revalidation import activating
    if activating(run, execution):
        return
    require(not frozen(run, execution), "deferred execution is frozen for diagnosis")
    value = current(run, execution)
    if value is not None:
        require(value["state"] in {"recovering", "resolved"}, "recovery admission is incomplete")
        require(not _pending(run, execution), "finish the exact pending recovery operation")
        _verify_anchor(run, execution, _anchor(run, execution))
        if value["state"] == "resolved":
            _verify_resolution_records(run, value)


def _pending(run, execution):
    done = {row["payload"].get("operation_id") for row in history(run, execution)}
    return [p for p in (_root(run, execution) / "intents").glob("*.json") if p.stem not in done]


def _append(run, execution, action, state, payload, previous=None, anchor=None):
    rows = history(run, execution)
    require((rows[-1]["sha256"] if rows else None) == previous,
            "recovery head changed before publication")
    value = {"schema": SCHEMA, "execution_id": execution, "sequence": len(rows) + 1,
             "previous": previous, "anchor_sha256": anchor, "action": action,
             "state": state, "payload": payload}
    value["sha256"] = digest(value)
    _put(_root(run, execution) / "events" / f"{len(rows) + 1:06d}.json", value)
    return value


def _anchor(run, execution):
    rows = history(run, execution)
    require(bool(rows), "recovery has no diagnosis admission")
    anchor = read(_root(run, execution) / "anchors" / (rows[-1]["anchor_sha256"] + ".json"))
    require(digest(anchor) == rows[-1]["anchor_sha256"], "recovery anchor changed")
    return anchor


def _verify_anchor(run, execution, anchor):
    """Historical inputs remain immutable after current execution resumes."""
    require(read(run / "unresolved-queue/executions" / (execution + ".json")) == anchor["historical_deferral"],
            "historical deferral changed after admission")
    issue = anchor["context"]["issue"]
    require(read(run / "unresolved-queue/issues" / (issue["issue_id"] + ".json")) == issue
            and digest(read(run / "unresolved-queue/controls" / (issue["repair_control_sha256"] + ".json")))
            == issue["repair_control_sha256"], "historical issue or control changed")
    retained = anchor["context"]["deferral"]
    require(digest(read(run / retained["snapshot"])["snapshot"]) == retained["candidate_sha256"],
            "historical candidate snapshot changed")
    from workflow_impact import canonical_digest
    old = anchor["basis"]["old"]
    require(read(run / "bases" / execution / (canonical_digest(old) + ".json")) == old,
            "historical execution basis changed")
    for retained in (anchor["historical_deferral"], anchor["context"]["deferral"]):
        for stopped in retained.get("stopped_writers", {}).get("tasks", {}).values():
            assignment = read(run / stopped["assignment_path"])
            receipt = read(run / stopped["receipt_path"])
            termination = read(run / stopped["termination_path"])
            require(digest(assignment) == stopped["assignment_sha256"]
                    and digest({k: v for k, v in receipt.items() if k != "receipt_sha256"})
                    == receipt.get("receipt_sha256") == stopped["receipt_sha256"]
                    and digest(termination) == stopped["termination_sha256"],
                    "historical stopped-writer evidence changed")


def _evidence(run, references):
    require(isinstance(references, list) and 1 <= len(references) <= 16,
            "bounded diagnostic evidence is required")
    result = {}
    from workflow_state import directory, _regular, _identity
    from workflow_security import contains_sensitive
    for item in references:
        require(isinstance(item, dict) and set(item) == {"path", "sha256"}
                and isinstance(item["path"], str) and len(item["path"]) <= 512
                and not contains_sensitive(item["path"])
                and not any(ord(char) < 32 for char in item["path"]), "invalid recovery evidence reference")
        relative = Path(item["path"])
        require(not relative.is_absolute() and ".." not in relative.parts
                and relative.parts[:1] in {("evidence",), ("context",)},
                "recovery evidence must remain in private evidence or context")
        path = run / relative
        with directory(path.parent) as parent:
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            try:
                before = os.fstat(descriptor)
                _regular(before)
                with os.fdopen(descriptor, "rb", closefd=False) as handle:
                    raw = handle.read(4 * 1024 * 1024 + 1)
                after = os.fstat(descriptor)
                _regular(after)
                require(_identity(before) == _identity(after)
                        == _identity(os.stat(path.name, dir_fd=parent, follow_symlinks=False)),
                        "recovery evidence changed during observation")
            finally:
                os.close(descriptor)
        require(len(raw) <= 4 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == item["sha256"],
                "recovery evidence changed or exceeds its bound")
        require(item["path"] not in result, "duplicate evidence reference")
        result[item["path"]] = item["sha256"]
    return result


def _reviewing_own_deferred_basis(run, execution, retained):
    """Read-only capability for this exact self deferral, never its predecessors."""
    selected = _helper_basis_scope.get()
    return selected is not None and isinstance(retained, dict) and selected == (
        str(run.resolve()), execution, digest(retained))


def _selected_basis(run, execution, coordinator):
    """Verify historical inputs without asserting current execution authority."""
    from workflow_impact import canonical_digest
    from workflow_objectives import validate_run
    import workflow_execution as engine
    from workflow_validation import plan_path
    from workflow_task_acceptance import load_policy
    metadata, objective = validate_run(run)
    require(coordinator == engine._load_coordinator(run, execution), "recovery coordinator changed")
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    require(pointer.get("path") == f"bases/{execution}/{pointer.get('sha256')}.json",
            "selected basis pointer is invalid")
    old = read(run / pointer["path"])
    require(canonical_digest(old) == pointer["sha256"], "selected basis changed")
    require(old["execution_id"] == execution and old["owner"] == metadata["owner"]
            and old["ownership"] == {k: metadata[k] for k in ("owner", "run_id", "project_root", "git_common_dir")}
            and any(row["sha256"] == old["objective_sha256"] for row in objective["revisions"]),
            "historical basis ownership or objective changed")
    plan = Path(old["plan_path"])
    require(plan.is_relative_to(run / "plans") and str(plan) == coordinator["plan_path"],
            "historical plan path changed")
    engine._reject_symlink_components(plan, "historical plan")
    engine._reject_symlink_components(plan.with_suffix(plan.suffix + ".lock"), "historical plan lock")
    require(plan.with_suffix(plan.suffix + ".lock").is_file()
            and hashlib.sha256(plan.read_bytes()).hexdigest() == old["plan_digest"] == coordinator["plan_digest"]
            and canonical_digest(read(plan_path(plan))) == old["validation_plan_sha256"],
            "historical plan or validation changed")
    tasks = engine.parse_locked_plan(plan.read_text())
    policy = load_policy(run, plan, [task.task_id for task in tasks])
    require(policy == old["task_acceptance_policy"], "historical acceptance policy changed")
    if "factory_epoch" in old:
        from workflow_factory import binding
        require(binding(run, execution, current=False) == old["factory_epoch"] == coordinator.get("factory_epoch"),
                "historical epoch binding changed")
    else:
        require(not (run / "factory/bindings" / (execution + ".json")).exists(),
                "historical epoch binding appeared")
    return old


def _diagnostic_basis(run, execution, coordinator):
    from workflow_continuation import verify_deferred
    from workflow_impact import _identity_files
    from workflow_support_revision import _helper_delta
    verify_deferred(run, execution)
    old = _selected_basis(run, execution, coordinator)
    new = {**old, "identities": _identity_files(Path(coordinator["selected_project_root"]),
            owner=old["owner"], task_policy=old["task_acceptance_policy"])}
    return old, new, _helper_delta(old, new, unresolved=True)


def _helper_basis(run, execution, coordinator):
    """Current planning and dependency checks precede counted repair admission."""
    from workflow_support_revision import _basis
    from workflow_continuation import verify_deferred
    retained = verify_deferred(run, execution)
    old = _selected_basis(run, execution, coordinator)
    token = _helper_basis_scope.set((str(run.resolve()), execution, digest(retained)))
    try:
        new = _basis(run, execution, coordinator, old)
    finally:
        _helper_basis_scope.reset(token)
    require({k: v for k, v in old.items() if k != "identities"}
            == {k: v for k, v in new.items() if k != "identities"},
            "recovery cannot change objective, specification, plan or acceptance")
    from workflow_support_revision import _helper_delta
    return old, new, _helper_delta(old, new, unresolved=True)


def _reviewed_basis(run, execution, coordinator, review):
    old, new, changed = _diagnostic_basis(run, execution, coordinator)
    require(isinstance(review, dict) and set(review) == {"files", "code_review", "security_review", "checks"}
            and review["files"] == changed and review["code_review"] == review["security_review"] == "passed"
            and isinstance(review["checks"], list) and bool(review["checks"])
            and all(isinstance(row, dict) and row.get("outcome") == "passed"
                    and isinstance(row.get("command"), str) and row["command"] for row in review["checks"]),
            "recovery needs an exact passing helper review")
    return {"old": old, "current": new, "review": review}


def context(run, execution, session):
    """Observe exact admission inputs; the returned digest survives CLI filtering."""
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_continuation import verify_deferred, pending_issues
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    with lock(run.parent):
        owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        require(not owner.get("fence") and owner.get("status") not in {"done", "cancelled"},
                "recovery needs the live unfenced coordinator")
        selected = current(run, execution)
        require(selected is None or selected["state"] in {"deferred", "diagnosing"}, "recovery is no longer frozen")
        require(not _pending(run, execution), "finish the exact pending recovery operation")
        retained = (verify_frozen(run, execution) if selected and selected["state"] == "diagnosing"
                    else verify_deferred(run, execution))
        _writers_quiescent(run)
        require_released(run)
        require_quiescent(run)
        rows = [row for row in pending_issues(run) if row["execution_id"] == execution]
        require(len(rows) == 1, "diagnose one retained issue at a time")
        control = _owner()._load_control(run, execution)
        require(control["active_blocker"]["total_attempts"] < rows[0]["attempt_limit"]
                and control["active_blocker"]["stop_trigger"] is None,
                "recovery cannot renew an exhausted allowance")
        from workflow_execution import _load_coordinator
        from workflow_impact import canonical_digest
        _, helper_basis, helper_files = _diagnostic_basis(run, execution, _load_coordinator(run, execution))
        value = {"execution_id": execution, "issue": rows[0], "deferral": retained,
                 "control": control, "coordinator_session_sha256": owner["coordinator_session_sha256"],
                 "helper_basis_sha256": canonical_digest(helper_basis), "helper_files": helper_files}
        value["previous"] = selected["sha256"] if selected else None
        return {"context": value, "context_sha256": digest(value)}


def resume(run, session, candidate):
    """Admit diagnosis only. No status, assignment, basis or capacity is rewritten."""
    from workflow_security import contains_sensitive
    import workflow_execution as engine
    require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "context_sha256", "review", "question", "hypothesis", "evidence"},
        "invalid diagnosis-admission candidate")
    execution = candidate["execution_id"]
    from workflow_objectives import authorize_coordinator
    with lock(run.parent):
        owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        existing = current(run, execution)
        for prior in history(run, execution):
            if prior["action"] == "resume" and prior["payload"].get("candidate") == candidate:
                require(_anchor(run, execution)["context"]["coordinator_session_sha256"]
                        == owner["coordinator_session_sha256"], "diagnosis admission replay changed")
                return prior
        require(existing is None or existing["state"] == "deferred", "diagnosis already has an admission")
        observed = context(run, execution, session)
        require(candidate["context_sha256"] == observed["context_sha256"], "diagnosis context changed")
        require(all(isinstance(candidate[key], str) and 0 < len(candidate[key]) <= 2048
                    and not contains_sensitive(candidate[key]) for key in ("question", "hypothesis")),
                "diagnosis needs bounded safe question and hypothesis")
        evidence = _evidence(run, candidate["evidence"])
        coordinator = engine._load_coordinator(run, execution)
        basis = _reviewed_basis(run, execution, coordinator, candidate["review"])
        anchor = {**observed, "basis": basis, "evidence": evidence,
                  "historical_deferral": read(run / "unresolved-queue/executions" / (execution + ".json"))}
        fingerprint = digest(anchor)
        _put(_root(run, execution) / "anchors" / (fingerprint + ".json"), anchor)
        return _append(run, execution, "resume", "diagnosing", {"candidate": candidate},
                       previous=existing["sha256"] if existing else None, anchor=fingerprint)


def verify_frozen(run, execution, *, capacity=True, control=True):
    """Current diagnosis keeps the original candidate and stopped writers frozen."""
    import workflow_execution as engine
    from workflow_continuation import _execution_candidate
    from workflow_deferred_writers import snapshot, require_reconciled_capacity
    value = current(run, execution)
    require(value is not None and value["state"] in FROZEN, "execution is not frozen for diagnosis")
    require(diagnostic_operation(run, execution) or not _pending(run, execution),
            "finish the exact pending recovery operation")
    anchor = _anchor(run, execution)
    _verify_anchor(run, execution, anchor)
    retained = value["payload"].get("deferral", anchor["context"]["deferral"])
    original = read(run / "unresolved-queue/executions" / (execution + ".json"))
    require(original == anchor["historical_deferral"], "historical deferral changed")
    expected_control = value["payload"].get("control", anchor["context"]["control"])
    if control:
        require(_owner()._load_control(run, execution) == expected_control,
                "diagnostic control differs from its last owner checkpoint")
    saved = read(run / retained["snapshot"])["snapshot"]
    require(digest(saved) == retained["candidate_sha256"], "historical candidate snapshot changed")
    prior = retained["coordinator"]
    coordinator = engine._load_coordinator(run, execution)
    require(_selected_basis(run, execution, coordinator) == anchor["basis"]["old"],
            "diagnosis selected a different historical basis")
    allowed = {"status", "updated_at", "deferred_sha256"}
    require({k: v for k, v in prior.items() if k not in allowed}
            == {k: v for k, v in coordinator.items() if k not in allowed}
            and coordinator.get("status") == "deferred"
            and coordinator.get("deferred_sha256") == digest(retained)
            and digest(_execution_candidate(run, execution, coordinator)) == retained["candidate_sha256"],
            "diagnostic candidate or coordinator changed")
    stopped = snapshot(run, execution)
    require(stopped == retained.get("stopped_writers", {**stopped, "tasks": {}}),
            "diagnostic stopped-writer proof changed")
    if capacity:
        require_reconciled_capacity(run, execution, stopped)
    return retained


def historical_worker_event(run, event):
    """Prove the exact original blocked event while diagnosis holds its candidate.

    This is never permission for an ordinary worker operation or a new event.
    """
    execution = event["execution_id"]
    if not diagnostic_operation(run, execution):
        return False
    retained = verify_frozen(run, execution, control=False)
    anchor = _anchor(run, execution)
    control = anchor["context"]["control"]
    require(event == _owner()._load_event(run, execution, control["current_event_id"]),
            "diagnosis changed the original failure event")
    tasks = retained.get("stopped_writers", {}).get("tasks", {})
    receipt = event["evidence_digests"].get("worker_result", "").removeprefix("sha256:")
    require(sum(row["receipt_sha256"] == receipt for row in tasks.values()) == 1,
            "diagnosis does not bind one retained blocked worker result")
    from workflow_impact import canonical_digest
    require(event["fingerprints"].get("basis") == "sha256:" + canonical_digest(anchor["basis"]["old"]),
            "diagnosis changed the original execution basis")
    from workflow_phase import current as phase_current
    phase = phase_current(run, execution)
    expected = _owner()._validate_digests(_owner()._current_fingerprints(run, execution), "current fingerprints")
    require(expected == event["fingerprints"] and phase["current_execution"] == execution,
            "diagnostic phase no longer binds the historical failure")
    return True


def _authorized(run, session):
    from workflow_objectives import authorize_coordinator
    owner, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
    require(not owner.get("fence") and owner.get("status") not in {"done", "cancelled"},
            "recovery needs the live unfenced coordinator")
    return owner


def _invoke(run, execution, action, arguments):
    owner = _owner()
    if action == "experiment":
        require(set(arguments) <= {"question", "hypothesis", "evidence_reference", "information_gain",
                                  "model_rebuilt", "active_seconds_delta", "active_intervals"},
                "unknown experiment parameter")
        return owner._record_experiment_unlocked(run, execution, **arguments)
    if action == "diagnosis":
        require(arguments.get("execution_id") == execution, "diagnosis execution changed")
        return owner._record_diagnosis_unlocked(run, arguments)
    if action == "classify":
        require(set(arguments) == {"event_id", "diagnosis_id"}, "invalid classification parameters")
        return owner._classify_failure_unlocked(run, execution, **arguments)
    require(action == "admit" and set(arguments) == {
        "classification_id", "remedy_scale", "hypothesis", "evidence_reference"},
        "unsupported diagnostic operation")
    classification = owner._load_classification(run, execution, arguments["classification_id"])
    require(classification.get("confidence") in {"proven", "high_confidence"}
            and classification.get("diagnosis_id") and classification.get("status") == "routed",
            "recovery requires a causal diagnosis and supported repair route")
    return owner._begin_remediation_unlocked(run, execution, **arguments)


def _restore(run, execution, intent):
    """Complete the exact admission intent; never rewrite retained task history."""
    import workflow_execution as engine
    from workflow_projects import reserve_resources
    from workflow_deferred_writers import _shared
    original = intent["coordinator"]
    current_coordinator = engine._load_coordinator(run, execution)
    expected = dict(original)
    expected.pop("deferred_sha256", None)
    from workflow_continuation import _execution_candidate
    from workflow_deferred_writers import snapshot
    require(digest(_execution_candidate(run, execution, current_coordinator)) == intent["candidate_sha256"],
            "admission candidate changed")
    stopped = snapshot(run, execution)
    require(stopped == intent["stopped_writers"] or not stopped["tasks"] and not intent["stopped_writers"]["tasks"],
            "admission stopped-writer proof changed")
    if current_coordinator.get("status") == "deferred":
        engine._save_coordinator(run, execution, expected)
    else:
        require({k: v for k, v in current_coordinator.items() if k != "updated_at"}
                == {k: v for k, v in expected.items() if k != "updated_at"},
                "interrupted admission changed its coordinator")
    if _shared(run) is not None:
        targets = [execution + "/" + key for key in intent["stopped_writers"]["tasks"]]
        if targets:
            # Reserve stopped allocations truthfully; no native worker is claimed here.
            require(set(reserve_resources(run, "workers", targets)) == set(targets),
                    "recovery admission is waiting for actual worker capacity")


def _verify_admission_checkpoint(run, execution, basis):
    """An interrupted admission cannot carry its authority into a new epoch."""
    from workflow_objectives import validate_run
    from workflow_impact import _identity_files, load_current, owner_read_file
    import workflow_execution as engine
    _, objective = validate_run(run)
    coordinator = engine._load_coordinator(run, execution)
    require(objective["revisions"][-1]["sha256"] == basis["objective_sha256"]
            and coordinator["plan_digest"] == basis["plan_digest"],
            "interrupted admission needs its exact current objective and plan")
    if "factory_epoch" in basis:
        from workflow_factory import binding
        require(binding(run, execution) == basis["factory_epoch"], "admission epoch changed")
    anchor = _anchor(run, execution)
    _verify_anchor(run, execution, anchor)
    prior = anchor["context"]["deferral"]["coordinator"]
    allowed = {"status", "updated_at", "deferred_sha256"}
    require({k: v for k, v in coordinator.items() if k not in allowed}
            == {k: v for k, v in prior.items() if k not in allowed}
            and coordinator["status"] in {"deferred", prior["status"]},
            "admission coordinator ownership changed")
    require(_selected_basis(run, execution, coordinator) == anchor["basis"]["old"],
            "admission historical inputs changed")
    project = Path(coordinator["selected_project_root"])
    # The ordinary current basis was verified before intent publication. During
    # exact replay, the deferred checkout reader requires a finished journal;
    # verify its bound current impact and canonical bytes without recursing into
    # that completion guard. This does not select another checkout or basis.
    receipt, fingerprint = load_current(run, required=True)
    require(fingerprint == basis["impact_sha256"], "admission impact changed")
    for kind in ("requirements", "design"):
        path = project / "docs" / f"{kind}.md"
        expected = receipt.get(f"{kind}_sha256")
        if expected == "absent" and not path.exists() and not path.is_symlink():
            continue
        raw, _ = owner_read_file(path, f"{kind} specification")
        require(hashlib.sha256(raw).hexdigest() == expected, "admission canonical specifications changed")
    require(_identity_files(project, owner=basis["owner"], task_policy=basis["task_acceptance_policy"])
            == basis["identities"], "admission reviewed helper identities changed")


def operate(run, session, candidate):
    """Serialize diagnostic producers and counted admission with replayable intent."""
    require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "action", "arguments", "evidence"},
        "invalid recovery operation candidate")
    execution, action = candidate["execution_id"], candidate["action"]
    require(action in {"experiment", "diagnosis", "classify", "admit"}
            and isinstance(candidate["arguments"], dict), "unsupported recovery operation")
    import workflow_execution as engine
    owner = _owner()
    with lock(run.parent), try_lock(engine.execution_dir(run, execution)):
        _authorized(run, session)
        identity = digest(candidate)
        for row in history(run, execution):
            if row["payload"].get("operation_id") == identity:
                return row
        head = current(run, execution)
        require(head is not None and head["state"] == "diagnosing"
                and head["sha256"] == candidate["expected_head"], "diagnostic recovery head changed")
        intent_path = _root(run, execution) / "intents" / (identity + ".json")
        pending = _pending(run, execution)
        require(not pending or pending == [intent_path], "finish the exact interrupted diagnostic operation")
        if not pending:
            retained = verify_frozen(run, execution)
            # The ordinary stopped-task recovery owner admits one remaining
            # task. Reject a broader allocation before spending an attempt.
            require(action != "admit" or len(retained.get("stopped_writers", {}).get("tasks", {})) <= 1,
                    "counted recovery requires one remaining stopped task or an integrated wave")
            evidence = _evidence(run, candidate["evidence"])
            intent = {"candidate": candidate, "evidence": evidence,
                      "control": owner._load_control(run, execution),
                      "coordinator": retained["coordinator"],
                      "candidate_sha256": retained["candidate_sha256"],
                      "stopped_writers": retained.get("stopped_writers", {"tasks": {}})}
            if action == "admit":
                old, basis, _ = _helper_basis(run, execution, engine._load_coordinator(run, execution))
                reviewed = _anchor(run, execution)["basis"]
                require(old == reviewed["old"] and basis == reviewed["current"],
                        "repair admission differs from its reviewed diagnostic projection")
                intent["execution_basis"] = basis
                _verify_admission_checkpoint(run, execution, basis)
            _put(intent_path, intent)
        else:
            intent = read(intent_path)
            require(intent["candidate"] == candidate, "interrupted operation changed")
            _evidence(run, candidate["evidence"])
            if action == "admit":
                require(isinstance(intent.get("execution_basis"), dict), "admission has no verified execution basis")
                _verify_admission_checkpoint(run, execution, intent["execution_basis"])
        result_path = _root(run, execution) / "results" / (identity + ".json")
        with _diagnostic_scope(run, execution), owner._transition_lock(run, execution):
            if result_path.exists():
                outcome = read(result_path)
                require(owner._load_control(run, execution) == outcome["control"],
                        "interrupted diagnostic control changed")
            else:
                try:
                    result = _invoke(run, execution, action, candidate["arguments"])
                    outcome = {"result": result, "error": None,
                               "control": owner._load_control(run, execution)}
                except (owner.RepairControlError, WorkflowError) as error:
                    outcome = {"result": None, "error": {"code": error.code, "message": str(error)},
                               "control": owner._load_control(run, execution)}
                _put(result_path, outcome)
        admitted = action == "admit" and outcome["error"] is None
        if admitted:
            _restore(run, execution, intent)
        return _append(run, execution, "admit" if admitted else "observe",
                       "recovering" if admitted else "diagnosing",
                       {"operation_id": identity, **outcome}, previous=head["sha256"],
                       anchor=head["anchor_sha256"])


def _verify_pending_deferral(run, execution, operation_id):
    """Verify prospective retention for one pending operation, not execution authority.

    The capacity owner holds the run and execution locks. Ordinary deferred
    readers must keep rejecting this interval until its history event exists.
    """
    require(isinstance(operation_id, str) and HASH.fullmatch(operation_id),
            "invalid pending deferral identity")
    path = _root(run, execution) / "intents" / (operation_id + ".json")
    require(_pending(run, execution) == [path], "pending deferral must be the exact sole operation")
    intent = read(path)
    require(isinstance(intent, dict) and set(intent) == {
        "candidate", "evidence", "control", "deferral", "snapshot", "stopped_writers", "before_coordinator"},
        "invalid pending deferral intent")
    require(all(isinstance(intent[key], dict) for key in (
        "control", "deferral", "snapshot", "stopped_writers", "before_coordinator")),
        "invalid pending deferral records")
    candidate = intent["candidate"]
    require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "reason", "evidence"}
        and digest(candidate) == operation_id and candidate["execution_id"] == execution
        and candidate["reason"] in {"missing_evidence", "failed_repair", "budget_exhausted"},
        "pending deferral candidate changed")
    head = current(run, execution)
    require(head is not None and head["state"] in {"diagnosing", "recovering"}
            and head["sha256"] == candidate["expected_head"], "pending deferral head changed")
    anchor = _anchor(run, execution)
    _verify_anchor(run, execution, anchor)
    require(_evidence(run, candidate["evidence"]) == intent["evidence"], "deferral evidence changed")
    control = _owner()._load_control(run, execution)
    require(control == intent["control"]
            and not any(row.get("status") == "dispatched" for row in control["active_blocker"]["attempts"]),
            "pending deferral control changed or repair is unfinished")
    if head["state"] == "diagnosing":
        prior = head["payload"].get("deferral", anchor["context"]["deferral"])
        runnable = prior["coordinator"]
        before = {**runnable, "status": "deferred", "deferred_sha256": digest(prior)}
        require({k: v for k, v in intent["before_coordinator"].items() if k != "updated_at"}
                == {k: v for k, v in before.items() if k != "updated_at"}
                and control == head["payload"].get("control", anchor["context"]["control"]),
                "pending diagnostic deferral changed its prior checkpoint")
    else:
        runnable = intent["before_coordinator"]
    import workflow_execution as engine
    from workflow_continuation import _execution_candidate, feature_ids
    from workflow_deferred_writers import snapshot
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    from workflow_revision_retirement import _identity
    require_released(run)
    require_quiescent(run)
    coordinator = engine._load_coordinator(run, execution)
    observed = _execution_candidate(run, execution, coordinator)
    saved = _root(run, execution) / "candidates" / (operation_id + ".json")
    require(read(saved) == {"snapshot": intent["snapshot"]} and observed == intent["snapshot"],
            "pending deferral candidate snapshot changed")
    integration = Path(coordinator["integration_worktree"])
    require(integration.resolve() == (run / "worktrees" / execution / "integration").resolve(),
            "pending deferral integration path changed")
    _identity(Path(coordinator["git_root"]), integration, coordinator["integration_branch"],
              observed["integration"]["head"])
    stopped = snapshot(run, execution)
    require(stopped == intent["stopped_writers"], "pending deferral stopped-writer proof changed")
    retained = {"schema": "workflow/deferred-execution-v1", "execution_id": execution,
                "feature_ids": feature_ids(run, execution),
                "issues": anchor["historical_deferral"]["issues"],
                "control_sha256": digest(control), "coordinator": runnable,
                "candidate_sha256": digest(observed), "snapshot": str(saved.relative_to(run))}
    if stopped["tasks"]:
        retained["stopped_writers"] = stopped
    require(intent["deferral"] == retained, "pending deferral projection changed")
    expected = {**runnable, "status": "deferred", "deferred_sha256": digest(retained)}
    require({k: v for k, v in coordinator.items() if k != "updated_at"}
            == {k: v for k, v in expected.items() if k != "updated_at"},
            "pending deferral coordinator changed")
    return retained


def defer(run, session, candidate):
    """Freeze a new episode without replacing the original deferral or allowance."""
    require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "reason", "evidence"}, "invalid recovery deferral")
    from workflow_continuation import _execution_candidate, feature_ids
    from workflow_deferred_writers import preflight, _shared, require_reconciled_capacity
    from workflow_deferred_writers import snapshot as stopped_snapshot
    from workflow_projects import release_resources, complete_wave, retain_deferred_integration
    import workflow_execution as engine
    execution = candidate["execution_id"]
    with lock(run.parent), try_lock(engine.execution_dir(run, execution)):
        owner = _authorized(run, session)
        identity = digest(candidate)
        for row in history(run, execution):
            if row["payload"].get("operation_id") == identity:
                return row
        head = current(run, execution)
        require(head and head["sha256"] == candidate["expected_head"]
                and head["state"] in {"diagnosing", "recovering"}, "deferral recovery head changed")
        require(candidate["reason"] in {"missing_evidence", "failed_repair", "budget_exhausted"},
                "invalid recovery deferral reason")
        path = _root(run, execution) / "intents" / (identity + ".json")
        pending = _pending(run, execution)
        require(not pending or pending == [path], "finish the exact pending recovery operation")
        if path.exists():
            intent = read(path)
            require(intent["candidate"] == candidate, "deferral intent changed")
            require(_evidence(run, candidate["evidence"]) == intent["evidence"], "deferral evidence changed")
        else:
            evidence = _evidence(run, candidate["evidence"])
            control = _owner()._load_control(run, execution)
            require(not any(a.get("status") == "dispatched" for a in control["active_blocker"]["attempts"]),
                    "record the current repair outcome before deferring")
            if head["state"] == "diagnosing":
                retained = verify_frozen(run, execution)
                proof = stopped_snapshot(run, execution)
                runnable = retained["coordinator"]
            else:
                proof = preflight(run, execution, owner["coordinator_session_sha256"])
                runnable = engine._load_coordinator(run, execution)
            coordinator = engine._load_coordinator(run, execution)
            snapshot = _execution_candidate(run, execution, coordinator)
            saved = _root(run, execution) / "candidates" / (identity + ".json")
            retained = {"schema": "workflow/deferred-execution-v1", "execution_id": execution,
                        "feature_ids": feature_ids(run, execution),
                        "issues": _anchor(run, execution)["historical_deferral"]["issues"],
                        "control_sha256": digest(control), "coordinator": runnable,
                        "candidate_sha256": digest(snapshot), "snapshot": str(saved.relative_to(run))}
            if proof["tasks"]:
                retained["stopped_writers"] = proof
            intent = {"candidate": candidate, "evidence": evidence, "control": control,
                      "deferral": retained, "snapshot": snapshot, "stopped_writers": proof,
                      "before_coordinator": coordinator}
            _put(path, intent)
        retained = intent["deferral"]
        require(_owner()._load_control(run, execution) == intent["control"], "deferral control changed")
        _put(run / retained["snapshot"], {"snapshot": intent["snapshot"]})
        coordinator = engine._load_coordinator(run, execution)
        require(digest(_execution_candidate(run, execution, coordinator)) == retained["candidate_sha256"],
                "deferral candidate changed")
        expected = {**retained["coordinator"], "status": "deferred", "deferred_sha256": digest(retained)}
        if coordinator.get("deferred_sha256") != digest(retained):
            require(coordinator == intent["before_coordinator"], "deferral coordinator changed")
            engine._save_coordinator(run, execution, expected)
        else:
            require({k: v for k, v in coordinator.items() if k != "updated_at"}
                    == {k: v for k, v in expected.items() if k != "updated_at"},
                    "interrupted deferral coordinator changed")
        if _shared(run) is not None:
            release_resources(run, "workers", [execution + "/" + key for key in intent["stopped_writers"]["tasks"]])
            for wave in coordinator["wave_ids"]:
                complete_wave(run, execution, wave)
            retain_deferred_integration(run, execution, recovery_operation=identity)
            require_reconciled_capacity(run, execution, intent["stopped_writers"])
        return _append(run, execution, "defer", "deferred",
                       {"operation_id": identity, "deferral": retained, "control": intent["control"]},
                       previous=head["sha256"], anchor=head["anchor_sha256"])


def _oracle(run, execution, value, admission):
    """Require an admitted current task or a producer-verified corrective wave."""
    import workflow_execution as engine
    require(isinstance(value, dict) and value.get("kind") in {"task", "wave"}, "invalid recovery oracle")
    coordinator = engine._load_coordinator(run, execution)
    if value["kind"] == "task":
        require(set(value) == {"kind", "wave_id", "task_id"}, "invalid task oracle")
        from workflow_support_revision import _admitted_peer
        from workflow_task_acceptance import verify_task
        proof = _admitted_peer(run, execution, value["wave_id"], value["task_id"])
        assignment = read(Path(proof["assignment_path"]))
        result = read(engine.result_path(run, execution, value["wave_id"], value["task_id"]))
        accepted = verify_task(assignment, result["attempt"], result["tree"])
        require(accepted and accepted == result["task_acceptance_receipt_sha256"],
                "recovery has no exact passing task acceptance")
        old_tasks = _anchor(run, execution)["context"]["deferral"].get("stopped_writers", {}).get("tasks", {})
        key = value["wave_id"] + "/" + value["task_id"]
        require(key in old_tasks, "task oracle must repeat the original retained task")
        old_assignment = read(run / old_tasks[key]["assignment_path"])
        require({k: v for k, v in assignment.items() if k not in {"basis_sha256", "assignment_digest"}}
                == {k: v for k, v in old_assignment.items() if k not in {"basis_sha256", "assignment_digest"}},
                "task recovery changed the original acceptance contract")
        old_receipt = read(run / old_tasks[key]["receipt_path"])
        require(result["attempt"] > old_receipt["attempt"], "historical PASS cannot close a new recovery")
        return {"task": proof, "acceptance_sha256": accepted}
    require(set(value) == {"kind", "wave_id"}, "invalid wave oracle")
    wave = read(engine.wave_path(run, execution, value["wave_id"]))
    require(wave.get("combined_failure") and engine._wave_satisfied(run, execution, coordinator, value["wave_id"]),
            "integrated failure lacks its original oracle correction")
    require(wave["combined_failure"]["authority"]["dispatch_id"]
            == admission["payload"]["result"]["attempt"]["dispatch_id"], "wave correction belongs to another dispatch")
    return {"wave_resolution": wave["failure_resolution"]}


def _task_records(run, execution, wave, task):
    """Freeze the exact admitted native result and producer acceptance chain."""
    import workflow_execution as engine
    from workflow_support_revision import _admitted_peer
    from workflow_task_acceptance import _task_key, _root as acceptance_root, verify_task, assignment_policy
    from workflow_worker_results import read_receipt
    proof = _admitted_peer(run, execution, wave, task)
    assignment = read(Path(proof["assignment_path"]))
    result_path = engine.result_path(run, execution, wave, task)
    result = read(result_path)
    accepted = verify_task(assignment, result["attempt"], result["tree"])
    require(accepted and accepted == result["task_acceptance_receipt_sha256"],
            "recovery task acceptance changed")
    received, _ = read_receipt(assignment, proof["state"])
    paths = [Path(proof["assignment_path"]), Path(proof["termination_path"]), result_path, received,
             engine.execution_dir(run, execution) / "admissions" / (task + ".json"),
             run / "bases" / execution / (assignment["basis_sha256"] + ".json")]
    criteria = assignment_policy(assignment)["criteria"]
    if any(row["disposition"] == "check" and row["purpose"] == "implementation" for row in criteria):
        pointer = acceptance_root(run) / "tasks" / (_task_key(assignment, result["attempt"]) + ".json")
        accepted_path = Path(read(pointer)["path"])
        accepted_value = read(accepted_path)
        paths.extend((pointer, accepted_path, accepted_path.with_suffix(".produced.json"),
                      acceptance_root(run) / "operations" / (accepted_value["operation"] + ".json")))
    return {str(path.relative_to(run)): digest(read(path)) for path in paths}


def _wave_records(run, execution, failed_path, corrected_path):
    """Retain transitive producer evidence without a mutable coordinator pin."""
    import workflow_execution as engine
    from workflow_validation import verify_recorded_wave, _root as validation_root
    corrected = read(corrected_path)
    receipt_path, receipt = verify_recorded_wave(
        run, execution, corrected, engine._load_coordinator(run, execution))
    basis_path = run / "bases" / execution / (receipt["target"]["basis_sha256"] + ".json")
    root = validation_root(run, execution)
    paths = [failed_path, corrected_path, receipt_path, basis_path,
             root / "plans" / (read(basis_path)["validation_plan_sha256"] + ".json"),
             root / "produced" / receipt_path.name]
    records = {str(path.relative_to(run)): digest(read(path)) for path in paths}
    for task in corrected["task_ids"]:
        records.update(_task_records(run, execution, corrected["wave_id"], task))
    return records


def resolve(run, session, candidate):
    """Close the issue, never its slice delivery or still-pending gate obligations."""
    require(isinstance(candidate, dict) and set(candidate) == {
        "execution_id", "expected_head", "oracle", "evidence"}, "invalid recovery resolution")
    from workflow_objectives import _writers_quiescent
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    import workflow_execution as engine
    execution = candidate["execution_id"]
    with lock(run.parent), try_lock(engine.execution_dir(run, execution)):
        _authorized(run, session)
        identity = digest(candidate)
        for row in history(run, execution):
            if row["payload"].get("operation_id") == identity:
                _verify_anchor(run, execution, _anchor(run, execution))
                _verify_resolution_records(run, row)
                return row
        require(not _pending(run, execution), "finish the exact pending recovery operation")
        head = current(run, execution)
        require(head and head["state"] == "recovering" and head["sha256"] == candidate["expected_head"],
                "resolution recovery head changed")
        _writers_quiescent(run)
        require_released(run)
        require_quiescent(run)
        evidence = _evidence(run, candidate["evidence"])
        admission = next(row for row in reversed(history(run, execution)) if row["action"] == "admit")
        attempt = admission["payload"]["result"]["attempt"]
        owner = _owner()
        records = owner._issue_attempts(run, execution, attempt["blocker_key"])
        require(any(row["dispatch_id"] == attempt["dispatch_id"] and row["result"] == "succeeded" for row in records),
                "causal repair has no successful ordinary completion")
        completion = read(run / "repairs" / execution / "completions" / (attempt["dispatch_id"] + ".json"))
        proof = _oracle(run, execution, candidate["oracle"], admission)
        refs = {f"repairs/{execution}/completions/{attempt['dispatch_id']}.json": digest(completion)}
        # Freeze only immutable producer records, never a future coordinator
        # projection. They remain verifiable after delivery and cleanup.
        if candidate["oracle"]["kind"] == "task":
            wave, task = candidate["oracle"]["wave_id"], candidate["oracle"]["task_id"]
            refs.update(_task_records(run, execution, wave, task))
        else:
            failed = engine.wave_path(run, execution, candidate["oracle"]["wave_id"])
            corrected = engine.wave_path(run, execution, proof["wave_resolution"]["corrective_wave"])
            refs.update(_wave_records(run, execution, failed, corrected))
        return _append(run, execution, "resolve", "resolved",
                       {"operation_id": identity, "issue_id": _anchor(run, execution)["context"]["issue"]["issue_id"],
                        "evidence": evidence, "completion": completion, "oracle": proof, "records": refs,
                        "control": owner._load_control(run, execution)},
                       previous=head["sha256"], anchor=head["anchor_sha256"])


def issue_is_resolved(run, issue):
    value = current(run, issue["execution_id"])
    if not (value and value["state"] == "resolved" and value["payload"].get("issue_id") == issue["issue_id"]):
        return False
    _verify_anchor(run, issue["execution_id"], _anchor(run, issue["execution_id"]))
    _verify_resolution_records(run, value)
    return True


def _verify_resolution_records(run, value):
    for path, fingerprint in value["payload"]["records"].items():
        relative = Path(path)
        require(not relative.is_absolute() and ".." not in relative.parts
                and digest(read(run / relative)) == fingerprint, "resolved issue evidence changed")


def helper_authority(run, execution, authority, *, admitted=None):
    """Bind helper adoption to the actual cause; never relabel it VALIDATION."""
    rows = history(run, execution)
    if not rows:
        require(admitted is None, "helper receipt lost its recovery history")
        return None
    matches = [row for row in rows if row["action"] == "admit"
               and row["payload"]["result"]["attempt"]["dispatch_id"] == authority["dispatch_id"]]
    if not matches:
        require(admitted is None, "helper receipt lost its counted recovery admission")
        return None
    require(len(matches) == 1, "recovery dispatch has multiple admissions")
    admission = matches[0]
    attempt = admission["payload"]["result"]["attempt"]
    anchor = read(_root(run, execution) / "anchors" / (admission["anchor_sha256"] + ".json"))
    require(digest(anchor) == admission["anchor_sha256"], "helper recovery anchor changed")
    _verify_anchor(run, execution, anchor)
    classification = _owner()._load_classification(run, execution, attempt["classification_id"])
    require(classification["classification"] == authority["classification"]
            and attempt["event_id"] == authority["event_id"]
            and authority["fingerprints"] == _owner()._load_event(run, execution, attempt["event_id"])["fingerprints"],
            "helper recovery changed the causal authority")
    value = {"admission_sha256": admission["sha256"], "anchor_sha256": admission["anchor_sha256"],
             "issue_id": anchor["context"]["issue"]["issue_id"], "dispatch_id": attempt["dispatch_id"]}
    require(admitted is None or admitted == value, "helper recovery provenance changed")
    return value


def checkpoint(run, session, candidate):
    """Publish a small diagnostic checkpoint containing references, never output."""
    require(isinstance(candidate, dict) and set(candidate) == {"execution_id", "stage", "evidence"},
            "diagnostic checkpoint accepts only identity, stage and references")
    require(candidate["stage"] in {"observed", "diagnosed", "verification", "cleanup"},
            "unknown diagnostic checkpoint stage")
    execution = candidate["execution_id"]
    _root(run, execution)
    with lock(run.parent):
        _authorized(run, session)
        references = _evidence(run, candidate["evidence"])
        value = {"schema": "workflow/diagnostic-checkpoint-v1", "execution_id": execution,
                 "stage": candidate["stage"], "evidence": references}
        require(len(json.dumps(value).encode()) <= 8192, "diagnostic checkpoint exceeds 8 KiB")
        identity = digest(value)
        path = run / "evidence/checkpoints" / (identity + ".json")
        _put(path, value)
        return {"path": str(path.relative_to(run)), "sha256": identity}
