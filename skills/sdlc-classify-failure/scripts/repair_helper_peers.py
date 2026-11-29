"""Explicit causal peer coverage of a successfully qualified counted helper repair.

These records never replace failure control or create a dispatch. Native success
qualifies only the named helper boundary; product acceptance remains independent.
"""
from contextlib import ExitStack
from pathlib import Path
import re

from workflow_state import digest, lock, read, stable, write

REVIEW = "agentic-sdlc/helper-operation-review-v1"
OBSERVATION = "agentic-sdlc/helper-native-observation-v1"
QUALIFICATION = "agentic-sdlc/helper-operation-qualification-v1"
PEER_REVIEW = "agentic-sdlc/helper-peer-coverage-review-v1"
COVERAGE = "agentic-sdlc/helper-peer-coverage-v1"
INDEX = "agentic-sdlc/helper-peer-coverage-index-v1"
BOUNDARIES = {"worker-start", "worker-heartbeat", "task-acceptance-intake"}
HASH = re.compile(r"[0-9a-f]{64}\Z")


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def _hash(value):
    return isinstance(value, str) and HASH.fullmatch(value) is not None


def _reference(owner, run, path, category):
    path = Path(path)
    require(owner, path.is_absolute() and ".." not in path.parts and path.suffix == ".json"
            and path.is_relative_to(run / category), "helper peer evidence escaped its private owner")
    value = read(path)
    return {"path": str(path.relative_to(run)), "sha256": digest(value)}, value


def _referenced(owner, run, reference, category):
    require(owner, isinstance(reference, dict) and set(reference) == {"path", "sha256"}
            and isinstance(reference["path"], str) and _hash(reference["sha256"]),
            "helper peer evidence reference is invalid")
    path = Path(reference["path"])
    require(owner, not path.is_absolute() and str(path) == reference["path"] and ".." not in path.parts,
            "helper peer evidence reference is not canonical")
    actual, value = _reference(owner, run, run / path, category)
    require(owner, actual == reference, "immutable helper peer evidence changed")
    return value


def _put(owner, path, value):
    require(owner, len(stable(value)) <= 4 * 1024 * 1024, "helper peer record exceeds its private bound")
    if path.exists() or path.is_symlink():
        require(owner, read(path) == value, "immutable helper peer publication conflicts")
    else:
        write(path, value, exclusive=True)


def _signed(value, identity):
    value = {**value, identity: digest(value)}
    return {**value, "sha256": digest(value)}


def _verify_signed(owner, value, schema, identity):
    require(owner, isinstance(value, dict) and value.get("schema") == schema
            and _hash(value.get(identity)) and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"})
            and value[identity] == digest({k: v for k, v in value.items() if k not in {"sha256", identity}}),
            "helper peer immutable record identity changed")


def _qualified_path(owner, run, execution, dispatch):
    execution = owner._feature_id(execution)
    require(owner, _hash(dispatch), "helper qualification dispatch is invalid")
    return owner._repair_root(run, execution) / "helper-qualifications" / (dispatch + ".json")


def _coverage_path(run, identity):
    return run / "repairs/helper-peers/coverages" / (identity + ".json")


def _index(owner, run, execution, receipt):
    execution = owner._feature_id(execution)
    require(owner, _hash(receipt), "helper peer result identity is invalid")
    return owner._repair_root(run, execution) / "helper-peer-coverage" / (receipt + ".json")


def _cohort_member(owner, run, execution, revision):
    import workflow_support_revision as support
    from workflow_helper_cohort import historical_member
    require(owner, _hash(revision), "helper peer revision identity is invalid")
    root = support._root(run, execution) / revision
    receipt = read(root / "receipt.json")
    require(owner, receipt.get("kind") == "stopped-cohort", "helper peers require a published stopped cohort")
    old, new = read(Path(receipt["old_assignment_path"])), read(root / "assignment.json")
    member = historical_member(run, receipt, old, new)
    return receipt, old, new, member


def _selection(receipt):
    return {name: receipt[name] for name in ("kind", "revision_id", "receipt_sha256")}


def _selected_member(owner, run, execution, selected):
    """Keep the exact selected revision separate from its original cohort cause."""
    require(owner, isinstance(selected, dict) and set(selected) == {"kind", "revision_id", "receipt_sha256"}
            and selected["kind"] in {"stopped-cohort", "stopped-baseline"}
            and _hash(selected["revision_id"]) and _hash(selected["receipt_sha256"]),
            "helper peer selected revision identity is invalid")
    if selected["kind"] == "stopped-cohort":
        receipt, old, new, _ = _cohort_member(owner, run, execution, selected["revision_id"])
        selected_receipt = receipt
    else:
        import workflow_baseline_revision as baseline
        selected_receipt, issuer, new = baseline.revision(run, execution, selected["revision_id"])
        context = baseline.cohort_context(run, selected_receipt, issuer, new)
        receipt, old, _cohort_assignment, _ = _cohort_member(owner, run, execution, context["receipt"]["revision_id"])
        require(owner, context["receipt"] == receipt and context["old_assignment"] == old == issuer
                and context["cohort_id"] == receipt["cohort_id"],
                "baseline helper peer changed its original cohort lineage")
    require(owner, selected == _selection(selected_receipt), "helper peer selected receipt changed")
    return receipt, old, new, selected_receipt


