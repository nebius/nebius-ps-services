"""Typed continuation of repair obligations across sealed test revisions.

Publication observes an already finished replacement. It grants no worker,
execution, acceptance, commit or repair authority and never completes an old task.
"""

from pathlib import Path

import workflow_execution as engine
from workflow_source_revision import HASH, _save, private_record, require
from workflow_state import digest, read
from workflow_source_obligations import (
    ELIGIBILITY, _classifier, _historical_context, _origin, _revision_chain,
)

CARRY = "workflow/test-verification-carry-v1"
REVIEW = "workflow/test-verification-review-v1"
PROOF = "workflow/test-replacement-verification-v1"
CONTINUATION = "workflow/test-invalidation-continuation-v1"
COMPLETED_HELPER_REVIEW = "workflow/test-completed-helper-review-v1"


def _eligibility(run, execution, wave):
    """Select the replacement explicitly, including its quiescent completed wave."""
    owner = _classifier()
    pending = owner.pending_verification_obligations(run, execution)
    control = owner._load_control(run, execution)
    require(control["suspended_repairs"] == pending["suspension_chain"],
            "test continuation lineage changed")
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator.get("active_wave") == wave
            or coordinator.get("active_wave") is None
            and coordinator["status"] in {"integrated", "done"}
            and coordinator["wave_ids"][-1] == wave
            and read(engine.wave_path(run, execution, wave))["status"] == "done",
            "test continuation requires the current replacement frontier")
    frames = [owner._load_suspension(run, execution, identity)
              for identity in pending["suspension_chain"]]
    classification, dispatch = owner._pending_repair(run, execution, control)
    origins = {}
    for context in pending["contexts"]:
        _historical_context(run, execution, context)
        origin = _origin(run, execution, context["worker_result_receipt_sha256"])
        origin["revisions"] = _revision_chain(run, execution, origin["assignment"]["wave_id"], wave)
        origins[context["dispatch"]["dispatch_id"]] = origin
    return {"schema": ELIGIBILITY, "execution_id": execution, "pending": pending, "origins": origins,
            "invalidation_continuation": {"frames": frames, "active_dispatch": dispatch,
                                           "active_classification": classification,
                                           "invalidations": control["invalidations"]}}


def _dispatch_inventory(run, execution):
    rows = {}
    for path in sorted((run / "repairs" / execution / "dispatches").glob("*.json")):
        require(len(rows) < 4096 and not path.is_symlink() and HASH.fullmatch(path.stem),
                "test continuation dispatch inventory is invalid")
        value = read(path)
        require(value.get("dispatch_id") == path.stem, "test continuation dispatch identity changed")
        rows[path.stem] = digest(value)
    return rows


