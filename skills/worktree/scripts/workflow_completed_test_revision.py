"""Counted, execution-local correction of inherited drivers and sealed literal pins.

This owner never reopens the delivered execution or transfers a historical PASS.
Its distinct prepare/seal route is deliberately narrower than ordinary editing.
"""

from pathlib import Path
import ast
import base64
import json
import os
import re

import workflow_execution as engine
import workflow_revision as revision
from workflow_objectives import authorize_coordinator, check_dispatch, validate_run
from workflow_publication import _basis
from workflow_state import WorkflowError, digest, read, stable, write

PREFIX = "workflow/completed-test-revision-"
PIN_PREFIX = "workflow/completed-test-pin-revision-"
HASH = re.compile(r"[0-9a-f]{64}\Z")
MARKER = "completed_test_revision_id"
HISTORY = "completed_test_revisions"


def require(condition, message):
    if not condition:
        raise WorkflowError("COMPLETED_TEST_REVISION_INVALID", message)


def _directory(run, execution, identity):
    engine._require_id(execution, engine.EXECUTION_ID_RE, "execution ID")
    require(isinstance(identity, str) and HASH.fullmatch(identity), "invalid revision identity")
    return engine.execution_dir(run, execution) / "completed-test-revisions" / identity


def _save(path, value):
    signed = {**value, "sha256": digest(value)}
    require(len(stable(signed)) <= 1024 * 1024, "revision record exceeds its bound")
    engine._reject_sensitive_evidence(stable(signed).decode())
    if path.exists():
        require(read(path) == signed, "immutable revision record changed")
    else:
        write(path, signed, exclusive=True)
    return signed


def _record(path, kind):
    value = read(path)
    require(value.get("schema") in {PREFIX + kind + "-v1", PIN_PREFIX + kind + "-v1"}
            and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"}),
            "revision receipt changed")
    return value


def _evidence(run, reference):
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"},
            "exact private evidence reference required")
    name = reference["path"]
    require(isinstance(name, str), "invalid evidence path")
    path = Path(name)
    require(not path.is_absolute() and path.as_posix() == name and ".." not in path.parts
            and path.is_relative_to("evidence"), "evidence must be below run/evidence")
    engine._reject_symlink_components(run / path, "completed test revision evidence")
    value = read(run / path)
    require(digest(value) == reference["sha256"], "private evidence digest changed")
    return value


def _document(run, path, schema, *, prefix=PREFIX):
    path = Path(path).expanduser().absolute()
    require(path.is_relative_to(run / "evidence"), "review must be under private run evidence")
    engine._reject_symlink_components(path, "completed test revision review")
    value = read(path)
    require(value.get("schema") == prefix + schema + "-v1", "unexpected review schema")
    return value


def _authority(run, execution, classification, dispatch, failed, *, active=True):
    from workflow_task_acceptance import _repair_owner
    return _repair_owner().completed_test_authority(
        run, execution, classification, dispatch, digest(failed), require_active=active)


def _retired(run, execution, reference, dispatch):
    import workflow_composition as composition
    retired = composition.retirement(run, reference)
    root = run / "factory/compositions" / reference
    intent = read(root / "intent.json")
    require(digest(intent) == reference and intent["execution_id"] == execution
            and retired["authority"]["dispatch_id"] == dispatch
            and composition._historical_checks(run, intent) == intent["checks"],
            "retired composition or original checks changed")
    return intent, retired


def _quiescent(run, execution):
    from workflow_composition import execution_quiescent, require_candidate_mutable
    from workflow_deferred_writers import require_no_live_writers
    from workflow_resources import require_released
    from workflow_validation import require_quiescent
    require_candidate_mutable(run, execution)
    execution_quiescent(run, execution)
    require_quiescent(run)
    require_released(run)
    require_no_live_writers(run)


def _history_snapshot(run, execution, coordinator):
    root = engine.execution_dir(run, execution)
    paths = sorted([*(root / "waves").glob("*.json"), *(root / "tasks").glob("*/*.json")])
    require(len(paths) <= 4096 and {p.stem for p in (root / "waves").glob("*.json")}
            == set(coordinator["wave_ids"]), "completed history inventory changed")
    require(all(engine._wave_satisfied(run, execution, coordinator, wave)
                for wave in coordinator["wave_ids"]), "candidate has incomplete waves")
    return {str(path.relative_to(root)): digest(read(path)) for path in paths}


def _coordinator_identity(coordinator):
    return {k: v for k, v in coordinator.items() if k != "updated_at"}


def _no_foreign_pending(coordinator):
    require(not any(value for key, value in coordinator.items()
                    if key.endswith("_revision_id") and key != MARKER),
            "another typed revision owns the candidate")


def _original_inputs(run, execution, coordinator, fingerprint):
    from workflow_impact import _identity_files
    from workflow_validation import load_frozen_plan
    basis = read(run / "bases" / execution / (fingerprint + ".json"))
    require(engine.canonical_digest(basis) == fingerprint and basis["execution_id"] == execution
            and basis["plan_digest"] == coordinator["plan_digest"], "prepared basis changed")
    require(basis["identities"] == _identity_files(Path(coordinator["selected_project_root"]),
                owner=basis["owner"], task_policy=basis.get("task_acceptance_policy")),
            "prepared helper or instruction identity changed")
    return load_frozen_plan(run, execution, fingerprint, historical=True)


def _helper_bridge(run, execution, authority, current, references):
    """Reviewed identity provenance only; never source qualification or PASS."""
    from workflow_support_revision import _helper_delta
    original = authority["fingerprints"].get("basis")
    require(isinstance(original, str) and original.startswith("sha256:")
            and HASH.fullmatch(original[7:]) and HASH.fullmatch(current), "invalid bridge basis identity")
    require(isinstance(references, list) and len(references) <= 8, "bounded helper review chain required")
    source = original[7:]

    def frozen(identity):
        value = read(run / "bases" / execution / (identity + ".json"))
        require(engine.canonical_digest(value) == identity and value["execution_id"] == execution,
                "helper bridge immutable basis changed")
        return value

    before = frozen(source)
    seen, reviews = {source}, []
    for reference in references:
        review = _evidence(run, reference)
        require(set(review) == {"schema", "execution_id", "from_basis_sha256", "to_basis_sha256", "files"}
                and review["schema"] == "workflow/completed-test-helper-review-v1"
                and review["execution_id"] == execution and review["from_basis_sha256"] == source
                and isinstance(review["to_basis_sha256"], str) and HASH.fullmatch(review["to_basis_sha256"])
                and review["to_basis_sha256"] not in seen, "helper review chain is not exact and contiguous")
        target = review["to_basis_sha256"]
        after = frozen(target)
        changed = _helper_delta(before, after, completed_test=True)
        require(changed and review["files"] == changed, "helper review does not bind the exact allowed delta")
        reviews.append({"reference": reference, "review": review})
        seen.add(target)
        source, before = target, after
    require(source == current, "helper reviews do not reach the current prepared basis")
    return {"event_basis_sha256": original[7:], "preparation_basis_sha256": current, "reviews": reviews}


def _ownership(run, execution, coordinator, intent, files, before):
    """The only allowed files are exact argv driver tokens from delivered checks."""
    from workflow_delivery import verify_completion
    from workflow_revision_retirement import _git_bytes
    require(isinstance(files, dict) and 1 <= len(files) <= 8, "one to eight inherited drivers required")
    for name, selection in files.items():
        require(isinstance(selection, dict)
                and set(selection) == {"owner_execution", "completion_sha256", "check_sha256", "before"},
                "exact inherited driver selection required")
        owner = selection["owner_execution"]
        require(isinstance(owner, str) and owner != execution and owner in intent["incorporated"],
                "driver is not inherited delivered work")
        completion = verify_completion(run, read(run / "delivery" / owner / "completion.json"))
        require(completion["execution_id"] == owner
                and digest(completion) == intent["incorporated"][owner] == selection["completion_sha256"],
                "delivered owner history changed")
        rows = [row for row in intent["checks"] if row["execution_id"] == owner
                and digest(row) == selection["check_sha256"]]
        require(len(rows) == 1 and name in rows[0]["check"]["argv"]
                and "{" not in name and "}" not in name, "path is not an exact inherited check driver")
        require(selection["before"] == before[name], "driver before identity changed")
        repo = Path(coordinator["integration_worktree"])
        data = _git_bytes(repo, "show", completion["result_sha"] + ":" + name, limit=1048576)
        entry = _git_bytes(repo, "ls-tree", "-z", completion["result_sha"], "--", name, limit=4096).decode()
        require(engine.sha256_bytes(data) == before[name]["sha256"]
                and re.fullmatch(re.escape(before[name]["mode"]) + r" blob [0-9a-f]{40,64}\t"
                                 + re.escape(name) + "\0", entry),
                "candidate driver differs from its delivered owner")


