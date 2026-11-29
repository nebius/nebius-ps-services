"""Counted helper-only supersession of a quiescent, successful composition.

The original success remains historical evidence. This owner changes no basis,
candidate, acceptance, repair budget or physical resource ownership.
"""
from pathlib import Path
import hashlib
import json

from workflow_state import WorkflowError, digest, lock, read, write
from workflow_validation_recovery import _snapshot, _evidence

SCHEMA = "workflow/composition-helper-supersession-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("COMPOSITION_RECOVERY_INVALID", message)


def _authority(run, execution, dispatch_id, *, active):
    try:
        return _authority_record(run, execution, dispatch_id, active=active)
    except RuntimeError as error:
        if isinstance(error, WorkflowError) or not hasattr(error, "code"):
            raise
        raise WorkflowError(error.code, str(error)) from error


def _authority_record(run, execution, dispatch_id, *, active):
    from workflow_support_revision import _repair_owner
    import workflow_execution as engine
    require(isinstance(execution, str) and engine.EXECUTION_ID_RE.fullmatch(execution)
            and isinstance(dispatch_id, str) and engine.SHA256_RE.fullmatch(dispatch_id),
            "exact helper repair owner and dispatch are required")
    owner = _repair_owner()
    attempt = owner._read_json(owner._repair_root(run, execution) / "dispatches" / (dispatch_id + ".json"))
    identity = {name: attempt.get(name) for name in (
        "blocker_key", "ordinal", "classification_id", "remedy_scale", "hypothesis", "evidence_reference")}
    classification = owner._load_classification(run, execution, attempt["classification_id"])
    event = owner._load_event(run, execution, attempt["event_id"])
    require(owner._digest(identity) == dispatch_id == attempt.get("dispatch_id")
            and attempt.get("remedy_scale") == "localized"
            and classification.get("classification") == "VALIDATION_DEFECT"
            and classification.get("status") == "routed"
            and classification.get("confidence") in {"proven", "high_confidence"}
            and classification.get("event_id") == event["event_id"]
            and event.get("execution_id") == execution
            and event.get("execution_lifecycle") == "waves_completed"
            and all(isinstance(event.get("fingerprints", {}).get(key), str)
                    and event["fingerprints"][key].startswith("sha256:")
                    and engine.SHA256_RE.fullmatch(event["fingerprints"][key][7:]) for key in ("basis", "plan")),
            "supersession requires a counted, proven, localized helper repair")
    reference = attempt["evidence_reference"]
    require(isinstance(reference, str) and not Path(reference).is_absolute()
            and ".." not in Path(reference).parts and Path(reference).parts[:1] == ("evidence",),
            "helper causality must belong to the run evidence")
    _, evidence_sha, _ = _snapshot(run / reference)
    require("sha256:" + evidence_sha in event["evidence_digests"].values(),
            "counted helper repair does not bind its causal evidence")
    if active:
        current_classification, current_attempt = owner._pending_repair(run, execution, owner._load_control(run, execution))
        require(current_classification == classification and current_attempt == attempt,
                "helper repair dispatch is no longer active")
    return {"repair_execution": execution, "dispatch_id": dispatch_id,
            "event_id": event["event_id"], "classification_id": classification["classification_id"],
            "dispatch_sha256": digest(attempt), "event_sha256": digest(event),
            "classification_sha256": digest(classification),
            "causality": {"path": reference, "sha256": evidence_sha}}, event


