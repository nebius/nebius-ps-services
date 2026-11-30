"""One continuation policy and evidence-bound unresolved issue registry.

Records describe unfinished work. They never authorize effects or certify delivery.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re

from workflow_objectives import authorize_coordinator, _writers_quiescent
from workflow_state import WorkflowError, digest, lock, read, write
import workflow_execution as engine
from agent_runtime import REPAIR_ATTEMPTS_PER_ISSUE, REPAIR_POLICY_ID

SCHEMA = "workflow/unresolved-issue-v1"
DEFER_REASONS = frozenset({"REPAIR_BUDGET_EXHAUSTED", "BLOCKED_MISSING_EVIDENCE",
                          "UNRESOLVED", "DESIGN_DECISION_REQUIRED"})
REASSESS_REASONS = frozenset({"TROUBLESHOOT_REQUIRED", "RETRY_EVIDENCE_REQUIRED",
                             "MODEL_REBUILD_REQUIRED", "SEMANTIC_CYCLE"})


def disposition(code):
    """Unknown, authority, ownership and unsafe-effect failures remain fail-closed."""
    if code in DEFER_REASONS:
        return "defer_issue"
    if code in REASSESS_REASONS:
        return "reassess"
    if code in {"CAPACITY_WAIT", "RATE_LIMITED", "TEMPORARILY_UNAVAILABLE"}:
        return "wait_and_reconcile"
    return "stop_affected_operation"


def feature_ids(run_dir, execution):
    if re.fullmatch(r"FEAT-[0-9]{3,}", execution):
        return [execution]
    if not re.fullmatch(r"SLICE-[0-9]{3,}", execution):
        raise WorkflowError("EXECUTION_INVALID", "invalid issue execution identity")
    from workflow_program import accepted
    snapshot = accepted(run_dir)[2]
    inputs = snapshot["inputs"]
    program = read(run_dir / "program" / (inputs["program_sha256"] + ".json"))
    if digest(program) != inputs["program_sha256"]:
        raise WorkflowError("PROGRAM_INVALID", "issue program identity changed")
    row = next((item for item in program["slices"] if item["id"] == execution), None)
    if row is None:
        raise WorkflowError("PROGRAM_INVALID", "issue execution is not admitted")
    return sorted(row["feature_ids"])


def issue_history(run_dir, execution, blocker_key, owner):
    """Derive spent attempts from immutable receipts, across recurrence and slices.

    A shared slice repair conservatively charges each mapped feature once. There
    is no renewable mutable counter or feature-wide limit.
    """
    features = set(feature_ids(run_dir, execution))
    charged = {item: set() for item in features}
    for root in sorted((run_dir / "repairs").glob("*")):
        if not root.is_dir() or not re.fullmatch(r"(?:FEAT|SLICE)-[0-9]{3,}", root.name):
            continue
        shared = features.intersection(feature_ids(run_dir, root.name))
        if not shared:
            continue
        paths = list((root / "dispatches").glob("*.json"))
        if len(paths) > 10000:
            raise WorkflowError("STATE_INVALID", "issue history exceeds its bounded inventory")
        for path in paths:
            record = owner._read_json(path)
            identity = {key: record.get(key) for key in (
                "blocker_key", "ordinal", "classification_id", "remedy_scale",
                "hypothesis", "evidence_reference")}
            if owner._digest(identity) != path.stem or record.get("dispatch_id") != path.stem:
                raise WorkflowError("STATE_TAMPERED", "issue dispatch history changed")
            if record["blocker_key"] == blocker_key:
                for feature in shared:
                    charged[feature].add(root.name + ":" + path.stem)
    return {key: sorted(value) for key, value in charged.items()}


def _root(run_dir):
    return run_dir / "unresolved-queue"


def _candidate(worktree):
    """Fingerprint authored Git state, retaining the checkout itself as evidence.

    Ignored build/runtime caches are not authored candidate evidence. They stay
    in the retained checkout; this operation never deletes or frees that tree.
    """
    from workflow_revision_retirement import _git_bytes, _bytes
    engine._reject_symlink_components(worktree, "deferred checkout")
    flags = _git_bytes(worktree, "ls-files", "-v", "-z").split(b"\0")
    if any(row and (row[:1].islower() or row[:1] == b"S") for row in flags):
        raise WorkflowError("RECOVERY_REQUIRED", "deferred candidates cannot hide tracked files with index flags")
    untracked = _git_bytes(worktree, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
    files = {}
    for raw in filter(None, untracked):
        name = os.fsdecode(raw)
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise WorkflowError("OWNERSHIP_INVALID", "candidate file escapes checkout")
        path = worktree / relative
        engine._reject_symlink_components(path.parent, "candidate parent")
        value = os.fsencode(os.readlink(path)) if path.is_symlink() else _bytes(path)
        files[name] = {"sha256": hashlib.sha256(value).hexdigest(),
                       "mode": path.lstat().st_mode}
    return {"head": engine.head(worktree), "branch": engine.branch(worktree),
            "diff_sha256": hashlib.sha256(_git_bytes(worktree, "diff", "HEAD", "--binary",
                "--full-index", "--no-ext-diff", "--no-textconv", "--no-renames")).hexdigest(),
            "index_sha256": hashlib.sha256(_git_bytes(worktree, "ls-files", "--stage", "-z")).hexdigest(),
            "untracked": files}


def _execution_candidate(run_dir, execution, coordinator):
    from workflow_capacity import _present
    from workflow_revision_retirement import _identity
    repo = Path(coordinator["git_root"])
    registered = engine.worktrees(repo)
    workers = {}
    for path in sorted((run_dir / "execution" / execution / "assignments").glob("*/*.json")):
        original = read(path)
        path = engine.assignment_path(run_dir, execution, original["wave_id"], original["task_id"])
        assignment = read(path)
        engine._validate_assignment_record(assignment)
        tree = Path(assignment["worktree"])
        if _present(repo, tree, assignment["branch"], registered):
            candidate = _candidate(tree)
            _identity(repo, tree, assignment["branch"], candidate["head"])
            workers[str(path.relative_to(run_dir))] = {
                "assignment_sha256": digest(assignment), "candidate": candidate}
    return {"integration": _candidate(Path(coordinator["integration_worktree"])), "workers": workers}


def record_issue(run_dir, execution, control, *, reason="REPAIR_BUDGET_EXHAUSTED"):
    if reason not in DEFER_REASONS:
        raise WorkflowError("POLICY_BLOCK", "this failure cannot be deferred")
    blocker = control["active_blocker"]
    if reason == "REPAIR_BUDGET_EXHAUSTED" and blocker["total_attempts"] < REPAIR_ATTEMPTS_PER_ISSUE:
        raise WorkflowError("POLICY_BLOCK", "issue has not exhausted ten repair attempts")
    features = feature_ids(run_dir, execution)
    identity = digest({"execution_id": execution, "feature_ids": features,
                       "blocker_key": blocker["blocker_key"]})
    record = {"schema": SCHEMA, "issue_id": identity, "policy": REPAIR_POLICY_ID,
              "execution_id": execution, "feature_ids": features,
              "blocker_key": blocker["blocker_key"], "reason": reason,
              "attempts": blocker["total_attempts"], "attempt_limit": REPAIR_ATTEMPTS_PER_ISSUE,
              "event_id": control["current_event_id"],
              "classification_id": control["current_classification_id"],
              "repair_control_sha256": digest(control),
              "next_action": "Review causal evidence and prepare a bounded reimplementation plan; do not reset attempts."}
    evidence = _root(run_dir) / "controls" / (digest(control) + ".json")
    if evidence.exists():
        if read(evidence) != control:
            raise WorkflowError("STATE_TAMPERED", "unresolved control evidence changed")
    else:
        write(evidence, control, exclusive=True)
    record["record_sha256"] = digest(record)
    path = _root(run_dir) / "issues" / (identity + ".json")
    if path.exists():
        if read(path) != record:
            from workflow_unresolved_recovery import current, diagnostic_operation
            recovery = current(run_dir, execution)
            if recovery is None or not (diagnostic_operation(run_dir, execution)
                                        or recovery["state"] == "recovering"):
                raise WorkflowError("STATE_TAMPERED", "unresolved issue changed on replay")
            _old = read(path)
            if any(_old[key] != record[key] for key in (
                    "schema", "issue_id", "policy", "execution_id", "feature_ids", "blocker_key", "attempt_limit")):
                raise WorkflowError("STATE_TAMPERED", "recovery changed the issue allowance")
            observation = _root(run_dir) / "issue-observations" / identity / (digest(record) + ".json")
            if observation.exists():
                if read(observation) != record:
                    raise WorkflowError("STATE_TAMPERED", "issue observation changed")
            else:
                write(observation, record, exclusive=True)
    else:
        write(path, record, exclusive=True)
    report(run_dir)
    return record


def issues(run_dir):
    result = []
    for path in sorted((_root(run_dir) / "issues").glob("*.json")):
        row = read(path)
        identity = digest({key: row.get(key) for key in ("execution_id", "feature_ids", "blocker_key")})
        if row.get("schema") != SCHEMA or row.get("issue_id") != path.stem or identity != path.stem:
            raise WorkflowError("STATE_TAMPERED", "unresolved issue identity changed")
        if row.get("record_sha256") != digest({k: v for k, v in row.items() if k != "record_sha256"}):
            raise WorkflowError("STATE_TAMPERED", "unresolved issue content changed")
        fingerprint = row.get("repair_control_sha256")
        if not isinstance(fingerprint, str) or re.fullmatch(r"[a-f0-9]{64}", fingerprint) is None:
            raise WorkflowError("STATE_TAMPERED", "unresolved control identity invalid")
        control = read(_root(run_dir) / "controls" / (fingerprint + ".json"))
        if (digest(control) != fingerprint or row["policy"] != REPAIR_POLICY_ID
                or row["feature_ids"] != feature_ids(run_dir, row["execution_id"])
                or row["reason"] not in DEFER_REASONS
                or row["attempt_limit"] != REPAIR_ATTEMPTS_PER_ISSUE
                or row["attempts"] != control["active_blocker"]["total_attempts"]
                or row["blocker_key"] != control["active_blocker"]["blocker_key"]
                or row["event_id"] != control["current_event_id"]
                or row["classification_id"] != control["current_classification_id"]):
            raise WorkflowError("STATE_TAMPERED", "unresolved issue evidence changed")
        result.append(row)
    return result


def report(run_dir):
    rows = pending_issues(run_dir)
    lines = ["# Unresolved features", "", "These issues are unfinished; no passing delivery is implied.", ""]
    for row in rows:
        lines += [f"## {row['execution_id']} — {row['blocker_key']}", "",
                  f"- Features: {', '.join(row['feature_ids'])}",
                  f"- Repairs: {row['attempts']}/{row['attempt_limit']}",
                  f"- Failure evidence: repairs/{row['execution_id']}/events/{row['event_id']}.json",
                  f"- Reason: {row['reason']}", f"- Next action: {row['next_action']}", ""]
    from workflow_state import atomic_bytes
    atomic_bytes(_root(run_dir) / "unresolved-features.md", ("\n".join(lines) + "\n").encode())
    return rows


def adopt(run_dir, session):
    """Explicit coordinator cutover, with immutable pre-adoption control copies."""
    from workflow_resources import require_released
    owner = engine._repair_control() if hasattr(engine, "_repair_control") else None
    if owner is None:
        import sys
        scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
        if str(scripts) not in sys.path:
            sys.path.insert(0, str(scripts))
        import repair_control as owner
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        if run.get("fence") or run.get("status") in {"done", "cancelled"}:
            raise WorkflowError("OWNERSHIP_INVALID", "policy adoption needs a live unfenced coordinator")
        _writers_quiescent(run_dir)
        require_released(run_dir)
        changed = []
        for path in sorted((run_dir / "repairs").glob("*/repair-control.json")):
            control = owner._read_json(path)
            if control.get("repair_policy") == REPAIR_POLICY_ID:
                owner._load_control(run_dir, path.parent.name)
                continue
            if (control.get("schema") != owner.REPAIR_CONTROL_SCHEMA
                    or control.get("execution_id") != path.parent.name
                    or control.get("feature_dispatch_limit") != 4
                    or control.get("suspended_repairs")
                    or control.get("status") == "remediating"
                    or any(item.get("status") != "completed" for item in control["active_blocker"]["attempts"])):
                raise WorkflowError("RECOVERY_REQUIRED", "settle in-flight repairs before policy adoption")
            identity = digest(control)
            previous = _root(run_dir) / "policy-adoptions" / (identity + ".json")
            if previous.exists():
                if read(previous) != control:
                    raise WorkflowError("STATE_TAMPERED", "prior repair policy changed")
            else:
                write(previous, control, exclusive=True)
            blocker = control["active_blocker"]
            control.update(repair_policy=REPAIR_POLICY_ID, feature_dispatch_limit=None,
                           previous_policy_sha256=identity)
            blocker.update(attempt_limit=REPAIR_ATTEMPTS_PER_ISSUE,
                           localized_limit=REPAIR_ATTEMPTS_PER_ISSUE,
                           design_limit=REPAIR_ATTEMPTS_PER_ISSUE, time_limit_seconds=None)
            count = max((len(v) for v in issue_history(run_dir, path.parent.name,
                         blocker["blocker_key"], owner).values()), default=0)
            blocker["total_attempts"] = max(blocker["total_attempts"], count)
            if control["status"] in {"exhausted", "blocked_feature_dispatch_limit", "blocked_after_design_remediation"}:
                if count < REPAIR_ATTEMPTS_PER_ISSUE:
                    control["status"] = blocker["status"] = "diagnosis_required"
                    blocker["stop_trigger"] = None
            owner._write_json_atomic(path, control)
            changed.append(path.parent.name)
        return {"status": "POLICY_ADOPTED", "policy": REPAIR_POLICY_ID,
                "attempts_per_issue": REPAIR_ATTEMPTS_PER_ISSUE, "changed": changed}


def defer_execution(run_dir, session, execution):
    """Isolate a quiescent failed candidate; retain its exact owned checkout."""
    from workflow_resources import require_released
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        if run.get("fence"):
            raise WorkflowError("OWNERSHIP_INVALID", "fenced runs cannot schedule independent work")
        pending = [row for row in issues(run_dir) if row["execution_id"] == execution]
        if not pending:
            raise WorkflowError("UNRESOLVED_REQUIRED", "record the exact issue before deferring execution")
        path = _root(run_dir) / "executions" / (execution + ".json")
        if path.exists():
            saved = read(path)
            if saved.get("stopped_writers"):
                from workflow_deferred_writers import preflight
                preflight(run_dir, execution, run["coordinator_session_sha256"],
                          retained=saved["stopped_writers"])
            else:
                _writers_quiescent(run_dir)
                require_released(run_dir)
            if saved.get("coordinator") is not None:
                current = engine._load_coordinator(run_dir, execution)
                if current == saved["coordinator"]:
                    if digest(_execution_candidate(run_dir, execution, current)) != saved["candidate_sha256"]:
                        raise WorkflowError("STATE_TAMPERED", "interrupted deferral candidate changed")
                    engine._save_coordinator(run_dir, execution,
                        dict(current, status="deferred", deferred_sha256=digest(saved)))
            _verify_deferred(run_dir, execution, capacity=False)
            if saved.get("coordinator") is not None and run.get("shared_admission"):
                _retain_capacity(run_dir, execution, saved["coordinator"])
            return verify_deferred(run_dir, execution)
        coordinator_path = engine.coordinator_path(run_dir, execution)
        coordinator = engine._load_coordinator(run_dir, execution) if coordinator_path.exists() else None
        snapshot = None
        stopped = None
        if coordinator:
            if coordinator["status"] in {"done", "promoted", "cleanup", "sealed"}:
                raise WorkflowError("RECOVERY_REQUIRED", "delivered or sealed work needs its existing recovery owner")
            integration = Path(coordinator["integration_worktree"])
            expected = (run_dir / "worktrees" / execution / "integration").resolve()
            if integration.resolve() != expected or engine.branch(integration) != coordinator["integration_branch"]:
                raise WorkflowError("OWNERSHIP_INVALID", "deferred checkout identity changed")
            from workflow_deferred_writers import preflight
            observed = preflight(run_dir, execution, run["coordinator_session_sha256"])
            stopped = observed if observed["tasks"] else None
            snapshot = _execution_candidate(run_dir, execution, coordinator)
        else:
            _writers_quiescent(run_dir)
            require_released(run_dir)
        record = {"schema": "workflow/deferred-execution-v1", "execution_id": execution,
                  "feature_ids": feature_ids(run_dir, execution),
                  "issues": {row["issue_id"]: digest(row) for row in pending},
                  "control_sha256": digest(read(run_dir / "repairs" / execution / "repair-control.json")),
                  "coordinator": coordinator, "candidate_sha256": digest(snapshot),
                  "snapshot": f"unresolved-queue/candidates/{execution}.json"}
        if stopped is not None:
            record["stopped_writers"] = stopped
            from workflow_state import stable
            if len(stable(record)) > 4 * 1024 * 1024:
                raise WorkflowError("STATE_INVALID", "stopped deferral proof exceeds its private record bound")
        candidate = run_dir / record["snapshot"]
        if candidate.exists():
            if read(candidate) != {"snapshot": snapshot}:
                raise WorkflowError("STATE_TAMPERED", "interrupted deferral candidate changed")
        else:
            write(candidate, {"snapshot": snapshot}, exclusive=True)
        write(path, record, exclusive=True)
        if coordinator:
            coordinator = dict(coordinator, status="deferred", deferred_sha256=digest(record))
            engine._save_coordinator(run_dir, execution, coordinator)
        if coordinator and run.get("shared_admission"):
            _retain_capacity(run_dir, execution, coordinator)
        return verify_deferred(run_dir, execution)


def _retain_capacity(run_dir, execution, coordinator):
    from workflow_projects import retain_deferred_integration, complete_wave
    from workflow_capacity import reconcile_retired_wave
    record = _verify_deferred(run_dir, execution, capacity=False)
    if record.get("stopped_writers"):
        from workflow_deferred_writers import release_stopped_slots
        release_stopped_slots(run_dir, execution, record["stopped_writers"])
    for wave in coordinator["wave_ids"]:
        reconcile_retired_wave(run_dir, execution, read(engine.wave_path(run_dir, execution, wave)))
        complete_wave(run_dir, execution, wave)
    retain_deferred_integration(run_dir, execution)


def verify_deferred(run_dir, execution):
    return _verify_deferred(run_dir, execution, capacity=True)


def _verify_deferred(run_dir, execution, *, capacity):
    from workflow_unresolved_recovery import current, verify_frozen
    recovery = current(run_dir, execution)
    if recovery is not None:
        return verify_frozen(run_dir, execution, capacity=capacity)
    row = read(_root(run_dir) / "executions" / (execution + ".json"))
    if (row.get("schema") != "workflow/deferred-execution-v1" or row.get("execution_id") != execution
            or row.get("snapshot") != f"unresolved-queue/candidates/{execution}.json"
            or row.get("feature_ids") != feature_ids(run_dir, execution)):
        raise WorkflowError("STATE_TAMPERED", "deferred execution identity changed")
    known = {item["issue_id"]: digest(item) for item in issues(run_dir) if item["execution_id"] == execution}
    if row["issues"] != known:
        raise WorkflowError("STATE_TAMPERED", "deferred issue evidence changed")
    if row.get("control_sha256") != digest(read(run_dir / "repairs" / execution / "repair-control.json")):
        raise WorkflowError("STATE_TAMPERED", "deferred repair history changed")
    saved = read(run_dir / row["snapshot"])["snapshot"]
    if digest(saved) != row["candidate_sha256"]:
        raise WorkflowError("STATE_TAMPERED", "deferred candidate snapshot changed")
    if row["coordinator"] is None and (
        engine.coordinator_path(run_dir, execution).exists()
        or (run_dir / "worktrees" / execution).exists()
    ):
        raise WorkflowError("STATE_TAMPERED", "unprepared deferred execution acquired resources")
    if row["coordinator"] is not None:
        current = engine._load_coordinator(run_dir, execution)
        prior = row["coordinator"]
        from workflow_revision_retirement import _identity
        _identity(Path(prior["git_root"]), Path(prior["integration_worktree"]),
                  prior["integration_branch"], saved["integration"]["head"])
        allowed = {"status", "updated_at", "deferred_sha256"}
        if ({k: v for k, v in current.items() if k not in allowed}
                != {k: v for k, v in prior.items() if k not in allowed}
                or current.get("status") != "deferred" or current.get("deferred_sha256") != digest(row)
                or digest(_execution_candidate(run_dir, execution, current)) != row["candidate_sha256"]):
            raise WorkflowError("STATE_TAMPERED", "deferred writer or candidate changed")
        from workflow_deferred_writers import snapshot, require_reconciled_capacity
        stopped = row.get("stopped_writers")
        observed = snapshot(run_dir, execution)
        if stopped is not None:
            if observed != stopped or not observed["tasks"]:
                raise WorkflowError("STATE_TAMPERED", "deferred stopped writer proof changed")
            if capacity:
                require_reconciled_capacity(run_dir, execution, stopped)
        elif observed["tasks"]:
            raise WorkflowError("STATE_TAMPERED", "deferred active allocations have no stopped proof")
    return row


def deferred(run_dir):
    from workflow_unresolved_recovery import frozen
    return {path.stem: verify_deferred(run_dir, path.stem)
            for path in sorted((_root(run_dir) / "executions").glob("*.json"))
            if frozen(run_dir, path.stem)}


def blocked_by_deferred(selected, program, deferred_ids):
    by_id = {row["id"]: row for row in program["slices"]}
    seen, pending = set(), list(selected["depends_on"])
    while pending:
        identity = pending.pop()
        if identity in deferred_ids:
            return True
        if identity not in seen:
            seen.add(identity)
            pending.extend(by_id[identity]["depends_on"])
    phases = {row["id"]: row for row in program["phases"]}
    seen, pending = set(), list(phases[selected["phase"]]["depends_on"])
    while pending:
        phase = pending.pop()
        if any(row["phase"] == phase and row["id"] in deferred_ids for row in program["slices"]):
            return True
        if phase not in seen:
            seen.add(phase)
            pending.extend(phases[phase]["depends_on"])
    return False


def review(run_dir, session, candidate):
    """Record one end-pass review, never renewed implementation authority."""
    from workflow_security import contains_sensitive
    with lock(run_dir.parent):
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        _writers_quiescent(run_dir)
        if status(run_dir)["status"] not in {"UNRESOLVED_REVIEW", "INCOMPLETE_UNRESOLVED", "INCOMPLETE_RESOURCE_RETAINED"}:
            raise WorkflowError("REVIEW_NOT_READY", "finish eligible independent work before the final review")
        known = {row["issue_id"]: row for row in issues(run_dir)}
        if (set(candidate) != {"issue_id", "analysis", "reimplementation_plan"}
                or candidate["issue_id"] not in known
                or any(not isinstance(candidate[key], str) or not candidate[key].strip()
                       or len(candidate[key]) > 4096 or contains_sensitive(candidate[key])
                       for key in ("analysis", "reimplementation_plan"))):
            raise WorkflowError("REVIEW_INVALID", "review needs bounded evidence analysis and a reimplementation plan")
        result = {"schema": "workflow/unresolved-review-v1", **candidate,
                  "issue_sha256": digest(known[candidate["issue_id"]]), "budget_renewed": False}
        result["record_sha256"] = digest(result)
        path = _root(run_dir) / "reviews" / (candidate["issue_id"] + ".json")
        if path.exists():
            if read(path) != result:
                raise WorkflowError("STATE_TAMPERED", "completed unresolved review changed")
        else:
            write(path, result, exclusive=True)
        return result


def require_resolved(run_dir):
    if pending_issues(run_dir):
        raise WorkflowError("UNRESOLVED_FEATURES", "required issues remain in unresolved-queue/unresolved-features.md")


def pending_issues(run_dir):
    from workflow_unresolved_recovery import issue_is_resolved
    return [row for row in issues(run_dir) if not issue_is_resolved(run_dir, row)]


def _reviewed(run_dir, pending):
    reviewed = set()
    known = {row["issue_id"]: digest(row) for row in issues(run_dir)}
    for path in (_root(run_dir) / "reviews").glob("*.json"):
        value = read(path)
        if (value.get("schema") != "workflow/unresolved-review-v1"
                or value.get("issue_id") != path.stem or path.stem not in known
                or value.get("issue_sha256") != known[path.stem]
                or value.get("budget_renewed") is not False
                or value.get("record_sha256") != digest({k: v for k, v in value.items() if k != "record_sha256"})
                or any(not isinstance(value.get(key), str) or not value[key].strip()
                       for key in ("analysis", "reimplementation_plan"))):
            raise WorkflowError("STATE_TAMPERED", "unresolved review evidence changed")
        reviewed.add(path.stem)
    return reviewed


def _retained_capacity_blocked(run_dir, execution_id):
    from workflow_capacity import reserve_integration, retained_capacity_blocks_next_wave
    from workflow_program import accepted
    if (run_dir / "execution" / execution_id / "coordinator.json").exists():
        return retained_capacity_blocks_next_wave(run_dir, execution_id)
    try:
        reserve_integration(run_dir, Path(accepted(run_dir)[0]["git_root"]), execution_id)
    except WorkflowError as error:
        if error.code != "RESOURCE_LIMIT":
            raise
        return True
    return False


def status(run_dir):
    from workflow_program import accepted, completion_project, verify_inputs, _delivery
    snapshot = accepted(run_dir)[2]
    pending = pending_issues(run_dir)
    retained = deferred(run_dir)
    from workflow_unresolved_recovery import current
    recovering = [current(run_dir, row["execution_id"]) for row in pending]
    for value in recovering:
        if value and value["state"] in {"diagnosing", "recovering"}:
            return {"status": "RECOVERY_DIAGNOSIS" if value["state"] == "diagnosing" else "RECOVERY_ACTIVE",
                    "execution_id": value["execution_id"], "recovery_sha256": value["sha256"],
                    "issues": pending}
    from workflow_capacity import has_protected_candidates
    retained_capacity = bool(retained) or has_protected_candidates(run_dir)
    for row in pending:
        if row["execution_id"] not in retained:
            return {"status": "DEFER_EXECUTION", "execution_id": row["execution_id"], "issues": pending}
    if snapshot.get("inputs") is None:
        queue = run_dir / "feature-queue.json"
        if queue.exists():
            for feature in read(queue)["features"]:
                identity = feature["id"]
                if identity not in retained:
                    if (run_dir / "delivery" / identity / "completion.json").exists():
                        _delivery(run_dir, identity)
                    else:
                        if retained_capacity and _retained_capacity_blocked(run_dir, identity):
                            return {"status": "INCOMPLETE_RESOURCE_RETAINED", "issues": pending,
                                    "next_execution": identity,
                                    "reason": "Retained recovery resources consume available worktree capacity."}
                        return {"status": "FEATURE_SELECTION_REQUIRED", "next_feature": identity,
                                "issues": pending,
                                "reason": "Use the feature coordinator to review independent readiness; no admitted program graph exists."}
        reviewed = _reviewed(run_dir, pending)
        return {"status": ("INCOMPLETE_UNRESOLVED" if all(row["issue_id"] in reviewed for row in pending)
                           else "UNRESOLVED_REVIEW") if pending else "CONTINUE",
                "issues": pending, "deferred_executions": sorted(retained)}
    program = verify_inputs(run_dir, completion_project(run_dir))["definition"]
    blocked = []
    for row in program["slices"]:
        if (run_dir / "delivery" / row["id"] / "completion.json").exists():
            _delivery(run_dir, row["id"])
            continue
        if row["id"] in retained or blocked_by_deferred(row, program, retained):
            blocked.append(row["id"])
            continue
        if retained_capacity and _retained_capacity_blocked(run_dir, row["id"]):
            return {"status": "INCOMPLETE_RESOURCE_RETAINED", "issues": pending,
                    "next_execution": row["id"], "dependency_blocked": blocked,
                    "reason": "Retained recovery resources consume available worktree capacity."}
        phases = {phase["id"]: phase for phase in program["phases"]}
        for phase_id in phases[row["phase"]]["depends_on"]:
            path = run_dir / "program" / "phase-exits" / (phase_id + ".json")
            if not path.exists():
                return {"status": "PHASE_EXIT_REQUIRED", "phase": phase_id,
                        "next_execution": row["id"], "issues": pending}
        from workflow_program import _slice_basis
        _slice_basis(run_dir, row["id"], verify_inputs(run_dir, completion_project(run_dir)))
        return {"status": "CONTINUE", "next_execution": row["id"],
                "dependency_blocked": blocked, "issues": pending}
    reviewed = _reviewed(run_dir, pending)
    return {"status": ("INCOMPLETE_UNRESOLVED" if all(row["issue_id"] in reviewed for row in pending)
                       else "UNRESOLVED_REVIEW") if pending else "VERIFY_COMPLETION",
            "dependency_blocked": blocked, "issues": pending,
            "report": "unresolved-queue/unresolved-features.md"}
