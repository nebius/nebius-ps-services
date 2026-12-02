"""Retain immutable gate evidence across a narrowly reviewed helper correction.

The caller owns coordinator authorization and project, execution, repair locks.
Historical verification reads immutable records only; it never reloads control.
"""
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import stat


SCHEMA = "agentic-sdlc/helper-continuation-v1"
REVIEW = "agentic-sdlc/helper-continuation-review-v1"
SOURCE_REVIEW = "agentic-sdlc/helper-continuation-source-review-v1"
RULE = "phase-state-validation"
LIMIT = 4 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}\Z")
_READING = ContextVar("helper_continuation_reads", default=())
_CONTRACTS = {
    "worktree/scripts/workflow_phase.py": "phase-token-admission",
    "sdlc-classify-failure/scripts/repair_control.py": "continuation-consumer",
    "sdlc-classify-failure/scripts/repair_helper_continuation.py": "continuation-producer",
    "worktree/references/software-factory.md": "support-continuation-contract",
}
_PHASE = "worktree/scripts/workflow_phase.py"
_PRODUCER = "sdlc-classify-failure/scripts/repair_helper_continuation.py"
_OLD = b'r"sdlc-[a-z][a-z-]{1,63}"'
_NEW = b'r"[a-z][a-z0-9_-]{0,68}"'


def require(owner, condition, message):
    if not condition:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", message)


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _basis_digest(value):
    return _hash(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode())


