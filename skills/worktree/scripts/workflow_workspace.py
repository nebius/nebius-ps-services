"""Authenticated execution input and checkout boundaries for automatic runs.

The human checkout is an observation point, never an execution workspace. Git
refs and objects are shared; these checks are not an arbitrary-code sandbox.
"""
from pathlib import Path

from workflow_state import WorkflowError, digest, read, write

SCHEMA = "workflow/workspace-v1"


def require(ok, message):
    if not ok:
        raise WorkflowError("WORKSPACE_INVALID", message)


def capture(run_dir, run):
    import worktree_manager as manager
    import workflow_projects as projects
    row = projects.get(run_dir)
    require(row is not None, "execution input requires registered project ownership")
    primary, human = manager.discover_repository(Path(row["human_checkout"]))
    ref = "refs/workflow-inputs/" + run_dir.name
    value = {"schema": SCHEMA, "run_id": run_dir.name,
             "git_common_dir": run["git_common_dir"], "primary": str(primary),
             "human_checkout": str(human), "logical_project_root": row["logical_project_root"],
             "scope": row["scope"], "input_head": row["creation_head"],
             "input_branch": row["source_branch"], "input_ref": ref}
    path = run_dir / "workspace/input.json"
    if path.exists():
        require(read(path) == value, "immutable execution input changed")
    else:
        write(path, value, exclusive=True)
    found = manager._git(primary, "rev-parse", "--verify", ref, allowed=(0, 128))
    if not found:
        manager._git(primary, "update-ref", ref, value["input_head"], "0" * len(value["input_head"]))
    require(manager._git(primary, "rev-parse", ref) == value["input_head"], "retained input ref changed")
    return value


def _inspect(repository, *arguments):
    from workflow_process import _git_completed
    from workflow_state import git_environment
    result = _git_completed(["git", *arguments], cwd=repository,
                            env={**git_environment(repository), "GIT_OPTIONAL_LOCKS": "0"}, timeout=30)
    require(result.returncode == 0, "workspace repository inspection failed")
    return result.stdout


def _observe(run_dir):
    from worktree_manager import parse_worktree_porcelain
    import workflow_projects as projects
    run = read(run_dir / "run.json")
    path = run_dir / "workspace/input.json"
    if not path.exists():
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "retained run needs explicit quiescent workspace adoption")
    value = read(path)
    row = projects.get(run_dir)
    require(value.get("schema") == SCHEMA and row is not None
            and value["run_id"] == run_dir.name
            and value["git_common_dir"] == run["git_common_dir"] == row["git_common_dir"]
            and value["human_checkout"] == row["human_checkout"]
            and value["logical_project_root"] == row["logical_project_root"]
            and value["input_head"] == row["creation_head"]
            and value["input_branch"] == row["source_branch"]
            and value["scope"] == row["scope"]
            and value["input_ref"] == "refs/workflow-inputs/" + run_dir.name,
            "workspace provenance differs from registered owner")
    primary = Path(value["primary"])
    registered = parse_worktree_porcelain(_inspect(primary, "worktree", "list", "--porcelain", "-z"))
    require(registered and all(r.path for r in registered) and not registered[0].bare
            and Path(registered[0].path).resolve(strict=True) == primary
            and _inspect(primary, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip() == value["git_common_dir"]
            and _inspect(primary, "rev-parse", value["input_ref"]).decode().strip() == value["input_head"],
            "workspace repository or retained input changed")
    return value, registered


def load(run_dir):
    return _observe(run_dir)[0]


def register(run_dir, outer):
    value = {"schema": "workflow/execution-workspace-v1", "input_sha256": digest(load(run_dir)),
             "outer": outer}
    path = run_dir / "workspace/execution.json"
    if path.exists():
        require(read(path) == value, "execution workspace registration changed")
    else:
        write(path, value, exclusive=True)
    return value


def guard_paths(run_dir, cwd, outputs=()):
    """Validate actual resolved launch/write destinations, including symlinks."""
    import workflow_projects as projects
    value, registered = _observe(run_dir)
    row = projects.get(run_dir)
    require(row["outer"] is not None, "execution checkout has not been allocated")
    require(read(run_dir / "workspace/execution.json")["outer"] == row["outer"],
            "execution registration changed")
    primary = Path(value["primary"])
    outer = Path(row["outer"]["worktree"])
    require(any(Path(r.path) == outer and r.branch == row["outer"]["branch"] for r in registered)
            and _inspect(outer, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip() == value["git_common_dir"]
            and _inspect(outer, "symbolic-ref", "--short", "HEAD").decode().strip() == row["outer"]["branch"],
            "owned execution checkout registration changed")
    owned = {outer}
    # Inner workers/candidates must be registered Git worktrees in this run's
    # private directory. Merely putting an arbitrary path there grants no claim.
    owned.update(Path(r.path) for r in registered
                 if Path(r.path).is_relative_to(run_dir / "worktrees"))
    from worktree_interop import load_reservation
    candidate = load_reservation(primary, row["outer"]["name"])
    if candidate:
        owned.add(Path(candidate["integration_worktree"]))
    for raw in (cwd, *outputs):
        path = Path(raw).absolute()
        resolved = path.resolve()
        require(path == resolved, "workflow path traverses a symlink")
        require(any(resolved.is_relative_to(root.resolve()) for root in owned)
                or resolved.is_relative_to(run_dir.resolve()),
                "workflow write or process path escapes its owned workspaces")
    return value
