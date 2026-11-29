"""Retire only an unadmitted SDLC preparation base; never execution history."""
import hashlib
import json
import os
import re

from workflow_state import WorkflowError, atomic_bytes, digest, directory, lock, read, write


SCHEMA = "workflow/unadmitted-preparation-retirement-v1"
SHA = re.compile(r"[0-9a-f]{64}")


def _require(condition, message):
    if not condition:
        raise WorkflowError("PREPARATION_RETIREMENT_INVALID", message)


def _raw(path):
    from workflow_revision_retirement import ArchiveIneligible, _bytes
    value = read(path)  # Enforce the private-state mode and ancestry contract.
    try:
        raw = _bytes(path, limit=4096)
    except ArchiveIneligible as error:
        raise WorkflowError("PREPARATION_RETIREMENT_INVALID", "preparation record is oversized") from error
    _require(json.loads(raw) == value, "preparation record changed during observation")
    return raw, value


def _root(run_dir, execution):
    import workflow_execution as engine
    engine._require_id(execution, engine.EXECUTION_ID_RE, "execution ID")
    return run_dir / "preparation-retirements" / execution


def _history(run_dir, execution, operation):
    raw, base = _raw(operation / "prepared-base.json")
    fingerprint = hashlib.sha256(raw).hexdigest()
    intent = read(operation / "intent.json")
    _require(set(intent) == {"schema", "run_id", "execution_id", "base_sha256", "base"}
             and intent == {"schema": SCHEMA, "run_id": run_dir.name,
                            "execution_id": execution, "base_sha256": fingerprint, "base": base}
             and operation.name == fingerprint, "retirement history changed")
    receipt = {"schema": SCHEMA + "/complete", "intent_sha256": digest(intent)}
    if (operation / "complete.json").exists():
        _require(read(operation / "complete.json") == receipt, "retirement completion changed")
    return raw, intent, receipt


def require_complete(run_dir, execution):
    """Preparation cannot cross an interrupted retirement transaction."""
    root = _root(run_dir, execution)
    if not root.exists():
        return
    _require(not root.is_symlink() and root.is_dir(), "retirement inventory is unsafe")
    entries = list(root.iterdir())
    _require(len(entries) <= 128, "retirement inventory exceeds its bound")
    for operation in entries:
        _require(not operation.is_symlink() and operation.is_dir()
                 and SHA.fullmatch(operation.name), "retirement inventory is invalid")
        if not (operation / "intent.json").exists() or not (operation / "complete.json").exists():
            raise WorkflowError("RECOVERY_REQUIRED", "finish unadmitted preparation retirement before preparation")
        _history(run_dir, execution, operation)


