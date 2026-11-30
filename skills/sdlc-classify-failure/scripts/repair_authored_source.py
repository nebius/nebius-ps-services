"""Counted amendment intake after source authoring and paired publication.

Observation and historical provenance never authorize product writes or sealing.
"""
from contextvars import ContextVar
import hashlib
from pathlib import Path
import re

import repair_recurrence as bounded


SCHEMA = "agentic-sdlc/authored-source-failure-v1"
OBSERVATION = "agentic-sdlc/authored-source-observation-v1"
_READING = ContextVar("authored_source_reads", default=())


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"sha256"}
            and re.fullmatch(r"[0-9a-f]{64}", str(value["sha256"])),
            "authored source reference is invalid")
    return dict(value)


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "authored-source-failures" / (identity + ".json")


def _relative(owner, run, path, roots):
    path = Path(path).absolute()
    require(owner, path.is_relative_to(run) and ".." not in path.parts,
            "authored source evidence escaped its run")
    relative = path.relative_to(run)
    require(owner, relative.parts and relative.parts[0] in roots,
            "authored source evidence escaped its private owner")
    return relative.as_posix()


def observation(owner, run, path, *, successful=False):
    """Read bounded actual producer evidence without interpreting arbitrary logs."""
    from workflow_state import digest
    name = _relative(owner, run, path, {"context"})
    value = bounded.private_json(owner, run, name, {"context"})
    owner._reject_sensitive(value)
    require(owner, set(value) == {"schema", "invocation", "report"} and value["schema"] == OBSERVATION,
            "authored validation observation schema is invalid")
    records = {}
    for key in ("invocation", "report"):
        row = value[key]
        require(owner, isinstance(row, dict) and set(row) == {"reference", "sha256"}
                and re.fullmatch(r"[0-9a-f]{64}", str(row["sha256"]))
                and _relative(owner, run, run / row["reference"], {"evidence"}) == row["reference"],
                "authored validation evidence reference is invalid")
        records[key] = bounded.private_json(owner, run, row["reference"], {"evidence"})
        require(owner, digest(records[key]) == row["sha256"], "authored validation evidence changed")
    invocation, report = records["invocation"], records["report"]
    command = invocation.get("command")
    require(owner, type(invocation.get("exit_code")) is int and invocation["exit_code"] == (0 if successful else 1)
            and invocation.get("json_output") == value["report"]["reference"]
            and isinstance(command, list) and len(command) == 7
            and all(isinstance(x, str) and 0 < len(x) <= 4096 for x in command)
            and command[1] == "-B" and command[3] == "--project-root" and command[5] == "--json-output"
            and command[6] == str(run / value["report"]["reference"]),
            "authored validation needs its exact original failed invocation")
    project, checker = Path(command[4]), Path(command[2])
    require(owner, project.is_absolute() and checker.is_absolute()
            and ".." not in project.parts and ".." not in checker.parts
            and checker.is_relative_to(project), "validation checker is outside its project")
    inputs = report.get("inputs")
    require(owner, report.get("status") == ("pass" if successful else "fail") and isinstance(report.get("errors"), list)
            and (len(report["errors"]) == 0 if successful else 1 <= len(report["errors"]) <= 128)
            and all(isinstance(x, str) and 0 < len(x) <= 4096 for x in report["errors"])
            and isinstance(inputs, dict) and 1 <= len(inputs) <= 16384,
            "authored validation report is not a bounded failed input inventory")
    for name_, sha in inputs.items():
        relative = Path(name_)
        require(owner, isinstance(name_, str) and not relative.is_absolute() and relative.parts
                and ".." not in relative.parts and relative.as_posix() == name_
                and re.fullmatch(r"[0-9a-f]{64}", str(sha)), "reported input identity is invalid")
    tools = {name_: sha for name_, sha in inputs.items() if Path(name_).parts[0] == "tools"}
    require(owner, 1 <= len(tools) <= 256 and str(checker.relative_to(project)) in tools,
            "validation report omits its project-owned checker inputs")
    return {"reference": name, "sha256": digest(value), "value": value,
            "project_root": str(project), "tool_inputs": tools, "inputs_sha256": digest(inputs)}


