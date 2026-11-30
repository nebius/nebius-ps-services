"""Exact inherited ENV verification, without transferring worker or budget authority."""

import sys
from pathlib import Path

import workflow_execution as engine
from workflow_source_revision import HASH, _save, private_record, require
from workflow_state import digest, read

ELIGIBILITY = "workflow/inherited-verification-eligibility-v1"
CARRY = "workflow/source-verification-carry-v1"
BINDING = "workflow/source-verification-binding-v1"
REVIEW = "workflow/source-verification-review-v1"
PROOF = "workflow/source-replacement-verification-v1"


def _classifier():
    scripts = str(Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import repair_control
    return repair_control


def _historical_context(run, execution, context):
    owner = _classifier()
    event, classification, dispatch = (context[k] for k in ("event", "classification", "dispatch"))
    require(owner._load_event(run, execution, event["event_id"]) == event
            and owner._load_classification(run, execution, classification["classification_id"]) == classification
            and read(run / "repairs" / execution / "dispatches" / (dispatch["dispatch_id"] + ".json")) == dispatch,
            "inherited verification immutable repair evidence changed")
    require(classification["classification"] == "ENVIRONMENT_DEFECT"
            and classification["corrective_mode"] == "existing_task_attempt"
            and dispatch["classification_id"] == classification["classification_id"]
            and dispatch["event_id"] == event["event_id"]
            and event["evidence_digests"]["worker_result"] == "sha256:" + context["worker_result_receipt_sha256"],
            "only exact inherited environment obligations may continue")


def _origin(run, execution, receipt_sha):
    """Find a real original attempt, including immutable helper assignment ancestry."""
    from workflow_support_revision import _revision, _selected_revision
    from workflow_worker_results import read_receipt
    directory = engine.execution_dir(run, execution)
    matches = []
    for path in (directory / "worker-results").glob("*/*.json"):
        receipt = read(path)
        if receipt.get("receipt_sha256") != receipt_sha:
            continue
        wave, task = path.parent.name, receipt["worker_result"]["task_id"]
        selected_path = engine.assignment_path(run, execution, wave, task)
        assignment = read(selected_path)
        chain = []
        selected = _selected_revision(run, assignment)
        while assignment["assignment_digest"] != receipt["assignment_digest"]:
            require(selected is not None and len(chain) < 64, "original ENV assignment is not in admitted helper ancestry")
            revision, prior, _ = selected
            chain.append(revision["receipt_sha256"])
            assignment = prior
            prior_path = Path(revision["old_assignment_path"])
            selected = (_revision(run, execution, prior_path.parent.name)
                        if prior_path.name == "assignment.json" else None)
        engine._validate_assignment_record(assignment)
        source_path, verified = read_receipt(assignment, {
            "attempt": receipt["attempt"], "worker_session_hash": receipt["worker_session_hash"]})
        require(source_path == path and verified["worker_result"]["status"] == "blocked",
                "inherited environment origin is not its original blocked attempt")
        matches.append({"assignment": assignment, "receipt_path": str(path.relative_to(run)),
                        "receipt_sha256": receipt_sha, "helper_chain": chain})
    require(len(matches) == 1, "inherited environment receipt is missing or ambiguous")
    return matches[0]


def _revision_chain(run, execution, first_wave, last_wave):
    from workflow_revision import _directory, _history_key, _read
    from workflow_revision_retirement import observe_sealed_termination
    coordinator = engine._load_coordinator(run, execution)
    waves = coordinator["wave_ids"]
    require(first_wave in waves and last_wave in waves and waves.index(first_wave) <= waves.index(last_wave),
            "inherited verification wave order changed")
    result = []
    for wave_id in waves[waves.index(first_wave):waves.index(last_wave)]:
        wave = read(engine.wave_path(run, execution, wave_id))
        kinds = [kind for kind in ("test", "design", "validation", "source") if wave.get(kind + "_revision_id")]
        require(wave["status"] == "superseded" and len(kinds) == 1,
                "inherited verification has an unproved intervening wave")
        kind = kinds[0]
        revision = wave[kind + "_revision_id"]
        directory = _directory(run, execution, revision, kind)
        prepared = _read(directory / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
        sealed = _read(directory / "sealed.json", f"workflow/{kind}-revision-sealed-v1")
        require(sealed["sha256"] in coordinator.get(_history_key(kind), [])
                and sealed["prepare_sha256"] == prepared["sha256"], "inherited revision history is unadmitted")
        for row in prepared["writers"]:
            observe_sealed_termination(run, execution, wave_id, row["task_id"])
        result.append({"wave_id": wave_id, "kind": kind, "revision_id": revision,
                       "sealed_sha256": sealed["sha256"], "prepare_sha256": prepared["sha256"]})
    return result


def inherited_verification_eligibility(run, execution, *, admitted=None):
    owner = _classifier()
    pending = owner.pending_verification_obligations(run, execution)
    control = owner._load_control(run, execution)
    require(control["suspended_repairs"] == pending["suspension_chain"], "source continuation lineage changed")
    frames = [owner._load_suspension(run, execution, identity) for identity in pending["suspension_chain"]]
    active_classification, active_dispatch = owner._pending_repair(run, execution, control)
    coordinator = engine._load_coordinator(run, execution)
    last = coordinator.get("active_wave")
    require(last is not None, "inherited verification needs the exact stopped current wave")
    origins = {}
    for context in pending["contexts"]:
        _historical_context(run, execution, context)
        origin = _origin(run, execution, context["worker_result_receipt_sha256"])
        origin["revisions"] = _revision_chain(run, execution, origin["assignment"]["wave_id"], last)
        origins[context["dispatch"]["dispatch_id"]] = origin
    value = {"schema": ELIGIBILITY, "execution_id": execution, "pending": pending, "origins": origins,
             "invalidation_continuation": {"frames": frames, "active_dispatch": active_dispatch,
                                            "active_classification": active_classification,
                                            "invalidations": control["invalidations"]}}
    require(admitted is None or value == admitted, "inherited verification eligibility changed")
    from workflow_state import stable
    require(len(stable(value)) <= 4 * 1024 * 1024, "inherited verification proof exceeds private bound")
    return value


def publish_carry(run, execution, prepared, intent, head, objective):
    from workflow_revision import _directory
    value = prepared["source"]["inherited_verification"]
    require(value["schema"] == ELIGIBILITY and value["execution_id"] == execution,
            "prepared verification eligibility changed")
    for context in value["pending"]["contexts"]:
        _historical_context(run, execution, context)
    return _save(_directory(run, execution, prepared["revision_id"], "source") / "carry.json", {
        "schema": CARRY, "execution_id": execution, "revision_id": prepared["revision_id"],
        "prepare_sha256": prepared["sha256"], "commit_sha256": intent["sha256"],
        "head": head, "objective_sha256": objective["sha256"], "eligibility": value,
    })


def _inventory(run, execution, *, allow_pending=False):
    """A missing/partial carry is never equivalent to no inherited obligation."""
    from workflow_revision import _read
    directory = engine.execution_dir(run, execution)
    root = directory / "source-revisions"
    coordinator_path = directory / "coordinator.json"
    if not coordinator_path.exists() and not coordinator_path.is_symlink():
        require(not root.exists() and not root.is_symlink(), "orphaned source carry inventory")
        return []
    coordinator = engine._load_coordinator(run, execution)
    history = coordinator.get("source_revisions", [])
    require(isinstance(history, list) and len(set(history)) == len(history), "source history is malformed")
    rows = []
    for path in sorted(root.iterdir()) if root.exists() else []:
        require(path.is_dir() and not path.is_symlink() and HASH.fullmatch(path.name), "source inventory path is invalid")
        prepared = _read(path / "prepare.json", "workflow/source-revision-prepare-v1")
        if allow_pending and not (path / "sealed.json").exists():
            require(coordinator.get("source_revision_id") == path.name
                    and coordinator["status"] == "source_revision_pending"
                    and prepared["execution_id"] == execution and prepared["revision_id"] == path.name,
                    "unrelated partial source inventory is unowned")
            continue
        sealed = _read(path / "sealed.json", "workflow/source-revision-sealed-v1")
        carry = _read(path / "carry.json", CARRY)
        require(sealed["sha256"] in history and sealed["revision_id"] == path.name
                and prepared["execution_id"] == execution and prepared["revision_id"] == path.name
                and sealed["prepare_sha256"] == carry["prepare_sha256"] == prepared["sha256"]
                and sealed["commit_sha256"] == carry["commit_sha256"]
                and sealed["carry_sha256"] == carry["sha256"]
                and carry["eligibility"] == prepared["source"]["inherited_verification"]
                and carry["head"] == sealed["head"] and carry["objective_sha256"] == sealed["objective"]["sha256"],
                "source carry is absent, incomplete or inconsistent")
        from workflow_source_amendment import verify_journal_amendment
        verify_journal_amendment(run, prepared, sealed)
        rows.append((path, prepared, sealed, carry))
    require({row[2]["sha256"] for row in rows} == set(history), "source history lost its carry inventory")
    return rows


def carried_verification_required(run, execution, dispatch_id):
    require(isinstance(dispatch_id, str) and HASH.fullmatch(dispatch_id), "carried dispatch identity is invalid")
    return any(dispatch_id in carry["eligibility"]["origins"] for _, _, _, carry in _inventory(run, execution))


def observe_source_invalidation_continuation(run, execution, parent_dispatch_id, *, admitted=None):
    """Sealed lineage can retain additional gates, never assert that they passed."""
    owner = _classifier()
    matches = []
    for _path, _prepared, sealed, carry in _inventory(run, execution, allow_pending=True):
        continuation = carry["eligibility"]["invalidation_continuation"]
        chain = carry["eligibility"]["pending"]["suspension_chain"]
        frames = continuation["frames"]
        require(len(chain) == len(frames)
                and [owner._load_suspension(run, execution, identity) for identity in chain] == frames,
                "source continuation immutable lineage changed")
        if not any(frame["dispatch_id"] == parent_dispatch_id for frame in frames):
            continue
        require(continuation["active_dispatch"]["dispatch_id"] == sealed["revision_id"]
                and continuation["active_classification"]["classification"] == "SPEC_GAP",
                "invalidation continuation is not the exact sealed specification repair")
        matches.append({"schema": "workflow/source-invalidation-continuation-v1", "execution_id": execution,
                        "parent_dispatch_id": parent_dispatch_id, "source_revision_id": sealed["revision_id"],
                        "sealed_sha256": sealed["sha256"], "carry_sha256": carry["sha256"],
                        "objective_sha256": carry["objective_sha256"], "suspension_chain": chain,
                        "ancestor_dispatch_ids": [frame["dispatch_id"] for frame in frames],
                        "invalidations": continuation["invalidations"]})
    require(len(matches) <= 1, "source invalidation continuation is ambiguous")
    value = matches[0] if matches else None
    require(admitted is None or value == admitted, "source invalidation continuation replay changed")
    return value


def _find_carry(run, execution, dispatch_id, *, historical=False):
    rows = [row for row in _inventory(run, execution, allow_pending=historical)
            if dispatch_id in row[3]["eligibility"]["origins"]]
    require(len(rows) == 1, "verification continuation needs one exact source carry")
    return rows[0]


def bind_source_verification(run, execution, dispatch_id, wave, task, review_path, session):
    """Bind an actual allocated fresh task before claim; grant no execution authority."""
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_task_acceptance import assignment_policy
    with engine._execution_transition_lock(run, execution):
        authorize_coordinator(run, session)
        check_dispatch(run)
        location, prepared, sealed, carry = _find_carry(run, execution, dispatch_id)
        coordinator = engine._load_coordinator(run, execution)
        assignment = read(engine.assignment_path(run, execution, wave, task))
        state = read(engine.task_path(run, execution, wave, task))
        engine._validate_assignment_record(assignment)
        engine._assert_current_assignment(run, execution, coordinator, assignment)
        require(state["status"] == "assigned" and not state.get("worker_session_hash") and not state.get("attempt")
                and assignment["base_head"] == coordinator["integration_head"]
                and engine._is_ancestor(Path(coordinator["git_root"]), sealed["head"], assignment["base_head"])
                and assignment["basis_sha256"] != prepared["basis_sha256"]
                and assignment["wave_id"] != prepared["wave_id"], "replacement must be freshly allocated before claim")
        policy = assignment_policy(assignment)
        origin = carry["eligibility"]["origins"][dispatch_id]
        old_policy = assignment_policy(origin["assignment"])
        require(policy is not None and old_policy is not None, "replacement lacks frozen acceptance policies")
        checks = {row["id"] for row in policy["criteria"] if row["disposition"] == "check"
                  and row["purpose"] == "implementation"}
        original = {row["id"] for row in old_policy["criteria"] if row["disposition"] == "check"
                    and row["purpose"] == "implementation"}
        review = private_record(run, review_path, "context")
        require(set(review) == {"schema", "dispatch_id", "carry_sha256", "assignment_digest",
                                "original_criteria", "operation_criteria", "reviews"}
                and review["schema"] == REVIEW and review["dispatch_id"] == dispatch_id
                and review["carry_sha256"] == carry["sha256"]
                and review["assignment_digest"] == assignment["assignment_digest"]
                and isinstance(review["original_criteria"], dict) and set(review["original_criteria"]) == original
                and all(isinstance(v, list) and v and len(v) == len(set(v)) and set(v) <= checks
                        for v in review["original_criteria"].values())
                and isinstance(review["operation_criteria"], list) and review["operation_criteria"]
                and len(review["operation_criteria"]) == len(set(review["operation_criteria"]))
                and set(review["operation_criteria"]) <= checks
                and isinstance(review["reviews"], dict)
                and set(review["reviews"]) == {"original_environment_operation", "original_oracle", "criteria_preservation"}
                and all(isinstance(v, str) and 0 < len(v.strip()) <= 4096 for v in review["reviews"].values()),
                "replacement review must map every original check and environment operation to executable criteria")
        context = next(row for row in carry["eligibility"]["pending"]["contexts"]
                       if row["dispatch"]["dispatch_id"] == dispatch_id)
        _historical_context(run, execution, context)
        receipt = _save(location / "bindings" / (dispatch_id + ".json"), {
            "schema": BINDING, "execution_id": execution, "dispatch_id": dispatch_id,
            "carry_sha256": carry["sha256"], "source_revision_id": sealed["revision_id"],
            "assignment": assignment, "review": review, "review_path": str(Path(review_path).absolute()),
            "original_policy_sha256": digest(old_policy), "replacement_policy_sha256": digest(policy),
        })
        return {"path": str((location / "bindings" / (dispatch_id + ".json")).relative_to(run)), **receipt}


def observe_replacement_verification(run, execution, dispatch_id, reference, *, admitted=None):
    """Read actual finish/admission and producer acceptance; historical replay grants no effects."""
    from workflow_resources import require_released
    from workflow_revision import _read
    from workflow_task_acceptance import assignment_policy, verify_task
    location, _prepared, sealed, carry = _find_carry(run, execution, dispatch_id, historical=admitted is not None)
    path = location / "bindings" / (dispatch_id + ".json")
    require(reference == str(path.relative_to(run)), "replacement reference is not the canonical binding")
    binding = _read(path, BINDING)
    assignment = binding["assignment"]
    engine._validate_assignment_record(assignment)
    wave, task = assignment["wave_id"], assignment["task_id"]
    require(binding["dispatch_id"] == dispatch_id and binding["execution_id"] == execution
            and binding["carry_sha256"] == carry["sha256"]
            and binding["source_revision_id"] == sealed["revision_id"]
            and private_record(run, binding["review_path"], "context") == binding["review"]
            and digest(assignment_policy(assignment)) == binding["replacement_policy_sha256"],
            "replacement binding changed")
    state = read(engine.task_path(run, execution, wave, task))
    result = read(engine.result_path(run, execution, wave, task))
    # A later helper-only assignment must be bound explicitly, never inferred here.
    require(read(engine.assignment_path(run, execution, wave, task)) == assignment
            and state["status"] == "finished" and result["assignment_digest"] == assignment["assignment_digest"],
            "replacement has not normally finished its exact bound assignment")
    engine._validate_result_record(result, assignment)
    acceptance = verify_task(assignment, result["attempt"], result["tree"])
    admission = read(engine.execution_dir(run, execution) / "admissions" / (task + ".json"))
    termination_path = Path(admission.get("termination_path", ""))
    require(termination_path.parent == engine.execution_dir(run, execution) / "terminations",
            "replacement admission termination escapes its owner")
    termination = read(termination_path)
    require(admission["schema"] == "workflow/result-admission-v1"
            and admission["task_id"] == task and admission["assignment_digest"] == assignment["assignment_digest"]
            and admission["basis_sha256"] == assignment["basis_sha256"]
            and admission["result_digest"] == result["result_digest"]
            and admission["termination_sha256"] == engine.sha256_json(termination)
            and termination["assignment_digest"] == assignment["assignment_digest"]
            and termination["worker_session_hash"] == result["worker_session_hash"]
            and termination["status"] == "terminated" and termination["native_handle"] and termination["observation"],
            "replacement lacks exact admitted native completion")
    if admitted is None:
        from workflow_objectives import validate_run
        from workflow_validation import require_quiescent
        coordinator = engine._load_coordinator(run, execution)
        engine._assert_current_assignment(run, execution, coordinator, assignment)
        require(termination["observer_session_hash"] == validate_run(run)[0]["coordinator_session_sha256"],
                "replacement completion observer is foreign")
        require_quiescent(run, execution)
        require_released(run)
    value = {"schema": PROOF, "execution_id": execution, "dispatch_id": dispatch_id,
             "carry_sha256": carry["sha256"], "binding_sha256": binding["sha256"],
             "assignment_digest": assignment["assignment_digest"], "basis_sha256": assignment["basis_sha256"],
             "result_digest": result["result_digest"], "admission_sha256": digest(admission),
             "acceptance_sha256": acceptance, "tree": result["tree"], "head": result["head"],
             "original_task_completed": False, "replacement_task_completed": True}
    require(admitted is None or value == admitted, "replacement verification replay changed")
    return value
