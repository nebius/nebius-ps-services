"""Typed, immutable interposition of a proven suspended issue recurrence.

The classifier owns locks, events and dispatches. This module never selects an
ancestor as active, completes an old attempt, or grants worker authority.
"""
from contextvars import ContextVar
import json
from pathlib import Path
import re


REVIEW = "agentic-sdlc/suspended-recurrence-review-v1"
SCHEMA = "agentic-sdlc/suspended-recurrence-v1"
_READING = ContextVar("recurrence_proof_reads", default=())
HASH = re.compile(r"[0-9a-f]{64}\Z")
INPUT_FIELDS = frozenset({
    "schema", "execution_id", "phase", "criterion_id", "expected", "observed", "evidence_digests",
    "reproduction", "integration_commit", "fingerprints", "component", "operation", "error_class",
    "source_boundary", "cause_status", "proposed_classification", "execution_lifecycle",
    "independent_blocker_evidence", "design_gate", "created_at",
})


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def validate_input(owner, payload):
    require(owner, isinstance(payload, dict) and payload.keys() <= INPUT_FIELDS,
            "recurrence input contains unknown fields or authority aliases")
    require(owner, payload.get("design_gate") is None, "validation recurrence cannot carry a design gate")
    for key, value in payload.items():
        if key in {"evidence_digests", "fingerprints"}:
            owner._validate_digests(value, key)
            require(owner, all(len(k) <= 128 and len(v) <= 72 for k, v in value.items()),
                    "recurrence digest input is not bounded")
        else:
            require(owner, value is None or isinstance(value, str) and len(value) <= 65536,
                    "recurrence input field is not bounded text")
    require(owner, len(owner._canonical_json(payload)) <= 65536, "recurrence input exceeds 64 KiB")
    owner._reject_sensitive(payload)


def validate_proof(owner, proof):
    # Match _write_json_atomic's actual encoding, including indentation/newline,
    # so publication cannot produce evidence the bounded historical reader rejects.
    encoded = (json.dumps(proof, sort_keys=True, indent=2) + "\n").encode("utf-8")
    require(owner, len(encoded) <= 4 * 1024 * 1024, "recurrence proof exceeds private record bound")
    owner._reject_sensitive(proof)


def reference(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"sha256", "blocker_key"}
            and HASH.fullmatch(str(value.get("sha256"))) is not None,
            "recurrence reference is invalid")
    key = owner._bounded_string(value["blocker_key"], "recurrence blocker key", maximum=515)
    require(owner, len(key.split("|")) == 4 and all(
        owner._normalize_blocker_field(part, "recurrence key part") == part for part in key.split("|")),
        "recurrence accounting key is not canonical")
    return {"sha256": value["sha256"], "blocker_key": key}


def private_json(owner, run, relative, roots):
    from workflow_state import read
    path = Path(str(relative))
    require(owner, not path.is_absolute() and ".." not in path.parts and path.parts
            and path.parts[0] in roots and path.suffix == ".json", "recurrence evidence path is invalid")
    return read(run / path)