def _verify_archive(run, execution, prepared, *, active):
    if _is_pin(prepared):
        return _verify_pin_archive(run, execution, prepared, active=active)
    intent, retired = _retired(run, execution, prepared["composition_reference"], prepared["revision_id"])
    authority = _authority(run, execution, prepared["authority"]["classification_id"],
                           prepared["revision_id"], retired["failure"], active=active)
    require(authority == prepared["authority"] and digest(retired) == prepared["retirement_sha256"]
            and intent["checks"] == prepared["original_checks"]
            and intent["candidate_head"] == prepared["parent"]
            and prepared["execution_id"] == execution, "prepared authority or composition changed")
    require(_helper_bridge(run, execution, authority, prepared["basis_sha256"],
                           prepared["declaration"]["helper_reviews"]) == prepared["helper_bridge"],
            "prepared helper provenance changed")
    _evidence(run, prepared["declaration"]["causal_evidence"])
    original = prepared["coordinator"]
    _ownership(run, execution, original, intent, prepared["declaration"]["files"], prepared["test_files"])
    require(_history_snapshot(run, execution, original) == prepared["history"], "completed task history changed")
    from workflow_validation import load_frozen_plan
    require(load_frozen_plan(run, execution, prepared["basis_sha256"], historical=True)
            == prepared["validation_plan"], "original validation contract changed")


def _verify_pending(run, execution, coordinator, prepared, objective, *, committed=None):
    require(coordinator.get(MARKER) == prepared["revision_id"]
            and coordinator["status"] == "test_revision_pending", "revision is not the selected pending owner")
    _no_foreign_pending(coordinator)
    expected = {**prepared["coordinator"], "status": "test_revision_pending", MARKER: prepared["revision_id"]}
    require(_coordinator_identity(coordinator) == expected
            and _basis(run, execution) == prepared["basis_sha256"]
            and objective["revisions"][-1]["sha256"] == prepared["objective_sha256"], "pending candidate changed")
    engine._factory_admission(run, coordinator)
    _verify_archive(run, execution, prepared, active=True)
    _original_inputs(run, execution, prepared["coordinator"], prepared["basis_sha256"])
    integration = Path(coordinator["integration_worktree"])
    if committed is None:
        revision._checkout(run, execution, coordinator)
        current = engine._verify_execution_objective_impact(run, execution, coordinator)
    else:
        # A different HEAD is admitted only after the exact journaled commit,
        # including its review binding, has been authenticated by the caller.
        require(committed == _record(_directory(run, execution, prepared["revision_id"]) / "commit.json", "commit")
                and committed["prepare_sha256"] == prepared["sha256"], "interrupted commit journal changed")
        _commit_verified(integration, prepared, committed, committed["message"])
        revision._checkout(run, execution, coordinator, strict=False)
        from workflow_impact import verify_execution
        current = verify_execution(run, execution, coordinator["plan_digest"],
                                   Path(coordinator["selected_project_root"]), strict_head=False)
    require(engine.canonical_digest(current) == prepared["basis_sha256"],
            "current execution inputs differ from the prepared basis")
    require(revision._specs(coordinator)[1] == prepared["specs"], "canonical specs changed")
    _quiescent(run, execution)
    if _is_pin(prepared):
        _pin_outer(coordinator, prepared["aggregate"])
        _pin_index(integration, prepared["test_files"])
    if committed is None:
        require(revision._changed_paths(integration, prepared["parent"])
                <= set(prepared["test_files"]), "unrelated candidate paths changed")


def prepare_completed_test_revision(run, execution, classification_id, dispatch_id,
                                    composition_reference, declaration_path, session):
    """Prepare an exact inherited-driver edit after counted composition retirement."""
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers", execution)
        _, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        coordinator = engine._load_coordinator(run, execution)
        directory = _directory(run, execution, dispatch_id)
        declaration = _document(run, declaration_path, "declaration")
        require(set(declaration) == {"schema", "composition_reference", "files", "causal_evidence", "reason", "helper_reviews"}
                and declaration["composition_reference"] == composition_reference,
                "declaration does not select the exact failed composition")
        _reason(declaration["reason"])
        _evidence(run, declaration["causal_evidence"])
        if (directory / "prepare.json").exists():
            prepared = _record(directory / "prepare.json", "prepare")
            require(prepared["declaration"] == declaration
                    and prepared["authority"]["classification_id"] == classification_id
                    and not (directory / "sealed.json").exists(), "preparation replay changed")
            if coordinator.get(MARKER) == dispatch_id:
                _verify_pending(run, execution, coordinator, prepared, objective)
                return prepared
            # A published intent alone grants no edit authority, even after a crash.
            require(_coordinator_identity(coordinator) == prepared["coordinator"],
                    "unselected preparation cannot replace advanced state")
        else:
            prepared = None
        _no_foreign_pending(coordinator)
        require(coordinator["status"] == "integrated" and coordinator.get("factory_epoch") is not None
                and coordinator.get("active_wave") is None and not coordinator.get("promoted_head")
                and not coordinator.get(MARKER) and not coordinator.get("authoring_checkpoints")
                and not coordinator.get("factory_replan_from"), "candidate is outside completed-test revision scope")
        engine._factory_admission(run, coordinator)
        _quiescent(run, execution)
        revision._checkout(run, execution, coordinator)
        integration = Path(coordinator["integration_worktree"])
        require(engine.clean(integration) and engine.head(integration) == coordinator["integration_head"]
                and engine.branch(integration) == coordinator["integration_branch"], "candidate must be clean and exact")
        intent, retired = _retired(run, execution, composition_reference, dispatch_id)
        authority = _authority(run, execution, classification_id, dispatch_id, retired["failure"])
        fingerprint = _basis(run, execution)
        bridge = _helper_bridge(run, execution, authority, fingerprint, declaration["helper_reviews"])
        current_basis = engine._verify_execution_objective_impact(run, execution, coordinator)
        require(engine.canonical_digest(current_basis) == fingerprint, "normal current basis verification changed")
        _, specs = revision._specs(coordinator)
        expected = {**{key: "sha256:" + value for key, value in specs.items()},
                    "plan": "sha256:" + coordinator["plan_digest"]}
        require(authority["integration_commit"] == intent["candidate_head"] == coordinator["integration_head"]
                and all(authority["fingerprints"].get(k) == v for k, v in expected.items())
                and retired["failure"]["candidate_plan"] == coordinator["plan_digest"], "repair candidate binding changed")
        require(isinstance(declaration["files"], dict) and 1 <= len(declaration["files"]) <= 8
                and all(isinstance(name, str) for name in declaration["files"]), "invalid file declaration")
        before = revision._test_files(run, execution, coordinator, list(declaration["files"]))
        _ownership(run, execution, coordinator, intent, declaration["files"], before)
        value = {"schema": PREFIX + "prepare-v1", "execution_id": execution, "revision_id": dispatch_id,
                 "authority": authority, "composition_reference": composition_reference,
                 "retirement_sha256": digest(retired), "original_checks": intent["checks"],
                 "parent": coordinator["integration_head"], "basis_sha256": fingerprint,
                 "helper_bridge": bridge,
                 "objective_sha256": objective["revisions"][-1]["sha256"], "specs": specs,
                 "coordinator": _coordinator_identity(coordinator), "declaration": declaration, "test_files": before,
                 "validation_plan": _original_inputs(run, execution, coordinator, fingerprint),
                 "history": _history_snapshot(run, execution, coordinator)}
        if prepared is not None:
            require(prepared == {**value, "sha256": digest(value)}, "unselected preparation inputs changed")
        prepared = _save(directory / "prepare.json", value)
        coordinator.update(status="test_revision_pending", **{MARKER: dispatch_id})
        engine._save_coordinator(run, execution, coordinator)
        return prepared


def observe_completed_test_revision(run, execution):
    """Observe only selected pending authority; an unselected prepare is inert."""
    with engine._execution_transition_lock(run, execution):
        _, objective = validate_run(run, owner="agentic-sdlc")
        check_dispatch(run)
        coordinator = engine._load_coordinator(run, execution)
        prepared = _record(_directory(run, execution, coordinator.get(MARKER)) / "prepare.json", "prepare")
        _verify_pending(run, execution, coordinator, prepared, objective)
        return prepared


def _reason(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 2048, "bounded review reason required")
    engine._reject_sensitive_evidence(value)


def _review(run, execution, coordinator, prepared, path):
    value = _document(run, path, "review", prefix=PIN_PREFIX if _is_pin(prepared) else PREFIX)
    after = revision._test_files(run, execution, coordinator, list(prepared["test_files"]))
    _review_value(run, prepared, value, after)
    return value, after


def _review_value(run, prepared, value, after):
    flags = {"test_only", "criteria_unchanged", "assertions_preserved", "negative_controls_preserved",
             "full_original_aggregate_required"}
    extra = set()
    if _is_pin(prepared):
        flags.add("all_authorized_dependency_corrections_preserved")
        extra.add("projection_sha256")
        require(after == prepared["expected_files"] and value.get("projection_sha256") == digest(prepared["projection"]),
                "pin review must match the independently derived bytes")
    require(isinstance(after, dict) and set(after) == set(prepared["test_files"]), "reviewed file membership changed")
    files = {name: {"before": before, "after": after[name]} for name, before in prepared["test_files"].items()}
    require(set(value) == {"schema", "prepare_sha256", "files", "original_checks_sha256", "controls", "reason", *flags, *extra}
            and value["schema"] == (PIN_PREFIX if _is_pin(prepared) else PREFIX) + "review-v1"
            and value["prepare_sha256"] == prepared["sha256"] and value["files"] == files
            and value["original_checks_sha256"] == digest(prepared["original_checks"])
            and all(value[key] is True for key in flags)
            and all(after[name] != before and after[name]["mode"] == before["mode"]
                    for name, before in prepared["test_files"].items()), "exact test-only review is required")
    _reason(value["reason"])
    require(isinstance(value["controls"], list) and 1 <= len(value["controls"]) <= 8
            and len({digest(row) for row in value["controls"]}) == len(value["controls"]), "bounded control evidence required")
    for reference in value["controls"]:
        _evidence(run, reference)