def _basis_pair(run, execution, *, expected_basis, expected_head, expected_plan):
    import workflow_execution as engine
    from workflow_support_revision import _basis, _helper_delta
    coordinator = engine._load_coordinator(run, execution)
    pointer = read(run / "objective-impact/execution" / (execution + ".json"))
    require(pointer.get("sha256") == expected_basis
            and pointer.get("path") == f"bases/{execution}/{expected_basis}.json",
            "selected helper basis changed before supersession")
    old = read(run / pointer["path"])
    require(engine.canonical_digest(old) == expected_basis and old.get("execution_id") == execution
            and old.get("plan_digest") == expected_plan == coordinator["plan_digest"],
            "helper repair basis or plan belongs to another target")
    checkout = Path(coordinator["integration_worktree"])
    require(coordinator.get("status") == "integrated" and coordinator.get("active_wave") is None
            and coordinator["integration_head"] == expected_head == engine.head(checkout)
            and engine.clean(checkout) and engine.branch(checkout) == coordinator["integration_branch"],
            "helper repair requires the unchanged clean integrated candidate")
    current = _basis(run, execution, coordinator, old)
    changed = _helper_delta(old, current)
    require(bool(changed), "successful composition has no helper-only change to supersede")
    return {"old_basis_sha256": expected_basis, "new_basis_sha256": engine.canonical_digest(current),
            "new_basis": current, "head": expected_head, "plan_sha256": expected_plan,
            "coordinator_sha256": digest(coordinator)}, changed


def _termination(run, reference, path, coordinator_session):
    require(path.absolute() == run / "factory/compositions" / reference / "helper-termination.json",
            "exact composition producer termination observation is required")
    value = read(path)
    require(set(value) == {"schema", "composition_sha256", "observer_session_sha256", "native_handle",
                          "status", "local_group_quiescent", "resources_quiescent", "observation", "evidence"}
            and value["schema"] == "workflow/composition-termination-v1"
            and value["composition_sha256"] == reference
            and value["observer_session_sha256"] == coordinator_session
            and value["status"] == "terminated" and value["local_group_quiescent"] is True
            and value["resources_quiescent"] is True
            and isinstance(value["native_handle"], str) and value["native_handle"]
            and isinstance(value["observation"], str) and value["observation"]
            and isinstance(value["evidence"], dict) and set(value["evidence"]) == {"producer", "processes", "resources"},
            "independent native, process and runtime quiescence is required")
    for kind, evidence in value["evidence"].items():
        proof = _evidence(run, evidence)
        require(proof.get("composition_id") == reference
                and proof.get("observer_session_sha256") == coordinator_session
                and proof.get("status") == ("terminated" if kind == "producer" else "quiescent"),
                "composition termination proof identity or outcome changed")
        if kind == "producer":
            require(proof.get("native_handle") == value["native_handle"], "native composition producer changed")
    return value


def _original(root):
    result = {}
    for name in ("operation.json", "attempt.json", "produced.json"):
        value, raw_sha, raw_bytes = _snapshot(root / name)
        result[name] = {"value": value, "sha256": raw_sha, "bytes": raw_bytes}
    require(result["operation.json"]["value"].get("status") == "verified",
            "only a fully produced successful composition can be superseded")
    return result


def _verify_original(root, saved):
    require(isinstance(saved, dict) and set(saved) == {"operation.json", "attempt.json", "produced.json"},
            "original successful composition inventory changed")
    for name, item in saved.items():
        require(isinstance(item, dict) and set(item) == {"value", "sha256", "bytes"}
                and isinstance(item["bytes"], str)
                and hashlib.sha256(item["bytes"].encode()).hexdigest() == item["sha256"]
                and json.loads(item["bytes"]) == item["value"], "original successful composition snapshot changed")
        if name != "operation.json":
            actual, sha, raw = _snapshot(root / name)
            require((actual, sha, raw) == (item["value"], item["sha256"], item["bytes"]),
                    "historical successful producer evidence changed")
    require(saved["operation.json"]["value"].get("status") == "verified", "original composition was not verified")


def _retained(run, root, intent, original):
    import workflow_execution as engine
    import workflow_composition as composition
    receipt = composition.proof(run, intent["execution_id"], reference=root.name, historical=True)["receipt"]
    operation = original["operation.json"]["value"]
    checkout = root / "checkout"
    require(operation.get("head") == receipt["head"] and operation.get("tree") == receipt["tree"]
            and checkout.resolve() in engine.worktrees(Path(intent["repository"]))
            and engine.clean(checkout) and engine.head(checkout) == receipt["head"],
            "successful composition checkout changed or lost its retained ownership")


