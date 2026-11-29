"""Bounded, read-only scheduling observations. Suggestions are never authority."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
import sys

import workflow_capacity as capacity
from workflow_state import WorkflowError, digest, read, stable
from workflow_statistics import _read_lock, _shared_read_lock

SCHEMA = "workflow/dispatch-status-v1"
MAX_RECORDS = 16384
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_OUTPUT_BYTES = 4 * 1024 * 1024
EXECUTION = re.compile(r"(?:SLICE|FEAT)-[0-9]{3,}\Z")
WAVE = re.compile(r"WAVE-[0-9]{3,}\Z")
TASK = re.compile(r"TASK-[0-9]{3,}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
PENDING_REVISIONS = {"helper_revision_pending", "baseline_revision_pending"}


def require(condition, message):
    if not condition:
        raise WorkflowError("DISPATCH_STATUS_INVALID", message)


class Snapshot:
    """Track current records, including absence, to detect unlocked publication."""

    def __init__(self):
        self.records = {}
        self.size = 0

    def get(self, path, *, optional=False):
        path = Path(path)
        if path in self.records:
            return self.records[path][1]
        require(len(self.records) < MAX_RECORDS, "dispatch input record bound exceeded")
        value = None if optional and not path.exists() and not path.is_symlink() else read(path)
        size = len(stable(value))
        require(self.size + size <= MAX_INPUT_BYTES, "dispatch input byte bound exceeded")
        self.size += size
        self.records[path] = (None if value is None else digest(value), value)
        return value

    def verify(self):
        for path, (identity, _) in self.records.items():
            value = None if not path.exists() and not path.is_symlink() else read(path)
            if (None if value is None else digest(value)) != identity:
                raise WorkflowError("DISPATCH_STATUS_CHANGED", "current observation changed; observe again")


def _ids(value, pattern):
    require(isinstance(value, list) and len(value) <= 4096
            and all(isinstance(v, str) and pattern.fullmatch(v) for v in value)
            and len(value) == len(set(value)), "current identity inventory is invalid")
    return value


def _hint(execution, action, *, task=None):
    return {"execution_id": execution, "action": action, "task_id": task,
            "eligibility": "requires_owner_recheck"}


def _cycle(result):
    """Project the next foreground step; never infer completion or grant a slot."""
    capacity = result["capacity"]
    blockers = result["blockers"]
    actions = {hint["action"] for hint in result["suggested_actions"]}
    unfilled = max(0, result["policy_worker_limit"] - capacity["run_reserved"])
    reasons = list(blockers)
    native = capacity["native_observation"]
    age = capacity["native_observation_age_seconds"]
    if native is None or native.get("native_slots") is None or age is None or not 0 <= age <= 60:
        reasons.append("native_capacity_refresh_required")
    elif capacity["native_effective_ceiling"] < result["policy_worker_limit"]:
        reasons.append("observed_native_ceiling_below_policy")
    if capacity["shared_reserved"] > capacity["run_reserved"]:
        reasons.append("peer_run_reservations")
    if unfilled:
        for row in result["executions"]:
            if row["coordinator_status"] != "done":
                reasons.extend(row["blockers"])
        for row in result["program_discovery"]["candidates"]:
            reasons.extend(row["blockers"])
    if "run_fenced_or_inactive" in blockers:
        action = "respect-run-boundary"
    elif "reservation_inventory_requires_reconciliation" in blockers:
        action = "reconcile-reservations"
    elif "canonical_input_change_pending" in blockers:
        action = "reconcile-inputs"
    elif actions & {"verify-termination-and-admit", "observe-native-claim"}:
        action = "reconcile-native-results"
    elif actions & {"prepare-wave", "resume-prepare", "refill-wave", "arm-task"}:
        action = "dispatch-ready-work"
    elif "classify-worker-failure" in actions:
        action = "classify-worker-failure"
    elif "continue-repair" in actions:
        action = "continue-repair"
    elif "complete-prerequisite-work" in actions:
        action = "complete-prerequisite-work"
    elif "continue-prerequisite-work" in actions:
        action = "continue-prerequisite-work"
    elif actions & {"integrate-wave", "continue-delivery-gates"}:
        action = "advance-delivery"
    elif "continue-initial-tdd" in actions:
        action = "continue-initial-tdd"
    elif actions & {"review-next-phase-and-conflicts", "review-and-register-program-slice",
                    "review-existing-program-slice", "review-retained-program-slice"}:
        action = "advance-planning"
    elif capacity["run_reserved"]:
        action = "observe-workers"
    elif capacity["available_before_owner_recheck"] == 0:
        action = "wait-for-capacity"
    else:
        action = "reconcile-program"
    return {"next_action": action, "eligibility": "requires_owner_recheck",
            "unfilled_policy_slots": unfilled,
            "underfill_reasons": list(dict.fromkeys(reasons)) if unfilled else [],
            "refresh_native_capacity": "native_capacity_refresh_required" in reasons,
            "reobserve_within_seconds": 30,
            "completion_authority": False}


def _phase(snap, run_dir, execution, run, registration):
    from workflow_phase import _validate_state
    root = run_dir / "phase" / execution
    require(snap.get(root / "registration.json") == registration["registration"]
            and snap.get(root / "registered.json") == {"sha256": registration["sha256"]},
            "phase registration is incomplete")
    value = snap.get(root / "current-state.json")
    _validate_state(run_dir, execution, value, read_record=snap.get)
    require(value["project_id"] == run["project_id"], "phase project is foreign")
    pointer = snap.get(root / "checkpoints/latest.json")
    relative = f"phase/{execution}/checkpoints/{value['checkpoint_id']}.json"
    require(pointer.get("path") == relative and pointer.get("checkpoint_id") == value["checkpoint_id"],
            "phase checkpoint pointer is foreign")
    checkpoint = snap.get(run_dir / relative)
    require(digest(checkpoint) == pointer.get("sha256") and checkpoint.get("state") == value,
            "phase checkpoint changed")
    # Deliberately do not replay phase upgrades or historical repair proofs.
    # These are observed current inputs; every suggested effect rechecks owners.
    return value


def _current_result(snap, run_dir, execution, wave, task, record):
    """Observe one current receipt and its termination record, never native liveness."""
    import workflow_execution as engine
    from workflow_worker_results import read_receipt, receipt_path
    identity = {"run_dir": str(run_dir), "execution_id": execution, "wave_id": wave, "task_id": task}
    path = receipt_path(identity, record["attempt"])
    receipt = snap.get(path, optional=True)
    if receipt is None:
        return None
    root = run_dir / "execution" / execution
    selected = snap.get(root / "current-assignments" / wave / (task + ".json"), optional=True)
    require(record["status"] not in PENDING_REVISIONS or selected is not None,
            "pending assignment revision lacks its selected publication")
    assignment_path = root / "assignments" / wave / (task + ".json")
    if selected is not None:
        from workflow_support_revision import POINTER
        revision_id = selected.get("revision_id")
        require(isinstance(revision_id, str) and SHA.fullmatch(revision_id), "current assignment identity is invalid")
        if selected.get("schema") == "workflow/current-assignment-v2":
            require(set(selected) == {"schema", "owner", "revision_id", "receipt_sha256"}
                    and selected["owner"] == "baseline", "current assignment pointer owner is invalid")
            revision_root = root / "baseline-revisions" / revision_id
            pending_status = "baseline_revision_pending"
        else:
            require(set(selected) == {"schema", "revision_id", "receipt_sha256"} and selected["schema"] == POINTER,
                    "current assignment pointer is invalid")
            revision_root = root / "helper-revisions" / revision_id
            pending_status = "helper_revision_pending"
        revision = snap.get(revision_root / "receipt.json")
        snap.get(revision_root / "published.json")
        require(revision.get("receipt_sha256") == selected["receipt_sha256"],
                "current assignment publication identity changed")
        assignment_path = revision_root / "assignment.json"
        prior_state_field = "selected_prior_state" if pending_status == "baseline_revision_pending" else "prior_state"
        require(record["status"] not in PENDING_REVISIONS
                or record == {**revision[prior_state_field], "status": pending_status},
                "pending assignment revision changed its original attempt")
    assignment = snap.get(assignment_path)
    original = snap.get(root / "assignments" / wave / (task + ".json"))
    require(all(assignment.get(key) == value for key, value in identity.items())
            and assignment.get("schema") == engine.ASSIGNMENT_SCHEMA
            and original.get("assignment_digest") == record.get("assignment_digest")
            and engine.sha256_json({key: value for key, value in assignment.items()
                                    if key != "assignment_digest"}) == assignment.get("assignment_digest"),
            "current result assignment identity changed")
    if selected is not None:
        from workflow_support_revision import prior_assignment
        from workflow_task_claims import _assignment
        # Exact typed owners authenticate at most 64 immutable revisions. This performs
        # no product checks or Git replay, and never grants current authority.
        require(_assignment(run_dir, (execution, wave, task), record) == assignment,
                "current result assignment provenance changed")
        prior = prior_assignment(run_dir, assignment, record)
        if prior != assignment:
            require(snap.get(Path(revision["old_assignment_path"])) == prior,
                    "current result prior assignment changed")
        assignment = prior
    termination = Path(str(receipt.get("termination_path")))
    require(termination.is_absolute() and termination.parent == run_dir / "execution" / execution / "terminations",
            "current result termination path is foreign")
    require(digest(snap.get(termination)) == receipt.get("termination_sha256"),
            "current result termination record changed")
    verified_path, verified = read_receipt(assignment, record)
    require(verified_path == path and verified == receipt, "current result changed during observation")
    return receipt


def _failure_hint(snap, run_dir, execution, task, receipt, repair, integration_commit):
    """Bind an advisory route to the current receipt and observed repair owner."""
    hint = _hint(execution, "classify-worker-failure", task=task)
    hint.update(owner="sdlc-classify-failure", worker_result_receipt_sha256=receipt["receipt_sha256"])
    peer_index = snap.get(run_dir / "repairs" / execution / "helper-peer-coverage"
                          / (receipt["receipt_sha256"] + ".json"), optional=True)
    if peer_index is None and (repair is None or repair["status"] in {"idle", "resolved"}):
        return hint
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import repair_control as owner
    if peer_index is not None:
        coverage_id = peer_index.get("coverage_id")
        require(isinstance(coverage_id, str) and SHA.fullmatch(coverage_id), "peer coverage identity is invalid")
        coverage_root = run_dir / "repairs/helper-peers/coverages"
        snap.get(coverage_root / (coverage_id + ".json"))
        published = snap.get(coverage_root / (coverage_id + ".published.json"))
        try:
            peer = owner._helper_peer_call("authority", run_dir, execution,
                                           receipt["receipt_sha256"], integration_commit)
        except owner.RepairControlError as error:
            raise WorkflowError("DISPATCH_STATUS_INVALID", "current peer coverage is invalid") from error
        require(isinstance(peer, dict) and peer.get("kind") == "helper-peer-coverage"
                and peer.get("coverage_id") == coverage_id
                and isinstance(peer.get("coverage_sha256"), str) and SHA.fullmatch(peer["coverage_sha256"])
                and peer.get("worker_result_receipt_sha256") == receipt["receipt_sha256"]
                and peer.get("integration_commit") == integration_commit
                and peer_index == {"schema": "agentic-sdlc/helper-peer-coverage-index-v1",
                                   "coverage_id": coverage_id, "coverage_sha256": peer["coverage_sha256"],
                                   "execution_id": execution,
                                   "worker_result_receipt_sha256": receipt["receipt_sha256"]}
                and published == {"coverage_sha256": peer["coverage_sha256"]},
                "current peer coverage publication changed")
        sources = peer.get("source_dispatches")
        require(isinstance(sources, list) and 1 <= len(sources) <= 64
                and all(isinstance(item, dict) and isinstance(item.get("execution_id"), str)
                        and EXECUTION.fullmatch(item["execution_id"])
                        and isinstance(item.get("dispatch_id"), str) and SHA.fullmatch(item["dispatch_id"])
                        for item in sources)
                and isinstance(peer.get("peer_event_id"), str) and SHA.fullmatch(peer["peer_event_id"]),
                "current peer coverage source identity is invalid")
        hint.update(action="continue-repair", repair_provenance={
            "kind": peer["kind"], "coverage_id": coverage_id, "coverage_sha256": peer["coverage_sha256"],
            "peer_event_id": peer["peer_event_id"],
            "source_dispatches": [{key: item[key] for key in ("execution_id", "dispatch_id")} for item in sources]})
        return hint
    if repair is None or repair["status"] in {"idle", "resolved"}:
        return hint
    event_id = repair.get("current_event_id")
    require(repair.get("schema") == owner.REPAIR_CONTROL_SCHEMA and repair.get("execution_id") == execution
            and isinstance(event_id, str) and SHA.fullmatch(event_id), "current repair identity is invalid")
    event = snap.get(run_dir / "repairs" / execution / "events" / (event_id + ".json"))
    try:
        rebuilt = owner.build_failure_event(event)
    except owner.RepairControlError as error:
        raise WorkflowError("DISPATCH_STATUS_INVALID", "current repair event is invalid") from error
    require(rebuilt == event and event["event_id"] == event_id and event["execution_id"] == execution
            and repair.get("active_blocker", {}).get("blocker_key") == event["blocker_key"],
            "current repair event identity changed")
    classification_id = repair.get("current_classification_id")
    if classification_id is not None:
        require(isinstance(classification_id, str) and SHA.fullmatch(classification_id),
                "current classification identity is invalid")
        classification = snap.get(run_dir / "repairs" / execution / "classifications" / (classification_id + ".json"))
        require(classification.get("schema") == owner.CLASSIFICATION_SCHEMA
                and classification.get("execution_id") == execution and classification.get("event_id") == event_id
                and classification.get("classification_id") == classification_id
                and owner._digest(owner._identity_payload(classification, "classification_id")) == classification_id,
                "current classification identity changed")
    if event["evidence_digests"].get("worker_result") == "sha256:" + receipt["receipt_sha256"]:
        hint.update(action="continue-repair", repair_event_id=event_id)
    return hint


def _prerequisite_observation(snap, run_dir, execution):
    """Use the owner's bounded projection; observation grants no dispatch authority."""
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    import repair_control
    from repair_prerequisite_work import observe
    try:
        return observe(run_dir, execution, read_record=snap.get)
    except repair_control.RepairControlError as error:
        raise WorkflowError("DISPATCH_STATUS_INVALID", "prerequisite work projection is invalid") from error