def _selected_pointer(receipt):
    import workflow_support_revision as support
    if receipt["kind"] == "stopped-baseline":
        import workflow_baseline_revision as baseline
        return {"schema": baseline.POINTER, "owner": "baseline", "revision_id": receipt["revision_id"],
                "receipt_sha256": receipt["receipt_sha256"]}
    return {"schema": support.POINTER, "revision_id": receipt["revision_id"], "receipt_sha256": receipt["receipt_sha256"]}


def _pending_state(receipt):
    if receipt["kind"] == "stopped-baseline":
        import workflow_baseline_revision as baseline
        return {**receipt["selected_prior_state"], "status": baseline.PENDING}
    import workflow_support_revision as support
    return {**receipt["prior_state"], "status": support.PENDING}


def _helpers(owner, values, files):
    require(owner, isinstance(values, list) and 1 <= len(values) <= 64
            and all(isinstance(name, str) and name in files for name in values)
            and values == sorted(set(values)), "helper operation needs an exact sorted reviewed helper subset")
    return {name: files[name] for name in values}


def _review(owner, value, keys, schema):
    require(owner, set(value) == keys and value.get("schema") == schema
            and value.get("code_review") == value.get("security_review") == "passed",
            "helper peer review is incomplete or has foreign fields")


def _source_authority(owner, run, execution, dispatch, classification, *, active):
    authority = owner.prepared_validation_authority(run, execution, classification, dispatch, require_active=active)
    event = owner._load_event(run, execution, authority["event_id"])
    require(owner, event.get("cause_status") in {"proven", "high_confidence"}
            or owner._load_classification(run, execution, classification).get("confidence") in {"proven", "high_confidence"},
            "helper source cause is not proven")
    return authority, event


def _source_state(owner, run, source, receipt, new):
    """Authenticate captured recovery without consulting later mutable task state."""
    import workflow_execution as engine
    from workflow_reconcile import recovery_path
    prior, state = receipt["prior_state"], source["state"]
    engine._validate_task_liveness(state)
    require(owner, state.get("status") == "running" and state.get("finish_intent") is None
            and state.get("attempt") == prior["attempt"] + 1
            and state.get("worker_session_hash") != prior["worker_session_hash"]
            and state.get("worker_session_hash_history") == prior["worker_session_hash_history"] + [state["worker_session_hash"]],
            "helper qualification lacks the exact fresh recovered attempt")
    path = recovery_path(run, new["execution_id"], new["task_id"], prior["attempt"], receipt["coordinator_session_hash"])
    approval = read(path)
    require(owner, source["approval"] == {"path": str(path.relative_to(run)), "sha256": digest(approval)}
            and approval.get("assignment_digest") == new["assignment_digest"]
            and approval.get("attempt") == prior["attempt"]
            and approval.get("prior_worker_session_hash") == prior["worker_session_hash"]
            and approval.get("next_worker_session_hash") == state["worker_session_hash"]
            and approval.get("coordinator_session_hash") == receipt["coordinator_session_hash"]
            and approval.get("worker_result_receipt_sha256") == receipt["blocked_receipt_sha256"]
            and approval.get("termination_path") == receipt["termination_path"]
            and approval.get("termination_sha256") == receipt["termination_sha256"]
            and approval.get("repair_authority") == source["recovery_authority"],
            "helper source ordinary recovery authorization changed")
    return state