def _commit_verified(integration, prepared, intent, message):
    current = engine.head(integration)
    require(revision._git(integration, "rev-list", "--parents", "-n", "1", current).split()
            == [current, prepared["parent"]]
            and revision._git(integration, "show", "-s", "--format=%s", current) == message
            and revision._git(integration, "rev-parse", current + "^{tree}") == intent["tree"]
            and engine.clean(integration), "commit is not the exact journaled clean direct child")
    return current


def seal_completed_test_revision(run, execution, revision_id, review_path, message, session):
    """Commit only reviewed driver bytes; leave every validation obligation pending."""
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers", execution)
        _, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        _reason(message)
        require("\n" not in message and "\r" not in message and message == message.strip(),
                "one exact trimmed commit subject required")
        directory = _directory(run, execution, revision_id)
        prepared = _record(directory / "prepare.json", "prepare")
        coordinator = engine._load_coordinator(run, execution)
        integration = Path(coordinator["integration_worktree"])
        if (directory / "sealed.json").exists() and not coordinator.get(MARKER):
            sealed = _record(directory / "sealed.json", "sealed")
            require({"revision_id": revision_id, "sha256": sealed["sha256"]} in coordinator.get(HISTORY, [])
                    and coordinator["status"] == "integrated" and coordinator.get("active_wave") is None
                    and coordinator["integration_head"] == sealed["head"] and sealed["message"] == message
                    and engine.branch(integration) == coordinator["integration_branch"],
                    "sealed replay cannot replace advanced state")
            _no_foreign_pending(coordinator)
            revision._checkout(run, execution, coordinator)
            _verify_archive(run, execution, prepared, active=False)
            _quiescent(run, execution)
            review, _ = _review(run, execution, coordinator, prepared, review_path)
            require(digest(review) == sealed["review_sha256"], "sealed review changed")
            _commit_verified(integration, prepared, sealed, message)
            require(engine.canonical_digest(engine._verify_execution_objective_impact(run, execution, coordinator))
                    == _basis(run, execution), "sealed replay requires the current verified basis")
            _completed(run, execution, coordinator)
            return sealed
        review, after = _review(run, execution, coordinator, prepared, review_path)
        prefix = PIN_PREFIX if _is_pin(prepared) else PREFIX
        binding = {"schema": prefix + "commit-v1", "execution_id": execution, "revision_id": revision_id,
                   "prepare_sha256": prepared["sha256"], "parent": prepared["parent"],
                   "review_sha256": digest(review), "message": message}
        if engine.head(integration) == prepared["parent"]:
            _verify_pending(run, execution, coordinator, prepared, objective)
            require(revision._changed_paths(integration, prepared["parent"]) == set(prepared["test_files"]),
                    "only the exact reviewed drivers may change")
            revision._git(integration, "add", "-A")
            if _is_pin(prepared):
                _pin_index(integration, prepared["expected_files"])
            staged = set(filter(None, revision._raw_git(integration, "diff", "--cached", "--no-renames", "--name-only", "-z").decode().split("\0")))
            require(staged == set(prepared["test_files"]) and all(
                engine.sha256_bytes(revision._raw_git(integration, "show", ":" + name)) == row["sha256"]
                for name, row in after.items()), "staged bytes differ from reviewed drivers")
            require(_review(run, execution, coordinator, prepared, review_path)[0] == review,
                    "review changed before commit")
            intent = _save(directory / "commit.json", {**binding, "tree": revision._git(integration, "write-tree")})
            _verify_pending(run, execution, coordinator, prepared, objective)
            revision._git(integration, "commit", "-m", message)
        else:
            intent = _record(directory / "commit.json", "commit")
            require(all(intent.get(k) == v for k, v in binding.items()), "interrupted commit authority changed")
            _commit_verified(integration, prepared, intent, message)
            _verify_pending(run, execution, coordinator, prepared, objective, committed=intent)
        current = _commit_verified(integration, prepared, intent, message)
        projection = {"projection_after": _pin_post_projection(run, prepared, current)} if _is_pin(prepared) else {}
        sealed = _save(directory / "sealed.json", {**binding, "schema": prefix + "sealed-v1",
                       "head": current, "tree": intent["tree"], "after": after, "review": review, **projection})
        coordinator.update(status="integrated", integration_head=current,
                           factory_replan_from=prepared["coordinator"]["plan_digest"])
        coordinator.pop(MARKER)
        history = coordinator.setdefault(HISTORY, [])
        selected = {"revision_id": revision_id, "sha256": sealed["sha256"]}
        require(selected not in history, "revision history already selected")
        history.append(selected)
        engine._save_coordinator(run, execution, coordinator)
        return sealed


def _history_rows(coordinator):
    history = coordinator.get(HISTORY, [])
    require(isinstance(history, list) and len(history) <= 32, "invalid completed test revision history")
    require(all(isinstance(row, dict) and set(row) == {"revision_id", "sha256"}
                and all(isinstance(value, str) and HASH.fullmatch(value) for value in row.values()) for row in history),
            "invalid completed test revision history row")
    require(len({row["revision_id"] for row in history}) == len(history), "duplicate completed revision")
    return history


def _completed(run, execution, coordinator, *, historical=False):
    require(not coordinator.get(MARKER), "complete the selected test revision before continuing")
    history = _history_rows(coordinator)
    if historical:
        # A retained event authenticates its old coordinator snapshot. Later
        # seals cannot rewrite that snapshot, nor may it select an arbitrary
        # subset of today's history. Do not recursively qualify later repairs
        # while replaying the event that authorized them.
        current = engine._load_coordinator(run, execution)
        require(history and _history_rows(current)[:len(history)] == history
                and current["integration_worktree"] == coordinator["integration_worktree"],
                "historical completed revisions are not the selected prefix")
    directory = engine.execution_dir(run, execution) / "completed-test-revisions"
    published = list(directory.glob("*/sealed.json"))
    require(len(published) <= 32, "completed revision archive exceeds its bound")
    selected_ids, published_ids = {row["revision_id"] for row in history}, {path.parent.name for path in published}
    require(selected_ids <= published_ids if historical else selected_ids == published_ids,
            "selected completed history omits or invents a sealed revision")
    records = []
    for index, row in enumerate(history):
        require(isinstance(row, dict) and set(row) == {"revision_id", "sha256"}, "invalid revision history row")
        directory = _directory(run, execution, row["revision_id"])
        prepared, sealed = _record(directory / "prepare.json", "prepare"), _record(directory / "sealed.json", "sealed")
        intent = _record(directory / "commit.json", "commit")
        require(sealed["sha256"] == row["sha256"] and sealed["prepare_sha256"] == prepared["sha256"]
                and sealed["schema"] == (PIN_PREFIX if _is_pin(prepared) else PREFIX) + "sealed-v1"
                and intent["schema"] == (PIN_PREFIX if _is_pin(prepared) else PREFIX) + "commit-v1"
                and prepared["coordinator"].get(HISTORY, []) == history[:index]
                and all(sealed.get(k) == v for k, v in intent.items() if k not in {"schema", "sha256"}),
                "completed revision lineage changed")
        _verify_archive(run, execution, prepared, active=False)
        _review_value(run, prepared, sealed["review"], sealed["after"])
        require(digest(sealed["review"]) == sealed["review_sha256"], "sealed review changed")
        integration = Path(coordinator["integration_worktree"])
        require(revision._git(integration, "rev-list", "--parents", "-n", "1", sealed["head"]).split()
                == [sealed["head"], prepared["parent"]]
                and revision._git(integration, "rev-parse", sealed["head"] + "^{tree}") == sealed["tree"]
                and revision._git(integration, "show", "-s", "--format=%s", sealed["head"]) == sealed["message"],
                "sealed Git lineage changed")
        changed = set(filter(None, revision._raw_git(integration, "diff-tree", "--no-commit-id", "--no-renames",
                                                    "--name-only", "-r", "-z", sealed["head"]).decode().split("\0")))
        require(changed == set(prepared["test_files"]) and all(
            engine.sha256_bytes(revision._raw_git(integration, "show", sealed["head"] + ":" + name)) == row["sha256"]
            for name, row in sealed["after"].items()), "sealed driver bytes changed")
        if _is_pin(prepared):
            _pin_projection_records(directory, sealed["projection_after"], "projection-after")
            _verify_pin_projection(integration, prepared, sealed["projection_after"], sealed["head"])
        records.append((prepared, sealed))
    return records


