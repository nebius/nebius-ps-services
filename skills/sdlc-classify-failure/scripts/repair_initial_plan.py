"""Carry initial plan obligations through an exact counted parent restoration.

This proof transfers invalidations only. It grants no plan, worker or acceptance
authority and never replaces either repair's original verification evidence.
"""

import re


SCHEMA = "agentic-sdlc/initial-plan-invalidation-continuation-v1"
LIMIT = 4096
SURFACES = ["execution_preparation", "implementation", "validation", "tests",
            "evaluation", "documentation", "alignment", "commit"]
TYPED = ("replanning", "post_source", "authored_source", "pending_source", "stopped_failure", "recurrence")


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def identity(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def eligible(owner, run, execution, classification):
    event = owner._load_event(run, execution, classification["event_id"])
    return (classification.get("classification") == "VALIDATION_DEFECT"
            and classification.get("corrective_mode") == "phase_artifact_repair"
            and classification.get("next_recommended_skill") == "sdlc-prepare-execution"
            and classification.get("status") == "routed" and classification.get("invalidates") == []
            and event.get("execution_lifecycle") == "unprepared"
            and event.get("phase") == "sdlc-prepare-execution"
            and not any(event.get(key) for key in TYPED))


def _dispatch(owner, run, execution, key):
    require(owner, identity(key), "initial plan dispatch identity is invalid")
    value = owner._read_json(owner._repair_root(run, execution) / "dispatches" / (key + ".json"))
    classification = owner._load_classification(run, execution, value.get("classification_id"))
    projection = {name: value.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    require(owner, value.get("dispatch_id") == key == owner._digest(projection)
            and value.get("event_id") == classification["event_id"]
            and value.get("blocker_key") == classification["blocker_key"]
            and value.get("diagnosis_id") == classification.get("diagnosis_id")
            and value.get("status") == "dispatched" and value.get("result") is None
            and value.get("verification_reference") is None, "initial plan dispatch changed")
    return value, classification


def _completion(owner, run, execution, child, prospective):
    path = owner._repair_root(run, execution) / "completions" / (child + ".json")
    saved = owner._read_json(path) if path.exists() or path.is_symlink() else None
    if saved is not None and prospective is not None:
        require(owner, saved == prospective, "initial plan completion intent changed")
    value = saved if saved is not None else prospective
    require(owner, isinstance(value, dict)
            and value.get("schema") == "agentic-sdlc/repair-completion-v1"
            and value.get("execution_id") == execution and value.get("dispatch_id") == child
            and value.get("result") == "succeeded"
            and isinstance(value.get("verification_reference"), str) and value["verification_reference"]
            and type(value.get("active_seconds_delta")) is int and value["active_seconds_delta"] >= 0
            and value.get("sha256") == owner._digest({k: v for k, v in value.items() if k != "sha256"}),
            "initial plan successful completion is missing or changed")
    return value


def _descendants(owner, run, execution, child, references):
    require(owner, isinstance(references, list) and len(references) <= LIMIT
            and all(identity(key) for key in references) and references == sorted(set(references)),
            "initial plan descendant inventory is invalid")
    pending = []
    for key in references:
        row = owner._read_json(owner._repair_root(run, execution) / "resumptions" / (key + ".json"))
        require(owner, owner._digest(row) == key and row.get("source_continuation") is None,
                "initial plan descendant requires its ordinary resumption")
        pending.append(owner._load_resumption(run, execution, key))
    parents, invalidations = {child}, []
    while pending:
        ready = [row for row in pending if row["parent_dispatch_id"] in parents]
        require(owner, ready, "initial plan descendant lineage is unlinked")
        for row in ready:
            attempt = row["completed_attempt"]
            require(owner, attempt["dispatch_id"] not in parents, "initial plan descendant lineage repeats")
            _dispatch_value, classification = _dispatch(owner, run, execution, attempt["dispatch_id"])
            event = owner._load_event(run, execution, classification["event_id"])
            require(owner, classification.get("classification") == "VALIDATION_DEFECT"
                    and classification.get("corrective_mode") == "phase_artifact_repair"
                    and classification.get("invalidates") == SURFACES
                    and event.get("execution_lifecycle") == "unprepared"
                    and not any(event.get(key) for key in TYPED), "initial plan descendant route changed")
            completion = _completion(owner, run, execution, attempt["dispatch_id"], None)
            require(owner, completion["verification_reference"] == attempt["verification_reference"]
                    and completion["active_seconds_delta"] == row["active_seconds_delta"],
                    "initial plan descendant completion changed")
            invalidations.extend({"event_id": classification["event_id"],
                "classification_id": classification["classification_id"], "surface": surface} for surface in SURFACES)
            parents.add(attempt["dispatch_id"])
            pending.remove(row)
    return parents, invalidations


def verify(owner, run, execution, value, *, prospective=None):
    """Only immutable history is read; never recurse through repair control."""
    require(owner, isinstance(value, dict) and set(value) == {
        "schema", "execution_id", "parent_dispatch_id", "suspension_id", "child_dispatch_id",
        "child_completion_sha256", "feature_dispatches", "dispatches", "descendant_resumptions", "invalidations"}
        and value["schema"] == SCHEMA and value["execution_id"] == execution
        and all(identity(value[key]) for key in ("parent_dispatch_id", "suspension_id",
                                                "child_dispatch_id", "child_completion_sha256")),
        "initial plan continuation shape is invalid")
    owner._bounded_record(value)
    parent = owner._load_suspension(run, execution, value["suspension_id"])
    classification, pending = owner._pending_repair(run, execution, parent["context"])
    child, child_class = _dispatch(owner, run, execution, value["child_dispatch_id"])
    event = owner._load_event(run, execution, child["event_id"])
    require(owner, parent["dispatch_id"] == pending["dispatch_id"] == value["parent_dispatch_id"]
            and pending["remedy_scale"] == "localized" and eligible(owner, run, execution, classification)
            and parent["interruption_event_id"] == child["event_id"]
            and child["blocker_key"] != pending["blocker_key"] and child["remedy_scale"] == "localized"
            and child_class.get("classification") == "PLAN_DEFECT"
            and child_class.get("corrective_mode") == "plan_v_next"
            and child_class.get("next_recommended_skill") == "sdlc-create-plan"
            and child_class.get("status") == "routed" and child_class.get("invalidates") == SURFACES
            and event.get("execution_lifecycle") == "unprepared"
            and event.get("phase") == "sdlc-prepare-execution"
            and not any(event.get(key) for key in TYPED), "initial plan parent or child route changed")
    invalidations = owner._validated_invalidations(run, execution, value["invalidations"])
    descendants, inherited = _descendants(owner, run, execution, child["dispatch_id"], value["descendant_resumptions"])
    allowed = [*parent["invalidations"], *inherited, *[
        {"event_id": child["event_id"], "classification_id": child["classification_id"], "surface": surface}
        for surface in SURFACES]]
    require(owner, invalidations == value["invalidations"]
            and all(row in allowed for row in invalidations) and all(row in invalidations for row in allowed)
            and all(row in invalidations for row in parent["invalidations"])
            and {row["surface"] for row in invalidations} == set(SURFACES)
            and all({"event_id": child["event_id"], "classification_id": child["classification_id"],
                     "surface": surface} in invalidations for surface in SURFACES),
            "initial plan continuation lost obligations")
    inventory = value["dispatches"]
    require(owner, isinstance(inventory, list) and 0 < len(inventory) <= LIMIT
            and all(identity(key) for key in inventory) and inventory == sorted(set(inventory))
            and type(value["feature_dispatches"]) is int and value["feature_dispatches"] == len(inventory)
            and 0 < parent["feature_dispatches"] < value["feature_dispatches"]
            and {pending["dispatch_id"], *descendants} <= set(inventory),
            "initial plan dispatch count or lineage changed")
    for key in inventory:
        _dispatch(owner, run, execution, key)
    completion = _completion(owner, run, execution, child["dispatch_id"], prospective)
    require(owner, owner._digest(completion) == value["child_completion_sha256"],
            "initial plan completion digest changed")
    return value


def observe(owner, run, execution, parent_dispatch, classification, invalidations, *,
            control=None, prospective_completion=None, admitted=None):
    if admitted is not None:
        value = verify(owner, run, execution, admitted)
        require(owner, value["parent_dispatch_id"] == parent_dispatch,
                "initial plan continuation belongs to another parent")
        require(owner, owner._validated_invalidations(run, execution, invalidations) == value["invalidations"],
                "initial plan continuation differs from the complete invalidation union")
        return value
    require(owner, eligible(owner, run, execution, classification) and isinstance(control, dict),
            "initial plan continuation requires its current parent context")
    require(owner, isinstance(control.get("resumptions"), dict) and len(control["resumptions"]) <= LIMIT,
            "initial plan resumption inventory exceeds its bound")
    # Parent completion consumes the exact proof admitted when its child ended.
    if control.get("current_classification_id") == classification["classification_id"]:
        require(owner, prospective_completion is None, "parent completion cannot invent child verification")
        matches = []
        for key in control["resumptions"].values():
            require(owner, identity(key), "initial plan resumption identity is invalid")
            row = owner._read_json(owner._repair_root(run, execution) / "resumptions" / (key + ".json"))
            require(owner, owner._digest(row) == key, "initial plan resumption changed")
            if row.get("parent_dispatch_id") == parent_dispatch:
                proof = row.get("source_continuation")
                if isinstance(proof, dict) and proof.get("schema") == SCHEMA:
                    matches.append(verify(owner, run, execution, proof))
        require(owner, len(matches) == 1, "initial plan admitted continuation is missing or ambiguous")
        require(owner, owner._validated_invalidations(run, execution, invalidations) == matches[0]["invalidations"],
                "initial plan continuation differs from the complete invalidation union")
        return matches[0]
    require(owner, control.get("suspended_repairs"), "initial plan parent is not suspended")
    suspension = control["suspended_repairs"][-1]
    parent = owner._load_suspension(run, execution, suspension)
    require(owner, parent["dispatch_id"] == parent_dispatch, "initial plan restoration is not LIFO")
    child_class = owner._load_classification(run, execution, control["current_classification_id"])
    attempts = control["active_blocker"]["attempts"]
    require(owner, len(attempts) > 0, "initial plan child has no dispatch")
    child = attempts[-1]
    original, checked = _dispatch(owner, run, execution, child["dispatch_id"])
    completion = _completion(owner, run, execution, child["dispatch_id"], prospective_completion)
    finished = {**original, "status": "completed", "result": "succeeded",
                "verification_reference": completion["verification_reference"]}
    require(owner, checked == child_class and control["current_event_id"] == child_class["event_id"]
            and control["active_blocker"]["blocker_key"] == child_class["blocker_key"]
            and (child == original if prospective_completion is not None else child == finished)
            and not any(item.get("result") is None for item in attempts[:-1]),
            "initial plan prospective completion is outside its child context")
    inventory = []
    for path in (owner._repair_root(run, execution) / "dispatches").glob("*.json"):
        require(owner, len(inventory) < LIMIT, "initial plan dispatch inventory exceeds its bound")
        inventory.append(path.stem)
    descendants, keys = {child["dispatch_id"]}, []
    remaining = dict(control["resumptions"])
    require(owner, len(remaining) <= LIMIT, "initial plan resumption inventory exceeds its bound")
    while remaining:
        progress = False
        for key, ref in list(remaining.items()):
            require(owner, identity(key) and identity(ref), "initial plan resumption identity is invalid")
            row = owner._read_json(owner._repair_root(run, execution) / "resumptions" / (ref + ".json"))
            require(owner, owner._digest(row) == ref, "initial plan resumption changed")
            if row.get("parent_dispatch_id") in descendants:
                keys.append(ref)
                descendants.add(key)
                del remaining[key]
                progress = True
        if not progress:
            break
    value = {"schema": SCHEMA, "execution_id": execution, "parent_dispatch_id": parent_dispatch,
             "suspension_id": suspension, "child_dispatch_id": child["dispatch_id"],
             "child_completion_sha256": owner._digest(completion),
             "feature_dispatches": control["feature_dispatches"], "dispatches": sorted(inventory),
             "descendant_resumptions": sorted(keys),
             "invalidations": owner._validated_invalidations(run, execution, invalidations)}
    return verify(owner, run, execution, value, prospective=prospective_completion)