def _operation(owner, run, entry, observation, assignment, state, files):
    """Corroborate native output against operation-owned canonical postconditions."""
    boundary = entry["boundary"]
    require(owner, boundary in BOUNDARIES and set(observation) == {
        "schema", "boundary", "native_call_id", "command", "assignment_digest", "attempt", "native_session_sha256", "result"}
        and observation["schema"] == OBSERVATION and observation["boundary"] == boundary
        and isinstance(observation["native_call_id"], str) and 0 < len(observation["native_call_id"]) <= 256
        and isinstance(observation["command"], list) and 1 <= len(observation["command"]) <= 64
        and all(isinstance(arg, str) and 0 < len(arg) <= 4096 for arg in observation["command"])
        and observation["assignment_digest"] == assignment["assignment_digest"]
        and observation["attempt"] == state["attempt"]
        and observation["native_session_sha256"] == state["worker_session_hash"]
        and isinstance(observation["result"], dict), "helper qualification lacks exact native operation provenance")
    result = observation["result"]
    import workflow_execution as engine
    command = [str(Path(engine.__file__).with_name("workflow_transition.py"))]
    if boundary == "task-acceptance-intake":
        argv = observation["command"]
        require(owner, len(argv) == 4, "native intake command is not canonical")
        path = Path(argv[3])
        root = engine.execution_dir(run, assignment["execution_id"])
        original = root / "assignments" / assignment["wave_id"] / (assignment["task_id"] + ".json")
        if path != original:
            from workflow_support_revision import revision_for_path
            revision, _issuer, recorded = revision_for_path(run, assignment["execution_id"], path)
            require(owner, revision.get("kind") in {"stopped-cohort", "stopped-baseline"} and recorded == assignment,
                    "native intake command assignment escaped its stopped revision owner")
        require(owner, read(path) == assignment, "native intake command changed its exact assignment")
        command.extend(["task-accept", "--assignment", str(path)])
    else:
        command.append("task-heartbeat" if boundary == "worker-heartbeat" else "task-recover")
        for flag, value in (("run-dir", str(run)), ("execution", assignment["execution_id"]),
                            ("wave", assignment["wave_id"]), ("task", assignment["task_id"])):
            command.extend(["--" + flag, value])
        if boundary == "worker-heartbeat":
            command.extend(["--assignment-digest", assignment["assignment_digest"], "--phase", state["heartbeat_phase"]])
        else:
            command.extend(["--scope-cwd", assignment["scope_cwd"], "--expected-attempt", str(state["attempt"] - 1),
                            "--confirmed-stopped"])
    require(owner, observation["command"] == command, "native qualification command does not name the exact owner operation")
    postcondition = {"boundary": boundary, "helper_delta": _helpers(owner, entry["helpers"], files)}
    if boundary == "worker-start":
        require(owner, result == assignment and state.get("recovered_at") == state.get("worker_started_at")
                and state.get("worker_started_clock") is not None, "native start did not claim the repaired assignment")
        postcondition["worker_started_clock"] = state["worker_started_clock"]
    elif boundary == "worker-heartbeat":
        require(owner, result.get("status") == "ACTIVE" and result.get("assignment_digest") == assignment["assignment_digest"]
                and result.get("worker_session_hash") == state["worker_session_hash"]
                and result.get("attempt") == state["attempt"]
                and result.get("operation") == {k: assignment[k] for k in ("execution_id", "wave_id", "task_id")}
                and type(result.get("heartbeat_sequence")) is int and result["heartbeat_sequence"] > 1
                and result["heartbeat_sequence"] == state["heartbeat_sequence"]
                and result.get("heartbeat_phase") == state["heartbeat_phase"]
                and result.get("observed_at") == state["last_heartbeat_at"]
                and result.get("clock") == state["last_heartbeat_clock"],
                "native heartbeat lacks its exact authoritative liveness transition")
        postcondition.update(heartbeat_sequence=state["heartbeat_sequence"], clock=state["last_heartbeat_clock"])
    else:
        import workflow_task_acceptance as acceptance
        path = Path(str(result.get("receipt_path", "")))
        require(owner, path.is_absolute() and path.parent == acceptance._root(run) / "receipts"
                and re.fullmatch(r"[0-9a-f]{32}", path.stem) is not None and path.suffix == ".json",
                "native intake receipt escaped its producer")
        produced = acceptance._verify_produced(path)
        target = produced["target"]
        require(owner, produced["outcome"] in {"passed", "failed"} and result.get("outcome") == produced["outcome"]
                and all(target.get(name) == assignment[name] for name in (
                    "assignment_digest", "basis_sha256", "execution_id", "wave_id", "task_id"))
                and target.get("attempt") == state["attempt"]
                and target.get("key") == acceptance._task_key(assignment, state["attempt"])
                and read(acceptance._root(run) / "tasks" / (target["key"] + ".json"))
                    == {"path": str(path), "sha256": acceptance.digest(produced)},
                "native acceptance intake has no exact producer reservation and receipt")
        postcondition.update(receipt_path=str(path), receipt_sha256=digest(produced),
                             acceptance_outcome=produced["outcome"], qualification_outcome="intake_succeeded")
    return postcondition


def _verify_qualification(owner, run, execution, dispatch):
    value = read(_qualified_path(owner, run, execution, dispatch))
    _verify_signed(owner, value, QUALIFICATION, "qualification_id")
    require(owner, set(value) == {"schema", "run_dir", "execution_id", "dispatch_id", "review", "source", "operations",
                                  "coordinator_session_sha256", "qualification_id", "sha256"}
            and value["run_dir"] == str(run) and value["execution_id"] == execution and value["dispatch_id"] == dispatch,
            "helper qualification belongs to another owner")
    review = _referenced(owner, run, value["review"], "context")
    _review(owner, review, {"schema", "execution_id", "wave_id", "task_id", "dispatch_id", "source_operation",
                           "source_boundary", "operations", "code_review", "security_review"}, REVIEW)
    source = value["source"]
    receipt, _old, assignment, _selected = _selected_member(owner, run, execution, source["selected_revision"])
    authority, event = _source_authority(owner, run, execution, dispatch, source["authority"]["classification_id"], active=False)
    require(owner, source["authority"] == authority and receipt["adoption_authority"] == authority
            and receipt["blocked_receipt_sha256"] == authority["worker_result_receipt_sha256"]
            and source["cohort_id"] == receipt["cohort_id"] and source["revision_id"] == receipt["revision_id"]
            and source["assignment_sha256"] == digest(assignment)
            and value["coordinator_session_sha256"] == receipt["coordinator_session_hash"]
            and all(review[name] == assignment[name] for name in ("execution_id", "wave_id", "task_id"))
            and review["dispatch_id"] == dispatch and review["source_operation"] == event["operation"]
            and review["source_boundary"] == event["source_boundary"]
            and source["event_sha256"] == digest(event), "helper qualification changed its exact donor cause")
    state = _source_state(owner, run, source, receipt, assignment)
    rows = review["operations"]
    require(owner, isinstance(rows, list) and 1 <= len(rows) <= 3
            and len({row["boundary"] for row in rows}) == len(rows), "helper qualification operations are invalid")
    observations = []
    for entry in rows:
        require(owner, set(entry) == {"boundary", "observation_path", "observation_sha256", "helpers"},
                "helper operation review entry is invalid")
        reference, observation = _reference(owner, run, Path(entry["observation_path"]), "evidence")
        require(owner, reference["sha256"] == entry["observation_sha256"], "native operation observation changed")
        observations.append({"observation": reference, **_operation(owner, run, entry, observation, assignment, state, receipt["review"]["files"])})
    require(owner, value["operations"] == observations, "helper qualification postconditions changed")
    return value, event