def _prerequisite_hint(execution, prerequisite):
    action = "complete-prerequisite-work" if prerequisite["completion_ready"] else "continue-prerequisite-work"
    return {**_hint(execution, action),
            "owner": "sdlc-classify-failure" if prerequisite["completion_ready"] else prerequisite["next_recommended_skill"],
            "prerequisite_work_sha256": prerequisite["receipt_sha256"]}


def _execution(snap, run_dir, execution, run, registration, observed_at, epoch_sha256):
    import workflow_execution as engine
    phase = _phase(snap, run_dir, execution, run, registration)
    row = {"execution_id": execution, "phase": phase["current_phase"],
           "checkpoint_id": phase["checkpoint_id"], "phase_status": phase["status"],
           "phase_sha256": digest(phase), "coordinator_status": "unprepared",
           "wave_id": None, "tasks": [], "ready_count": 0, "reserved_count": 0,
           "workflow_running_count": 0, "awaiting_admission_count": 0,
           "blockers": [], "suggested_actions": []}
    if phase["status"] in {"paused", "blocked", "complete"}:
        row["blockers"].append("phase_" + phase["status"])
    if phase["needs_human"]:
        row["blockers"].append("needs_human")
    repair = snap.get(run_dir / "repairs" / execution / "repair-control.json", optional=True)
    require(repair is None or isinstance(repair.get("status"), str), "repair projection is incomplete")
    row["repair_status_observed"] = repair.get("status") if repair else None
    row["repair_sha256"] = digest(repair) if repair else None
    prerequisite = None
    if repair and repair.get("status") not in {"idle", "resolved"}:
        row["blockers"].append("repair_route_requires_review")
        if repair["status"] == "revalidation_required":
            observed = _prerequisite_observation(snap, run_dir, execution)
            if observed is not None:
                row["prerequisite_work"] = {key: observed[key] for key in (
                    "status", "receipt_sha256", "cursor_id", "next_recommended_skill", "completion_ready")}
                row["prerequisite_work"]["readiness_verified"] = False
                if observed["status"] == "active":
                    prerequisite = observed
                    if (observed["completion_ready"]
                            or observed["next_recommended_skill"] != "sdlc-implement-plan"
                            or phase.get("next_recommended_skill") != "sdlc-implement-plan"):
                        row["suggested_actions"].append(_prerequisite_hint(execution, observed))
    ready = snap.get(run_dir / "steering/readiness" / execution / "current.json", optional=True)
    row["readiness_sha256_observed"] = digest(ready) if ready else None
    row["readiness_verified"] = False
    coordinator = snap.get(engine.coordinator_path(run_dir, execution), optional=True)
    if coordinator is None:
        row["blockers"].append("preparation_or_planning_required")
        row["suggested_actions"].append(_hint(execution, "review-next-phase-and-conflicts"))
        return row, set()
    require(coordinator.get("schema") == engine.COORDINATOR_SCHEMA
            and coordinator.get("owner") == run["owner"]
            and coordinator.get("execution_id") == execution, "execution coordinator identity is invalid")
    row["coordinator_status"] = coordinator["status"]
    row["coordinator_sha256"] = digest(coordinator)
    if coordinator["status"] == "done":
        return row, set()
    if coordinator["status"] == "deferred":
        from workflow_continuation import verify_deferred
        proof = verify_deferred(run_dir, execution)
        row["deferred_sha256"] = digest(proof)
        row["blockers"].append("deferred_unresolved")
        return row, set()
    binding_pointer = snap.get(run_dir / "factory/bindings" / (execution + ".json"))
    binding_id = binding_pointer.get("sha256")
    require(isinstance(binding_id, str) and SHA.fullmatch(binding_id), "epoch binding pointer is invalid")
    binding = snap.get(run_dir / "factory/binding-history" / (binding_id + ".json"))
    require(digest(binding) == binding_id and binding.get("execution_id") == execution,
            "epoch binding identity is invalid")
    row["epoch_sha256_observed"] = binding.get("epoch_sha256")
    if binding.get("epoch_sha256") != epoch_sha256:
        row["blockers"].append("candidate_epoch_requires_reconciliation")
    active = coordinator.get("active_wave")
    waves = _ids(coordinator.get("wave_ids"), WAVE)
    require(active is None or active in waves, "active wave is outside its coordinator")
    if coordinator["status"] in {"integrated", "sealed", "promoted", "cleanup"}:
        require(active is None, "post-implementation coordinator still selects an active wave")
        # Failed waves survive corrective integration as history. Selecting the
        # first retained failure here would hide the actual next delivery gate.
        row["retained_wave_count_observed"] = len(waves)
        if prerequisite is not None:
            hint = _prerequisite_hint(execution, prerequisite)
            if hint not in row["suggested_actions"]:
                row["suggested_actions"].append(hint)
        else:
            row["suggested_actions"].append(_hint(execution, "continue-delivery-gates"))
        return row, set()
    selected = None
    for wave_id in ([active] if active else waves):
        wave = snap.get(engine.wave_path(run_dir, execution, wave_id))
        require(wave.get("schema") == engine.WAVE_SCHEMA and wave.get("execution_id") == execution
                and wave.get("wave_id") == wave_id, "wave identity is invalid")
        if active or wave.get("status") not in {"done", "superseded"}:
            selected = wave
            break
    if selected is None:
        if prerequisite is not None:
            hint = _prerequisite_hint(execution, prerequisite)
            if hint not in row["suggested_actions"]:
                row["suggested_actions"].append(hint)
        else:
            row["suggested_actions"].append(_hint(execution, "continue-delivery-gates"))
        return row, set()
    wave = selected
    wave_id = wave["wave_id"]
    row.update(wave_id=wave_id, wave_status=wave["status"], wave_sha256=digest(wave))
    tasks = _ids(wave.get("task_ids"), TASK)
    if prerequisite is not None:
        scoped_tasks = prerequisite["waves"].get(wave_id)
        if (prerequisite["next_recommended_skill"] == "sdlc-implement-plan"
                and not prerequisite["completion_ready"]
                and phase.get("next_recommended_skill") == "sdlc-implement-plan"
                and tasks == scoped_tasks
                and set(tasks) <= set(prerequisite["task_ids"])):
            row["blockers"].remove("repair_route_requires_review")
        elif scoped_tasks != tasks:
            row["blockers"].append("prerequisite_scope_requires_owner")
    groups = [_ids(wave.get(key), TASK) for key in ("ready_task_ids", "active_task_ids", "admitted_task_ids")]
    require(all(set(group) <= set(tasks) for group in groups)
            and sum(map(len, groups)) == len(tasks)
            and set().union(*map(set, groups)) == set(tasks), "wave task partitions are incomplete or overlap")
    queued, occupied, admitted = groups
    row.update(ready_count=len(queued), reserved_count=len(occupied), admitted_count=len(admitted))
    if coordinator["status"] == "prepared":
        if not row["blockers"]:
            row["suggested_actions"].append(_hint(execution, "continue-initial-tdd"))
        row["blockers"].append("initial_tdd_required")
    reservations = {f"{execution}/{wave_id}/{task}" for task in occupied}
    for task in tasks:
        record = snap.get(engine.task_path(run_dir, execution, wave_id, task))
        require(record.get("schema") == engine.TASK_SCHEMA and record.get("wave_id") == wave_id
                and record.get("task", {}).get("task_id") == task, "task identity is invalid")
        try:
            engine._validate_task_liveness(record)
        except engine.ExecutionError as error:
            raise WorkflowError(error.code, str(error)) from error
        status = record.get("status")
        require(status in {"planned", "assigned", "running", "finished"} | PENDING_REVISIONS, "unknown task state")
        require((task in queued and status == "planned")
                or (task in admitted and status == "finished")
                or (task in occupied and (status in {"assigned", "running", "finished"} | PENDING_REVISIONS
                    or status == "planned" and wave["status"] == "preparing")),
                "task state contradicts its wave partition")
        stamp = record.get("last_heartbeat_at")
        age = None
        if stamp:
            age = max(0, (observed_at - datetime.fromisoformat(stamp.replace("Z", "+00:00"))).total_seconds())
        row["tasks"].append({"task_id": task, "status": status, "attempt": record["attempt"],
                             "assignment_sha256": record.get("assignment_digest"),
                             "worker_session_sha256": record.get("worker_session_hash"),
                             "heartbeat_age_seconds": age, "native_status": "unobserved",
                             "reserved": task in occupied, "admitted": task in admitted})
        if task in occupied:
            if status in {"running"} | PENDING_REVISIONS:
                if status == "running":
                    row["workflow_running_count"] += 1
                receipt = _current_result(snap, run_dir, execution, wave_id, task, record)
                require(status not in PENDING_REVISIONS or receipt is not None
                        and receipt["worker_result"]["status"] == "blocked",
                        "pending assignment revision lacks its blocked receipt")
                if receipt is not None:
                    row["tasks"][-1].update(
                        worker_result={"status": receipt["worker_result"]["status"],
                                       "receipt_sha256": receipt["receipt_sha256"]},
                        termination_evidence={"status": "terminated", "sha256": receipt["termination_sha256"],
                                              "source": "canonical-worker-result-receipt", "live_observation": False})
                    if receipt["worker_result"]["status"] in {"blocked", "replan_required"}:
                        hint = _failure_hint(snap, run_dir, execution, task, receipt, repair,
                                             coordinator["integration_head"])
                        blocker = ("worker_result_requires_repair" if hint["action"] == "continue-repair"
                                   else "worker_result_requires_classification")
                        if blocker not in row["blockers"]:
                            row["blockers"].append(blocker)
                        row["suggested_actions"].append(hint)
            elif status == "finished":
                row["awaiting_admission_count"] += 1
                row["suggested_actions"].append(_hint(execution, "verify-termination-and-admit", task=task))
            elif status == "assigned" and not row["blockers"]:
                action = "observe-native-claim" if record.get("dispatched_at") else "arm-task"
                row["suggested_actions"].append(_hint(execution, action, task=task))
    if not row["blockers"]:
        if wave["status"] in {"planned", "preparing"}:
            action = "resume-prepare" if wave["status"] == "preparing" else "prepare-wave"
            row["suggested_actions"].append(_hint(execution, action))
        elif wave["status"] == "running" and queued:
            row["suggested_actions"].append(_hint(execution, "refill-wave"))
        elif wave["status"] == "running" and len(admitted) == len(tasks):
            row["suggested_actions"].append(_hint(execution, "integrate-wave"))
        elif occupied:
            row["blockers"].append("awaiting_worker_progress_or_intake")
        else:
            row["blockers"].append("wave_barrier_requires_owner")
    elif "repair_route_requires_review" in row["blockers"] and not row["suggested_actions"]:
        # Pending repair verification can outlive its sealed correction. Keep
        # every fence while making the current execution visible to its owner.
        row["suggested_actions"].append({
            **_hint(execution, "review-next-phase-and-conflicts"),
            "wave_id": wave_id, "repair_sha256": row["repair_sha256"]})
    return row, reservations