def review_replan(run, execution, coordinator, plan_path, replacement_validation):
    records = _completed(run, execution, coordinator)
    if not records:
        return
    prepared, sealed = records[-1]
    require(engine.sha256_bytes(Path(plan_path).read_bytes()) != prepared["coordinator"]["plan_digest"]
            and replacement_validation == prepared["validation_plan"]
            and coordinator["integration_head"] == sealed["head"],
            "completed test revision requires a distinct plan with unchanged full validation contract")


def require_final_validation(run, execution, coordinator):
    records = _completed(run, execution, coordinator)
    if not records:
        return
    from workflow_validation import load_plan, verify
    prepared, sealed = records[-1]
    integration = Path(coordinator["integration_worktree"])
    require(coordinator["plan_digest"] != prepared["coordinator"]["plan_digest"]
            and not coordinator.get("factory_replan_from")
            and coordinator["integration_head"] == sealed["head"] == engine.head(integration)
            and engine.clean(integration) and load_plan(run, execution) == prepared["validation_plan"],
            "settle the exact revised candidate and unchanged validation contract")
    verify(run, execution, None)


def require_original_checks(run, execution, coordinator, checks):
    records = _completed(run, execution, coordinator)
    if not records:
        return
    require_final_validation(run, execution, coordinator)
    for prepared, _ in records:
        for owner in {row["execution_id"] for row in prepared["original_checks"]}:
            before = [row for row in prepared["original_checks"] if row["execution_id"] == owner]
            after = [row for row in checks if row["execution_id"] == owner]
            if owner == execution:
                require([row["check"] for row in after] == [row["check"] for row in before]
                        and all(row["plan_sha256"] == coordinator["plan_digest"]
                                and row["basis_sha256"] == _basis(run, execution) for row in after),
                        "incoming original aggregate checks changed")
            else:
                require(after == before, "inherited original aggregate checks changed")


def _is_pin(prepared):
    return prepared.get("schema") == PIN_PREFIX + "prepare-v1"


def _pin_blob(repo, tree, name, *, read_limit=1048576):
    from workflow_revision_retirement import _git_bytes
    entry = _git_bytes(repo, "ls-tree", "-z", tree, "--", name, limit=4096).decode()
    match = re.fullmatch(r"(100644|100755) blob ([0-9a-f]{40,64})\t" + re.escape(name) + "\0", entry)
    require(match is not None, "pin driver is not one existing regular Git blob")
    raw = _git_bytes(repo, "cat-file", "blob", match[2], limit=read_limit)
    return {"mode": match[1], "sha256": engine.sha256_bytes(raw), "blob": match[2]}, raw


def _pin_identity(value):
    return {key: value[key] for key in ("mode", "sha256")}


def _pin_index(repo, files):
    # A hidden flag on an unrelated path can conceal a dirty candidate from Git.
    # Use the existing bounded Git owner and deny before any derivation or stage.
    observed = engine._git_process(["git", "ls-files", "-v", "-z"], repo)
    entries = observed.stdout.split(b"\0")
    require(observed.returncode == 0 and entries[-1:] == [b""]
            and all(row.startswith(b"H ") for row in entries[:-1]),
            "candidate index contains hidden flags or unresolved entries")
    for name, expected in files.items():
        flags = revision._raw_git(repo, "ls-files", "-v", "-z", "--", name)
        stage = revision._raw_git(repo, "ls-files", "--stage", "-z", "--", name).decode()
        require(flags == b"H " + name.encode() + b"\0"
                and re.fullmatch(expected["mode"] + r" [0-9a-f]{40,64} 0\t" + re.escape(name) + "\0", stage),
                "pin driver index mode, stage or hidden flags changed")


def _pin_literals(raw):
    """Return validated literal values and UTF-8 byte spans without executing code."""
    require(len(raw) <= 1048576, "pin transformation exceeds its bound")
    try:
        tree = ast.parse(raw.decode("utf-8"))
    except (ValueError, SyntaxError, UnicodeError) as error:
        raise WorkflowError("COMPLETED_TEST_REVISION_INVALID", "pin driver is not supported Python") from error
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    stores = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
              and node.id == "FROZEN_INPUTS" and isinstance(node.ctx, ast.Store)]
    require(len(stores) == 1, "pin map must have one assignment")
    assignment = parents[id(stores[0])]
    require(isinstance(assignment, ast.Assign) and assignment in tree.body and len(assignment.targets) == 1
            and assignment.targets[0] is stores[0] and isinstance(assignment.value, ast.Dict),
            "pin map must be one module-level literal dictionary")
    for node in ast.walk(tree):
        require(not (isinstance(node, ast.Name) and node.id == "FROZEN_INPUTS" and isinstance(node.ctx, ast.Del)),
                "pin map deletion is unsupported")
        if isinstance(node, ast.Name) and node.id == "FROZEN_INPUTS" and isinstance(node.ctx, ast.Load):
            parent = parents[id(node)]
            require((isinstance(parent, ast.Attribute) and parent.value is node
                     and parent.attr in {"items", "keys", "values", "get", "copy"}
                     and isinstance(parents.get(id(parent)), ast.Call)
                     and parents[id(parent)].func is parent)
                    or (isinstance(parent, ast.Subscript) and parent.value is node
                        and isinstance(parent.ctx, ast.Load)), "pin map aliases or mutations are unsupported")
    lines = raw.splitlines(keepends=True)
    offsets, offset = [], 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    values, spans = {}, {}
    for key, value in zip(assignment.value.keys, assignment.value.values):
        require(isinstance(key, ast.Constant) and isinstance(key.value, str)
                and isinstance(value, ast.Constant) and isinstance(value.value, str)
                and HASH.fullmatch(value.value), "pin map must contain only literal path/digest pairs")
        name = key.value
        require(name and name != "." and name not in values and not Path(name).is_absolute()
                and Path(name).as_posix() == name and not {"..", ".git"}.intersection(Path(name).parts),
                "pin map path is duplicated or noncanonical")
        start, end = offsets[value.lineno - 1] + value.col_offset, offsets[value.end_lineno - 1] + value.end_col_offset
        token = raw[start:end]
        require(re.fullmatch(rb"(['\"])[0-9a-f]{64}\1", token) is not None,
                "pin digest must be one plain quoted hexadecimal token")
        values[name], spans[name] = value.value, (start + 1, end - 1)
    return values, spans


def _pin_transform(raw, replacements):
    """Only exact hexadecimal value spans in one literal map; never execute code."""
    require(1 <= len(replacements) <= 32, "pin transformation exceeds its bound")
    values, spans = _pin_literals(raw)
    require(set(replacements) <= set(values), "declared pin is absent")
    changes = []
    for name, pair in replacements.items():
        require(isinstance(pair, dict) and set(pair) == {"before", "after"}
                and pair["before"] == values[name] and HASH.fullmatch(str(pair["after"]))
                and pair["after"] != pair["before"], "pin replacement is not exact")
        start, end = spans[name]
        changes.append({"key": name, "start": start, "end": end, **pair})
    result = raw
    for row in sorted(changes, key=lambda item: item["start"], reverse=True):
        result = result[:row["start"]] + row["after"].encode() + result[row["end"]:]
    return result, sorted(changes, key=lambda item: item["key"])


def _pin_failure(run, execution, reference):
    from workflow_validation import _historical_receipt, digest as validation_digest
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"}, "exact final failure reference required")
    name = reference["path"]
    require(isinstance(name, str), "invalid final failure reference")
    path = Path(name)
    root = engine.execution_dir(run, execution) / "validation/receipts"
    require(isinstance(name, str) and not path.is_absolute() and path.as_posix() == name
            and ".." not in path.parts and run / path == root / path.name
            and HASH.fullmatch(path.stem), "final failure reference escaped its owner")
    failed = read(run / path)
    require(digest(failed) == reference["sha256"] and validation_digest(failed) == path.stem,
            "final failure canonical identity changed")
    target = failed.get("target", {})
    require(target.get("execution_id") == execution and target.get("run_id") == run.name
            and target.get("wave_id") is None and target.get("task_id") is None,
            "pin repair requires final candidate validation")
    _historical_receipt(run, execution, path.stem, target, failed=True)
    require(all(row.get("local_group_quiescent") is True and row.get("output_complete") is True
                for row in failed["outcomes"]), "failed final evaluator is not quiescent and complete")
    return failed


def _pin_outer(coordinator, aggregate):
    repo = Path(coordinator["project_root"])
    require(engine.clean(repo) and engine.head(repo) == aggregate["head"]
            and engine.branch(repo) == coordinator["base_branch"], "aggregate advanced; reconcile without a repair charge")


def _pin_direct_mismatches(repo, tree, raw, scope):
    """Read every direct literal input from this exact Git tree; never recurse."""
    literals, _ = _pin_literals(raw)
    require(1 <= len(literals) <= 256, "direct pin input count exceeds its bound")
    total, mismatches = len(raw), []
    for key, expected in sorted(literals.items()):
        path = Path(scope) / key
        require(not path.is_absolute() and not {"..", ".git"}.intersection(path.parts),
                "direct pin input escaped its selected project")
        # These are observed data inputs, never payloads the revision may edit.
        identity, content = _pin_blob(repo, tree, path.as_posix(), read_limit=4 * 1024 * 1024)
        total += len(content)
        require(total <= 32 * 1024 * 1024, "direct pin input bytes exceed their bound")
        if identity["sha256"] != expected:
            mismatches.append({"path": key, "expected": expected, "actual": identity["sha256"]})
    return mismatches


