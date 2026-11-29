"""Read-only post-source diagnostics; historical bases never grant execution."""

import hashlib
import os
import re
from pathlib import Path

import workflow_execution as engine
import workflow_source_revision as source
from workflow_state import WorkflowError, digest, read, stable

CONTEXT = "workflow/quiescent-source-context-v1"
REVIEW = "workflow/quiescent-source-helper-review-v1"


def require(condition, message):
    if not condition:
        raise WorkflowError("POST_SOURCE_INVALID", message)


def _bounded(value):
    encoded = stable(value)
    require(len(encoded) <= 4 * 1024 * 1024, "post-source proof exceeds private bound")
    engine._reject_sensitive_evidence(encoded.decode())
    return value


def _sealed(run, execution, revision_id):
    from workflow_revision import _directory, _read
    from workflow_source_amendment import verify_journal_amendment
    location = _directory(run, execution, revision_id, "source")
    prepared = _read(location / "prepare.json", "workflow/source-revision-prepare-v1")
    sealed = _read(location / "sealed.json", "workflow/source-revision-sealed-v1")
    commit = _read(location / "commit.json", "workflow/source-revision-commit-v1")
    carry = _read(location / "carry.json", "workflow/source-verification-carry-v1")
    require(prepared["execution_id"] == sealed["execution_id"] == carry["execution_id"] == execution
            and prepared["revision_id"] == sealed["revision_id"] == carry["revision_id"] == revision_id
            and sealed["prepare_sha256"] == commit["prepare_sha256"] == carry["prepare_sha256"] == prepared["sha256"]
            and sealed["commit_sha256"] == carry["commit_sha256"] == commit["sha256"]
            and sealed["carry_sha256"] == carry["sha256"]
            and carry["eligibility"] == prepared["source"]["inherited_verification"]
            and carry["head"] == sealed["head"] and carry["objective_sha256"] == sealed["objective"]["sha256"],
            "post-source seal/carry lineage changed")
    require(all(sealed.get(key) == value for key, value in commit.items() if key not in {"schema", "sha256"}),
            "source seal differs from its commit journal")
    verify_journal_amendment(run, prepared, sealed)
    objective = sealed["objective"]
    snapshot = read(run / objective["snapshot"])
    require(digest(snapshot) == objective["sha256"], "sealed objective snapshot changed")
    source.verify_objective_revision(run, prepared["source"]["source"]["objective"], objective, snapshot)
    return prepared, sealed, carry


def _identities(run, execution, prepared):
    import workflow_pending_source as pending
    from workflow_source_amendment import effective_identities
    identities, _receipts = pending.effective_identities(
        run, execution, prepared, pending._original_identities(run, execution, prepared))
    return effective_identities(run, execution, prepared, identities)


def _review(run, prepared, sealed, before, after, reference):
    from workflow_support_revision import _helper_delta
    delta = _helper_delta({"identities": before}, {"identities": after})
    if not delta:
        require(reference is None, "unchanged post-source helpers cannot use an old review")
        return None, delta
    require(isinstance(reference, dict) and set(reference) == {"reference", "sha256"},
            "post-source helper drift requires an exact review")
    value = source.private_record(run, run / reference["reference"], "context")
    require(digest(value) == reference["sha256"]
            and set(value) == {"schema", "execution_id", "revision_id", "prepare_sha256", "sealed_sha256",
                               "files", "code_review", "security_review", "checks"}
            and value["schema"] == REVIEW and value["execution_id"] == prepared["execution_id"]
            and value["revision_id"] == prepared["revision_id"]
            and value["prepare_sha256"] == prepared["sha256"] and value["sealed_sha256"] == sealed["sha256"]
            and value["files"] == delta and value["code_review"] == value["security_review"] == "passed"
            and isinstance(value["checks"], list) and 1 <= len(value["checks"]) <= 64
            and all(isinstance(row, dict) and set(row) == {"command", "outcome"}
                    and isinstance(row["command"], str) and 0 < len(row["command"].strip()) <= 2048
                    and row["outcome"] == "passed" for row in value["checks"]),
            "post-source helper review changed or lacks passing evidence")
    return reference, delta


def _static(run, execution, prepared, sealed, carry):
    basis = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    require(engine.canonical_digest(basis) == prepared["basis_sha256"]
            and basis["execution_id"] == execution and basis["plan_digest"] == prepared["plan_sha256"],
            "historical source basis changed")
    plan = Path(basis["plan_path"])
    require(plan.is_relative_to(run / "plans") and ".." not in plan.parts,
            "historical source plan escaped its owner")
    from workflow_validation_revision import _file
    require(hashlib.sha256(_file(plan, maximum=4 * 1024 * 1024, capture=True)).hexdigest() == prepared["plan_sha256"],
            "historical source plan bytes changed")
    _file(plan.with_suffix(plan.suffix + ".lock"), maximum=1024 * 1024)
    return {"schema": CONTEXT, "execution_id": execution, "revision_id": prepared["revision_id"],
            "prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"],
            "commit_sha256": sealed["commit_sha256"], "carry_sha256": carry["sha256"],
            "authority": prepared["authority"], "integration_commit": sealed["head"],
            "objective_sha256": sealed["objective"]["sha256"],
            "program_sha256": sealed["replacement"]["inputs"]["program_sha256"],
            "inputs_sha256": digest(sealed["replacement"]["inputs"]),
            "plan_path": str(plan.relative_to(run)),
            "fingerprints": {**{key: "sha256:" + sha for key, sha in sealed["after"].items()},
                             "plan": "sha256:" + prepared["plan_sha256"],
                             "basis": "sha256:" + prepared["basis_sha256"]}}


