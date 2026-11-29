"""Counted baseline correction for an entirely stopped, uncommitted task cohort.

This owner advances a reviewed baseline without retiring tasks or importing
their candidate edits. It never authorizes recovery or changes repair budgets.
"""
from pathlib import Path
import hashlib
import re
import stat

import workflow_execution as engine
import workflow_helper_cohort as cohort
import workflow_support_revision as support
import workflow_validation_revision as mechanical
from workflow_state import WorkflowError, digest, read, stable, write

PENDING = "baseline_revision_pending"
POINTER = "workflow/current-assignment-v2"
MEMBER = "workflow/baseline-member-v1"
PREPARE = "workflow/stopped-baseline-prepare-v1"
MAX_BYTES = 4 * 1024 * 1024
MAX_CANDIDATE = 64 * 1024 * 1024
HASH = re.compile(r"[0-9a-f]{64}\Z")


def require(condition, message):
    if not condition:
        raise WorkflowError("BASELINE_REVISION_INVALID", message)


def _root(run):
    return Path(run) / "baseline-revisions"


def _transaction(run, identity):
    require(isinstance(identity, str) and HASH.fullmatch(identity), "baseline revision identity is invalid")
    return _root(run) / identity


def _members(run, execution):
    engine._require_id(execution, engine.EXECUTION_ID_RE, "execution ID")
    return engine.execution_dir(run, execution) / "baseline-revisions"


def current_path(run, execution, identity):
    _transaction(run, identity)
    return _members(run, execution) / identity / "assignment.json"


def _record(path):
    mechanical._hash_file(path, maximum=MAX_BYTES)
    value = read(path)
    require(isinstance(value, dict), "baseline owner record is invalid")
    return value


def _put(path, value):
    require(len(stable(value)) <= MAX_BYTES, "baseline owner record exceeds its bound")
    if path.exists() or path.is_symlink():
        require(_record(path) == value, "immutable baseline evidence changed")
    else:
        write(path, value, exclusive=True)


def _signed(value):
    return {**value, "sha256": digest(value)}


def _prepare(run, identity):
    value = _record(_transaction(run, identity) / "prepare.json")
    require(value.get("schema") == PREPARE and value.get("revision_id") == identity
            and value.get("run_dir") == str(run)
            and value.get("sha256") == digest({k: v for k, v in value.items() if k != "sha256"}),
            "baseline preparation identity changed")
    return value


def _marker(prepared, publication):
    return {"schema": "workflow/stopped-baseline-published-v1", "revision_id": prepared["revision_id"],
            "prepare_sha256": prepared["sha256"], "publication_sha256": publication["sha256"]}


def require_ready(run):
    """A partial baseline transaction grants no ordinary workflow authority."""
    root = _root(run)
    if not root.exists() and not root.is_symlink():
        return
    entries = sorted(root.glob("*/prepare.json"))
    require(len(entries) <= 64, "baseline transaction history exceeds its bound")
    for path in entries:
        prepared = _prepare(run, path.parent.name)
        publication_path = path.parent / "publication.json"
        require(publication_path.exists() and (path.parent / "published.json").exists(),
                "complete the exact pending baseline transaction")
        publication = _record(publication_path)
        require(publication.get("sha256") == digest({k: v for k, v in publication.items() if k != "sha256"})
                and publication.get("prepare_sha256") == prepared["sha256"]
                and _record(path.parent / "published.json") == _marker(prepared, publication),
                "baseline publication is incomplete or changed")
    pointer = root / "current.json"
    require(not entries or pointer.exists(), "baseline selection is missing")
    if pointer.exists():
        value = _record(pointer)
        require(set(value) == {"schema", "revision_id", "execution_id", "prepare_sha256"}
                and value["schema"] == "workflow/stopped-baseline-pointer-v1", "baseline selection is invalid")
        prepared = _prepare(run, value["revision_id"])
        require(value["execution_id"] == prepared["execution_id"]
                and value["prepare_sha256"] == prepared["sha256"], "baseline selection changed")


def _git_bytes(path, *arguments):
    from workflow_revision_retirement import _git_bytes as bounded_git
    return bounded_git(path, *arguments, limit=MAX_CANDIDATE)


def _git(path, *arguments):
    return engine.git(path, list(arguments), "apply exact reviewed baseline revision")