def _seals(run, execution):
    from workflow_revision import _read, _git, _raw_git
    directory = engine.execution_dir(run, execution)
    root = directory / "test-revisions"
    coordinator_path = directory / "coordinator.json"
    if not coordinator_path.exists() and not coordinator_path.is_symlink():
        require(not root.exists() and not root.is_symlink(), "orphaned test revision inventory")
        return {}
    coordinator = engine._load_coordinator(run, execution)
    history = coordinator.get("test_revisions", [])
    require(isinstance(history, list) and len(set(history)) == len(history), "test history is malformed")
    rows = {}
    for path in sorted(root.iterdir()) if root.exists() else []:
        require(path.is_dir() and not path.is_symlink() and HASH.fullmatch(path.name), "test revision path is invalid")
        prepared = _read(path / "prepare.json", "workflow/test-revision-prepare-v1")
        if not (path / "sealed.json").exists():
            require(coordinator.get("test_revision_id") == path.name
                    and coordinator["status"] == "test_revision_pending", "unowned partial test revision")
            continue
        sealed = _read(path / "sealed.json", "workflow/test-revision-sealed-v1")
        commit = _read(path / "commit.json", "workflow/test-revision-commit-v1")
        authority = _classifier().prepared_test_authority(
            run, execution, prepared["authority"]["classification_id"], path.name, require_active=False)
        require(prepared["execution_id"] == execution and prepared["revision_id"] == path.name
                and sealed["revision_id"] == path.name and prepared["authority"] == authority
                and sealed["prepare_sha256"] == prepared["sha256"]
                and sealed["sha256"] in history
                and all(sealed[key] == commit[key] for key in (
                    "revision_id", "parent", "tree", "message", "prepare_sha256", "review_sha256"))
                and sealed["parent"] == prepared["parent"], "sealed test authority changed")
        root_git = Path(coordinator["git_root"])
        require(_git(root_git, "rev-list", "--parents", "-n", "1", sealed["head"]).split()
                == [sealed["head"], prepared["parent"]]
                and _git(root_git, "rev-parse", sealed["head"] + "^{tree}") == sealed["tree"],
                "test revision is not its journaled direct child")
        changed = set(_git(root_git, "diff", "--no-renames", "--name-only",
                                 prepared["parent"], sealed["head"]).splitlines())
        require(changed and changed <= set(prepared["test_files"])
                and set(sealed["after"]) == set(prepared["test_files"]), "test revision scope changed")
        for name, before in prepared["test_files"].items():
            after = sealed["after"][name]
            require(before["mode"] == after["mode"]
                    and engine.sha256_bytes(_raw_git(root_git, "show", prepared["parent"] + ":" + name))
                    == before["sha256"]
                    and engine.sha256_bytes(_raw_git(root_git, "show", sealed["head"] + ":" + name))
                    == after["sha256"], "reviewed test bytes changed")
            for head, record in ((prepared["parent"], before), (sealed["head"], after)):
                entry = _raw_git(root_git, "ls-tree", "-z", head, "--", name).decode()
                require(entry.startswith(record["mode"] + " blob ")
                        and entry.endswith("\t" + name + "\0") and entry.count("\0") == 1,
                        "reviewed test mode changed")
        rows[path.name] = (prepared, sealed)
    require({row[1]["sha256"] for row in rows.values()} == set(history), "test history lost its seals")
    return rows


def _location(run, execution, revision):
    require(isinstance(revision, str) and HASH.fullmatch(revision), "test continuation identity is invalid")
    return engine.execution_dir(run, execution) / "test-obligations" / revision / "carry.json"


