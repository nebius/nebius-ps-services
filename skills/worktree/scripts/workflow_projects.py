"""Durable logical-project admission and selected-home resource reservations.

Shared-capacity locks cover metadata only. The project lock also protects Git
identity observations before capacity admission. Callers journal before effects
and retain uncertain reservations; elapsed time never proves writer absence.
"""
from __future__ import annotations

import hashlib
import re
from contextlib import nullcontext
from itertools import islice
from pathlib import Path, PurePosixPath

from workflow_state import try_lock, WorkflowError, lock, read, write

SCHEMA = "workflow/project-admission-v1"
CAPACITY_SCHEMA = "workflow/shared-capacity-v2"
TERMINAL = {"cleaned", "cancelled"}
LIMITS = {"objectives": 4}


def scope(value: str) -> str:
    path = PurePosixPath(value)
    if (not value or path.is_absolute() or ".." in path.parts or "\\" in value
            or path.as_posix() != value):
        raise WorkflowError("SCOPE_INVALID", "project scope must be a canonical repository-relative path")
    return value


def overlaps(left: str, right: str) -> bool:
    left, right = scope(left), scope(right)
    return (left == "." or right == "." or left == right
            or left.startswith(right + "/") or right.startswith(left + "/"))


def project_id(common: Path, relative: str) -> str:
    return hashlib.sha256((str(common.resolve()) + "\0" + scope(relative)).encode()).hexdigest()[:24]


def registry(common: Path) -> Path:
    return common / "workflow-projects"


def _records(root: Path) -> list[dict]:
    result = []
    for path in sorted(root.glob("*.json")):
        value = read(path)
        if (value.get("schema") != SCHEMA or path.name != value.get("run_id", "") + ".json"
                or value.get("state") not in {"requested", "admitted", "allocated", "aggregation-ready", "delivered", *TERMINAL}
                or value.get("owner") not in {"implement", "agentic-sdlc"}
                or not Path(value.get("run_dir", "")).is_absolute()):
            raise WorkflowError("PROJECT_REGISTRY_INVALID", "project admission state cannot be reconciled")
        scope(value["scope"])
        result.append(value)
    return result


def records(common: Path) -> list[dict]:
    root = registry(common)
    if not root.exists():
        return []
    with lock(root):
        return _records(root)


def reserve(run_dir: Path, context: dict, home: Path, session_digest: str) -> dict:
    common = Path(context["git_common_dir"])
    relative = Path(context["project_root"]).relative_to(Path(context["git_root"])).as_posix()
    root = registry(common)
    import worktree_manager as manager
    primary, human = manager.discover_repository(Path(context["git_root"]))
    identity = {"run_id": run_dir.name, "run_dir": str(run_dir), "owner": context["owner"],
                "home": str(home), "scope": relative,
                "logical_project_root": context["project_root"], "source_root": str(primary),
                "human_checkout": str(human),
                "source_branch": context.get("source_branch"), "creation_head": context.get("source_head"),
                "git_common_dir": str(common)}
    with lock(root):
        entries = _records(root)
        existing = next((row for row in entries if row["run_id"] == run_dir.name), None)
        if existing:
            if any(existing.get(key) != value for key, value in identity.items()):
                raise WorkflowError("OWNERSHIP_INVALID", "project admission identity changed")
            return existing
        active = [row for row in entries if row["state"] not in TERMINAL]
        for row in active:
            if row["home"] != str(home):
                raise WorkflowError("HOME_CONFLICT", "active repository objectives use another native home")
            if any(overlaps(relative, claim) for claim in row["claims"]):
                raise WorkflowError("PROJECT_CONFLICT", f"continue the active {row['owner']} objective for {row['scope']}")
        value = {"schema": SCHEMA, **identity, "state": "requested", "claims": [relative],
                 "session_sha256": session_digest, "sequence": max((row["sequence"] for row in entries), default=0) + 1,
                 "outer": None, "delivery": None, "drift_rebuilds": 0, "rebuild_tokens": []}
        write(root / (run_dir.name + ".json"), value, exclusive=True)
        return value


def get(run_dir: Path) -> dict | None:
    run = read(run_dir / "run.json")
    common = Path(run["git_common_dir"])
    return next((row for row in records(common) if row["run_dir"] == str(run_dir)), None)