def read_review(owner, run, execution, path):
    from workflow_state import digest
    require(owner, isinstance(path, Path) and path.absolute().is_relative_to(run),
            "recurrence review must belong to this run")
    relative = str(path.absolute().relative_to(run))
    value = private_json(owner, run, relative, {"context"})
    fields = {"schema", "execution_id", "ancestor_suspension_id", "ancestor_event_id", "ancestor_dispatch_id",
              "parent_event_id", "parent_classification_id", "parent_dispatch_id",
              "worker_result_receipt_sha256", "candidate_sha256", "causal_evidence",
              "same_cause_evidence", "independent_parent_evidence", "helper_review_reference"}
    require(owner, set(value) == fields and value["schema"] == REVIEW and value["execution_id"] == execution,
            "recurrence review schema or execution is invalid")
    for key in fields - {"schema", "execution_id", "causal_evidence", "same_cause_evidence",
                         "independent_parent_evidence", "helper_review_reference"}:
        require(owner, HASH.fullmatch(str(value[key])) is not None, "recurrence review identity is invalid")
    for key in ("same_cause_evidence", "independent_parent_evidence"):
        require(owner, owner._bounded_string(value[key], key, maximum=2048) == value[key],
                "recurrence causal explanation must be canonical bounded text")
    evidence = value["causal_evidence"]
    require(owner, isinstance(evidence, list) and 1 <= len(evidence) <= 8,
            "recurrence needs bounded positive causal evidence")
    seen = set()
    for item in evidence:
        require(owner, isinstance(item, dict) and set(item) == {"reference", "sha256"}
                and HASH.fullmatch(str(item["sha256"])) is not None
                and item["reference"] not in seen, "recurrence causal evidence identity is invalid")
        seen.add(item["reference"])
        observed = private_json(owner, run, item["reference"], {"context", "evidence"})
        require(owner, digest(observed) == item["sha256"], "recurrence causal evidence changed")
    helper = value["helper_review_reference"]
    if helper is not None:
        private_json(owner, run, helper, {"context"})
    owner._reject_sensitive(value)
    return relative, value


def lineage(owner, run, execution, control, review):
    classification, attempt = owner._pending_repair(run, execution, control)
    require(owner, (control["current_event_id"], classification["classification_id"], attempt["dispatch_id"])
            == (review["parent_event_id"], review["parent_classification_id"], review["parent_dispatch_id"]),
            "recurrence immediate parent changed")
    chain = control["suspended_repairs"]
    require(owner, 0 < len(chain) < owner.MAX_SUSPENDED_REPAIRS and review["ancestor_suspension_id"] in chain,
            "recurrence ancestor is absent or suspension depth exhausted")
    ancestor = owner._load_suspension(run, execution, review["ancestor_suspension_id"])
    prior = ancestor["context"]
    prior_classification, dispatch = owner._pending_repair(run, execution, prior)
    event = owner._load_event(run, execution, prior["current_event_id"])
    key = event["blocker_key"]
    require(owner, prior_classification["classification"] == "VALIDATION_DEFECT" and event.get("recurrence") is None
            and (event["event_id"], dispatch["dispatch_id"])
            == (review["ancestor_event_id"], review["ancestor_dispatch_id"])
            and control["active_blocker"]["blocker_key"] != key,
            "recurrence must name an original, distinct suspended ancestor")
    matches = [identity for identity in chain if owner._load_suspension(run, execution, identity)
               ["context"]["active_blocker"]["blocker_key"] == key]
    require(owner, matches == [review["ancestor_suspension_id"]], "recurrence ancestor is ambiguous")
    # Validate actual adjacent interruption lineage, not just set membership.
    contexts = [owner._load_suspension(run, execution, identity) for identity in chain]
    for index, suspended in enumerate(contexts):
        following = contexts[index + 1]["context"] if index + 1 < len(contexts) else control
        interrupted = owner._load_event(run, execution, suspended["interruption_event_id"])
        require(owner, interrupted["blocker_key"] == following["active_blocker"]["blocker_key"],
                "recurrence suspension lineage changed")
    return key


def inherit_budget(owner, run, event, control, proof):
    ancestor = owner._load_suspension(run, event["execution_id"], proof["review"]["ancestor_suspension_id"])
    old = ancestor["context"]["active_blocker"]
    active = control["active_blocker"]
    for key in ("tranche", "started_at", "time_limit_seconds", "active_seconds", "low_information_experiments",
                "model_rebuild_required", "design_remediated"):
        active[key] = old[key]
    # Prior recurrence summaries include inherited time. Take their maximum,
    # never add the same original diagnostic charge twice or renew its ceiling.
    active["active_seconds"] = max([active["active_seconds"], *[
        row["active_seconds"] for row in control["previous_blockers"] if row["blocker_key"] == event["blocker_key"]]])


def _proof_path(owner, run, execution, identity):
    return owner._repair_root(run, execution) / "recurrences" / (identity + ".json")


