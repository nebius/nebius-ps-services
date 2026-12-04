"""Read-only verification of the shared local runner's current contracts.

Never instantiate a controller, create a Store, replay an operation or execute
code named by evidence. SQLite is opened read-only with query_only enabled.
Native activity is sampled supervisor evidence, not a claim of useful progress.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


# Lifecycle and statistics entrypoints also import this module directly.
# Resolve only the sibling catalog; never import code named by observed records.
_ENGINE_SCRIPTS = str(Path(__file__).resolve().parents[2] / "worktree/scripts")
if _ENGINE_SCRIPTS not in sys.path:
    sys.path.insert(0, _ENGINE_SCRIPTS)


class ObservationIncomplete(ValueError):
    """The available observations cannot prove a required live capability."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def session_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def read(path):
    from implement_catalog import safe_bytes
    return json.loads(safe_bytes(Path(path)))


def write(path, value, *, exclusive=False):
    """Verifier evidence only; this function never writes runner state."""
    path = Path(path)
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("evidence path contains a symlink")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    content = json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if exclusive:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as stream:
            stream.write(content)
    else:
        from implement_reporting import write_private
        write_private(path, content)


@contextmanager
def connection(database):
    database = Path(database)
    for path in (database, database.parent):
        info = path.lstat()
        if (path.is_symlink() or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise ValueError("runner database must be owned and private")
    if not stat.S_ISREG(database.stat().st_mode) or database.stat().st_nlink != 1:
        raise ValueError("runner database must be a regular single-link file")
    db = None
    try:
        db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("unsupported runner database schema")
        db.execute("BEGIN")
        yield db
    except sqlite3.Error as error:
        raise ObservationIncomplete("SQLite observation is unavailable") from error
    finally:
        if db is not None:
            db.close()


def _rows(db, table, run_id, limit):
    rows = [dict(row) for row in db.execute(
        f"SELECT * FROM {table} WHERE run_id=? LIMIT ?", (run_id, limit + 1))]
    if len(rows) > limit:
        raise ObservationIncomplete("runner observation exceeds its bounded inventory")
    for row in rows:
        for field in list(row):
            if field.endswith("_json"):
                raw = row.pop(field)
                row[field[:-5]] = json.loads(raw) if raw is not None else None
    return rows


def snapshot(run_dir, *, history=False):
    from implement_lifecycle import _reject_symlink_components
    _reject_symlink_components(Path(run_dir))
    run_dir = Path(run_dir).resolve(strict=True)
    config = read(run_dir / "run.json")
    state_root = run_dir.parent.parent
    database = state_root / "state.sqlite"
    if (config.get("schema") != "local-workflow/run-v1"
            or re.fullmatch("[0-9a-f]{32}", run_dir.name) is None
            or config.get("run_id") != run_dir.name
            or config.get("database") != str(database)
            or run_dir.parent.name != "runs"):
        raise ValueError("shared runner identity is invalid")
    with connection(database) as db:
        rows = _rows(db, "runs", run_dir.name, 1)
        if len(rows) != 1:
            raise ValueError("registered run is missing")
        run = rows[0]
        tasks = sorted(_rows(db, "tasks", run_dir.name, 256), key=lambda row: row["ordinal"])
        operations = sorted(_rows(db, "operations", run_dir.name, 4096),
                            key=lambda row: (row["created_at"], row["operation_id"]))
        events = _rows(db, "events", run_dir.name, 50000) if history else []
        attempts = _rows(db, "attempts", run_dir.name, 4096) if history else []
        active = [dict(row) for row in db.execute(
            "SELECT run_id,task_id,status FROM tasks WHERE status IN "
            "('reserved','running','cancellation_requested') LIMIT 9")]
    project = Path(run["project_root"])
    if run["metadata"].get("project_id"):
        accepted = discover(state_root.parent, project)
        matches = [] if accepted is None else [item for item in accepted["items"]
            if item["run_dir"] == str(run_dir)]
        if (accepted is None or len(matches) != 1
                or accepted["config"]["project_id"] != run["metadata"]["project_id"]
                or run["metadata"].get("admission_key") != digest({
                    "project": accepted["config"]["project_id"], "item": matches[0]["id"]})
                or matches[0]["plan"] != run["plan"]):
            raise ValueError("finite run does not bind its accepted project item")
    else:
        registry = read(state_root / "projects" / (digest(str(project.resolve())) + ".json"))
        if registry != {"run_id": run_dir.name, "run_dir": str(run_dir), "profile": "implement"}:
            raise ValueError("project registry does not bind this Implement run")
    if (run["profile"] != "implement" or run["metadata"].get("run_dir") != str(run_dir)
            or run["metadata"].get("release") != config.get("release")):
        raise ValueError("finite run metadata does not bind its config")
    authority = {"run": run, "tasks": tasks, "operations": operations}
    return {"run_dir": run_dir, "config": config, "run": run, "tasks": tasks,
            "operations": operations, "events": sorted(events, key=lambda row: row["seq"]),
            "attempts": attempts, "active": active,
            "plan_sha256": digest(run["plan"]), "authority_sha256": digest(authority)}


def project_state_home(home):
    """The verifier always selects an isolated, lifecycle-owned registry."""
    return Path(home) / "agent-workflows"


def discover(home, project):
    root = project_state_home(home)
    key = hashlib.sha256(os.fsencode(str(Path(project).resolve()))).hexdigest()
    registry = root / "projects" / key / "current.json"
    if not registry.exists():
        return None
    record = read(registry)
    objective = record.get("objective_id")
    if set(record) != {"objective_id"} or re.fullmatch("[0-9a-f]{64}", str(objective)) is None:
        raise ValueError("invalid project registry objective")
    observed = project_snapshot(registry.parent / "objectives" / objective)
    if observed["config"]["project_root"] != str(Path(project).resolve()):
        raise ValueError("project registry belongs to another folder")
    return observed


def project_snapshot(project_dir):
    """One bounded SQL snapshot, including accepted items before any run exists."""
    from implement_lifecycle import _reject_symlink_components
    project_dir = Path(project_dir).absolute()
    _reject_symlink_components(project_dir)
    config = read(project_dir / "project.json")
    home = project_dir.parents[4]
    key = hashlib.sha256(os.fsencode(config["project_root"])).hexdigest()
    expected = project_state_home(home) / "projects" / key / "objectives" / config["project_id"]
    if (config.get("schema") != "local-workflow/project-v1" or config.get("profile") != "implement"
            or re.fullmatch("[0-9a-f]{64}", str(config.get("project_id"))) is None
            or project_dir != expected or config.get("database") != str(project_dir / "project.sqlite")
            or config.get("run_state_root") != str(home / "local-workflows")
            or read(project_dir.parent.parent / "current.json") != {"objective_id": config["project_id"]}):
        raise ValueError("accepted project registry/config binding is invalid")
    with connection(config["database"]) as db:
        if db.execute("PRAGMA application_id").fetchone()[0] != 0x4C575042:
            raise ValueError("project database identity is invalid")
        rows = [dict(row) for row in db.execute("SELECT * FROM project LIMIT 2")]
        if len(rows) != 1:
            raise ValueError("accepted project record is missing")
        current = rows[0]
        if json.loads(current.pop("config_json")) != config:
            raise ValueError("project database config changed")
        backlog = json.loads(current.pop("backlog_json"))
        items = [dict(row) for row in db.execute("SELECT * FROM items ORDER BY ordinal LIMIT 4097")]
        if not items or len(items) > 4096:
            raise ObservationIncomplete("project backlog exceeds its bound or is missing")
        for item in items:
            item["spec"] = json.loads(item.pop("spec_json"))
            item["plan"] = json.loads(item.pop("plan_json")) if item["plan_json"] else item.pop("plan_json")
        if [item["spec"] for item in items] != backlog:
            raise ValueError("accepted backlog differs from item projections")
    bound = []
    for item in items:
        if item["run_dir"] is not None:
            path = Path(item["run_dir"])
            if path.parent != home / "local-workflows/runs" or re.fullmatch("[0-9a-f]{32}", path.name) is None:
                raise ValueError("project item run escapes the fixture state")
            bound.append(path)
    if len(bound) != len(set(bound)):
        raise ValueError("project items reused a finite run")
    authority = {"config": config, "project": current, "items": items}
    return {"project_dir": project_dir, "config": config, "project": current,
            "items": items, "run_dirs": bound, "backlog_sha256": digest(backlog),
            "authority_sha256": digest(authority)}


def supervisor_quiescent(observed):
    """Stopped publication and absent exact process; neither alone suffices."""
    from local_workflow.supervisor import alive
    directory = observed["project_dir"]
    state = read(directory / "supervisor.json")
    invocation = state.get("invocation")
    if re.fullmatch("[0-9a-f]{32}", str(invocation)) is None:
        raise ValueError("supervisor invocation is invalid")
    launch = read(directory / "supervisors" / invocation / "app.json")
    stable = ("schema", "invocation", "app_identity", "project_sha256")
    expected = hashlib.sha256(json.dumps(observed["config"], sort_keys=True).encode()).hexdigest()
    if (any(state.get(key) != launch.get(key) for key in stable)
            or state.get("project_sha256") != expected or launch.get("status") != "launching"):
        raise ValueError("supervisor terminal differs from its original launch")
    return state.get("status") == "stopped" and state.get("process") is not None and not alive(state["process"])


def project_terminal(observed):
    return (observed["project"]["state"] in {"completed", "blocked", "cancelled", "interrupted", "paused"}
            and supervisor_quiescent(observed))


def project_completed(project_dir):
    observed = project_snapshot(project_dir)
    if (observed["project"]["state"] != "completed"
            or any(item["state"] != "delivered" or item["run_dir"] is None for item in observed["items"])):
        raise ValueError("whole accepted project has not completed every item")
    if not supervisor_quiescent(observed):
        raise ObservationIncomplete("project supervisor has not reached quiescence")
    verify_release({"run_dir": observed["project_dir"], "config": observed["config"]})
    runs = [completed(path) for path in observed["run_dirs"]]
    observed["runs"] = runs
    observed["delivery_sha256"] = digest([run["delivery_sha256"] for run in runs])
    return observed


def project_activity(observed):
    events = []
    for run in observed["runs"]:
        for event in run["events"]:
            events.append({**event, "task_id": run["run"]["run_id"] + ":" + str(event["task_id"])})
    return activity({"events": sorted(events, key=lambda event: (event["created_at"], event["seq"]))})


def require_fixture_quiescence(home, projects):
    """Observe owned supervisors and every retained native group before cleanup.

    This never cancels a project or signals a process. Missing launch/terminal
    evidence stays unresolved and leaves the fixture available for its owner.
    """
    from local_workflow.hosts import inspect_invocation
    registries = list((project_state_home(home) / "projects").glob("*/current.json"))
    expected = {hashlib.sha256(os.fsencode(str(Path(path).resolve()))).hexdigest()
                for path in projects}
    if len(registries) > len(expected) or any(path.parent.name not in expected for path in registries):
        raise ObservationIncomplete("fixture contains an unrecognized project registry")
    for project in projects:
        observed = discover(home, project)
        if observed is None:
            continue
        if not supervisor_quiescent(observed):
            raise ObservationIncomplete("project supervisor cleanup remains unproven")
        launches = list(observed["project_dir"].glob("planning/*/*/*/launch.json"))
        for run_dir in observed["run_dirs"]:
            current = snapshot(run_dir)
            if current["active"]:
                raise ObservationIncomplete("fixture retains admitted worker slots")
            for pattern in ("attempts/*/*/launch.json", "delivery-checks/*/*/launch.json"):
                launches.extend(run_dir.glob(pattern))
        if len(launches) > 4096:
            raise ObservationIncomplete("native cleanup inventory exceeds its bound")
        if any(inspect_invocation(path.parent).get("quiescent") is not True for path in launches):
            raise ObservationIncomplete("retained native process-group cleanup remains unproven")


def verify_release(observed):
    run_dir = observed["run_dir"]
    release = observed["config"]["release"]
    root = run_dir / "runtime"
    if release.get("root") != str(root):
        raise ValueError("pinned runner release escapes this run")
    record = read(root / "release.json")
    if (record.get("digest") != release.get("digest")
            or digest(record["files"]) != release["digest"]):
        raise ValueError("pinned runner manifest changed")
    from implement_catalog import safe_bytes
    for relative, expected in record["files"].items():
        name = Path(relative)
        if name.is_absolute() or ".." in name.parts:
            raise ValueError("pinned runner member escapes its release")
        if hashlib.sha256(safe_bytes(root / name)).hexdigest() != expected:
            raise ValueError("pinned runner member changed")


def terminal(stage, *, native=False):
    """Bind the adapter terminal to its launch, including actual cleanup proof."""
    from implement_catalog import safe_bytes
    stage = Path(stage)
    launch_bytes = safe_bytes(stage / "launch.json")
    launch = json.loads(launch_bytes)
    result = read(stage / "terminal.json")
    if (result.get("invocation") != launch.get("invocation")
            or result.get("launch_sha256") != hashlib.sha256(launch_bytes).hexdigest()
            or result.get("quiescent") is not True or result.get("terminal") is not True
            or result.get("status") != "succeeded" or result.get("exitcode") != 0):
        raise ValueError("invocation lacks a bound successful terminal and cleanup")
    if native and not isinstance(result.get("native_session"), str):
        raise ValueError("native terminal lacks session identity")
    return result


def completed(run_dir):
    observed = snapshot(run_dir, history=True)
    verify_release(observed)
    run, tasks = observed["run"], observed["tasks"]
    if (run["state"] != "completed" or not tasks
            or any(task["status"] != "succeeded" for task in tasks)
            or any(op["state"] != "completed" for op in observed["operations"])):
        raise ValueError("runner has not completed all tasks and effects")
    deliveries = sorted((op for op in observed["operations"] if op["kind"] == "delivery"),
                        key=lambda row: row["created_at"])
    if not deliveries or deliveries[-1]["result"].get("status") != "delivered":
        raise ValueError("fixture requires delivery to its original project, not a retained candidate")
    delivered = deliveries[-1]
    prepared = delivered["payload"]["prepared"]
    if delivered["payload"].get("checks", {}).get("status") != "passed":
        raise ValueError("combined delivery checks are missing")
    journal_path = Path(delivered["result"]["journal"])
    if not journal_path.is_relative_to(observed["run_dir"]):
        raise ValueError("delivery journal escapes the run")
    journal = read(journal_path)
    if journal.get("status") != "complete" or journal.get("result") != delivered["result"]:
        raise ValueError("delivery journal disagrees with the completed operation")
    sessions = set()
    for task in tasks:
        folder = observed["run_dir"] / "attempts" / f"{task['task_id']}-{task['attempt']}"
        worker = terminal(folder / "worker", native=True)
        review = terminal(folder / "review", native=True)
        identities = {event["payload"].get("native_session") for event in observed["events"]
                      if event["task_id"] == task["task_id"] and event["attempt"] == task["attempt"]
                      and event["kind"] == "heartbeat"
                      and event["payload"].get("event") == "native_session"}
        if identities != {worker["native_session"]}:
            raise ValueError("native terminal differs from the task's supervisor identity")
        if worker["native_session"] in sessions or review["native_session"] in sessions:
            raise ValueError("native session was reused across worker/review duties")
        sessions.update((worker["native_session"], review["native_session"]))
        if worker["native_session"] == review["native_session"]:
            raise ValueError("worker reviewed its own proposal")
        for index, _ in enumerate(task["spec"]["checks"]):
            terminal(folder / f"check-{index}")
        completion = read(folder / "completion.json")
        if (completion.get("status") != "succeeded"
                or completion.get("reservation_nonce") != task["reservation_nonce"]
                or completion.get("result") != task["result"]
                or task["result"].get("status") != "integrated"):
            raise ValueError("task completion differs from admitted SQLite state")
    for index, _ in enumerate(run["plan"]["checks"]):
        terminal(observed["run_dir"] / "delivery-checks" / prepared["id"] / f"check-{index}")
    observed["delivery_sha256"] = digest(delivered)
    return observed


def activity(observed):
    """Intervals use only timestamped native-session/supervisor callbacks.

    A reserved/running SQLite row alone supplies no native liveness. A worker
    with only one callback has no interval; missing evidence stays incomplete.
    """
    sessions, intervals, admissions = {}, {}, {}
    for event in observed["events"]:
        key = (event["task_id"], event["attempt"])
        payload = event["payload"]
        if event["kind"] == "heartbeat" and payload.get("event") == "native_session":
            native = payload.get("native_session")
            if not isinstance(native, str):
                raise ValueError("native activity identity missing")
            sessions[key] = native
            intervals[key] = [event["created_at"], event["created_at"]]
        elif (event["kind"] == "heartbeat" and payload.get("event") == "heartbeat"
              and key in intervals):
            intervals[key][1] = event["created_at"]
        elif event["kind"] == "task_completed" and payload.get("status") == "succeeded":
            admissions[event["task_id"]] = event["created_at"]
    maximum, refill = 0, False
    for key, (start, end) in intervals.items():
        if start >= end:
            continue
        maximum = max(maximum, sum(a <= start < b for a, b in intervals.values()))
        for other, (a, b) in intervals.items():
            released = any(previous not in (key, other) and previous[0] in admissions
                           and first < last <= admissions[previous[0]]
                           and a < last < admissions[previous[0]] < start < b
                           for previous, (first, last) in intervals.items())
            if other != key and a < start < b and released:
                refill = True
    return {"observed_max_workers": maximum, "observed_slot_refill": refill,
            "native_intervals": [{"task": key[0], "attempt": key[1],
                                  "session_sha256": session_hash(sessions[key]),
                                  "start": value[0], "end": value[1]}
                                 for key, value in intervals.items()]}


def sample(home, project, elapsed):
    observed = discover(home, project)
    if observed is None:
        return None
    database = Path(home) / "local-workflows/state.sqlite"
    active, tasks = [], []
    if database.exists():
        with connection(database) as db:
            active = [dict(row) for row in db.execute(
                "SELECT run_id,task_id,status FROM tasks WHERE status IN "
                "('reserved','running','cancellation_requested') LIMIT 9")]
            for path in observed["run_dirs"]:
                tasks.extend({"run_id": path.name, **dict(row)} for row in db.execute(
                    "SELECT task_id,status,attempt FROM tasks WHERE run_id=? LIMIT 257", (path.name,)))
    return {"elapsed_ms": elapsed, "project_id": observed["config"]["project_id"],
            "backlog_sha256": observed["backlog_sha256"],
            "run_ids": [path.name for path in observed["run_dirs"]],
            "shared_admitted": sorted({row["run_id"] for row in active}),
            "shared_workers": len(active), "tasks": tasks,
            "project_state": observed["project"]["state"]}