def _verify_carry(run, execution, path, *, value=None):
    from workflow_revision import _read
    value = _read(path, CARRY) if value is None else value
    require(value.get("schema") == CARRY
            and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"}),
            "test carry receipt changed")
    revision = value["revision_id"]
    require(path == _location(run, execution, revision) and value["execution_id"] == execution,
            "test carry identity changed")
    seals = _seals(run, execution)
    require(revision in seals, "test carry lost its seal")
    prepared, sealed = seals[revision]
    eligibility = value["eligibility"]
    continuation = eligibility["invalidation_continuation"]
    owner = _classifier()
    dispatches = value["dispatch_inventory"]
    require(isinstance(dispatches, dict) and 0 < len(dispatches) <= 4096
            and type(value["feature_dispatches"]) is int
            and value["feature_dispatches"] == len(dispatches)
            and revision in dispatches, "test continuation counter inventory changed")
    observed_dispatches = _dispatch_inventory(run, execution)
    require(all(observed_dispatches.get(identity) == fingerprint
                for identity, fingerprint in dispatches.items()),
            "test continuation lost its counted immutable dispatches")
    chain = eligibility["pending"]["suspension_chain"]
    frames = [owner._load_suspension(run, execution, identity) for identity in chain]
    require(frames and frames == continuation["frames"] and len(chain) <= 16
            and continuation["active_dispatch"]["dispatch_id"] == revision
            and continuation["active_classification"]["classification_id"] == prepared["authority"]["classification_id"]
            and continuation["active_classification"] == owner._load_classification(
                    run, execution, prepared["authority"]["classification_id"])
            and continuation["active_dispatch"] == read(run / "repairs" / execution / "dispatches" / (revision + ".json"))
            and continuation["active_classification"]["classification"] == "TEST_DEFECT"
            and continuation["active_classification"]["corrective_mode"] == "test_revision"
            and sealed["sha256"] == value["sealed_sha256"]
            and prepared["sha256"] == value["prepare_sha256"], "test continuation ancestry changed")
    contexts = [frame["context"] for frame in frames]
    contexts.append({"status": "remediating", "current_classification_id": continuation["active_classification"]["classification_id"],
                     "current_event_id": continuation["active_classification"]["event_id"],
                     "active_blocker": {"attempts": [continuation["active_dispatch"]]}})
    counts = [frame["feature_dispatches"] for frame in frames] + [value["feature_dispatches"]]
    expected_parents = {}
    for index, frame in enumerate(frames):
        next_event = owner._load_event(run, execution, contexts[index + 1]["current_event_id"])
        interrupted = owner._load_event(run, execution, frame["interruption_event_id"])
        classification, dispatch = owner._pending_repair(run, execution, frame["context"])
        require(interrupted["blocker_key"] == next_event["blocker_key"]
                and frame["dispatch_id"] == dispatch["dispatch_id"]
                and dispatch["dispatch_id"] in dispatches
                and type(counts[index]) is int and type(counts[index + 1]) is int
                and 0 < counts[index] < counts[index + 1]
                and all(row in continuation["invalidations"] for row in frame["invalidations"]),
                "test continuation interruption, counters or obligations changed")
        if (classification["classification"] == "ENVIRONMENT_DEFECT"
                and classification["corrective_mode"] == "existing_task_attempt"
                and owner.worker_verification_receipt(owner._load_event(
                    run, execution, classification["event_id"])) is not None):
            expected_parents[dispatch["dispatch_id"]] = chain[index]
    require(set(expected_parents) == set(eligibility["origins"])
            == {context["dispatch"]["dispatch_id"] for context in eligibility["pending"]["contexts"]}
            and len(expected_parents) == len(eligibility["pending"]["contexts"]),
            "test continuation omitted or duplicated original parents")
    for context in eligibility["pending"]["contexts"]:
        _historical_context(run, execution, context)
        event, classification, dispatch = (context[k] for k in ("event", "classification", "dispatch"))
        diagnosis = (owner._load_diagnosis(run, execution, classification["diagnosis_id"], event)
                     if classification.get("diagnosis_id") else None)
        require(context["diagnosis"] == diagnosis
                and context["suspension_reference"] == f"repairs/{execution}/suspended/{expected_parents[dispatch['dispatch_id']]}.json"
                and context["verification_contract"] == {
                    "original_environment_operation": event["operation"],
                    "original_oracle": diagnosis["regression_oracle"] if diagnosis else event["reproduction"],
                    "required_regression_test": diagnosis["required_regression_test"] if diagnosis else None,
                    "requires_original_assignment_validation": True, "requires_normal_task_completion": True},
                "test continuation original verification contract changed")
        origin = eligibility["origins"][context["dispatch"]["dispatch_id"]]
        observed = _origin(run, execution, context["worker_result_receipt_sha256"])
        require({k: v for k, v in origin.items() if k != "revisions"} == observed,
                "test continuation original assignment changed")
        revisions = _revision_chain(run, execution, origin["assignment"]["wave_id"], value["assignment"]["wave_id"])
        require(revisions == origin["revisions"] and revisions
                and all(row["kind"] == "test" for row in revisions), "test continuation crosses an unproved revision")
    require(owner._validated_invalidations(run, execution, continuation["invalidations"])
            == eligibility["pending"]["invalidations"], "test carry invalidation union changed")
    require(private_record(run, value["review_path"], "context") == value["review"], "test continuation review changed")
    if value["review"]["basis_upgrade_sha256"] is None and value["review"]["basis_followup_review"] is not None:
        require(_review(run, eligibility, value["assignment"], value["review_path"]) == value["review"]
                and _finished(run, execution, value["assignment"], historical=True,
                              followup_review=value["review"]["basis_followup_review"],
                              admitted_upgrade=value["completion"]["basis_upgrade"]) == value["completion"],
                "test continuation completed helper evidence changed")
    return value


def _inventory(run, execution):
    root = engine.execution_dir(run, execution) / "test-obligations"
    rows = []
    for directory in sorted(root.iterdir()) if root.exists() else []:
        require(directory.is_dir() and not directory.is_symlink() and HASH.fullmatch(directory.name),
                "test carry path is invalid")
        rows.append((directory / "carry.json", _verify_carry(run, execution, directory / "carry.json")))
    return rows


