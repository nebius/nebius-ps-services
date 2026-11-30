"""Typed baseline revision for a quiescent, unmerged worker wave."""

from pathlib import Path
from dataclasses import replace
import re
import stat
import subprocess
import sys

import workflow_execution as engine
from workflow_objectives import authorize_coordinator, check_dispatch, validate_run
from workflow_publication import _basis
from workflow_reconcile import termination, observe_termination, validate_retained_wave
from workflow_resources import require_released
from workflow_state import try_lock, digest, lock, read, write


def _fail(message):
    raise engine.ExecutionError("REVISION_INVALID", message)


def _pending_kind(coordinator):
    for kind in ("design", "test", "validation", "source"):
        if coordinator["status"] == f"{kind}_revision_pending":
            return kind
    _fail("execution has no pending typed revision")


def prepare_design_revision(run_dir, execution, classification_id, dispatch_id, terminations, session):
    return _prepare_revision(run_dir, execution, classification_id, dispatch_id, terminations, session, "design")


def prepare_test_revision(run_dir, execution, classification_id, dispatch_id, terminations, files, session,
                          *, helper_review=None):
    if (not isinstance(files, list) or not 1 <= len(files) <= 32
            or any(not isinstance(name, str) for name in files) or len(set(files)) != len(files)):
        _fail("test revision requires one to 32 unique exact file paths")
    return _prepare_revision(run_dir, execution, classification_id, dispatch_id, terminations, session, "test", files,
                             helper_review=helper_review)


def seal_design_revision(run_dir, execution, revision_id, operation_id, message, session):
    return _seal_revision(run_dir, execution, revision_id, operation_id, message, session, "design")


def seal_test_revision(run_dir, execution, revision_id, review_path, message, session):
    return _seal_revision(run_dir, execution, revision_id, review_path, message, session, "test")


def prepare_validation_revision(run_dir, execution, classification_id, dispatch_id,
                                terminations, formatter, session, *, helper_review=None):
    return _prepare_revision(run_dir, execution, classification_id, dispatch_id,
                             terminations, session, "validation", formatter=formatter,
                             helper_review=helper_review)


def seal_validation_revision(run_dir, execution, revision_id, review_path, message, session):
    return _seal_revision(run_dir, execution, revision_id, review_path, message, session, "validation")


def prepare_source_revision(run_dir, execution, classification_id, dispatch_id,
                            terminations, declaration_path, session, *, helper_review=None):
    return _prepare_revision(run_dir, execution, classification_id, dispatch_id,
                             terminations, session, "source", formatter=declaration_path,
                             helper_review=helper_review)


def _test_files(run_dir, execution, coordinator, files):
    """Mechanical scope guard; the TDD owner still reviews test-only semantics."""
    integration = Path(coordinator["integration_worktree"])
    scope = Path(coordinator["project_scope"])
    basis = read(run_dir / "bases" / execution / (_basis(run_dir, execution) + ".json"))
    policy = basis.get("task_acceptance_policy")
    protected = {(scope / "docs" / f"{name}.md").as_posix() for name in ("requirements", "design")}
    if policy is not None:
        if engine.canonical_digest(policy) != basis.get("task_acceptance_policy_sha256"):
            _fail("frozen acceptance policy changed")
        for task in policy["tasks"].values():
            for criterion in task["criteria"]:
                check = criterion.get("check") or {}
                protected.update((scope / name).as_posix() for name in check.get("harness", {}))
    result = {}
    for name in files:
        relative = Path(name)
        if (not name or relative.is_absolute() or relative.as_posix() != name
                or ".." in relative.parts or not relative.is_relative_to(scope)
                or any(part in {".git", ".codex", ".claude"} for part in relative.parts)
                or relative.name in {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md"}
                or name in protected):
            _fail("test file is outside scope or protected")
        path = integration / relative
        engine._reject_symlink_components(path, "test revision file")
        try:
            metadata = path.stat()
        except OSError:
            _fail("selected test revision file is unavailable")
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                or metadata.st_size > 1048576):
            _fail("test revision files must be bounded regular single-link files")
        entry = _raw_git(integration, "ls-tree", "-z", "HEAD", "--", name).decode()
        mode = "100755" if metadata.st_mode & 0o111 else "100644"
        if not re.fullmatch(r"100(?:644|755) blob [0-9a-f]{40,64}\t" + re.escape(name) + "\0", entry):
            _fail("test revision files must already be tracked regular files")
        if not entry.startswith(mode + " "):
            _fail("test revision cannot change executable modes")
        content = path.read_bytes()
        from workflow_security import contains_sensitive
        try:
            sensitive = contains_sensitive(content.decode("utf-8"))
        except UnicodeDecodeError:
            _fail("test revision files must be reviewed text")
        if sensitive:
            _fail("test revision contains sensitive material")
        result[name] = {"mode": mode, "sha256": engine.sha256_bytes(content)}
    return result


def _test_review(run_dir, execution, coordinator, prepared, review_path):
    path = Path(review_path).expanduser().absolute()
    engine._reject_symlink_components(path, "test revision review")
    if not path.is_relative_to(run_dir / "evidence"):
        _fail("test review must live under private run evidence")
    review = read(path)
    after = _test_files(run_dir, execution, coordinator, prepared["test_files"])
    expected = {name: {"before": before, "after": after[name]}
                for name, before in prepared["test_files"].items()}
    if (set(review) != {"schema", "prepare_sha256", "files", "criteria_unchanged", "reason"}
            or review["schema"] != "workflow/test-revision-review-v1"
            or review["prepare_sha256"] != prepared["sha256"] or review["files"] != expected
            or review["criteria_unchanged"] is not True
            or not isinstance(review["reason"], str) or not 0 < len(review["reason"].strip()) <= 2048
            or after == prepared["test_files"]
            or any(after[name]["mode"] != before["mode"] for name, before in prepared["test_files"].items())):
        _fail("test review does not bind exact corrected files and unchanged criteria")
    engine._reject_sensitive_evidence(review["reason"])
    return review, after


