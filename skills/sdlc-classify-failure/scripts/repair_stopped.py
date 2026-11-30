"""Typed diagnostic intake for reviewed helpers and worker-owned test defects.

Immutable observations grant no worker or installation authority. Current proof
is checked separately at each admission boundary; historical replay is read-only.
"""
from contextvars import ContextVar
from pathlib import Path
import re

import repair_recurrence as bounded


SCHEMA = "agentic-sdlc/stopped-failure-v1"
KINDS = {"reviewed-helper": "VALIDATION_DEFECT", "candidate-test": "TEST_DEFECT"}
_READING = ContextVar("stopped_failure_reads", default=())


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"sha256", "kind"}
            and re.fullmatch(r"[0-9a-f]{64}", str(value["sha256"])) is not None
            and value["kind"] in KINDS, "stopped failure reference is invalid")
    return dict(value)


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "stopped-failures" / (identity + ".json")


def _parameters(owner, run, kind, review_path, files):
    from workflow_state import digest
    require(owner, kind in KINDS, "stopped failure kind is invalid")
    if kind == "reviewed-helper":
        require(owner, review_path is not None and files is None,
                "reviewed helper intake requires only its exact review")
        path = Path(review_path).absolute()
        require(owner, path.is_relative_to(run / "context"), "helper review must belong to run context")
        review = bounded.private_json(owner, run, str(path.relative_to(run)), {"context"})
        return {"helper_review": {"reference": str(path.relative_to(run)), "sha256": digest(review)},
                "files": None}
    require(owner, review_path is None and isinstance(files, list) and 1 <= len(files) <= 32
            and all(isinstance(name, str) and 0 < len(name) <= 1024 for name in files)
            and len(set(files)) == len(files), "candidate test intake requires bounded exact file paths")
    return {"helper_review": None, "files": sorted(files)}


def historical(owner, run, event):
    from workflow_state import read, digest
    from workflow_worker_results import read_receipt
    ref = reference(owner, event["stopped_failure"])
    key = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8,
            "stopped failure proof cycle or depth exceeded")
    token = _READING.set((*stack, key))
    try:
        proof = read(_path(owner, run, event["execution_id"], ref["sha256"]))
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof.get("schema") == SCHEMA
                and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"]
                and proof["kind"] == ref["kind"] and event["proposed_classification"] == KINDS[ref["kind"]],
                "stopped failure immutable identity changed")
        observation = owner.build_failure_event({k: v for k, v in event.items() if k != "stopped_failure"})
        require(owner, observation == proof["observation"], "stopped failure observation changed")
        parameters = proof["parameters"]
        review = parameters["helper_review"]
        if review:
            value = bounded.private_json(owner, run, review["reference"], {"context"})
            require(owner, digest(value) == review["sha256"], "stopped helper review changed")
        assignment, state, stopped = proof["assignment"], proof["state"], proof["stopped_context"]
        owner._workflow_engine()._validate_assignment_record(assignment)
        _, receipt = read_receipt(assignment, state)
        require(owner, all(stopped[name] == assignment[name] for name in
                ("run_dir", "execution_id", "wave_id", "task_id", "assignment_digest", "basis_sha256"))
                and assignment["run_dir"] == str(run) and assignment["execution_id"] == event["execution_id"]
                and digest(state) == stopped["state_sha256"]
                and receipt["worker_result"]["status"] == "blocked"
                and receipt["receipt_sha256"] == stopped["worker_result_receipt_sha256"]
                and event["evidence_digests"]["worker_result"] == "sha256:" + receipt["receipt_sha256"]
                and event["evidence_digests"]["stopped_context"] == "sha256:" + digest(stopped)
                and stopped["helper_review"] == review,
                "stopped failure receipt provenance changed")
        candidate = proof["candidate_test"]
        require(owner, (candidate is None) == (ref["kind"] == "reviewed-helper"),
                "stopped failure candidate type changed")
        if candidate is not None:
            require(owner, event["evidence_digests"]["candidate_test"] == "sha256:" + digest(candidate)
                    and candidate["stopped_context"] == stopped
                    and sorted(candidate["files"]) == parameters["files"],
                    "candidate test historical binding changed")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    """Recheck exact stopped observation and preserved pending context."""
    parent = proof["parent_control"]
    path = owner._control_path(run, event["execution_id"])
    control = owner._load_control(run, event["execution_id"]) if path.exists() else None
    if control is not None and control["current_event_id"] == event["event_id"]:
        if parent is not None and parent["status"] == "remediating":
            require(owner, len(control["suspended_repairs"]) == len(parent["suspended_repairs"]) + 1
                    and control["suspended_repairs"][:-1] == parent["suspended_repairs"],
                    "stopped failure parent chain changed")
            row = owner._load_suspension(run, event["execution_id"], control["suspended_repairs"][-1])
            require(owner, row["context"] == {name: parent[name] for name in owner.REPAIR_CONTEXT_FIELDS}
                    and row["interruption_event_id"] == event["event_id"], "stopped failure parent changed")
        if parent is not None:
            require(owner, all(row in control["invalidations"] for row in parent["invalidations"]),
                    "stopped failure lost prior obligations")
    else:
        require(owner, control == parent, "stopped failure capture context is stale")
    params = proof["parameters"]
    review = params["helper_review"]
    context = owner._worker_failure_context(run, event["execution_id"],
        proof["stopped_context"]["worker_result_receipt_sha256"],
        wave_id=proof["assignment"]["wave_id"], task_id=proof["assignment"]["task_id"],
        recurrence_context={"review_path": run / review["reference"] if review else None,
                            "admitted": proof["stopped_context"]})
    if proof["kind"] == "candidate-test":
        from workflow_candidate_tests import candidate_test_context
        from workflow_transition import runtime_session_identity
        candidate_test_context(run, event["execution_id"], context["assignment"],
            proof["stopped_context"]["worker_result_receipt_sha256"], runtime_session_identity(),
            params["files"], admitted=proof["candidate_test"])
    return context