def carried_verification_required(run, execution, dispatch_id):
    """Missing carry evidence cannot turn a revised original task into generic prose."""
    require(isinstance(dispatch_id, str) and HASH.fullmatch(dispatch_id), "test dispatch identity is invalid")
    seals = _seals(run, execution)
    if not seals:
        return False
    owner = _classifier()
    dispatch = read(run / "repairs" / execution / "dispatches" / (dispatch_id + ".json"))
    classification = owner._load_classification(run, execution, dispatch["classification_id"])
    if classification["classification"] != "ENVIRONMENT_DEFECT" or classification.get("corrective_mode") != "existing_task_attempt":
        return False
    event = owner._load_event(run, execution, classification["event_id"])
    receipt = owner.worker_verification_receipt(event)
    if receipt is None:
        return False
    origin = _origin(run, execution, receipt)
    coordinator = engine._load_coordinator(run, execution)
    waves = coordinator["wave_ids"]
    original = waves.index(origin["assignment"]["wave_id"])
    return any(waves.index(prepared["wave_id"]) >= original for prepared, _sealed in seals.values())


def observe_test_invalidation_continuation(run, execution, parent_dispatch_id, *, admitted=None):
    matches = []
    for _path, carry in _inventory(run, execution):
        eligibility = carry["eligibility"]
        frames = eligibility["invalidation_continuation"]["frames"]
        if not any(frame["dispatch_id"] == parent_dispatch_id for frame in frames):
            continue
        matches.append({"schema": CONTINUATION, "execution_id": execution,
                        "parent_dispatch_id": parent_dispatch_id, "test_revision_id": carry["revision_id"],
                        "sealed_sha256": carry["sealed_sha256"], "carry_sha256": carry["sha256"],
                        "invalidations": eligibility["invalidation_continuation"]["invalidations"]})
    require(len(matches) <= 1, "test continuation is ambiguous")
    value = matches[0] if matches else None
    require(admitted is None or value == admitted, "test continuation replay changed")
    return value


def _completed_helper_basis(run, execution, assignment, review, *, historical, admitted):
    """Observe an explicit settled helper delta without renewing old acceptance."""
    import workflow_impact as impact
    from workflow_support_revision import _helper_delta
    require(isinstance(review, dict)
            and set(review) == {"schema", "execution_id", "assignment_digest",
                                "from_basis_sha256", "to_basis_sha256", "files"}
            and review["schema"] == COMPLETED_HELPER_REVIEW
            and review["execution_id"] == execution
            and review["assignment_digest"] == assignment["assignment_digest"]
            and review["from_basis_sha256"] == assignment["basis_sha256"]
            and isinstance(review["to_basis_sha256"], str)
            and HASH.fullmatch(review["to_basis_sha256"]),
            "completed helper review does not bind the accepted assignment")
    old_sha, new_sha = review["from_basis_sha256"], review["to_basis_sha256"]
    old = read(run / "bases" / execution / (old_sha + ".json"))
    new = read(run / "bases" / execution / (new_sha + ".json"))
    require(impact.canonical_digest(old) == old_sha and impact.canonical_digest(new) == new_sha,
            "completed helper review lost its immutable bases")
    changed = _helper_delta(old, new)
    require(changed and review["files"] == changed,
            "completed helper review changed non-helper inputs or omitted helper identities")
    proof = {"schema": "workflow/test-completed-helper-proof-v1", "review": review,
             "review_sha256": digest(review)}
    if historical:
        require(admitted == proof, "historical completed helper proof changed")
        return proof
    require(admitted is None, "current completed helper observation has historical authority")
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator["status"] in {"integrated", "done"} and coordinator.get("active_wave") is None,
            "completed helper proof requires a drained integrated candidate")
    selected = read(impact._basis_path(run, execution))
    require(selected == {"schema": "workflow/execution-basis-pointer-v2",
                         "path": f"bases/{execution}/{new_sha}.json", "sha256": new_sha}
            and impact.verify_execution(run, execution, coordinator["plan_digest"],
                                        Path(coordinator["selected_project_root"])) == new,
            "completed helper proof requires normal current helper settlement")
    return proof