def verify_validation(owner, run, execution, classification_id, dispatch_id, observation_path):
    """Observe a fresh complete result; never execute the checker or grant effects."""
    from project_specs_lib.source_bundle import read_source
    from workflow_state import digest
    authority = owner.prepared_authored_source_authority(run, execution, classification_id,
                                                        dispatch_id, require_active=False)
    context, original = authority["authored_source_context"], authority["validation_observation"]
    observed = observation(owner, run, observation_path, successful=True)
    require(owner, observed["project_root"] == original["project_root"]
            and observed["tool_inputs"] == original["tool_inputs"], "amended validation changed its checker inputs")
    project = Path(observed["project_root"])
    coordinator = owner._workflow_engine()._load_coordinator(run, execution)
    require(owner, project == Path(coordinator["integration_worktree"]) / coordinator["project_scope"],
            "amended validation selected a foreign project")
    def evidence(observation_, key):
        return bounded.private_json(owner, run, observation_["value"][key]["reference"], {"evidence"})
    old_command, new_command = evidence(original, "invocation")["command"], evidence(observed, "invocation")["command"]
    require(owner, old_command[:6] == new_command[:6] and old_command[6] != new_command[6],
            "amended validation must rerun the original command with a distinct result path")
    old_inputs, inputs = evidence(original, "report")["inputs"], evidence(observed, "report")["inputs"]
    require(owner, context["obsolete_manifest"] in old_inputs
            and inputs.keys() == old_inputs.keys() - {context["obsolete_manifest"]},
            "amended validation dropped or added an unreviewed input")
    total = 0
    for name, sha in inputs.items():
        raw = read_source(project, name, limit=16 * 1024 * 1024)
        total += len(raw)
        require(owner, total <= 256 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == sha,
                "amended validation did not observe current project bytes")
    result = {"schema": "agentic-sdlc/authored-source-validation-v1", "execution_id": execution,
              "classification_id": classification_id, "dispatch_id": dispatch_id,
              "original_observation_sha256": original["sha256"], "observation": observed,
              "authored_source_context_sha256": digest(context)}
    owner._bounded_record(result)
    return result


def _live_observation(owner, run, observed, context):
    from project_specs_lib.source_bundle import read_source
    from workflow_state import digest
    project = Path(observed["project_root"])
    coordinator = owner._workflow_engine()._load_coordinator(run, context["execution_id"])
    require(owner, project == Path(coordinator["integration_worktree"]) / coordinator["project_scope"],
            "validation report belongs to a foreign integration project")
    report = bounded.private_json(owner, run, observed["value"]["report"]["reference"], {"evidence"})
    require(owner, digest(report["inputs"]) == observed["inputs_sha256"], "reported source inventory changed")
    for name, row in context["authored_files"].items():
        require(owner, report["inputs"].get(name) == row["sha256"],
                "failed validation did not observe the frozen authored source")
    total = 0
    for name, sha in observed["tool_inputs"].items():
        raw = read_source(project, name, limit=4 * 1024 * 1024)
        total += len(raw)
        require(owner, total <= 16 * 1024 * 1024 and hashlib.sha256(raw).hexdigest() == sha,
                "reported checker input changed before amendment admission")


def historical(owner, run, event):
    from workflow_state import read, digest
    ref = reference(owner, event["authored_source"])
    key = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8,
            "authored source proof cycle or depth exceeded")
    token = _READING.set((*stack, key))
    try:
        proof = read(_path(owner, run, event["execution_id"], ref["sha256"]))
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof.get("schema") == SCHEMA
                and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"],
                "authored source immutable identity changed")
        original = owner.build_failure_event({k: v for k, v in event.items() if k != "authored_source"})
        require(owner, original == proof["observation"], "authored source event observation changed")
        context = proof["authored_source_context"]
        require(owner, isinstance(context, dict) and context.get("schema") == "workflow/authored-source-context-v1"
                and context.get("execution_id") == event["execution_id"]
                and re.fullmatch(r"[0-9a-f]{64}", str(context.get("revision_id"))),
                "authored source context identity is invalid")
        prepared = read(run / "execution" / event["execution_id"] / "source-revisions"
                        / context["revision_id"] / "prepare.json")
        require(owner, prepared.get("sha256") == context["prepare_sha256"]
                and digest({k: v for k, v in prepared.items() if k != "sha256"}) == prepared["sha256"]
                and prepared["authority"] == context["authority"], "authored source prepare changed")
        require(owner, context["integration_commit"] == prepared["parent"]
                and context["fingerprints"] == prepared["authority"]["fingerprints"]
                and context["objective_sha256"] == prepared["objective_sha256"]
                and event["integration_commit"] == context["integration_commit"]
                and event["fingerprints"] == context["fingerprints"]
                and event["evidence_digests"]["authored_source_context"] == "sha256:" + digest(context)
                and event["evidence_digests"]["source_validation"] == "sha256:" + proof["validation"]["sha256"]
                and context["helper_review"] == proof["helper_review"]
                and context["amendment"] == proof["amendment"], "authored source event provenance changed")
        authority = owner.prepared_source_authority(run, event["execution_id"],
            context["authority"]["classification_id"], context["revision_id"], require_active=False)
        require(owner, authority == context["authority"], "authored source historical authority changed")
        require(owner, observation(owner, run, run / proof["validation"]["reference"]) == proof["validation"],
                "authored source retained validation changed")
        for row in (proof["helper_review"], proof["amendment"]):
            if row:
                require(owner, digest(bounded.private_json(owner, run, row["reference"], {"context"})) == row["sha256"],
                        "authored source declaration or helper review changed")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    from workflow_source_amendment import authored_source_context
    from workflow_transition import runtime_session_identity
    parent = proof["parent_control"]
    control = owner._load_control(run, event["execution_id"])
    if control["current_event_id"] == event["event_id"]:
        require(owner, len(control["suspended_repairs"]) == len(parent["suspended_repairs"]) + 1
                and control["suspended_repairs"][:-1] == parent["suspended_repairs"], "authored source parent chain changed")
        frame = owner._load_suspension(run, event["execution_id"], control["suspended_repairs"][-1])
        require(owner, frame["context"] == {name: parent[name] for name in owner.REPAIR_CONTEXT_FIELDS}
                and frame["interruption_event_id"] == event["event_id"]
                and all(row in control["invalidations"] for row in parent["invalidations"]),
                "authored source parent or obligations changed")
    else:
        require(owner, control == parent, "authored source capture context is stale")
    review = proof["helper_review"]
    authored_source_context(run, event["execution_id"], runtime_session_identity(), run / proof["amendment"]["reference"],
        helper_review=run / review["reference"] if review else None, admitted=proof["authored_source_context"])
    require(owner, observation(owner, run, run / proof["validation"]["reference"]) == proof["validation"],
            "authored source validation changed before dispatch")
    _live_observation(owner, run, proof["validation"], proof["authored_source_context"])


