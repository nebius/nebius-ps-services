"""Aggregate-owned source publication and append-only candidate epoch changes.

A shared source repair keeps the existing counted SPEC and verification carry.
Only its reviewed source files reach the aggregate; no worker product is copied.
Other allocated candidates must finish or retire through their own owners first.
"""
from __future__ import annotations

import os
import hashlib
import stat
from pathlib import Path

import workflow_execution as engine
import workflow_factory as factory
from workflow_state import digest, lock, read
from workflow_source_revision import file_record, require, _index_flags, _reviewed_git_files


def prepare(run, execution, coordinator, authority, declaration):
    """Called after all selected writer termination proofs, before retirement."""
    request = factory.pending(run)
    before = factory.binding(run, execution)
    require(request is not None and request["before"] == before["epoch_sha256"],
            "queue the exact source correction before retiring its writer")
    proposal = read(run / request["proposal"]["reference"])
    require(digest(proposal) == request["proposal"]["sha256"] and proposal == {
        "schema": "workflow/factory-source-proposal-v1", "execution_id": execution,
        "dispatch_id": authority["dispatch_id"], "declaration_sha256": declaration["declaration_sha256"]},
        "queued source proposal differs from counted authority")
    for path in (run / "execution").glob("*/coordinator.json"):
        if path.parent.name == execution or read(path).get("status") == "done":
            continue
        require(not any((path.parent / "assignments").glob("*/*.json")),
                "another allocated candidate must finish or retire through its owner before source publication")
    repo, project = Path(coordinator["project_root"]), Path(coordinator["selected_project_root"])
    require(project == repo / coordinator["project_scope"] and engine.clean(repo)
            and engine.branch(repo) == coordinator["base_branch"], "aggregate source checkout changed")
    _index_flags(repo)
    integration = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    names = {*declaration["files"], declaration["inputs"]["manifest"], "docs/requirements.md", "docs/design.md"}
    files = {name: file_record(project, name) for name in sorted(names)}
    require(all(file_record(integration, name) == record for name, record in files.items()),
            "source candidate and aggregate canonical inputs differ")
    return {"schema": "workflow/factory-source-context-v1", "epoch": before, "request_sha256": digest(request),
            "aggregate_head": engine.head(repo), "aggregate_branch": engine.branch(repo),
            "aggregate_root": str(repo), "project": str(project), "files": files}


def target(coordinator, prepared):
    """The sole publisher and source validator use the managed aggregate."""
    if "factory_source" not in prepared:
        return coordinator
    value = prepared["factory_source"]
    require(coordinator["project_root"] == value["aggregate_root"]
            and coordinator["selected_project_root"] == value["project"], "aggregate source target changed")
    return {**coordinator, "integration_worktree": value["aggregate_root"]}