def _pin_causal_evidence(run, reference, event):
    """Bind semantic declaration and named raw event identity to the same read."""
    from workflow_state import directory, _regular, _identity
    require(isinstance(reference, dict) and set(reference) == {"path", "sha256"},
            "exact private causal evidence reference required")
    name = reference["path"]
    require(isinstance(name, str), "invalid causal evidence path")
    relative = Path(name)
    require(not relative.is_absolute() and relative.as_posix() == name and ".." not in relative.parts
            and relative.is_relative_to("evidence"), "causal evidence must be below run/evidence")
    path = run / relative
    with directory(path.parent) as parent:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(descriptor, "rb") as stream:
            before = os.fstat(stream.fileno())
            _regular(before)
            raw = stream.read(4 * 1024 * 1024 + 1)
            after = os.fstat(stream.fileno())
            bound = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            require(len(raw) <= 4 * 1024 * 1024 and _identity(before) == _identity(after) == _identity(bound),
                    "causal evidence changed during observation")
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as error:
        raise WorkflowError("COMPLETED_TEST_REVISION_INVALID", "causal evidence JSON is invalid") from error
    require(isinstance(value, dict) and digest(value) == reference["sha256"],
            "causal evidence semantic identity changed")
    require(event.get("evidence_digests", {}).get("causal_binding") == "sha256:" + engine.sha256_bytes(raw),
            "causal evidence raw byte identity is not the named event binding")
    return value


def _pin_cause(run, execution, declaration, failed, checks, repo, scope, event):
    """Bind the independently admitted failed outcome to this exact drift edge."""
    from workflow_validation import digest as validation_digest
    outcome = failed["outcomes"][-1]
    rows = [row for row in checks if row["execution_id"] == execution
            and row["check"]["id"] == outcome["id"]
            and validation_digest(row["check"]) == outcome["check_sha256"]]
    require(len(rows) == 1 and len(declaration["incoming_drivers"]) == 1,
            "pin cause requires the unique actual failed incoming check and driver")
    name, selection = next(iter(declaration["incoming_drivers"].items()))
    require(selection["check_sha256"] == digest(rows[0]) and name in rows[0]["check"]["argv"],
            "actual failed check does not own the selected pin driver")
    identity, raw = _pin_blob(repo, failed["target"]["head"], name)
    require(_pin_identity(identity) == selection["before"], "causal pin driver preimage changed")
    literals, _ = _pin_literals(raw)
    cause = _pin_causal_evidence(run, declaration["causal_evidence"], event)
    fields = {"observed_at", "head", "driver_sha256", "frozen_input_count", "mismatches", "diagnostic_source",
              "console_reconstruction", "earliest_failure", "snapshot_created", "substantive_checks_run",
              "causal_owner", "repair_status"}
    require(set(cause) == fields and cause["head"] == failed["target"]["head"]
            and cause["driver_sha256"] == identity["sha256"]
            and type(cause["frozen_input_count"]) is int and cause["frozen_input_count"] == len(literals)
            and cause["earliest_failure"] == "frozen-inputs/frozen-input-drift"
            and cause["snapshot_created"] is False and cause["substantive_checks_run"] is False,
            "causal evidence is not the exact pre-snapshot frozen-input drift")
    console = cause["console_reconstruction"]
    output_bytes = outcome.get("output_bytes")
    require(isinstance(console, dict) and set(console) == {"bytes", "sha256", "serializer_source", "raw_stdout_recovered"}
            and type(console["bytes"]) is int and console["bytes"] > 0
            and isinstance(output_bytes, list) and len(output_bytes) == 2
            and all(type(count) is int and count >= 0 for count in output_bytes)
            and console["bytes"] == output_bytes[0]
            and console["sha256"] == outcome["output_sha256"][0]
            and isinstance(console["serializer_source"], str) and console["serializer_source"]
            and type(console["raw_stdout_recovered"]) is bool,
            "causal console identity does not bind the failed receipt")
    expected = []
    for pin in declaration["pins"]:
        require(pin["incoming_driver"] == name and pin["key"] in literals
                and (Path(scope) / pin["key"]).as_posix() == pin["dependency_path"],
                "causal pin edge is not the declared dependency")
        current = _pin_blob(repo, failed["target"]["head"], pin["dependency_path"])[0]
        expected.append({"path": pin["key"], "expected": literals[pin["key"]], "actual": current["sha256"]})
        require(literals[pin["key"]] != current["sha256"], "causal edge is not a current frozen-input mismatch")
    require(_pin_direct_mismatches(repo, failed["target"]["head"], raw, scope)
            == sorted(expected, key=lambda row: row["path"]),
            "causal direct-input mismatch closure has an undeclared edge")
    require(isinstance(cause["mismatches"], list) and len(cause["mismatches"]) == len(expected)
            and all(isinstance(row, dict) and set(row) == {"path", "expected", "actual"}
                    and isinstance(row["path"], str) for row in cause["mismatches"])
            and sorted(cause["mismatches"], key=lambda row: row["path"]) == sorted(expected, key=lambda row: row["path"]),
            "causal mismatch closure is missing, extra or unrelated")


def _pin_dependency(run, repo, name, selection, prior, aggregate, checks):
    """Check ownership and later delivered correction provenance are distinct."""
    from workflow_delivery import verify_completion
    from workflow_task_acceptance import _repair_owner
    require(set(selection) == {"prior_seal", "candidate_before", "check_owner", "correction_owner"},
            "exact dependency provenance required")
    prior_prepare, prior_seal = prior
    require(selection["prior_seal"] == {"revision_id": prior_seal["revision_id"], "sha256": prior_seal["sha256"]}
            and selection["candidate_before"] == prior_seal["after"].get(name), "dependency is not the prior sealed correction")
    check_owner, correction = selection["check_owner"], selection["correction_owner"]
    require(set(check_owner) == {"execution_id", "completion_sha256", "qualified_check_sha256"}
            and set(correction) == {"execution_id", "completion_sha256", "result_sha", "correction_seal", "after"},
            "distinct exact check and correction owners required")
    rows = [row for row in checks if row["execution_id"] == check_owner["execution_id"]
            and digest(row) == check_owner["qualified_check_sha256"]]
    require(len(rows) == 1 and rows[0] in prior_prepare["original_checks"] and name in rows[0]["check"]["argv"],
            "dependency is not an original qualified argv driver")
    original = verify_completion(run, read(run / "delivery" / check_owner["execution_id"] / "completion.json"))
    delivered = verify_completion(run, read(run / "delivery" / correction["execution_id"] / "completion.json"))
    require(digest(original) == check_owner["completion_sha256"] == aggregate["incorporated"].get(check_owner["execution_id"])
            and digest(delivered) == correction["completion_sha256"] == aggregate["incorporated"].get(correction["execution_id"])
            and delivered["result_sha"] == correction["result_sha"], "delivered dependency provenance changed")
    require(_pin_identity(_pin_blob(repo, original["result_sha"], name)[0]) == prior_prepare["test_files"].get(name),
            "original check owner preimage changed")
    reference = correction["correction_seal"]
    require(set(reference) == {"revision_id", "sha256"}, "exact typed correction seal required")
    directory = _directory(run, correction["execution_id"], reference["revision_id"])
    prepared, sealed, commit = (_record(directory / (kind + ".json"), kind)
                                for kind in ("prepare", "sealed", "commit"))
    require(prepared["schema"] == PREFIX + "prepare-v1" and sealed["schema"] == PREFIX + "sealed-v1"
            and prepared["execution_id"] == sealed["execution_id"] == correction["execution_id"]
            and prepared["revision_id"] == sealed["revision_id"] == reference["revision_id"]
            and sealed["sha256"] == reference["sha256"] and sealed["prepare_sha256"] == prepared["sha256"]
            and all(sealed.get(k) == v for k, v in commit.items() if k not in {"schema", "sha256"})
            and sealed["after"].get(name) == correction["after"]
            and prepared["test_files"].get(name) == prior_prepare["test_files"].get(name),
            "typed delivered correction is missing or unrelated")
    authority = _repair_owner().completed_test_authority(run, correction["execution_id"],
        prepared["authority"]["classification_id"], prepared["revision_id"],
        prepared["authority"]["failure_sha256"], require_active=False)
    require(authority == prepared["authority"], "delivered correction authority changed")
    selected = prepared["declaration"]["files"].get(name)
    require(authority["integration_commit"] == prepared["parent"]
            and selected == {"owner_execution": check_owner["execution_id"],
                             "completion_sha256": check_owner["completion_sha256"],
                             "check_sha256": check_owner["qualified_check_sha256"],
                             "before": prior_prepare["test_files"][name]},
            "delivered correction does not own the original qualified driver")
    repair = _repair_owner()
    completed = repair._read_json(repair._repair_root(run, correction["execution_id"]) / "completions"
                                  / (reference["revision_id"] + ".json"))
    require(completed.get("schema") == "agentic-sdlc/repair-completion-v1"
            and completed.get("execution_id") == correction["execution_id"]
            and completed.get("dispatch_id") == reference["revision_id"] and completed.get("result") == "succeeded"
            and completed.get("sha256") == repair._digest({k: v for k, v in completed.items() if k != "sha256"}),
            "delivered correction remediation is not complete")
    _review_value(run, prepared, sealed["review"], sealed["after"])
    require(digest(sealed["review"]) == sealed["review_sha256"]
            and revision._git(repo, "rev-list", "--parents", "-n", "1", sealed["head"]).split()
            == [sealed["head"], prepared["parent"]]
            and revision._git(repo, "rev-parse", sealed["head"] + "^{tree}") == sealed["tree"],
            "delivered correction commit changed")
    changed = set(filter(None, revision._raw_git(repo, "diff-tree", "--no-commit-id", "--no-renames",
                              "--name-only", "-r", "-z", sealed["head"]).decode().split("\0")))
    require(changed == set(prepared["test_files"]), "delivered correction changed unrelated paths")
    for path, identity in sealed["after"].items():
        require(_pin_identity(_pin_blob(repo, sealed["head"], path)[0]) == identity,
                "delivered correction after bytes changed")
        require(_pin_identity(_pin_blob(repo, prepared["parent"], path)[0]) == prepared["test_files"][path],
                "delivered correction before bytes changed")
    require(revision._git(repo, "show", "-s", "--format=%s", sealed["head"]) == sealed["message"],
            "delivered correction commit subject changed")
    revision._git(repo, "merge-base", "--is-ancestor", sealed["head"], delivered["result_sha"])
    revision._git(repo, "merge-base", "--is-ancestor", delivered["result_sha"], aggregate["head"])
    for head in (delivered["result_sha"], aggregate["head"]):
        require(_pin_identity(_pin_blob(repo, head, name)[0]) == correction["after"],
                "delivered dependency correction was overwritten")