def _unadmitted(run_dir, run, execution, base):
    import workflow_execution as engine
    from pathlib import Path
    from workflow_objectives import _writers_quiescent
    from workflow_resources import require_released
    from workflow_interop import load, _inspect_managed
    from workflow_projects import _capacity

    repo = Path(run["git_root"])
    _require(set(base) == {"schema", "base_head", "source_branch", "git_common_dir"}
             and base["schema"] == "workflow/prepared-base-v1"
             and base["git_common_dir"] == run["git_common_dir"]
             and base["source_branch"] == engine.branch(repo)
             and isinstance(base["base_head"], str)
             and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base["base_head"]),
             "stranded preparation identity is invalid")
    _require(engine.git(repo, ["cat-file", "-t", base["base_head"]], "verify stranded base") == "commit",
             "stranded base is not a commit")
    engine.git(repo, ["merge-base", "--is-ancestor", base["base_head"], "HEAD"],
               "verify stranded base ancestry")
    forbidden = ["execution/" + execution, "bases/" + execution,
                 "objective-impact/execution/" + execution + ".json",
                 "factory/bindings/" + execution + ".json", "worktrees/" + execution,
                 "delivery/" + execution, "contract-commits/" + execution + ".json",
                 "contract-commits/" + execution + ".result.json",
                 "unresolved-queue/executions/" + execution + ".json"]
    _require(not any((run_dir / path).exists() or (run_dir / path).is_symlink() for path in forbidden),
             "preparation already has execution, basis, source or delivery history")
    _writers_quiescent(run_dir)
    require_released(run_dir)
    for relative, pattern in (("factory/binding-history", "*.json"),
                              ("factory/finalizations", "*.json"),
                              ("factory/compositions", "*/intent.json"),
                              ("resource-reservations", "*.json")):
        paths = list((run_dir / relative).glob(pattern))
        _require(len(paths) <= 4096, "preparation ownership inventory exceeds its bound")
        for path in paths:
            identity = read(path).get("execution_id")
            _require(isinstance(identity, str) and engine.EXECUTION_ID_RE.fullmatch(identity),
                     "preparation ownership history is malformed")
            _require(identity != execution, "preparation has retained ownership history")
    expected = run_dir / "worktrees" / execution
    branch = f"codex/{run['owner']}/{engine._safe_id(run_dir.name)}/{engine._safe_id(execution)}/integration"
    _require(not engine.local_branch_exists(repo, branch)
             and not any(path == expected or expected in path.parents for path in engine.worktrees(repo)),
             "preparation has a Git resource")
    outer = engine._interop("inspect preparation lease", load, run_dir)
    if outer is not None and outer.get("mode") == "managed":
        observed = engine._interop("inspect preparation resources", _inspect_managed,
                                   run_dir, Path(run["project_root"]), outer)
        for resource in observed["resources"]:
            path = Path(resource["path"])
            _require(path != expected and expected not in path.parents and resource["branch"] != branch,
                     "preparation has a retained outer resource")
    if run.get("shared_admission"):
        home = run_dir.parents[2]
        with lock(home / "workflow-capacity"):
            _, registry = _capacity(home)
            row = registry["runs"].get(str(run_dir))
            _require(row is not None, "shared preparation ownership is unavailable")
            _require(not any(execution in item.split("/") for key in
                             ("workers", "worktrees", "waiting_waves", "active_waves") for item in row[key]),
                     "preparation has a shared resource reservation")


def retire(run_dir, execution, expected_base_sha256, *, session):
    """Archive a stranded selector with exact CAS; replay never removes a new base."""
    from workflow_objectives import authorize_coordinator
    from workflow_phase import current
    _require(isinstance(expected_base_sha256, str) and SHA.fullmatch(expected_base_sha256),
             "expected preparation byte digest is invalid")
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        current(run_dir, execution)
        operation = _root(run_dir, execution) / expected_base_sha256
        source = run_dir / "prepared-bases" / (execution + ".json")
        if (operation / "complete.json").exists():
            return _history(run_dir, execution, operation)[2]
        if (operation / "intent.json").exists():
            raw, intent, receipt = _history(run_dir, execution, operation)
            base = intent["base"]
        else:
            raw, base = _raw(source)
            _require(hashlib.sha256(raw).hexdigest() == expected_base_sha256, "preparation byte digest changed")
            _unadmitted(run_dir, run, execution, base)
            archive = operation / "prepared-base.json"
            if archive.exists():
                _require(_raw(archive)[0] == raw, "retained preparation bytes changed")
            else:
                atomic_bytes(archive, raw, exclusive=True)
            intent = {"schema": SCHEMA, "run_id": run_dir.name, "execution_id": execution,
                      "base_sha256": expected_base_sha256, "base": base}
            write(operation / "intent.json", intent, exclusive=True)
            receipt = {"schema": SCHEMA + "/complete", "intent_sha256": digest(intent)}
        _unadmitted(run_dir, run, execution, base)
        if source.exists() or source.is_symlink():
            _require(_raw(source)[0] == raw, "preparation selector changed before retirement")
            with directory(source.parent) as parent:
                os.unlink(source.name, dir_fd=parent)
                os.fsync(parent)
        write(operation / "complete.json", receipt, exclusive=True)
        return receipt
