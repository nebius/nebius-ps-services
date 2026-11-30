"""Count a reviewed helper source defect before any worker has been launched."""
from pathlib import Path
import re

import repair_recurrence as bounded

SCHEMA = "agentic-sdlc/prelaunch-failure-v1"


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"sha256"}
            and re.fullmatch(r"[0-9a-f]{64}", str(value.get("sha256"))), "invalid prelaunch proof reference")
    return dict(value)


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "prelaunch-proofs" / (identity + ".json")


def historical(owner, run, event):
    from workflow_state import digest
    ref = reference(owner, event["prelaunch"])
    value = owner._read_json(_path(owner, run, event["execution_id"], ref["sha256"]))
    require(owner, owner._digest(value) == ref["sha256"] and value["schema"] == SCHEMA
            and value["run_dir"] == str(run) and value["execution_id"] == event["execution_id"],
            "prelaunch proof changed")
    rebuilt = {**value["observation"], "prelaunch": ref}
    require(owner, owner.build_failure_event(rebuilt) == event, "prelaunch event changed its source observation")
    ctx = value["context"]
    require(owner, event["integration_commit"] == ctx["coordinator"]["integration_head"]
            and event["evidence_digests"]["prelaunch_context"] == "sha256:" + digest(ctx)
            and event["evidence_digests"]["prelaunch_finding"] == "sha256:" + digest(value["finding"])
            and event["evidence_digests"]["prelaunch_review"] == "sha256:" + digest(value["review"]),
            "prelaunch evidence binding changed")
    return value


def current(owner, run, event, proof):
    from workflow_prelaunch import context, review
    from workflow_state import digest
    from agent_runtime import native_session_id
    ctx = proof["context"]
    observed = context(run, event["execution_id"], ctx["wave_id"], ctx["task_id"], native_session_id())
    require(owner, observed["context"] == ctx and observed["helper_delta"] == proof["review"]["files"]
            and owner._current_fingerprints(run, event["execution_id"]) == event["fingerprints"],
            "prelaunch context changed before dispatch")
    require(owner, review(run, Path(proof["review_path"]), observed) == proof["review"]
            and digest(bounded.private_json(owner, run, proof["finding_path"], {"context", "evidence"}))
            == digest(proof["finding"]), "prelaunch review or source finding changed")


def capture(owner, run, execution, wave, task, payload, finding_path, review_path):
    from workflow_prelaunch import context, review, FINDING
    from workflow_state import digest
    from agent_runtime import native_session_id
    run, execution = Path(run).absolute(), owner._feature_id(execution)
    bounded.validate_input(owner, payload)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        finding_path, review_path = Path(finding_path).absolute(), Path(review_path).absolute()
        require(owner, finding_path.is_relative_to(run), "prelaunch finding must belong to the run")
        relative = str(finding_path.relative_to(run))
        finding = bounded.private_json(owner, run, relative, {"context", "evidence"})
        review_value = bounded.private_json(owner, run, str(review_path.relative_to(run)), {"context"})
        identity = owner._digest({"payload": payload, "finding": finding, "review": review_value,
                                  "execution": execution, "wave": wave, "task": task})
        publication = owner._repair_root(run, execution) / "prelaunch-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            require(owner, historical(owner, run, event)["capture_sha256"] == identity, "prelaunch replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        observed = context(run, execution, wave, task, native_session_id())
        ctx = observed["context"]
        require(owner, review(run, review_path, observed) == review_value, "prelaunch helper review changed")
        require(owner, set(finding) == {"schema", "context_sha256", "review_sha256", "observation_kind",
                                       "cause", "evidence"}
                and finding["schema"] == FINDING and finding["observation_kind"] == "source_review"
                and finding["context_sha256"] == digest(ctx) and finding["review_sha256"] == digest(review_value)
                and isinstance(finding["cause"], str) and 1 <= len(finding["cause"]) <= 4096
                and isinstance(finding["evidence"], list) and 1 <= len(finding["evidence"]) <= 8,
                "prelaunch requires an explicit source-review finding, not an invented execution failure")
        for item in finding["evidence"]:
            require(owner, set(item) == {"reference", "sha256"}, "source finding evidence is invalid")
            document = bounded.private_json(owner, run, item["reference"], {"context", "evidence"})
            require(owner, digest(document) == item["sha256"], "source finding evidence changed")
        candidate = dict(payload)
        binding = {"execution_id": execution, "execution_lifecycle": "prelaunch",
                   "phase": "sdlc-implement-plan", "operation": "arm-task",
                   "integration_commit": ctx["coordinator"]["integration_head"],
                   "fingerprints": owner._current_fingerprints(run, execution)}
        for key, value in binding.items():
            require(owner, key not in candidate or candidate[key] == value, "prelaunch binding alias denied")
            candidate[key] = value
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"prelaunch_context", "prelaunch_finding", "prelaunch_review"} & evidence.keys(),
                "caller supplied derived prelaunch evidence")
        evidence.update(prelaunch_context="sha256:" + digest(ctx), prelaunch_finding="sha256:" + digest(finding),
                        prelaunch_review="sha256:" + digest(review_value))
        candidate["evidence_digests"] = evidence
        observation = owner.build_failure_event(candidate)
        require(owner, observation["proposed_classification"] == "VALIDATION_DEFECT"
                and observation["cause_status"] in {"proven", "high_confidence"}, "prelaunch helper cause is unproven")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "capture_sha256": identity,
                 "observation": observation, "context": ctx, "review": review_value,
                 "review_path": str(review_path), "finding_path": relative, "finding": finding}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["prelaunch"] = {"sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        if owner._control_path(run, execution).exists():
            owner._prepare_suspension(run, owner._load_control(run, execution), event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "prelaunch failure")
        result = owner._record_failure_event_unlocked(run, event, prelaunch_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]},
                               "prelaunch publication")
        return result


