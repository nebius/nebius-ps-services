#!/usr/bin/env python3
"""Stop hook that safely continues active Agentic SDLC runs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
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
_load_skill_support('sdlc-hook-state', __file__, 'sdlc-start/assets/hooks/stop_sdlc_continue.py')

from lib.sdlc_policy import continue_with, stop  # noqa: E402 — verified bootstrap precedes runtime imports
from lib.sdlc_state import (  # noqa: E402 — verified bootstrap precedes runtime imports
    append_jsonl,
    git_head,
    hash_state,
    is_inside,
    load_active_run,
    phase_state,
    phase_inventory,
    load_json,
    now_iso,
    resolve_path,
    write_json_atomic,
)


TERMINAL_STATUSES = {"complete", "completed", "paused", "blocked"}
RUN_STOP_STATUSES = TERMINAL_STATUSES | {"done", "cancelled", "cancelling"}
COORDINATOR_SKILL = "sdlc-start"
REVALIDATION_ROUTES = {
    "requirements": "sdlc-create-requirements",
    "design": "sdlc-create-design",
    "plan": "sdlc-create-plan",
    "execution_preparation": "sdlc-prepare-execution",
    "implementation": "sdlc-implement-plan",
    "validation": "sdlc-validate-codes",
    "tests": "sdlc-unit-tests",
    "evaluation": "sdlc-evaluate",
    "documentation": "sdlc-update-documents",
    "alignment": "align",
    "commit": "sdlc-commit",
}


def _normalize_skill_name(value: str) -> str:
    aliases = {
        "auto-steering": "sdlc-auto-steering",
        "classify-failure": "sdlc-classify-failure",
        "commit": "sdlc-commit",
        "create-design": "sdlc-create-design",
        "create-plan": "sdlc-create-plan",
        "prepare-execution": "sdlc-prepare-execution",
        "create-requirements": "sdlc-create-requirements",
        "evaluate": "sdlc-evaluate",
        "gather-context": "sdlc-gather-context",
        "gui-test": "sdlc-gui-test",
        "implement-plan": "sdlc-implement-plan",
        "merge-pr": "sdlc-merge-pr",
        "tdd": "sdlc-tdd",
        "diagnose": "troubleshoot",
        "troubleshoot": "troubleshoot",
        "tui-test": "sdlc-tui-test",
        "update-documents": "sdlc-update-documents",
        "uat-tests": "sdlc-uat-tests",
        "unit-tests": "sdlc-unit-tests",
        "validate-codes": "sdlc-validate-codes",
    }
    stripped = value.strip()
    return aliases.get(stripped, stripped)


def _promoted_revalidation_is_current(
    active: Any, coordinator: dict[str, Any], evidence: dict[str, Any]
) -> bool:
    promoted = coordinator.get("promoted_head")
    project_value = coordinator.get("project_root")
    selected_value = coordinator.get("selected_project_root")
    integration_value = coordinator.get("integration_worktree")
    integration_branch = coordinator.get("integration_branch")
    base_branch = coordinator.get("base_branch")
    if (
        coordinator.get("status") != "done"
        or coordinator.get("cleanup_retained") != []
        or not isinstance(promoted, str)
        or coordinator.get("integration_head") != promoted
        or evidence.get("integration_commit") != promoted
        or not isinstance(project_value, str)
        or not isinstance(selected_value, str)
        or not isinstance(integration_value, str)
        or not isinstance(integration_branch, str)
        or not integration_branch
        or not isinstance(base_branch, str)
        or not base_branch
    ):
        return False
    raw_project = Path(project_value)
    raw_selected = Path(selected_value)
    raw_integration = Path(integration_value)
    if (
        not raw_project.is_absolute()
        or not raw_selected.is_absolute()
        or not raw_integration.is_absolute()
        or raw_project.is_symlink()
        or raw_selected.is_symlink()
    ):
        return False
    project = resolve_path(raw_project)
    selected = resolve_path(raw_selected)
    integration = resolve_path(raw_integration)
    if (
        project != resolve_path(active.project_root)
        or not is_inside(selected, project)
        or not is_inside(integration, active.run_dir)
        or raw_integration.exists()
        or raw_integration.is_symlink()
        or git_head(project) != promoted
    ):
        return False
    try:
        status = subprocess.run(
            [
                "git",
                "-C",
                str(project),
                "status",
                "--porcelain=v1",
                "--untracked-files=normal",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        current_branch = subprocess.run(
            ["git", "-C", str(project), "branch", "--show-current"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        branch = subprocess.run(
            [
                "git",
                "-C",
                str(project),
                "show-ref",
                "--verify",
                "--quiet",
                f"refs/heads/{integration_branch}",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return (
        status.returncode == 0
        and not status.stdout
        and current_branch.returncode == 0
        and current_branch.stdout.strip() == base_branch
        and branch.returncode == 1
    )


def _continue_normally() -> dict[str, Any]:
    return {"continue": True}


def _uat_failed_addressable(current_state: dict[str, Any]) -> bool:
    status = str(current_state.get("uat_status") or "").lower()
    failure = str(
        current_state.get("failure_classification")
        or current_state.get("blocked_reason")
        or ""
    ).lower()
    return status in {"fail", "failed"} and any(
        token in failure
        for token in ("design", "implementation", "test", "environment")
    )


def _inherited_invalidation_reason(
    run_dir: Path, execution_id: str, classification: dict[str, Any]
) -> str | None:
    references = classification.get("inherited_invalidations")
    invalidates = classification.get("invalidates")
    if not isinstance(references, list) or not isinstance(invalidates, list):
        return "Agentic SDLC inherited invalidation lineage is missing."
    for reference in references:
        if (
            not isinstance(reference, dict)
            or set(reference) != {"event_id", "classification_id", "surface"}
            or any(
                not isinstance(reference.get(key), str)
                or re.fullmatch(r"[0-9a-f]{64}", reference[key]) is None
                for key in ("event_id", "classification_id")
            )
            or not isinstance(reference["surface"], str)
            or reference["surface"] not in REVALIDATION_ROUTES
            or reference["surface"] not in invalidates
        ):
            return "Agentic SDLC inherited invalidation reference is invalid."
        path = run_dir / "repairs" / execution_id / "classifications" / f"{reference['classification_id']}.json"
        if not is_inside(path, run_dir) or path.is_symlink():
            return "Agentic SDLC inherited invalidation path is unsafe."
        try:
            source = load_json(path) or {}
        except (json.JSONDecodeError, OSError):
            return "Agentic SDLC inherited invalidation source is unreadable."
        unsigned = dict(source)
        identity = unsigned.pop("classification_id", None)
        calculated = hashlib.sha256(json.dumps(
            unsigned, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")).hexdigest()
        if (
            source.get("schema") != "agentic-sdlc/failure-classification-v2"
            or identity != reference["classification_id"] or calculated != identity
            or source.get("execution_id") != execution_id
            or source.get("event_id") != reference["event_id"]
            or not isinstance(source.get("invalidates"), list)
            or reference["surface"] not in source["invalidates"]
        ):
            return "Agentic SDLC inherited invalidation authority changed."
    return None


def _prerequisite_observation(active, execution_id):
    """Read the same bounded owner projection used by dispatch observation."""
    from agent_runtime import installed_skills_dir
    source = Path(__file__).resolve().parents[3]
    catalog = source if (source / "worktree/scripts/workflow_phase.py").is_file() else installed_skills_dir()
    helper = catalog / "worktree/scripts/workflow_phase.py"
    result = subprocess.run([sys.executable, "-B", str(helper), "--run-dir", str(active.run_dir),
                             "--execution", execution_id, "--prerequisite"],
                            capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError("prerequisite work projection is invalid")
    return json.loads(result.stdout)


def _repair_stop_reason(active, current_state: dict[str, Any]) -> str | None:
    pointer = current_state.get("repair")
    if pointer is None:
        return None
    if (
        not isinstance(pointer, dict)
        or pointer.get("schema") != "agentic-sdlc/repair-state-pointer-v1"
    ):
        return "Agentic SDLC repair pointer is malformed."
    control_value = pointer.get("control")
    event_value = pointer.get("failure_event")
    if not isinstance(control_value, str) or not isinstance(event_value, str):
        return "Agentic SDLC repair pointer is incomplete."
    control_path = resolve_path(control_value, active.run_dir)
    event_path = resolve_path(event_value, active.run_dir)
    if not is_inside(control_path, active.run_dir) or not is_inside(
        event_path, active.run_dir
    ):
        return "Agentic SDLC repair pointer escapes the private run."
    try:
        control = load_json(control_path) or {}
        event = load_json(event_path) or {}
    except (json.JSONDecodeError, OSError):
        return "Agentic SDLC repair state is unreadable."
    if (
        control.get("schema") != "agentic-sdlc/repair-control-v3"
        or event.get("schema") != "agentic-sdlc/failure-event-v2"
        or control.get("execution_id") != current_state.get("current_execution")
        or event.get("execution_id") != current_state.get("current_execution")
        or control.get("current_event_id") != event.get("event_id")
        or control.get("active_blocker", {}).get("blocker_key")
        != event.get("blocker_key")
    ):
        return "Agentic SDLC repair state identity is inconsistent."
    blocker = control["active_blocker"]
    status = str(control.get("status") or "")
    suspended = control.get("suspended_repairs")
    resumptions = control.get("resumptions")
    if (not isinstance(suspended, list) or len(suspended) > 4
            or not isinstance(resumptions, dict)
            or any(not isinstance(item, str) or re.fullmatch(r"[0-9a-f]{64}", item) is None
                   for item in [*suspended, *resumptions, *resumptions.values()])):
        return "Agentic SDLC repair continuation state is malformed."
    if suspended and status in {"resolved", "revalidation_required"}:
        return "Agentic SDLC still has a suspended repair; no terminal or revalidation bypass is allowed."
    for kind, identities, schema in (
        ("suspended", suspended, "agentic-sdlc/suspended-repair-v1"),
        ("resumptions", resumptions.values(), "agentic-sdlc/repair-resumption-v1"),
    ):
        for identity in identities:
            path = control_path.parent / kind / f"{identity}.json"
            if path.is_symlink() or path.parent.is_symlink():
                return "Agentic SDLC repair continuation evidence is symlinked."
            try:
                value = load_json(path) or {}
                actual = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()
            except (OSError, ValueError):
                return "Agentic SDLC repair continuation evidence is unreadable."
            if (actual != identity or value.get("schema") != schema
                    or value.get("execution_id") != control["execution_id"]):
                return "Agentic SDLC repair continuation evidence changed."
    from agent_runtime import REPAIR_POLICY_ID, REPAIR_ATTEMPTS_PER_ISSUE
    if control.get("repair_policy") != REPAIR_POLICY_ID:
        return "WORKFLOW_UPGRADE_REQUIRED: coordinator must adopt the current issue repair policy."
    if control.get("feature_dispatch_limit") is not None:
        return "Agentic SDLC repair policy is inconsistent."
    attempts = blocker.get("total_attempts")
    if type(attempts) is not int or attempts < 0 or attempts > REPAIR_ATTEMPTS_PER_ISSUE:
        return "Agentic SDLC issue attempt history is invalid."
    if attempts == REPAIR_ATTEMPTS_PER_ISSUE and status == "remediating" and not any(
        item.get("classification_id") == control.get("current_classification_id")
        and item.get("event_id") == event.get("event_id")
        and item.get("status") == "dispatched" and item.get("result") is None
        for item in blocker.get("attempts", []) if isinstance(item, dict)
    ):
        return "Agentic SDLC final issue dispatch has no active repair authority."
    if status in {"exhausted", "blocked_after_design_remediation", "blocked_feature_dispatch_limit",
                  "blocked_semantic_cycle", "blocked_missing_evidence", "unresolved"}:
        # The coordinator owns diagnosis or quiescent queue deferral. A hook may
        # request that continuation but cannot spend attempts or mutate the queue.
        return None
    next_skill = _normalize_skill_name(
        str(current_state.get("next_recommended_skill") or "")
    )
    revalidation = control.get("revalidation")
    invalidations = control.get("invalidations")
    requires_revalidation = isinstance(invalidations, list) and bool(invalidations)
    if status == "revalidation_required" or (
        status == "resolved" and requires_revalidation
    ):
        if not isinstance(revalidation, dict):
            return "Resolved repair is missing its authoritative revalidation cursor."
        required = revalidation.get("required")
        completed_ids = revalidation.get("completed_revalidation_ids")
        cursor = revalidation.get("cursor")
        if (
            revalidation.get("schema") != "agentic-sdlc/revalidation-cursor-v2"
            or revalidation.get("classification_id")
            != control.get("current_classification_id")
            or not isinstance(required, list)
            or not required
            or not isinstance(completed_ids, list)
            or not isinstance(cursor, int)
            or cursor < 0
            or cursor > len(required)
            or len(completed_ids) != cursor
        ):
            return "Agentic SDLC revalidation cursor is inconsistent."
        classification_id = revalidation.get("classification_id")
        classification_path = (
            active.run_dir
            / "repairs"
            / str(current_state.get("current_execution"))
            / "classifications"
            / f"{classification_id}.json"
        )
        try:
            classification = load_json(classification_path) or {}
        except (json.JSONDecodeError, OSError):
            return "Agentic SDLC revalidation classification is unreadable."
        unsigned_classification = dict(classification)
        recorded_classification_id = unsigned_classification.pop(
            "classification_id", None
        )
        calculated_classification_id = hashlib.sha256(
            json.dumps(
                unsigned_classification,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        invalidated_surfaces = classification.get("invalidates")
        if (
            classification.get("schema") != "agentic-sdlc/failure-classification-v2"
            or recorded_classification_id != classification_id
            or calculated_classification_id != classification_id
            or classification.get("execution_id") != current_state.get("current_execution")
            or classification.get("event_id") != event.get("event_id")
            or classification.get("blocker_key") != event.get("blocker_key")
            or not isinstance(invalidated_surfaces, list)
            or any(
                surface not in REVALIDATION_ROUTES for surface in invalidated_surfaces
            )
        ):
            return "Agentic SDLC revalidation classification is inconsistent."
        inherited_reason = _inherited_invalidation_reason(
            active.run_dir, str(current_state.get("current_execution")), classification
        )
        if inherited_reason:
            return inherited_reason
        expected_required = [
            {
                "surface": surface,
                "next_recommended_skill": REVALIDATION_ROUTES[surface],
            }
            for surface in invalidated_surfaces
        ]
        cursor_projection = {
            "schema": "agentic-sdlc/revalidation-cursor-v2",
            "classification_id": classification_id,
            "repair_dispatch_id": revalidation.get("repair_dispatch_id"),
            "required": expected_required,
        }
        cursor_id = hashlib.sha256(
            json.dumps(
                cursor_projection,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        attempts = control.get("active_blocker", {}).get("attempts")
        attempt = (
            next(
                (
                    item
                    for item in attempts
                    if isinstance(item, dict)
                    and item.get("dispatch_id")
                    == revalidation.get("repair_dispatch_id")
                ),
                None,
            )
            if isinstance(attempts, list)
            else None
        )
        if (
            required != expected_required
            or revalidation.get("cursor_id") != cursor_id
            or attempt is None
            or attempt.get("classification_id") != classification_id
            or attempt.get("status") != "completed"
            or attempt.get("result") != "succeeded"
        ):
            return "Agentic SDLC revalidation cursor is not repair-authorized."
        latest_evidence: dict[str, Any] | None = None
        for index, revalidation_id in enumerate(completed_ids):
            if not isinstance(revalidation_id, str) or not revalidation_id:
                return "Agentic SDLC revalidation identity is invalid."
            evidence_path = (
                active.run_dir
                / "repairs"
                / str(current_state.get("current_execution"))
                / "revalidations"
                / f"{revalidation_id}.json"
            )
            try:
                evidence = load_json(evidence_path) or {}
            except (json.JSONDecodeError, OSError):
                return "Agentic SDLC revalidation evidence is unreadable."
            unsigned_evidence = dict(evidence)
            recorded_id = unsigned_evidence.pop("revalidation_id", None)
            calculated_id = hashlib.sha256(
                json.dumps(
                    unsigned_evidence,
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                ).encode("utf-8")
            ).hexdigest()
            expected = required[index] if index < len(required) else {}
            reference = evidence.get("evidence_reference")
            evidence_digest = str(evidence.get("evidence_digest") or "").removeprefix(
                "sha256:"
            )
            if not isinstance(reference, str):
                return "Agentic SDLC revalidation evidence reference is invalid."
            source_path = resolve_path(reference, active.run_dir)
            try:
                source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
            except OSError:
                return "Agentic SDLC revalidation source evidence is unreadable."
            if (
                recorded_id != revalidation_id
                or calculated_id != revalidation_id
                or evidence.get("schema") != "agentic-sdlc/revalidation-evidence-v2"
                or evidence.get("execution_id") != current_state.get("current_execution")
                or evidence.get("event_id") != event.get("event_id")
                or evidence.get("classification_id")
                != control.get("current_classification_id")
                or evidence.get("cursor_id") != cursor_id
                or evidence.get("repair_dispatch_id")
                != revalidation.get("repair_dispatch_id")
                or evidence.get("blocker_key") != event.get("blocker_key")
                or evidence.get("surface") != expected.get("surface")
                or evidence.get("next_recommended_skill")
                != expected.get("next_recommended_skill")
                or not is_inside(source_path, active.run_dir / "evidence")
                or source_digest != evidence_digest
            ):
                return "Agentic SDLC revalidation evidence is inconsistent."
            try:
                gate_evidence = json.loads(source_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                return "Agentic SDLC gate evidence is unreadable."
            if (
                not isinstance(gate_evidence, dict)
                or gate_evidence.get("schema") != "agentic-sdlc/gate-evidence-v2"
                or gate_evidence.get("execution_id")
                != current_state.get("current_execution")
                or gate_evidence.get("surface") != evidence.get("surface")
                or gate_evidence.get("owner_skill")
                != evidence.get("next_recommended_skill")
                or gate_evidence.get("status") != "passed"
                or gate_evidence.get("integration_commit")
                != evidence.get("integration_commit")
                or gate_evidence.get("fingerprints") != evidence.get("fingerprints")
                or not isinstance(gate_evidence.get("evidence"), list)
                or not gate_evidence["evidence"]
            ):
                return "Agentic SDLC gate evidence is not a passing phase result."
            latest_evidence = evidence
        if latest_evidence is not None:
            coordinator_path = (
                active.run_dir
                / "execution"
                / str(current_state.get("current_execution"))
                / "coordinator.json"
            )
            try:
                coordinator = load_json(coordinator_path) or {}
            except (json.JSONDecodeError, OSError):
                return "Agentic SDLC execution coordinator is unreadable."
            integration_value = coordinator.get("integration_worktree")
            if coordinator.get("schema") != "workflow/execution-coordinator-v3":
                return "Agentic SDLC execution coordinator is inconsistent."
            fingerprint_ids = current_state.get("fingerprint_ids")
            current_fingerprints: dict[str, str] = {}
            if isinstance(fingerprint_ids, list):
                for identifier in fingerprint_ids:
                    if isinstance(identifier, str) and ":" in identifier:
                        name, value = identifier.split(":", 1)
                        current_fingerprints[name] = value
            commit_is_current = False
            if latest_evidence.get("surface") == "commit":
                commit_is_current = _promoted_revalidation_is_current(
                    active, coordinator, latest_evidence
                )
            elif isinstance(integration_value, str):
                integration = resolve_path(integration_value, active.run_dir)
                commit_is_current = is_inside(integration, active.run_dir) and git_head(
                    integration
                ) == latest_evidence.get("integration_commit")
            if (
                not commit_is_current
                or not current_fingerprints
                or current_fingerprints != latest_evidence.get("fingerprints")
            ):
                return "Agentic SDLC revalidation evidence is stale."
        if status == "revalidation_required":
            if revalidation.get("status") != "pending" or cursor >= len(required):
                return "Pending Agentic SDLC revalidation cursor is inconsistent."
            authoritative_skill = _normalize_skill_name(
                str(required[cursor].get("next_recommended_skill") or "")
            )
            authoritative_skills = [authoritative_skill] if authoritative_skill else []
            prerequisite_root = control_path.parent / "prerequisite-work"
            prerequisite_paths = [prerequisite_root / name for name in ("prepare.json", "current.json")]
            if any(path.exists() or path.is_symlink() for path in prerequisite_paths):
                try:
                    prerequisite = _prerequisite_observation(active, control["execution_id"])
                except (ImportError, OSError, ValueError):
                    return "Agentic SDLC prerequisite work proof is unavailable or invalid."
                if prerequisite is not None and prerequisite["status"] == "active":
                    authoritative_skills = prerequisite.get("phase_skills")
                    if (not isinstance(authoritative_skills, list) or not authoritative_skills
                            or not all(isinstance(skill, str) and skill for skill in authoritative_skills)):
                        return "Agentic SDLC prerequisite work proof is unavailable or invalid."
            if next_skill not in authoritative_skills:
                return "Invalidated evidence must rerun through its authoritative gate."
        elif revalidation.get("status") != "complete" or cursor != len(required):
            return "Resolved repair still has invalidated evidence to rerun."
    if status == "diagnosis_required" and next_skill != "troubleshoot":
        return "Diagnosis-required failure must route to troubleshoot."
    if status == "diagnosed" or control.get("current_diagnosis_id") is not None:
        diagnosis_value = pointer.get("diagnosis")
        if not isinstance(diagnosis_value, str):
            return "Diagnosed repair state is missing its diagnosis pointer."
        diagnosis_path = resolve_path(diagnosis_value, active.run_dir)
        if not is_inside(diagnosis_path, active.run_dir):
            return "Agentic SDLC diagnosis pointer escapes the private run."
        try:
            diagnosis = load_json(diagnosis_path) or {}
        except (json.JSONDecodeError, OSError):
            return "Agentic SDLC diagnosis is unreadable."
        if (
            diagnosis.get("schema") != "agentic-sdlc/diagnosis-v3"
            or diagnosis.get("diagnosis_id") != control.get("current_diagnosis_id")
            or diagnosis.get("event_id") != event.get("event_id")
            or diagnosis.get("blocker_key") != event.get("blocker_key")
        ):
            return "Agentic SDLC diagnosis identity is inconsistent."
        if status == "diagnosed" and next_skill != "sdlc-classify-failure":
            return "Every Agentic SDLC diagnosis must return through sdlc-classify-failure."
    if status in {"routed", "remediating"}:
        classification_id = control.get("current_classification_id")
        if not isinstance(classification_id, str) or not classification_id:
            return "Routed Agentic SDLC repair state is missing its classification."
        classification_path = (
            active.run_dir
            / "repairs"
            / str(current_state.get("current_execution"))
            / "classifications"
            / f"{classification_id}.json"
        )
        if not is_inside(classification_path, active.run_dir):
            return "Agentic SDLC classification pointer escapes the private run."
        try:
            classification = load_json(classification_path) or {}
        except (json.JSONDecodeError, OSError):
            return "Agentic SDLC classification is unreadable."
        unsigned_classification = dict(classification)
        recorded_classification_id = unsigned_classification.pop(
            "classification_id", None
        )
        calculated_classification_id = hashlib.sha256(
            json.dumps(
                unsigned_classification,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ).encode("utf-8")
        ).hexdigest()
        history = control.get("route_history")
        latest_route = history[-1] if isinstance(history, list) and history else {}
        if (
            classification.get("schema") != "agentic-sdlc/failure-classification-v2"
            or classification.get("classification_id") != classification_id
            or recorded_classification_id != calculated_classification_id
            or classification.get("execution_id") != current_state.get("current_execution")
            or classification.get("event_id") != event.get("event_id")
            or classification.get("blocker_key") != event.get("blocker_key")
            or latest_route.get("classification_id") != classification_id
            or latest_route.get("next_recommended_skill")
            != classification.get("next_recommended_skill")
        ):
            return "Agentic SDLC routed classification identity is inconsistent."
        inherited_reason = _inherited_invalidation_reason(
            active.run_dir, str(current_state.get("current_execution")), classification
        )
        if inherited_reason:
            return inherited_reason
        authoritative_skill = _normalize_skill_name(
            str(classification.get("next_recommended_skill") or "")
        )
        if not authoritative_skill or next_skill != authoritative_skill:
            return "Routed Agentic SDLC repair must use its authoritative owner."
    return None


def _steering_reason(active) -> str | None:
    try:
        text = active.steering_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError:
        return "STEERING.md could not be read."
    upper = text.upper()
    if any(token in upper for token in ("CRITICAL", "URGENT", "PRIORITY", "BLOCKER")):
        return "critical STEERING.md instructions are present"
    if (
        "PAUSE" in upper
        or "DO NOT CREATE A PR" in upper
        or "DO NOT CREATE PR" in upper
        or "NO PR" in upper
    ):
        return "STEERING.md contains pause or PR-control instructions"
    return None


def _current_iteration(current_state: dict[str, Any]) -> int:
    return int(
        current_state.get("iteration_count", current_state.get("iteration", 0)) or 0
    )


def _checkpoint_interval_iterations(current_state: dict[str, Any]) -> int:
    return int(current_state.get("checkpoint_interval_iterations", 200) or 200)


def _bound_project(active, run_state: dict[str, Any]) -> str | None:
    # load_active_run has already verified the native session binding, run and
    # immutable objective ancestry. Continuation never reconstructs prompt files.
    if (run_state.get("schema") != "workflow/run-v4"
            or run_state.get("owner") != "agentic-sdlc"
            or run_state.get("run_id") != active.run_id):
        return None
    return str(run_state.get("logical_project_root") or active.canonical_project_root)


def _continuation_prompt(
    current_state: dict[str, Any], next_skill: str, reason: str, project_folder: str,
    phase_root: Path | None = None,
) -> str:
    return "\n".join(
        [
            f"Continue the bound coordinator process in ${COORDINATOR_SKILL} for {shlex.quote(project_folder)}.",
            "Public continue binds HQ; remain in the existing private coordinator role.",
            "Continue the active SDLC run from local state.",
            "",
            f"Current execution: {current_state.get('current_execution') or '<none>'}",
            f"Current phase: {current_state.get('current_phase') or '<unknown>'}",
            f"Next recommended skill: {_normalize_skill_name(next_skill)}",
            f"Reason: {reason}",
            "",
            "Before doing anything:",
            "- Read active.lock.",
            f"- Read {(phase_root or Path('.')) / 'current-state.json'}.",
            "- Read feature-queue.json.",
            f"- Check {(phase_root or Path('.')) / 'STEERING.md'}.",
            "- Read docs/requirements.md and docs/design.md only as needed.",
            "- Do not modify locked plans.",
            "- Do not edit requirements.md or design.md directly.",
            "- Persist evidence before stopping.",
            "- If blocked, classify the exact execution failure and publish its checkpoint through the phase owner.",
            "- Apply continuation-policy.md: queue exhausted issues, defer quiescent candidates, and schedule independent work.",
        ]
    )


def _load_continuation(active) -> dict[str, Any]:
    try:
        return load_json(active.history_dir / "continuation-state.json") or {}
    except json.JSONDecodeError:
        return {}


def _state_digest(active, current_state: dict[str, Any]) -> str:
    return hash_state(
        [
            active.current_state_path,
            active.feature_queue_path,
            active.fingerprints_path,
            active.evidence_dir,
        ],
        extra=[
            git_head(active.project_root),
            str(current_state.get("next_recommended_skill") or ""),
        ],
    )


def _record_continuation(
    active, payload: dict[str, Any], digest: str, no_progress_count: int, reason: str
) -> None:
    value = {
        "last_state_digest": digest,
        "last_continuation_turn_id": payload.get("turn_id"),
        "no_progress_count": no_progress_count,
        "last_reason": reason,
        "last_updated_at": now_iso(),
    }
    write_json_atomic(active.history_dir / "continuation-state.json", value)
    append_jsonl(
        active.history_dir / "hook-events.jsonl",
        {
            "event": "Stop",
            "turn_id": payload.get("turn_id"),
            "decision": "continue",
            "reason": reason,
            "project_id": active.project_id,
            "run_id": active.run_id,
        },
    )


def _no_progress_count(active, payload: dict[str, Any], digest: str) -> int:
    previous = _load_continuation(active)
    if payload.get("stop_hook_active") and previous.get("last_state_digest") == digest:
        return int(previous.get("no_progress_count", 0) or 0) + 1
    return 0


def evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("hook_event_name") != "Stop":
        return _continue_normally()

    cwd = resolve_path(payload.get("cwd") or ".")
    active = load_active_run(cwd, session_id=payload.get("session_id"))
    if active is None or active.execution_role == "worker":
        return _continue_normally()
    # The loader already validates native ownership and both the logical
    # checkout and managed worktree against the same Git common directory.
    # Requiring physical containment here rejects a valid original checkout.
    if not active.execution_identity_valid:
        return stop("SDLC worktree identity changed and needs reconciliation.")

    try:
        run_state = load_json(active.run_json_path) or {}
        roles = load_json(active.run_dir / "continuation/current.json")
        if roles is not None and (roles.get("mode") != "ready" or roles.get("continue_requested") is not True):
            return stop("Coordinator recovery is pending. Read continuation/current.json and use only its private recovery owners; report unresolved native effects to HQ.")
        current_state = phase_state(active)
        indexed = (active.run_dir / "phase/index.json").exists()
        global_state = current_state
        if indexed and active.execution_identity is not None:
            global_state = load_json(active.run_dir / "current-state.json")
            if not global_state:
                return stop("SDLC global state is missing and needs reconciliation.")
    except json.JSONDecodeError:
        return stop("SDLC state is corrupt and needs repair.")

    current_status = str(current_state.get("status") or "").lower()
    run_status = str(run_state.get("status") or "").lower()
    status = str(global_state.get("status") or run_status).lower()
    if run_status in RUN_STOP_STATUSES:
        status = run_status
    blocked_reason = global_state.get("blocked_reason") or run_state.get(
        "blocked_reason"
    )
    if status in RUN_STOP_STATUSES:
        if status in {"complete", "completed", "done"}:
            return stop("SDLC run complete.")
        if status in {"cancelled", "cancelling"}:
            return stop("SDLC run cancelled; preserve evidence and use the cancellation cleanup owner.")
        if status == "paused":
            return stop("SDLC run paused.")
        return stop(
            f"SDLC run is blocked: {blocked_reason or 'no blocker reason recorded'}"
        )

    if global_state.get("needs_human") or run_state.get("needs_human"):
        return stop(
            f"Human input required: {blocked_reason or 'state requested human input'}"
        )

    # This authority boundary applies before any indexed coordinator route too.
    if any(state.get("current_phase") == "outer-integration-pending"
           or _normalize_skill_name(str(state.get("next_recommended_skill") or "")) == "worktree"
           for state in (global_state, current_state)):
        return stop(
            "Local worktree integration requires a fresh explicit user invocation "
            "from the recorded primary checkout and will not be continued "
            "automatically."
        )

    if indexed and (active.execution_identity is None
                    or current_status in TERMINAL_STATUSES
                    or current_state.get("needs_human")):
        try:
            phases = phase_inventory(active)
        except json.JSONDecodeError:
            return stop("Execution phase inventory is incomplete; reconcile it before continuing.")
        project_folder = _bound_project(active, run_state)
        if project_folder is None:
            return stop("The coordinator binding is unavailable.")
        phase_digest = hashlib.sha256(json.dumps(
            {"global": global_state, "executions": phases}, sort_keys=True).encode()).hexdigest()
        no_progress = _no_progress_count(active, payload, phase_digest)
        reason = "Coordinate indexed executions; select ready independent work and preserve per-execution repair ownership."
        if no_progress >= 2:
            reason += " Observation checkpoint: reconcile unchanged state and record the exact wait or next eligible action."
        reason += (" Observe dispatch-status, refresh native and host-resource capacity, reconcile results and refill eligible work "
                   "before waiting. Advance independent planning when the ready queue is empty. "
                   "While active, yield and reobserve resource-only waits within 30 seconds; "
                   "do not end with an idle answer while eligible work remains. "
                   "A selected slice outcome grants no repair or execution authority and does not complete the program.")
        _record_continuation(active, payload, phase_digest, no_progress, reason)
        return continue_with(_continuation_prompt(
            {**global_state, "current_execution": None}, COORDINATOR_SKILL,
            reason, project_folder, active.run_dir))

    repair_reason = _repair_stop_reason(active, current_state)
    if repair_reason:
        return stop(repair_reason)

    checkpoint_due = (_current_iteration(current_state) - int(run_state.get("observation_checkpoint_start", 0))
                      >= _checkpoint_interval_iterations(current_state))

    digest = _state_digest(active, current_state)
    no_progress = _no_progress_count(active, payload, digest)
    project_folder = _bound_project(active, run_state)
    if project_folder is None:
        return stop(
            "WORKFLOW_UPGRADE_REQUIRED: unfinished SDLC run has no valid native session binding and accepted objective."
        )

    next_skill = _normalize_skill_name(
        str(current_state.get("next_recommended_skill") or "").strip()
    )
    steering_reason = _steering_reason(active)
    if steering_reason:
        prompt = _continuation_prompt(
            current_state, COORDINATOR_SKILL, steering_reason, project_folder, active.phase_root
        )
        _record_continuation(active, payload, digest, no_progress, steering_reason)
        return continue_with(prompt)

    if _uat_failed_addressable(current_state):
        reason = "UAT failed with an addressable classification"
        prompt = _continuation_prompt(
            current_state, COORDINATOR_SKILL, reason, project_folder, active.phase_root
        )
        _record_continuation(active, payload, digest, no_progress, reason)
        return continue_with(prompt)

    if next_skill == "sdlc-merge-pr":
        objective = load_json(active.run_dir / "objective.json") or {}
        revisions = objective.get("revisions", [])
        snapshot = load_json(active.run_dir / revisions[-1]["snapshot"]) if revisions else {}
        completion = (snapshot or {}).get("completion", {})
        execution_id = current_state.get("current_execution")
        if (completion.get("boundary") != "merge-verified"
                or execution_id not in completion.get("delivery_scope", [])):
            return stop("Merge requires an explicit user request in the accepted run completion policy.")
        # Continuation only routes the coordinator. The protected delivery owner
        # independently admits exact source, review, live and GitHub evidence.
    if checkpoint_due or no_progress >= 2:
        reason = ("Observation checkpoint: inspect actual worker progress, owned operations and waiting/unknown health. "
                  "Preserve ownership and continue healthy work; elapsed iterations or unchanged state alone are not failure.")
        prompt = _continuation_prompt(current_state, COORDINATOR_SKILL, reason, project_folder, active.phase_root)
        _record_continuation(active, payload, digest, no_progress, reason)
        return continue_with(prompt)
    if next_skill:
        reason = f"state recommends {next_skill}"
        prompt = _continuation_prompt(
            current_state, next_skill, reason, project_folder, active.phase_root
        )
        _record_continuation(active, payload, digest, no_progress, reason)
        return continue_with(prompt)

    return _continue_normally()


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        print(json.dumps(evaluate(payload), sort_keys=True))
        return 0
    except Exception as exc:  # pragma: no cover - stop hooks must output JSON
        print(json.dumps(stop(f"SDLC Stop hook failed closed: {exc}"), sort_keys=True))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