def update(run_dir: Path, *, expected: str, state: str, **changes) -> dict:
    run = read(run_dir / "run.json")
    root = registry(Path(run["git_common_dir"]))
    allowed = {"requested": {"admitted", "cancelled"}, "admitted": {"allocated", "cancelled"},
               "allocated": {"aggregation-ready", "cancelled"},
               "aggregation-ready": {"allocated", "delivered"}, "delivered": {"cleaned"}}
    if state not in allowed.get(expected, set()) or set(changes) - {"outer", "delivery", "drift_rebuilds"}:
        raise WorkflowError("PROJECT_TRANSITION_INVALID", "invalid project admission transition")
    with lock(root):
        row = next((item for item in _records(root) if item["run_dir"] == str(run_dir)), None)
        if row is None:
            raise WorkflowError("PROJECT_REGISTRY_INVALID", "project admission is missing")
        if row["state"] == state and all(row.get(k) == v for k, v in changes.items()):
            return row
        if row["state"] != expected:
            raise WorkflowError("PROJECT_CONFLICT", "project admission changed; reconcile before retry")
        row.update(state=state, **changes)
        write(root / (run_dir.name + ".json"), row)
        return row


def claim(run_dir: Path, paths: list[str]) -> dict:
    """Claim additional shared paths before they enter an immutable assignment."""
    paths = sorted({scope(item) for item in paths})
    run = read(run_dir / "run.json")
    root = registry(Path(run["git_common_dir"]))
    with lock(root):
        entries = _records(root)
        row = next((item for item in entries if item["run_dir"] == str(run_dir)), None)
        if row is None or row["state"] not in {"requested", "admitted", "allocated"}:
            raise WorkflowError("PROJECT_CONFLICT", "project is not accepting write claims")
        for other in entries:
            if other["run_dir"] == str(run_dir) or other["state"] in TERMINAL:
                continue
            if any(overlaps(left, right) for left in paths for right in other["claims"]):
                raise WorkflowError("PROJECT_CONFLICT", "another objective owns a requested shared path")
        row["claims"] = sorted(set(row["claims"]) | set(paths))
        write(root / (run_dir.name + ".json"), row)
        return row


def charge_rebuild(run_dir: Path, reservation: str) -> dict:
    run = read(run_dir / "run.json")
    root = registry(Path(run["git_common_dir"]))
    with lock(root):
        row = next((item for item in _records(root) if item["run_dir"] == str(run_dir)), None)
        if row is None or row["state"] != "aggregation-ready":
            raise WorkflowError("AGGREGATION_BLOCKED", "objective has no aggregation attempt")
        if reservation not in row["rebuild_tokens"]:
            # Reconciliation with newly accepted source is not a repair of an
            # issue. Preserve factual rebuilds; classify an actual build failure
            # under the shared issue policy instead of imposing another ceiling.
            row["rebuild_tokens"].append(reservation)
            row["drift_rebuilds"] += 1
            write(root / (run_dir.name + ".json"), row)
        return row


def _capacity(home: Path, *, read_record=None):
    read_record = read if read_record is None else read_record
    path = home / "workflow-capacity" / "reservations.json"
    value = read_record(path) if path.exists() else {"schema": CAPACITY_SCHEMA, "next_sequence": 1, "runs": {}}
    if value.get("schema") != CAPACITY_SCHEMA or not isinstance(value.get("runs"), dict):
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "shared capacity requires explicit quiescent upgrade")
    for row in value["runs"].values():
        if (not isinstance(row, dict)
                or set(row) != {"sequence", "admitted", "workers", "worktrees", "last_wave",
                                "waiting_waves", "active_waves", "native_ceiling"}
                or type(row["admitted"]) is not bool
                or any(type(row[k]) is not int or row[k] < 0 for k in ("sequence", "last_wave", "native_ceiling"))
                or any(not isinstance(row[k], list) or any(not isinstance(v, str) or not v for v in row[k])
                       or len(row[k]) != len(set(row[k]))
                       for k in ("workers", "worktrees", "waiting_waves", "active_waves"))):
            raise WorkflowError("CAPACITY_UNAVAILABLE", "shared capacity reservation shape is invalid")
    return path, value


