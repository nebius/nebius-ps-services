"""Frozen run limits, fresh native observations and conservative wave reservations."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import math
import platform
from pathlib import Path

from workflow_state import WorkflowError, read, write
import json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()

SCHEMA = "workflow/execution-policy-v2"
HISTORICAL_SCHEMA = "workflow/execution-policy-v1"
WORKER_GUARDRAIL = 64
GIB = 1024 ** 3


def _validate_policy(value, *, historical=False):
    keys = {"schema", "worker_limit", "wave_task_limit", "worker_worktree_limit"}
    old = isinstance(value, dict) and value.get("schema") == HISTORICAL_SCHEMA
    if not old:
        keys |= {"worker_guardrail", "min_available_memory_bytes", "revision", "predecessor_sha256"}
    if (not isinstance(value, dict) or set(value) != keys
            or value["schema"] != (HISTORICAL_SCHEMA if historical and old else SCHEMA)
            or any(type(value[key]) is not int or value[key] < 1 for key in keys - {"schema", "predecessor_sha256"})
            or value["worker_limit"] > value["wave_task_limit"]
            or value["wave_task_limit"] > value["worker_worktree_limit"]
            or (not old and (value["worker_guardrail"] != WORKER_GUARDRAIL
                            or value["worker_limit"] > value["worker_guardrail"]
                            or value["min_available_memory_bytes"] < 2 * GIB
                            or (value["predecessor_sha256"] is not None
                                and (not isinstance(value["predecessor_sha256"], str)
                                     or len(value["predecessor_sha256"]) != 64
                                     or any(c not in "0123456789abcdef" for c in value["predecessor_sha256"])))))):
        raise WorkflowError("RESOURCE_LIMIT", "execution policy is invalid")


def make_policy(owner, *, worker_limit=None, wave_task_limit=None,
                worker_worktree_limit=None, min_available_memory_gib=None):
    """One canonical default/validation path, independent of CLI omission handling."""
    if owner not in {"implement", "agentic-sdlc"}:
        raise WorkflowError("RESOURCE_LIMIT", "execution policy owner is invalid")
    workers = (8 if owner == "agentic-sdlc" else 4) if worker_limit is None else worker_limit
    memory = (4 if owner == "agentic-sdlc" else 2) if min_available_memory_gib is None else min_available_memory_gib
    if (type(workers) is not int or not 1 <= workers <= WORKER_GUARDRAIL
            or type(memory) not in {int, float} or not math.isfinite(memory)
            or memory < 2 or memory > 2**20):
        raise WorkflowError("RESOURCE_LIMIT", "worker ceiling or admission memory threshold is invalid")
    waves = workers * 2 if wave_task_limit is None else wave_task_limit
    trees = waves * 2 if worker_worktree_limit is None and type(waves) is int else worker_worktree_limit
    value = {"schema": SCHEMA, "worker_limit": workers, "wave_task_limit": waves,
             "worker_worktree_limit": trees, "worker_guardrail": WORKER_GUARDRAIL,
             "min_available_memory_bytes": math.ceil(memory * GIB),
             "revision": 1, "predecessor_sha256": None}
    _validate_policy(value)
    return value


def _archive(run_dir, value):
    path = run_dir / "policies" / (digest(value) + ".json")
    if path.exists():
        if read(path) != value:
            raise WorkflowError("RESOURCE_LIMIT", "immutable execution policy changed")
    else:
        write(path, value, exclusive=True)


def _frozen_policy(run_dir, identity):
    if (not isinstance(identity, str) or len(identity) != 64
            or any(c not in "0123456789abcdef" for c in identity)):
        raise WorkflowError("RESOURCE_LIMIT", "frozen policy identity is invalid")
    value = read(run_dir / "policies" / (identity + ".json"))
    _validate_policy(value, historical=True)
    if digest(value) != identity:
        raise WorkflowError("RESOURCE_LIMIT", "immutable execution policy digest changed")
    return value


def _verify_selection(run_dir, selected):
    """A revision intent fences future claims until its final pointer is published."""
    chain = {}
    targets = set()
    for path in sorted((run_dir / "policies/revisions").glob("*.json")):
        value = read(path)
        if (set(value) != {"schema", "before", "after", "executions"}
                or value["schema"] != "workflow/policy-revision-v1"
                or not isinstance(value["executions"], dict)
                or path.stem != digest({"before": value["before"], "after": value["after"]})
                or value["before"] in chain or value["after"] in targets):
            raise WorkflowError("RESOURCE_LIMIT", "policy revision chain is invalid")
        previous = _frozen_policy(run_dir, value["before"])
        following = _frozen_policy(run_dir, value["after"])
        if (following.get("predecessor_sha256") != value["before"]
                or following.get("revision") != previous.get("revision", 0) + 1):
            raise WorkflowError("RESOURCE_LIMIT", "policy revision has foreign ancestry")
        chain[value["before"]] = value["after"]
        targets.add(value["after"])
    if not chain:
        return
    roots = set(chain) - targets
    if len(roots) != 1:
        raise WorkflowError("RESOURCE_LIMIT", "policy revisions forked or contain a cycle")
    cursor, visited = next(iter(roots)), set()
    while cursor in chain and cursor not in visited:
        visited.add(cursor)
        cursor = chain[cursor]
    if len(visited) != len(chain) or cursor in visited:
        raise WorkflowError("RESOURCE_LIMIT", "policy revision ancestry is incomplete")
    if digest(selected) != cursor:
        raise WorkflowError("RECOVERY_REQUIRED", "complete the pending policy revision before new admission")


def _has_policy_history(run_dir):
    # Outer-worktree intake precedes internal allocation; its top-level interop
    # lease alone is not an execution policy or an allocated candidate.
    return (any(path != run_dir / "execution" / "interop.json"
                for path in (run_dir / "execution").rglob("*.json"))
            or any(any((run_dir / name).rglob("*.json")) for name in ("bases", "resource-reservations"))
            or any((run_dir / "worktrees").glob("*")))


def policy(run_dir: Path, *, worker_limit: int | None = None, initialize: bool = False,
           execution_id: str | None = None, min_available_memory_gib=None) -> dict:
    if worker_limit is not None or min_available_memory_gib is not None:
        make_policy(read(run_dir / "run.json")["owner"], worker_limit=worker_limit,
                    min_available_memory_gib=min_available_memory_gib)
    path = run_dir / "execution-policy.json"
    if not path.exists():
        if not initialize or _has_policy_history(run_dir):
            raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "frozen execution policy is missing; preserve prior ownership")
        candidate = make_policy(read(run_dir / "run.json")["owner"], worker_limit=worker_limit,
                                min_available_memory_gib=min_available_memory_gib)
        _archive(run_dir, candidate)
        write(path, candidate, exclusive=True)
    value = read(path)
    _validate_policy(value, historical=True)
    historical = False
    if execution_id is not None:
        from workflow_execution import EXECUTION_ID_RE, _require_id
        _require_id(execution_id, EXECUTION_ID_RE, "execution ID")
        coordinator = run_dir / "execution" / execution_id / "coordinator.json"
        if coordinator.exists():
            historical = True
            identity = read(coordinator).get("policy_sha256")
            if identity != digest(value):
                value = _frozen_policy(run_dir, identity)
    if not historical:
        _verify_selection(run_dir, value)
    if value["schema"] == SCHEMA:
        if _frozen_policy(run_dir, digest(value)) != value:
            raise WorkflowError("RESOURCE_LIMIT", "selected execution policy changed")
    elif initialize:
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "new execution requires an explicit current policy revision")
    if worker_limit is not None and value["worker_limit"] != worker_limit:
        raise WorkflowError("REPLAN_REQUIRED", "requested worker ceiling differs from frozen run policy")
    if min_available_memory_gib is not None:
        requested = make_policy(read(run_dir / "run.json")["owner"], min_available_memory_gib=min_available_memory_gib)
        if value.get("min_available_memory_bytes") != requested["min_available_memory_bytes"]:
            raise WorkflowError("REPLAN_REQUIRED", "requested memory threshold differs from frozen run policy")
    return value


def configure(run_dir, worker_limit, wave_task_limit, worker_worktree_limit, session, *, min_available_memory_gib=None):
    from workflow_objectives import authorize_coordinator
    from workflow_state import lock
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session)
        path = run_dir / "execution-policy.json"
        if path.exists():
            existing = policy(run_dir)
            if existing["schema"] != SCHEMA:
                raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "use the explicit policy revision owner")
            worker_limit = existing["worker_limit"] if worker_limit is None else worker_limit
            wave_task_limit = existing["wave_task_limit"] if wave_task_limit is None else wave_task_limit
            worker_worktree_limit = existing["worker_worktree_limit"] if worker_worktree_limit is None else worker_worktree_limit
            if min_available_memory_gib is None:
                min_available_memory_gib = existing["min_available_memory_bytes"] / GIB
        value = make_policy(run["owner"], worker_limit=worker_limit, wave_task_limit=wave_task_limit,
                            worker_worktree_limit=worker_worktree_limit,
                            min_available_memory_gib=min_available_memory_gib)
        if path.exists():
            if any(existing[key] != item for key, item in value.items() if key not in {"revision", "predecessor_sha256"}):
                raise WorkflowError("REPLAN_REQUIRED", "execution policy is already frozen")
            return existing
        else:
            if _has_policy_history(run_dir):
                raise WorkflowError("RECOVERY_REQUIRED", "cannot replace missing policy after resource ownership begins")
            _archive(run_dir, value)
            write(path, value, exclusive=True)
        return value


def revise_policy(run_dir, *, expected_sha256, worker_limit, session,
                  wave_task_limit=None, worker_worktree_limit=None, min_available_memory_gib=None):
    """Explicit future-work revision; historical execution bindings never change."""
    from workflow_objectives import authorize_coordinator, _writers_quiescent
    from workflow_resources import require_released
    from workflow_state import lock
    with lock(run_dir.parent):
        run, _ = authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        selected = read(run_dir / "execution-policy.json")
        _validate_policy(selected, historical=True)
        previous = selected if digest(selected) == expected_sha256 else _frozen_policy(run_dir, expected_sha256)
        if min_available_memory_gib is None and "min_available_memory_bytes" in previous:
            min_available_memory_gib = previous["min_available_memory_bytes"] / GIB
        value = make_policy(run["owner"], worker_limit=worker_limit, wave_task_limit=wave_task_limit,
                            worker_worktree_limit=worker_worktree_limit,
                            min_available_memory_gib=min_available_memory_gib)
        settings = set(value) - {"revision", "predecessor_sha256"}
        if digest(selected) == expected_sha256 and all(selected.get(key) == value[key] for key in settings):
            _verify_selection(run_dir, selected)
            return {"status": "unchanged", "policy_sha256": expected_sha256}
        value.update(revision=previous.get("revision", 0) + 1, predecessor_sha256=expected_sha256)
        identity = digest({"before": expected_sha256, "after": digest(value)})
        receipt = run_dir / "policies/revisions" / (identity + ".json")
        if receipt.exists():
            saved = read(receipt)
            if (saved.get("schema") != "workflow/policy-revision-v1"
                    or saved.get("before") != expected_sha256 or saved.get("after") != digest(value)
                    or digest(selected) not in {expected_sha256, digest(value)}):
                raise WorkflowError("RESOURCE_LIMIT", "policy revision replay disagrees with selected policy")
            _frozen_policy(run_dir, expected_sha256)
            _frozen_policy(run_dir, digest(value))
            if selected == value:
                return saved
        elif digest(selected) != expected_sha256:
            raise WorkflowError("RESOURCE_LIMIT", "policy revision predecessor changed")
        _writers_quiescent(run_dir)
        require_released(run_dir)
        snapshots = {}
        for path in sorted((run_dir / "execution").glob("*/coordinator.json")):
            coordinator = read(path)
            if coordinator.get("status") != "done":
                raise WorkflowError("RECOVERY_REQUIRED", "policy upgrade requires completed prior executions")
            from workflow_delivery import verify_completion
            verify_completion(run_dir, read(run_dir / "delivery" / path.parent.name / "completion.json"))
            snapshots[path.relative_to(run_dir).as_posix()] = digest(coordinator)
        # Archive first; the journal is durable before current-policy publication.
        _archive(run_dir, selected)
        _archive(run_dir, value)
        result = {"schema": "workflow/policy-revision-v1", "before": expected_sha256,
                  "after": digest(value), "executions": snapshots}
        if receipt.exists():
            if read(receipt) != result:
                raise WorkflowError("RESOURCE_LIMIT", "policy revision checkpoint changed during recovery")
        else:
            write(receipt, result, exclusive=True)
        write(run_dir / "execution-policy.json", value)
        return result


def _memory_sample():
    from workflow_verification import source_module
    owner = source_module("host_memory", Path(__file__).resolve().parents[2] /
                          "global-context-management/scripts/host_memory.py")
    return owner.sample()


def _cpu_owner():
    from workflow_verification import source_module
    return source_module("host_load", Path(__file__).resolve().parents[2] /
                         "global-context-management/scripts/host_load.py")


def _cpu_sample(memory_sample=None):
    return _cpu_owner().sample(_memory_sample() if memory_sample is None else memory_sample)


def _cpu_admits(sample):
    return _cpu_owner().admits(sample)


def resource_capacity(run_dir, requested):
    """Admission only. Emergency stop/cleanup remains the shared memory owner's job."""
    limits = policy(run_dir)
    if limits["schema"] != SCHEMA:
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "new launches require the current execution policy")
    memory = _memory_sample()
    return requested if _memory_admits(limits, memory) and _cpu_admits(_cpu_sample(memory)) else 0