def _diagnostics(snap, run_dir, phase_index, held):
    """Reconcile current diagnostic charges without treating them as product workers."""
    result = set()
    for identity in sorted(held):
        if not identity.startswith("diagnostic/"):
            continue
        parts = identity.split("/")
        require(len(parts) == 3 and all(SHA.fullmatch(p) for p in parts[1:]),
                "diagnostic reservation identity is invalid")
        _, event, assignment = parts
        matches = []
        for execution in phase_index["executions"]:
            root = run_dir / "repairs" / execution / "helpers" / event
            saved = snap.get(root / "assignments.json", optional=True)
            if saved is None:
                continue
            control = snap.get(run_dir / "repairs" / execution / "repair-control.json")
            require(control.get("current_event_id") == event, "diagnostic event needs reconciliation")
            require(saved.get("receipt_sha256") == digest({k: v for k, v in saved.items() if k != "receipt_sha256"})
                    and snap.get(root / "reservation.json") == {"status": "reserved"}
                    and isinstance(saved.get("assignments"), list) and 2 <= len(saved["assignments"]) <= 3,
                    "diagnostic reservation receipt is invalid")
            expected = set()
            for row in saved["assignments"]:
                key = row.get("assignment_id")
                require(row.get("schema") == "workflow/diagnostic-assignment-v1"
                        and row.get("execution_id") == execution and row.get("event_id") == event
                        and key == digest({k: v for k, v in row.items() if k != "assignment_id"}),
                        "diagnostic assignment identity changed")
                expected.add("diagnostic/" + event + "/" + key)
            require(len(expected) == len(saved["assignments"]) and expected == set(saved.get("reservations", []))
                    and expected <= held, "diagnostic charges are incomplete")
            if identity in expected:
                matches.append(execution)
        require(len(matches) == 1, "diagnostic reservation owner is unknown or ambiguous")
        result.add(identity)
    return result