def commit_aggregate(run, execution, coordinator, prepared, review, message):
    """Journal the source-only aggregate commit before objective/epoch CAS."""
    from workflow_revision import _directory, _git, _raw_git, _changed_paths
    from project_specs_lib.source_bundle import read_source
    if "factory_source" not in prepared:
        return None
    value = prepared["factory_source"]
    request = factory.pending(run)
    # Replay after the epoch pointer advanced still verifies the old immutable queue.
    retained = read(run / "factory/changes" / (value["request_sha256"] + ".json"))
    require(request is None or request == retained, "another source publication replaced this transaction")
    require(retained["before"] == value["epoch"]["epoch_sha256"], "source epoch predecessor changed")
    factory._quiescent(run)
    repo, project = Path(value["aggregate_root"]), Path(value["project"])
    require(engine.branch(repo) == value["aggregate_branch"], "aggregate branch changed during source publication")
    _index_flags(repo)
    scope = coordinator["project_scope"]
    allowed = {(Path(scope) / name).as_posix() for name in review["files"]}
    location = _directory(run, execution, prepared["revision_id"], "source")
    path = location / "factory-aggregate.json"
    base = {"schema": "workflow/factory-source-commit-v1", "prepare_sha256": prepared["sha256"],
            "parent": value["aggregate_head"], "review_sha256": digest(review), "message": message,
            "epoch": value["epoch"], "request_sha256": value["request_sha256"]}
    current = engine.head(repo)
    if current == value["aggregate_head"]:
        from workflow_interop import load, validate_contract_lease
        lease = load(run)
        if lease is not None and lease["mode"] == "managed":
            engine._interop("factory source ownership", validate_contract_lease, run, project, current)
        require(_changed_paths(repo, current) <= allowed, "aggregate contains unrelated changes")
        _git(repo, "add", "-A")
        staged = set(filter(None, _raw_git(repo, "diff", "--cached", "--name-only", "--no-renames", "-z").decode().split("\0")))
        require(staged and staged <= allowed, "aggregate source index contains unrelated changes")
        _reviewed_git_files(repo, scope, review["files"])
        intent = {**base, "tree": _git(repo, "write-tree")}
        factory.immutable(path, intent)
        _git(repo, "commit", "-m", message)
        current = engine.head(repo)
    else:
        intent = read(path)
        require(all(intent.get(key) == item for key, item in base.items()), "aggregate source replay changed")
    require(engine.clean(repo) and _git(repo, "rev-list", "--parents", "-n", "1", current).split()
            == [current, value["aggregate_head"]] and _git(repo, "rev-parse", current + "^{tree}") == intent["tree"]
            and _git(repo, "show", "-s", "--format=%s", current) == message,
            "aggregate source commit differs from its journal")
    _reviewed_git_files(repo, scope, review["files"], tree=current)
    from workflow_interop import record_promotion
    engine._interop("factory source promotion", record_promotion, run, project, current)
    candidate = Path(coordinator["integration_worktree"])
    require(engine.head(candidate) in {prepared["parent"], coordinator["integration_head"]},
            "source candidate moved outside its own transaction")
    if engine.head(candidate) == prepared["parent"]:
        # Staging lives outside the candidate: a hard process death must not
        # leave an untracked file that blocks the next exact source review.
        stage = location / "mirror-stage"
        manifest = {"schema": "workflow/source-mirror-staging-v1", "prepare_sha256": prepared["sha256"],
                    "aggregate_sha256": digest(intent), "files": {
                        name: {"temporary": hashlib.sha256(name.encode()).hexdigest() + ".factory", "after": row["after"]}
                        for name, row in review["files"].items()}}
        factory.immutable(location / "mirror-stage.json", manifest)
        engine._reject_symlink_components(stage, "source mirror staging")
        stage.mkdir(mode=0o700, exist_ok=True)
        metadata = stage.stat()
        require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == os.getuid()
                and not metadata.st_mode & 0o077, "source mirror staging is unsafe")
        require(_changed_paths(candidate, prepared["parent"]) <= allowed, "source mirror contains unrelated changes")
        for name, row in review["files"].items():
            destination = candidate / scope / name
            if destination.exists():
                require(file_record(candidate / scope, name) in (row["before"], row["after"]),
                        "source mirror would replace unreviewed candidate bytes")
            engine._reject_symlink_components(destination, "source mirror")
            destination.parent.mkdir(parents=True, exist_ok=True)
            require(destination.parent.stat().st_dev == metadata.st_dev,
                    "source mirror staging requires the candidate filesystem")
            data = read_source(project, name)
            temporary = manifest["files"][name]["temporary"]
            retained = stage / temporary
            if retained.exists() or retained.is_symlink():
                item = retained.lstat()
                require(stat.S_ISREG(item.st_mode) and item.st_nlink == 1 and item.st_uid == os.getuid()
                        and item.st_size <= len(data) and data.startswith(read_source(stage, temporary)),
                        "retained source mirror staging differs from its exact transaction")
                retained.unlink()
            from project_specs_lib.transaction import _write_file_at
            directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            staging = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                _write_file_at(staging, temporary, data, 0o755 if row["after"]["mode"] == "100755" else 0o644)
                if destination.exists() or destination.is_symlink():
                    require(file_record(candidate / scope, name) in (row["before"], row["after"]),
                            "source mirror changed during publication")
                os.replace(temporary, destination.name, src_dir_fd=staging, dst_dir_fd=directory)
                os.fsync(directory)
                os.fsync(staging)
            finally:
                try:
                    os.unlink(temporary, dir_fd=staging)
                except FileNotFoundError:
                    pass
                os.close(staging)
                os.close(directory)

    return {"sha256": digest(intent), "head": current, "tree": intent["tree"]}


def finish(run, execution, coordinator, prepared, sealed, session):
    if "factory_source" not in prepared:
        return
    old = prepared["factory_source"]["epoch"]
    selected = factory.advance(run, expected_epoch=old["epoch_sha256"], session=session)
    transition = {"schema": "workflow/candidate-source-transition-v1", "execution_id": execution,
                  "before": old, "epoch_sha256": digest(selected), "source_seal_sha256": sealed["sha256"],
                  "candidate_head": sealed["head"], "aggregate": sealed["factory_aggregate"]}
    coordinator["factory_epoch"] = factory.advance_binding(run, execution, transition)
    coordinator["factory_replan_from"] = prepared["plan_sha256"]
    engine._save_coordinator(run, execution, coordinator)