def capture(owner, run, execution, wave, task, receipt_sha256, payload, *, kind, review_path=None, files=None):
    from workflow_state import digest
    execution, run = owner._feature_id(execution), run.absolute()
    bounded.validate_input(owner, payload)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        parameters = _parameters(owner, run, kind, review_path, files)
        identity = owner._digest({"input": payload, "parameters": parameters, "kind": kind,
                                 "execution": execution, "wave": wave, "task": task, "receipt": receipt_sha256})
        publication = owner._repair_root(run, execution) / "stopped-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"capture_sha256": identity, "event_id": event["event_id"]}
                    and proof["capture_sha256"] == identity, "stopped failure replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        review = parameters["helper_review"]
        context = owner._worker_failure_context(run, execution, receipt_sha256, wave_id=wave, task_id=task,
            recurrence_context={"review_path": run / review["reference"] if review else None})
        candidate_test = None
        if kind == "candidate-test":
            from workflow_candidate_tests import candidate_test_context
            from workflow_transition import runtime_session_identity
            candidate_test = candidate_test_context(run, execution, context["assignment"], receipt_sha256,
                runtime_session_identity(), parameters["files"])
        candidate = dict(payload)
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"stopped_context", "candidate_test", "helper_qualification", "helper_delta"} & evidence.keys(),
                "caller cannot supply derived stopped evidence")
        for key, value in context["binding"].items():
            if key == "worker_result":
                require(owner, key not in evidence or evidence[key] == value, "stopped receipt alias denied")
                evidence[key] = value
            else:
                require(owner, key not in candidate or candidate[key] == value, "stopped context alias denied")
                candidate[key] = value
        evidence["stopped_context"] = "sha256:" + digest(context["stopped_context"])
        if candidate_test is not None:
            evidence["candidate_test"] = "sha256:" + digest(candidate_test)
        candidate["evidence_digests"] = evidence
        observation = owner.build_failure_event(candidate)
        require(owner, observation["cause_status"] in {"proven", "high_confidence"}
                and observation["proposed_classification"] == KINDS[kind], "stopped capture requires exact proven cause")
        control_path = owner._control_path(run, execution)
        control = owner._load_control(run, execution) if control_path.exists() else None
        if control is not None:
            old_event = owner._load_event(run, execution, control["current_event_id"])
            if old_event.get("stopped_failure"):
                old_proof = historical(owner, run, old_event)
                if old_proof["capture_sha256"] == identity:
                    current(owner, run, old_event, old_proof)
                    result = owner._record_failure_event_unlocked(run, old_event, worker_context=context,
                                                                 stopped_proof=old_proof)
                    owner._store_immutable(publication, {"capture_sha256": identity, "event_id": old_event["event_id"]},
                                           "stopped failure publication")
                    return result
            require(owner, control["status"] != "remediating"
                    or control["active_blocker"]["blocker_key"] != observation["blocker_key"],
                    "pending same issue cannot be replaced by new intake")
            require(owner, control["active_blocker"]["blocker_key"] == observation["blocker_key"]
                    or bool(observation["independent_blocker_evidence"]), "independent stopped cause needs evidence")
            for suspended in control["suspended_repairs"]:
                require(owner, owner._load_suspension(run, execution, suspended)["context"]["active_blocker"]
                        ["blocker_key"] != observation["blocker_key"], "suspended issue requires its typed recurrence owner")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "kind": kind,
                 "capture_sha256": identity, "input_sha256": owner._digest(payload), "parameters": parameters,
                 "observation": observation, "parent_control": control,
                 "stopped_context": context["stopped_context"], "candidate_test": candidate_test,
                 "assignment": context["assignment"], "state": context["worker_state"]}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["stopped_failure"] = {"kind": kind, "sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        if control is not None and control["active_blocker"]["blocker_key"] != event["blocker_key"]:
            owner._prepare_suspension(run, control, event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "stopped failure proof")
        result = owner._record_failure_event_unlocked(run, candidate, worker_context=context, stopped_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]},
                               "stopped failure publication")
        return result