def _snapshot(run_dir, session):
    import workflow_factory as factory
    from workflow_objectives import TERMINAL, observe_coordinator
    from workflow_phase import index
    from workflow_projects import _capacity
    snap = Snapshot()
    run = observe_coordinator(run_dir, session, owner="agentic-sdlc", read_record=snap.get)
    # Observe publication before selected-assignment ancestry. An interrupted
    # cohort is unavailable, never an apparently runnable partial selection.
    cohort_root = run_dir / "helper-cohorts"
    snap.get(cohort_root / "current.json", optional=True)
    if cohort_root.exists():
        for path in cohort_root.glob("*/intent.json"):
            snap.get(path)
            snap.get(path.parent / "published.json", optional=True)
        from workflow_helper_cohort import require_ready
        require_ready(run_dir)
    baseline_root = run_dir / "baseline-revisions"
    snap.get(baseline_root / "current.json", optional=True)
    if baseline_root.exists():
        for path in baseline_root.glob("*/prepare.json"):
            snap.get(path)
            for name in ("commit.json", "publication.json", "published.json"):
                snap.get(path.parent / name, optional=True)
        from workflow_baseline_revision import require_ready as baseline_ready
        baseline_ready(run_dir)
    limits = snap.get(run_dir / "execution-policy.json")
    capacity._validate_policy(limits)
    require(snap.get(run_dir / "policies" / (capacity.digest(limits) + ".json")) == limits,
            "selected policy differs from its immutable record")
    home = run_dir.parent.parent.parent
    registry_path = home / "workflow-capacity/reservations.json"
    snap.get(registry_path)  # Absence is unknown, never an empty registry.
    _, registry = _capacity(home, read_record=snap.get)
    mine = registry["runs"].get(str(run_dir))
    require(mine is not None, "run has no shared capacity reservation")
    phase_index = index(run_dir, read_record=snap.get)
    require(snap.get(run_dir / "phase/index.json") == phase_index, "phase index changed")
    snap.get(run_dir / "factory/activation.json")
    snap.get(run_dir / "factory/activation-intent.json")
    epoch_pointer = snap.get(run_dir / "factory/epoch.json")
    require(factory.active(run_dir, read_record=snap.get), "explicit factory activation is required")
    epoch_sha256 = epoch_pointer["sha256"]
    epoch = factory.epoch(run_dir, epoch_sha256, read_record=snap.get)
    observed = datetime.now(timezone.utc)
    rows, active = [], set()
    for execution, registration in sorted(phase_index["executions"].items()):
        row, held = _execution(snap, run_dir, execution, run, registration, observed, epoch_sha256)
        rows.append(row)
        active.update(held)
    from workflow_program_discovery import observe as observe_program
    program = observe_program(run_dir, epoch, phase_index["executions"], read_record=snap.get)
    blockers = []
    if run.get("fence") or run.get("status") in TERMINAL | {"paused", "blocked"}:
        blockers.append("run_fenced_or_inactive")
    if not mine["admitted"]:
        blockers.append("shared_admission_wait")
    pending_pointer = snap.get(run_dir / "factory/pending.json", optional=True)
    if pending_pointer is not None:
        identity = pending_pointer.get("sha256")
        require(isinstance(identity, str) and SHA.fullmatch(identity), "input change pointer is invalid")
        snap.get(run_dir / "factory/changes" / (identity + ".json"))
        snap.get(run_dir / "factory/changes" / (identity + ".completed.json"), optional=True)
    if pending_pointer is not None and factory.pending(run_dir, read_record=snap.get) is not None:
        blockers.append("canonical_input_change_pending")
    native_record = snap.get(run_dir / "host-capacity.json", optional=True)
    native_cap = capacity.effective_observation(run, native_record, capacity.WORKER_GUARDRAIL)
    native_age = None if native_record is None else (
        observed - datetime.fromisoformat(native_record["observed_at"])).total_seconds()
    memory = capacity._memory_sample()
    memory_ok = capacity._memory_admits(limits, memory)
    if not memory_ok:
        blockers.append("memory_admission_unavailable")
    cpu = capacity._cpu_sample(memory)
    cpu_ok = capacity._cpu_admits(cpu)
    if not cpu_ok:
        blockers.append("cpu_admission_unavailable")
    held = set(mine["workers"])
    diagnostics = _diagnostics(snap, run_dir, phase_index, held)
    if active | diagnostics != held:
        blockers.append("reservation_inventory_requires_reconciliation")
    shared_held = sum(len(row["workers"]) for row in registry["runs"].values())
    # The reservation owner replaces this run's retained ceiling with its current
    # observation before applying peer ceilings. Project that without a write.
    shared_cap = min([native_cap, *[row["native_ceiling"] for key, row in registry["runs"].items()
                                   if key != str(run_dir) and row["workers"]]])
    available = max(0, min(limits["worker_limit"] - len(held), shared_cap - shared_held))
    if blockers:
        available = 0
    suggestions = []
    launch = {"prepare-wave", "resume-prepare", "refill-wave", "arm-task"}
    for row in rows:
        row["suggested_actions"] = [hint for hint in row["suggested_actions"]
                                    if hint["action"] not in launch or not blockers and not set(row["blockers"]) - {"awaiting_worker_progress_or_intake"} and (
                                        available > 0 or hint["action"] == "arm-task")]
        suggestions.extend(row["suggested_actions"])
    for candidate in program["candidates"]:
        # Resource pressure denies launches, not lightweight planning. Its
        # subsequent effectful owner still enforces all current resource gates.
        if set(blockers) - {"memory_admission_unavailable", "cpu_admission_unavailable"}:
            candidate["suggested_action"] = None
        elif candidate["suggested_action"]:
            suggestions.append(_hint(candidate["execution_id"], candidate["suggested_action"]))
    if not available:
        blockers.append("no_observed_free_slots")
    elif not any(row["ready_count"] for row in rows):
        blockers.append("no_queued_work_planning_lookahead_required")
    result = {"schema": SCHEMA, "status": "observed", "authority": "advisory",
              "observed_at": observed.isoformat(), "consistency": "current-records-rechecked",
              "history_verified": False, "input_record_count": len(snap.records),
              "input_bytes": snap.size, "run_id": run_dir.name, "policy_sha256": capacity.digest(limits), "epoch_sha256": epoch_sha256,
              "policy_worker_limit": limits["worker_limit"], "native_running_count": None,
              "capacity": {"run_reserved": len(held), "diagnostic_reserved": len(diagnostics), "shared_reserved": shared_held,
                           "native_effective_ceiling": native_cap, "native_observation": native_record,
                           "native_observation_age_seconds": native_age,
                           "memory_admission": memory_ok, "memory_observation": memory,
                           "cpu_admission": cpu_ok, "cpu_observation": cpu,
                           "available_before_owner_recheck": available,
                           "waiting_wave_count": len(mine["waiting_waves"]),
                           "retained_worktree_count": len(mine["worktrees"])},
              "workflow_running_count": sum(row["workflow_running_count"] for row in rows),
              "awaiting_admission_count": sum(row["awaiting_admission_count"] for row in rows),
              "blockers": blockers, "executions": rows, "program_discovery": program,
              "suggested_actions": suggestions}
    result["cycle"] = _cycle(result)
    require(len(stable(result)) <= MAX_OUTPUT_BYTES, "dispatch output bound exceeded")
    snap.verify()
    return result


def dispatch_status(run_dir: Path, *, session: str) -> dict:
    """Never create locks, emit events, update heartbeats or exercise admission."""
    run_dir = Path(run_dir)
    try:
        with _read_lock(run_dir), _shared_read_lock(run_dir.parent.parent.parent / "workflow-capacity"):
            return _snapshot(run_dir, session)
    except BlockingIOError:
        return {"schema": SCHEMA, "status": "busy", "authority": "none",
                "available_before_owner_recheck": None, "suggested_actions": []}
    except WorkflowError as error:
        if error.code == "OWNERSHIP_INVALID":
            raise
        return {"schema": SCHEMA, "status": "unavailable", "authority": "none",
                "code": error.code, "available_before_owner_recheck": None, "suggested_actions": []}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"schema": SCHEMA, "status": "unavailable", "authority": "none",
                "code": "DISPATCH_STATUS_INVALID", "available_before_owner_recheck": None,
                "suggested_actions": []}