def _review(review, changed):
    require(isinstance(review, dict) and set(review) == {"files", "code_review", "security_review", "checks"}
            and review["files"] == changed and review["code_review"] == review["security_review"] == "passed"
            and isinstance(review["checks"], list) and review["checks"]
            and all(isinstance(row, dict) and row.get("outcome") == "passed"
                    and isinstance(row.get("command"), str) and row["command"] for row in review["checks"]),
            "supersession requires exact reviewed helper-only changes")


def _saved_basis(run, execution, value, head, plan, identity):
    import workflow_execution as engine
    from workflow_support_revision import _helper_delta
    require(isinstance(value, dict) and set(value) == {"old_basis_sha256", "new_basis_sha256", "new_basis",
            "head", "plan_sha256", "coordinator_sha256"}
            and value["head"] == head and value["plan_sha256"] == plan
            and value["old_basis_sha256"] == identity
            and isinstance(value["coordinator_sha256"], str) and engine.SHA256_RE.fullmatch(value["coordinator_sha256"]),
            "retained helper basis target changed")
    old = read(run / "bases" / execution / (identity + ".json"))
    require(engine.canonical_digest(old) == identity and old.get("execution_id") == execution
            and old.get("plan_digest") == plan
            and engine.canonical_digest(value["new_basis"]) == value["new_basis_sha256"],
            "retained helper basis identity changed")
    changed = _helper_delta(old, value["new_basis"])
    require(bool(changed), "retained helper supersession has no helper delta")
    return changed


def supersession(run, reference):
    """Verify retained historical supersession; never authorize new validation."""
    import workflow_composition as composition
    require(isinstance(reference, str) and composition.SHA.fullmatch(reference), "invalid composition identity")
    root = run / "factory/compositions" / reference
    intent, value = read(root / "intent.json"), read(root / "helper-supersession.json")
    require(set(value) == {"schema", "execution_id", "composition_sha256", "observer_session_sha256", "original",
                         "authority", "candidate", "repair_owner", "helper_review", "termination_sha256"}
            and digest(intent) == reference and value.get("schema") == SCHEMA
            and value.get("composition_sha256") == reference
            and value.get("execution_id") == intent["execution_id"], "helper supersession identity changed")
    _verify_original(root, value["original"])
    authority, event = _authority(run, value["authority"]["repair_execution"], value["authority"]["dispatch_id"], active=False)
    require(authority == value["authority"], "retained helper repair authority changed")
    selected = [row for row in intent["checks"] if row["execution_id"] == intent["execution_id"]]
    require(selected and len({(row["basis_sha256"], row["plan_sha256"]) for row in selected}) == 1,
            "retained composition incoming basis is inconsistent")
    changed = _saved_basis(run, intent["execution_id"], value["candidate"], intent["candidate_head"],
                           selected[0]["plan_sha256"], selected[0]["basis_sha256"])
    shared = _saved_basis(run, authority["repair_execution"], value["repair_owner"], event["integration_commit"],
                         event["fingerprints"]["plan"].removeprefix("sha256:"),
                         event["fingerprints"]["basis"].removeprefix("sha256:"))
    require(changed == shared, "retained supersession does not share its charged helper revision")
    _review(value["helper_review"], changed)
    _termination(run, reference, root / "helper-termination.json", value["observer_session_sha256"])
    require(digest(read(root / "helper-termination.json")) == value["termination_sha256"],
            "retained composition termination observation changed")
    _retained(run, root, intent, value["original"])
    require(read(root / "operation.json") == {"status": "superseded", "supersession_sha256": digest(value)},
            "helper supersession publication changed")
    return value