def _history(run, execution, coordinator):
    import workflow_revision_retirement as retirement
    from workflow_continuation import _candidate
    from workflow_reconcile import validate_retained_wave
    history = []
    require(coordinator["wave_ids"], "post-source diagnosis requires retained history")
    for wave_id in coordinator["wave_ids"]:
        wave = read(engine.wave_path(run, execution, wave_id))
        require(wave["status"] == "superseded" and not wave.get("active_task_ids")
                and not wave.get("integrated_task_ids"), "post-source history has live or future work")
        retention = validate_retained_wave(run, execution, wave)
        rows = []
        for row in retention["assignments"]:
            _, _, _, prepared, sealed = retirement._sealed_context(run, execution, wave_id, row["task_id"])
            assignment, state, termination = retirement.observe_sealed_termination(run, execution, wave_id, row["task_id"])
            repo, worktree, branch, archive, binding = retirement._candidate_context(
                run, execution, coordinator, wave, row, prepared, sealed)
            protected = retirement.protected_disposition(run, assignment)
            if protected is not None:
                candidate_sha = digest(protected)
            elif (archive / "retired.json").exists():
                _saved, sha = retirement._verify_archive(archive / "snapshot.json", binding, repo)
                receipt = {"schema": "workflow/revision-candidate-archived-v1", "binding": binding, "snapshot_sha256": sha}
                require(read(archive / "archived.json") == receipt
                        and read(archive / "retired.json") == {"schema": "workflow/revision-candidate-retired-v1",
                                                              "archive_sha256": digest(receipt)}
                        and not os.path.lexists(worktree) and worktree.resolve() not in engine.worktrees(repo)
                        and not engine.local_branch_exists(repo, branch), "retired source candidate changed")
                candidate_sha = digest(receipt)
            else:
                require(not any((archive / name).exists() for name in ("snapshot.json", "archived.json")),
                        "partially retired source candidate is not quiescent")
                retirement._identity(repo, worktree, branch, binding["head"])
                candidate = _candidate(worktree)
                expected = prepared.get("retained_candidates", {}).get(row["task_id"])
                require(expected is None or candidate == expected, "retained source candidate drifted")
                candidate_sha = digest(candidate)
            rows.append({"task_id": row["task_id"], "assignment_digest": assignment["assignment_digest"],
                         "state_sha256": digest(state), "termination_sha256": digest(termination),
                         "proof_path": row["proof_path"], "proof_sha256": row["proof_sha256"],
                         "candidate_sha256": candidate_sha})
        history.append({"wave_id": wave_id, "wave_sha256": digest(wave),
                        "retention_sha256": digest(retention), "tasks": rows})
    return history