def authority(owner, run, execution, context, review):
    control = owner._load_control(run, execution)
    classification, dispatch = owner._pending_repair(run, execution, control)
    event = owner._load_event(run, execution, classification["event_id"])
    require(owner, event.get("prelaunch") and event["execution_lifecycle"] == "prelaunch"
            and classification["classification"] == "VALIDATION_DEFECT"
            and classification["status"] == "routed" and classification["corrective_mode"] is None
            and classification["next_recommended_skill"] == "sdlc-validate-codes"
            and classification["confidence"] in {"proven", "high_confidence"}
            and control["status"] == control["active_blocker"]["status"] == "remediating"
            and control["current_event_id"] == event["event_id"]
            and event["fingerprints"] == owner._current_fingerprints(run, execution)
            and dispatch["remedy_scale"] == "localized", "no current counted prelaunch helper authority")
    proof = historical(owner, run, event)
    require(owner, proof["context"] == context and proof["review"] == review, "prelaunch authority context changed")
    return {"event_id": event["event_id"], "classification_id": classification["classification_id"],
            "dispatch_id": dispatch["dispatch_id"], "classification": "VALIDATION_DEFECT",
            "corrective_mode": None, "integration_commit": event["integration_commit"],
            "fingerprints": event["fingerprints"]}


def _claim_proof(owner, run, event, dispatch_id, admitted=None):
    """Verify an immutable first claim without reopening later task attempts."""
    from workflow_state import digest, read
    import workflow_execution as engine
    from workflow_support_revision import _selected_revision, _revision
    from workflow_native_launch import claim
    context = historical(owner, run, event)["context"]
    if admitted is None:
        assignment = read(engine.assignment_path(run, event["execution_id"], context["wave_id"], context["task_id"]))
        selected = _selected_revision(run, assignment)
        require(owner, selected is not None, "prelaunch repair has no reviewed assignment")
        state = read(engine.task_path(run, event["execution_id"], context["wave_id"], context["task_id"]))
    else:
        selected = _revision(run, event["execution_id"], admitted["revision_id"])
        assignment, state = selected[2], admitted["first_claim_state"]
    revision = selected[0]
    require(owner, revision.get("kind") == "prelaunch" and revision["prelaunch_context"] == context
            and revision["repair_authority"]["event_id"] == event["event_id"]
            and revision["repair_authority"]["dispatch_id"] == dispatch_id,
            "first claim is not the counted prelaunch revision")
    identity = state.get("worker_session_hash")
    require(owner, state.get("status") in {"running", "finished"} and type(state.get("attempt")) is int
            and state["attempt"] == 1 and state.get("worker_session_hash_history") == [identity]
            and bool(state.get("dispatched_at")) and bool(state.get("worker_started_at")),
            "prelaunch repair requires the actual first worker claim")
    claim(run, assignment, state, identity)
    session_path = run / "factory/sessions" / (identity + ".json")
    session = read(session_path)
    require(owner, session == {"execution_id": event["execution_id"], "wave_id": context["wave_id"],
                              "task_id": context["task_id"], "worker_session_hash": identity},
            "prelaunch claim lost its immutable session binding")
    launch_path = run / "factory/native-launches" / (identity + ".json")
    proof = {"schema": "agentic-sdlc/prelaunch-first-claim-v1", "event_id": event["event_id"],
             "dispatch_id": dispatch_id, "revision_id": revision["revision_id"],
             "revision_sha256": revision["receipt_sha256"], "assignment_sha256": digest(assignment),
             "first_claim_state": state,
             "session": {"path": str(session_path.relative_to(run)), "sha256": digest(session)},
             "native_launch": {"path": str(launch_path.relative_to(run)), "sha256": digest(read(launch_path))}}
    require(owner, admitted is None or admitted == proof, "immutable first-claim proof changed")
    owner._bounded_record(proof)
    return proof


def completion(owner, run, execution, dispatch_id, result, *, completed):
    """Called before any completion replay return; return the exact proof to persist."""
    require(owner, isinstance(dispatch_id, str) and re.fullmatch(r"[0-9a-f]{64}", dispatch_id),
            "invalid prelaunch completion dispatch")
    dispatch = owner._read_json(owner._repair_root(run, execution) / "dispatches" / (dispatch_id + ".json"))
    event = owner._load_event(run, execution, dispatch["event_id"])
    if not event.get("prelaunch") or result != "succeeded":
        return None
    path = owner._repair_root(run, execution) / "completions" / (dispatch_id + ".json")
    admitted = None
    if path.exists():
        saved = owner._read_json(path)
        require(owner, saved.get("schema") == "agentic-sdlc/repair-completion-v1"
                and saved.get("execution_id") == execution and saved.get("dispatch_id") == dispatch_id
                and saved.get("result") == result
                and saved.get("sha256") == owner._digest({k: v for k, v in saved.items() if k != "sha256"})
                and isinstance(saved.get("prelaunch_claim"), dict), "prelaunch completion proof is missing or changed")
        admitted = saved["prelaunch_claim"]
    require(owner, not completed or admitted is not None, "completed prelaunch repair lost its claim proof")
    return _claim_proof(owner, run, event, dispatch_id, admitted)