def supersede(run, execution, reference, repair_execution, dispatch_id, helper_review, evidence, *, session):
    """Journal helper-only obsolescence, retaining successful acceptance as history."""
    import workflow_composition as composition
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    run = run.absolute()
    with lock(run.parent):
        current, _ = authorize_coordinator(run, session, owner="agentic-sdlc")
        require(isinstance(reference, str) and composition.SHA.fullmatch(reference), "exact composition identity is required")
        root = run / "factory/compositions" / reference
        journal_path = root / "helper-supersession.json"
        prior = read(journal_path) if journal_path.exists() else None
        if prior and read(root / "operation.json").get("status") == "superseded":
            value = supersession(run, reference)
            require(value["execution_id"] == execution
                    and value["authority"]["repair_execution"] == repair_execution
                    and value["authority"]["dispatch_id"] == dispatch_id
                    and helper_review.absolute().is_relative_to(run / "context")
                    and read(helper_review) == value["helper_review"]
                    and evidence.absolute() == root / "helper-termination.json", "supersession replay arguments changed")
            return {"status": "superseded", "supersession_sha256": digest(value),
                    "acceptance": "historical-only", "requires": "fresh-basis-candidate-and-composition-validation"}
        check_dispatch(run)
        composition.admission(run)
        selected_root, intent = composition._selected(run)
        require(selected_root == root and intent["execution_id"] == execution,
                "supersession must select the exact active aggregate")
        composition.execution_quiescent(run, execution)
        composition.execution_quiescent(run, repair_execution)
        require_quiescent(run)
        require_released(run)
        authority, event = _authority(run, repair_execution, dispatch_id, active=True)
        original = prior["original"] if prior else _original(root)
        _verify_original(root, original)
        require(read(root / "operation.json") == original["operation.json"]["value"],
                "successful composition operation changed before supersession")
        _retained(run, root, intent, original)
        require(intent["epoch"] == composition.binding(run, execution)
                and intent["epoch"]["epoch_sha256"] == composition.binding(run, repair_execution)["epoch_sha256"]
                and intent["checks"] == composition._checks(run, [*sorted(intent["incorporated"]), execution]),
                "composition epoch or frozen acceptance changed")
        import workflow_execution as engine
        repo = Path(intent["repository"])
        require(engine.clean(repo) and engine.head(repo) == intent["outer_head"]
                and engine.branch(repo) == intent["outer_branch"], "aggregate predecessor changed")
        selected = [row for row in intent["checks"] if row["execution_id"] == execution]
        require(selected and len({(row["basis_sha256"], row["plan_sha256"]) for row in selected}) == 1,
                "composition has inconsistent incoming basis identities")
        candidate, changed = _basis_pair(run, execution, expected_basis=selected[0]["basis_sha256"],
            expected_head=intent["candidate_head"], expected_plan=selected[0]["plan_sha256"])
        repair, shared = _basis_pair(run, repair_execution,
            expected_basis=event["fingerprints"]["basis"].removeprefix("sha256:"),
            expected_head=event["integration_commit"], expected_plan=event["fingerprints"]["plan"].removeprefix("sha256:"))
        require(changed == shared, "affected execution does not share the exact charged helper-only revision")
        require(helper_review.absolute().is_relative_to(run / "context"), "helper review must belong to the run context")
        review = read(helper_review)
        _review(review, changed)
        termination = _termination(run, reference, evidence, current["coordinator_session_sha256"])
        value = {"schema": SCHEMA, "execution_id": execution, "composition_sha256": reference,
                 "observer_session_sha256": current["coordinator_session_sha256"], "original": original,
                 "authority": authority, "candidate": candidate, "repair_owner": repair,
                 "helper_review": review, "termination_sha256": digest(termination)}
        require(prior is None or prior == value, "partial supersession changed its reviewed inputs")
        if prior is None:
            write(journal_path, value, exclusive=True)
        write(root / "operation.json", {"status": "superseded", "supersession_sha256": digest(value)})
        supersession(run, reference)
        return {"status": "superseded", "supersession_sha256": digest(value),
                "acceptance": "historical-only", "requires": "fresh-basis-candidate-and-composition-validation"}