def _finished(run, execution, assignment, *, historical=False, current_observation=False,
              upgrade_sha256=None, followup_review=None, admitted_upgrade=None):
    """Verify original completion; first carry use also retains present-day gates."""
    from workflow_resources import require_released
    from workflow_task_acceptance import verify_task
    wave, task = assignment["wave_id"], assignment["task_id"]
    engine._validate_assignment_record(assignment)
    state = read(engine.task_path(run, execution, wave, task))
    result = read(engine.result_path(run, execution, wave, task))
    require(read(engine.assignment_path(run, execution, wave, task)) == assignment
            and state["status"] == "finished" and result["assignment_digest"] == assignment["assignment_digest"],
            "test replacement has not normally finished")
    engine._validate_result_record(result, assignment)
    acceptance = verify_task(assignment, result["attempt"], result["tree"])
    admission = read(engine.execution_dir(run, execution) / "admissions" / (task + ".json"))
    path = Path(admission.get("termination_path", ""))
    require(path.parent == engine.execution_dir(run, execution) / "terminations", "replacement termination escaped owner")
    termination = read(path)
    require(admission["schema"] == "workflow/result-admission-v1" and admission["task_id"] == task
            and admission["assignment_digest"] == assignment["assignment_digest"]
            and admission["basis_sha256"] == assignment["basis_sha256"]
            and admission["result_digest"] == result["result_digest"]
            and admission["termination_sha256"] == engine.sha256_json(termination)
            and termination["assignment_digest"] == assignment["assignment_digest"]
            and termination["worker_session_hash"] == result["worker_session_hash"]
            and termination["status"] == "terminated" and termination["native_handle"] and termination["observation"],
            "test replacement lacks exact admitted native completion")
    upgrade = None
    if upgrade_sha256 is not None:
        from workflow_phase_upgrade import observe_completed_basis
        require(not historical or admitted_upgrade is not None,
                "historical helper upgrade lost its admitted proof")
        upgrade = observe_completed_basis(run, execution, assignment, upgrade_sha256,
                                          followup_review=followup_review,
                                          admitted=admitted_upgrade if historical else None)
    elif followup_review is not None:
        upgrade = _completed_helper_basis(run, execution, assignment, followup_review,
                                          historical=historical, admitted=admitted_upgrade)
    else:
        require(admitted_upgrade is None and followup_review is None, "helper upgrade proof has no explicit review")
    if not historical and upgrade is None:
        engine._assert_current_assignment(run, execution, engine._load_coordinator(run, execution), assignment)
    if not historical or current_observation:
        from workflow_objectives import validate_run, _writers_quiescent
        from workflow_validation import require_quiescent
        require(termination["observer_session_hash"] == validate_run(run)[0]["coordinator_session_sha256"],
                "replacement observer is foreign")
        require_quiescent(run, execution)
        require_released(run)
        _writers_quiescent(run)
    return {"result_digest": result["result_digest"], "admission_sha256": digest(admission),
            "acceptance_sha256": acceptance, "tree": result["tree"], "head": result["head"],
            "basis_upgrade": upgrade}


def _review(run, eligibility, assignment, review_path):
    from workflow_task_acceptance import assignment_policy
    value = private_record(run, review_path, "context")
    origins = eligibility["origins"]
    require(set(value) == {"schema", "revision_id", "assignment_digest", "parents", "basis_upgrade_sha256", "basis_followup_review"}
            and value["schema"] == REVIEW
            and value["revision_id"] == eligibility["invalidation_continuation"]["active_dispatch"]["dispatch_id"]
            and value["assignment_digest"] == assignment["assignment_digest"]
            and (value["basis_upgrade_sha256"] is None
                 or isinstance(value["basis_upgrade_sha256"], str)
                 and HASH.fullmatch(value["basis_upgrade_sha256"]))
            and (value["basis_followup_review"] is None
                 or isinstance(value["basis_followup_review"], dict))
            and isinstance(value["parents"], dict) and set(value["parents"]) == set(origins),
            "test verification review does not bind every parent")
    policy = assignment_policy(assignment)
    require(policy is not None, "test replacement has no acceptance policy")
    checks = {row["id"]: row for row in policy["criteria"] if row["disposition"] == "check" and row["purpose"] == "implementation"}
    for dispatch, origin in origins.items():
        old_policy = assignment_policy(origin["assignment"])
        require(old_policy is not None, "original assignment has no acceptance policy")
        original = {row["id"]: row for row in old_policy["criteria"] if row["disposition"] == "check" and row["purpose"] == "implementation"}
        parent = value["parents"][dispatch]
        require(set(parent) == {"original_criteria", "operation_criteria", "reviews"}
                and isinstance(parent["original_criteria"], dict) and set(parent["original_criteria"]) == set(original)
                and original and isinstance(parent["operation_criteria"], list) and parent["operation_criteria"]
                and len(parent["operation_criteria"]) == len(set(parent["operation_criteria"]))
                and set(parent["operation_criteria"]) <= set(checks)
                and isinstance(parent["reviews"], dict)
                and set(parent["reviews"]) == {"original_environment_operation", "original_oracle", "criteria_preservation"}
                and all(isinstance(v, str) and 0 < len(v.strip()) <= 4096 for v in parent["reviews"].values()),
                "original operation and oracle need a complete bounded review")
        for old, new in parent["original_criteria"].items():
            require(isinstance(new, str) and new in checks
                    and original[old]["check"] == checks[new]["check"],
                    "replacement must execute each unchanged original check definition")
    return value