def rebind_unallocated(run, execution, *, expected_epoch, session):
    """Merge a new shared baseline only into a candidate with no assignments.

Allocated failed work uses its counted revision/retirement owner. It cannot be
laundered into an unstarted candidate by this operation.
"""
    from workflow_objectives import authorize_coordinator, check_dispatch
    from workflow_composition import execution_quiescent
    with lock(run.parent), engine._execution_transition_lock(run, execution):
        from workflow_author_operations import guard_mutation
        guard_mutation(run, "binding", execution)
        authorize_coordinator(run, session, owner="agentic-sdlc")
        check_dispatch(run)
        selected = factory.admission(run)
        require(digest(selected) == expected_epoch, "candidate target epoch changed")
        execution_quiescent(run, execution)
        coordinator = engine._load_coordinator(run, execution)
        directory = engine.execution_dir(run, execution)
        require(coordinator["status"] in {"prepared", "tdd_sealed", "waves_running"}
                and not any((directory / "assignments").glob("*/*.json")),
                "only unallocated candidates may use baseline rebinding")
        old = factory.binding(run, execution, current=False)
        path = directory / "epoch-rebindings" / (expected_epoch + ".json")
        if path.exists():
            intent = read(path)
            require(intent["schema"] == "workflow/candidate-epoch-rebind-v1"
                    and intent["execution_id"] == execution and intent["epoch_sha256"] == expected_epoch
                    and factory.binding(run, execution, current=False, reference=digest(intent["before"])) == intent["before"],
                    "candidate epoch replay changed")
        else:
            require(old["epoch_sha256"] != expected_epoch, "candidate is already bound to this epoch")
            repo, candidate = Path(coordinator["project_root"]), Path(coordinator["integration_worktree"])
            require(engine.clean(repo) and engine.clean(candidate)
                    and engine.head(candidate) == coordinator["integration_head"]
                    and engine.branch(candidate) == coordinator["integration_branch"]
                    and engine.branch(repo) == coordinator["base_branch"], "candidate baseline drifted")
            # Git computes the merge tree before the journal or branch advances;
            # exact parent checks alone cannot establish the resulting contents.
            expected_tree = engine.git(repo, ["merge-tree", "--write-tree", engine.head(candidate), engine.head(repo)],
                                       "compute canonical epoch merge tree").splitlines()[0]
            intent = {"schema": "workflow/candidate-epoch-rebind-v1", "tree": expected_tree, "execution_id": execution,
                      "before": old, "epoch_sha256": expected_epoch, "candidate_parent": engine.head(candidate),
                      "aggregate_head": engine.head(repo), "plan_sha256": coordinator["plan_digest"]}
            factory.immutable(path, intent)
        repo, candidate = Path(coordinator["project_root"]), Path(coordinator["integration_worktree"])
        require(engine.head(repo) == intent["aggregate_head"] and engine.clean(repo)
                and engine.branch(repo) == coordinator["base_branch"]
                and engine.branch(candidate) == coordinator["integration_branch"], "rebind checkout or aggregate changed")
        current = engine.head(candidate)
        if current == intent["candidate_parent"]:
            require(engine.clean(candidate), "interrupted merge must be diagnosed before replay")
            engine.git(candidate, ["merge", "--no-ff", "--no-edit", intent["aggregate_head"]], "merge canonical epoch baseline")
            current = engine.head(candidate)
        require(engine.clean(candidate) and engine._is_ancestor(repo, intent["candidate_parent"], current)
                and engine._is_ancestor(repo, intent["aggregate_head"], current), "canonical baseline merge is not complete")
        if current != intent["candidate_parent"]:
            require(engine.git(candidate, ["show", "-s", "--format=%P", current], "verify epoch parents").split()
                    == [intent["candidate_parent"], intent["aggregate_head"]], "epoch merge contains unrelated commits")
        require(engine.git(candidate, ["rev-parse", current + "^{tree}"], "verify canonical merge tree") == intent["tree"],
                "canonical baseline merge tree differs from its immutable intent")
        from project_specs_lib.source_bundle import read_source
        import hashlib
        project = candidate / coordinator["project_scope"]
        require(all(hashlib.sha256(read_source(project, "docs/" + key + ".md")).hexdigest() == sha
                    for key, sha in selected["inputs"]["pair"].items()), "candidate canonical pair differs from new epoch")
        if selected["inputs"]["inputs"] is not None:
            from workflow_program import _verify_inputs
            _verify_inputs(run, project, selected["inputs"]["inputs"])
        transition = {**intent, "candidate_head": current}
        new = factory.advance_binding(run, execution, transition)
        coordinator.update(integration_head=current, factory_epoch=new, factory_replan_from=intent["plan_sha256"])
        engine._save_coordinator(run, execution, coordinator)
        return transition