def qualify(owner, run, execution, dispatch_id, review_path, session):
    """Observe an actual repaired native boundary; never execute it or complete repair."""
    import workflow_execution as engine
    import workflow_support_revision as support
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_reconcile import observe_worker_repair, recovery_path
    run = Path(run).absolute()
    execution = owner._feature_id(execution)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        run_record, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        reference, review = _reference(owner, run, Path(review_path).absolute(), "context")
        _review(owner, review, {"schema", "execution_id", "wave_id", "task_id", "dispatch_id", "source_operation",
                               "source_boundary", "operations", "code_review", "security_review"}, REVIEW)
        require(owner, review["execution_id"] == execution and review["dispatch_id"] == dispatch_id,
                "helper qualification review names another dispatch")
        path = _qualified_path(owner, run, execution, dispatch_id)
        if path.exists() or path.is_symlink():
            value, _ = _verify_qualification(owner, run, execution, dispatch_id)
            require(owner, value["review"] == reference, "helper qualification replay changed review")
            return {"status": "already_qualified", "qualification_id": value["qualification_id"],
                    "qualification_path": str(path.relative_to(run))}
        key = execution, review["wave_id"], review["task_id"]
        assignment = read(engine.assignment_path(run, *key))
        selected = support._selected_revision(run, assignment)
        require(owner, selected is not None and selected[0].get("kind") in {"stopped-cohort", "stopped-baseline"},
                "helper qualification requires its published stopped cohort")
        selected_revision = _selection(selected[0])
        receipt, _issuer, selected_assignment, _selected = _selected_member(owner, run, execution, selected_revision)
        require(owner, selected_assignment == assignment, "helper qualification changed its selected assignment")
        authority, event = _source_authority(owner, run, execution, dispatch_id,
                                              receipt["adoption_authority"]["classification_id"], active=True)
        require(owner, receipt["adoption_authority"] == authority
                and receipt["blocked_receipt_sha256"] == authority["worker_result_receipt_sha256"],
                "only the counted donor anchor can qualify its native helper boundary")
        observed = observe_worker_repair(run, *key)
        recovery = observed["repair_authority"]
        require(owner, recovery.get("kind") is None and recovery.get("dispatch_id") == dispatch_id
                and recovery.get("classification") == "VALIDATION_DEFECT",
                "helper donor must use its own original counted recovery")
        state = read(engine.task_path(run, *key))
        approval = recovery_path(run, execution, key[2], receipt["prior_state"]["attempt"], run_record["coordinator_session_sha256"])
        source = {"authority": authority, "event_sha256": digest(event), "cohort_id": receipt["cohort_id"],
                  "revision_id": receipt["revision_id"], "selected_revision": selected_revision,
                  "assignment_sha256": digest(assignment), "state": state,
                  "approval": {"path": str(approval.relative_to(run)), "sha256": digest(read(approval))},
                  "recovery_authority": recovery}
        _source_state(owner, run, source, receipt, assignment)
        require(owner, review["source_operation"] == event["operation"] and review["source_boundary"] == event["source_boundary"],
                "helper source operation differs from the original charged failure")
        rows = review["operations"]
        require(owner, isinstance(rows, list) and 1 <= len(rows) <= 3
                and all(isinstance(row, dict) and set(row) == {"boundary", "observation_path", "observation_sha256", "helpers"}
                        for row in rows) and len({row["boundary"] for row in rows}) == len(rows),
                "helper operation review requires distinct bounded native observations")
        operations = []
        for entry in rows:
            ref, native = _reference(owner, run, Path(entry["observation_path"]), "evidence")
            require(owner, ref["sha256"] == entry["observation_sha256"], "native observation hash changed")
            operations.append({"observation": ref, **_operation(owner, run, entry, native, assignment, state, receipt["review"]["files"])})
        value = _signed({"schema": QUALIFICATION, "run_dir": str(run), "execution_id": execution,
                         "dispatch_id": dispatch_id, "review": reference, "source": source, "operations": operations,
                         "coordinator_session_sha256": run_record["coordinator_session_sha256"]}, "qualification_id")
        require(owner, read(engine.task_path(run, *key)) == state and observe_worker_repair(run, *key) == observed,
                "native donor changed during helper qualification")
        owner._reject_sensitive(value)
        _put(owner, path, value)
        return {"status": "qualified", "qualification_id": value["qualification_id"],
                "qualification_path": str(path.relative_to(run))}


