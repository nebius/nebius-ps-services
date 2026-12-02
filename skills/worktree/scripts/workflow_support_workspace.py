"""Registered source-first repair workspaces and installer provenance."""
from pathlib import Path
import hashlib
import re

from workflow_state import WorkflowError, digest, lock, read, write


def require(ok, message):
    if not ok:
        raise WorkflowError("SUPPORT_REPAIR_BLOCKED", message)


def _git(path, *args):
    from workflow_objectives import _git
    return _git(path, *args)


def record_path(common, key):
    require(re.fullmatch(r"[0-9a-f]{64}", key) is not None, "invalid repair identity")
    return common / "workflow-repairs" / (key + ".json")


def authorize(run_dir, session, *, hq_generation=None, operation=None, files=None):
    from workflow_objectives import authorize_coordinator
    from workflow_author_operations import guard_mutation
    if hq_generation is None:
        run, objective = authorize_coordinator(run_dir, session)
    else:
        from workflow_hq import authorize_support
        run, objective = authorize_support(run_dir, session, hq_generation, operation, files)
    require(run.get("status") == "accepted" and not run.get("fence"),
            "support repair requires an unfenced active coordinator")
    if hq_generation is None:
        guard_mutation(run_dir, "helpers")
    return run, objective


def allocate(run_dir, session, candidate, *, hq_generation=None):
    from workflow_support_repair import _source_catalog
    from agent_runtime import agent_home
    run, objective = authorize(run_dir, session, hq_generation=hq_generation,
                               operation=candidate.get("operation_id"), files=candidate.get("files"))
    require(set(candidate) == {"operation_id", "files", "authority"}
            and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", candidate["operation_id"]) is not None
            and isinstance(candidate["files"], list) and bool(candidate["files"]), "invalid repair allocation")
    latest = objective["revisions"][-1]
    snapshot = read(run_dir / latest["snapshot"])
    authority = candidate["authority"]
    require(isinstance(authority, dict) and set(authority) == {"constraint_index", "sha256"}
            and type(authority["constraint_index"]) is int
            and 0 <= authority["constraint_index"] < len(snapshot["constraints"])
            and hashlib.sha256(snapshot["constraints"][authority["constraint_index"]].encode()).hexdigest() == authority["sha256"],
            "repair allocation requires accepted authority")
    from workflow_runtime import adoption_pending, source_provenance
    bootstrap = hq_generation is not None and adoption_pending(run_dir)
    catalog = _source_catalog(None if bootstrap else run_dir)
    repo = Path(_git(catalog, "rev-parse", "--show-toplevel"))
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    scope = catalog.relative_to(repo).as_posix()
    for name in candidate["files"]:
        path = Path(name)
        require(not path.is_absolute() and ".." not in path.parts and name.startswith(scope + "/"), "repair claim escapes skills source")
    key = digest({"run": str(run_dir), "operation": candidate["operation_id"], "common": str(common)})
    path = record_path(common, key)
    with lock(run_dir.parent), lock(common / "workflow-repairs"):
        _, current_objective = authorize(run_dir, session, hq_generation=hq_generation,
                                         operation=candidate["operation_id"], files=candidate["files"])
        require(current_objective["revisions"][-1] == latest, "repair authority changed before allocation")
        from workflow_deferred_writers import repair_quiescence
        stopped = repair_quiescence(run_dir) if hq_generation is None else None
        if path.exists():
            value = read(path)
            require(value["allocation"] == candidate, "repair allocation changed")
        else:
            value = {"schema": "workflow/support-workspace-v1", "key": key, "run_dir": str(run_dir),
                     "common": str(common), "source_root": str(repo), "catalog_scope": scope,
                     "input_head": _git(repo, "rev-parse", "HEAD"), "allocation": candidate,
                     "objective_sha256": latest["sha256"], "stopped_writers": stopped, "checkout": str(agent_home() / "workflow-repairs" / key / "source"),
                     "branch": "codex/workflow-repair/" + key[:24], "reviewed_head": None, "result_sha256": None}
            if hq_generation is not None:
                value.update(authority_role="hq", hq_generation=hq_generation, source_only=True)
            if bootstrap:
                selected = Path(__file__).resolve().parents[2]
                value.update(bootstrap_identity_catalog=str(selected), bootstrap_provenance=source_provenance(selected))
                require(Path(value["bootstrap_provenance"]["catalog"]) == catalog,
                        "retained repair source differs from installed provenance")
            write(path, value, exclusive=True)
        checkout = Path(value["checkout"])
        if not checkout.exists():
            checkout.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            from worktree_manager import _branch_head
            head = _branch_head(repo, value["branch"])
            require(head in {None, value["input_head"]}, "interrupted repair allocation ref changed")
            args = ["worktree", "add"]
            args += ["--no-track", "-b", value["branch"], str(checkout), value["input_head"]] if head is None else [str(checkout), value["branch"]]
            _git(repo, *args)
        require(_git(checkout, "symbolic-ref", "--short", "HEAD") == value["branch"]
                and _git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir") == value["common"],
                "repair worktree registration changed")
        pointer = run_dir / "support-repairs" / candidate["operation_id"] / "workspace.json"
        if pointer.exists():
            require(read(pointer) == {"common": str(common), "key": key}, "repair workspace pointer changed")
        else:
            write(pointer, {"common": str(common), "key": key}, exclusive=True)
        return value