def capture(owner, run, execution, payload, observation_path, amendment_path, *, helper_review=None):
    from workflow_state import digest
    from workflow_transition import runtime_session_identity
    from workflow_source_amendment import authored_source_context
    execution, run = owner._feature_id(execution), run.absolute()
    bounded.validate_input(owner, payload)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        validation = observation(owner, run, observation_path)
        def private_reference(path):
            name = _relative(owner, run, path, {"context"})
            return {"reference": name, "sha256": digest(bounded.private_json(owner, run, name, {"context"}))}
        review = private_reference(helper_review) if helper_review is not None else None
        amendment = private_reference(amendment_path)
        identity = owner._digest({"input": payload, "validation": validation, "review": review,
                                  "amendment": amendment, "execution": execution})
        publication = owner._repair_root(run, execution) / "authored-source-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"capture_sha256": identity, "event_id": event["event_id"]}
                    and proof["capture_sha256"] == identity, "authored source replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        control = owner._load_control(run, execution)
        old_event = owner._load_event(run, execution, control["current_event_id"])
        if old_event.get("authored_source"):
            proof = historical(owner, run, old_event)
            if proof["capture_sha256"] == identity:
                result = owner._record_failure_event_unlocked(run, old_event, authored_source_proof=proof)
                owner._store_immutable(publication, {"capture_sha256": identity, "event_id": old_event["event_id"]},
                                       "authored source publication")
                return result
        classification, dispatch = owner._pending_repair(run, execution, control)
        require(owner, classification["classification"] == "SPEC_GAP", "authored failure requires immediate SPEC parent")
        context = authored_source_context(run, execution, runtime_session_identity(), amendment_path, helper_review=helper_review)
        require(owner, dispatch["dispatch_id"] == context["revision_id"]
                and classification["classification_id"] == context["authority"]["classification_id"],
                "authored failure does not belong to the active source revision")
        _live_observation(owner, run, validation, context)
        candidate = dict(payload)
        binding = {"execution_id": execution, "execution_lifecycle": "source_revision_pending",
                   "phase": "sdlc-validate-codes", "integration_commit": context["integration_commit"],
                   "fingerprints": context["fingerprints"]}
        for key, value in binding.items():
            require(owner, key not in candidate or candidate[key] == value, "authored source binding alias denied")
            candidate[key] = value
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"authored_source_context", "source_validation", "worker_result"} & evidence.keys(),
                "caller cannot supply derived authored evidence")
        evidence.update(authored_source_context="sha256:" + digest(context), source_validation="sha256:" + validation["sha256"])
        candidate["evidence_digests"] = evidence
        observed = owner.build_failure_event(candidate)
        require(owner, observed["proposed_classification"] == "VALIDATION_DEFECT"
                and observed["cause_status"] in {"proven", "high_confidence"}
                and observed["blocker_key"] != control["active_blocker"]["blocker_key"]
                and bool(observed["independent_blocker_evidence"]), "amendment needs its distinct proven validation cause")
        for identity_ in control["suspended_repairs"]:
            require(owner, owner._load_suspension(run, execution, identity_)["context"]["active_blocker"]["blocker_key"]
                    != observed["blocker_key"], "suspended issue requires its recurrence owner")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution,
                 "capture_sha256": identity, "input_sha256": owner._digest(payload), "observation": observed,
                 "parent_control": control, "authored_source_context": context, "validation": validation,
                 "helper_review": review, "amendment": amendment}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["authored_source"] = {"sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        owner._prepare_suspension(run, control, event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "authored source failure proof")
        result = owner._record_failure_event_unlocked(run, event, authored_source_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]},
                               "authored source publication")
        return result