def _committed_completion(owner, run, execution, dispatch, completion, *, admitted=None):
    """Observe committed control once; historical coverage retains that exact proof."""
    root = owner._repair_root(run, execution)
    original = owner._read_json(root / "dispatches" / (dispatch + ".json"))
    expected = {**original, "status": "completed", "result": "succeeded",
                "verification_reference": completion["verification_reference"]}
    if admitted is not None:
        require(owner, isinstance(admitted, dict) and set(admitted) == {"kind", "path", "sha256", "attempt"}
                and admitted["kind"] in {"control", "resumption", "archive"} and _hash(admitted["sha256"])
                and admitted["attempt"] == expected, "captured source completion projection changed")
        path = Path(admitted["path"])
        require(owner, not path.is_absolute() and ".." not in path.parts
                and (admitted["kind"] == "control" and run / path == owner._control_path(run, execution)
                     or admitted["kind"] == "resumption" and (run / path).parent == root / "resumptions"
                     or admitted["kind"] == "archive" and (run / path).parent == root / "cursor-archives"),
                "captured source completion escaped its owner")
        if admitted["kind"] != "control":
            require(owner, digest(owner._read_json(run / path)) == admitted["sha256"],
                    "immutable committed source projection changed")
        return admitted
    control = owner._load_control(run, execution)
    candidates = []
    if expected in control["active_blocker"].get("attempts", []):
        candidates.append(("control", owner._control_path(run, execution), control))
    resumed = control.get("resumptions", {}).get(dispatch)
    if resumed is not None:
        record = owner._load_resumption(run, execution, resumed)
        if record["completed_attempt"] == expected:
            candidates.append(("resumption", root / "resumptions" / (resumed + ".json"), record))
    if not candidates:
        paths = list((root / "cursor-archives").glob("*.json"))
        require(owner, len(paths) <= 256, "source completion archive inventory exceeds its bound")
        for path in paths:
            record = owner._read_json(path)
            if (record.get("schema") == "agentic-sdlc/revalidation-archive-v1" and record.get("execution_id") == execution
                    and expected in record.get("blocker", {}).get("attempts", [])):
                candidates.append(("archive", path, record))
    require(owner, candidates, "source completion intent has not committed its exact completed attempt")
    kind, path, record = candidates[0]
    return {"kind": kind, "path": str(path.relative_to(run)), "sha256": digest(record), "attempt": expected}


def _completed_source(owner, run, source, *, admitted=None):
    require(owner, isinstance(source, dict) and set(source) == {
        "execution_id", "dispatch_id", "qualification_id", "completion_sha256"}
        and all(_hash(source[name]) for name in ("dispatch_id", "qualification_id", "completion_sha256")),
        "helper peer source identity is invalid")
    execution, dispatch = owner._feature_id(source["execution_id"]), source["dispatch_id"]
    value, event = _verify_qualification(owner, run, execution, dispatch)
    completion = owner._read_json(owner._repair_root(run, execution) / "completions" / (dispatch + ".json"))
    require(owner, value["qualification_id"] == source["qualification_id"]
            and completion.get("schema") == "agentic-sdlc/repair-completion-v1"
            and completion.get("execution_id") == execution and completion.get("dispatch_id") == dispatch
            and completion.get("result") == "succeeded" and completion.get("sha256") == source["completion_sha256"]
            == owner._digest({k: v for k, v in completion.items() if k != "sha256"})
            and completion.get("verification_reference") == str(_qualified_path(owner, run, execution, dispatch).relative_to(run)),
            "peer coverage requires exact successful source completion of native helper qualification")
    committed = _committed_completion(owner, run, execution, dispatch, completion, admitted=admitted)
    return value, event, committed


def _peer_classification(owner, peer, context, fingerprints, integration):
    failure = peer["failure"]
    derived = {"execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints", "event_id", "blocker_key"}
    require(owner, isinstance(failure, dict) and not derived.intersection(failure)
            and isinstance(failure.get("created_at"), str), "peer failure must leave owner identities derived")
    evidence = failure.get("evidence_digests")
    require(owner, isinstance(evidence, dict) and not {"worker_result", "helper_cohort"}.intersection(evidence),
            "peer failure cannot supply its owner evidence identities")
    event = owner.build_failure_event({**failure, "execution_id": peer["execution_id"], "phase": "sdlc-implement-plan",
        "execution_lifecycle": "active_task", "integration_commit": integration, "fingerprints": fingerprints,
        "evidence_digests": {**evidence, "worker_result": "sha256:" + context["worker_result_receipt_sha256"],
                             "helper_cohort": "sha256:" + owner._digest(context)}})
    diagnosis = peer["diagnosis"]
    if diagnosis is not None:
        require(owner, isinstance(diagnosis, dict) and not {"execution_id", "event_id", "blocker_key", "diagnosis_id"}.intersection(diagnosis)
                and isinstance(diagnosis.get("created_at"), str), "peer diagnosis must leave owner identities derived")
        diagnosis = owner.build_diagnosis({**diagnosis, "execution_id": event["execution_id"], "event_id": event["event_id"],
                                           "blocker_key": event["blocker_key"]}, event)
    classification = owner._classification_from(event, diagnosis)
    require(owner, classification.get("classification") == "VALIDATION_DEFECT" and classification.get("status") == "routed"
            and classification.get("next_recommended_skill") == "sdlc-validate-codes"
            and classification.get("corrective_mode") is None and classification.get("confidence") in {"proven", "high_confidence"},
            "peer cause is not independently classified as a proven helper validation defect")
    return event, diagnosis, classification


