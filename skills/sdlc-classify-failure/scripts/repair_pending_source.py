"""Counted diagnostic intake for private drafts in a pending source revision.

Historical proof never authorizes publication, sealing or helper adoption.
The Worktree owner separately verifies quiescence and the prepared closure.
"""
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path
import re

import repair_recurrence as bounded


SCHEMA = "agentic-sdlc/pending-source-failure-v1"
OBSERVATION = "agentic-sdlc/pending-source-observation-v1"
KINDS = {"owner-gap", "draft-format"}
_READING = ContextVar("pending_source_reads", default=())


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"kind", "sha256"}
            and value["kind"] in KINDS and re.fullmatch(r"[0-9a-f]{64}", str(value["sha256"])),
            "pending source reference is invalid")
    return dict(value)


def _path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "pending-source-failures" / (identity + ".json")


def _relative(owner, run, path, roots):
    path = Path(path).absolute()
    require(owner, path.is_relative_to(run) and ".." not in path.parts,
            "pending source evidence escaped its run")
    relative = path.relative_to(run)
    require(owner, relative.parts and relative.parts[0] in roots,
            "pending source evidence escaped its private owner")
    return relative.as_posix()


def _checker_sha256():
    """Observe the checker at capture/admission, not its historical invocation."""
    from project_specs_lib.source_bundle import read_source
    catalog = Path(__file__).resolve().parents[2]
    return hashlib.sha256(read_source(catalog,
        "sdlc-create-design/scripts/check_design_markdown.py", limit=4 * 1024 * 1024)).hexdigest()


def observation(owner, run, path):
    """Bind the actual failed check and unchanged, separately retained draft."""
    from workflow_state import digest
    from project_specs_lib.source_bundle import read_source
    name = _relative(owner, run, path, {"context"})
    value = bounded.private_json(owner, run, name, {"context"})
    owner._reject_sensitive(value)
    require(owner, set(value) == {"schema", "candidate", "check", "check_index"}
            and value["schema"] == OBSERVATION
            and type(value["check_index"]) is int and 0 <= value["check_index"] < 32,
            "pending source observation schema is invalid")
    for key, roots in (("candidate", {"context"}), ("check", {"evidence"})):
        row = value[key]
        require(owner, isinstance(row, dict) and set(row) == {"reference", "sha256"}
                and re.fullmatch(r"[0-9a-f]{64}", str(row["sha256"]))
                and _relative(owner, run, run / row["reference"], roots) == row["reference"],
                "pending source observation reference is invalid")
    candidate = value["candidate"]
    require(owner, Path(candidate["reference"]).name == "design.md", "only a private design draft is admitted")
    raw = read_source(run, candidate["reference"], limit=4 * 1024 * 1024)
    require(owner, hashlib.sha256(raw).hexdigest() == candidate["sha256"], "retained draft changed")
    owner._reject_sensitive(raw.decode("utf-8"))
    check = bounded.private_json(owner, run, value["check"]["reference"], {"evidence"})
    require(owner, digest(check) == value["check"]["sha256"], "failed check evidence changed")
    checks = check.get("checks")
    require(owner, isinstance(checks, list) and value["check_index"] < len(checks) <= 32,
            "failed check inventory is invalid")
    row = checks[value["check_index"]]
    require(owner, isinstance(row, dict) and type(row.get("exit_code")) is int and row["exit_code"] == 1
            and isinstance(row.get("stdout"), str) and len(row["stdout"].encode()) <= 65536,
            "draft observation requires the original failed check")
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(owner, key not in value, "duplicate Markdown result field")
            value[key] = item
        return value
    result = json.loads(row["stdout"], object_pairs_hook=unique)
    violations = result.get("violations") if isinstance(result, dict) else None
    require(owner, isinstance(result, dict) and result.get("schema") == "sdlc/design-markdown-check-v1"
            and result.get("status") == "FAIL" and result.get("candidate_sha256") == candidate["sha256"]
            and isinstance(violations, list) and 1 <= len(violations) <= 128
            and all(isinstance(item, dict) and set(item) == {"line", "rule"}
                    and item["rule"] == "MD013" and type(item["line"]) is int
                    and 1 <= item["line"] <= len(raw.splitlines()) for item in violations),
            "only proven design prose line wrapping is admitted")
    command = row.get("command")
    checker = Path(__file__).resolve().parents[2] / "sdlc-create-design/scripts/check_design_markdown.py"
    require(owner, isinstance(command, list) and len(command) == 7 and all(isinstance(x, str) for x in command)
            and command[1:4] == ["-B", str(checker), "--candidate"]
            and command[4] == str(run / candidate["reference"]) and command[5] == "--project-root",
            "draft check must identify its canonical checker and candidate")
    return {"reference": name, "sha256": digest(value), "value": value,
            "project_root": command[6]}