def verify(run, execution, proof):
    """Verify frozen provenance only; no current basis, readiness or effects."""
    _bounded(proof)
    prepared, sealed, carry = _sealed(run, execution, proof["revision_id"])
    static = _static(run, execution, prepared, sealed, carry)
    require(set(proof) == set(static) | {"history", "retained_sha256", "identities_before", "identities", "helper_review", "helper_delta"}
            and all(proof.get(key) == value for key, value in static.items()), "post-source immutable identity changed")
    before = _identities(run, execution, prepared)
    require(proof["identities_before"] == before, "sealed source helper identities changed")
    _review_ref, delta = _review(run, prepared, sealed, before, proof["identities"], proof["helper_review"])
    require(proof["helper_delta"] == delta and digest(proof["history"]) == proof["retained_sha256"],
            "post-source diagnostic evidence changed")
    # Frozen reconciliation and native evidence stay verifiable after a fresh plan.
    from workflow_revision import _directory, _read
    from workflow_revision_retirement import _admitted_termination
    history = proof["history"]
    require(isinstance(history, list) and history and len(history) <= 4096
            and all(isinstance(row, dict) and set(row) == {"wave_id", "wave_sha256", "retention_sha256", "tasks"}
                    for row in history) and len({row["wave_id"] for row in history}) == len(history)
            and prepared["wave_id"] in {row["wave_id"] for row in history}, "post-source history is incomplete")
    for wave in history:
        wave_record = read(engine.wave_path(run, execution, wave["wave_id"]))
        require(digest(wave_record) == wave["wave_sha256"] and wave_record["status"] == "superseded"
                and not wave_record.get("active_task_ids") and not wave_record.get("integrated_task_ids"),
                "post-source frozen wave changed")
        retention = read(engine.execution_dir(run, execution) / "retentions" / (wave["wave_id"] + ".json"))
        require(digest(retention) == wave["retention_sha256"] and isinstance(wave["tasks"], list)
                and len(wave["tasks"]) == len(retention["assignments"])
                and {row["task_id"] for row in wave["tasks"]} == {row["task_id"] for row in retention["assignments"]},
                "post-source retention history changed")
        kinds = [kind for kind in ("test", "design", "validation", "source") if wave_record.get(kind + "_revision_id")]
        require(len(kinds) == 1, "post-source retained revision is ambiguous")
        kind = kinds[0]
        location = _directory(run, execution, wave_record[kind + "_revision_id"], kind)
        origin = _read(location / "prepare.json", f"workflow/{kind}-revision-prepare-v1")
        for row in wave["tasks"]:
            require(isinstance(row, dict) and set(row) == {
                "task_id", "assignment_digest", "state_sha256", "termination_sha256",
                "proof_path", "proof_sha256", "candidate_sha256"}
                and all(isinstance(row[key], str) and re.fullmatch(r"[0-9a-f]{64}", row[key])
                        for key in ("assignment_digest", "state_sha256", "termination_sha256",
                                    "proof_sha256", "candidate_sha256")),
                "post-source retained proof shape changed")
            require(any(item["task_id"] == row["task_id"] and item["proof_path"] == row["proof_path"]
                        and item["proof_sha256"] == row["proof_sha256"]
                        and item["assignment_digest"] == row["assignment_digest"] for item in retention["assignments"]),
                    "post-source retained membership changed")
            value = read(run / row["proof_path"])
            require(digest(value) == row["proof_sha256"] and value["termination_sha256"] == row["termination_sha256"],
                    "post-source reconciliation changed")
            assignment, state, observed = _admitted_termination(run, execution, wave_record, row, origin)
            require(assignment["assignment_digest"] == row["assignment_digest"]
                    and digest(state) == row["state_sha256"] and digest(observed) == row["termination_sha256"],
                    "post-source native evidence changed")
    return proof


def context(run, execution, session, *, helper_review=None, admitted=None):
    from workflow_objectives import authorize_coordinator, check_dispatch, _writers_quiescent
    from workflow_program import _verify_inputs
    from workflow_publication import _basis
    from workflow_revision import _checkout, _specs
    from workflow_resources import require_released
    from workflow_source_obligations import _inventory
    from workflow_validation import require_quiescent
    from workflow_impact import _identity_files
    run = Path(run).absolute()
    owner, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
    check_dispatch(run)
    coordinator = engine._load_coordinator(run, execution)
    require(coordinator["status"] == "waves_running" and coordinator.get("active_wave") is None
            and not coordinator.get("source_revision_id"), "post-source context is not quiescent")
    _writers_quiescent(run)
    require_released(run)
    require_quiescent(run)
    latest = objective["revisions"][-1]
    ref = latest.get("source_revision")
    require(isinstance(ref, dict) and ref.get("execution_id") == execution, "latest objective is not this source revision")
    prepared, sealed, carry = _sealed(run, execution, ref["revision_id"])
    require(latest == sealed["objective"] and coordinator["integration_head"] == sealed["head"]
            and coordinator["plan_digest"] == prepared["plan_sha256"] and _basis(run, execution) == prepared["basis_sha256"],
            "post-source context has already advanced")
    require(any(row[2]["sha256"] == sealed["sha256"] for row in _inventory(run, execution)), "source seal is not registered")
    _checkout(run, execution, coordinator)
    integration = Path(coordinator["integration_worktree"])
    source._index_flags(integration)
    require(engine.clean(integration) and engine.head(integration) == sealed["head"], "sealed integration drifted")
    project, after = _specs(coordinator)
    require(after == sealed["after"], "sealed source pair changed")
    verified = _verify_inputs(run, project, sealed["replacement"]["inputs"])
    require(digest(verified["definition"]) == sealed["replacement"]["inputs"]["program_sha256"], "sealed program changed")
    basis = read(run / "bases" / execution / (prepared["basis_sha256"] + ".json"))
    before = _identities(run, execution, prepared)
    identities = _identity_files(Path(coordinator["selected_project_root"]), owner=owner["owner"],
                                 task_policy=basis.get("task_acceptance_policy"))
    reference = None
    if helper_review is not None:
        path = Path(helper_review).absolute()
        value = source.private_record(run, path, "context")
        reference = {"reference": str(path.relative_to(run)), "sha256": digest(value)}
    reference, delta = _review(run, prepared, sealed, before, identities, reference)
    history = _history(run, execution, coordinator)
    proof = {**_static(run, execution, prepared, sealed, carry), "history": history, "retained_sha256": digest(history),
             "identities_before": before, "identities": identities, "helper_review": reference, "helper_delta": delta}
    _bounded(proof)
    require(admitted is None or proof == admitted, "current post-source context changed")
    return proof