def upgrade_capacity(run_dir: Path, expected_sha256: str, session: str) -> dict:
    """Explicit one-way registry upgrade with every prior reservation retained."""
    from workflow_objectives import authorize_coordinator, _writers_quiescent, TERMINAL as RUN_TERMINAL
    from workflow_resources import require_released
    from workflow_state import digest
    home = run_dir.parent.parent.parent
    with lock(run_dir.parent), lock(home / "workflow-capacity"):
        authorize_coordinator(run_dir, session, owner="agentic-sdlc")
        path = home / "workflow-capacity/reservations.json"
        current = read(path)
        if (not isinstance(expected_sha256, str) or len(expected_sha256) != 64
                or any(c not in "0123456789abcdef" for c in expected_sha256)):
            raise WorkflowError("RESOURCE_LIMIT", "capacity upgrade predecessor is invalid")
        receipt = home / "workflow-capacity/upgrades" / (expected_sha256 + ".json")
        if receipt.exists():
            saved = read(receipt)
            if (saved.get("schema") != "workflow/capacity-upgrade-v1"
                    or saved.get("before_sha256") != expected_sha256
                    or digest(saved.get("before")) != expected_sha256
                    or saved.get("after") != _upgrade_capacity_value(saved["before"])):
                raise WorkflowError("RESOURCE_LIMIT", "capacity upgrade receipt changed")
            if current == saved["after"]:
                return saved
        if digest(current) != expected_sha256:
            raise WorkflowError("RESOURCE_LIMIT", "capacity upgrade predecessor changed")
        replacement = _upgrade_capacity_value(current)
        for name, row in current["runs"].items():
            selected = Path(name)
            if (not selected.is_absolute() or selected.parent.parent.parent != home
                    or selected.parent.parent.name not in {"implement", "sdlc-runs"}):
                raise WorkflowError("RESOURCE_LIMIT", "foreign capacity owner path")
            selected_run = read(selected / "run.json")
            if selected != run_dir and selected_run.get("status") not in RUN_TERMINAL:
                raise WorkflowError("CAPACITY_WAIT", "another active run must drain before registry upgrade")
            if row["workers"] or row["active_wave"] is not None or row["waiting"]:
                raise WorkflowError("CAPACITY_WAIT", "reserved or incomplete waves prevent registry upgrade")
            _writers_quiescent(selected)
            require_released(selected)
        saved = {"schema": "workflow/capacity-upgrade-v1", "before_sha256": expected_sha256,
                 "before": current, "after": replacement}
        if receipt.exists():
            if read(receipt) != saved:
                raise WorkflowError("RESOURCE_LIMIT", "capacity upgrade checkpoint changed")
        else:
            write(receipt, saved, exclusive=True)
        write(path, replacement)
        return saved


def _upgrade_capacity_value(value):
    """Historical v1 data is read only by this explicit upgrade transaction."""
    if (not isinstance(value, dict) or set(value) != {"schema", "next_sequence", "runs"}
            or value["schema"] != "workflow/shared-capacity-v1"
            or type(value["next_sequence"]) is not int or value["next_sequence"] < 1
            or not isinstance(value["runs"], dict)):
        raise WorkflowError("RESOURCE_LIMIT", "unsupported capacity upgrade source")
    rows = {}
    for name, row in value["runs"].items():
        if (not isinstance(row, dict) or set(row) != {"sequence", "admitted", "workers", "worktrees",
                "last_wave", "waiting", "active_wave", "native_ceiling"}
                or type(row["waiting"]) is not bool or type(row["admitted"]) is not bool
                or any(type(row[k]) is not int or row[k] < 0 for k in ("sequence", "last_wave", "native_ceiling"))
                or any(not isinstance(row[k], list) or any(not isinstance(item, str) for item in row[k])
                       or len(row[k]) != len(set(row[k])) for k in ("workers", "worktrees"))):
            raise WorkflowError("RESOURCE_LIMIT", "capacity upgrade source contains unsupported claims")
        rows[name] = {key: val for key, val in row.items() if key not in {"waiting", "active_wave"}}
        rows[name].update(waiting_waves=[], active_waves=[])
    return {"schema": CAPACITY_SCHEMA, "next_sequence": value["next_sequence"], "runs": rows}