def _phase_digest(value):
    return _hash((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode())


def _ref(owner, value):
    require(owner, isinstance(value, dict) and set(value) == {"reference", "sha256"}
            and isinstance(value["reference"], str) and 0 < len(value["reference"]) <= 4096
            and isinstance(value["sha256"], str) and HASH.fullmatch(value["sha256"]),
            "helper continuation reference is invalid")
    return dict(value)


def _bytes(owner, run, name, roots):
    require(owner, isinstance(name, str), "helper continuation path is invalid")
    relative = Path(name)
    require(owner, not relative.is_absolute() and relative.parts and ".." not in relative.parts
            and relative.as_posix() == name and relative.parts[0] in roots,
            "helper continuation path escapes its private owner")
    path = run / relative
    for candidate in (path, *path.parents):
        require(owner, not candidate.is_symlink(), "helper continuation path is symlinked")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            require(owner, stat.S_ISREG(before.st_mode) and before.st_nlink == 1
                    and before.st_uid == os.getuid() and not before.st_mode & 0o022
                    and before.st_size <= LIMIT, "helper continuation input is unsafe or oversized")
            raw = stream.read(LIMIT + 1)
            after = os.fstat(stream.fileno())
            require(owner, len(raw) <= LIMIT and (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    == (after.st_size, after.st_mtime_ns, after.st_ctime_ns),
                    "helper continuation input changed during reading")
            return raw
    except OSError as error:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation input is unavailable") from error


def _json(owner, raw):
    def pairs(rows):
        value = {}
        for key, item in rows:
            require(owner, key not in value, "helper continuation JSON has duplicate fields")
            value[key] = item
        return value
    try:
        value = json.loads(raw, object_pairs_hook=pairs)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation JSON is invalid") from error
    require(owner, isinstance(value, dict), "helper continuation record is not an object")
    owner._reject_sensitive(value)
    return value


def _read(owner, run, ref, roots, *, raw=False):
    ref = _ref(owner, ref)
    content = _bytes(owner, run, ref["reference"], roots)
    require(owner, _hash(content) == ref["sha256"], "helper continuation referenced bytes changed")
    return content if raw else _json(owner, content)


def _record(owner, run, path):
    name = path.relative_to(run).as_posix()
    content = _bytes(owner, run, name, {"repairs", "phase", "bases"})
    return {"reference": name, "sha256": _hash(content)}, _json(owner, content)


def _basis(owner, run, execution, ref):
    value = _read(owner, run, ref, {"bases"})
    identity = _basis_digest(value)
    require(owner, ref["reference"] == f"bases/{execution}/{identity}.json"
            and value.get("schema") == "workflow/objective-impact-execution-basis-v3"
            and value.get("execution_id") == execution and isinstance(value.get("identities"), dict),
            "helper continuation basis identity is invalid")
    return value, identity


def _dispatch(owner, run, execution, identity):
    require(owner, isinstance(identity, str) and HASH.fullmatch(identity), "helper dispatch identity is invalid")
    _ref_value, value = _record(owner, run, owner._repair_root(run, execution) / "dispatches" / (identity + ".json"))
    keys = ("blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")
    classification = owner._load_classification(run, execution, value.get("classification_id"))
    event = owner._load_event(run, execution, classification["event_id"])
    require(owner, value.get("dispatch_id") == identity and owner._digest({key: value.get(key) for key in keys}) == identity
            and value.get("status") == "dispatched" and value.get("result") is None
            and value.get("event_id") == event["event_id"]
            and value.get("blocker_key") == classification["blocker_key"] == event["blocker_key"]
            and value.get("diagnosis_id") == classification.get("diagnosis_id"),
            "helper continuation dispatch authority changed")
    return value, classification, event


def _completion(owner, run, execution, dispatch, *, attempt=None):
    reference, saved = _record(owner, run, owner._repair_root(run, execution) / "completions" / (dispatch["dispatch_id"] + ".json"))
    require(owner, saved.get("schema") == "agentic-sdlc/repair-completion-v1"
            and saved.get("execution_id") == execution and saved.get("dispatch_id") == dispatch["dispatch_id"]
            and saved.get("result") == "succeeded"
            and saved.get("sha256") == owner._digest({key: value for key, value in saved.items() if key != "sha256"}),
            "original repair completion authority changed")
    if attempt is not None:
        require(owner, attempt == {**dispatch, "status": "completed", "result": "succeeded",
                                   "verification_reference": saved["verification_reference"]},
                "archived successful attempt differs from its immutable completion")
    return reference, saved


def _sources(owner, run, review, old, new):
    require(owner, {key: value for key, value in old.items() if key != "identities"}
            == {key: value for key, value in new.items() if key != "identities"},
            "helper continuation changed a non-helper basis input")
    before, after = old["identities"], new["identities"]
    from workflow_runtime import identity_catalog
    catalog = identity_catalog(Path(__file__).resolve().parents[2])
    allowed = {str(catalog / relative): contract for relative, contract in _CONTRACTS.items()}
    actual = {path: (before.get(path), after.get(path)) for path in before.keys() | after.keys()
              if before.get(path) != after.get(path)}
    rows = review["helper_delta"]
    require(owner, isinstance(rows, list) and 1 <= len(rows) <= len(allowed)
            and all(isinstance(row, dict) for row in rows), "helper identity delta is invalid")
    seen, reviewed, phase_bytes = set(), [], None
    for row in rows:
        require(owner, set(row) == {"path", "before", "after", "before_source", "after_source"}
                and row["path"] in allowed and row["path"] not in seen,
                "helper identity change is outside the reviewed bootstrap closure")
        path = row["path"]
        seen.add(path)
        require(owner, actual.get(path) == (row["before"], row["after"])
                and isinstance(row["after"], str) and HASH.fullmatch(row["after"]),
                "reviewed helper identity delta changed")
        prior = None
        if row["before"] is None:
            require(owner, path == str(catalog / _PRODUCER) and row["before_source"] is None,
                    "only the exact continuation producer may be added")
        else:
            require(owner, isinstance(row["before"], str) and HASH.fullmatch(row["before"]),
                    "reviewed helper preimage is invalid")
            prior = _read(owner, run, row["before_source"], {"context", "evidence"}, raw=True)
            require(owner, _hash(prior) == row["before"], "reviewed helper preimage changed")
        current = _read(owner, run, row["after_source"], {"context", "evidence"}, raw=True)
        require(owner, _hash(current) == row["after"], "reviewed helper candidate changed")
        if path == str(catalog / _PHASE):
            require(owner, prior is not None and prior.count(_OLD) == 1
                    and current == prior.replace(_OLD, _NEW),
                    "phase correction changed bytes outside the approved token expression")
            phase_bytes = (prior, current)
        reviewed.append({"path": path, "before": row["before"], "after": row["after"], "contract": allowed[path]})
    require(owner, seen == set(actual) and phase_bytes is not None, "reviewed helper delta is incomplete")
    evidence = _read(owner, run, review["source_review"], {"context", "evidence"})
    require(owner, set(evidence) == {"schema", "scope", "status", "reviewed_rows"}
            and evidence["schema"] == SOURCE_REVIEW and evidence["scope"] == RULE
            and evidence["status"] == "reviewed" and evidence["reviewed_rows"] == reviewed,
            "helper source review does not bind the complete supported contracts")
    return phase_bytes


def _archive(owner, run, execution, review, event, old_fingerprints):
    archive = _read(owner, run, review["archive"], {"repairs"})
    transition = owner._digest({"action": "record-failure", "event_id": event["event_id"]})
    require(owner, review["archive"]["reference"] == f"repairs/{execution}/cursor-archives/{transition}.json"
            and archive.get("schema") == "agentic-sdlc/revalidation-archive-v1"
            and archive.get("execution_id") == execution and archive.get("transition_id") == transition,
            "helper continuation archive is not the exact failure predecessor")
    cursor = archive["previous"]
    dispatch, classification, original = _dispatch(owner, run, execution, cursor.get("repair_dispatch_id"))
    require(owner, archive.get("event_id") == original["event_id"]
            and archive.get("classification_id") == classification["classification_id"]
            and cursor.get("classification_id") == classification["classification_id"]
            and archive["blocker"].get("blocker_key") == original["blocker_key"],
            "archived cursor authority belongs to another repair")
    attempts = [item for item in archive["blocker"].get("attempts", []) if item.get("dispatch_id") == dispatch["dispatch_id"]]
    require(owner, len(attempts) == 1, "archived cursor lost its successful attempt")
    completion_ref, completed = _completion(owner, run, execution, dispatch, attempt=attempts[0])
    invalidations = owner._validated_invalidations(run, execution, archive["invalidations"])
    continuation = cursor.get("source_continuation")
    if continuation is not None:
        require(owner, owner._source_invalidation_continuation(
            run, execution, dispatch["dispatch_id"], classification, invalidations,
            admitted=continuation, historical=True) == continuation,
            "archived source continuation changed")
    required = cursor.get("required")
    require(owner, isinstance(required, list) and 0 < len(required) <= 32
            and all(isinstance(row, dict) and set(row) == {"surface", "next_recommended_skill"}
                    and isinstance(row["next_recommended_skill"], str)
                    and re.fullmatch(r"[a-z][a-z0-9_-]{0,68}", row["next_recommended_skill"])
                    for row in required)
            and [row["surface"] for row in required] == owner._effective_invalidations(classification, continuation),
            "archived ordered revalidation routes changed")
    projection = {"schema": "agentic-sdlc/revalidation-cursor-v2", "classification_id": classification["classification_id"],
                  "repair_dispatch_id": dispatch["dispatch_id"], "required": required}
    if continuation is not None:
        projection["source_continuation"] = continuation
    prefix = []
    helper = cursor.get("helper_continuation")
    if helper is not None:
        retained = verify(owner, run, execution, helper)
        require(owner, retained["repair"]["dispatch_id"] == dispatch["dispatch_id"]
                and retained["required"] == required and retained["invalidations"] == invalidations
                and retained["new_basis"] == review["old_basis"]
                and retained["fingerprints"] == old_fingerprints
                and retained["integration_commit"] == event["integration_commit"]
                and completed.get("helper_continuation") == helper
                and cursor.get("retained_prefix") == retained["retained_prefix"],
                "archived helper continuation lost its completion or prefix")
        prefix = list(retained["retained_prefix"])
        projection.update(helper_continuation=helper, retained_prefix=prefix)
    else:
        require(owner, not cursor.get("retained_prefix") and not completed.get("helper_continuation"),
                "archived prefix lost its helper continuation")
    require(owner, cursor.get("schema") == projection["schema"] and cursor.get("required") == required
            and cursor.get("cursor_id") == owner._digest(projection) and cursor.get("status") == "pending"
            and cursor.get("integration_commit") == event["integration_commit"],
            "archived cursor projection changed")
    ids = cursor.get("completed_revalidation_ids")
    require(owner, isinstance(ids, list) and len(ids) <= len(required)
            and len(set(ids)) == len(ids) and type(cursor.get("cursor")) is int
            and cursor["cursor"] == len(prefix) + len(ids) and 0 <= cursor["cursor"] < len(required),
            "archived gate progress is invalid")
    for position, identity in enumerate(ids, start=len(prefix)):
        require(owner, isinstance(identity, str) and HASH.fullmatch(identity), "archived gate identity is invalid")
        ref, gate = _record(owner, run, owner._revalidation_path(run, execution, identity))
        require(owner, gate.get("schema") == owner.REVALIDATION_EVIDENCE_SCHEMA
                and gate.get("revalidation_id") == identity
                and owner._digest(owner._identity_payload(gate, "revalidation_id")) == identity
                and gate.get("execution_id") == execution and gate.get("event_id") == original["event_id"]
                and gate.get("classification_id") == classification["classification_id"]
                and gate.get("repair_dispatch_id") == dispatch["dispatch_id"]
                and gate.get("blocker_key") == original["blocker_key"]
                and gate.get("cursor_id") == cursor["cursor_id"]
                and {key: gate.get(key) for key in required[position]} == required[position]
                and gate.get("fingerprints") == old_fingerprints
                and gate.get("integration_commit") == event["integration_commit"],
                "archived gate identity, order or original target changed")
        _bytes(owner, run, gate["evidence_reference"], {"evidence"})
        owner._verify_revalidation_evidence_source(run, gate)
        prefix.append(ref)
    return archive, required, prefix, completion_ref


def _publication(owner, run, execution, review, event, archive, fingerprints):
    failure = _read(owner, run, review["failure"], {"context", "evidence"})
    cursor = archive["previous"]
    route = cursor["required"][cursor["cursor"]]["next_recommended_skill"]
    fields = failure.get("failing_input_fields")
    require(owner, failure.get("execution_id") == execution and failure.get("status") == "failed"
            and type(failure.get("exit_code")) is int and failure["exit_code"] == 1
            and isinstance(failure.get("operation"), str) and failure["operation"].startswith("workflow_phase.publish")
            and isinstance(failure.get("observed"), str) and failure["observed"].startswith("PHASE_STATE_INVALID:")
            and failure.get("cursor") == cursor and isinstance(fields, dict)
            and fields.get("current_phase") == route and fields.get("next_recommended_skill") == route
            and re.fullmatch(r"sdlc-[a-z][a-z-]{1,63}", route) is None
            and re.fullmatch(r"[a-z][a-z0-9_-]{0,68}", route) is not None
            and re.fullmatch(r"checkpoint-[0-9]{4,8}", str(fields.get("checkpoint_id")))
            and "sha256:" + review["failure"]["sha256"] in event["evidence_digests"].values(),
            "original phase denial does not bind this archived next operation")
    name = failure.get("predecessor_checkpoint")
    require(owner, isinstance(name, str) and re.fullmatch(r"checkpoint-[0-9]{4,8}", name),
            "original failed phase predecessor is invalid")
    _, original = _record(owner, run, run / "phase" / execution / "checkpoints" / (name + ".json"))
    require(owner, _phase_digest(original["state"]) == failure.get("predecessor_sha256")
            and original["state"].get("current_execution") == execution
            and original["state"].get("run_id") == run.name
            and original.get("fingerprints") == event["fingerprints"]
            and int(fields["checkpoint_id"].removeprefix("checkpoint-"))
            == int(name.removeprefix("checkpoint-")) + 1,
            "original failed predecessor state digest changed")
    phase_row = next(row for row in review["helper_delta"] if row["path"].endswith("/" + _PHASE))
    require(owner, failure.get("source_path") == phase_row["path"]
            and failure.get("source_sha256") == phase_row["before"], "original failed phase helper changed")
    previous = _read(owner, run, review["predecessor"], {"phase"})
    intent = _read(owner, run, review["publication"], {"phase"})
    require(owner, set(intent) == {"before", "checkpoint"} and set(intent["checkpoint"]) == {"state", "fingerprints"}
            and set(previous) == {"state", "fingerprints"}, "phase publication record shape changed")
    prior, state = previous["state"], intent["checkpoint"]["state"]
    require(owner, review["publication"]["reference"] == f"phase/{execution}/publications/{_phase_digest(intent)}.json"
            and review["predecessor"]["reference"] == f"phase/{execution}/checkpoints/{prior['checkpoint_id']}.json"
            and intent["before"] == _phase_digest(prior)
            and all(item.get("current_execution") == execution and item.get("run_id") == run.name
                    and item.get("status") == "running" for item in (prior, state))
            and int(state["checkpoint_id"].removeprefix("checkpoint-"))
            == int(prior["checkpoint_id"].removeprefix("checkpoint-")) + 1
            and type(state.get("iteration")) is int and type(prior.get("iteration")) is int
            and state["iteration"] >= prior["iteration"]
            and state.get("current_phase") == route and state.get("next_recommended_skill") == route,
            "successful phase publication is not an adjacent exact next-owner transition")
    pointer = state.get("repair")
    diagnosis = review["diagnosis_id"]
    require(owner, isinstance(pointer, dict) and pointer == prior.get("repair")
            and pointer.get("control") == f"repairs/{execution}/repair-control.json"
            and pointer.get("failure_event") == f"repairs/{execution}/events/{event['event_id']}.json"
            and pointer.get("classification") == f"repairs/{execution}/classifications/{review['classification_id']}.json"
            and pointer.get("diagnosis") == (f"repairs/{execution}/diagnoses/{diagnosis}.json" if diagnosis else None),
            "successful phase publication changed the active repair pointer")
    def fingerprint_map(value):
        rows = value.get("fingerprint_ids")
        require(owner, isinstance(rows, list) and 0 < len(rows) <= 64
                and all(isinstance(row, str) and ":" in row for row in rows),
                "published fingerprint identities are invalid")
        pairs = [row.split(":", 1) for row in rows]
        require(owner, len({key for key, _value in pairs}) == len(pairs),
                "published fingerprint identity is duplicated")
        return dict(pairs)
    require(owner, previous["fingerprints"] == fingerprints == intent["checkpoint"]["fingerprints"]
            and fingerprint_map(state) == fingerprints == fingerprint_map(prior),
            "successful publication changed its settled input fingerprints")
    _checkpoint_ref, checkpoint = _record(owner, run, run / "phase" / execution / "checkpoints" / (state["checkpoint_id"] + ".json"))
    require(owner, checkpoint == intent["checkpoint"], "successful phase checkpoint differs from its immutable publication")
    return state


def _derive(owner, run, execution, review_ref):
    review = _read(owner, run, review_ref, {"context", "evidence"})
    require(owner, set(review) == {"schema", "execution_id", "rule", "dispatch_id", "archive", "old_basis", "new_basis",
                                 "failure", "publication", "predecessor", "helper_delta", "source_review"}
            and review["schema"] == REVIEW and review["execution_id"] == execution and review["rule"] == RULE,
            "helper continuation review schema is invalid")
    dispatch, classification, event = _dispatch(owner, run, execution, review["dispatch_id"])
    require(owner, classification.get("classification") == "VALIDATION_DEFECT"
            and classification.get("status") == "routed" and classification.get("corrective_mode") is None
            and classification.get("next_recommended_skill") == "sdlc-validate-codes"
            and dispatch.get("remedy_scale") == "localized", "helper continuation needs the counted localized validation repair")
    old, old_id = _basis(owner, run, execution, review["old_basis"])
    new, new_id = _basis(owner, run, execution, review["new_basis"])
    _sources(owner, run, review, old, new)
    require(owner, event["fingerprints"].get("basis") == "sha256:" + old_id,
            "helper failure is not bound to the original execution basis")
    fingerprints = {**event["fingerprints"], "basis": "sha256:" + new_id}
    archive, required, prefix, completion_ref = _archive(owner, run, execution, review, event, event["fingerprints"])
    require(owner, classification["inherited_invalidations"] == archive["invalidations"],
            "helper repair changed inherited invalidation history")
    invalidations = list(archive["invalidations"])
    for surface in classification["invalidates"]:
        row = {"event_id": event["event_id"], "classification_id": classification["classification_id"], "surface": surface}
        if row not in invalidations:
            invalidations.append(row)
    owner._validated_invalidations(run, execution, invalidations)
    require(owner, [row["surface"] for row in required] == classification["invalidates"],
            "helper repair changes the ordered revalidation scope")
    publication_review = {**review, "classification_id": classification["classification_id"],
                          "diagnosis_id": classification.get("diagnosis_id")}
    _publication(owner, run, execution, publication_review, event, archive, fingerprints)
    return {
        "schema": SCHEMA, "run_id": run.name, "execution_id": execution, "rule": RULE,
        "repair": {"event_id": event["event_id"], "classification_id": classification["classification_id"],
                   "dispatch_id": dispatch["dispatch_id"]},
        "review": review_ref, "archive": review["archive"], "old_basis": review["old_basis"], "new_basis": review["new_basis"],
        "original_completion": completion_ref,
        "required": required, "retained_prefix": prefix, "integration_commit": event["integration_commit"],
        "invalidations": invalidations, "fingerprints": fingerprints,
        "validator": {"publication": review["publication"], "predecessor": review["predecessor"],
                      "publication_verified": True, "failed_payload_available": False},
    }


def _current(owner, run, execution, proof):
    require(owner, proof["required"] == [{"surface": row["surface"],
                                         "next_recommended_skill": owner.REVALIDATION_ROUTES[row["surface"]]}
                                        for row in proof["required"]],
            "current revalidation route differs from the immutable continuation")
    review = _read(owner, run, proof["review"], {"context", "evidence"})
    basis, _identity = _basis(owner, run, execution, proof["new_basis"])
    engine = owner._workflow_engine()
    coordinator = engine._load_coordinator(run, execution)
    require(owner, engine._verify_execution_objective_impact(run, execution, coordinator) == basis,
            "current settled helper basis changed")
    require(owner, owner._current_fingerprints(run, execution) == proof["fingerprints"]
            and owner._current_revalidation_commit(run, execution, proof["required"][len(proof["retained_prefix"])]["surface"])
            == proof["integration_commit"], "current helper continuation target changed")
    import workflow_phase
    catalog = Path(__file__).resolve().parents[2]
    require(owner, Path(workflow_phase.__file__).resolve() == catalog / _PHASE,
            "phase validator belongs to another helper catalog")
    intent = _read(owner, run, review["publication"], {"phase"})
    state = intent["checkpoint"]["state"]
    workflow_phase._validate_state(run, execution, state)
    require(owner, workflow_phase.current(run, execution) == state,
            "successful phase publication is not the current authoritative checkpoint")


def prepare(owner, run, execution, dispatch_id, review_reference):
    """Publish one deterministic proof after actual native phase publication."""
    run = Path(run)
    execution = owner._feature_id(execution)
    review_ref = _ref(owner, review_reference)
    control = owner._load_control(run, execution)
    classification, dispatch = owner._pending_repair(run, execution, control)
    require(owner, not control["suspended_repairs"] and control.get("revalidation") is None
            and dispatch["dispatch_id"] == dispatch_id,
            "helper continuation cannot cross a suspended repair or another dispatch")
    proof = _derive(owner, run, execution, review_ref)
    require(owner, proof["repair"] == {"event_id": control["current_event_id"],
                                      "classification_id": classification["classification_id"], "dispatch_id": dispatch_id}
            and proof["invalidations"] == control["invalidations"], "helper continuation no longer binds active control")
    _current(owner, run, execution, proof)
    require(owner, owner._load_control(run, execution) == control, "helper continuation observation changed control")
    encoded = (json.dumps(proof, sort_keys=True, indent=2) + "\n").encode()
    require(owner, len(encoded) <= LIMIT, "helper continuation proof exceeds its bound")
    path = owner._repair_root(run, execution) / "helper-continuations" / (dispatch_id + ".json")
    owner._store_immutable(path, proof, "helper continuation")
    ref, stored = _record(owner, run, path)
    require(owner, stored == proof, "helper continuation publication changed")
    return ref


def verify(owner, run, execution, ref, *, current=False):
    """Verify immutable lineage without loading control or gate authority recursively."""
    run = Path(run)
    execution = owner._feature_id(execution)
    ref = _ref(owner, ref)
    key = (str(run), execution, ref["reference"], ref["sha256"])
    stack = _READING.get()
    require(owner, key not in stack and len(stack) < 16, "helper continuation cycle or depth exceeded")
    token = _READING.set((*stack, key))
    try:
        proof = _read(owner, run, ref, {"repairs"})
        require(owner, proof.get("schema") == SCHEMA and proof.get("execution_id") == execution
                and proof.get("run_id") == run.name and isinstance(proof.get("repair"), dict)
                and ref["reference"] == f"repairs/{execution}/helper-continuations/{proof['repair'].get('dispatch_id')}.json",
                "helper continuation immutable identity changed")
        require(owner, _derive(owner, run, execution, proof["review"]) == proof,
                "helper continuation no longer matches its immutable evidence")
        if current:
            _current(owner, run, execution, proof)
        return proof
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "helper continuation structure is invalid") from error
    finally:
        _READING.reset(token)
