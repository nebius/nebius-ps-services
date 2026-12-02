#!/usr/bin/env python3
"""Private CLI for Agentic SDLC execution-plane transitions."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any



# BEGIN shared runtime bootstrap
def _load_skill_support(group, anchor_file, declared_path, *, source_only=False):
    import hashlib as _hashlib
    import os as _os
    from pathlib import Path as _Path
    import stat as _stat
    import sys as _sys
    from types import ModuleType as _ModuleType

    def read_source(path):
        path = _Path(_os.path.abspath(path))
        for part in (*reversed(path.parents), path):
            metadata = part.lstat()
            if _stat.S_ISLNK(metadata.st_mode):
                if metadata.st_uid != 0 or part == path:
                    raise ImportError("shared runtime path contains an unsafe symlink")
                metadata = part.stat()
            if part != path:
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if (not _stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in {0, _os.getuid()}
                        or metadata.st_mode & 0o022 and not sticky):
                    raise ImportError("unsafe shared runtime ancestry")
        path = path.resolve(strict=True)
        descriptor = _os.open(path.anchor, _os.O_RDONLY | _os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = _os.open(part, _os.O_RDONLY | _os.O_DIRECTORY | _os.O_NOFOLLOW, dir_fd=descriptor)
                _os.close(descriptor)
                descriptor = child
                metadata = _os.fstat(descriptor)
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if metadata.st_uid not in {0, _os.getuid()} or metadata.st_mode & 0o022 and not sticky:
                    raise ImportError("unsafe shared runtime ancestry")
            child = _os.open(path.name, _os.O_RDONLY | _os.O_NOFOLLOW | _os.O_NONBLOCK, dir_fd=descriptor)
            try:
                before = _os.fstat(child)
                if (not _stat.S_ISREG(before.st_mode) or before.st_uid != _os.getuid()
                        or before.st_mode & 0o022 or before.st_nlink != 1 or before.st_size > 1048576):
                    raise ImportError("unsafe shared runtime source")
                data = bytearray()
                while chunk := _os.read(child, min(65536, 1048577 - len(data))):
                    data.extend(chunk)
                    if len(data) > 1048576:
                        raise ImportError("shared runtime source exceeds size limit")
                after = _os.fstat(child)
                bound = _os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                def identity(value):
                    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                if identity(before) != identity(after) or identity(after) != identity(bound):
                    raise ImportError("shared runtime source changed while reading")
                return bytes(data), identity(after)
            finally:
                _os.close(child)
        finally:
            _os.close(descriptor)

    anchor = _Path(_os.path.abspath(anchor_file))
    declared_paths = (declared_path,) if isinstance(declared_path, str) else declared_path
    candidates = []
    for declared in declared_paths:
        relative = _Path(declared)
        if tuple(anchor.parts[-len(relative.parts):]) == relative.parts:
            catalog = anchor.parents[len(relative.parts) - 1]
            candidates.append(("catalog", catalog, catalog / "global-context-management/scripts"))
    if not source_only:
        flat = anchor.parent.parent if anchor.parent.name == "lib" else anchor.parent
        candidates.append(("flat", flat, flat))
        agent = "codex" if _os.environ.get("CODEX_THREAD_ID") else _os.environ.get("SKILLS_AGENT", "codex")
        if agent not in {"codex", "claude"}:
            raise ImportError("SKILLS_AGENT must be codex or claude")
        key, default = ("CODEX_HOME", ".codex") if agent == "codex" else ("CLAUDE_CONFIG_DIR", ".claude")
        home = _Path(_os.environ.get(key, str(_Path.home() / default))).expanduser()
        if not home.is_absolute():
            raise ImportError("shared runtime home must be absolute")
        candidates.append(("flat", home / "hooks", home / "hooks"))
    for kind, root, support in candidates:
        loader_path = support / "trusted_runtime.py"
        if not loader_path.exists() and not loader_path.is_symlink():
            if ((kind == "catalog" and (support.exists() or support.is_symlink()))
                    or any((support / name).exists() or (support / name).is_symlink()
                           for name in ("agent_runtime.py", "hook_runtime.py", "task_state_permissions.py"))):
                raise ImportError("incomplete shared runtime bundle; reinstall current support")
            continue
        data, identity = read_source(loader_path)
        digest = _hashlib.sha256(data).hexdigest()
        cache_name = "_skills_trusted_runtime"
        loader = _sys.modules.get(cache_name)
        provenance = (str(loader_path), identity, digest)
        if cache_name in _sys.modules:
            if (type(loader) is not _ModuleType or getattr(loader, "_bootstrap_provenance", None) != provenance):
                raise ImportError("conflicting shared runtime loader")
        else:
            loader = _ModuleType(cache_name)
            loader.__file__ = str(loader_path)
            exec(compile(data, str(loader_path), "exec"), loader.__dict__)
            loader._bootstrap_provenance = provenance
            loader._read_source = read_source
            _sys.modules[cache_name] = loader
        return loader.load_support(group, anchor=(kind, root), source_only=source_only)
    raise ImportError("Shared skill runtime unavailable; install the complete current skill support")
# END shared runtime bootstrap
_load_skill_support('runtime', __file__, 'worktree/scripts/workflow_transition.py')

if __name__ == "__main__":
    from workflow_runtime import dispatch
    dispatch(__file__)

from workflow_execution import (  # noqa: E402 — verified bootstrap precedes runtime imports
    ExecutionError,
    refill_wave,
    admit_task,
    arm_task,
    complete_wave,
    describe_status,
    finish_task,
    fail_wave,
    heartbeat_task,
    integrate_wave,
    prepare_execution,
    prepare_wave,
    promote_feature,
    replan_future,
    requeue_task,
    recover_task,
    seal_feature,
    seal_tdd_base,
    start_task,
    watch_task,
)
from workflow_interop import (  # noqa: E402 — verified bootstrap precedes runtime imports
    complete_source_integration,
    ExecutionInteropError,
    release as release_outer_lease,
)

from agent_runtime import native_session_id  # noqa: E402
from workflow_state import WorkflowError  # noqa: E402
from workflow_process import ProcessCleanupError  # noqa: E402


PRIVATE_OUTPUT_KEYS = {
    "combined_evidence",
    "done_criteria",
    "decisions",
    "final_evidence",
    "issue_evidence",
    "goal",
    "open_risks",
    "promotion_evidence",
    "regression_oracle_evidence",
    "review",
    "validation",
}


def runtime_session_identity() -> str:
    value = native_session_id()
    if not isinstance(value, str) or not value.strip():
        raise ExecutionError(
            "SESSION_ID_UNAVAILABLE", "native session identity is required for worker commands"
        )
    return value



def optional_object_json(value: str, label: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", f"{label} must be a JSON object or null"
        ) from exc
    if parsed is not None and not isinstance(parsed, dict):
        raise ExecutionError(
            "EXECUTION_STATE_INVALID", f"{label} must be a JSON object or null"
        )
    return parsed


def public_result(value: Any) -> Any:
    """Remove task/evidence bodies from command output while preserving identities."""

    if isinstance(value, dict):
        return {
            key: public_result(item)
            for key, item in value.items()
            if key not in PRIVATE_OUTPUT_KEYS
        }
    if isinstance(value, list):
        return [public_result(item) for item in value]
    return value


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    sub = value.add_subparsers(dest="command", required=True)

    for name in ("factory-activate", "factory-queue-inputs", "factory-publish-inputs", "factory-advance-epoch", "factory-revise-program", "factory-rebind-candidate",
                 "factory-evidence-prepare", "factory-evidence-adopt",
                 "composition-prepare", "composition-validate", "composition-retire", "composition-finalize", "composition-supersede-helper"):
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument("--run-dir", type=Path, required=True)
        if name == "factory-activate":
            command.add_argument("--expected-policy", required=True)
        elif name == "factory-evidence-adopt":
            command.add_argument("--transaction", required=True)
            command.add_argument("--operation-id", required=True)
            command.add_argument("--message", required=True)
        elif name.startswith("factory-"):
            command.add_argument("--expected-epoch", required=True)
            if name == "factory-evidence-prepare":
                command.add_argument("--candidate", type=Path, required=True)
            if name in {"factory-queue-inputs", "factory-publish-inputs"}:
                command.add_argument("--proposal", type=Path, required=True)
            if name == "factory-rebind-candidate":
                command.add_argument("--execution", required=True)
            if name == "factory-revise-program":
                command.add_argument("--candidate", type=Path, required=True)
                command.add_argument("--review", type=Path, required=True)
        else:
            command.add_argument("--execution", required=True)
            if name == "composition-prepare":
                command.add_argument("--expected-outer-head", required=True)
            elif name == "composition-retire":
                command.add_argument("--reference", required=True)
                command.add_argument("--dispatch-id", required=True)
            elif name == "composition-supersede-helper":
                command.add_argument("--reference", required=True)
                command.add_argument("--repair-execution", required=True)
                command.add_argument("--dispatch-id", required=True)
                command.add_argument("--helper-review", type=Path, required=True)
                command.add_argument("--evidence", type=Path, required=True)
            elif name == "composition-finalize":
                command.add_argument("--evidence", required=True)
                command.add_argument("--message", required=True)

    for name in ("phase-register", "phase-read", "phase-checkpoint", "phase-upgrade"):
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument("--run-dir", type=Path, required=True)
        command.add_argument("--execution", required=True)
        if name == "phase-register":
            command.add_argument("--objective-sha256", required=True)
        if name == "phase-upgrade":
            command.add_argument("--expected-checkpoint-sha256", required=True)
            command.add_argument("--expected-coordinator-sha256", required=True)
            command.add_argument("--helper-review", type=Path, required=True)
        if name == "phase-checkpoint":
            command.add_argument("--state", type=Path, required=True)
            command.add_argument("--fingerprints", type=Path, required=True)
            command.add_argument("--expected-sha256", required=True)

    for name in ("steering-inputs", "steering-ready", "planning-check"):
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument("--run-dir", type=Path, required=True)
        command.add_argument("--execution", required=True)
        command.add_argument("--plan", type=Path)
        if name == "steering-ready":
            command.add_argument("--inputs-sha256", required=True)
    isolation = sub.add_parser("validation-isolation-review", allow_abbrev=False)
    isolation.add_argument("--run-dir", type=Path, required=True)
    isolation.add_argument("--execution", required=True)
    isolation.add_argument("--review", type=Path, required=True)
    for name in ("corrections-pause", "corrections-resume"):
        command = sub.add_parser(name, allow_abbrev=False)
        command.add_argument("--run-dir", type=Path, required=True)
    diagnostics = sub.add_parser("diagnostic-admit", allow_abbrev=False)
    diagnostics.add_argument("--run-dir", type=Path, required=True)
    diagnostics.add_argument("--event", type=Path, required=True)
    diagnostics.add_argument("--questions", type=Path, required=True)
    result_check = sub.add_parser("check-result", allow_abbrev=False)
    result_check.add_argument("--assignment", type=Path, required=True)
    result_check.add_argument("--result", type=Path, required=True)

    specs = sub.add_parser("prepare-specs", allow_abbrev=False)
    specs.add_argument("--run-dir", type=Path, required=True)
    specs.add_argument("--project-root", type=Path, required=True)
    specs.add_argument("--execution", required=True)

    prepare = sub.add_parser("prepare", allow_abbrev=False)
    prepare.add_argument("--run-dir", type=Path, required=True)
    prepare.add_argument("--project-root", type=Path, required=True)
    prepare.add_argument("--execution", required=True)
    prepare.add_argument("--plan", type=Path, required=True)
    prepare.add_argument("--capacity", type=int, default=None)

    tdd = sub.add_parser("seal-tdd", allow_abbrev=False)
    tdd.add_argument("--run-dir", type=Path, required=True)
    tdd.add_argument("--execution", required=True)
    tdd.add_argument("--message", required=True)

    revision = sub.add_parser("prepare-design-revision", allow_abbrev=False)
    revision.add_argument("--run-dir", type=Path, required=True)
    revision.add_argument("--execution", required=True)
    revision.add_argument("--classification-id", required=True)
    revision.add_argument("--dispatch-id", required=True)
    revision.add_argument("--termination", type=Path, action="append", required=True)

    revision_seal = sub.add_parser("seal-design-revision", allow_abbrev=False)
    revision_seal.add_argument("--run-dir", type=Path, required=True)
    revision_seal.add_argument("--execution", required=True)
    revision_seal.add_argument("--revision-id", required=True)
    revision_seal.add_argument("--publication-operation-id", required=True)
    revision_seal.add_argument("--message", required=True)

    test_revision = sub.add_parser("prepare-test-revision", allow_abbrev=False)
    test_revision.add_argument("--run-dir", type=Path, required=True)
    test_revision.add_argument("--execution", required=True)
    test_revision.add_argument("--classification-id", required=True)
    test_revision.add_argument("--dispatch-id", required=True)
    test_revision.add_argument("--termination", type=Path, action="append", required=True)
    test_revision.add_argument("--file", action="append", required=True)
    test_revision.add_argument("--helper-review", type=Path)

    test_seal = sub.add_parser("seal-test-revision", allow_abbrev=False)
    test_seal.add_argument("--run-dir", type=Path, required=True)
    test_seal.add_argument("--execution", required=True)
    test_seal.add_argument("--revision-id", required=True)
    test_seal.add_argument("--review", type=Path, required=True)
    test_seal.add_argument("--message", required=True)

    completed_test = sub.add_parser("prepare-completed-test-revision", allow_abbrev=False)
    completed_test.add_argument("--run-dir", type=Path, required=True)
    completed_test.add_argument("--execution", required=True)
    completed_test.add_argument("--classification-id", required=True)
    completed_test.add_argument("--dispatch-id", required=True)
    completed_test.add_argument("--composition-reference", required=True)
    completed_test.add_argument("--declaration", type=Path, required=True)

    completed_pin = sub.add_parser("prepare-completed-test-pin-revision", allow_abbrev=False)
    completed_pin.add_argument("--run-dir", type=Path, required=True)
    completed_pin.add_argument("--execution", required=True)
    completed_pin.add_argument("--classification-id", required=True)
    completed_pin.add_argument("--dispatch-id", required=True)
    completed_pin.add_argument("--declaration", type=Path, required=True)

    completed_observe = sub.add_parser("observe-completed-test-revision", allow_abbrev=False)
    completed_observe.add_argument("--run-dir", type=Path, required=True)
    completed_observe.add_argument("--execution", required=True)

    completed_seal = sub.add_parser("seal-completed-test-revision", allow_abbrev=False)
    completed_seal.add_argument("--run-dir", type=Path, required=True)
    completed_seal.add_argument("--execution", required=True)
    completed_seal.add_argument("--revision-id", required=True)
    completed_seal.add_argument("--review", type=Path, required=True)
    completed_seal.add_argument("--message", required=True)

    validation_revision = sub.add_parser("prepare-validation-revision", allow_abbrev=False)
    validation_revision.add_argument("--run-dir", type=Path, required=True)
    validation_revision.add_argument("--execution", required=True)
    validation_revision.add_argument("--classification-id", required=True)
    validation_revision.add_argument("--dispatch-id", required=True)
    validation_revision.add_argument("--termination", type=Path, action="append", required=True)
    validation_revision.add_argument("--formatter", type=Path, required=True)
    validation_revision.add_argument("--helper-review", type=Path)

    validation_seal = sub.add_parser("seal-validation-revision", allow_abbrev=False)
    validation_seal.add_argument("--run-dir", type=Path, required=True)
    validation_seal.add_argument("--execution", required=True)
    validation_seal.add_argument("--revision-id", required=True)
    validation_seal.add_argument("--review", type=Path, required=True)
    validation_seal.add_argument("--message", required=True)

    baseline_revision = sub.add_parser("prepare-baseline-revision", allow_abbrev=False)
    baseline_revision.add_argument("--run-dir", type=Path, required=True)
    baseline_revision.add_argument("--execution", required=True)
    baseline_revision.add_argument("--classification-id", required=True)
    baseline_revision.add_argument("--dispatch-id", required=True)
    baseline_revision.add_argument("--formatter", type=Path, required=True)
    baseline_seal = sub.add_parser("seal-baseline-revision", allow_abbrev=False)
    baseline_seal.add_argument("--run-dir", type=Path, required=True)
    baseline_seal.add_argument("--execution", required=True)
    baseline_seal.add_argument("--revision-id", required=True)
    baseline_seal.add_argument("--review", type=Path, required=True)
    baseline_seal.add_argument("--message", required=True)

    source_revision = sub.add_parser("prepare-source-revision", allow_abbrev=False)
    source_revision.add_argument("--run-dir", type=Path, required=True)
    source_revision.add_argument("--execution", required=True)
    source_revision.add_argument("--classification-id", required=True)
    source_revision.add_argument("--dispatch-id", required=True)
    source_revision.add_argument("--termination", type=Path, action="append", required=True)
    source_revision.add_argument("--declaration", type=Path, required=True)
    source_revision.add_argument("--helper-review", type=Path)

    pending_helpers = sub.add_parser("adopt-pending-source-helpers", allow_abbrev=False)
    pending_helpers.add_argument("--run-dir", type=Path, required=True)
    pending_helpers.add_argument("--execution", required=True)
    pending_helpers.add_argument("--classification-id", required=True)
    pending_helpers.add_argument("--dispatch-id", required=True)

    amendment = sub.add_parser("amend-prepared-source", allow_abbrev=False)
    amendment.add_argument("--run-dir", type=Path, required=True)
    amendment.add_argument("--execution", required=True)
    amendment.add_argument("--classification-id", required=True)
    amendment.add_argument("--dispatch-id", required=True)

    source_seal = sub.add_parser("seal-source-revision", allow_abbrev=False)
    source_seal.add_argument("--run-dir", type=Path, required=True)
    source_seal.add_argument("--execution", required=True)
    source_seal.add_argument("--revision-id", required=True)
    source_seal.add_argument("--operation-id", required=True)
    source_seal.add_argument("--review", type=Path, required=True)
    source_seal.add_argument("--message", required=True)

    source_bind = sub.add_parser("bind-source-verification", allow_abbrev=False)
    source_bind.add_argument("--run-dir", type=Path, required=True)
    source_bind.add_argument("--execution", required=True)
    source_bind.add_argument("--dispatch-id", required=True)
    source_bind.add_argument("--wave", required=True)
    source_bind.add_argument("--task", required=True)
    source_bind.add_argument("--review", type=Path, required=True)

    wave = sub.add_parser("wave-prepare", allow_abbrev=False)
    wave.add_argument("--run-dir", type=Path, required=True)
    wave.add_argument("--execution", required=True)
    wave.add_argument("--wave", required=True)

    batch = sub.add_parser("wave-refill", allow_abbrev=False)
    batch.add_argument("--run-dir", type=Path, required=True)
    batch.add_argument("--execution", required=True)
    batch.add_argument("--wave", required=True)

    reconciliation = sub.add_parser("worker-reconcile", allow_abbrev=False)
    for name in ("execution", "wave", "task"):
        reconciliation.add_argument("--" + name, required=True)
    reconciliation.add_argument("--run-dir", type=Path, required=True)
    reconciliation.add_argument("--termination", type=Path, required=True)

    accept = sub.add_parser("task-accept", allow_abbrev=False)
    accept.add_argument("--assignment", type=Path, required=True)
    resolve = sub.add_parser("acceptance-resolve", allow_abbrev=False)
    resolve.add_argument("--run-dir", type=Path, required=True)
    resolve.add_argument("--candidate", type=Path, required=True)
    resolve.add_argument("--criterion", action="append")
    resolve.add_argument("--repair-dispatch", type=Path)

    for command in ("runtime-acquire", "runtime-verify", "runtime-release"):
        resource = sub.add_parser(command, allow_abbrev=False)
        resource.add_argument("--assignment", type=Path, required=True)
        resource.add_argument("--resource", required=True)
        if command == "runtime-release":
            resource.add_argument("--termination", type=Path)

    admission = sub.add_parser("task-admit", allow_abbrev=False)
    admission.add_argument("--run-dir", type=Path, required=True)
    admission.add_argument("--execution", required=True)
    admission.add_argument("--wave", required=True)
    admission.add_argument("--task", required=True)
    admission.add_argument("--termination", type=Path, required=True)

    replan = sub.add_parser("replan-future", allow_abbrev=False)
    replan.add_argument("--run-dir", type=Path, required=True)
    replan.add_argument("--execution", required=True)
    replan.add_argument("--plan", type=Path, required=True)
    replan.add_argument("--capacity", type=int, default=None)

    task_start = sub.add_parser("task-start", allow_abbrev=False)
    task_start.add_argument("--run-dir", type=Path, required=True)
    task_start.add_argument("--execution", required=True)
    task_start.add_argument("--wave", required=True)
    task_start.add_argument("--task", required=True)
    task_start.add_argument("--assignment-digest", required=True)
    task_start.add_argument("--scope-cwd", type=Path, required=True)

    task_arm = sub.add_parser("task-arm", allow_abbrev=False)
    task_arm.add_argument("--run-dir", type=Path, required=True)
    task_arm.add_argument("--execution", required=True)
    task_arm.add_argument("--wave", required=True)
    task_arm.add_argument("--task", required=True)
    task_arm.add_argument("--assignment-digest", required=True)
    task_arm.add_argument("--next-session-sha256")

    task_requeue = sub.add_parser("task-requeue", allow_abbrev=False)
    task_requeue.add_argument("--run-dir", type=Path, required=True)
    task_requeue.add_argument("--execution", required=True)
    task_requeue.add_argument("--wave", required=True)
    task_requeue.add_argument("--task", required=True)
    task_requeue.add_argument("--assignment-digest", required=True)
    task_requeue.add_argument("--expected-dispatched-at", required=True)
    task_requeue.add_argument("--confirmed-stopped", action="store_true")
    task_requeue.add_argument("--termination", type=Path)

    task_heartbeat = sub.add_parser("task-heartbeat", allow_abbrev=False)
    task_heartbeat.add_argument("--run-dir", type=Path, required=True)
    task_heartbeat.add_argument("--execution", required=True)
    task_heartbeat.add_argument("--wave", required=True)
    task_heartbeat.add_argument("--task", required=True)
    task_heartbeat.add_argument("--assignment-digest", required=True)
    task_heartbeat.add_argument("--phase", required=True)

    task_watch = sub.add_parser("task-watch", allow_abbrev=False)
    task_watch.add_argument("--run-dir", type=Path, required=True)
    task_watch.add_argument("--execution", required=True)
    task_watch.add_argument("--wave", required=True)
    task_watch.add_argument("--task", required=True)
    task_watch.add_argument("--assignment-digest", required=True)

    approval = sub.add_parser("authorize-recovery", allow_abbrev=False)
    approval.add_argument("--run-dir", type=Path, required=True)
    approval.add_argument("--execution", required=True)
    approval.add_argument("--wave", required=True)
    approval.add_argument("--task", required=True)
    approval.add_argument("--termination", type=Path, required=True)
    approval.add_argument("--next-session-sha256", required=True)

    for name in ("prelaunch-context", "authorize-prelaunch-upgrade"):
        prelaunch = sub.add_parser(name, allow_abbrev=False)
        prelaunch.add_argument("--run-dir", type=Path, required=True)
        prelaunch.add_argument("--execution", required=True)
        prelaunch.add_argument("--wave", required=True)
        prelaunch.add_argument("--task", required=True)
        if name == "authorize-prelaunch-upgrade":
            prelaunch.add_argument("--review", type=Path, required=True)

    support_recovery = sub.add_parser("authorize-support-recovery", allow_abbrev=False)
    support_recovery.add_argument("--run-dir", type=Path, required=True)
    support_recovery.add_argument("--execution", required=True)
    support_recovery.add_argument("--wave", required=True)
    support_recovery.add_argument("--task", required=True)
    support_recovery.add_argument("--termination", type=Path, required=True)
    support_recovery.add_argument("--review", type=Path, required=True)
    support_recovery.add_argument("--next-session-sha256", required=True)
    helper_cohort = sub.add_parser("adopt-helper-cohort", allow_abbrev=False)
    helper_cohort.add_argument("--run-dir", type=Path, required=True)
    helper_cohort.add_argument("--manifest", type=Path, required=True)

    task_recover = sub.add_parser("task-recover", allow_abbrev=False)
    task_recover.add_argument("--run-dir", type=Path, required=True)
    task_recover.add_argument("--execution", required=True)
    task_recover.add_argument("--wave", required=True)
    task_recover.add_argument("--task", required=True)
    task_recover.add_argument("--scope-cwd", type=Path, required=True)
    task_recover.add_argument("--expected-attempt", type=int, required=True)
    task_recover.add_argument("--confirmed-stopped", action="store_true")

    task_finish = sub.add_parser("task-finish", allow_abbrev=False)
    task_finish.add_argument("--run-dir", type=Path, required=True)
    task_finish.add_argument("--termination", type=Path, required=True)
    task_finish.add_argument("--execution", required=True)
    task_finish.add_argument("--wave", required=True)
    task_finish.add_argument("--task", required=True)
    task_finish.add_argument("--receipt", type=Path, required=True)
    task_finish.add_argument("--message", default="")
    task_finish.add_argument("--oracle-evidence-json", default="null")

    ingest = sub.add_parser("task-result", allow_abbrev=False)
    ingest.add_argument("--run-dir", type=Path, required=True)
    ingest.add_argument("--execution", required=True)
    ingest.add_argument("--wave", required=True)
    ingest.add_argument("--task", required=True)
    ingest.add_argument("--result", type=Path, required=True)
    ingest.add_argument("--termination", type=Path, required=True)

    integrate = sub.add_parser("wave-integrate", allow_abbrev=False)
    integrate.add_argument("--run-dir", type=Path, required=True)
    integrate.add_argument("--execution", required=True)
    integrate.add_argument("--wave", required=True)

    complete = sub.add_parser("wave-complete", allow_abbrev=False)
    complete.add_argument("--run-dir", type=Path, required=True)
    complete.add_argument("--execution", required=True)
    complete.add_argument("--wave", required=True)
    complete.add_argument("--receipt", type=Path, required=True)

    validation = sub.add_parser("validate-target", allow_abbrev=False)
    validation.add_argument("--run-dir", type=Path, required=True)
    validation.add_argument("--execution", required=True)
    validation.add_argument("--wave", required=True)
    validation.add_argument("--task", default=None)

    policy = sub.add_parser("configure-policy", allow_abbrev=False)
    policy.add_argument("--run-dir", type=Path, required=True)
    policy.add_argument("--worker-limit", type=int, default=None)
    policy.add_argument("--wave-task-limit", type=int, default=None)
    policy.add_argument("--worker-worktree-limit", type=int, default=None)
    policy.add_argument("--min-available-memory-gib", type=float, default=None)

    revision = sub.add_parser("revise-policy", allow_abbrev=False)
    revision.add_argument("--run-dir", type=Path, required=True)
    revision.add_argument("--expected-sha256", required=True)
    revision.add_argument("--max-parallel-workers", type=int, required=True)
    revision.add_argument("--wave-task-limit", type=int, default=None)
    revision.add_argument("--worker-worktree-limit", type=int, default=None)
    revision.add_argument("--min-available-memory-gib", type=float, default=None)

    shared_upgrade = sub.add_parser("upgrade-capacity-registry", allow_abbrev=False)
    shared_upgrade.add_argument("--run-dir", type=Path, required=True)
    shared_upgrade.add_argument("--expected-sha256", required=True)

    retire_preparation = sub.add_parser("retire-unadmitted-preparation", allow_abbrev=False)
    retire_preparation.add_argument("--run-dir", type=Path, required=True)
    retire_preparation.add_argument("--execution", required=True)
    retire_preparation.add_argument("--expected-base-sha256", required=True)

    capacity = sub.add_parser("observe-capacity", allow_abbrev=False)
    capacity.add_argument("--run-dir", type=Path, required=True)
    capacity.add_argument("--native-slots", type=int, default=None)
    capacity.add_argument("--evidence", required=True)

    failed = sub.add_parser("wave-fail", allow_abbrev=False)
    failed.add_argument("--run-dir", type=Path, required=True)
    failed.add_argument("--execution", required=True)
    failed.add_argument("--wave", required=True)
    failed.add_argument("--classification", required=True)
    failed.add_argument("--dispatch", required=True)
    failed.add_argument("--evidence", required=True)

    candidate = sub.add_parser("validate-candidate", allow_abbrev=False)
    candidate.add_argument("--run-dir", type=Path, required=True)
    candidate.add_argument("--execution", required=True)

    recover_validation = sub.add_parser("reconcile-validation", allow_abbrev=False)
    recover_validation.add_argument("--run-dir", type=Path, required=True)
    recover_validation.add_argument("--execution", required=True)
    recover_validation.add_argument("--operation", required=True)
    recover_validation.add_argument("--evidence", type=Path, required=True)
    recover_validation.add_argument("--helper-review", type=Path, required=True)

    checkpoint = sub.add_parser("checkpoint-authoring", allow_abbrev=False)
    checkpoint.add_argument("--run-dir", type=Path, required=True)
    checkpoint.add_argument("--execution", required=True)
    checkpoint.add_argument("--operation-id", required=True)
    checkpoint.add_argument("--message", required=True)

    seal = sub.add_parser("seal-feature", allow_abbrev=False)
    seal.add_argument("--run-dir", type=Path, required=True)
    seal.add_argument("--execution", required=True)
    seal.add_argument("--evidence", required=True)
    seal.add_argument("--message", required=True)
    seal.add_argument("--issue-evidence", type=Path)

    promote = sub.add_parser("promote", allow_abbrev=False)
    promote.add_argument("--run-dir", type=Path, required=True)
    promote.add_argument("--execution", required=True)
    promote.add_argument("--evidence", required=True)

    release = sub.add_parser("release-outer-lease", allow_abbrev=False)
    release.add_argument("--run-dir", type=Path, required=True)
    release.add_argument("--project-root", type=Path, required=True)
    release.add_argument("--promoted-head", required=True)
    release.add_argument("--final-alignment", required=True)
    release.add_argument("--uat", required=True)
    release.add_argument("--docs", required=True)

    complete_outer = sub.add_parser("complete-outer-integration", allow_abbrev=False)
    complete_outer.add_argument("--run-dir", type=Path, required=True)
    complete_outer.add_argument("--project-root", type=Path, required=True)

    dispatch = sub.add_parser("dispatch-status", allow_abbrev=False)
    dispatch.add_argument("--run-dir", type=Path, required=True)

    authoring = sub.add_parser("observe-initial-tdd-authoring", allow_abbrev=False)
    authoring.add_argument("--run-dir", type=Path, required=True)
    authoring.add_argument("--execution", required=True)

    status = sub.add_parser("status", allow_abbrev=False)
    status.add_argument("--run-dir", type=Path, required=True)
    status.add_argument("--execution", required=True)
    return value


def execute(args: argparse.Namespace) -> Any:
    from workflow_state import lock
    if args.command == "observe-capacity":
        # An authenticated observation must remain refreshable during a long
        # lifecycle transition. It grants no dispatch or reservation authority.
        from workflow_capacity import observe
        return observe(args.run_dir, native_slots=args.native_slots,
                       evidence=args.evidence, session=runtime_session_identity())
    if args.command == "observe-initial-tdd-authoring":
        from workflow_tdd_authoring import observe
        return observe(args.run_dir, args.execution, session=runtime_session_identity())
    if args.command == "dispatch-status":
        # The observational owner authenticates and takes only existing shared
        # nonblocking locks. The ordinary wrapper would create an exclusive lock.
        from workflow_dispatch_status import dispatch_status
        return dispatch_status(args.run_dir, session=runtime_session_identity())
    if args.command in {"validate-target", "validate-candidate", "reconcile-validation", "task-accept",
                        "acceptance-resolve", "composition-validate", "task-start", "task-heartbeat", "task-recover", "wave-complete"}:
        # Producer owns short admission/publication locks; evaluators must not
        # block independent worker heartbeats behind the outer CLI lock.
        # Worker liveness and recovery own acquisition-only waiting at their serialized entry.
        return _execute(args)
    if hasattr(args, "run_dir"):
        with lock(args.run_dir.parent):
            return _execute(args)
    return _execute(args)


def _execute(args: argparse.Namespace) -> Any:
    from workflow_objectives import authorize_coordinator
    if args.command == "check-result":
        from workflow_worker_contract import load_assignment, result_feedback
        from workflow_state import read
        assignment = load_assignment(args.assignment)
        return {**result_feedback(read(args.result), assignment), "read_only": True}
    session = runtime_session_identity()
    if args.command == "task-accept":
        from workflow_task_acceptance import produce
        return produce(args.assignment, session)
    if args.command == "acceptance-resolve":
        from workflow_task_acceptance import resolve
        return resolve(args.run_dir, args.candidate, session, args.criterion, args.repair_dispatch)
    if args.command.startswith("runtime-"):
        import workflow_resources
        from agent_runtime import agent_home
        action = getattr(workflow_resources, args.command.removeprefix("runtime-"))
        options = {"termination": args.termination} if args.command == "runtime-release" else {}
        return action(agent_home(), args.assignment, args.resource, session, **options)
    worker_actions = {"task-start", "task-heartbeat", "task-recover"}
    if args.command not in worker_actions | {"status", "task-watch"}:
        coordinator_run, _ = authorize_coordinator(args.run_dir, session)
    if args.command.startswith("factory-"):
        import workflow_factory
        from workflow_state import read
        if args.command == "factory-activate":
            return workflow_factory.activate(args.run_dir, expected_policy=args.expected_policy, session=session)
        if args.command == "factory-evidence-prepare":
            from workflow_factory_evidence import prepare
            return prepare(args.run_dir, read(args.candidate), expected_epoch=args.expected_epoch, session=session)
        if args.command == "factory-evidence-adopt":
            from workflow_factory_evidence import adopt
            return adopt(args.run_dir, args.transaction, args.operation_id, args.message, session=session)
        if args.command == "factory-queue-inputs":
            return workflow_factory.queue_change(args.run_dir, read(args.proposal), expected_epoch=args.expected_epoch, session=session)
        if args.command == "factory-publish-inputs":
            from workflow_factory_material import publish
            return publish(args.run_dir, read(args.proposal), expected_epoch=args.expected_epoch, session=session)
        if args.command == "factory-rebind-candidate":
            from workflow_factory_source import rebind_unallocated
            return rebind_unallocated(args.run_dir, args.execution, expected_epoch=args.expected_epoch, session=session)
        if args.command == "factory-revise-program":
            from workflow_program_revision import revise
            return revise(args.run_dir, read(args.candidate), read(args.review), expected_epoch=args.expected_epoch, session=session)
        return workflow_factory.advance(args.run_dir, expected_epoch=args.expected_epoch, session=session)
    if args.command.startswith("composition-"):
        import workflow_composition
        if args.command == "composition-supersede-helper":
            from workflow_composition_recovery import supersede
            return supersede(args.run_dir, args.execution, args.reference, args.repair_execution,
                             args.dispatch_id, args.helper_review, args.evidence, session=session)
        if args.command == "composition-finalize":
            from workflow_execution import finalize_candidate
            return finalize_candidate(args.run_dir, args.execution, args.evidence, args.message)
        if args.command == "composition-retire":
            return workflow_composition.retire(args.run_dir, args.execution,
                reference=args.reference, dispatch_id=args.dispatch_id, session=session)
        if args.command == "composition-prepare":
            return workflow_composition.prepare(args.run_dir, args.execution,
                expected_outer_head=args.expected_outer_head, session=session)
        return workflow_composition.validate(args.run_dir, args.execution, session=session)
    if args.command.startswith("phase-"):
        import workflow_phase
        from workflow_state import read, digest
        if args.command == "phase-upgrade":
            from workflow_phase_upgrade import adopt
            result = adopt(args.run_dir, args.execution,
                expected_checkpoint_sha256=args.expected_checkpoint_sha256,
                expected_coordinator_sha256=args.expected_coordinator_sha256,
                review_path=args.helper_review, session=session)
        elif args.command == "phase-register":
            result = workflow_phase.register(args.run_dir, args.execution,
                objective_sha256=args.objective_sha256, session=session)
        elif args.command == "phase-checkpoint":
            result = workflow_phase.publish(args.run_dir, args.execution, read(args.state),
                read(args.fingerprints), expected_sha256=args.expected_sha256, session=session)
        else:
            result = workflow_phase.current(args.run_dir, args.execution)
        return {"execution_id": args.execution, "phase_root": str(workflow_phase.root(args.run_dir, args.execution)),
                "state": result, "sha256": digest(result)}
    if args.command in {"corrections-pause", "corrections-resume"}:
        from workflow_corrections import pause
        from workflow_state import read
        if args.command == "corrections-pause" and read(args.run_dir / "current-state.json").get("status") != "paused":
            raise WorkflowError("CORRECTION_INVALID", "pause only after the coordinator records a user pause")
        pause(args.run_dir, args.command == "corrections-pause", session)
        from workflow_statistics import safe_record
        safe_record(args.run_dir, "pause" if args.command == "corrections-pause" else "resume")
        return {"status": "paused" if args.command == "corrections-pause" else "active"}
    if args.command in {"steering-inputs", "steering-ready", "planning-check"}:
        from workflow_readiness import inputs, issue, require
        if args.command == "steering-inputs":
            projection = inputs(args.run_dir, args.execution, args.plan)
            command = [sys.executable, "-B", str(Path(__file__).resolve()), "steering-ready", "--run-dir",
                       str(args.run_dir), "--execution", args.execution,
                       "--inputs-sha256", projection["inputs_sha256"]]
            if args.plan is not None:
                command += ["--plan", str(args.plan)]
            return {**projection, "ready_command": command,
                    "working_directory": coordinator_run["project_root"]}
        if args.command == "steering-ready":
            return issue(args.run_dir, args.execution, args.inputs_sha256, session, args.plan)
        return require(args.run_dir, args.execution, args.plan)
    if args.command == "validation-isolation-review":
        from workflow_validation_isolation import admit_review
        from workflow_state import read
        return admit_review(args.run_dir, args.execution, read(args.review), session=session)
    if args.command == "diagnostic-admit":
        from workflow_diagnostics import reserve
        from workflow_state import read
        # Current CLI hosts do not expose effective per-child tool restrictions.
        # The native adapter seam accepts a live observer only, never JSON claims.
        return reserve(args.run_dir, read(args.event), read(args.questions)["questions"],
                       session, remaining_seconds=300)
    if args.command == "task-result":
        from workflow_worker_results import ingest_result
        from workflow_state import read
        return ingest_result(args.run_dir, args.execution, args.wave, args.task,
                             read(args.result), args.termination, session)
    if args.command == "adopt-helper-cohort":
        from workflow_helper_cohort import adopt
        return adopt(args.run_dir, args.manifest, session)
    if args.command in {"prelaunch-context", "authorize-prelaunch-upgrade"}:
        import workflow_prelaunch
        if args.command == "prelaunch-context":
            return workflow_prelaunch.observe(args.run_dir, args.execution, args.wave, args.task, session)
        return workflow_prelaunch.authorize(args.run_dir, args.execution, args.wave, args.task, args.review, session)
    if args.command in {"authorize-recovery", "authorize-support-recovery"}:
        from agent_runtime import agent_home
        from workflow_reconcile import authorize_recovery
        from workflow_execution import assignment_path
        from workflow_worker_contract import prepare_launch_support, validate_launch_identity
        validate_launch_identity(
            assignment_path(args.run_dir, args.execution, args.wave, args.task),
            agent_home(), session, recovery=True,
        )
        if args.command == "authorize-support-recovery":
            from workflow_support_revision import authorize
            result = authorize(args.run_dir, args.execution, args.wave, args.task, args.review,
                               args.termination, args.next_session_sha256, session)
        else:
            result = authorize_recovery(args.run_dir, args.execution, args.wave, args.task,
                                        args.termination, session, args.next_session_sha256)
        if "launch" in result:
            prepare_launch_support(result["launch"])
        return result
    if args.command == "worker-reconcile":
        from workflow_reconcile import reconcile_worker
        return reconcile_worker(args.run_dir, args.execution, args.wave, args.task, args.termination, session)
    if args.command == "prepare":
        return prepare_execution(
            args.run_dir, args.project_root, args.execution, args.plan, args.capacity
        )
    if args.command == "prepare-specs":
        from workflow_execution import prepare_specifications
        return prepare_specifications(args.run_dir, args.project_root, args.execution)
    if args.command == "seal-tdd":
        return seal_tdd_base(args.run_dir, args.execution, args.message)
    if args.command == "prepare-design-revision":
        from workflow_revision import prepare_design_revision
        return prepare_design_revision(args.run_dir, args.execution, args.classification_id,
                                       args.dispatch_id, args.termination, session)
    if args.command == "seal-design-revision":
        from workflow_revision import seal_design_revision
        return seal_design_revision(args.run_dir, args.execution, args.revision_id,
                                    args.publication_operation_id, args.message, session)
    if args.command == "prepare-test-revision":
        from workflow_revision import prepare_test_revision
        return prepare_test_revision(args.run_dir, args.execution, args.classification_id,
                                     args.dispatch_id, args.termination, args.file, session,
                                     helper_review=args.helper_review)
    if args.command == "seal-test-revision":
        from workflow_revision import seal_test_revision
        return seal_test_revision(args.run_dir, args.execution, args.revision_id,
                                  args.review, args.message, session)
    if args.command == "prepare-completed-test-revision":
        from workflow_completed_test_revision import prepare_completed_test_revision
        return prepare_completed_test_revision(args.run_dir, args.execution, args.classification_id,
            args.dispatch_id, args.composition_reference, args.declaration, session)
    if args.command == "observe-completed-test-revision":
        from workflow_completed_test_revision import observe_completed_test_revision
        return observe_completed_test_revision(args.run_dir, args.execution)
    if args.command == "prepare-completed-test-pin-revision":
        from workflow_completed_test_revision import prepare_completed_test_pin_revision
        return prepare_completed_test_pin_revision(args.run_dir, args.execution, args.classification_id,
            args.dispatch_id, args.declaration, session)
    if args.command == "seal-completed-test-revision":
        from workflow_completed_test_revision import seal_completed_test_revision
        return seal_completed_test_revision(args.run_dir, args.execution, args.revision_id,
                                            args.review, args.message, session)
    if args.command == "prepare-validation-revision":
        from workflow_revision import prepare_validation_revision
        return prepare_validation_revision(args.run_dir, args.execution, args.classification_id,
                                           args.dispatch_id, args.termination, args.formatter, session,
                                           helper_review=args.helper_review)
    if args.command == "seal-validation-revision":
        from workflow_revision import seal_validation_revision
        return seal_validation_revision(args.run_dir, args.execution, args.revision_id,
                                        args.review, args.message, session)
    if args.command == "prepare-baseline-revision":
        from workflow_baseline_revision import prepare
        return prepare(args.run_dir, args.execution, args.classification_id,
                       args.dispatch_id, args.formatter, session)
    if args.command == "seal-baseline-revision":
        from workflow_baseline_revision import seal
        return seal(args.run_dir, args.execution, args.revision_id, args.review, args.message, session)
    if args.command == "prepare-source-revision":
        from workflow_revision import prepare_source_revision
        return prepare_source_revision(args.run_dir, args.execution, args.classification_id,
                                       args.dispatch_id, args.termination, args.declaration, session,
                                       helper_review=args.helper_review)
    if args.command == "seal-source-revision":
        from workflow_source_revision import seal_source_revision
        return seal_source_revision(args.run_dir, args.execution, args.revision_id,
                                    args.operation_id, args.review, args.message, session)
    if args.command == "adopt-pending-source-helpers":
        from workflow_pending_source import adopt_pending_source_helpers
        return adopt_pending_source_helpers(args.run_dir, args.execution, args.classification_id,
                                            args.dispatch_id, session)
    if args.command == "amend-prepared-source":
        from workflow_source_amendment import amend_prepared_source
        return amend_prepared_source(args.run_dir, args.execution, args.classification_id,
                                     args.dispatch_id, session)
    if args.command == "bind-source-verification":
        from workflow_source_obligations import bind_source_verification
        return bind_source_verification(args.run_dir, args.execution, args.dispatch_id,
                                        args.wave, args.task, args.review, session)
    if args.command == "wave-prepare":
        return prepare_wave(args.run_dir, args.execution, args.wave)
    if args.command == "wave-refill":
        return refill_wave(args.run_dir, args.execution, args.wave)
    if args.command == "task-admit":
        return admit_task(args.run_dir, args.execution, args.wave, args.task, args.termination)
    if args.command == "replan-future":
        return replan_future(args.run_dir, args.execution, args.plan, args.capacity)
    if args.command == "task-start":
        if args.scope_cwd.expanduser().resolve() != Path.cwd().resolve():
            raise ExecutionError(
                "WORKTREE_CONFLICT", "task-start must run from the assigned scope cwd"
            )
        return start_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.assignment_digest,
            runtime_session_identity(),
            args.scope_cwd,
        )
    if args.command == "task-arm":
        from agent_runtime import agent_home
        from workflow_execution import assignment_path
        from workflow_worker_contract import prepare_launch_support, validate_launch_identity
        validate_launch_identity(
            assignment_path(args.run_dir, args.execution, args.wave, args.task),
            agent_home(), session,
        )
        result = arm_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.assignment_digest,
            next_session_sha256=args.next_session_sha256,
        )
        prepare_launch_support(result["launch"])
        return result
    if args.command == "task-requeue":
        return requeue_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.assignment_digest,
            args.expected_dispatched_at,
            confirmed_stopped=args.confirmed_stopped,
            termination=args.termination,
        )
    if args.command == "task-heartbeat":
        return heartbeat_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.assignment_digest,
            args.phase,
            runtime_session_identity(),
            Path.cwd(),
        )
    if args.command == "task-watch":
        return watch_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.assignment_digest,
        )
    if args.command == "task-recover":
        if args.scope_cwd.expanduser().resolve() != Path.cwd().resolve():
            raise ExecutionError(
                "WORKTREE_CONFLICT", "task-recover must run from the assigned scope cwd"
            )
        return recover_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            runtime_session_identity(),
            args.scope_cwd,
            expected_attempt=args.expected_attempt,
            confirmed_stopped=args.confirmed_stopped,
        )
    if args.command == "task-finish":
        return finish_task(
            args.run_dir,
            args.execution,
            args.wave,
            args.task,
            args.receipt,
            args.message,
            termination=args.termination,
            session_identity=session,
            regression_oracle_evidence=optional_object_json(
                args.oracle_evidence_json, "oracle-evidence-json"
            ),
        )
    if args.command == "wave-integrate":
        return integrate_wave(args.run_dir, args.execution, args.wave)
    if args.command == "validate-target":
        from workflow_validation import produce
        return produce(args.run_dir, args.execution, args.wave, args.task, session=session)
    if args.command == "validate-candidate":
        from workflow_validation import produce
        return produce(args.run_dir, args.execution, None, session=session)
    if args.command == "reconcile-validation":
        from workflow_validation_recovery import reconcile
        return reconcile(args.run_dir, args.execution, args.operation, args.evidence, args.helper_review, session=session)
    if args.command == "checkpoint-authoring":
        from workflow_candidate import checkpoint
        return checkpoint(args.run_dir, args.execution, args.operation_id, args.message, session=session)
    if args.command == "configure-policy":
        from workflow_capacity import configure
        return configure(args.run_dir, args.worker_limit, args.wave_task_limit, args.worker_worktree_limit, session,
                         min_available_memory_gib=args.min_available_memory_gib)
    if args.command == "revise-policy":
        from workflow_capacity import revise_policy
        return revise_policy(args.run_dir, expected_sha256=args.expected_sha256,
                             worker_limit=args.max_parallel_workers, wave_task_limit=args.wave_task_limit,
                             worker_worktree_limit=args.worker_worktree_limit, session=session,
                             min_available_memory_gib=args.min_available_memory_gib)
    if args.command == "upgrade-capacity-registry":
        from workflow_projects import upgrade_capacity
        return upgrade_capacity(args.run_dir, args.expected_sha256, session)
    if args.command == "retire-unadmitted-preparation":
        from workflow_preparation import retire
        return retire(args.run_dir, args.execution, args.expected_base_sha256, session=session)
    if args.command == "wave-complete":
        return complete_wave(args.run_dir, args.execution, args.wave, args.receipt, session=session)
    if args.command == "wave-fail":
        return fail_wave(args.run_dir, args.execution, args.wave, args.classification, args.dispatch, args.evidence)
    if args.command == "seal-feature":
        from workflow_state import read
        issues = read(args.issue_evidence) if args.issue_evidence is not None else None
        return seal_feature(args.run_dir, args.execution, args.evidence, args.message, issues)
    if args.command == "promote":
        value = promote_feature(args.run_dir, args.execution, args.evidence)
        if value.get("owner") == "implement" and value.get("promotion_source") != "managed-local":
            from workflow_objectives import complete_run
            complete_run(args.run_dir, session)
        return value
    if args.command == "release-outer-lease":
        return release_outer_lease(
            args.run_dir,
            args.project_root,
            args.promoted_head,
            final_alignment=args.final_alignment,
            uat=args.uat,
            docs=args.docs,
        )
    if args.command == "complete-outer-integration":
        return complete_source_integration(args.run_dir, args.project_root)
    if args.command == "status":
        return describe_status(args.run_dir, args.execution)
    raise AssertionError(args.command)


def main() -> int:
    try:
        result = execute(parser().parse_args())
    except (ExecutionError, ExecutionInteropError, WorkflowError, ProcessCleanupError) as exc:
        code = getattr(exc, "code", "WORKTREE_CONFLICT")
        print(
            json.dumps(
                {"status": "pending" if code in {"STEERING_PENDING", "CONTEXT_PENDING"} else "error",
                 "code": code, "message": str(exc),
                 **({"next_recommended_skill": "sdlc-auto-steering" if code == "STEERING_PENDING"
                     else "sdlc-gather-context"} if code in {"STEERING_PENDING", "CONTEXT_PENDING"} else {})},
                sort_keys=True,
            )
        )
        return 1
    except OSError:
        print(json.dumps({
            "status": "error", "code": "ENVIRONMENT_BLOCKER",
            "message": "workflow operation could not access a required resource",
        }, sort_keys=True))
        return 1
    print(json.dumps({"status": "ok", "result": public_result(result)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
