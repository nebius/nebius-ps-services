"""Diagnostic intake at the quiescent boundary after a sealed source revision.

This owner never adopts helpers, issues readiness, edits a plan or admits a worker.
"""
from contextvars import ContextVar
import hashlib
from pathlib import Path
import re

import repair_recurrence as bounded


SCHEMA = "agentic-sdlc/post-source-failure-v1"
OBSERVATION = "agentic-sdlc/post-source-observation-v1"
KINDS = {"owner-gap", "inventory-capacity"}
_READING = ContextVar("post_source_reads", default=())
_MESSAGES = {"readiness input file inventory exceeds its bound", "readiness traversal exceeds its bound"}


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"kind", "sha256"}
            and value["kind"] in KINDS and re.fullmatch(r"[0-9a-f]{64}", str(value["sha256"])),
            "post-source reference is invalid")
    return dict(value)


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "post-source-failures" / (identity + ".json")


def _relative(owner, run, path, roots):
    path = Path(path).absolute()
    require(owner, path.is_relative_to(run) and ".." not in path.parts,
            "post-source evidence escaped its run")
    relative = path.relative_to(run)
    require(owner, relative.parts and relative.parts[0] in roots,
            "post-source evidence escaped its private owner")
    return relative.as_posix()


def observation(owner, run, path):
    """Retain actual failed CLI evidence; capture-time identity is not an attestation."""
    from workflow_state import digest
    from project_specs_lib.source_bundle import read_source
    name = _relative(owner, run, path, {"context"})
    value = bounded.private_json(owner, run, name, {"context"})
    owner._reject_sensitive(value)
    require(owner, set(value) == {"schema", "command", "exit_code", "result", "readiness_sha256", "plan_sha256"}
            and value["schema"] == OBSERVATION and type(value["exit_code"]) is int
            and value["exit_code"] == 1, "post-source observation requires a failed invocation")
    result = value["result"]
    require(owner, isinstance(result, dict) and set(result) == {"code", "message", "status"}
            and result["code"] == "READINESS_INVALID" and result["status"] == "error"
            and result["message"] in _MESSAGES, "post-source observation is not a bounded inventory refusal")
    command = value["command"]
    checker = Path(__file__).resolve().parents[2] / "worktree/scripts/workflow_transition.py"
    require(owner, isinstance(command, list) and len(command) == 10
            and all(isinstance(x, str) and 0 < len(x) <= 4096 for x in command)
            and Path(command[0]).is_absolute() and ".." not in Path(command[0]).parts
            and command[1:5] == ["-B", str(checker), "steering-inputs", "--run-dir"]
            and command[5] == str(run) and command[6] == "--execution" and command[8] == "--plan",
            "post-source observation must identify the canonical steering read")
    relative = _relative(owner, run, command[9], {"plans"})
    require(owner, all(re.fullmatch(r"[0-9a-f]{64}", str(value[key])) for key in ("readiness_sha256", "plan_sha256"))
            and hashlib.sha256(read_source(run, relative, limit=4 * 1024 * 1024)).hexdigest() == value["plan_sha256"],
            "post-source observation plan or capture identity changed")
    return {"reference": name, "sha256": digest(value), "value": value, "plan_path": relative}


def _bind_observation(owner, observed, context):
    tool = str(Path(__file__).resolve().parents[2] / "worktree/scripts/workflow_readiness.py")
    require(owner, observed["plan_path"] == context["plan_path"]
            and observed["value"]["command"][7] == context["execution_id"]
            and "sha256:" + observed["value"]["plan_sha256"] == context["fingerprints"]["plan"]
            and observed["value"]["readiness_sha256"] in {
                context["identities_before"].get(tool), context["identities"].get(tool)},
            "post-source failed observation is outside the sealed context")