def load(run_dir, operation):
    pointer = read(run_dir / "support-repairs" / operation / "workspace.json")
    value = read(record_path(Path(pointer["common"]), pointer["key"]))
    require(value.get("schema") == "workflow/support-workspace-v1" and value["run_dir"] == str(run_dir)
            and value["allocation"]["operation_id"] == operation
            and value["key"] == pointer["key"] and value["common"] == pointer["common"], "repair ownership changed")
    checkout = Path(value["checkout"])
    require(checkout.resolve() == checkout
            and _git(checkout, "symbolic-ref", "--short", "HEAD") == value["branch"]
            and _git(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir") == value["common"],
            "repair checkout identity changed")
    return value


def reviewed(run_dir, operation, result):
    value = load(run_dir, operation)
    checkout = Path(value["checkout"])
    require(not _git(checkout, "status", "--porcelain"), "reviewed repair checkout is dirty")
    value.update(reviewed_head=_git(checkout, "rev-parse", "HEAD"), result_sha256=digest(result))
    write(record_path(Path(value["common"]), value["key"]), value)
    return value


def authenticates(recorded_skill, selected_skill):
    """Same repository is necessary, never sufficient, for installer ownership."""
    recorded_skill, selected_skill = Path(recorded_skill).resolve(), Path(selected_skill).resolve()
    original = Path(_git(recorded_skill, "rev-parse", "--show-toplevel"))
    selected = Path(_git(selected_skill, "rev-parse", "--show-toplevel"))
    common = Path(_git(original, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    require(_git(selected, "rev-parse", "--path-format=absolute", "--git-common-dir") == str(common)
            and recorded_skill.relative_to(original) == selected_skill.relative_to(selected), "installer source repository or skill scope differs")
    for path in (common / "workflow-repairs").glob("*.json"):
        value = read(path)
        if value.get("checkout") != str(selected):
            continue
        current = load(Path(value["run_dir"]), value["allocation"]["operation_id"])
        receipt = read(Path(value["run_dir"]) / "support-repairs" / value["allocation"]["operation_id"] / "result.json")
        require(current == value and value["reviewed_head"] == _git(selected, "rev-parse", "HEAD")
                and value["result_sha256"] == digest(receipt) and not _git(selected, "status", "--porcelain"),
                "installer source is not the exact reviewed clean repair revision")
        relative = selected_skill.relative_to(selected).as_posix() + "/"
        require(any(name.startswith(relative) for name in value["allocation"]["files"]), "installer skill is outside repair claims")
        return value
    raise WorkflowError("SUPPORT_REPAIR_BLOCKED", "installer source has no registered reviewed repair owner")


def authenticate_revision(value):
    current = load(Path(value["run_dir"]), value["allocation"]["operation_id"])
    require(value.get("reviewed_head") is not None and value.get("result_sha256") is not None,
            "packaging requires a sealed reviewed repair revision")
    receipt = read(Path(value["run_dir"]) / "support-repairs" / value["allocation"]["operation_id"] / "result.json")
    checkout = Path(value["checkout"])
    require(current == value and value["reviewed_head"] == _git(checkout, "rev-parse", "HEAD")
            and value["result_sha256"] == digest(receipt) and not _git(checkout, "status", "--porcelain"),
            "packaging requires the exact sealed clean repair revision")
    return value