def _pin_expected(repo, prepared):
    declaration, projected = prepared["declaration"], prepared["projection"]["tree"]
    expected, payloads, spans = {}, {}, {}
    for name in declaration["dependencies"]:
        identity, raw = _pin_blob(repo, projected, name)
        require(identity["mode"] == prepared["test_files"][name]["mode"], "projected dependency mode changed")
        expected[name], payloads[name] = _pin_identity(identity), base64.b64encode(raw).decode()
    for name, selected in declaration["incoming_drivers"].items():
        identity, raw = _pin_blob(repo, prepared["parent"], name)
        require(_pin_identity(identity) == selected["before"] and _pin_blob(repo, projected, name)[0] == identity,
                "incoming pin driver preimage changed in the projection")
        replacements = {}
        for pin in declaration["pins"]:
            if pin["incoming_driver"] == name:
                target = pin["dependency_path"]
                require(pin["key"] not in replacements and (Path(prepared["coordinator"]["project_scope"]) / pin["key"]).as_posix() == target,
                        "pin key or selected project scope changed")
                replacements[pin["key"]] = {"before": prepared["prior_prepare"]["test_files"][target]["sha256"],
                                              "after": expected[target]["sha256"]}
        result, changes = _pin_transform(raw, replacements)
        require(not _pin_direct_mismatches(repo, projected, result, prepared["coordinator"]["project_scope"]),
                "projected direct-input map has an undeclared mismatch")
        expected[name] = {"mode": identity["mode"], "sha256": engine.sha256_bytes(result)}
        payloads[name], spans[name] = base64.b64encode(result).decode(), changes
    return {"expected_files": expected, "payloads": payloads, "pin_spans": spans}


def _verify_pin_archive(run, execution, prepared, *, active):
    from workflow_task_acceptance import _repair_owner
    failed = _pin_failure(run, execution, prepared["declaration"]["failure"])
    authority = _repair_owner().completed_test_pin_authority(run, execution, prepared["authority"]["classification_id"],
        prepared["revision_id"], digest(failed), require_active=active, parent=prepared["authority"]["parent"])
    require(authority == prepared["authority"] and prepared["execution_id"] == execution
            and failed["target"]["head"] == prepared["parent"]
            and _helper_bridge(run, execution, authority, prepared["basis_sha256"],
                              prepared["declaration"]["helper_reviews"]) == prepared["helper_bridge"],
            "prepared pin failure or helper authority changed")
    prior = prepared["declaration"]["prior_seal"]
    directory = _directory(run, execution, prior["revision_id"])
    prior_prepare, prior_seal = _record(directory / "prepare.json", "prepare"), _record(directory / "sealed.json", "sealed")
    require(prior_seal["sha256"] == prior["sha256"] and prior_seal["head"] == prepared["parent"]
            and prior_prepare == prepared["prior_prepare"] and prior_seal == prepared["prior_seal"]
            and prepared["coordinator"].get(HISTORY, [])[-1:] == [prior], "prior completed TEST seal changed")
    repo = Path(prepared["coordinator"]["integration_worktree"])
    _pin_cause(run, execution, prepared["declaration"], failed, prepared["original_checks"], repo,
               prepared["coordinator"]["project_scope"],
               _repair_owner()._load_event(run, execution, authority["event_id"]))
    directory = _directory(run, execution, prepared["revision_id"])
    projection = prepared["projection"]
    _pin_projection_records(directory, projection, "projection-before")
    require(projection["intent"]["schema"] == PIN_PREFIX + "projection-intent-v1"
            and projection["result"]["schema"] == PIN_PREFIX + "projection-v1"
            and projection["intent"]["execution_id"] == execution
            and projection["intent"]["revision_id"] == prepared["revision_id"]
            and projection["intent"]["classification_id"] == prepared["authority"]["classification_id"]
            and projection["result"]["intent_sha256"] == projection["intent"]["sha256"]
            and projection["intent"]["selected_paths"] == sorted(prepared["test_files"])
            and projection["intent"]["candidate_head"] == prepared["parent"]
            and projection["intent"]["outer_head"] == prepared["aggregate"]["head"]
            and projection["intent"]["declaration_sha256"] == digest(prepared["declaration"]),
            "original pin derivation record changed")
    for name, row in prepared["declaration"]["dependencies"].items():
        _pin_dependency(run, repo, name, row, (prior_prepare, prior_seal), prepared["aggregate"], prepared["original_checks"])
    require(_pin_expected(repo, prepared) == {key: prepared[key] for key in ("expected_files", "payloads", "pin_spans")},
            "derived pin payload changed")
    require(_history_snapshot(run, execution, prepared["coordinator"]) == prepared["history"], "completed task history changed")
    from workflow_validation import load_frozen_plan
    require(load_frozen_plan(run, execution, prepared["basis_sha256"], historical=True) == prepared["validation_plan"],
            "original pin validation contract changed")


def _pin_declaration(value):
    require(set(value) == {"schema", "failure", "prior_seal", "aggregate_head", "incoming_drivers", "dependencies",
                           "pins", "causal_evidence", "helper_reviews", "reason"}, "exact pin declaration required")
    _reason(value["reason"])
    incoming, dependencies, pins = value["incoming_drivers"], value["dependencies"], value["pins"]
    require(isinstance(incoming, dict) and incoming and isinstance(dependencies, dict) and dependencies
            and not set(incoming).intersection(dependencies) and len(incoming) + len(dependencies) <= 8
            and all(isinstance(name, str) and "{" not in name and "}" not in name for name in [*incoming, *dependencies])
            and isinstance(pins, list) and 1 <= len(pins) <= 32, "bounded disjoint pin drivers required")
    for row in pins:
        require(isinstance(row, dict) and set(row) == {"incoming_driver", "encoding", "key", "dependency_path"}
                and row["encoding"] == "python-literal-frozen-inputs-v1"
                and row["incoming_driver"] in incoming and row["dependency_path"] in dependencies
                and isinstance(row["key"], str), "unsupported or unrelated pin edge")
    require(len({(row["incoming_driver"], row["key"]) for row in pins}) == len(pins)
            and {row["incoming_driver"] for row in pins} == set(incoming)
            and {row["dependency_path"] for row in pins} == set(dependencies), "pin closure is incomplete or duplicated")
    for row in incoming.values():
        require(isinstance(row, dict) and set(row) == {"check_sha256", "before"}, "exact incoming driver identity required")


def _pin_projection_records(directory, projected, label):
    intent, result = projected["intent"], projected["result"]
    require(HASH.fullmatch(str(intent.get("sha256"))) and intent.get("label") == label,
            "projection storage identity changed")
    root = directory / "projections" / intent["sha256"]
    engine._reject_symlink_components(root, "pin projection archive")
    require(_record(root / "intent.json", "projection-intent") == intent
            and _record(root / "result.json", "projection") == result
            and result["intent_sha256"] == intent["sha256"]
            and projected["tree"] == result["tree"], "projection archive changed")
    unresolved, selected = result["unresolved_paths"], intent["selected_paths"]
    require(isinstance(unresolved, list) and unresolved == sorted(set(unresolved))
            and len(unresolved) <= 64 and isinstance(selected, list) and selected == sorted(set(selected))
            and 1 <= len(selected) <= 8 and result["merge_exit_code"] in {0, 1}
            and (result["merge_exit_code"] == 1) == bool(unresolved)
            and not any(Path(a) == Path(b) or Path(a) in Path(b).parents or Path(b) in Path(a).parents
                        for a in unresolved for b in selected), "selected pin paths have a merge conflict")