def _projection(assignment, baseline, expected_head):
    """A clean index is mandatory; retain exact unstaged and untracked content."""
    worker = Path(assignment["worktree"])
    require(engine.head(worker) == expected_head and engine.branch(worker) == assignment["branch"]
            and str(engine.git_common_dir(worker)) == assignment["git_common_dir"],
            "baseline candidate Git identity changed")
    require(not _git_bytes(worker, "diff", "--cached", "--name-only", "-z"),
            "baseline fast-forward requires a clean candidate index")
    flags = _git_bytes(worker, "ls-files", "-v", "-z").split(b"\0")
    require(not any(row and (row[:1].islower() or row[:1] == b"S") for row in flags),
            "baseline candidate cannot hide tracked changes")
    changed = set(engine._working_paths(worker))
    require(not changed.intersection(baseline), "baseline correction overlaps candidate edits")
    engine._verify_worker_paths(worker, sorted(changed),
                                tuple(engine.WriteClaim(**row) for row in assignment["write_claims"]),
                                assignment["project_scope"], Path(assignment["run_dir"]))
    index = []
    for entry in _git_bytes(worker, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t", 1)
        require(header.split()[2] == b"0", "baseline candidate contains unresolved index entries")
        if name.decode("utf-8") not in baseline:
            index.append(entry)
    files, total = {}, 0
    require(len(changed) <= 10000, "baseline candidate inventory exceeds its bound")
    for name in sorted(changed):
        path = worker / name
        if not path.exists() and not path.is_symlink():
            files[name] = {"deleted": True}
            continue
        raw = mechanical._file(path, maximum=MAX_CANDIDATE, capture=True)
        total += len(raw)
        require(total <= MAX_CANDIDATE, "baseline candidate bytes exceed their bound")
        mode = path.lstat().st_mode
        require(stat.S_ISREG(mode), "baseline candidate path is not a regular file")
        files[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
                       "mode": stat.S_IMODE(mode)}
    return {"index_without_baseline_sha256": hashlib.sha256(b"\0".join(index)).hexdigest(),
            "unstaged_sha256": hashlib.sha256(_git_bytes(worker, "diff", "--no-ext-diff", "--no-textconv",
                                                         "--no-renames", "--binary")).hexdigest(),
            "untracked_sha256": hashlib.sha256(_git_bytes(worker, "ls-files", "--others",
                                                          "--exclude-standard", "-z")).hexdigest(),
            "files": files}


def _repair_chain(run, execution):
    """Freeze every current and suspended validation obligation, not ENV alone."""
    rc = support._repair_owner()
    control = rc._load_control(run, execution)
    frames = [rc._load_suspension(run, execution, identity) for identity in control["suspended_repairs"]]
    contexts = [frame["context"] for frame in frames] + [control]
    entries = []
    for context in contexts:
        classification, dispatch = rc._pending_repair(run, execution, context)
        event = rc._load_event(run, execution, dispatch["event_id"])
        require(classification["classification"] == "VALIDATION_DEFECT"
                and classification.get("corrective_mode") is None
                and event["execution_lifecycle"] == "active_task",
                "baseline revision requires explicit validation obligations in every pending frame")
        records = {str(rc._event_path(run, execution, event["event_id"]).relative_to(run)): digest(event),
                   str(rc._classification_path(run, execution, classification["classification_id"]).relative_to(run)): digest(classification)}
        dispatch_path = rc._repair_root(run, execution) / "dispatches" / (dispatch["dispatch_id"] + ".json")
        records[str(dispatch_path.relative_to(run))] = digest(read(dispatch_path))
        if classification.get("diagnosis_id"):
            path = rc._diagnosis_path(run, execution, classification["diagnosis_id"])
            records[str(path.relative_to(run))] = digest(read(path))
        entries.append({"event": event, "classification_id": classification["classification_id"],
                        "dispatch_id": dispatch["dispatch_id"], "records": records})
    return {"control": control, "suspensions": dict(zip(control["suspended_repairs"], frames)), "entries": entries}


def _historical_chain(run, chain):
    for entry in chain["entries"]:
        require(all(digest(read(run / name)) == sha for name, sha in entry["records"].items()),
                "baseline frozen repair lineage changed")
    execution = chain["control"]["execution_id"]
    for identity, frame in chain["suspensions"].items():
        require(read(run / "repairs" / execution / "suspended" / (identity + ".json")) == frame,
                "baseline suspended repair record changed")


def _global_stopped(run):
    from workflow_task_claims import inventory
    from workflow_validation import require_quiescent
    _tasks, active, reserved, waves = inventory(run)
    require(1 <= len(active) <= 64 and reserved <= active, "baseline correction requires exact stopped allocations")
    require_quiescent(run)
    values = []
    for key in sorted(active):
        assignment = read(engine.assignment_path(run, *key))
        state = read(engine.task_path(run, *key))
        context = cohort.pending_context(run, assignment, state)
        require(state["status"] == support.PENDING, "all global allocations must already be stopped cohort members")
        values.append({"key": list(key), "assignment": assignment, "state": state,
                       "pointer": read(support._pointer(run, *key)), "context": context})
    return values, waves


def _member_id(prepared, task):
    return digest({"baseline_revision_id": prepared["revision_id"], "prepare_sha256": prepared["sha256"],
                   "execution_id": prepared["execution_id"], "wave_id": prepared["wave_id"], "task_id": task})


def _selection(prepared):
    return {"schema": "workflow/stopped-baseline-pointer-v1", "revision_id": prepared["revision_id"],
            "execution_id": prepared["execution_id"], "prepare_sha256": prepared["sha256"]}


def _no_peer_coverage(run, execution, members):
    for row in members:
        path = run / "repairs" / execution / "helper-peer-coverage" / (
            row["context"]["blocked"]["receipt_sha256"] + ".json")
        require(not path.exists() and not path.is_symlink(),
                "baseline target already has helper peer coverage; no coverage transport is authorized")


def prepare(run, execution, classification_id, dispatch_id, formatter_path, session):
    """Freeze exact stopped ownership before allowing selected baseline authoring."""
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_publication import _basis
    run = Path(run).absolute()
    directory = _transaction(run, dispatch_id)
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers")
        owner, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        if (directory / "prepare.json").exists():
            prepared = _prepare(run, dispatch_id)
            require(prepared["execution_id"] == execution and prepared["classification_id"] == classification_id
                    and prepared["formatter_path"] == str(Path(formatter_path).absolute()),
                    "baseline replay selected another request")
            _recheck(run, prepared, owner, objective)
            write(_root(run) / "current.json", _selection(prepared))
            return prepared
        check_dispatch(run)
        require_ready(run)
        coordinator = engine._load_coordinator(run, execution)
        integration = Path(coordinator["integration_worktree"])
        require(coordinator["status"] == "waves_running" and coordinator.get("active_wave")
                and engine.head(integration) == coordinator["integration_head"] and engine.clean(integration),
                "baseline preparation requires the clean recorded integration tip")
        authority = support._repair_owner().prepared_validation_authority(run, execution, classification_id, dispatch_id)
        require(authority["integration_commit"] == coordinator["integration_head"], "baseline authority names another HEAD")
        global_members, waves = _global_stopped(run)
        wave_id = coordinator["active_wave"]
        wave, _ = waves[(execution, wave_id)]
        members = [row for row in global_members if row["key"][0] == execution]
        require(members and {row["key"][1] for row in members} == {wave_id}
                and {row["key"][2] for row in members} == set(wave["task_ids"])
                and not wave["admitted_task_ids"] and not wave["integrated_task_ids"]
                and wave["base_head"] == coordinator["integration_head"] and wave.get("integration_head") is None,
                "baseline correction excludes admitted, committed or partial waves")
        formatter = mechanical.declaration(run, execution, coordinator, formatter_path)
        _no_peer_coverage(run, execution, members)
        basis_sha = _basis(run, execution)
        basis = read(run / "bases" / execution / (basis_sha + ".json"))
        require(engine.canonical_digest(basis) == basis_sha, "baseline execution basis changed")
        for row in members:
            assignment, context = row["assignment"], row["context"]
            require(assignment["base_head"] == coordinator["integration_head"]
                    and assignment["basis_sha256"] == basis_sha
                    and row["state"].get("commit") is None and row["state"]["finish_intent"] is None,
                    "baseline member is not an uncommitted stopped candidate")
            row["assignment_path"] = str(engine.assignment_path(run, *row["key"]))
            row["candidate"] = _projection(assignment, formatter["files"], assignment["base_head"])
            handoff = engine._read_incoming_handoff(Path(assignment["incoming_handoff_path"]))
            require(handoff["handoff_digest"] == assignment["incoming_handoff_digest"], "baseline incoming handoff changed")
            row["handoff"] = handoff
            require(context["blocked"]["worker_result"]["status"] == "blocked", "baseline member is not blocked")
        anchors = [row for row in members if row["context"]["blocked"]["receipt_sha256"]
                   == authority["worker_result_receipt_sha256"]]
        require(len(anchors) == 1, "baseline dispatch does not identify an exact member")
        chain = _repair_chain(run, execution)
        require(all(entry["event"]["integration_commit"] == coordinator["integration_head"]
                    and entry["event"]["evidence_digests"].get("worker_result") in {
                        "sha256:" + row["context"]["blocked"]["receipt_sha256"] for row in members}
                    for entry in chain["entries"]), "baseline repair lineage does not belong to stopped members")
        journal = engine.journal_path(run, execution, "coordinator")
        raw = mechanical._file(journal, maximum=MAX_BYTES, capture=True) if journal.exists() else b""
        prepared = _signed({"schema": PREPARE, "revision_id": dispatch_id, "run_dir": str(run),
            "execution_id": execution, "wave_id": wave_id, "classification_id": classification_id,
            "authority": authority, "coordinator": coordinator, "wave": wave,
            "owner_sha256": digest(owner), "objective_sha256": digest(objective),
            "coordinator_session_hash": owner["coordinator_session_sha256"],
            "basis_sha256": basis_sha, "basis": basis, "parent": coordinator["integration_head"],
            "formatter_path": str(Path(formatter_path).absolute()), "formatter": formatter,
            "validation_files": {name: row["before"] for name, row in formatter["files"].items()},
            "members": members, "global_members": global_members, "repair_chain": chain,
            "inventory": cohort._inventory_snapshot(run),
            "previous_selection": _record(_root(run) / "current.json") if (_root(run) / "current.json").exists() else None,
            "journal_prefix": {"path": str(journal), "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}})
        _put(directory / "prepare.json", prepared)
        write(_root(run) / "current.json", _selection(prepared))
        return prepared


def _recheck(run, prepared, owner, objective):
    require(digest(owner) == prepared["owner_sha256"] and digest(objective) == prepared["objective_sha256"],
            "baseline coordinator or objective authority changed")
    require(_repair_chain(run, prepared["execution_id"]) == prepared["repair_chain"],
            "baseline current or suspended repair authority changed")
    pointer = _root(run) / "current.json"
    selection = _record(pointer) if pointer.exists() else None
    require(selection in (prepared["previous_selection"], _selection(prepared)),
            "baseline transaction selection changed")
    _no_peer_coverage(run, prepared["execution_id"], prepared["members"])
    mechanical.verify_inputs(run, prepared["coordinator"], prepared["formatter"])
    require(read(Path(prepared["formatter_path"])) == prepared["formatter"], "baseline formatter selection changed")
    import workflow_impact as impact
    from workflow_publication import _basis
    basis = prepared["basis"]
    execution = prepared["execution_id"]
    require(_basis(run, execution) == prepared["basis_sha256"]
            and read(run / "bases" / execution / (prepared["basis_sha256"] + ".json")) == basis,
            "baseline selected execution basis changed")
    coordinator = read(engine.coordinator_path(run, execution))
    integration = Path(prepared["coordinator"]["integration_worktree"])
    head = engine.head(integration)
    if head != prepared["parent"]:
        commit = _record(_transaction(run, prepared["revision_id"]) / "commit.json")
        _verify_commit(prepared, commit, integration, head)
    project = Path(prepared["coordinator"]["selected_project_root"])
    specs, specs_sha = impact.verify_current(run, project, execution_id=execution)
    current_basis = impact._execution_basis(run, execution, prepared["coordinator"]["plan_digest"], project,
        specs, specs_sha, input_digest=basis["input_dependencies_sha256"],
        strict_head=head == coordinator["integration_head"])
    require(current_basis == basis, "baseline current helper, plan, acceptance or factory closure changed")
    journal = prepared["journal_prefix"]
    raw = mechanical._file(Path(journal["path"]), maximum=MAX_BYTES, capture=True) if Path(journal["path"]).exists() else b""
    require(len(raw) >= journal["size"] and hashlib.sha256(raw[:journal["size"]]).hexdigest() == journal["sha256"],
            "original TDD/coordinator journal changed")
    from workflow_validation import require_quiescent
    require_quiescent(run)
    publication_path = _transaction(run, prepared["revision_id"]) / "publication.json"
    publication = _record(publication_path) if publication_path.exists() else None
    if publication is not None:
        commit = _record(publication_path.parent / "commit.json")
        require(publication == _publication(run, prepared, commit, publication["head"]),
                "baseline partial publication changed")
    inventory = cohort._inventory_snapshot(run)
    expected = dict(prepared["inventory"])
    if publication:
        for path, value in ((engine.coordinator_path(run, prepared["execution_id"]), publication["coordinator"]),
                            (engine.wave_path(run, prepared["execution_id"], prepared["wave_id"]), publication["wave"])):
            name = str(path.relative_to(run))
            require(inventory.get(name) in (expected[name], digest(value)), "baseline allocation projection changed")
            expected[name] = inventory[name]
    require(inventory == expected, "baseline global allocation or native ownership changed")
    for before in prepared["members"]:
        key = before["key"]
        after = next((row for row in publication["members"] if row["key"] == key), None) if publication else None
        require(read(engine.task_path(run, *key)) in ([before["state"], after["state"]] if after else [before["state"]])
                and read(support._pointer(run, *key)) in ([before["pointer"], after["pointer"]] if after else [before["pointer"]]),
                "baseline candidate task or pointer changed before effects")
        head = engine.head(Path(before["assignment"]["worktree"]))
        require(head in ({prepared["parent"], publication["head"]} if publication else {prepared["parent"]}),
                "baseline candidate HEAD changed before effects")
        require(_projection(before["assignment"], prepared["validation_files"], head) == before["candidate"],
                "baseline candidate changed before effects")
    require(read(engine.coordinator_path(run, prepared["execution_id"])) in (
                [prepared["coordinator"], publication["coordinator"]] if publication else [prepared["coordinator"]])
            and read(engine.wave_path(run, prepared["execution_id"], prepared["wave_id"])) in (
                [prepared["wave"], publication["wave"]] if publication else [prepared["wave"]]),
            "baseline coordinator or wave changed before effects")
    for row in prepared["global_members"]:
        key = row["key"]
        if key[0] == prepared["execution_id"]:
            continue
        require(read(engine.task_path(run, *key)) == row["state"]
                and read(support._pointer(run, *key)) == row["pointer"], "independent stopped allocation changed")
        cohort.pending_context(run, row["assignment"], row["state"])


def _publication(run, prepared, commit, head):
    """Derive immutable successors without changing task definitions or policy."""
    members = []
    for row in prepared["members"]:
        selected, context = row["assignment"], row["context"]
        identity = _member_id(prepared, row["key"][2])
        root = _members(run, prepared["execution_id"]) / identity
        handoff = {**row["handoff"], "assignment_base_head": head}
        handoff["handoff_digest"] = engine.sha256_json({k: v for k, v in handoff.items() if k != "handoff_digest"})
        new = {**selected, "base_head": head, "incoming_handoff_path": str(root / "handoff.json"),
               "incoming_handoff_digest": handoff["handoff_digest"]}
        new["assignment_digest"] = engine.sha256_json({k: v for k, v in new.items() if k != "assignment_digest"})
        old = context["old_assignment"]
        receipt = {"schema": MEMBER, "kind": "stopped-baseline", "revision_id": identity,
            "baseline_revision_id": prepared["revision_id"], "prepare_sha256": prepared["sha256"],
            "run_dir": str(run), "execution_id": prepared["execution_id"], "wave_id": prepared["wave_id"],
            "task_id": row["key"][2], "old_assignment_path": context["receipt"]["old_assignment_path"],
            "old_assignment_sha256": digest(old), "previous_assignment_path": row["assignment_path"],
            "previous_assignment_sha256": digest(selected), "new_assignment_sha256": digest(new),
            "old_basis_sha256": old["basis_sha256"], "previous_basis_sha256": selected["basis_sha256"],
            "new_basis_sha256": new["basis_sha256"], "old_head": prepared["parent"], "new_head": head,
            "prior_state": context["prior_state"], "selected_prior_state": row["state"],
            "termination_path": context["blocked"]["termination_path"],
            "termination_sha256": digest(context["termination"]),
            "blocked_receipt_sha256": context["blocked"]["receipt_sha256"],
            "candidate": row["candidate"], "cohort_context": context,
            "coordinator_session_hash": prepared["coordinator_session_hash"]}
        receipt["receipt_sha256"] = digest(receipt)
        members.append({"key": row["key"], "assignment": new, "handoff": handoff, "receipt": receipt,
                        "state": {**row["state"], "status": PENDING},
                        "pointer": {"schema": POINTER, "owner": "baseline", "revision_id": identity,
                                    "receipt_sha256": receipt["receipt_sha256"]}})
    return _signed({"schema": "workflow/stopped-baseline-publication-v1", "prepare_sha256": prepared["sha256"],
                    "commit_sha256": commit["sha256"], "head": head, "members": members,
                    "verified_commit": {"head": head, "parent": prepared["parent"], "tree": commit["tree"],
                                        "message": commit["message"], "files": commit["after"]},
                    "coordinator": {**prepared["coordinator"], "integration_head": head},
                    "wave": {**prepared["wave"], "base_head": head}})


def _verify_commit(prepared, commit, integration, head):
    """Effect-owner verification; historical readers consume its publication."""
    expected = {name: {"mode": row["before"]["mode"], "sha256": row["formatted_sha256"]}
                for name, row in prepared["formatter"]["files"].items()}
    require(set(commit) == {"schema", "prepare_sha256", "revision_id", "parent", "message", "review_path",
                            "review_sha256", "after", "tree", "sha256"}
            and commit["schema"] == "workflow/stopped-baseline-commit-v1"
            and commit["prepare_sha256"] == prepared["sha256"] and commit["revision_id"] == prepared["revision_id"]
            and commit["parent"] == prepared["parent"] and commit["after"] == expected
            and commit["sha256"] == digest({k: v for k, v in commit.items() if k != "sha256"})
            and _git(integration, "rev-list", "--parents", "-n", "1", head).split() == [head, prepared["parent"]]
            and _git(integration, "rev-parse", head + "^{tree}") == commit["tree"]
            and _git(integration, "show", "-s", "--format=%s", head) == commit["message"]
            and engine.clean(integration), "baseline commit is not the exact journaled clean direct child")
    require(set(filter(None, _git_bytes(integration, "diff-tree", "--no-commit-id", "--name-only", "-r", "-z", head)
                       .decode().split("\0"))) == set(prepared["validation_files"]),
            "baseline commit changed unrelated source")
    for name, value in expected.items():
        require(hashlib.sha256(_git_bytes(integration, "show", head + ":" + name)).hexdigest() == value["sha256"],
                "baseline committed bytes differ from the review")


def seal(run, execution, revision_id, review_path, message, session):
    """Commit reviewed baseline bytes, fast-forward clean indexes, publish last."""
    from workflow_objectives import authorize_coordinator
    from workflow_revision import _changed_paths
    run = Path(run).absolute()
    directory = _transaction(run, revision_id)
    with engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "helpers")
        owner, objective = authorize_coordinator(run, session, owner="agentic-sdlc")
        prepared = _prepare(run, revision_id)
        require(prepared["execution_id"] == execution, "baseline seal names another execution")
        require(isinstance(message, str) and message.strip() and "\n" not in message and "\r" not in message,
                "baseline commit requires one subject")
        engine._reject_sensitive_evidence(message)
        if (directory / "published.json").exists():
            publication = _record(directory / "publication.json")
            commit = _record(directory / "commit.json")
            require(commit["message"] == message and commit["review_path"] == str(Path(review_path).absolute()),
                    "baseline historical replay selected another seal request")
            require(_record(directory / "published.json") == _marker(prepared, publication), "baseline publication changed")
            for row in publication["members"]:
                revision(run, execution, row["receipt"]["revision_id"])
            return publication
        _recheck(run, prepared, owner, objective)
        write(_root(run) / "current.json", _selection(prepared))
        coordinator, wave = prepared["coordinator"], prepared["wave"]
        integration = Path(coordinator["integration_worktree"])
        current = engine.head(integration)
        review, after = mechanical.review(run, execution, coordinator, prepared, review_path)
        binding = {"schema": "workflow/stopped-baseline-commit-v1", "prepare_sha256": prepared["sha256"],
                   "revision_id": revision_id, "parent": prepared["parent"], "message": message,
                   "review_path": str(Path(review_path).absolute()), "review_sha256": digest(review), "after": after}
        if current == prepared["parent"]:
            require(_changed_paths(integration, current) == set(prepared["validation_files"]),
                    "baseline integration contains unrelated or missing changes")
            _git(integration, "add", "-A")
            require(set(filter(None, _git_bytes(integration, "diff", "--cached", "--name-only", "-z").decode().split("\0")))
                    == set(after), "baseline staged paths differ from the review")
            for name, value in after.items():
                require(hashlib.sha256(_git_bytes(integration, "show", ":" + name)).hexdigest() == value["sha256"],
                        "baseline staged bytes differ from the review")
            require(mechanical.review(run, execution, coordinator, prepared, review_path)[0] == review,
                    "baseline review changed before commit")
            commit = _signed({**binding, "tree": _git(integration, "write-tree")})
            _put(directory / "commit.json", commit)
            _git(integration, "commit", "-m", message)
            current = engine.head(integration)
        else:
            commit = _record(directory / "commit.json")
            require(all(commit.get(key) == value for key, value in binding.items()), "baseline commit authority changed")
        _verify_commit(prepared, commit, integration, current)
        publication = _publication(run, prepared, commit, current)
        _put(directory / "publication.json", publication)
        require(read(engine.coordinator_path(run, execution)) in (coordinator, publication["coordinator"])
                and read(engine.wave_path(run, execution, prepared["wave_id"])) in (wave, publication["wave"]),
                "baseline coordinator or wave acquired foreign effects")
        for before, after_row in zip(prepared["members"], publication["members"]):
            key, assignment = before["key"], before["assignment"]
            state = read(engine.task_path(run, *key))
            pointer = read(support._pointer(run, *key))
            require(state in (before["state"], after_row["state"])
                    and pointer in (before["pointer"], after_row["pointer"]), "baseline task acquired foreign effects")
            worker = Path(assignment["worktree"])
            old_head = engine.head(worker)
            require(old_head in {prepared["parent"], current}, "baseline worker HEAD diverged")
            require(_projection(assignment, after, old_head) == before["candidate"], "baseline candidate changed before fast-forward")
            if old_head == prepared["parent"]:
                _git(worker, "merge", "--ff-only", current)
            require(_projection(assignment, after, current) == before["candidate"], "baseline fast-forward changed candidate edits")
            for name, value in after.items():
                require(mechanical._hash_file(worker / name) == value["sha256"], "baseline worker did not receive reviewed bytes")
            root = _members(run, execution) / after_row["receipt"]["revision_id"]
            _put(root / "assignment.json", after_row["assignment"])
            _put(root / "handoff.json", after_row["handoff"])
            _put(root / "receipt.json", after_row["receipt"])
            _put(root / "published.json", {"receipt_sha256": after_row["receipt"]["receipt_sha256"]})
        write(engine.coordinator_path(run, execution), publication["coordinator"])
        write(engine.wave_path(run, execution, prepared["wave_id"]), publication["wave"])
        for row in publication["members"]:
            write(engine.task_path(run, *row["key"]), row["state"])
            write(support._pointer(run, *row["key"]), row["pointer"])
        _put(directory / "published.json", _marker(prepared, publication))
        return publication


def historical_member(run, receipt, old, new):
    """Authenticate immutable baseline movement; no current recovery is granted."""
    run = Path(run).absolute()
    prepared = _prepare(run, receipt.get("baseline_revision_id"))
    directory = _transaction(run, prepared["revision_id"])
    commit = _record(directory / "commit.json")
    publication = _record(directory / "publication.json")
    require(commit.get("sha256") == digest({k: v for k, v in commit.items() if k != "sha256"})
            and commit.get("prepare_sha256") == prepared["sha256"]
            and commit.get("parent") == prepared["parent"]
            and digest(_record(Path(commit["review_path"]))) == commit["review_sha256"]
            and publication == _publication(run, prepared, commit, publication["head"])
            and _record(directory / "published.json") == _marker(prepared, publication),
            "baseline history lacks exact completed publication")
    # Git postconditions are verified by seal before this immutable publication.
    # Historical observers only authenticate the owner proof; live recovery
    # independently checks current Git identity and candidate bytes below.
    review = _record(Path(commit["review_path"]))
    if mechanical._import_scope(prepared["formatter"]):
        mechanical._import_effects_review(run, review["local_import_order_review"], prepared["formatter"],
            {name: {"before": value, "after": commit["after"][name]}
             for name, value in prepared["validation_files"].items()})
    selected = [row for row in publication["members"] if row["receipt"]["revision_id"] == receipt.get("revision_id")]
    require(len(selected) == 1, "baseline receipt is not a unique member")
    row = selected[0]
    before = next(item for item in prepared["members"] if item["key"] == row["key"])
    context = before["context"]
    require(receipt == row["receipt"] and new == row["assignment"] and old == context["old_assignment"],
            "baseline immutable member differs from its prepared lineage")
    engine._validate_assignment_record(old)
    engine._validate_assignment_record(new)
    previous = read(Path(receipt["previous_assignment_path"]))
    require(previous == before["assignment"] and digest(previous) == receipt["previous_assignment_sha256"]
            and read(Path(receipt["old_assignment_path"])) == old, "baseline prior assignments changed")
    cohort.historical_member(run, context["receipt"], old, previous)
    from workflow_worker_results import read_receipt
    _, blocked = read_receipt(old, context["prior_state"])
    require(blocked == context["blocked"] and read(Path(receipt["termination_path"])) == context["termination"],
            "baseline original blocked evidence changed")
    _historical_chain(run, prepared["repair_chain"])
    root = _members(run, receipt["execution_id"]) / receipt["revision_id"]
    require(_record(root / "assignment.json") == new and _record(root / "receipt.json") == receipt
            and _record(root / "handoff.json") == row["handoff"]
            and _record(root / "published.json") == {"receipt_sha256": receipt["receipt_sha256"]},
            "baseline member publication changed")
    return before


def cohort_context(run, receipt, issuer, new):
    """Return authenticated helper ancestry after recovery, never fresh authority."""
    historical_member(run, receipt, issuer, new)
    return receipt["cohort_context"]


def revision(run, execution, identity):
    path = current_path(run, execution, identity)
    receipt = _record(path.parent / "receipt.json")
    require(receipt.get("schema") == MEMBER and receipt.get("kind") == "stopped-baseline"
            and receipt.get("execution_id") == execution and receipt.get("revision_id") == identity
            and receipt.get("receipt_sha256") == digest({k: v for k, v in receipt.items() if k != "receipt_sha256"}),
            "baseline receipt identity changed")
    old, new = read(Path(receipt["old_assignment_path"])), read(path)
    historical_member(run, receipt, old, new)
    return receipt, old, new


def handoff_path(run, assignment):
    selected = read(support._pointer(run, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
    require(selected.get("schema") == POINTER and selected.get("owner") == "baseline", "handoff has no baseline owner")
    receipt, _, new = revision(run, assignment["execution_id"], selected["revision_id"])
    require(new == assignment and selected == {"schema": POINTER, "owner": "baseline",
            "revision_id": receipt["revision_id"], "receipt_sha256": receipt["receipt_sha256"]},
            "baseline handoff selection changed")
    return current_path(run, assignment["execution_id"], receipt["revision_id"]).parent / "handoff.json"


def pending_context(run, new_assignment, state):
    from workflow_objectives import validate_run
    from workflow_validation import require_quiescent
    run = Path(run).absolute()
    require_ready(run)
    owner, _ = validate_run(run, owner="agentic-sdlc")
    key = tuple(new_assignment[name] for name in ("execution_id", "wave_id", "task_id"))
    selected = read(support._pointer(run, *key))
    receipt, old, new = revision(run, key[0], selected["revision_id"])
    require(new == new_assignment and selected == {"schema": POINTER, "owner": "baseline",
                "revision_id": receipt["revision_id"], "receipt_sha256": receipt["receipt_sha256"]}
            and state == {**receipt["selected_prior_state"], "status": PENDING}
            and read(engine.task_path(run, *key)) == state
            and owner["coordinator_session_sha256"] == receipt["coordinator_session_hash"],
            "baseline pending ownership changed")
    prepared = _prepare(run, receipt["baseline_revision_id"])
    require_quiescent(run, key[0], wave_id=key[1], task_id=key[2])
    require(_projection(new, prepared["validation_files"], receipt["new_head"]) == receipt["candidate"],
            "baseline pending candidate changed")
    coordinator = engine._load_coordinator(run, key[0])
    require(coordinator["integration_head"] == receipt["new_head"], "baseline current integration changed")
    basis = read(run / "bases" / key[0] / (new["basis_sha256"] + ".json"))
    require(support._basis(run, key[0], coordinator, basis) == basis, "baseline current execution basis changed")
    context = receipt["cohort_context"]
    return {"old_assignment": old, "prior_state": context["prior_state"], "blocked": context["blocked"],
            "termination": context["termination"], "receipt": receipt,
            "previous_assignment": read(Path(receipt["previous_assignment_path"])),
            "cohort_context": context, "baseline_revision_id": receipt["baseline_revision_id"]}


def permits_transition(run, execution, event, current_fingerprints, current_head):
    """Translate only a frozen exact obligation through its typed baseline chain."""
    pointer = _root(run) / "current.json"
    if not pointer.exists():
        return False
    selected = _record(pointer)
    if selected.get("execution_id") != execution:
        return False
    prepared = _prepare(run, selected["revision_id"])
    publication = _record(_transaction(run, prepared["revision_id"]) / "publication.json")
    if current_head != publication["head"] or event.get("integration_commit") != prepared["parent"]:
        return False
    entries = [row for row in prepared["repair_chain"]["entries"] if row["event"] == event]
    if len(entries) != 1:
        return False
    entry = entries[0]
    control = read(run / "repairs" / execution / "repair-control.json")
    contexts = [control] + [read(run / "repairs" / execution / "suspended" / (identity + ".json"))["context"]
                            for identity in control["suspended_repairs"]]
    if not any(value.get("current_event_id") == event["event_id"]
               and value.get("current_classification_id") == entry["classification_id"]
               and any(attempt.get("dispatch_id") == entry["dispatch_id"]
                       for attempt in value.get("active_blocker", {}).get("attempts", [])) for value in contexts):
        return False
    for row in publication["members"]:
        receipt, issuer, new = revision(run, execution, row["receipt"]["revision_id"])
        if event["evidence_digests"].get("worker_result") != "sha256:" + receipt["blocked_receipt_sha256"]:
            continue
        before = event["fingerprints"]
        if set(before) != set(current_fingerprints) or any(current_fingerprints[key] != value
                for key, value in before.items() if key != "basis"):
            continue
        previous = "sha256:" + receipt["previous_basis_sha256"]
        if before.get("basis") != previous:
            anchor = receipt["cohort_context"]["receipt"]["adoption_authority"]
            if (anchor["event_id"] != event["event_id"] or anchor["fingerprints"] != before
                    or before.get("basis") != "sha256:" + issuer["basis_sha256"]):
                continue
        if current_fingerprints.get("basis") == "sha256:" + new["basis_sha256"]:
            return True
    return False
