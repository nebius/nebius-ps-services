"""Counted correction of a missing worker-basis fingerprint.

The original event is immutable. This receipt derives one missing identity from
the retained assignment and result; it neither accepts an alias nor changes the
assignment, selected basis, test authority, invalidations or product evidence.
"""

from pathlib import Path
import hashlib
import json
import re

SCHEMA = "agentic-sdlc/worker-binding-correction-v1"
REVIEW = "agentic-sdlc/worker-binding-correction-review-v1"
LIMIT = 4096
SURFACES = ["plan", "execution_preparation", "implementation", "validation", "tests",
            "evaluation", "documentation", "alignment", "commit"]


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def _path(owner, run, execution, child):
    require(owner, isinstance(child, str) and re.fullmatch(r"[0-9a-f]{64}", child),
            "binding correction dispatch is invalid")
    return owner._repair_root(run, execution) / "binding-corrections" / (child + ".json")


def _dispatch(owner, run, execution, key):
    from repair_initial_plan import _dispatch as load
    return load(owner, run, execution, key)


def _reference(owner, run, path):
    from workflow_validation_revision import _private_record, _file
    path = Path(path).absolute()
    value = _private_record(run, path, "evidence")
    content = _file(path, capture=True)
    require(owner, json.loads(content) == value, "binding reference changed during observation")
    return {"path": str(path.relative_to(run)), "sha256": hashlib.sha256(content).hexdigest()}, value


def _read_reference(owner, run, ref):
    require(owner, isinstance(ref, dict) and set(ref) == {"path", "sha256"},
            "binding correction reference is invalid")
    actual, value = _reference(owner, run, run / ref["path"])
    require(owner, actual == ref, "binding correction evidence changed")
    return value


def _routes(owner, run, execution, child, parent, suspension):
    from repair_initial_plan import TYPED
    child_dispatch, child_class = _dispatch(owner, run, execution, child)
    parent_dispatch, parent_class = _dispatch(owner, run, execution, parent)
    child_event = owner._load_event(run, execution, child_class["event_id"])
    parent_event = owner._load_event(run, execution, parent_class["event_id"])
    frame = owner._load_suspension(run, execution, suspension)
    pending_class, pending = owner._pending_repair(run, execution, frame["context"])
    require(owner, child_class.get("classification") == "VALIDATION_DEFECT"
            and child_class.get("status") == parent_class.get("status") == "routed"
            and child_class.get("corrective_mode") is None
            and child_class.get("next_recommended_skill") == "sdlc-validate-codes"
            and child_class.get("invalidates") == SURFACES
            and child_class.get("inherited_invalidations") == frame["invalidations"]
            and parent_class.get("classification") == "TEST_DEFECT"
            and parent_class.get("corrective_mode") == "test_revision"
            and parent_class.get("next_recommended_skill") == "sdlc-tdd"
            and parent_class.get("confidence") in {"proven", "high_confidence"}
            and parent_class.get("invalidates") == SURFACES
            and pending == parent_dispatch and pending_class == parent_class
            and frame["dispatch_id"] == parent and frame["interruption_event_id"] == child_event["event_id"]
            and child_dispatch["remedy_scale"] == parent_dispatch["remedy_scale"] == "localized"
            and child_event["blocker_key"] != parent_event["blocker_key"],
            "binding correction requires a counted caller interrupting its test repair")
    require(owner, all(event.get("execution_lifecycle") == "active_task"
                       and owner._worker_bound(event) and not any(event.get(key) for key in TYPED)
                       for event in (child_event, parent_event))
            and child_event["fingerprints"] == parent_event["fingerprints"]
            and child_event["integration_commit"] == parent_event["integration_commit"]
            and child_event["evidence_digests"]["worker_result"] == parent_event["evidence_digests"]["worker_result"]
            and child_event["evidence_digests"].get("binding_event") == "sha256:" + parent_event["event_id"],
            "binding correction caller must preserve the original blocked binding")
    return child_event, parent_event, frame