def historical(owner, run, event):
    """Validate immutable provenance only; never require historical writers current."""
    ref = reference(owner, event["recurrence"])
    identity = (str(run), event["execution_id"], ref["sha256"])
    stack = _READING.get()
    require(owner, identity not in stack and len(stack) < owner.MAX_SUSPENDED_REPAIRS + 8,
            "recurrence proof cycle or depth exceeded")
    token = _READING.set((*stack, identity))
    try:
        from workflow_state import read
        proof = read(_proof_path(owner, run, event["execution_id"], ref["sha256"]))
        validate_input(owner, proof.get("input"))
        validate_proof(owner, proof)
        require(owner, owner._digest(proof) == ref["sha256"] and proof["schema"] == SCHEMA
                and proof["run_dir"] == str(run) and proof["execution_id"] == event["execution_id"]
                and proof["blocker_key"] == ref["blocker_key"] == event["blocker_key"],
                "recurrence immutable identity changed")
        _, review = read_review(owner, run, event["execution_id"], run / proof["review_reference"])
        require(owner, review == proof["review"], "recurrence review changed after admission")
        key = lineage(owner, run, event["execution_id"], proof["parent_control"], review)
        base = owner.build_failure_event({k: v for k, v in event.items() if k != "recurrence"})
        require(owner, key == proof["blocker_key"] and base["event_id"] == proof["observation_event_id"],
                "recurrence observation or causal ancestor changed")
        from workflow_worker_results import read_receipt
        from workflow_state import digest
        assignment, state = proof["assignment"], proof["state"]
        owner._workflow_engine()._validate_assignment_record(assignment)
        _, blocked = read_receipt(assignment, state)
        stopped = proof["stopped_context"]
        require(owner, stopped["run_dir"] == str(run)
                and stopped["execution_id"] == event["execution_id"]
                and assignment["run_dir"] == str(run) and assignment["execution_id"] == event["execution_id"]
                and assignment["assignment_digest"] == stopped["assignment_digest"]
                and assignment["basis_sha256"] == stopped["basis_sha256"]
                and digest(state) == stopped["state_sha256"]
                and blocked["worker_result"]["status"] == "blocked"
                and blocked["receipt_sha256"] == stopped["worker_result_receipt_sha256"] == review["worker_result_receipt_sha256"]
                and stopped["candidate_sha256"] == review["candidate_sha256"]
                and event["evidence_digests"]["worker_result"] == "sha256:" + blocked["receipt_sha256"]
                and event["evidence_digests"]["stopped_context"] == "sha256:" + owner._digest(stopped),
                "recurrence stopped receipt provenance changed")
        return proof
    finally:
        _READING.reset(token)


def current(owner, run, event, proof):
    control = owner._load_control(run, event["execution_id"])
    parent = proof["parent_control"]
    if control["current_event_id"] == event["event_id"]:
        require(owner, control["suspended_repairs"][:-1] == parent["suspended_repairs"]
                and len(control["suspended_repairs"]) == len(parent["suspended_repairs"]) + 1,
                "recurrence parent chain changed")
        immediate = owner._load_suspension(run, event["execution_id"], control["suspended_repairs"][-1])
        require(owner, immediate["context"] == {key: parent[key] for key in owner.REPAIR_CONTEXT_FIELDS}
                and immediate["interruption_event_id"] == event["event_id"],
                "recurrence immediate suspension changed")
    else:
        require(owner, control == parent, "recurrence capture parent is stale")
    require(owner, all(item in control["invalidations"] for item in parent["invalidations"]),
            "recurrence lost inherited invalidations")