def admit(run_dir: Path) -> bool:
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        path, value = _capacity(home)
        rows = value["runs"]
        key = str(run_dir)
        if key not in rows:
            rows[key] = {"sequence": value["next_sequence"], "admitted": False,
                         "workers": [], "worktrees": [], "last_wave": 0,
                         "waiting_waves": [], "active_waves": [], "native_ceiling": 1}
            value["next_sequence"] += 1
        row = rows[key]
        queue = sorted((r["sequence"], k) for k, r in rows.items() if not r["admitted"])
        if not row["admitted"] and sum(r["admitted"] for r in rows.values()) < LIMITS["objectives"] and queue[0][1] == key:
            row["admitted"] = True
        write(path, value)
        return row["admitted"]


def _prohibited_waiter(run_dir: Path, wave_key: str) -> list[str] | None:
    """Authenticate a completed-empty allocation before taking capacity's lock.

    The project transition lock protects these owner records. Physical capacity
    remains charged; uncertainty never proves permission to exclude a waiter.
    """
    import workflow_execution as engine
    from workflow_capacity import policy, digest as policy_digest
    from workflow_resource_scopes import _raw, verify as verify_resources
    parts = wave_key.split("/")
    if (len(parts) != 2 or not engine.EXECUTION_ID_RE.fullmatch(parts[0])
            or not engine.WAVE_ID_RE.fullmatch(parts[1])):
        return None
    execution, wave_id = parts
    root = run_dir / "execution" / execution
    from workflow_support_revision import _repair_owner
    _repair_owner()
    from repair_prerequisite_work import allocation_prohibition
    proof = allocation_prohibition(run_dir, execution, wave_id)
    if not (isinstance(proof, dict)
            and proof.get("schema") == "agentic-sdlc/allocation-prohibition-v1"
            and proof.get("run_dir") == str(run_dir)
            and proof.get("execution_id") == execution and proof.get("wave_id") == wave_id):
        return None
    try:
        coordinator = engine._load_coordinator(run_dir, execution)
        run = read(run_dir / "run.json")
        wave = read(root / "waves" / (wave_id + ".json"))
        mapping = coordinator.get("task_waves")
        tasks = wave.get("task_ids")
        if (coordinator.get("schema") != engine.COORDINATOR_SCHEMA
                or coordinator.get("execution_id") != execution
                or coordinator.get("run_id") != run_dir.name
                or coordinator.get("owner") != run.get("owner")
                or coordinator.get("coordinator_session_sha256") != run.get("coordinator_session_sha256")
                or coordinator.get("status") not in {"waves_running", "repair_required"}
                or coordinator.get("active_wave") != wave_id
                or not isinstance(coordinator.get("wave_ids"), list)
                or coordinator["wave_ids"].count(wave_id) != 1
                or not isinstance(mapping, dict) or not isinstance(tasks, list)
                or not 1 <= len(tasks) <= 64
                or any(not isinstance(task, str) or not engine.TASK_ID_RE.fullmatch(task) for task in tasks)
                or len(tasks) != len(set(tasks))
                or {task for task, owner in mapping.items() if owner == wave_id} != set(tasks)
                or wave.get("schema") != engine.WAVE_SCHEMA
                or wave.get("execution_id") != execution or wave.get("wave_id") != wave_id
                or wave.get("status") != "running" or wave.get("ready_task_ids") != tasks
                or set(wave) != {"schema", "wave_id", "execution_id", "status", "task_ids",
                    "ready_task_ids", "active_task_ids", "admitted_task_ids", "capacity", "base_head",
                    "integrated_task_ids", "integration_head", "cleanup_retained", "blocker"}
                or type(wave.get("capacity")) is not int or wave["capacity"] < 1
                or any(wave.get(name) != [] for name in (
                    "active_task_ids", "admitted_task_ids", "integrated_task_ids", "cleanup_retained"))
                or wave.get("blocker") is not None or wave.get("integration_head") is not None
                or wave.get("base_head") != coordinator.get("integration_head")):
            return None
        limits = policy(run_dir, execution_id=execution)
        if (wave["capacity"] != coordinator.get("capacity") or wave["capacity"] != limits["worker_limit"]
                or coordinator.get("policy_sha256") != policy_digest(limits)
                or read(run_dir / "resource-reservations" / f"{execution}-{wave_id}.json") != {
                    "schema": "workflow/wave-reservation-v1", "execution_id": execution,
                    "wave_id": wave_id, "task_ids": tasks, "policy_sha256": policy_digest(limits)}):
            return None
        plan = Path(coordinator["plan_path"])
        if plan.parent != run_dir / "plans":
            return None
        raw_plan = _raw(plan)
        _raw(plan.with_suffix(plan.suffix + ".lock"))
        if engine.sha256_bytes(raw_plan) != coordinator.get("plan_digest"):
            return None
        frozen = engine.parse_locked_plan(raw_plan.decode("utf-8"))
        if len(frozen) > 1024 or len({task.task_id for task in frozen}) != len(frozen):
            return None
        verify_resources(run_dir, execution, plan, frozen)
        definitions = {task.task_id: engine._task_json(task) for task in frozen}
        # A directory or journal can be an interrupted allocation before the
        # task row was updated. Never infer its effects were rolled back.
        worker_root = run_dir / "worktrees" / execution / "waves" / wave_id
        paths = [worker_root,
                 root / "journals" / (wave_id + ".jsonl")]
        paths += [root / name / wave_id for name in (
            "assignments", "current-assignments", "results", "worker-results", "incoming-handoffs")]
        paths += [root / "admissions" / (task + ".json") for task in tasks]
        if any(path.exists() or path.is_symlink() for path in paths):
            return None
        empty = {"schema": engine.TASK_SCHEMA, "wave_id": wave_id, "status": "planned",
                 "assignment_digest": None, "result_digest": None, "commit": None,
                 "attempt": 0, "worker_session_hash": None, "worker_session_hash_history": [],
                 "dispatched_at": None, "worker_started_at": None, "last_heartbeat_at": None,
                 "dispatched_clock": None, "worker_started_clock": None, "last_heartbeat_clock": None,
                 "heartbeat_sequence": 0, "heartbeat_phase": None, "finish_intent": None}
        for task_id in tasks:
            task = read(root / "tasks" / wave_id / (task_id + ".json"))
            definition = definitions.get(task_id)
            if (definition is None
                    or type(task.get("attempt")) is not int or type(task.get("heartbeat_sequence")) is not int
                    or task != {**empty, "task": definition,
                                "task_definition_digest": engine.sha256_json(definition)}):
                return None
        # Exact membership excludes unlisted task rows, and bounded side ledgers
        # catch native/recovery effects that preceded their task checkpoint.
        if {path.name for path in islice((root / "tasks" / wave_id).iterdir(), 65)} != {
                task + ".json" for task in tasks}:
            return None
        for directory, ledger in ((root / "recoveries", "recovery"),
                                  (run_dir / "factory/native-launches", "native"),
                                  (root / "sessions", "session"),
                                  (run_dir / "factory/sessions", "session")):
            if directory.is_symlink():
                return None
            if not directory.exists():
                continue
            entries = list(islice(directory.iterdir(), 1025))
            if len(entries) > 1024:
                return None
            for path in entries:
                if ledger == "recovery":
                    if (not re.fullmatch(r"TASK-[0-9]{3,}-[1-9][0-9]*-[0-9a-f]{64}\.json", path.name)
                            or any(path.name.startswith(task + "-") for task in tasks)):
                        return None
                    continue
                # Retired launches retain their original identity record. Its
                # presence still fences the exact wave, even after termination.
                record = read(path.with_name(path.name.removesuffix(".retired.json") + ".json")
                              if ledger == "native" and path.name.endswith(".retired.json") else path)
                if (ledger == "native" and (record.get("schema") != "workflow/native-launch-v1"
                                            or record.get("run_id") != run_dir.name)
                        or ledger == "session" and set(record) != {
                            "execution_id", "wave_id", "task_id", "worker_session_hash"}
                        or not isinstance(record.get("execution_id"), str)
                        or not engine.EXECUTION_ID_RE.fullmatch(record["execution_id"])
                        or not isinstance(record.get("wave_id"), str)
                        or not engine.WAVE_ID_RE.fullmatch(record["wave_id"])
                        or not isinstance(record.get("task_id"), str)
                        or not engine.TASK_ID_RE.fullmatch(record["task_id"])
                        or (record.get("execution_id"), record.get("wave_id")) == (execution, wave_id)):
                    return None
        # Runtime leases are observed under their own lock, before capacity.
        resources = run_dir.parents[2] / "workflow-resources"
        if resources.exists() or resources.is_symlink():
            with lock(resources):
                entries = list(islice(resources.glob("*.json"), 1025))
                if len(entries) > 1024:
                    return None
                for path in entries:
                    lease = read(path)
                    if (lease.get("schema") != "workflow/runtime-lease-v1"
                            or lease.get("status") not in {"active", "released"}
                            or (lease.get("run_dir"), lease.get("execution_id"), lease.get("wave_id"))
                            == (str(run_dir), execution, wave_id)):
                        return None
        integration = run_dir / "worktrees" / execution / "integration"
        engine._reject_symlink_components(integration, "waiting integration")
        engine._reject_symlink_components(worker_root, "waiting worker path")
        if (coordinator.get("integration_worktree") != str(integration)
                or engine.git_root(integration) != integration
                or engine.git_common_dir(integration) != Path(run["git_common_dir"])
                or coordinator.get("git_common_dir") != run["git_common_dir"]
                or engine.head(integration) != wave["base_head"]
                or engine.branch(integration) != coordinator.get("integration_branch")):
            return None
        # NUL-delimited porcelain preserves paths containing whitespace. All
        # commands use the existing owned process/capture bound, never Git writes.
        listed = engine._git_process(["git", "worktree", "list", "--porcelain", "-z"], integration)
        if listed.returncode != 0 or listed.stderr or not listed.stdout.endswith(b"\0\0"):
            return None
        records = listed.stdout[:-2].split(b"\0\0")
        if len(records) > 1024:
            return None
        registered = {}
        for record in records:
            fields = record.split(b"\0")
            first = fields[0]
            if not first.startswith(b"worktree "):
                return None
            path = Path(first.removeprefix(b"worktree ").decode("utf-8"))
            if not path.is_absolute() or path in registered:
                return None
            attributes = [field.decode("utf-8").partition(" ") for field in fields]
            if len({key for key, _, _ in attributes}) != len(attributes):
                return None
            registered[path] = {key: value for key, _, value in attributes}
        if (integration not in registered
                or registered[integration].get("HEAD") != wave["base_head"]
                or registered[integration].get("branch") != "refs/heads/" + coordinator["integration_branch"]
                or any(path == worker_root or worker_root in path.parents for path in registered)):
            return None
        for task_id in tasks:
            branch = (f"codex/{coordinator['owner']}/{engine._safe_id(run_dir.name)}/"
                      f"{engine._safe_id(execution)}/{engine._safe_id(wave_id)}/{engine._safe_id(task_id)}")
            observed = engine._git_process(["git", "show-ref", "--exists", "refs/heads/" + branch], integration)
            if observed.returncode != 2:  # Only Git's explicit missing-ref outcome proves absence.
                return None
    except (OSError, WorkflowError, engine.ExecutionError, KeyError, TypeError, ValueError):
        return None  # Unsafe/missing state cannot prove a completed-empty waiter.
    return [wave_key + "/" + task for task in tasks]