def _context(receipt, old, new, selected_receipt):
    return {"cohort_id": receipt["cohort_id"], "revision_id": receipt["revision_id"],
            "selected_revision": _selection(selected_receipt),
            "assignment_digest": new["assignment_digest"], "old_assignment_digest": old["assignment_digest"],
            "basis_sha256": new["basis_sha256"], "old_basis_sha256": old["basis_sha256"],
            "worker_result_receipt_sha256": receipt["blocked_receipt_sha256"]}


def _verify_member(owner, run, member, sources, *, current=False):
    import workflow_execution as engine
    from workflow_support_revision import stopped_revision_context
    peer = member["review"]
    receipt, old, new, selected = _selected_member(owner, run, peer["execution_id"], member["context"]["selected_revision"])
    require(owner, _context(receipt, old, new, selected) == member["context"]
            and peer["worker_result_receipt_sha256"] == receipt["blocked_receipt_sha256"]
            and peer["wave_id"] == new["wave_id"] and peer["task_id"] == new["task_id"]
            and member["candidate_sha256"] == digest(selected["candidate"])
            and member["prior_state_sha256"] == digest(receipt["prior_state"])
            and member["termination_sha256"] == receipt["termination_sha256"], "helper peer stopped ownership changed")
    actual = _peer_classification(owner, peer, member["context"], member["fingerprints"], member["integration_commit"])
    require(owner, actual == (member["event"], member["diagnosis"], member["classification"]),
            "helper peer pure classification changed")
    selected = peer["source_qualification_ids"]
    require(owner, isinstance(selected, list) and 1 <= len(selected) <= 32 and len(set(selected)) == len(selected)
            and all(identity in sources for identity in selected) and peer["boundary"] in BOUNDARIES,
            "helper peer source selection is invalid")
    delta = {}
    for identity in selected:
        qualification, event, _committed = sources[identity]
        require(owner, qualification["source"]["cohort_id"] == member["context"]["cohort_id"],
                "helper peer source belongs to another published cohort")
        operations = [row for row in qualification["operations"] if row["boundary"] == peer["boundary"]]
        require(owner, len(operations) == 1 and event["blocker_key"] == member["event"]["blocker_key"],
                "peer coverage cannot reuse another failed issue or helper boundary")
        for name, change in operations[0]["helper_delta"].items():
            require(owner, name not in delta or delta[name] == change, "peer sources disagree on the repaired helper bytes")
            delta[name] = change
    require(owner, _helpers(owner, peer["helpers"], receipt["review"]["files"]) == delta,
            "peer causal coverage differs from its exact adopted helper correction")
    if current:
        state = read(engine.task_path(run, peer["execution_id"], peer["wave_id"], peer["task_id"]))
        stopped_revision_context(run, new, state)
        require(owner, owner._current_fingerprints(run, peer["execution_id"]) == member["fingerprints"]
                and engine._load_coordinator(run, peer["execution_id"])["integration_head"] == member["integration_commit"],
                "helper peer checkpoint changed")
    return receipt, old, new


def _load_coverage(owner, run, identity, *, published=True):
    require(owner, _hash(identity), "helper peer coverage identity is invalid")
    path = _coverage_path(run, identity)
    value = read(path)
    _verify_signed(owner, value, COVERAGE, "coverage_id")
    require(owner, value["coverage_id"] == identity and value.get("run_dir") == str(run)
            and set(value) == {"schema", "run_dir", "review", "cohort_id", "coordinator_session_sha256", "sources",
                               "members", "source_commitments", "coverage_id", "sha256"}, "helper peer coverage ownership changed")
    if published:
        require(owner, read(path.with_suffix(".published.json")) == {"coverage_sha256": value["sha256"]},
                "helper peer coverage publication is incomplete")
    review = _referenced(owner, run, value["review"], "context")
    _review(owner, review, {"schema", "cohort_id", "sources", "peers", "code_review", "security_review"}, PEER_REVIEW)
    require(owner, review["cohort_id"] == value["cohort_id"] and review["sources"] == value["sources"]
            and isinstance(value["sources"], list) and 1 <= len(value["sources"]) <= 32
            and isinstance(value["members"], list) and 1 <= len(value["members"]) <= 64
            and review["peers"] == [member["review"] for member in value["members"]],
            "helper peer reviewed membership changed")
    require(owner, isinstance(value["source_commitments"], dict)
            and set(value["source_commitments"]) == {row["qualification_id"] for row in value["sources"]},
            "helper peer committed source inventory changed")
    sources = {row["qualification_id"]: _completed_source(owner, run, row,
                admitted=value["source_commitments"][row["qualification_id"]]) for row in value["sources"]}
    require(owner, len(sources) == len(value["sources"]), "helper peer source is duplicated")
    for member in value["members"]:
        require(owner, member["context"]["cohort_id"] == value["cohort_id"], "helper peer belongs to another cohort")
        _verify_member(owner, run, member, sources)
    return value, sources