def historical(owner, run, event):
    from workflow_state import read, digest
    ref = reference(owner, event["pending_source"])
    key = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8,
            "pending source proof cycle or depth exceeded")
    token = _READING.set((*stack, key))
    try:
        proof = read(_path(owner, run, event["execution_id"], ref["sha256"]))
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof.get("schema") == SCHEMA
                and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"]
                and proof["kind"] == ref["kind"], "pending source immutable identity changed")
        original = owner.build_failure_event({k: v for k, v in event.items() if k != "pending_source"})
        require(owner, original == proof["observation"], "pending source event observation changed")
        context = proof["pending_source_context"]
        require(owner, isinstance(context, dict) and context.get("schema") == "workflow/pending-source-context-v1"
                and context.get("execution_id") == event["execution_id"]
                and re.fullmatch(r"[0-9a-f]{64}", str(context.get("revision_id"))),
                "pending source context identity is invalid")
        prepared = read(run / "execution" / event["execution_id"] / "source-revisions"
                        / context["revision_id"] / "prepare.json")
        require(owner, prepared.get("sha256") == context["prepare_sha256"]
                and digest({k: v for k, v in prepared.items() if k != "sha256"}) == prepared["sha256"]
                and prepared["authority"] == context["authority"], "pending source prepare changed")
        require(owner, context["integration_commit"] == prepared["parent"]
                and context["fingerprints"] == prepared["authority"]["fingerprints"]
                and context["objective_sha256"] == prepared["objective_sha256"]
                and event["integration_commit"] == context["integration_commit"]
                and event["fingerprints"] == context["fingerprints"]
                and event["evidence_digests"]["pending_source_context"] == "sha256:" + digest(context)
                and event["evidence_digests"]["draft_observation"] == "sha256:" + proof["draft"]["sha256"]
                and re.fullmatch(r"[0-9a-f]{64}", str(proof["checker_sha256"]))
                and event["evidence_digests"]["draft_checker"] == "sha256:" + proof["checker_sha256"]
                and context["helper_review"] == proof["helper_review"],
                "pending source event provenance changed")
        authority = owner.prepared_source_authority(run, event["execution_id"],
            context["authority"]["classification_id"], context["revision_id"], require_active=False)
        require(owner, authority == context["authority"], "pending source historical authority changed")
        require(owner, observation(owner, run, run / proof["draft"]["reference"]) == proof["draft"],
                "pending source retained observation changed")
        review = proof["helper_review"]
        if review:
            require(owner, digest(bounded.private_json(owner, run, review["reference"], {"context"})) == review["sha256"],
                    "pending source helper review changed")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    from workflow_pending_source import pending_source_context
    from workflow_transition import runtime_session_identity
    require(owner, _checker_sha256() == proof["checker_sha256"],
            "canonical draft checker changed since capture")
    parent = proof["parent_control"]
    control = owner._load_control(run, event["execution_id"])
    if control["current_event_id"] == event["event_id"]:
        require(owner, len(control["suspended_repairs"]) == len(parent["suspended_repairs"]) + 1
                and control["suspended_repairs"][:-1] == parent["suspended_repairs"],
                "pending source parent chain changed")
        frame = owner._load_suspension(run, event["execution_id"], control["suspended_repairs"][-1])
        require(owner, frame["context"] == {name: parent[name] for name in owner.REPAIR_CONTEXT_FIELDS}
                and frame["interruption_event_id"] == event["event_id"]
                and all(row in control["invalidations"] for row in parent["invalidations"]),
                "pending source parent or obligations changed")
    else:
        require(owner, control == parent, "pending source capture context is stale")
    review = proof["helper_review"]
    pending_source_context(run, event["execution_id"], runtime_session_identity(),
        helper_review=run / review["reference"] if review else None, admitted=proof["pending_source_context"])
    require(owner, observation(owner, run, run / proof["draft"]["reference"]) == proof["draft"],
            "pending source draft changed before dispatch")


