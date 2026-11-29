"""Read-only admission for initial test authoring in an independent candidate.

The sole coordinator sequences authoring and later worker admission. This is
not a persistent lease, a worker slot, or permission to execute shared effects.
"""
from dataclasses import asdict, replace
from pathlib import Path, PurePosixPath
import re

from workflow_state import WorkflowError, digest, lock, read


def require(condition, message):
    if not condition:
        raise WorkflowError("TDD_AUTHORING_INVALID", message)


def _safe_path(path, scope):
    import workflow_execution as e
    require(e._path_in_project_scope(path, scope), "initial TDD claim escapes its project")
    relative = PurePosixPath(path).relative_to(scope) if scope != "." else PurePosixPath(path)
    require(not e._is_project_spec_path(path, scope)
            and not any(part in {".git", ".github", ".agents", ".codex"} for part in relative.parts)
            and relative.name not in {"AGENTS.md", "AGENTS.override.md"},
            "initial TDD cannot change shared instructions or canonical inputs")
    return relative


def claims(text, scope):
    import workflow_execution as e
    header = text.split("### TASK-", 1)[0]
    values = re.findall(r"(?m)^- Initial TDD write claims: ([^\r\n]+)$", header)
    require(len(values) == 1, "initial TDD requires one frozen write-claim declaration")
    result = []
    for value in e._split_values(values[0]):
        match = re.fullmatch(r"(exact|prefix):\s*(.+)", value)
        require(match is not None, "initial TDD claim is malformed")
        path = e.normalized_repo_path(match[2])
        relative = _safe_path(path, scope)
        # This optional parallel lane is intentionally narrower than ordinary
        # serial TDD. Unrecognized layouts require a reviewed plan, not a guess.
        require(any(part in {"tests", "test", "fixtures", "__tests__"} for part in relative.parts[:-1]),
                "parallel initial TDD claims must name test or fixture descendants")
        result.append(e.WriteClaim(match[1], path))
    require(0 < len(result) <= 128 and len(result) == len(set(result)), "initial TDD claims are empty or duplicate")
    return tuple(result)


def observe(run_dir, execution, *, session):
    """Authenticate and observe under the existing project transition lock."""
    from workflow_objectives import authorize_coordinator
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        return _observe(run_dir, execution, run)


def _observe_data_batch(run_dir, execution, subject, *, session):
    """Private source-owned data subject, never a caller-selected runtime mode."""
    from workflow_objectives import authorize_coordinator
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        return _observe(run_dir, execution, run, subject=subject)


def _observe(run_dir, execution, run, *, subject=None):
    import workflow_execution as e
    import workflow_factory as factory
    from workflow_phase import current
    from workflow_task_claims import inventory

    e._require_id(execution, e.EXECUTION_ID_RE, "execution ID")
    require(factory.active(run_dir), "parallel initial TDD requires an activated factory")
    factory.admission(run_dir)
    binding = factory.binding(run_dir, execution)
    phase = current(run_dir, execution)
    require(phase.get("current_execution") == execution and phase.get("status") == "running"
            and phase.get("current_phase") == "sdlc-tdd" and not phase.get("needs_human"),
            "candidate is not at an active initial TDD checkpoint")
    coordinator = e._load_coordinator(run_dir, execution)
    require(coordinator["status"] == "prepared" and coordinator.get("active_wave") is None,
            "initial TDD candidate is sealed or has entered execution")
    basis = e._verify_execution_objective_impact(run_dir, execution, coordinator)
    plan = Path(coordinator["plan_path"])
    require(plan.parent == run_dir / "plans" and not plan.is_symlink()
            and e.sha256_bytes(plan.read_bytes()) == coordinator["plan_digest"], "frozen initial TDD plan changed")
    tasks = e.parse_locked_plan(plan.read_text())
    owned = claims(plan.read_text(), coordinator["project_scope"])
    from workflow_resource_scopes import verify
    verify(run_dir, execution, plan, tasks)
    checkout = Path(coordinator["integration_worktree"])
    e._reject_symlink_components(checkout, "initial TDD checkout")
    registered = e.worktrees(Path(run["git_root"]))
    require(checkout.resolve() in registered, "initial TDD checkout is not registered")
    require(e.head(checkout) == coordinator["integration_head"]
            and e.branch(checkout) == coordinator["integration_branch"]
            and e.git_common_dir(checkout) == Path(coordinator["git_common_dir"]),
            "initial TDD checkout identity changed")
    for claim in owned:
        e._reject_symlink_components(checkout / claim.path, "initial TDD claim")
    # Include staged, unstaged and untracked paths, including both rename ends.
    changed = e._working_paths(checkout)
    require(all(e._path_allowed(path, owned) for path in changed),
            "candidate contains changes outside its initial TDD claims")
    for path in changed:
        _safe_path(path, coordinator["project_scope"])
        e._reject_symlink_components(checkout / path, "initial TDD changed path")
    writers, active, reserved, waves = inventory(run_dir)
    require(not any(key[0] == execution for key in active | reserved), "candidate already owns a worker slot")
    for (owner, wave_id), (wave, _owner) in waves.items():
        if owner != execution:
            continue
        require(wave["status"] == "planned" and not wave["active_task_ids"] and not wave["admitted_task_ids"],
                "initial TDD wave has started")
        for task_id in wave["task_ids"]:
            state = read(e.task_path(run_dir, execution, wave_id, task_id))
            require(state["status"] == "planned" and state.get("assignment_digest") is None
                    and not e.assignment_path(run_dir, execution, wave_id, task_id).exists(),
                    "initial TDD task is allocated")
    for peer in writers:
        owner = e._load_coordinator(run_dir, peer[0])
        require(Path(owner["integration_worktree"]).resolve() != checkout.resolve(),
                "initial TDD shares a peer checkout")
        assignment_path = e.assignment_path(run_dir, *peer)
        if assignment_path.exists():
            require(Path(read(assignment_path)["worktree"]).resolve() != checkout.resolve(),
                    "initial TDD shares a worker checkout")
    # Retain all plan domains. Scoped claims need their separate isolation proof;
    # an ordinary global migration/database claim still excludes peer writers.
    author = replace(tasks[0], write_claims=owned,
                     conflict_domains=tuple(sorted({domain for task in tasks for domain in task.conflict_domains})),
                     ownership_complete=all(task.ownership_complete for task in tasks))
    if subject is not None:
        from workflow_author_operations import _subject_claims
        exact = _subject_claims(subject, run_dir, execution, owned)
        author = replace(author, write_claims=exact, conflict_domains=(), ownership_complete=True)
    require(not any(e.tasks_conflict(author, peer) for peer in writers.values()),
            "initial TDD conflicts with an active or reserved writer")
    return {"schema": "workflow/initial-tdd-authoring-observation-v1", "read_only": True,
            "run_id": run_dir.name, "execution_id": execution, "plan_sha256": coordinator["plan_digest"],
            "basis_observation_sha256": digest(basis), "epoch_binding_sha256": digest(binding),
            "checkpoint_id": phase["checkpoint_id"], "checkout": str(checkout),
            "head": coordinator["integration_head"], "write_claims": [asdict(item) for item in owned],
            "peer_writers": ["/".join(key) for key in sorted(writers)],
            "observed_at": e.utc_now(), "runtime_effects_authorized": False,
            **({"data_batch_sha256": subject.batch_sha256} if subject is not None else {})}