def publish_test_verification(run, execution, wave, task, review_path, session):
    """Freeze reviewed continuation only after normal fresh-task acceptance/admission."""
    from workflow_objectives import authorize_coordinator, check_dispatch
    owner = _classifier()
    with engine._execution_transition_lock(run, execution), owner._transition_lock(run, execution):
        authorize_coordinator(run, session)
        check_dispatch(run)
        eligibility = _eligibility(run, execution, wave)
        active = eligibility["invalidation_continuation"]
        revision = active["active_dispatch"]["dispatch_id"]
        require(active["active_classification"]["classification"] == "TEST_DEFECT"
                and active["active_classification"]["corrective_mode"] == "test_revision"
                and active["frames"], "publication needs pending repair parents under a TEST revision")
        seals = _seals(run, execution)
        require(revision in seals, "current test revision is not sealed")
        prepared, sealed = seals[revision]
        assignment = read(engine.assignment_path(run, execution, wave, task))
        require(assignment["basis_sha256"] != prepared["basis_sha256"]
                and assignment["wave_id"] != prepared["wave_id"]
                and engine._is_ancestor(Path(assignment["git_root"]), sealed["head"], assignment["base_head"]),
                "replacement must descend from the exact sealed test correction")
        for origin in eligibility["origins"].values():
            require(origin["revisions"] and all(row["kind"] == "test" for row in origin["revisions"]),
                    "test continuation requires a complete test-only revision chain")
        review = _review(run, eligibility, assignment, review_path)
        completion = _finished(run, execution, assignment,
                               upgrade_sha256=review["basis_upgrade_sha256"],
                               followup_review=review["basis_followup_review"])
        path = _location(run, execution, revision)
        payload = {"schema": CARRY, "execution_id": execution, "revision_id": revision,
                              "prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"],
                              "eligibility": eligibility, "assignment": assignment, "completion": completion,
                              "feature_dispatches": owner._load_control(run, execution)["feature_dispatches"],
                              "dispatch_inventory": _dispatch_inventory(run, execution),
                              "review": review, "review_path": str(Path(review_path).absolute())}
        _verify_carry(run, execution, path, value={**payload, "sha256": digest(payload)})
        receipt = _save(path, payload)
        return {"path": str(path.relative_to(run)), **receipt}


def observe_replacement_verification(run, execution, dispatch_id, reference, *, admitted=None):
    rows = [(path, carry) for path, carry in _inventory(run, execution)
            if dispatch_id in carry["eligibility"]["origins"]]
    require(len(rows) == 1, "test replacement needs one exact immutable carry")
    path, carry = rows[0]
    require(reference == str(path.relative_to(run)), "test replacement reference is not canonical")
    require(_review(run, carry["eligibility"], carry["assignment"], carry["review_path"]) == carry["review"],
            "test replacement criteria changed")
    # Publication already admitted this exact completion. A later first ENV
    # observation must not renew that assignment against a newer execution basis.
    completion = _finished(run, execution, carry["assignment"], historical=True,
                           current_observation=admitted is None,
                           upgrade_sha256=carry["review"]["basis_upgrade_sha256"],
                           followup_review=carry["review"]["basis_followup_review"],
                           admitted_upgrade=carry["completion"]["basis_upgrade"])
    require(completion == carry["completion"], "test replacement completion changed")
    value = {"schema": PROOF, "execution_id": execution, "dispatch_id": dispatch_id,
             "carry_sha256": carry["sha256"], "assignment_digest": carry["assignment"]["assignment_digest"],
             "basis_sha256": carry["assignment"]["basis_sha256"], **completion,
             "original_task_completed": False, "replacement_task_completed": True}
    require(admitted is None or value == admitted, "test replacement replay changed")
    return value