def _history_key(kind):
    return "baseline_validation_revisions" if kind == "validation" else f"{kind}_revisions"


def _directory(run_dir, execution, revision, kind):
    if not isinstance(revision, str) or re.fullmatch(r"[0-9a-f]{64}", revision) is None:
        _fail("revision identity is invalid")
    return engine.execution_dir(run_dir, execution) / f"{kind}-revisions" / revision


def _authority(run_dir, execution, classification, dispatch, kind, *, active=True):
    scripts = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from repair_control import RepairControlError, prepared_design_authority, prepared_test_authority
    try:
        if kind == "source":
            from repair_control import prepared_source_authority
            owner = prepared_source_authority
        elif kind == "validation":
            from repair_control import prepared_validation_authority
            owner = prepared_validation_authority
        else:
            owner = prepared_design_authority if kind == "design" else prepared_test_authority
        return owner(run_dir, execution, classification, dispatch,
                                         require_active=active)
    except RepairControlError as error:
        raise engine.ExecutionError(error.code, str(error)) from error


def _save(path, value):
    receipt = {**value, "sha256": digest(value)}
    if str(value.get("schema", "")).startswith("workflow/source-"):
        from workflow_state import stable
        if len(stable(receipt)) > 4 * 1024 * 1024:
            _fail("source revision receipt exceeds private record bound")
        engine._reject_sensitive_evidence(stable(receipt).decode())
    if path.exists():
        if read(path) != receipt:
            _fail("immutable revision receipt changed")
    else:
        write(path, receipt, exclusive=True)
    return receipt