def _memory_admits(limits, sample):
    """Apply a single fresh host observation to several queued run policies."""
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(sample["observed_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return False
    if (sample.get("status") not in {"normal", "warning", "critical"}
            or sample.get("method") not in {"linux_memavailable", "darwin_reclaimable_estimate"}
            or not 0 <= age <= 60 or type(sample.get("available_bytes")) is not int
            or sample["available_bytes"] <= limits["min_available_memory_bytes"]):
        return False
    return True


def _host():
    return hashlib.sha256(platform.node().encode()).hexdigest()


def observe(run_dir: Path, *, native_slots: int | None, evidence: str, session: str) -> dict:
    """Publish observations independently of admission's lifecycle lock.

    The current coordinator authenticates this observation, never an effect.
    Dispatch consumers still verify objective authority, host identity and age.
    """
    from workflow_objectives import observe_coordinator
    from workflow_state import lock
    if ((native_slots is not None and (type(native_slots) is not int or native_slots < 0))
            or not isinstance(evidence, str) or not evidence.strip()):
        raise WorkflowError("CAPACITY_UNAVAILABLE", "native capacity observation is invalid")
    with lock(run_dir, "capacity-observation.lock"):
        run = observe_coordinator(run_dir, session)
        value = {"schema": "workflow/host-capacity-v2", "native_slots": native_slots,
                 "semantics": "total-workflow-slots",
                 "host_sha256": _host(), "coordinator_session_sha256": run["coordinator_session_sha256"],
                 "run_id": run_dir.name, "observed_at": datetime.now(timezone.utc).isoformat(),
                 "evidence_sha256": hashlib.sha256(evidence.encode()).hexdigest()}
        if observe_coordinator(run_dir, session) != run:
            raise WorkflowError("CAPACITY_UNAVAILABLE", "capacity observation authority changed")
        # A handoff after this check leaves an old-session observation, which
        # admission rejects as fresh capacity using its current run identity.
        write(run_dir / "host-capacity.json", value)
        return value


def effective(run_dir: Path, requested: int) -> int:
    from workflow_objectives import validate_run
    path = run_dir / "host-capacity.json"
    if not path.exists():
        return min(requested, 1)
    run, _ = validate_run(run_dir)
    return effective_observation(run, read(path), requested)


def effective_observation(run: dict, value: dict | None, requested: int) -> int:
    """Canonical capacity calculation over supplied current observations only."""
    if value is None:
        return min(requested, 1)
    if value.get("schema") != "workflow/host-capacity-v2":
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "native capacity schema is unsupported")
    if (set(value) != {"schema", "native_slots", "host_sha256", "coordinator_session_sha256", "run_id", "observed_at", "evidence_sha256", "semantics"}
            or value.get("semantics") != "total-workflow-slots"
            or any(not isinstance(value.get(key), str) or len(value[key]) != 64 or any(c not in "0123456789abcdef" for c in value[key])
                   for key in ("host_sha256", "coordinator_session_sha256", "evidence_sha256"))):
        raise WorkflowError("CAPACITY_UNAVAILABLE", "native capacity observation fields are invalid")
    slots = value.get("native_slots")
    if slots is not None and (type(slots) is not int or slots < 0):
        raise WorkflowError("CAPACITY_UNAVAILABLE", "native slots must be nonnegative or unknown")
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(value["observed_at"])).total_seconds()
    except (KeyError, TypeError, ValueError) as exc:
        raise WorkflowError("CAPACITY_UNAVAILABLE", "capacity observation time is invalid") from exc
    if (not 0 <= age <= 60 or value.get("host_sha256") != _host()
            or value.get("coordinator_session_sha256") != run["coordinator_session_sha256"]
            or value.get("run_id") != run["run_id"] or slots is None):
        return min(requested, 1)
    return min(requested, slots)