def _waiter_still_empty(row, wave, proof):
    """Recheck same-run queue and complete physical charge under capacity lock."""
    position, identities = proof
    return (wave in row["waiting_waves"] and row["waiting_waves"].index(wave) == position
            and wave not in row["active_waves"]
            and not any(item.startswith(wave + "/") for item in row["workers"])
            and sorted(item for item in row["worktrees"] if item.startswith(wave + "/")) == sorted(identities))


def reserve_resources(run_dir: Path, kind: str, identities: list[str], *, ceiling: int | None = None) -> list[str]:
    # Direct callers need the same serialization as execution transitions. Do
    # not inspect a peer run while holding only this project's transition lock.
    with lock(run_dir.parent) if kind == "workers" else nullcontext():
        return _reserve_resources(run_dir, kind, identities, ceiling=ceiling)


def _reserve_resources(run_dir: Path, kind: str, identities: list[str], *, ceiling: int | None = None) -> list[str]:
    """Atomic full-wave physical claims or partial worker-slot admission.

Replays retain existing claims. Partial allocation is allowed only for workers;
an empty result means wait, not a failed task or permission to oversubscribe.
"""
    diagnostic = kind == "diagnostics"
    if diagnostic:
        if any(not item.startswith("diagnostic/") for item in identities):
            raise WorkflowError("RESOURCE_LIMIT", "diagnostic reservation identity is invalid")
        kind = "workers"
    if (kind not in {"workers", "worktrees"} or len(identities) != len(set(identities))
            or any(not isinstance(item, str) or not item or len(item) > 512 for item in identities)
            or ceiling is not None and (type(ceiling) is not int or ceiling < 0)):
        raise WorkflowError("RESOURCE_LIMIT", "invalid shared resource reservation")
    from workflow_capacity import (policy, SCHEMA as POLICY_SCHEMA, _memory_sample,
                                   _memory_admits, _cpu_sample, _cpu_admits)
    limits = policy(run_dir)
    if limits["schema"] != POLICY_SCHEMA:
        raise WorkflowError("WORKFLOW_UPGRADE_REQUIRED", "new reservations require the current run policy")
    wave_keys = {item.rsplit("/", 1)[0] for item in identities}
    if kind == "workers" and not diagnostic and len(wave_keys) > 1:
        raise WorkflowError("RESOURCE_LIMIT", "one reservation may admit only one frozen wave")
    home = run_dir.parent.parent.parent
    prohibited = {}
    if kind == "workers" and not diagnostic and identities:
        # Same-run lifecycle writers are serialized by the project lock. The
        # atomic capacity read is a candidate list, never the final reservation.
        snapshot = _capacity(home)[1]["runs"].get(str(run_dir))
        if (snapshot is not None and len(snapshot["waiting_waves"]) <= 64
                and any(identity not in snapshot["workers"] for identity in identities)):
            for position, waiting in enumerate(snapshot["waiting_waves"]):
                if waiting not in wave_keys and (physical := _prohibited_waiter(run_dir, waiting)) is not None:
                    prohibited[waiting] = (position, physical)
    with lock(home / "workflow-capacity"):
        path, value = _capacity(home)
        rows = value["runs"]
        row = rows.get(str(run_dir))
        if row is None or not row["admitted"]:
            raise WorkflowError("CAPACITY_WAIT", "objective is waiting for shared capacity")
        held = set(row[kind])
        pending = [item for item in identities if item not in held]
        sample = _memory_sample() if kind == "workers" and pending else None
        cpu_ready = sample is None or _cpu_admits(_cpu_sample(sample))
        resource_ready = sample is None or _memory_admits(limits, sample) and cpu_ready
        if kind == "workers" and pending and not diagnostic:
            wave = next(iter(wave_keys))
            if wave not in row["waiting_waves"] and wave not in row["active_waves"]:
                row["waiting_waves"].append(wave)
            waiting = [(item["last_wave"], item["sequence"], position, key, waiting_wave)
                       for key, item in rows.items()
                       if item["admitted"] and cpu_ready and _memory_admits(policy(Path(key)), sample)
                       for position, waiting_wave in enumerate(item["waiting_waves"])
                       if not (key == str(run_dir) and waiting_wave != wave
                               and waiting_wave in prohibited
                               and _waiter_still_empty(item, waiting_wave, prohibited[waiting_wave]))]
            if not resource_ready or (wave not in row["active_waves"]
                                    and min(waiting)[3:] != (str(run_dir), wave)):
                write(path, value)
                return [item for item in identities if item in held]
        limit = limits["worker_limit" if kind == "workers" else "worker_worktree_limit"]
        available = max(0, limit - len(held))
        if not resource_ready:
            available = 0
        if kind == "workers":
            row["native_ceiling"] = 1 if ceiling is None else ceiling
            native = min([row["native_ceiling"], *[item["native_ceiling"] for item in rows.values()
                                                   if item["workers"]]])
            available = min(available, max(0, native - sum(len(r[kind]) for r in rows.values())))
        if kind == "worktrees" and len(pending) > available:
            raise WorkflowError("CAPACITY_WAIT", "whole wave is waiting for shared worktree capacity")
        admitted = pending[:available]
        row[kind] = sorted(held | set(admitted))
        if kind == "workers" and admitted and not diagnostic:
            row["active_waves"] = sorted(set(row["active_waves"]) | {wave})
            row["waiting_waves"] = [item for item in row["waiting_waves"] if item != wave]
        write(path, value)
        return [item for item in identities if item in held or item in admitted]