def _test_helper_authority(run_dir, execution, authority):
    """Bind the existing TEST dispatch to its canonical blocked worker receipt."""
    from workflow_support_revision import _repair_owner
    event = _repair_owner()._load_event(run_dir, execution, authority["event_id"])
    worker_result = event["evidence_digests"].get("worker_result")
    if not isinstance(worker_result, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", worker_result) is None:
        _fail("test helper adoption requires the original counted worker result")
    return {**authority, "worker_result_receipt_sha256": worker_result.removeprefix("sha256:")}


def _read(path, schema):
    value = read(path)
    unsigned = {key: item for key, item in value.items() if key != "sha256"}
    if value.get("schema") != schema or digest(unsigned) != value.get("sha256"):
        _fail("revision receipt is invalid")
    return value


def _specs(coordinator):
    integration = Path(coordinator["integration_worktree"])
    project = integration / coordinator["project_scope"]
    from project_specs_lib.contracts import _read_file
    values = {kind: _read_file(project / "docs" / f"{kind}.md", kind)[0]
              for kind in ("requirements", "design")}
    if engine.inspect_project_spec_pair(values["requirements"], values["design"])["status"] != "current":
        _fail("canonical pair is not current")
    return project, {kind: engine.sha256_bytes(value) for kind, value in values.items()}


def _checkout(run_dir, execution, coordinator, *, strict=True):
    from workflow_spec_checkout import SpecCheckoutError, resolve_spec_checkout
    try:
        target = resolve_spec_checkout(run_dir, Path(coordinator["selected_project_root"]),
                                       execution_id=execution, strict_head=strict)
    except SpecCheckoutError as error:
        raise engine.ExecutionError(error.code, str(error)) from error
    if target != Path(coordinator["integration_worktree"]) / coordinator["project_scope"]:
        _fail("canonical revision checkout is not the registered integration")


def _revision_quiescence(run_dir, execution, coordinator, kind, wave_id, files=None, *, adoption=None,
                         prepared=None):
    """One exclusion policy for prepare, replay, observation and commit.

    Only a test-only edit can use frozen task ownership to exclude peers. Shared
    input revisions and helper adoption retain the global drain requirement.
    Callers hold the project transition lock and verify exact target terminations.
    """
    from workflow_validation import require_quiescent
    from workflow_deferred_writers import require_no_live_writers
    if kind != "test" or adoption is not None:
        require_quiescent(run_dir)
        require_released(run_dir)
        if kind == "test" and adoption is not None and "test_stopped" in adoption:
            from workflow_validation_revision import verify_test_helper_quiescence
            verify_test_helper_quiescence(run_dir, execution, coordinator, adoption, prepared=prepared)
        else:
            require_no_live_writers(run_dir, except_wave=(execution, wave_id))
        return
    _test_revision_isolation(run_dir, execution, coordinator, wave_id, files, prepared=prepared)


def _test_revision_isolation(run_dir, execution, coordinator, wave_id, files=(), *, prepared=None,
                             sealed_retirement=None):
    """Share positive peer isolation without granting revision or archive effects."""
    from workflow_validation import require_quiescent
    from workflow_task_claims import inventory, _task
    from workflow_resources import active_leases, IDENTITY
    require_quiescent(run_dir, execution)
    # The callers verify checkout HEAD: prepare/observe require the parent, while
    # seal replay may already be at its exact journaled direct-child commit.
    basis = engine._impact("test revision basis is stale", engine.verify_objective_impact_execution,
                           run_dir, execution, coordinator["plan_digest"],
                           Path(coordinator["selected_project_root"]), strict_head=sealed_retirement is not None)
    if sealed_retirement is not None and (prepared is not None
            or coordinator["status"].endswith("_revision_pending")
            or not engine.clean(Path(coordinator["integration_worktree"]))):
        _fail("test retirement requires its fresh settled clean integration")
    engine._factory_admission(run_dir, coordinator)
    if basis.get("factory_epoch") != coordinator.get("factory_epoch"):
        _fail("test revision epoch differs from its immutable basis")
    try:
        writers, active, reserved, waves = inventory(run_dir, retiring_revision=prepared)
    except (OSError, ValueError, KeyError, TypeError):
        _fail("test revision writer inventory is incomplete or invalid")
    target = waves[(execution, wave_id)][0]
    if any(key[0] == execution and key[1] != wave_id for key in active | reserved):
        _fail("test revision has another target execution writer")
    if any(key[0] == execution and not engine.assignment_path(run_dir, *key).exists()
           for key in active | reserved):
        _fail("test revision has an unallocated target writer reservation")
    tasks = [_task(run_dir, (execution, wave_id, task), target, coordinator)[0]
             for task in target["task_ids"]]
    author = replace(tasks[0],
        write_claims=tuple({claim for task in tasks for claim in task.write_claims}
                           | {engine.WriteClaim("exact", name) for name in files}),
        conflict_domains=tuple({domain for task in tasks for domain in task.conflict_domains}),
        ownership_complete=all(task.ownership_complete for task in tasks))
    registered = engine.worktrees(Path(coordinator["git_root"]))
    checkouts = {}
    branches = {}

    def checkout(path, branch, common, owner, *, absent=False):
        path = Path(path)
        engine._reject_symlink_components(path, "test revision owned checkout")
        if ((not absent and (path.resolve() not in registered or engine.branch(path) != branch
                             or engine.git_common_dir(path) != Path(common)))
                or branches.get((common, branch), owner) != owner
                or any(previous != owner and (path == other or path.is_relative_to(other)
                       or other.is_relative_to(path)) for other, previous in checkouts.items())):
            _fail("test revision checkout ownership overlaps or changed")
        checkouts[path] = owner
        branches[(common, branch)] = owner

    def candidate(owner):
        row = engine._load_coordinator(run_dir, owner)
        if owner != execution and (row["status"].endswith("_revision_pending")
                or engine.head(Path(row["integration_worktree"])) != row["integration_head"]):
            _fail("peer integration has pending or unrecorded revision effects")
        observed = basis if owner == execution else engine._verify_execution_objective_impact(run_dir, owner, row)
        engine._factory_admission(run_dir, row)
        if observed.get("factory_epoch") != row.get("factory_epoch"):
            _fail("peer epoch differs from its immutable basis")
        checkout(row["integration_worktree"], row["integration_branch"], row["git_common_dir"], (owner,))
        return row

    candidate(execution)
    assignments = {}
    for task in target["task_ids"]:
        key = (execution, wave_id, task)
        path = engine.assignment_path(run_dir, *key)
        if path.exists():
            assignment = read(path)
            require_released(run_dir, assignment)
            absent = False
            if sealed_retirement is not None:
                from workflow_revision_retirement import isolation_checkout
                absent = isolation_checkout(run_dir, *key, sealed_retirement)
            checkout(assignment["worktree"], assignment["branch"], assignment["git_common_dir"], key,
                     absent=absent)
    peers = {key: task for key, task in writers.items() if key[0] != execution}

    # Evaluators are writers too. Resolve only exact task/wave targets; aggregate,
    # delivery and unbound evaluator operations retain the global barrier.
    roots = [(run_dir / "task-acceptance", None)]
    roots += [(path, path.parent.name) for path in (run_dir / "execution").glob("*/validation")]
    roots += [(run_dir / name, "shared") for name in ("aggregation", "delivery-admission")]
    for root, owner in roots:
        for path in (root / "operations").glob("*.json"):
            operation = read(path)
            if operation.get("status") == "verified" or (operation.get("status") == "interrupted"
                    and operation.get("termination_proven") is True):
                continue
            identity = operation.get("target", {})
            peer, wave, task = (identity.get(name) for name in ("execution_id", "wave_id", "task_id"))
            if (owner == "shared" or peer == execution or (peer, wave) not in waves
                    or owner not in {None, peer} or owner is None and task is None):
                _fail("test revision evaluator target is shared or ambiguous")
            peer_wave, peer_owner = waves[(peer, wave)]
            if task is not None and task not in peer_wave["task_ids"]:
                _fail("test revision evaluator task is unknown")
            for task_id in ([task] if task else peer_wave["task_ids"]):
                key = (peer, wave, task_id)
                peers[key] = _task(run_dir, key, peer_wave, peer_owner)[0]
            if owner is None:
                assignment = read(engine.assignment_path(run_dir, peer, wave, task))
                if any(identity.get(name) != assignment[name] for name in ("assignment_digest", "basis_sha256")):
                    _fail("peer acceptance evaluator assignment changed")
            elif identity.get("basis_sha256") != _basis(run_dir, peer):
                _fail("peer validation evaluator basis changed")

    for key, task in peers.items():
        if engine.tasks_conflict(author, task):
            _fail("test revision conflicts with an active or reserved peer")
        row = candidate(key[0])
        path = engine.assignment_path(run_dir, *key)
        if path.exists():
            assignment = read(path)
            engine._assert_current_assignment(run_dir, key[0], row, assignment)
            checkout(assignment["worktree"], assignment["branch"], assignment["git_common_dir"], key)
            assignments[key] = assignment
    for lease in active_leases(run_dir):
        key = tuple(lease.get(name) for name in ("execution_id", "wave_id", "task_id"))
        assignment = assignments.get(key)
        if (assignment is None or lease.get("schema") != "workflow/runtime-lease-v1"
                or any(lease.get(name) != assignment[name] for name in IDENTITY)
                or lease.get("worker_session_hash") != read(engine.task_path(run_dir, *key)).get("worker_session_hash")
                or "runtime:" + str(lease.get("resource")) not in assignment["conflict_domains"]):
            _fail("test revision runtime lease is shared, stale or unowned")


def _reconcile(run_dir, execution, intent, kind):
    """Publish immutable proof before updating projections; replay preserves prior status."""
    for row in intent["writers"]:
        proof_path = run_dir / row["proof_path"]
        proof = row["proof"]
        if proof_path.exists():
            if read(proof_path) != proof:
                _fail("retained writer proof changed")
        else:
            write(proof_path, proof, exclusive=True)
        state_path = engine.task_path(run_dir, execution, intent["wave_id"], row["task_id"])
        state = read(state_path)
        state["status"] = "superseded"
        write(state_path, state)
    retention = {
        "schema": "workflow/retained-wave-v1", "wave_id": intent["wave_id"],
        "assignments": [{"task_id": row["task_id"], "assignment_digest": row["proof"]["assignment_digest"],
                         "disposition": "retained-recovery", "proof_sha256": digest(row["proof"]),
                         "proof_path": row["proof_path"]} for row in intent["writers"]],
    }
    path = engine.execution_dir(run_dir, execution) / "retentions" / (intent["wave_id"] + ".json")
    if path.exists():
        if read(path) != retention:
            _fail("retained wave changed")
    else:
        write(path, retention, exclusive=True)
    wave_path = engine.wave_path(run_dir, execution, intent["wave_id"])
    wave = read(wave_path)
    wave.update(status="superseded", ready_task_ids=[], active_task_ids=[],
                superseded_task_ids=list(wave["task_ids"]), **{f"{kind}_revision_id": intent["revision_id"]})
    write(wave_path, wave)
    validate_retained_wave(run_dir, execution, wave)
    if validate_run(run_dir)[0].get("shared_admission"):
        from workflow_projects import release_resources, complete_wave
        release_resources(run_dir, "workers", [
            f"{execution}/{intent['wave_id']}/{row['task_id']}" for row in intent["writers"]
        ])
        # Native termination frees worker slots; retained checkouts still consume
        # physical capacity until their archive/removal owner proves absence.
        complete_wave(run_dir, execution, intent["wave_id"])


def _prepare_revision(run_dir, execution, classification_id, dispatch_id, terminations, session,
                      kind, files=None, *, formatter=None, helper_review=None):
    """Consume a counted typed dispatch and retain exact failed work without a steering fence."""
    with engine._execution_transition_lock(run_dir, execution):
        _run, objective = authorize_coordinator(run_dir, session)
        check_dispatch(run_dir)
        authority = _authority(run_dir, execution, classification_id, dispatch_id, kind)
        coordinator = engine._load_coordinator(run_dir, execution)
        directory = _directory(run_dir, execution, dispatch_id, kind)
        intent_path = directory / "prepare.json"
        integration = Path(coordinator["integration_worktree"])
        _checkout(run_dir, execution, coordinator)
        if intent_path.exists():
            intent = _read(intent_path, f"workflow/{kind}-revision-prepare-v1")
            if (intent["authority"] != authority or intent["execution_id"] != execution
                    or intent["objective_sha256"] != objective["revisions"][-1]["sha256"]
                    or intent["basis_sha256"] != _basis(run_dir, execution)
                    or intent["revision_id"] != dispatch_id
                    or intent["parent"] != engine.head(integration)):
                _fail("prepared revision identity is stale")
            # Publication may have happened, but another seal or plan must not be overwritten.
            if coordinator.get(f"{kind}_revision_id") not in {None, dispatch_id} or (directory / "sealed.json").exists():
                _fail("revision is already sealed or another revision is active")
            wave = read(engine.wave_path(run_dir, execution, intent["wave_id"]))
            if wave.get("integrated_task_ids") or wave["status"] in {"integrating", "integrated", "done", "failed"}:
                _fail("interrupted retirement acquired integration effects")
            if {str(path) for path in terminations} != {row["termination_path"] for row in intent["writers"]}:
                _fail("prepared termination selection changed")
            for row in intent["writers"]:
                assignment, _state, observation = termination(
                    run_dir, execution, intent["wave_id"], row["task_id"],
                    Path(row["termination_path"]), session)
                if (digest(observation) != row["proof"]["termination_sha256"]
                        or assignment["assignment_digest"] != row["proof"]["assignment_digest"]):
                    _fail("prepared writer observation changed")
            if kind == "source":
                from workflow_source_revision import verify_prepared_source
                if (str(Path(formatter).absolute()) != intent["source"]["source"]["declaration_path"]
                        or (str(Path(helper_review).absolute()) if helper_review else None)
                        != (intent["helper_adoption"]["review_path"] if intent["helper_adoption"] else None)):
                    _fail("prepared source selection changed")
                verify_prepared_source(run_dir, execution, coordinator, intent)
            if kind == "validation":
                from workflow_validation_revision import _private_record, verify_inputs, verify_helper_adoption, candidates, blocked_result
                if (_private_record(run_dir, formatter, "evidence") != intent["formatter"]
                        or (str(Path(helper_review).absolute()) if helper_review else None)
                        != (intent["helper_adoption"]["review_path"] if intent["helper_adoption"] else None)):
                    _fail("prepared formatter or helper review selection changed")
                verify_inputs(run_dir, coordinator, intent["formatter"])
                if intent["helper_adoption"]:
                    verify_helper_adoption(run_dir, execution, coordinator, intent)
                else:
                    engine._verify_execution_objective_impact(run_dir, execution, coordinator)
                if candidates(run_dir, execution, intent["wave_id"], intent["writers"],
                              adoption=intent.get("helper_adoption")) != intent["retained_candidates"]:
                    _fail("retained candidate changed before revision replay")
                if blocked_result(run_dir, execution, intent["wave_id"], intent["writers"], authority) != intent["blocked_result"]:
                    _fail("retained blocked result changed before revision replay")
            if kind == "test":
                adoption = intent.get("helper_adoption")
                if (str(Path(helper_review).absolute()) if helper_review else None) != (
                        adoption["review_path"] if adoption else None):
                    _fail("prepared test helper review selection changed")
                if adoption is not None:
                    from workflow_validation_revision import verify_helper_adoption, candidates, blocked_result
                    verify_helper_adoption(run_dir, execution, coordinator, intent)
                    if (candidates(run_dir, execution, intent["wave_id"], intent["writers"], adoption=adoption)
                            != intent["retained_candidates"]
                            or blocked_result(run_dir, execution, intent["wave_id"], intent["writers"],
                                              _test_helper_authority(run_dir, execution, authority))
                            != intent["blocked_result"]):
                        _fail("retained test helper provenance changed before replay")
        else:
            adoption = None
            if kind in {"test", "validation", "source"} and helper_review is not None:
                from workflow_validation_revision import helper_adoption
                bound = _test_helper_authority(run_dir, execution, authority) if kind == "test" else authority
                adoption = helper_adoption(run_dir, execution, coordinator, bound, helper_review, kind=kind)
            else:
                engine._verify_execution_objective_impact(run_dir, execution, coordinator)
            if (coordinator["status"] != "waves_running" or not coordinator.get("active_wave")
                    or coordinator.get(f"{kind}_revision_id") is not None
                    or engine.head(integration) != coordinator["integration_head"]
                    or not engine.clean(integration)):
                _fail("revision preparation requires a clean active worker wave at the recorded tip")
            _project, before = _specs(coordinator)
            test_files = _test_files(run_dir, execution, coordinator, files) if kind == "test" else None
            if kind == "validation":
                from workflow_validation_revision import declaration
                formatter_value = declaration(run_dir, execution, coordinator, formatter)
                validation_files = {name: row["before"] for name, row in formatter_value["files"].items()}
            basis = _basis(run_dir, execution)
            expected = {**{kind: "sha256:" + value for kind, value in before.items()},
                        "plan": "sha256:" + coordinator["plan_digest"], "basis": "sha256:" + basis}
            if (authority["integration_commit"] != coordinator["integration_head"]
                    or any(authority["fingerprints"].get(key) != value for key, value in expected.items())):
                _fail("failure belongs to another integration, plan, canonical snapshot or basis")
            wave_id = coordinator["active_wave"]
            wave = read(engine.wave_path(run_dir, execution, wave_id))
            if wave.get("integrated_task_ids") or wave["status"] in {"integrating", "integrated", "done", "failed", "superseded"}:
                _fail("partial or completed integration cannot be retired as unmerged work")
            supplied = {}
            for evidence in terminations:
                observation = read(evidence)
                key = observation.get("assignment_digest")
                if key in supplied:
                    _fail("duplicate termination observation")
                supplied[key] = evidence
            writers = []
            for task in wave["task_ids"]:
                path = engine.assignment_path(run_dir, execution, wave_id, task)
                if not path.exists():
                    continue
                assignment = read(path)
                evidence = supplied.pop(assignment["assignment_digest"], None)
                if evidence is None:
                    _fail("every allocated writer requires its exact native termination observation")
                assignment, state, observation = termination(run_dir, execution, wave_id, task, evidence, session)
                if assignment["basis_sha256"] != basis or assignment["base_head"] != coordinator["integration_head"]:
                    _fail("allocated writer belongs to another basis or parent")
                proof = {"schema": "workflow/writer-reconciliation-v1", "execution_id": execution,
                         "wave_id": wave_id, "task_id": task, "assignment_digest": assignment["assignment_digest"],
                         "basis_sha256": basis, "termination_sha256": digest(observation),
                         "retained_worktree": assignment["worktree"], "retained_branch": assignment["branch"],
                         "disposition": "superseded", "prior_status": state["status"],
                         f"{kind}_revision_id": dispatch_id}
                proof_path = engine.execution_dir(run_dir, execution) / "reconciliations" / f"{wave_id}-{task}.json"
                writers.append({"task_id": task, "termination_path": str(evidence), "proof": proof,
                                "proof_path": str(proof_path.relative_to(run_dir))})
            if supplied or not writers:
                _fail("termination set does not match the allocated failed wave")
            _revision_quiescence(run_dir, execution, coordinator, kind, wave_id, test_files,
                                 adoption=adoption)
            if kind == "test" and adoption is not None:
                from workflow_validation_revision import candidates, blocked_result
                if helper_adoption(run_dir, execution, coordinator, bound, helper_review, kind=kind) != adoption:
                    _fail("reviewed test helper adoption changed before preparation")
                retained_candidates = candidates(run_dir, execution, wave_id, writers, adoption=adoption)
                retained_result = blocked_result(run_dir, execution, wave_id, writers, bound)
            if kind == "source":
                from workflow_source_revision import source_revision_eligibility
                from workflow_validation_revision import candidates, blocked_result
                if len(writers) != 1:
                    _fail("source revision initially requires one exclusive stopped assignment")
                assignment = read(engine.assignment_path(run_dir, execution, wave_id, writers[0]["task_id"]))
                source_value = source_revision_eligibility(
                    run_dir, execution, assignment, authority["worker_result_receipt_sha256"],
                    formatter, session, helper_review=helper_review)
                retained_candidates = candidates(run_dir, execution, wave_id, writers, adoption=adoption)
                retained_result = blocked_result(run_dir, execution, wave_id, writers, authority)
            if kind == "validation":
                from workflow_validation_revision import candidates, blocked_result
                if declaration(run_dir, execution, coordinator, formatter) != formatter_value:
                    _fail("formatter baseline changed before preparation")
                if adoption is not None and helper_adoption(
                        run_dir, execution, coordinator, authority, helper_review, kind=kind) != adoption:
                    _fail("reviewed helper adoption changed before preparation")
                retained_candidates = candidates(run_dir, execution, wave_id, writers, adoption=adoption)
                retained_result = blocked_result(run_dir, execution, wave_id, writers, authority)
            factory_source = None
            if kind == "source":
                from workflow_factory import active
                if active(run_dir):
                    from workflow_factory_source import prepare as prepare_factory_source
                    factory_source = prepare_factory_source(run_dir, execution, coordinator, authority, source_value["source"])
            admitted_candidates = {}
            if kind == "test":
                from workflow_candidate_preservation import capture
                admitted_candidates = capture(run_dir, execution, dispatch_id, wave_id, test_files)
            intent = _save(intent_path, {
                **({"factory_source": factory_source} if factory_source is not None else {}),
                "schema": f"workflow/{kind}-revision-prepare-v1", "execution_id": execution,
                "revision_id": dispatch_id, "authority": authority, "wave_id": wave_id,
                "parent": coordinator["integration_head"], "before": before,
                "plan_sha256": coordinator["plan_digest"],
                "objective_sha256": objective["revisions"][-1]["sha256"], "basis_sha256": basis,
                "writers": writers,
                **({"admitted_candidates": admitted_candidates} if admitted_candidates else {}),
                **({"test_files": test_files} if kind == "test" else {}),
                **({"helper_adoption": adoption, "retained_candidates": retained_candidates,
                    "blocked_result": retained_result} if kind == "test" and adoption is not None else {}),
                **({"validation_files": validation_files, "formatter": formatter_value,
                    "helper_adoption": adoption, "retained_candidates": retained_candidates}
                   if kind == "validation" else {}),
                **({"blocked_result": retained_result} if kind in {"validation", "source"} else {}),
                **({"source": source_value, "helper_adoption": adoption,
                    "retained_candidates": retained_candidates} if kind == "source" else {}),
            })
        if kind == "test" and sorted(files or []) != sorted(intent["test_files"]):
            _fail("prepared test file selection changed")
        _revision_quiescence(run_dir, execution, coordinator, kind, intent["wave_id"],
                             intent.get("test_files"), adoption=intent.get("helper_adoption"), prepared=intent)
        _reconcile(run_dir, execution, intent, kind)
        coordinator.update(status=f"{kind}_revision_pending", active_wave=None, **{f"{kind}_revision_id": dispatch_id})
        engine._save_coordinator(run_dir, execution, coordinator)
        return intent


def _verify_prepared(run_dir, execution, prepared, authority, *, diagnostic_review=None, authored_review=None):
    from workflow_impact import _identity_files
    coordinator = engine._load_coordinator(run_dir, execution)
    basis = read(run_dir / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    if (prepared["schema"] in {"workflow/validation-revision-prepare-v1", "workflow/source-revision-prepare-v1"}
            or prepared.get("helper_adoption") is not None):
        from workflow_validation_revision import candidates, blocked_result
        if candidates(run_dir, execution, prepared["wave_id"], prepared["writers"],
                      adoption=prepared.get("helper_adoption")) != prepared["retained_candidates"]:
            _fail("retained candidate changed during baseline revision")
        bound = (_test_helper_authority(run_dir, execution, authority)
                 if prepared["schema"] == "workflow/test-revision-prepare-v1" else authority)
        if blocked_result(run_dir, execution, prepared["wave_id"], prepared["writers"], bound) != prepared["blocked_result"]:
            _fail("retained blocked result changed during baseline revision")
    identities = basis["identities"]
    if prepared["schema"] == "workflow/source-revision-prepare-v1":
        from workflow_source_revision import verify_prepared_source
        verify_prepared_source(run_dir, execution, coordinator, prepared)
        if prepared.get("helper_adoption") is not None:
            identities = prepared["helper_adoption"]["identities"]
    elif prepared.get("helper_adoption") is not None:
        from workflow_validation_revision import verify_helper_adoption
        verify_helper_adoption(run_dir, execution, coordinator, prepared)
        identities = prepared["helper_adoption"]["identities"]
    if prepared["schema"] == "workflow/source-revision-prepare-v1":
        from workflow_pending_source import effective_identities, reviewed_identities
        identities, _receipts = effective_identities(run_dir, execution, prepared, identities)
        from workflow_source_amendment import effective_identities as amended_identities
        identities = amended_identities(run_dir, execution, prepared, identities)
        if authored_review is not None:
            from workflow_source_amendment import reviewed_identities as authored_identities
            if diagnostic_review is not None:
                _fail("prepared diagnostic review owners conflict")
            identities = authored_identities(run_dir, execution, coordinator, prepared, identities, authored_review)
        if diagnostic_review is not None:
            identities, _review = reviewed_identities(
                run_dir, execution, coordinator, prepared, identities, diagnostic_review)
    elif diagnostic_review is not None or authored_review is not None:
        _fail("diagnostic helper review requires a source revision")
    if (engine.canonical_digest(basis) != prepared["basis_sha256"]
            or identities != _identity_files(Path(coordinator["selected_project_root"]), owner=basis["owner"],
                                             task_policy=basis.get("task_acceptance_policy"))):
        _fail("prepared execution instructions or helpers changed")
    expected = {**{kind: "sha256:" + value for kind, value in prepared["before"].items()},
                "basis": "sha256:" + prepared["basis_sha256"],
                "plan": "sha256:" + prepared["plan_sha256"]}
    if (authority != prepared["authority"] or prepared["execution_id"] != execution
            or prepared["revision_id"] != authority["dispatch_id"]
            or prepared["parent"] != authority["integration_commit"]
            or any(authority["fingerprints"].get(key) != value for key, value in expected.items())):
        _fail("prepared revision authority changed")
    for row in prepared["writers"]:
        assignment, _state, observation = observe_termination(
            run_dir, execution, prepared["wave_id"], row["task_id"], Path(row["termination_path"]))
        if (read(run_dir / row["proof_path"]) != row["proof"]
                or assignment["assignment_digest"] != row["proof"]["assignment_digest"]
                or digest(observation) != row["proof"]["termination_sha256"]):
            _fail("original retained writer proof changed")


def observe_pending_revision(run_dir, execution):
    """Verify a pending revision without mutation or adopting the coordinator identity."""
    with lock(run_dir.parent), try_lock(engine.execution_dir(run_dir, execution)):
        return _observe_pending_revision(run_dir, execution)


def _observe_pending_revision(run_dir, execution, *, historical=False, diagnostic_review=None, authored_review=None):
    """Shared verification; historical authority is diagnostic, never effect authority."""
    _run, objective = validate_run(run_dir)
    check_dispatch(run_dir)
    coordinator = engine._load_coordinator(run_dir, execution)
    kind = _pending_kind(coordinator)
    if (historical or diagnostic_review is not None or authored_review is not None) and kind != "source":
        _fail("historical diagnostic observation requires a source revision")
    directory = _directory(run_dir, execution, coordinator.get(f"{kind}_revision_id"), kind)
    prepared = _read(directory / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
    if (coordinator["status"] != f"{kind}_revision_pending"
            or coordinator.get("active_wave") is not None
            or coordinator.get("promoted_head") is not None
            or (directory / "sealed.json").exists()
            or prepared["revision_id"] != coordinator[f"{kind}_revision_id"]
            or prepared["parent"] != coordinator["integration_head"]
            or prepared["plan_sha256"] != coordinator["plan_digest"]
            or prepared["basis_sha256"] != _basis(run_dir, execution)
            or prepared["objective_sha256"] != objective["revisions"][-1]["sha256"]):
        _fail("observation requires the exact pending unchanged execution")
    authority = _authority(run_dir, execution, prepared["authority"]["classification_id"],
                           prepared["revision_id"], kind, active=not historical)
    _verify_prepared(run_dir, execution, prepared, authority, diagnostic_review=diagnostic_review,
                     authored_review=authored_review)
    _checkout(run_dir, execution, coordinator)
    if kind in {"test", "validation"} and (
            _specs(coordinator)[1] != prepared["before"]
            or not _changed_paths(Path(coordinator["integration_worktree"]), prepared["parent"])
            <= set(prepared[kind + "_files"])):
        _fail("pending baseline revision changed protected or unrelated files")
    if kind == "validation":
        from workflow_validation_revision import verify_inputs
        verify_inputs(run_dir, coordinator, prepared["formatter"])
    if kind == "source":
        from workflow_source_revision import allowed_paths
        if not _changed_paths(Path(coordinator["integration_worktree"]), prepared["parent"]) <= allowed_paths(run_dir, coordinator, prepared, pending=True):
            _fail("pending source revision changed unrelated files")
    for row in prepared["writers"]:
        state = read(engine.task_path(run_dir, execution, prepared["wave_id"], row["task_id"]))
        if (state["status"] != "superseded"
                or row["proof"].get(f"{kind}_revision_id") != prepared["revision_id"]):
            _fail("pending revision retains a writer outside its superseded set")
    wave = read(engine.wave_path(run_dir, execution, prepared["wave_id"]))
    if (wave["status"] != "superseded" or wave.get("active_task_ids")
            or wave.get("integrated_task_ids")
            or wave.get(f"{kind}_revision_id") != prepared["revision_id"]
            or {row["task_id"] for row in prepared["writers"]} != {
                row["task_id"] for row in validate_retained_wave(run_dir, execution, wave)["assignments"]}):
        _fail("pending revision requires its exact retained unmerged wave")
    _revision_quiescence(run_dir, execution, coordinator, kind, prepared["wave_id"],
                         prepared.get("test_files"), adoption=prepared.get("helper_adoption"), prepared=prepared)
    return prepared


def _git(integration, *arguments):
    return engine.git(integration, list(arguments), "seal reviewed revision")


def _changed_paths(integration, parent):
    # Include staged, unstaged and untracked names, including both sides of renames.
    tracked = _raw_git(integration, "diff", "--no-renames", "--name-only", "-z", parent).decode().split("\0")
    staged = _raw_git(integration, "diff", "--cached", "--no-renames", "--name-only", "-z", parent).decode().split("\0")
    untracked = _raw_git(integration, "ls-files", "--others", "--exclude-standard", "-z").decode().split("\0")
    return {item for item in tracked + staged + untracked if item}


def _raw_git(integration, *arguments):
    try:
        return subprocess.run(["git", *arguments], cwd=integration, env=engine.git_environment(integration),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise engine.ExecutionError("GIT_OPERATION_FAILED", "revision Git observation failed") from error


def _seal_revision(run_dir, execution, revision_id, evidence, message, session, kind):
    """Commit only the exact reviewed revision; recover the exact commit after interruption."""
    from project_specs_lib.transaction import read_spec_publication
    from project_specs_lib.contracts import ProjectSpecError
    with engine._execution_transition_lock(run_dir, execution):
        _run, objective = authorize_coordinator(run_dir, session)
        check_dispatch(run_dir)
        engine._reject_sensitive_evidence(message)
        if not isinstance(message, str) or not message.strip() or "\n" in message or "\r" in message:
            _fail("one nonempty commit subject is required")
        directory = _directory(run_dir, execution, revision_id, kind)
        prepared = _read(directory / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
        sealed_path = directory / "sealed.json"
        authority = _authority(run_dir, execution, prepared["authority"]["classification_id"],
                               revision_id, kind, active=not sealed_path.exists())
        _verify_prepared(run_dir, execution, prepared, authority)
        coordinator = engine._load_coordinator(run_dir, execution)
        integration = Path(coordinator["integration_worktree"])
        _checkout(run_dir, execution, coordinator, strict=False)
        project, after = _specs(coordinator)
        _revision_quiescence(run_dir, execution, coordinator, kind, prepared["wave_id"],
                             prepared.get("test_files"), adoption=prepared.get("helper_adoption"), prepared=prepared)
        validate_retained_wave(run_dir, execution, read(engine.wave_path(run_dir, execution, prepared["wave_id"])))
        if kind == "design":
            try:
                attestation = read_spec_publication(project, evidence)
            except (ProjectSpecError, OSError) as error:
                raise engine.ExecutionError("REVISION_INVALID", "canonical publication proof is invalid") from error
            if (attestation["git_head"] != prepared["parent"] or attestation["before"] != prepared["before"]
                    or attestation["after"] != after or after == prepared["before"]
                    or attestation["workflow_identity"] != {"objective_sha256": prepared["objective_sha256"],
                                                            "basis_sha256": prepared["basis_sha256"]}):
                _fail("publication does not match the prepared revision")
            allowed = {(Path(coordinator["project_scope"]) / "docs" / f"{name}.md").as_posix()
                       for name in ("requirements", "design")}
            exact_files = {str(Path(coordinator["project_scope"]) / "docs" / f"{name}.md"): value
                           for name, value in after.items()}
            attestation_key = "publication_sha256"
        else:
            if after != prepared["before"]:
                _fail("baseline revision cannot change canonical specs")
            if kind == "validation":
                from workflow_validation_revision import review
                attestation, after = review(run_dir, execution, coordinator, prepared, evidence)
            else:
                attestation, after = _test_review(run_dir, execution, coordinator, prepared, evidence)
            allowed = set(prepared[kind + "_files"])
            exact_files = {name: value["sha256"] for name, value in after.items()}
            attestation_key = "review_sha256"
        current = engine.head(integration)
        if sealed_path.exists():
            sealed = _read(sealed_path, f"workflow/{kind}-revision-sealed-v1")
            intent = _read(directory / "commit.json", f"workflow/{kind}-revision-commit-v1")
            if (sealed["head"] != current or sealed["message"] != message
                    or coordinator["status"] not in {"waves_running", f"{kind}_revision_pending"}
                    or coordinator.get(f"{kind}_revision_id") not in {None, revision_id}
                    or sealed[attestation_key] != digest(attestation)
                    or sealed["prepare_sha256"] != prepared["sha256"]
                    or any(sealed.get(key) != intent.get(key) for key in (
                        "revision_id", "parent", "tree", "message", "prepare_sha256", attestation_key))
                    or _git(integration, "rev-list", "--parents", "-n", "1", current).split() != [current, prepared["parent"]]
                    or _git(integration, "rev-parse", current + "^{tree}") != sealed["tree"]
                    or not engine.clean(integration)):
                _fail("sealed revision replay changed")
            if coordinator.get(f"{kind}_revision_id") == revision_id:
                _finish(run_dir, execution, coordinator, sealed, kind)
            elif sealed["sha256"] not in coordinator.get(_history_key(kind), []):
                _fail("sealed revision is absent from coordinator history")
            return sealed
        if (coordinator.get(f"{kind}_revision_id") != revision_id
                or coordinator["status"] != f"{kind}_revision_pending"
                or coordinator["integration_head"] != prepared["parent"]
                or _basis(run_dir, execution) != prepared["basis_sha256"]
                or objective["revisions"][-1]["sha256"] != prepared["objective_sha256"]):
            _fail("revision seal requires its pending unchanged execution")
        commit_path = directory / "commit.json"
        binding = {"schema": f"workflow/{kind}-revision-commit-v1", "revision_id": revision_id,
                   "parent": prepared["parent"], "message": message,
                   "prepare_sha256": prepared["sha256"], attestation_key: digest(attestation)}
        if current == prepared["parent"]:
            if not _changed_paths(integration, current) <= allowed:
                _fail("unrelated dirty or staged paths prevent revision sealing")
            _git(integration, "add", "-A")
            staged = set(filter(None, _raw_git(integration, "diff", "--cached", "--no-renames", "--name-only", "-z").decode().split("\0")))
            if not staged or not staged <= allowed:
                _fail("staged paths differ from the reviewed revision")
            for path, sha in exact_files.items():
                if engine.sha256_bytes(_raw_git(integration, "show", ":" + path)) != sha:
                    _fail("staged reviewed bytes changed")
            if kind == "test" and _test_review(run_dir, execution, coordinator, prepared, evidence)[0] != attestation:
                _fail("test review changed before commit")
            if kind == "validation" and review(run_dir, execution, coordinator, prepared, evidence)[0] != attestation:
                _fail("validation review changed before commit")
            tree = _git(integration, "write-tree")
            intent = _save(commit_path, {**binding, "tree": tree})
            if (_specs(coordinator)[1] != (after if kind == "design" else prepared["before"])
                    or engine.head(integration) != prepared["parent"]):
                _fail("canonical bytes or parent changed before commit")
            _git(integration, "commit", "-m", message)
            current = engine.head(integration)
        else:
            intent = _read(commit_path, f"workflow/{kind}-revision-commit-v1")
            if any(intent.get(key) != value for key, value in binding.items()):
                _fail("interrupted commit authority changed")
        if (_git(integration, "rev-list", "--parents", "-n", "1", current).split() != [current, prepared["parent"]]
                or _git(integration, "show", "-s", "--format=%s", current) != message
                or _git(integration, "rev-parse", current + "^{tree}") != intent["tree"]
                or not engine.clean(integration)):
            _fail("commit is not the exact journaled clean direct child")
        sealed = _save(sealed_path, {**binding, "schema": f"workflow/{kind}-revision-sealed-v1",
                                    "head": current, "tree": intent["tree"], "after": after})
        _finish(run_dir, execution, coordinator, sealed, kind)
        return sealed


def _finish(run_dir, execution, coordinator, sealed, kind):
    if coordinator.get("integration_head") not in {sealed["parent"], sealed["head"]}:
        _fail("integration advanced beyond this revision seal")
    coordinator.update(integration_head=sealed["head"], status="waves_running", active_wave=None,
                       **{f"{kind}_revision_id": None})
    revisions = coordinator.setdefault(_history_key(kind), [])
    if sealed["sha256"] not in revisions:
        revisions.append(sealed["sha256"])
    engine._save_coordinator(run_dir, execution, coordinator)