def _pin_projection(run, execution, directory, label, binding, repo, selected):
    """Derive selected driver blobs; retain unrelated aggregate conflict failure."""
    from workflow_composition import derive_driver_projection
    value = {"schema": PIN_PREFIX + "projection-intent-v1", "execution_id": execution,
             "label": label, "selected_paths": sorted(selected), **binding}
    # Each authenticated binding has its own immutable journal. A prior failed
    # full-tree derivation remains in place and cannot become a passing proof.
    root = directory / "projections" / digest(value)
    engine._reject_symlink_components(root, "pin projection journal")
    require(root.exists() or len(list((directory / "projections").glob("*/intent.json"))) < 64,
            "projection intent history exceeds its bound")
    intent = _save(root / "intent.json", value)
    output = root / "result.json"
    if output.exists():
        result = _record(output, "projection")
        require(result["intent_sha256"] == intent["sha256"], "projection replay changed")
    else:
        result = _save(output, {"schema": PIN_PREFIX + "projection-v1", "intent_sha256": intent["sha256"],
            **derive_driver_projection(repo, binding["outer_head"], binding["candidate_head"])})
    projected = {"intent": intent, "result": result, "tree": result["tree"]}
    _pin_projection_records(directory, projected, label)
    require(result["tree"]
            and revision._git(repo, "cat-file", "-t", result["tree"]) == "tree", "pin projection has a merge conflict")
    return projected


def prepare_completed_test_pin_revision(run, execution, classification_id, dispatch_id, declaration_path, session):
    """Derive only a sealed dependency union and its incoming literal digest spans."""
    from workflow_composition import _checks
    from workflow_delivery import verify_completion
    from workflow_state import lock
    from workflow_task_acceptance import _repair_owner
    with lock(run.parent), engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers", execution)
        _, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        coordinator = engine._load_coordinator(run, execution)
        directory = _directory(run, execution, dispatch_id)
        declaration = _document(run, declaration_path, "declaration", prefix=PIN_PREFIX)
        _pin_declaration(declaration)
        saved = _record(directory / "prepare.json", "prepare") if (directory / "prepare.json").exists() else None
        if saved:
            require(_is_pin(saved) and saved["declaration"] == declaration
                    and saved["authority"]["classification_id"] == classification_id
                    and not (directory / "sealed.json").exists(), "pin preparation replay changed")
            if coordinator.get(MARKER) == dispatch_id:
                _verify_pending(run, execution, coordinator, saved, objective)
                return saved
            require(_coordinator_identity(coordinator) == saved["coordinator"], "unselected pin preparation advanced")
        _no_foreign_pending(coordinator)
        require(coordinator["status"] == "integrated" and coordinator.get("factory_epoch") is not None
                and coordinator.get("active_wave") is None and not coordinator.get("promoted_head")
                and not coordinator.get(MARKER) and not coordinator.get("authoring_checkpoints")
                and not coordinator.get("factory_replan_from"), "candidate is outside completed pin scope")
        engine._factory_admission(run, coordinator)
        _quiescent(run, execution)
        revision._checkout(run, execution, coordinator)
        repo, outer = Path(coordinator["integration_worktree"]), Path(coordinator["project_root"])
        require(engine.clean(repo) and engine.head(repo) == coordinator["integration_head"]
                and engine.branch(repo) == coordinator["integration_branch"], "pin candidate must be clean and exact")
        records = _completed(run, execution, coordinator)
        require(records and not _is_pin(records[-1][0]), "pin correction requires an exact prior inherited TEST seal")
        prior_prepare, prior_seal = records[-1]
        require(declaration["prior_seal"] == {"revision_id": prior_seal["revision_id"], "sha256": prior_seal["sha256"]}
                and prior_seal["head"] == coordinator["integration_head"], "selected prior TEST seal changed")
        failed = _pin_failure(run, execution, declaration["failure"])
        authority = _repair_owner().completed_test_pin_authority(run, execution, classification_id, dispatch_id, digest(failed))
        fingerprint = _basis(run, execution)
        bridge = _helper_bridge(run, execution, authority, fingerprint, declaration["helper_reviews"])
        basis = engine._verify_execution_objective_impact(run, execution, coordinator)
        validation = _original_inputs(run, execution, coordinator, fingerprint)
        _, specs = revision._specs(coordinator)
        expected_fingerprints = {**{key: "sha256:" + value for key, value in specs.items()},
                                 "plan": "sha256:" + coordinator["plan_digest"]}
        target = failed["target"]
        require(engine.canonical_digest(basis) == fingerprint
                and authority["integration_commit"] == target["head"] == coordinator["integration_head"]
                and target["basis_sha256"] == authority["fingerprints"]["basis"][7:]
                and target["tree"] == revision._git(repo, "rev-parse", "HEAD^{tree}")
                and all(authority["fingerprints"].get(k) == v for k, v in expected_fingerprints.items())
                and validation == prior_prepare["validation_plan"], "failed final candidate or unchanged checks drifted")
        event = _repair_owner()._load_event(run, execution, authority["event_id"])
        aggregate = {"head": declaration["aggregate_head"], "epoch": coordinator["factory_epoch"], "incorporated": {}}
        _pin_outer(coordinator, aggregate)
        for path in sorted((run / "delivery").glob("*/completion.json")):
            completed = verify_completion(run, read(path))
            require(completed["execution_id"] != execution, "candidate is already delivered")
            revision._git(outer, "merge-base", "--is-ancestor", completed["result_sha"], aggregate["head"])
            aggregate["incorporated"][completed["execution_id"]] = digest(completed)
        checks = _checks(run, [*sorted(aggregate["incorporated"]), execution], historical_executions=aggregate["incorporated"])
        # A failed final cannot use require_original_checks, which demands PASS.
        for row in prior_prepare["original_checks"]:
            candidates = [current for current in checks if current["execution_id"] == row["execution_id"]
                          and current["check"] == row["check"]]
            require(len(candidates) == 1 and (row["execution_id"] == execution or candidates[0] == row),
                    "original qualified check changed")
        names = [*declaration["dependencies"], *declaration["incoming_drivers"]]
        before = revision._test_files(run, execution, coordinator, names)
        _pin_index(repo, before)
        for name, selection in declaration["incoming_drivers"].items():
            rows = [row for row in checks if row["execution_id"] == execution and digest(row) == selection["check_sha256"]]
            require(len(rows) == 1 and name in rows[0]["check"]["argv"] and selection["before"] == before[name]
                    and rows[0]["basis_sha256"] == fingerprint and rows[0]["plan_sha256"] == coordinator["plan_digest"],
                    "incoming pin driver is not the exact frozen check")
        _pin_cause(run, execution, declaration, failed, checks, repo, coordinator["project_scope"], event)
        for name, selection in declaration["dependencies"].items():
            _pin_dependency(run, repo, name, selection, records[-1], aggregate, checks)
            require(before[name] == selection["candidate_before"], "dependency preimage changed")
        binding = {"revision_id": dispatch_id, "classification_id": classification_id, "declaration_sha256": digest(declaration),
                   "outer_head": aggregate["head"], "candidate_head": coordinator["integration_head"], "basis_sha256": fingerprint}
        projection = _pin_projection(run, execution, directory, "projection-before", binding, outer, names)
        value = {"schema": PIN_PREFIX + "prepare-v1", "execution_id": execution, "revision_id": dispatch_id,
            "authority": authority, "original_checks": checks, "parent": coordinator["integration_head"],
            "basis_sha256": fingerprint, "objective_sha256": objective["revisions"][-1]["sha256"],
            "coordinator": _coordinator_identity(coordinator), "specs": specs, "validation_plan": validation,
            "history": _history_snapshot(run, execution, coordinator), "test_files": before,
            "declaration": declaration, "helper_bridge": bridge, "failure": failed,
            "prior_prepare": prior_prepare, "prior_seal": prior_seal, "aggregate": aggregate, "projection": projection}
        value.update(_pin_expected(repo, value))
        require(all(value["expected_files"][name] != before[name] for name in names), "pin selection contains unchanged files")
        _pin_outer(coordinator, aggregate)
        require(engine.clean(repo) and engine.head(repo) == value["parent"], "candidate changed during derivation")
        if saved:
            require(saved == {**value, "sha256": digest(value)}, "unselected pin inputs changed")
        prepared = _save(directory / "prepare.json", value)
        coordinator.update(status="test_revision_pending", **{MARKER: dispatch_id})
        engine._save_coordinator(run, execution, coordinator)
        return prepared