def _present(repo, path, branch, registered):
    import workflow_execution as e
    return (path.exists() or path.is_symlink() or path.resolve() in registered
            or e.local_branch_exists(repo, branch))


def reserve_integration(run_dir, repo, execution_id, tasks=()):
    """Admit physical candidates; task writer claims are checked at dispatch."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "admission", execution_id)
        import workflow_execution as e
        registered = e.worktrees(repo)
        limits = policy(run_dir)
        if resource_capacity(run_dir, 1) == 0:
            raise WorkflowError("RESOURCE_LIMIT", "candidate admission needs fresh memory and CPU headroom")
        for path in (run_dir / "execution").glob("*/coordinator.json"):
            if path.parent.name == execution_id:
                continue
            value = read(path)
            if value.get("status") == "deferred":
                from workflow_continuation import verify_deferred
                verify_deferred(run_dir, path.parent.name)
                continue
            if value.get("status") != "done":
                # An unknown plan, specification revision or legacy unregistered
                # execution cannot supply affirmative independence evidence.
                from workflow_phase import current
                from workflow_factory import active, admission
                if not active(run_dir):
                    raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "activate the factory before concurrent candidate admission")
                admission(run_dir)
                current(run_dir, execution_id)
                current(run_dir, path.parent.name)
                if (value.get("status") not in {"prepared", "tdd_sealed", "waves_running", "integrated", "sealed"}
                        or not tasks or not value.get("plan_path")):
                    raise WorkflowError("RESOURCE_LIMIT", "candidate independence is not established")
                plan = Path(value["plan_path"])
                if e.sha256_bytes(plan.read_bytes()) != value["plan_digest"]:
                    raise WorkflowError("PLAN_INVALID", "peer candidate plan changed")
                peers = e.parse_locked_plan(plan.read_text())
                if not peers or any(not task.ownership_complete for task in (*tasks, *peers)):
                    raise WorkflowError("RESOURCE_LIMIT", "candidate ownership is incomplete")
                continue
            from workflow_revision_retirement import verify_protected_cleanup
            verify_protected_cleanup(run_dir, path.parent.name, value.get("cleanup_retained", []))
            if _present(repo, Path(value["integration_worktree"]), value["integration_branch"], registered):
                raise WorkflowError("RESOURCE_LIMIT", "reconcile retained integration ownership before replacement")
        occupied = _occupied_worktrees(run_dir, repo, limits)
        occupied.add((execution_id, "candidate", "integration"))
        if len(occupied) > limits["worker_worktree_limit"]:
            raise WorkflowError("RESOURCE_LIMIT", "candidates and retained workers consume worktree capacity")
        from workflow_objectives import validate_run
        if validate_run(run_dir)[0].get("shared_admission"):
            from workflow_projects import reserve_resources
            reserve_resources(run_dir, "worktrees", [f"{execution_id}/candidate/integration"])


def _require_assignment_history(run_dir, execution, wave, task, assignment):
    """An assigned task cannot become an unallocated interruption by losing JSON."""
    if assignment is None:
        import workflow_execution as e
        path = e.task_path(run_dir, execution, wave, task)
        if path.exists() and read(path).get("assignment_digest") is not None:
            raise WorkflowError("RECOVERY_REQUIRED", "assigned worker lost its original assignment history")


def _occupied_worktrees(run_dir, repo, limits):
    """One physical/reservation inventory for admission and continuation."""
    import workflow_execution as e
    root = run_dir / "resource-reservations"
    expected = {"schema": "workflow/wave-reservation-v1", "execution_id": None,
                "wave_id": None, "task_ids": None, "policy_sha256": digest(limits)}
    registered = e.worktrees(repo)
    from workflow_continuation import deferred
    retained = deferred(run_dir)
    occupied = set()
    from workflow_reconcile import worker_assignments
    assignments = {(a["execution_id"], a["wave_id"], a["task_id"]): a
                   for a in worker_assignments(run_dir)}
    for wave_file in (run_dir / "execution").glob("*/waves/*.json"):
        state = read(wave_file)
        reservation_file = root / f"{wave_file.parents[1].name}-{wave_file.stem}.json"
        if (state.get("base_head") is not None or state.get("active_task_ids")) and not reservation_file.exists():
            raise WorkflowError("RECOVERY_REQUIRED", "allocated wave has lost its resource reservation")
    for reservation_file in root.glob("*.json"):
        reservation = read(reservation_file)
        if reservation.get("schema") != expected["schema"]:
            raise WorkflowError("RESOURCE_LIMIT", "retained resource reservation cannot be reconciled")
        if set(reservation) != set(expected):
            raise WorkflowError("RESOURCE_LIMIT", "retained reservation shape is invalid")
        ex = e._require_id(reservation["execution_id"], e.EXECUTION_ID_RE, "execution ID")
        if reservation["policy_sha256"] != digest(policy(run_dir, execution_id=ex)):
            raise WorkflowError("RESOURCE_LIMIT", "retained reservation policy cannot be reconciled")
        wave = e._require_id(reservation["wave_id"], e.WAVE_ID_RE, "wave ID")
        state = read(e.wave_path(run_dir, ex, wave))
        if (reservation["task_ids"] != state.get("task_ids") or not isinstance(reservation["task_ids"], list)
                or len(set(reservation["task_ids"])) != len(reservation["task_ids"])
                or any(not isinstance(task, str) or e.TASK_ID_RE.fullmatch(task) is None for task in reservation["task_ids"])):
            raise WorkflowError("RESOURCE_LIMIT", "retained reservation membership changed")
        for task in reservation["task_ids"]:
            identity = (ex, wave, task)
            _require_assignment_history(run_dir, ex, wave, task, assignments.get(identity))
            worker = run_dir / "worktrees" / ex / "waves" / wave / task
            branch = f"codex/{read(e.coordinator_path(run_dir, ex))['owner']}/{e._safe_id(run_dir.name)}/{e._safe_id(ex)}/{e._safe_id(wave)}/{e._safe_id(task)}"
            if (ex not in retained and state["status"] not in {"done", "failed", "superseded"}) or _present(repo, worker, branch, registered):
                occupied.add(identity)
    # Include assignments from interrupted/superseded executions even if their
    # reservation is missing. Their uncertainty consumes capacity, never frees it.
    from workflow_revision_retirement import successor_holds_physical_charge
    for assignment in assignments.values():
        pending_successor = successor_holds_physical_charge(run_dir, assignment)
        if pending_successor or _present(repo, Path(assignment["worktree"]), assignment["branch"], registered):
            occupied.add((assignment["execution_id"], assignment["wave_id"], assignment["task_id"]))
    for path in (run_dir / "execution").glob("*/coordinator.json"):
        value = read(path)
        if (value.get("status") != "done"
                or _present(repo, Path(value["integration_worktree"]), value["integration_branch"], registered)):
            occupied.add((path.parent.name, "candidate", "integration"))
    for path in (run_dir / "factory/compositions").glob("*/intent.json"):
        operation = path.parent / "operation.json"
        if (not operation.exists() or read(operation).get("status") != "complete"
                or (path.parent / "checkout").exists()):
            occupied.add(("aggregate", path.parent.name, "composition"))
    return occupied


def reserve_wave(run_dir, repo, execution_id, wave_id, task_ids):
    """Reserve a whole wave before allocating its first worktree; never guess absence."""
    from workflow_state import lock
    with lock(run_dir.parent):
        from workflow_author_operations import guard_mutation
        guard_mutation(run_dir, "admission", execution_id)
        limits = policy(run_dir, execution_id=execution_id)
        root = run_dir / "resource-reservations"
        selected = root / f"{execution_id}-{wave_id}.json"
        expected = {"schema": "workflow/wave-reservation-v1", "execution_id": execution_id,
                    "wave_id": wave_id, "task_ids": task_ids, "policy_sha256": digest(limits)}
        occupied = _occupied_worktrees(run_dir, repo, limits)
        occupied.update((execution_id, wave_id, task) for task in task_ids)
        if len(task_ids) > limits["wave_task_limit"] or len(occupied) > limits["worker_worktree_limit"]:
            raise WorkflowError("RESOURCE_LIMIT", "whole wave exceeds retained worker worktree budget; reconcile owners")
        from workflow_objectives import validate_run
        if validate_run(run_dir)[0].get("shared_admission"):
            from workflow_projects import reserve_resources
            reserve_resources(run_dir, "worktrees", [f"{execution_id}/{wave_id}/{task}" for task in task_ids])
        if selected.exists():
            if read(selected) != expected:
                raise WorkflowError("RESOURCE_LIMIT", "immutable wave reservation changed")
        else:
            write(selected, expected, exclusive=True)


def retained_capacity_blocks_next_wave(run_dir, execution_id):
    """Read-only distinction between transient waiting and frozen occupancy."""
    import workflow_execution as e
    from workflow_continuation import deferred
    if not deferred(run_dir) and not has_protected_candidates(run_dir):
        return False
    coordinator = read(e.coordinator_path(run_dir, execution_id))
    repo = Path(coordinator["git_root"])
    active = coordinator.get("active_wave")
    if active and read(e.wave_path(run_dir, execution_id, active))["status"] not in {"done", "failed", "superseded"}:
        return False
    occupied = _occupied_worktrees(run_dir, repo, policy(run_dir))
    for wave_id in coordinator["wave_ids"]:
        wave = read(e.wave_path(run_dir, execution_id, wave_id))
        if wave["status"] not in {"planned", "preparing", "blocked"}:
            continue
        requested = {(execution_id, wave_id, task) for task in wave["task_ids"]}
        if len(occupied | requested) > policy(run_dir)["worker_worktree_limit"]:
            return True
        from workflow_objectives import validate_run
        if validate_run(run_dir)[0].get("shared_admission"):
            from workflow_projects import _capacity
            rows = _capacity(run_dir.parent.parent.parent)[1]["runs"]
            own = rows.get(str(run_dir))
            if own is None:
                raise WorkflowError("RECOVERY_REQUIRED", "shared reservation is missing")
            if len(set(own["worktrees"]) | {"/".join(item) for item in requested}) > policy(run_dir)["worker_worktree_limit"]:
                return True
        return False
    return False


def has_protected_candidates(run_dir):
    """Observation trigger only; admission separately verifies exact receipts."""
    return any((run_dir / "execution").glob("*/retired-workers/*/retained.json"))


def reconcile_retired_wave(run_dir: Path, execution_id: str, wave: dict) -> None:
    """Release exact absent workers only after pending preservation has completed."""
    import workflow_execution as e
    from workflow_objectives import validate_run
    from workflow_projects import release_resources, complete_wave
    from workflow_reconcile import worker_assignments
    from workflow_revision_retirement import successor_holds_physical_charge
    if not validate_run(run_dir)[0].get("shared_admission"):
        return
    coordinator = read(e.coordinator_path(run_dir, execution_id))
    repo = Path(coordinator["git_root"])
    registered = e.worktrees(repo)
    assignments = {assignment["task_id"]: assignment for assignment in
                   worker_assignments(run_dir, execution_id=execution_id)
                   if assignment["wave_id"] == wave["wave_id"]}
    absent = []
    for task in wave["task_ids"]:
        worker = run_dir / "worktrees" / execution_id / "waves" / wave["wave_id"] / task
        branch = f"codex/{coordinator['owner']}/{e._safe_id(run_dir.name)}/{e._safe_id(execution_id)}/{e._safe_id(wave['wave_id'])}/{e._safe_id(task)}"
        assignment = assignments.get(task)
        _require_assignment_history(run_dir, execution_id, wave["wave_id"], task, assignment)
        if assignment is not None:
            if assignment["worktree"] != str(worker) or assignment["branch"] != branch:
                raise WorkflowError("RECOVERY_REQUIRED", "retired assignment resource identity changed")
            if successor_holds_physical_charge(run_dir, assignment):
                continue
        if not _present(repo, worker, branch, registered):
            absent.append(f"{execution_id}/{wave['wave_id']}/{task}")
    release_resources(run_dir, "worktrees", absent)
    complete_wave(run_dir, execution_id, wave["wave_id"])