def capture(owner, run, execution, payload, observation_path, *, kind, helper_review=None):
    from workflow_state import digest
    from workflow_transition import runtime_session_identity
    from workflow_pending_source import pending_source_context
    execution, run = owner._feature_id(execution), run.absolute()
    bounded.validate_input(owner, payload)
    require(owner, kind in KINDS and (kind != "draft-format" or helper_review is None),
            "draft repair requires already adopted helpers")
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        draft = observation(owner, run, observation_path)
        checker_sha256 = _checker_sha256()
        review = None
        if helper_review is not None:
            name = _relative(owner, run, helper_review, {"context"})
            review = {"reference": name, "sha256": digest(bounded.private_json(owner, run, name, {"context"}))}
        identity = owner._digest({"input": payload, "draft": draft, "review": review, "kind": kind,
                                  "execution": execution, "checker_sha256": checker_sha256})
        publication = owner._repair_root(run, execution) / "pending-source-publications" / (identity + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"capture_sha256": identity, "event_id": event["event_id"]}
                    and proof["capture_sha256"] == identity, "pending source replay changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        control = owner._load_control(run, execution)
        old_event = owner._load_event(run, execution, control["current_event_id"])
        if old_event.get("pending_source"):
            proof = historical(owner, run, old_event)
            if proof["capture_sha256"] == identity:
                result = owner._record_failure_event_unlocked(run, old_event, pending_source_proof=proof)
                owner._store_immutable(publication, {"capture_sha256": identity, "event_id": old_event["event_id"]},
                                       "pending source publication")
                return result
        classification, dispatch = owner._pending_repair(run, execution, control)
        require(owner, classification["classification"] == "SPEC_GAP", "draft failure requires its immediate SPEC parent")
        context = pending_source_context(run, execution, runtime_session_identity(), helper_review=helper_review)
        require(owner, dispatch["dispatch_id"] == context["revision_id"]
                and classification["classification_id"] == context["authority"]["classification_id"],
                "draft failure does not belong to the active source revision")
        coordinator = owner._workflow_engine()._load_coordinator(run, execution)
        require(owner, draft["project_root"] == str(Path(coordinator["integration_worktree"]) / coordinator["project_scope"]),
                "draft check selected a foreign project")
        candidate = dict(payload)
        binding = {"execution_id": execution, "execution_lifecycle": "source_revision_pending",
                   "phase": "sdlc-create-design" if kind == "draft-format" else "sdlc-validate-codes",
                   "integration_commit": context["integration_commit"], "fingerprints": context["fingerprints"]}
        for key, value in binding.items():
            require(owner, key not in candidate or candidate[key] == value, "pending source binding alias denied")
            candidate[key] = value
        evidence = dict(candidate.get("evidence_digests", {}))
        require(owner, not {"pending_source_context", "draft_observation", "draft_checker", "worker_result"} & evidence.keys(),
                "caller cannot supply derived pending evidence")
        evidence.update(pending_source_context="sha256:" + digest(context),
                        draft_observation="sha256:" + draft["sha256"], draft_checker="sha256:" + checker_sha256)
        candidate["evidence_digests"] = evidence
        observed = owner.build_failure_event(candidate)
        require(owner, observed["proposed_classification"] == "VALIDATION_DEFECT"
                and observed["cause_status"] in {"proven", "high_confidence"}
                and observed["blocker_key"] != control["active_blocker"]["blocker_key"]
                and bool(observed["independent_blocker_evidence"]), "pending draft needs its distinct proven validation cause")
        for identity_ in control["suspended_repairs"]:
            require(owner, owner._load_suspension(run, execution, identity_)["context"]["active_blocker"]["blocker_key"]
                    != observed["blocker_key"], "suspended issue requires its recurrence owner")
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution, "kind": kind,
                 "capture_sha256": identity, "input_sha256": owner._digest(payload), "observation": observed,
                 "parent_control": control, "pending_source_context": context, "draft": draft, "helper_review": review,
                 "checker_sha256": checker_sha256}
        owner._bounded_record(proof)
        owner._reject_sensitive(proof)
        candidate["pending_source"] = {"kind": kind, "sha256": owner._digest(proof)}
        event = owner.build_failure_event(candidate)
        owner._prepare_suspension(run, control, event)
        owner._store_immutable(_path(owner, run, execution, owner._digest(proof)), proof, "pending source failure proof")
        result = owner._record_failure_event_unlocked(run, event, pending_source_proof=proof)
        owner._store_immutable(publication, {"capture_sha256": identity, "event_id": event["event_id"]},
                               "pending source publication")
        return result