def publish(owner, run, review_path, session):
    """Freeze explicit peer causes under existing successfully qualified charges."""
    import workflow_execution as engine
    from workflow_support_revision import stopped_revision_context
    from workflow_objectives import authorize_coordinator, check_dispatch
    run = Path(run).absolute()
    with lock(run.parent), ExitStack() as locks:
        run_record, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        reference, review = _reference(owner, run, Path(review_path).absolute(), "context")
        _review(owner, review, {"schema", "cohort_id", "sources", "peers", "code_review", "security_review"}, PEER_REVIEW)
        require(owner, _hash(review["cohort_id"]) and isinstance(review["sources"], list) and 1 <= len(review["sources"]) <= 32
                and isinstance(review["peers"], list) and 1 <= len(review["peers"]) <= 64,
                "helper peer review exceeds its bounded scope")
        for peer in review["peers"]:
            require(owner, isinstance(peer, dict) and set(peer) == {"execution_id", "wave_id", "task_id",
                "worker_result_receipt_sha256", "boundary", "helpers", "source_qualification_ids", "failure", "diagnosis"},
                "helper peer entry is invalid")
        executions = {owner._feature_id(row["execution_id"]) for row in review["sources"] + review["peers"]}
        for execution in sorted(executions):
            locks.enter_context(lock(engine.execution_dir(run, execution)))
            locks.enter_context(owner._transition_lock(run, execution))
        # The immutable review selects at most one publication, even after claim.
        for path in (run / "repairs/helper-peers/coverages").glob("*.json"):
            if path.name.endswith(".published.json"):
                continue
            existing = read(path)
            if existing.get("review") == reference:
                published = path.with_suffix(".published.json").exists()
                value, sources = _load_coverage(owner, run, existing["coverage_id"], published=published)
                require(owner, value["coordinator_session_sha256"] == run_record["coordinator_session_sha256"],
                        "helper peer replay belongs to another coordinator")
                if not published:
                    for member in value["members"]:
                        _verify_member(owner, run, member, sources, current=True)
                    _publish_coverage(owner, run, value)
                return {"status": "already_published" if published else "published", "coverage_id": value["coverage_id"],
                        "coverage_path": str(path.relative_to(run)), "members": len(value["members"])}
        sources = {row["qualification_id"]: _completed_source(owner, run, row) for row in review["sources"]}
        require(owner, len(sources) == len(review["sources"]), "helper peer source is duplicated")
        members, keys = [], set()
        for peer in review["peers"]:
            key = peer["execution_id"], peer["wave_id"], peer["task_id"]
            require(owner, key not in keys, "helper peer target is duplicated")
            keys.add(key)
            assignment = read(engine.assignment_path(run, *key))
            state = read(engine.task_path(run, *key))
            observed = stopped_revision_context(run, assignment, state)
            receipt, old, selected_assignment, selected = _selected_member(owner, run, key[0], _selection(observed["receipt"]))
            require(owner, selected_assignment == assignment and old == observed["old_assignment"],
                    "helper peer selected stopped assignment changed")
            require(owner, receipt["cohort_id"] == review["cohort_id"]
                    and receipt["blocked_receipt_sha256"] == peer["worker_result_receipt_sha256"]
                    and run_record["coordinator_session_sha256"] == receipt["coordinator_session_hash"],
                    "helper peer review does not bind its exact stopped result")
            context = _context(receipt, old, assignment, selected)
            fingerprints = owner._current_fingerprints(run, key[0])
            require(owner, fingerprints.get("basis") == "sha256:" + assignment["basis_sha256"],
                    "helper peer checkpoint has not adopted its current basis")
            integration = engine._load_coordinator(run, key[0])["integration_head"]
            event, diagnosis, classification = _peer_classification(owner, peer, context, fingerprints, integration)
            member = {"review": peer, "context": context, "fingerprints": fingerprints, "integration_commit": integration,
                      "candidate_sha256": digest(selected["candidate"]), "prior_state_sha256": digest(receipt["prior_state"]),
                      "termination_sha256": receipt["termination_sha256"], "event": event,
                      "diagnosis": diagnosis, "classification": classification}
            _verify_member(owner, run, member, sources, current=True)
            members.append(member)
        value = _signed({"schema": COVERAGE, "run_dir": str(run), "review": reference, "cohort_id": review["cohort_id"],
                         "coordinator_session_sha256": run_record["coordinator_session_sha256"],
                         "sources": review["sources"], "source_commitments": {key: row[2] for key, row in sources.items()},
                         "members": members}, "coverage_id")
        owner._reject_sensitive(value)
        path = _publish_coverage(owner, run, value)
        return {"status": "published", "coverage_id": value["coverage_id"], "coverage_path": str(path.relative_to(run)),
                "members": len(members)}