def historical(owner, run, event):
    from workflow_state import read, digest
    from workflow_source_revision import verify_quiescent_source_context
    ref = reference(owner, event["post_source"])
    key = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8,
            "post-source proof cycle or depth exceeded")
    token = _READING.set((*stack, key))
    try:
        proof = read(_path(owner, run, event["execution_id"], ref["sha256"]))
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof.get("schema") == SCHEMA
                and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"]
                and proof["kind"] == ref["kind"], "post-source immutable identity changed")
        original = owner.build_failure_event({k: v for k, v in event.items() if k != "post_source"})
        require(owner, original == proof["observation"], "post-source event observation changed")
        context = proof["post_source_context"]
        verify_quiescent_source_context(run, event["execution_id"], context)
        require(owner, event["integration_commit"] == context["integration_commit"]
                and event["fingerprints"] == context["fingerprints"]
                and event["evidence_digests"]["post_source_context"] == "sha256:" + digest(context)
                and event["evidence_digests"]["steering_observation"] == "sha256:" + proof["validation"]["sha256"]
                and context["helper_review"] == proof["helper_review"], "post-source provenance changed")
        require(owner, observation(owner, run, run / proof["validation"]["reference"]) == proof["validation"],
                "post-source retained observation changed")
        _bind_observation(owner, proof["validation"], context)
        parent = proof["parent_control"]
        classification, dispatch = owner._pending_repair(run, event["execution_id"], parent)
        require(owner, classification["classification"] == "SPEC_GAP"
                and dispatch["dispatch_id"] == context["revision_id"]
                and classification["classification_id"] == context["authority"]["classification_id"],
                "post-source parent differs from its sealed source authority")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    from workflow_source_revision import quiescent_source_context
    from workflow_transition import runtime_session_identity
    parent = proof["parent_control"]
    control = owner._load_control(run, event["execution_id"])
    if control["current_event_id"] == event["event_id"]:
        require(owner, len(control["suspended_repairs"]) == len(parent["suspended_repairs"]) + 1
                and control["suspended_repairs"][:-1] == parent["suspended_repairs"],
                "post-source parent chain changed")
        frame = owner._load_suspension(run, event["execution_id"], control["suspended_repairs"][-1])
        require(owner, frame["context"] == {name: parent[name] for name in owner.REPAIR_CONTEXT_FIELDS}
                and frame["interruption_event_id"] == event["event_id"]
                and all(row in control["invalidations"] for row in parent["invalidations"]),
                "post-source parent or obligations changed")
    else:
        require(owner, control == parent, "post-source capture context is stale")
    review = proof["helper_review"]
    quiescent_source_context(run, event["execution_id"], runtime_session_identity(),
        helper_review=run / review["reference"] if review else None, admitted=proof["post_source_context"])
    require(owner, observation(owner, run, run / proof["validation"]["reference"]) == proof["validation"],
            "post-source observation changed before dispatch")


def capture(owner, run, execution, payload, observation_path, *, kind, helper_review=None):
    from workflow_state import digest
    from workflow_transition import runtime_session_identity
    from workflow_source_revision import quiescent_source_context
    execution, run = owner._feature_id(execution), run.absolute()
    bounded.validate_input(owner, payload)
    require(owner, kind in KINDS, "post-source repair kind is invalid")
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        validation = observation(owner, run, observation_path)
        review = None
        if helper_review is not None:
            name = _relative(owner, run, helper_review, {"context"})
            review = {"reference": name, "sha256": digest(bounded.private_json(owner, run, name, {"context"}))}
        identity = owner._digest({"input": payload, "validation": validation, "review": review,
                                  "execution": execution, "kind": kind})
        publication = owner._repair_root(run, execution) / "post-source-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"capture_sha256": identity, "event_id": event["event_id"]}
                    and proof["capture_sha256"] == identity, "post-source replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        control = owner._load_control(run, execution)
        old_event = owner._load_event(run, execution, control["current_event_id"])
        if old_event.get("post_source"):
            proof = historical(owner, run, old_event)
            if proof["capture_sha256"] == identity:
                result = owner._record_failure_event_unlocked(run, old_event, post_source_proof=proof)
                owner._store_immutable(publication, {"capture_sha256": identity, "event_id": old_event["event_id"]},
                                       "post-source publication")
                return result
        classification, dispatch = owner._pending_repair(run, execution, control)
        require(owner, classification["classification"] == "SPEC_GAP", "post-source failure requires immediate SPEC parent")
        context = quiescent_source_context(run, execution, runtime_session_identity(), helper_review=helper_review)
        require(owner, dispatch["dispatch_id"] == context["revision_id"]
                and classification["classification_id"] == context["authority"]["classification_id"],
                "post-source failure does not belong to the active sealed source repair")
        _bind_observation(owner, validation, context)
        candidate = dict(payload)
        operation = "capture-post-source-failure" if kind == "owner-gap" else "steering-inputs"
        binding = {"execution_id": execution, "execution_lifecycle": "post_source_revision",
                   "phase": "sdlc-auto-steering", "operation": operation,
                   "integration_commit": context["integration_commit"], "fingerprints": context["fingerprints"]}
        for key, value in binding.items():
            require(owner, key not in candidate or candidate[key] == value, "post-source binding alias denied")
            candidate[key] = value
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"post_source_context", "steering_observation", "worker_result"} & evidence.keys(),
                "caller cannot supply derived post-source evidence")
        evidence.update(post_source_context="sha256:" + digest(context),
                        steering_observation="sha256:" + validation["sha256"])
        candidate["evidence_digests"] = evidence
        observed = owner.build_failure_event(candidate)
        require(owner, observed["proposed_classification"] == "VALIDATION_DEFECT"
                and observed["cause_status"] in {"proven", "high_confidence"}
                and observed["blocker_key"] != control["active_blocker"]["blocker_key"]
                and bool(observed["independent_blocker_evidence"]), "post-source repair needs its distinct proven validation cause")
        for identity_ in control["suspended_repairs"]:
            require(owner, owner._load_suspension(run, execution, identity_)["context"]["active_blocker"]["blocker_key"]
                    != observed["blocker_key"], "suspended issue requires its recurrence owner")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "kind": kind,
                 "capture_sha256": identity, "input_sha256": owner._digest(payload), "observation": observed,
                 "parent_control": control, "post_source_context": context, "validation": validation,
                 "helper_review": review}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["post_source"] = {"kind": kind, "sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        owner._prepare_suspension(run, control, event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "post-source failure proof")
        result = owner._record_failure_event_unlocked(run, event, post_source_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]},
                               "post-source publication")
        return result
