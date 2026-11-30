"""Bind a coordinator's observed fresh native identity before worker effects.

Host tools remain the native adapter: they create an idle fresh session, inspect
its actual identity and permissions, and deliver this exact launch envelope.
These records bind that observation; they do not attest host capabilities.
"""
from __future__ import annotations

from pathlib import Path
import re

from workflow_state import WorkflowError, digest, read, write


def require(condition, message):
    if not condition:
        raise WorkflowError("NATIVE_LAUNCH_INVALID", message)


def _path(run_dir, identity):
    require(isinstance(identity, str) and re.fullmatch(r"[0-9a-f]{64}", identity),
            "observed native worker identity is required")
    return run_dir / "factory/native-launches" / (identity + ".json")


def reserve(run_dir, assignment, identity, *, recovery_attempt=None):
    """Caller holds project/execution locks and has checked arm/recovery guards."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "admission", (assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
        path = _path(run_dir, identity)
        from workflow_objectives import validate_run
        run, _ = validate_run(run_dir)
        require(identity != run["coordinator_session_sha256"], "coordinator cannot be its worker")
        value = {"schema": "workflow/native-launch-v1", "run_id": run_dir.name,
                 "execution_id": assignment["execution_id"], "wave_id": assignment["wave_id"],
                 "task_id": assignment["task_id"], "assignment_digest": assignment["assignment_digest"],
                 "native_session_sha256": identity, "coordinator_session_sha256": run["coordinator_session_sha256"],
                 "recovery_attempt": recovery_attempt}
        require(not path.with_suffix(".retired.json").exists(), "terminated prestart session cannot be reused")
        require(not any((run_dir / "execution").glob(f"*/sessions/{identity}.json")),
                "native session already claimed an assignment")
        if path.exists():
            require(read(path) == value, "native identity is already reserved for another assignment")
        else:
            require(not (run_dir / "factory/sessions" / (identity + ".json")).exists(),
                    "native session already claimed an assignment")
            write(path, value, exclusive=True)
        return value


def claim(run_dir, assignment, state, identity, *, retiring=False, recovery_attempt=None):
    path = _path(run_dir, identity)
    require(recovery_attempt is not None or state.get("reserved_native_session_sha256") == identity,
            "worker identity does not match the armed native reservation")
    require(retiring or not path.with_suffix(".retired.json").exists(), "native reservation was retired")
    value = read(path)
    require(value.get("schema") == "workflow/native-launch-v1"
            and value.get("run_id") == run_dir.name
            and value.get("native_session_sha256") == identity
            and value.get("recovery_attempt") == recovery_attempt
            and all(value.get(key) == assignment[key] for key in
                    ("execution_id", "wave_id", "task_id", "assignment_digest")),
            "native reservation differs from the assignment")


def prestart_termination(run_dir, assignment, state, termination_path):
    """Read exact reserved-session termination; never infer a native exit."""
    identity = state.get("reserved_native_session_sha256")
    claim(run_dir, assignment, state, identity, retiring=True)
    require(termination_path is not None, "prestart requeue requires native termination evidence")
    termination_path = Path(termination_path)
    require(termination_path.is_absolute() and termination_path.parent ==
            run_dir / "execution" / assignment["execution_id"] / "terminations",
            "prestart termination must belong to this execution")
    value = read(termination_path)
    from workflow_objectives import validate_run
    run, _ = validate_run(run_dir)
    require(value.get("schema") == "workflow/worker-termination-v1"
            and value.get("assignment_digest") == assignment["assignment_digest"]
            and value.get("worker_session_hash") == identity
            and value.get("observer_session_hash") == run["coordinator_session_sha256"]
            and value.get("status") == "terminated" and value.get("native_handle")
            and value.get("observation"), "exact coordinator native termination is required")
    return {"reservation_sha256": digest(read(_path(run_dir, identity))),
            "termination_path": str(termination_path), "termination_sha256": digest(value)}


def retire(run_dir, assignment, state, termination_path):
    """Retire prestart ownership, retaining any exact interrupted claim record."""
    receipt = prestart_termination(run_dir, assignment, state, termination_path)
    identity = state.get("reserved_native_session_sha256")
    target = _path(run_dir, identity).with_suffix(".retired.json")
    if target.exists():
        require(read(target) == receipt, "native retirement evidence changed")
    else:
        write(target, receipt, exclusive=True)