def _index_value(value, member):
    return {"schema": INDEX, "coverage_id": value["coverage_id"], "coverage_sha256": value["sha256"],
            "execution_id": member["review"]["execution_id"],
            "worker_result_receipt_sha256": member["review"]["worker_result_receipt_sha256"]}


def _publish_coverage(owner, run, value):
    """Finish only absent or exact owner-produced projection records."""
    path = _coverage_path(run, value["coverage_id"])
    indices = [(_index(owner, run, member["review"]["execution_id"], member["review"]["worker_result_receipt_sha256"]),
                _index_value(value, member)) for member in value["members"]]
    for index, record in indices:
        if index.exists() or index.is_symlink():
            require(owner, read(index) == record, "helper peer result already has another causal publication")
    _put(owner, path, value)
    for index, record in indices:
        _put(owner, index, record)
    _put(owner, path.with_suffix(".published.json"), {"coverage_sha256": value["sha256"]})
    return path


def _authority(value, member, assignment):
    return {"kind": "helper-peer-coverage", "coverage_id": value["coverage_id"], "coverage_sha256": value["sha256"],
            "cohort_id": value["cohort_id"], "revision_id": member["context"]["revision_id"],
            "assignment_digest": assignment["assignment_digest"], "attempt": member["prior_attempt"],
            "peer_event_id": member["event"]["event_id"],
            "peer_diagnosis_id": member["diagnosis"]["diagnosis_id"] if member["diagnosis"] else None,
            "classification": "VALIDATION_DEFECT", "corrective_mode": None,
            "integration_commit": member["integration_commit"], "fingerprints": member["fingerprints"],
            "worker_result_receipt_sha256": member["review"]["worker_result_receipt_sha256"],
            "source_dispatches": [row for row in value["sources"]
                                  if row["qualification_id"] in member["review"]["source_qualification_ids"]]}


def authority(owner, run, execution, receipt_sha256, integration_commit):
    """Bounded projection: exact evidence and ownership, never candidate Git scans.

    Recovery's caller independently verifies pending_context before authorization
    and claim. A later observation binds the exact admitted recovery approval.
    """
    import workflow_execution as engine
    import workflow_support_revision as support
    from workflow_objectives import _current_run
    from workflow_reconcile import recovery_path
    run = Path(run).absolute()
    index = _index(owner, run, execution, receipt_sha256)
    if not index.exists() and not index.is_symlink():
        return None
    selected = read(index)
    value, _sources = _load_coverage(owner, run, selected.get("coverage_id"))
    matches = [row for row in value["members"] if row["review"]["execution_id"] == execution
               and row["review"]["worker_result_receipt_sha256"] == receipt_sha256]
    require(owner, len(matches) == 1 and selected == _index_value(value, matches[0]), "helper peer index identity changed")
    member = matches[0]
    receipt, _old, assignment, selected_receipt = _selected_member(owner, run, execution, member["context"]["selected_revision"])
    prior = receipt["prior_state"]
    result = _authority(value, {**member, "prior_attempt": prior["attempt"]}, assignment)
    key = execution, assignment["wave_id"], assignment["task_id"]
    current_owner = _current_run(run, owner="agentic-sdlc")
    require(owner, current_owner["coordinator_session_sha256"] == value["coordinator_session_sha256"]
            and member["integration_commit"] == integration_commit
            and read(support._pointer(run, *key)) == _selected_pointer(selected_receipt)
            and read(run / "objective-impact/execution" / (execution + ".json")) == {
                "schema": "workflow/execution-basis-pointer-v2", "path": f"bases/{execution}/{assignment['basis_sha256']}.json",
                "sha256": assignment["basis_sha256"]}, "helper peer selected target changed")
    state = read(engine.task_path(run, *key))
    engine._validate_task_liveness(state)
    if state == _pending_state(selected_receipt):
        return result
    require(owner, state.get("status") in {"running", "finished"} and state.get("attempt") == prior["attempt"] + 1
            and state.get("worker_session_hash") not in prior["worker_session_hash_history"]
            and state.get("worker_session_hash_history") == prior["worker_session_hash_history"] + [state["worker_session_hash"]],
            "helper peer authority does not cover this worker attempt")
    approval = read(recovery_path(run, execution, key[2], prior["attempt"], value["coordinator_session_sha256"]))
    require(owner, approval.get("repair_authority") == result and approval.get("assignment_digest") == assignment["assignment_digest"]
            and approval.get("attempt") == prior["attempt"] and approval.get("next_worker_session_hash") == state["worker_session_hash"]
            and approval.get("prior_worker_session_hash") == prior["worker_session_hash"]
            and approval.get("coordinator_session_hash") == value["coordinator_session_sha256"]
            and approval.get("worker_result_receipt_sha256") == receipt_sha256
            and approval.get("termination_path") == receipt["termination_path"]
            and approval.get("termination_sha256") == receipt["termination_sha256"],
            "claimed helper peer lost its exact ordinary authorization")
    return result