def complete_wave(run_dir: Path, execution_id: str, wave_id: str) -> None:
    """Rotate fairness only after the owner's full-wave cleanup barrier."""
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        path, value = _capacity(home)
        row = value["runs"].get(str(run_dir))
        wave = execution_id + "/" + wave_id
        if row is None or any(item.startswith(wave + "/") for item in row["workers"]):
            raise WorkflowError("CLEANUP_REQUIRED", "wave still holds shared worker slots")
        if wave not in row["active_waves"] and wave not in row["waiting_waves"]:
            return
        row["active_waves"] = [item for item in row["active_waves"] if item != wave]
        row["waiting_waves"] = [item for item in row["waiting_waves"] if item != wave]
        row["last_wave"] = max((item["last_wave"] for item in value["runs"].values()), default=0) + 1
        write(path, value)


def retain_deferred_integration(run_dir: Path, execution: str, *, recovery_operation=None) -> None:
    """Account for an existing frozen tree, never allocate another resource.

    Accurate occupancy may exceed the admission ceiling. New reservations stay
    blocked; hiding an already existing retained tree would undercount usage.
    """
    from workflow_continuation import verify_deferred
    from workflow_execution import execution_dir
    with lock(run_dir.parent), try_lock(execution_dir(run_dir, execution)):
        if recovery_operation is None:
            retained = verify_deferred(run_dir, execution)
        else:
            from workflow_unresolved_recovery import _verify_pending_deferral
            retained = _verify_pending_deferral(run_dir, execution, recovery_operation)
        if retained["coordinator"] is None:
            raise WorkflowError("OWNERSHIP_INVALID", "unprepared deferral has no integration resource")
        home = run_dir.parent.parent.parent
        with lock(home / "workflow-capacity"):
            path, value = _capacity(home)
            row = value["runs"].get(str(run_dir))
            if row is None or not row["admitted"] or row["workers"]:
                raise WorkflowError("RECOVERY_REQUIRED", "retained integration needs an admitted quiescent owner")
            row["worktrees"] = sorted(set(row["worktrees"]) | {f"deferred/{execution}/integration"})
            write(path, value)