def _verify_pin_projection(repo, prepared, projected, head):
    intent, result = projected["intent"], projected["result"]
    require(intent["candidate_head"] == head and intent["outer_head"] == prepared["aggregate"]["head"]
            and intent["prepare_sha256"] == prepared["sha256"]
            and result["intent_sha256"] == intent["sha256"]
            and projected["tree"] == result["tree"]
            and intent["selected_paths"] == sorted(prepared["test_files"])
            and result["unresolved_paths"] == prepared["projection"]["result"]["unresolved_paths"],
            "sealed projection binding changed")
    for value, kind in ((intent, "projection-intent"), (result, "projection")):
        require(value["schema"] == PIN_PREFIX + kind + "-v1"
                and value["sha256"] == digest({k: v for k, v in value.items() if k != "sha256"}),
                "sealed projection identity changed")
    changed = set(filter(None, revision._raw_git(repo, "diff-tree", "--no-commit-id", "--no-renames", "--name-only",
                        "-r", "-z", prepared["projection"]["tree"], projected["tree"]).decode().split("\0")))
    # Unresolved marker labels can change with the new candidate SHA. They are
    # excluded from this driver-only proof and still block ordinary composition.
    require(changed - set(result["unresolved_paths"]) == set(prepared["declaration"]["incoming_drivers"]),
            "projection changed beyond exact pin spans")
    for name, expected in prepared["expected_files"].items():
        require(_pin_identity(_pin_blob(repo, projected["tree"], name)[0]) == expected,
                "projection lost an authorized correction or pin")


def _pin_post_projection(run, prepared, head):
    coordinator, execution = prepared["coordinator"], prepared["execution_id"]
    _pin_outer(coordinator, prepared["aggregate"])
    directory = _directory(run, execution, prepared["revision_id"])
    projected = _pin_projection(run, execution, directory, "projection-after",
        {"revision_id": prepared["revision_id"], "prepare_sha256": prepared["sha256"],
         "outer_head": prepared["aggregate"]["head"], "candidate_head": head},
        Path(coordinator["project_root"]), prepared["test_files"])
    _verify_pin_projection(Path(coordinator["integration_worktree"]), prepared, projected, head)
    return projected


def require_pin_projection(run, execution, coordinator, outer_head, tree):
    """Ordinary source advance does not create repair authority or consume a count."""
    for prepared, sealed in _completed(run, execution, coordinator):
        if not _is_pin(prepared):
            continue
        if outer_head == prepared["aggregate"]["head"]:
            differences = set(filter(None, revision._raw_git(Path(coordinator["project_root"]),
                "diff-tree", "--no-commit-id", "--no-renames", "--name-only", "-r", "-z",
                sealed["projection_after"]["tree"], tree).decode().split("\0")))
            require(differences <= set(sealed["projection_after"]["result"]["unresolved_paths"]),
                    "same aggregate pin projection changed")
        repo = Path(coordinator["project_root"])
        for name in prepared["declaration"]["dependencies"]:
            require(_pin_blob(repo, tree, name)[0] == _pin_blob(repo, sealed["projection_after"]["tree"], name)[0],
                    "dependency closure advanced; candidate changes need separate typed authority")
        for name in prepared["declaration"]["incoming_drivers"]:
            identity, raw = _pin_blob(repo, tree, name)
            expected = base64.b64decode(prepared["payloads"][name], validate=True)
            require(identity["mode"] == prepared["expected_files"][name]["mode"]
                    and _pin_literals(raw)[0] == _pin_literals(expected)[0],
                    "incoming literal pin closure advanced; separate typed authority required")


def completed_test_pin_completion_selected(run, execution, dispatch, classification):
    """Select only from authenticated existing owner records; grant no authority."""
    directory = _directory(run, execution, dispatch)
    engine._reject_symlink_components(directory, "completed pin owner selection")
    def present(path):
        return path.exists() or path.is_symlink()
    coordinator_path = engine.coordinator_path(run, execution)
    coordinator = read(coordinator_path) if present(coordinator_path) else {}
    history = coordinator.get(HISTORY, [])
    require(isinstance(history, list) and len(history) <= 32
            and all(isinstance(row, dict) and set(row) == {"revision_id", "sha256"}
                    and all(isinstance(value, str) and HASH.fullmatch(value) for value in row.values()) for row in history),
            "completed owner selection history is malformed")
    selected = [row for row in history if row["revision_id"] == dispatch]
    require(len(selected) <= 1, "completed owner selection is duplicated")
    pending = coordinator.get(MARKER) == dispatch
    prepared = _record(directory / "prepare.json", "prepare") if present(directory / "prepare.json") else None
    projected = (_record(directory / "projection-before-intent.json", "projection-intent")
                 if present(directory / "projection-before-intent.json") else None)
    projection_paths = list((directory / "projections").glob("*/intent.json"))
    require(len(projection_paths) <= 64, "projection intent history exceeds its bound")
    projections = [projected] if projected is not None else []
    for path in projection_paths:
        value = _record(path, "projection-intent")
        require(path.parent.name == value["sha256"] and value.get("label") in {"projection-before", "projection-after"}
                and value["execution_id"] == execution and value["revision_id"] == dispatch,
                "projection intent storage changed")
        if value.get("label") == "projection-before":
            projections.append(value)
    sealed = _record(directory / "sealed.json", "sealed") if present(directory / "sealed.json") else None
    if prepared is not None:
        require(prepared["execution_id"] == execution and prepared["revision_id"] == dispatch
                and prepared["authority"]["classification_id"] == classification,
                "completed owner preparation belongs to another dispatch")
    for projected in projections:
        require(projected["schema"] == PIN_PREFIX + "projection-intent-v1"
                and projected["execution_id"] == execution and projected["revision_id"] == dispatch
                and projected["classification_id"] == classification,
                "pin projection owner belongs to another dispatch")
        require(prepared is None or _is_pin(prepared), "pin projection conflicts with another revision owner")
    if sealed is not None:
        require(prepared is not None and sealed["execution_id"] == execution and sealed["revision_id"] == dispatch
                and sealed["prepare_sha256"] == prepared["sha256"]
                and sealed["schema"] == (PIN_PREFIX if _is_pin(prepared) else PREFIX) + "sealed-v1",
                "completed owner seal has no exact preparation")
    require(not (pending or selected) or prepared is not None, "selected completed owner preparation is missing")
    require(not selected or sealed is not None and selected[0]["sha256"] == sealed["sha256"],
            "selected completed owner seal is missing or changed")
    return bool(projections) or prepared is not None and _is_pin(prepared)


def verify_completed_test_pin_completion(run, execution, dispatch, reference, *, admitted=None, historical=False):
    """Derive the exact local proof before success; no aggregate PASS is conveyed."""
    from workflow_task_acceptance import _repair_owner
    from workflow_validation import _historical_receipt, digest as validation_digest, verify
    coordinator = engine._load_coordinator(run, execution)
    records = _completed(run, execution, coordinator)
    selected = [(prepared, sealed) for prepared, sealed in records if prepared["revision_id"] == dispatch]
    require(len(selected) == 1 and _is_pin(selected[0][0]), "completed pin seal is missing or unselected")
    prepared, sealed = selected[0]
    authority = _repair_owner().completed_test_pin_authority(run, execution, prepared["authority"]["classification_id"],
        dispatch, prepared["authority"]["failure_sha256"], require_active=not historical, parent=prepared["authority"]["parent"])
    require(authority == prepared["authority"], "pin completion authority changed")
    require(isinstance(reference, str), "exact final receipt reference required")
    path = Path(reference)
    root = engine.execution_dir(run, execution) / "validation/receipts"
    require(not path.is_absolute() and path.as_posix() == reference and ".." not in path.parts
            and run / path == root / path.name and HASH.fullmatch(path.stem), "pin qualification must name its final receipt")
    receipt = read(run / path)
    target = receipt.get("target", {})
    require(target.get("run_id") == run.name and target.get("execution_id") == execution
            and target.get("wave_id") is None and target.get("task_id") is None
            and target.get("head") == sealed["head"] and target.get("tree") == sealed["tree"]
            and validation_digest(receipt) == path.stem, "pin qualification is not the exact sealed final target")
    _historical_receipt(run, execution, path.stem, target)
    from workflow_validation import load_frozen_plan
    basis = read(run / "bases" / execution / (target["basis_sha256"] + ".json"))
    require(engine.canonical_digest(basis) == target["basis_sha256"]
            and basis["plan_digest"] != prepared["coordinator"]["plan_digest"]
            and load_frozen_plan(run, execution, target["basis_sha256"], historical=True) == prepared["validation_plan"],
            "pin final plan or original contract changed")
    if not historical:
        require(records[-1] == selected[0], "pin completion cannot adopt a later revision")
        require_final_validation(run, execution, coordinator)
        actual_path, actual = verify(run, execution, None)
        require(actual == receipt and Path(actual_path) == run / path
                and _basis(run, execution) == target["basis_sha256"]
                and coordinator["plan_digest"] == basis["plan_digest"], "pin final PASS is stale")
        _quiescent(run, execution)
    value = {"schema": "workflow/completed-test-pin-qualification-v1", "execution_id": execution,
        "dispatch_id": dispatch, "prepare_sha256": prepared["sha256"], "sealed_sha256": sealed["sha256"],
        "final_receipt": {"path": reference, "sha256": digest(receipt)}, "head": target["head"], "tree": target["tree"],
        "basis_sha256": target["basis_sha256"], "plan_sha256": basis["plan_digest"],
        "original_checks_sha256": digest(prepared["original_checks"]), "projection_sha256": digest(sealed["projection_after"]),
        "parent": authority["parent"], "remaining_obligations": "full-current-aggregate-validation-and-normal-delivery"}
    require(admitted is None or admitted == value, "immutable pin qualification changed")
    require(not historical or admitted is not None, "completion replay cannot acquire a late pin proof")
    return value
