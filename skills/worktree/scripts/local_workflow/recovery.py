"""Stopped, journaled recovery of one accepted local delivery task.

This is a root-owned amendment, never a worker scope expansion. The two SQLite
owners and their config files remain fenced until the same immutable journal is
fully applied. Old attempts, pins, candidates and request records are retained.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from contextlib import ExitStack
from pathlib import Path

from . import capacity, hosts, runner, workspace
from .project_store import ProjectStore
from .store import ACTIVE, Store, paths_conflict, validate_write_path


class RecoveryError(runner.RunnerError):
    """Recovery needs a current authorized predecessor or reconciled effects."""


def _immutable(path, value):
    path = Path(path)
    if path.exists():
        if runner.read_json(path) != value:
            raise RecoveryError("Immutable recovery record differs")
        return
    runner.write_json(path, value)
    path.chmod(0o400)


def _artifact(binding):
    if type(binding) is not dict or set(binding) != {"path", "sha256"}:
        raise RecoveryError("Recovery artifact needs exact path and SHA256")
    path = Path(binding["path"])
    if not path.is_absolute() or any(parent.is_symlink() for parent in path.parents):
        raise RecoveryError("Recovery artifact must use an absolute real path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size > 16 * 1024 * 1024
            or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o077
        ):
            raise RecoveryError("Unsafe recovery artifact")
        data = stream.read()
    if hashlib.sha256(data).hexdigest() != binding["sha256"]:
        raise RecoveryError("Recovery artifact changed")
    value = json.loads(data)
    if type(value) is not dict:
        raise RecoveryError("Recovery artifact must be an object")
    return value


def item_binding(item):
    return {key: value for key, value in item.items() if key != "updated_at"}


def task_binding(task):
    return {
        key: value
        for key, value in task.items()
        if key not in {"updated_at", "heartbeat_at", "recovery", "capacity_lease"}
    }


def predecessor(config, item, run, task):
    """Public request-binding helper; no writes, inference or budget mutation."""
    return {
        "project_config": runner.digest(config),
        "item": runner.digest(item_binding(item)),
        "plan": runner.digest(run["plan"]),
        "release": runner.digest(run["metadata"]["release"]),
        "task": runner.digest(task_binding(task)),
        "attempt": task["attempt"],
        "result": runner.digest(task["result"]),
    }


def _request(value):
    required = {
        "schema",
        "id",
        "project_id",
        "item_id",
        "run_id",
        "task_id",
        "predecessor",
        "added_paths",
        "mode",
        "candidate",
        "authorization",
        "upgrade_runtime",
    }
    optional = {"replacement_release", "hold_resolution"}
    if (
        type(value) is not dict
        or not required <= value.keys()
        or value.keys() - required - optional
    ):
        raise RecoveryError("Invalid recovery request fields")
    if value["schema"] != "local-workflow/recovery-v1":
        raise RecoveryError("Unsupported recovery request")
    if runner.contains_sensitive(json.dumps(value)):
        raise RecoveryError("Recovery request contains sensitive material")
    for key in ("id", "project_id", "item_id", "run_id", "task_id"):
        if not isinstance(value[key], str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value[key]
        ):
            raise RecoveryError("Invalid recovery identifier")
    if (
        type(value["mode"]) is not str
        or value["mode"] not in {"coding", "validation_only", "runtime_only"}
        or type(value["upgrade_runtime"]) is not bool
    ):
        raise RecoveryError("Invalid recovery mode or upgrade instruction")
    binding = value["predecessor"]
    hashes = {"project_config", "item", "plan", "release", "task", "result"}
    if (
        type(binding) is not dict
        or set(binding) != hashes | {"attempt"}
        or type(binding["attempt"]) is not int
        or binding["attempt"] < 0
        or any(
            type(binding[key]) is not str
            or not re.fullmatch(r"[a-f0-9]{64}", binding[key])
            for key in hashes
        )
    ):
        raise RecoveryError("Recovery predecessor needs exact digests and attempt")
    paths = value["added_paths"]
    if (
        type(paths) is not list
        or any(type(path) is not str for path in paths)
        or len(set(paths)) != len(paths)
    ):
        raise RecoveryError("Recovery additions must be unique exact paths")
    for path in paths:
        validate_write_path(path)
        if path.endswith("/**"):
            raise RecoveryError("Recovery additions must be narrowly named files")
    if value["mode"] == "runtime_only" and (
        paths or not value["upgrade_runtime"] or "hold_resolution" in value
    ):
        raise RecoveryError("Runtime-only updates cannot change scope or resolve holds")
    authority = value["authorization"]
    if (
        type(authority) is not dict
        or set(authority) != {"reason", "evidence"}
        or any(
            type(authority[key]) is not str or not authority[key].strip()
            for key in authority
        )
    ):
        raise RecoveryError("Root authorization and reason must be retained")
    return value


def _quiescent(directory, store, run_id):
    if any(
        task["status"] in ACTIVE for task in store.list_tasks(run_id)
    ) or store.operations(run_id, pending_only=True):
        raise RecoveryError("Unknown or active task effects require reconciliation")
    # The exact owned subprocess ledger, not a process-name/liveness guess.
    invocations = {
        path.parent
        for root in ("attempts", "delivery-checks", "delivery-resolution")
        for pattern in ("stage.json", "launch.json")
        for path in (Path(directory) / root).rglob(pattern)
    }
    for invocation in invocations:
        if hosts.inspect_invocation(invocation).get("quiescent") is not True:
            raise RecoveryError("Recorded native or check invocation is not quiescent")
    with store._connection() as connection:
        launched = connection.execute(
            "SELECT task_id,attempt,launch_json FROM attempts WHERE run_id=? AND launch_json IS NOT NULL",
            (run_id,),
        ).fetchall()
    for row in launched:
        attempt_root = (
            Path(directory) / "attempts" / f"{row['task_id']}-{row['attempt']}"
        )
        expected = json.loads(row["launch_json"]).get("invocation")
        if not expected or not any(
            runner.read_json(path).get("invocation") == expected
            for path in attempt_root.rglob("launch.json")
        ):
            raise RecoveryError("Original launch is missing its process closure ledger")


def _schema(store):
    with store._connection() as connection:
        return {
            "version": connection.execute("PRAGMA user_version").fetchone()[0],
            "tables": [
                dict(row)
                for row in connection.execute(
                    "SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ],
        }


def _cancelled(project_store, store, run_id):
    return (
        project_store.project()["state"] in {"cancelled", "cancelling"}
        or store.get_run(run_id)["cancel_requested"]
    )


def _abort_unprojected(project_store, store, request, journal_dir):
    identifier = request["id"]
    project_journal, run_journal = (
        project_store.amendment(identifier),
        store.amendment(identifier),
    )
    if any(
        row and row["state"] not in {"prepared", "aborted"}
        for row in (project_journal, run_journal)
    ):
        return None
    for owner, row in ((project_store, project_journal), (store, run_journal)):
        if row and row["state"] == "prepared":
            owner.abort_amendment(identifier)
    result = {
        "status": "cancelled",
        "amendment_id": identifier,
        "run_id": request["run_id"],
        "task_id": request["task_id"],
    }
    _immutable(journal_dir / "completed.json", result)
    return result


def _projection(path, old, new):
    current = runner.read_json(path)
    if current == new:
        return
    if current != old:
        raise RecoveryError("Configuration projection changed outside recovery")
    runner.write_json(path, new)


def _build(directory, request, project_store, config, item, store, run, task, release):
    if request["predecessor"] != predecessor(config, item, run, task):
        raise RecoveryError("Stale recovery predecessor")
    if run["metadata"].get("project_id") != config["project_id"]:
        raise RecoveryError("Run is not owned by the accepted project")
    # Intake materializes its documented default procedure into the run only.
    # Keep each original projection rather than rewriting either old contract.
    materialized = json.loads(json.dumps(item["plan"]))
    for row in materialized["tasks"]:
        row.setdefault("procedures", ["sdlc-implement-plan"])
    if materialized != run["plan"]:
        raise RecoveryError("Project and run plan disagree")
    runtime_only = request["mode"] == "runtime_only"
    if task["status"] != "blocked" or (
        not runtime_only and task["attempt"] >= task["max_attempts"]
    ):
        raise RecoveryError("Recovery needs a blocked task with remaining budget")
    if (
        project_store.project()["state"] in {"cancelled", "cancelling", "completed"}
        or run["cancel_requested"]
    ):
        raise RecoveryError("Cancellation or completion overrides recovery")
    plan = json.loads(json.dumps(run["plan"]))
    target = next(row for row in plan["tasks"] if row["id"] == task["id"])
    additions = request["added_paths"]
    if any(path in target["write_paths"] for path in additions):
        raise RecoveryError("Recovery addition is already in the original scope")
    target["write_paths"] += additions
    project_plan = json.loads(json.dumps(item["plan"]))
    next(row for row in project_plan["tasks"] if row["id"] == task["id"])[
        "write_paths"
    ] += additions
    spec = {
        **item["spec"],
        "write_paths": list(item["spec"]["write_paths"]),
        "plan": project_plan,
    }
    for path in additions:
        if path not in spec["write_paths"]:
            spec["write_paths"].append(path)
    for path in additions:
        if any(
            paths_conflict(path, forbidden)
            for forbidden in spec.get("forbidden_write_paths", [])
        ):
            raise RecoveryError("Recovery addition overlaps a protected path")
        for sibling in project_store.items():
            if (
                sibling["id"] != item["id"]
                and sibling["state"] not in {"delivered", "cancelled"}
                and any(
                    paths_conflict(path, other)
                    for other in sibling["spec"]["write_paths"]
                )
            ):
                raise RecoveryError("Recovery addition overlaps an unfinished batch")
    hold = spec.get("hold_reason")
    if hold and not runtime_only:
        evidence = _artifact(request.get("hold_resolution"))
        expected = {
            "schema": "local-workflow/hold-resolution-v1",
            "project_id": config["project_id"],
            "item_id": item["id"],
            "hold_reason": hold,
            "predecessor": request["predecessor"],
            "resolved": True,
        }
        if (
            evidence.get("resolved") is not True
            or any(evidence.get(key) != value for key, value in expected.items())
            or not evidence.get("evidence")
        ):
            raise RecoveryError("Hold resolution is not bound to the original hold")
        spec.pop("hold_reason")
    elif "hold_resolution" in request:
        raise RecoveryError("Recovery has no matching hold")
    from .project import validate_item_plan

    validate_item_plan(spec, project_plan, config["profile"])
    capture = runner.read_json(run["metadata"]["capture_path"])
    seed = _artifact(request["candidate"])
    workspace.validate_salvage(capture, seed, target["write_paths"])
    if seed["task_id"] != task["id"] or seed["source_attempt"] != task["attempt"]:
        raise RecoveryError("Recovery candidate belongs to another stopped attempt")
    selected = release or request.get("replacement_release")
    if request["upgrade_runtime"]:
        if not selected or (
            release is not None
            and request.get("replacement_release", release) != release
        ):
            raise RecoveryError("Runtime upgrade needs an exact replacement pin")
        runner.verify_release(selected)
    elif selected is not None:
        raise RecoveryError("Runtime change requires explicit stopped upgrade")
    else:
        selected = run["metadata"]["release"]
    runner.verify_release(run["metadata"]["release"])
    runner.verify_release(config["release"])
    recovery = {
        "amendment_id": request["id"],
        "mode": request["mode"],
        "seed": seed,
        "authorization": request["authorization"],
        "added_paths": additions,
        "checks_digest": runner.digest(target["checks"]),
        "from_attempt": task["attempt"],
    }
    metadata = {
        **run["metadata"],
        "release": selected,
        "task_recovery": {
            **run["metadata"].get("task_recovery", {}),
            task["id"]: recovery,
        },
    }
    if runtime_only:
        metadata = {**run["metadata"], "release": selected}
    backlog = [
        spec if row["id"] == item["id"] else row["spec"]
        for row in project_store.items()
    ]
    new_config = {
        **config,
        "release": selected if request["upgrade_runtime"] else config["release"],
        "backlog_digest": runner.digest(
            {"objective": config["objective"], "items": backlog}
        ),
    }
    if runtime_only:
        new_config = {**config, "release": selected}
    old_run_config = runner.read_json(Path(item["run_dir"]) / "run.json")
    if old_run_config["release"] != run["metadata"]["release"]:
        raise RecoveryError("Run configuration differs from its selected release")
    return {
        "schema": "local-workflow/amendment-journal-v1",
        "original_schemas": {"project": _schema(project_store), "run": _schema(store)},
        "request": request,
        "project": {
            "expected_config": config,
            "expected_item": item,
            "replacement_config": new_config,
            "replacement_spec": spec,
            "replacement_plan": project_plan,
            "reason": request["authorization"]["reason"],
            "preserve_work": runtime_only,
        },
        "run": {
            "expected_run": run,
            "expected_task": task_binding(task),
            "replacement_plan": plan,
            "replacement_metadata": metadata,
            "recovery": recovery,
            "reason": request["authorization"]["reason"],
        },
        "run_config": {
            "old": old_run_config,
            "new": {**old_run_config, "release": selected},
        },
        "run_dir": item["run_dir"],
    }


def apply(project_dir, request_path, *, release=None):
    """Apply/reconcile one immutable amendment, without running code or checks."""
    if os.environ.get("LOCAL_WORKFLOW_CHILD") == "1":
        raise RecoveryError("Recovery amendments belong to the root owner")
    directory = Path(project_dir).resolve(strict=True)
    request = _request(runner.read_json(request_path))
    with runner.file_lock(directory / "project.execute.lock"), ExitStack() as locks:
        config = runner.read_json(directory / "project.json")
        if (
            request["project_id"] != config["project_id"]
            or Path(config["database"]) != directory / "project.sqlite"
        ):
            raise RecoveryError("Recovery project binding differs")
        project_store = ProjectStore(config["database"], create=False)
        items = project_store.items()
        item = next((row for row in items if row["id"] == request["item_id"]), None)
        if item is None or not item["run_dir"]:
            raise RecoveryError("Recovery needs an existing bound task")
        journal_dir = directory / "amendments" / request["id"]
        journal_file = journal_dir / "journal.json"
        journal = runner.read_json(journal_file) if journal_file.exists() else None
        if journal and journal["request"] != request:
            raise RecoveryError("Amendment id already binds another request")
        run_config = runner.read_json(Path(item["run_dir"]) / "run.json")
        store = Store(run_config["database"], create=False)
        if run_config["run_id"] != request["run_id"]:
            raise RecoveryError("Recovery run binding differs")
        if (journal_dir / "completed.json").exists():
            completed = runner.read_json(journal_dir / "completed.json")
            if completed["status"] == "cancelled":
                for row in (
                    project_store.amendment(request["id"]),
                    store.amendment(request["id"]),
                ):
                    if row and row["state"] != "aborted":
                        raise RecoveryError("Aborted recovery has a projected journal")
                return completed
            if (
                project_store.amendment(request["id"])["state"] != "complete"
                or store.amendment(request["id"])["state"] != "completed"
            ):
                raise RecoveryError("Recovery completion disagrees with its journals")
            return completed
        # A project runtime upgrade affects dispatch of every bound batch. Hold
        # their ordinary execution locks in stable order and prove all stopped.
        for row in sorted(
            (value for value in items if value["run_dir"]),
            key=lambda value: value["run_dir"],
        ):
            run_dir = Path(row["run_dir"])
            locks.enter_context(runner.file_lock(run_dir / "execute.lock"))
            peer_config = runner.read_json(run_dir / "run.json")
            peer_store = Store(peer_config["database"], create=False)
            _quiescent(run_dir, peer_store, peer_config["run_id"])
        if any(row["state"] in {"planning", "unknown"} for row in items):
            raise RecoveryError("Unresolved planning item prevents recovery")
        # Planners use intent/native/review artifacts, not runner stage.json.
        # Inspect original launch records even when an old runtime had no slots.
        planning = directory / "planning"
        invocations = {
            path.parent
            for role in ("native", "review")
            for pattern in ("launch.json", "stage.json")
            for path in planning.glob(f"*/*/{role}/{pattern}")
        }
        for invocation in invocations:
            if hosts.inspect_invocation(invocation).get("quiescent") is not True:
                raise RecoveryError("Unknown planning writer prevents recovery")
        with store._connection() as connection:
            has_slots = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name='native_slots'"
            ).fetchone()
        if has_slots and store.native_slots(
            active_only=True, project_id=config["project_id"]
        ):
            raise RecoveryError("Unreleased native capacity prevents recovery")
        if capacity.default_path().exists():
            run_ids = {
                runner.read_json(Path(row["run_dir"]) / "run.json")["run_id"]
                for row in items
                if row["run_dir"]
            }
            run_dirs = {row["run_dir"] for row in items if row["run_dir"]}
            for lease in capacity.Capacity(create=False).active():
                owner = lease["owner"]
                if (
                    owner.get("project_id") == config["project_id"]
                    or owner.get("project_dir") == str(directory)
                    or owner.get("run_id") in run_ids
                    or owner.get("run_dir") in run_dirs
                ):
                    raise RecoveryError(
                        "Unreleased shared native capacity prevents recovery"
                    )
        if journal is None:
            project_store.require_ready()
            run = store.get_run(request["run_id"])
            task = store.get_task(request["run_id"], request["task_id"])
            journal = _build(
                directory,
                request,
                project_store,
                config,
                item,
                store,
                run,
                task,
                release,
            )
            runner.private_directory(journal_dir)
            _immutable(journal_dir / "request.json", request)
            _immutable(journal_file, journal)
        else:
            _artifact(request["candidate"])
            runner.verify_release(journal["project"]["replacement_config"]["release"])
            if (
                release is not None
                and release != journal["project"]["replacement_config"]["release"]
            ):
                raise RecoveryError("Replay replacement pin differs")
            capture = runner.read_json(
                journal["run"]["expected_run"]["metadata"]["capture_path"]
            )
            target = next(
                task
                for task in journal["run"]["replacement_plan"]["tasks"]
                if task["id"] == request["task_id"]
            )
            workspace.validate_salvage(
                capture, journal["run"]["recovery"]["seed"], target["write_paths"]
            )
        project_store.upgrade_schema()
        store.upgrade_schema()
        if _cancelled(project_store, store, request["run_id"]):
            aborted = _abort_unprojected(project_store, store, request, journal_dir)
            if aborted:
                return aborted
        try:
            project_store.begin_amendment(request["id"], **journal["project"])
            store.begin_amendment(request["id"], **journal["run"])
        except ValueError:
            if _cancelled(project_store, store, request["run_id"]):
                aborted = _abort_unprojected(project_store, store, request, journal_dir)
                if aborted:
                    return aborted
            raise
        if _cancelled(project_store, store, request["run_id"]):
            aborted = _abort_unprojected(project_store, store, request, journal_dir)
            if aborted:
                return aborted
        project_store.apply_amendment(request["id"])
        store.apply_amendment(request["id"])
        _projection(
            directory / "project.json",
            journal["project"]["expected_config"],
            journal["project"]["replacement_config"],
        )
        _projection(
            Path(journal["run_dir"]) / "run.json",
            journal["run_config"]["old"],
            journal["run_config"]["new"],
        )
        store.finish_amendment(request["id"])
        # Project eligibility is the final paired publication: a watching
        # coordinator must never see active work with an unfinished run journal.
        project_store.finish_amendment(request["id"])
        result = {
            "status": "runtime_updated"
            if request["mode"] == "runtime_only"
            else "recovered",
            "amendment_id": request["id"],
            "run_id": request["run_id"],
            "task_id": request["task_id"],
            "mode": request["mode"],
            "consumed_attempts": journal["run"]["expected_task"]["attempt"],
            "max_attempts": journal["run"]["expected_task"]["max_attempts"],
        }
        _immutable(journal_dir / "completed.json", result)
        return result