def release_resources(run_dir: Path, kind: str, identities: list[str]) -> None:
    """Called only after the execution owner proves termination or removal."""
    if kind == "diagnostics":
        if any(not item.startswith("diagnostic/") for item in identities):
            raise WorkflowError("RESOURCE_LIMIT", "diagnostic reservation identity is invalid")
        kind = "workers"
    if kind not in {"workers", "worktrees"}:
        raise WorkflowError("RESOURCE_LIMIT", "invalid resource kind")
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        path, value = _capacity(home)
        row = value["runs"].get(str(run_dir))
        if row is None:
            raise WorkflowError("CAPACITY_UNAVAILABLE", "shared resource owner is missing")
        row[kind] = sorted(set(row[kind]) - set(identities))
        write(path, value)


def release(run_dir: Path) -> None:
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        path, value = _capacity(home)
        row = value["runs"].get(str(run_dir))
        if row is None:
            return
        if row["workers"] or row["worktrees"]:
            raise WorkflowError("CLEANUP_REQUIRED", "shared resource reservations remain")
        del value["runs"][str(run_dir)]
        write(path, value)


def require_resource(run_dir: Path, kind: str, identity: str) -> None:
    if kind not in {"workers", "worktrees"}:
        raise WorkflowError("RESOURCE_LIMIT", "invalid shared resource kind")
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        _path, value = _capacity(home)
        row = value["runs"].get(str(run_dir))
        if row is None or not row["admitted"] or identity not in row[kind]:
            raise WorkflowError("CAPACITY_WAIT", "task has no shared resource reservation")


def require_released(run_dir: Path, identities: list[str]) -> None:
    """Verify a prelaunch fallback retains no native worker claims."""
    home = run_dir.parent.parent.parent
    with lock(home / "workflow-capacity"):
        _path, value = _capacity(home)
        if any(set(identities) & set(row["workers"]) for row in value["runs"].values()):
            raise WorkflowError("CLEANUP_REQUIRED", "diagnostic worker claims remain")