def verify(owner, run, execution, value):
    """Verify immutable evidence only, including after later task/plan changes."""
    from workflow_state import read
    from workflow_worker_results import read_receipt
    engine = owner._workflow_engine()
    require(owner, isinstance(value, dict) and set(value) == {
        "schema", "execution_id", "child_dispatch_id", "parent_dispatch_id", "suspension_id",
        "original_event_id", "original_fingerprints", "fingerprints", "assignment", "worker_state",
        "receipt_sha256", "review", "helper_adoption", "invalidations", "feature_dispatches",
        "dispatches", "sha256"} and value["schema"] == SCHEMA and value["execution_id"] == execution
        and value["sha256"] == owner._digest({k: v for k, v in value.items() if k != "sha256"}),
        "binding correction identity changed")
    owner._bounded_record(value)
    child, parent, frame = _routes(owner, run, execution, value["child_dispatch_id"],
                                  value["parent_dispatch_id"], value["suspension_id"])
    assignment = value["assignment"]
    engine._validate_assignment_record(assignment)
    require(owner, assignment["run_dir"] == str(run) and assignment["execution_id"] == execution,
            "binding correction assignment belongs to another execution")
    basis = read(run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
    _, receipt = read_receipt(assignment, value["worker_state"])
    require(owner, engine.canonical_digest(basis) == assignment["basis_sha256"]
            and receipt["receipt_sha256"] == value["receipt_sha256"]
            and receipt["worker_result"]["status"] == "blocked"
            and parent["evidence_digests"]["worker_result"] == "sha256:" + receipt["receipt_sha256"]
            and parent["event_id"] == value["original_event_id"]
            and parent["fingerprints"] == value["original_fingerprints"]
            and "basis" not in parent["fingerprints"]
            and value["fingerprints"] == {**parent["fingerprints"], "basis": "sha256:" + assignment["basis_sha256"]}
            and parent["integration_commit"] == assignment["base_head"],
            "binding correction must derive only the missing selected basis")
    review = _read_reference(owner, run, value["review"])
    require(owner, set(review) == {"schema", "event_id", "dispatch_id", "refusal", "reason",
                                   "code_review", "security_review"}
            and review["schema"] == REVIEW and review["event_id"] == parent["event_id"]
            and review["dispatch_id"] == value["child_dispatch_id"]
            and isinstance(review["reason"], str) and bool(review["reason"].strip())
            and review["code_review"] == review["security_review"] == "passed",
            "binding correction review is incomplete or changed")
    _read_reference(owner, run, review["refusal"])
    require(owner, child["evidence_digests"].get("binding_refusal") == "sha256:" + review["refusal"]["sha256"],
            "binding correction does not preserve the original refusal")
    adoption = value["helper_adoption"]
    from workflow_support_revision import _review
    proposed = {**basis, "identities": adoption["identities"]}
    require(owner, adoption["review"] == _review(run, Path(adoption["review_path"]), basis, proposed,
                                                assignment, receipt, adoption["candidate"])
            and adoption["assignment_digest"] == assignment["assignment_digest"]
            and adoption["worker_result_receipt_sha256"] == receipt["receipt_sha256"],
            "binding correction helper review changed")
    rows = owner._validated_invalidations(run, execution, value["invalidations"])
    _, child_class = _dispatch(owner, run, execution, value["child_dispatch_id"])
    expected = [*frame["invalidations"], *[
        {"event_id": child["event_id"], "classification_id": child_class["classification_id"], "surface": surface}
        for surface in SURFACES]]
    require(owner, rows == value["invalidations"] == expected
            and {row["surface"] for row in rows} == set(SURFACES),
            "binding correction changed the complete inherited obligation union")
    inventory = value["dispatches"]
    require(owner, isinstance(inventory, list) and 0 < len(inventory) <= LIMIT
            and inventory == sorted(set(inventory))
            and value["feature_dispatches"] == len(inventory) == frame["feature_dispatches"] + 1
            and {value["child_dispatch_id"], value["parent_dispatch_id"]} <= set(inventory),
            "binding correction changed repair accounting")
    for key in inventory:
        _dispatch(owner, run, execution, key)
    return value


def publish(owner, run, execution, child, review_path, helper_review):
    """Publish one receipt atomically; never edit repair control or phase state."""
    from workflow_objectives import authorize_coordinator
    from workflow_transition import runtime_session_identity
    from workflow_validation import require_quiescent
    from workflow_resources import require_released
    from workflow_reconcile import termination
    from workflow_state import read
    from workflow_validation_revision import helper_adoption
    from workflow_deferred_writers import require_no_live_writers
    engine = owner._workflow_engine()
    execution = owner._feature_id(execution)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        authorize_coordinator(run, runtime_session_identity(), owner="agentic-sdlc")
        path = _path(owner, run, execution, child)
        review_ref, _ = _reference(owner, run, review_path)
        if path.exists() or path.is_symlink():
            value = verify(owner, run, execution, owner._read_json(path))
            require(owner, value["review"] == review_ref
                    and value["helper_adoption"]["review_path"] == str(Path(helper_review).absolute()),
                    "binding correction replay changed its review")
            return value
        control = owner._load_control(run, execution)
        _, pending = owner._pending_repair(run, execution, control)
        require(owner, pending["dispatch_id"] == child and control["suspended_repairs"],
                "binding correction requires its current counted caller")
        suspension = control["suspended_repairs"][-1]
        frame = owner._load_suspension(run, execution, suspension)
        _, parent, _ = _routes(owner, run, execution, child, frame["dispatch_id"], suspension)
        require(owner, owner._current_fingerprints(run, execution) == parent["fingerprints"],
                "binding correction must precede checkpoint changes")
        coordinator = engine._load_coordinator(run, execution)
        from workflow_revision import _checkout, _specs
        _checkout(run, execution, coordinator)
        _, specs = _specs(coordinator)
        expected = {**{key: "sha256:" + value for key, value in specs.items()},
                    "plan": "sha256:" + coordinator["plan_digest"]}
        require(owner, all(parent["fingerprints"].get(key) == value for key, value in expected.items()),
                "binding correction cannot repair another specification or plan identity")
        wave_id = coordinator.get("active_wave")
        require(owner, coordinator["status"] == "waves_running" and wave_id is not None
                and engine.clean(Path(coordinator["integration_worktree"]))
                and engine.head(Path(coordinator["integration_worktree"])) == parent["integration_commit"]
                == coordinator["integration_head"], "binding correction requires the unchanged clean integration")
        wave = read(engine.wave_path(run, execution, wave_id))
        require(owner, len(wave["task_ids"]) == 1 and wave["active_task_ids"] == wave["task_ids"]
                and not wave.get("integrated_task_ids"), "binding correction requires one stopped unfinished task")
        task = wave["task_ids"][0]
        assignment = read(engine.assignment_path(run, execution, wave_id, task))
        state = read(engine.task_path(run, execution, wave_id, task))
        from workflow_worker_results import read_receipt
        _, receipt = read_receipt(assignment, state)
        require(owner, state["status"] == "running" and state["finish_intent"] is None,
                "binding correction cannot change a finished task")
        termination(run, execution, wave_id, task, Path(receipt["termination_path"]), runtime_session_identity())
        require_quiescent(run)
        require_released(run)
        require_no_live_writers(run, except_wave=(execution, wave_id))
        bound = {"worker_result_receipt_sha256": receipt["receipt_sha256"]}
        adoption = helper_adoption(run, execution, coordinator, bound, helper_review)
        inventory = sorted(p.stem for p in (owner._repair_root(run, execution) / "dispatches").glob("*.json"))
        value = {"schema": SCHEMA, "execution_id": execution, "child_dispatch_id": child,
                 "parent_dispatch_id": frame["dispatch_id"], "suspension_id": suspension,
                 "original_event_id": parent["event_id"], "original_fingerprints": parent["fingerprints"],
                 "fingerprints": {**parent["fingerprints"], "basis": "sha256:" + assignment["basis_sha256"]},
                 "assignment": assignment, "worker_state": state, "receipt_sha256": receipt["receipt_sha256"],
                 "review": review_ref, "helper_adoption": adoption, "invalidations": control["invalidations"],
                 "feature_dispatches": control["feature_dispatches"], "dispatches": inventory}
        value["sha256"] = owner._digest(value)
        verify(owner, run, execution, value)
        owner._store_immutable(path, value, "worker binding correction")
        return value


def verify_completion(owner, run, execution, child, reference, control):
    path = _path(owner, run, execution, child)
    if path.exists() or path.is_symlink():
        value = verify(owner, run, execution, owner._read_json(path))
        require(owner, reference == str(path.relative_to(run)),
                "binding caller completion must cite its exact correction receipt")
        if control is not None and control["current_event_id"] == _dispatch(owner, run, execution, child)[0]["event_id"]:
            require(owner, control["suspended_repairs"][-1] == value["suspension_id"]
                    and control["feature_dispatches"] == value["feature_dispatches"]
                    and control["invalidations"] == value["invalidations"]
                    and owner._current_fingerprints(run, execution) == value["fingerprints"],
                    "binding completion requires its corrected checkpoint and unchanged caller")


def corrected_authority(owner, run, execution, event, dispatch):
    """Apply only a published correction whose counted caller actually ended."""
    root = owner._repair_root(run, execution) / "binding-corrections"
    matches = []
    paths = sorted(root.glob("*.json"))
    require(owner, len(paths) <= LIMIT, "binding correction inventory exceeds its bound")
    for path in paths:
        value = owner._read_json(path)
        if value.get("original_event_id") == event["event_id"]:
            value = verify(owner, run, execution, value)
            require(owner, value["parent_dispatch_id"] == dispatch
                    and path == _path(owner, run, execution, value["child_dispatch_id"]),
                    "binding correction belongs to another test dispatch")
            matches.append(value)
    if not matches:
        return None
    require(owner, len(matches) == 1, "binding correction is ambiguous")
    value = matches[0]
    from repair_initial_plan import _completion
    completion = _completion(owner, run, execution, value["child_dispatch_id"], None)
    verify_completion(owner, run, execution, value["child_dispatch_id"], completion["verification_reference"], None)
    paths = sorted((owner._repair_root(run, execution) / "resumptions").glob("*.json"))
    require(owner, len(paths) <= LIMIT, "binding resumption inventory exceeds its bound")
    restored = []
    for path in paths:
        row = owner._read_json(path)
        if row.get("completed_attempt", {}).get("dispatch_id") == value["child_dispatch_id"]:
            row = owner._load_resumption(run, execution, path.stem)
            require(owner, row["parent_dispatch_id"] == dispatch and row["suspension_id"] == value["suspension_id"]
                    and row["invalidations"] == value["invalidations"], "binding correction restoration changed")
            restored.append(row)
    require(owner, len(restored) == 1, "binding correction requires its ordinary caller restoration")
    return {"fingerprints": value["fingerprints"], "binding_correction_sha256": value["sha256"]}