def capture(owner, run, execution, wave, task, receipt_sha256, payload, review_path):
    execution = owner._feature_id(execution)
    run = run.absolute()
    validate_input(owner, payload)
    with owner._failure_transition_lock(run, execution, worker_bound=True):
        relative, review = read_review(owner, run, execution, review_path)
        publication = owner._repair_root(run, execution) / "recurrence-publications" / (owner._digest(review) + ".json")
        if publication.exists():
            saved = owner._read_json(publication)
            event = owner._load_event(run, execution, saved["event_id"])
            proof = historical(owner, run, event)
            require(owner, saved == {"review_sha256": owner._digest(review), "event_id": event["event_id"]}
                    and proof["input"] == payload and proof["review_reference"] == relative
                    and (wave, task, receipt_sha256) == (proof["stopped_context"]["wave_id"],
                        proof["stopped_context"]["task_id"], review["worker_result_receipt_sha256"]),
                    "recurrence replay input changed")
            return {"created": False, "event": event, "control": owner._load_control(run, execution)}
        context = owner._worker_failure_context(run, execution, receipt_sha256, wave_id=wave, task_id=task,
                    recurrence_context={"review_path": run / review["helper_review_reference"]
                                        if review["helper_review_reference"] else None})
        require(owner, receipt_sha256 == review["worker_result_receipt_sha256"]
                and context["stopped_context"]["candidate_sha256"] == review["candidate_sha256"],
                "recurrence review targets another candidate or receipt")
        candidate = dict(payload)
        evidence = dict(candidate.get("evidence_digests", {}))
        for key, value in context["binding"].items():
            if key == "worker_result":
                require(owner, key not in evidence or evidence[key] == value, "recurrence receipt alias denied")
                evidence[key] = value
            else:
                require(owner, key not in candidate or candidate[key] == value, "recurrence context alias denied")
                candidate[key] = value
        for key, value in {"recurrence_review": owner._digest(review),
                           "stopped_context": owner._digest(context["stopped_context"])}.items():
            require(owner, key not in evidence, "caller cannot supply derived recurrence evidence")
            evidence[key] = "sha256:" + value
        candidate["evidence_digests"] = evidence
        require(owner, "independent_blocker_evidence" not in candidate
                or candidate["independent_blocker_evidence"] in {None, review["independent_parent_evidence"]},
                "recurrence parent-independence evidence conflicts with review")
        candidate["independent_blocker_evidence"] = review["independent_parent_evidence"]
        observation = owner.build_failure_event(candidate)
        require(owner, observation["cause_status"] in {"proven", "high_confidence"}
                and observation["proposed_classification"] == "VALIDATION_DEFECT",
                "initial recurrence capability requires a proven validation cause")
        control = owner._load_control(run, execution)
        # An event/control commit can precede publication after an interrupted write.
        if control["current_event_id"] != review["parent_event_id"]:
            event = owner._load_event(run, execution, control["current_event_id"])
            require(owner, event.get("recurrence") is not None, "recurrence parent no longer active")
            proof = historical(owner, run, event)
            require(owner, proof["input"] == payload and proof["review"] == review
                    and proof["stopped_context"] == context["stopped_context"], "partial recurrence replay changed")
            current(owner, run, event, proof)
            result = owner._record_failure_event_unlocked(run, event, worker_context=context, recurrence_proof=proof)
            owner._store_immutable(publication, {"review_sha256": owner._digest(review), "event_id": event["event_id"]},
                                   "recurrence publication")
            return result
        key = lineage(owner, run, execution, control, review)
        proof = {"schema": SCHEMA, "run_dir": str(run), "execution_id": execution,
                 "blocker_key": key, "review_reference": relative, "review": review, "input": payload,
                 "parent_control": control, "observation_event_id": observation["event_id"],
                 "stopped_context": context["stopped_context"], "assignment": context["assignment"],
                 "state": context["worker_state"]}
        candidate["recurrence"] = {"sha256": owner._digest(proof), "blocker_key": key}
        event = owner.build_failure_event(candidate)
        validate_proof(owner, proof)
        owner._store_immutable(_proof_path(owner, run, execution, owner._digest(proof)), proof, "recurrence proof")
        result = owner._record_failure_event_unlocked(run, candidate, worker_context=context, recurrence_proof=proof)
        owner._store_immutable(publication, {"review_sha256": owner._digest(review), "event_id": event["event_id"]},
                               "recurrence publication")
        return result
