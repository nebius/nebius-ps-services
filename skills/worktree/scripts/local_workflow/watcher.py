"""Deterministic app-bound observation and wakeup of the sole coordinator.

The timer does not requeue blocked tasks or infer a new plan. Only the coordinator
dispatches, using accepted dependency edges, scopes, resources and remaining
budgets. Reports are available to native session hooks; no desktop transport runs.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import threading
import time

from . import runner, watcher_report
from .project_store import ProjectStore

INTERVAL = 60.0
_TERMINAL = {"paused", "cancelled", "completed"}
_STATES = {
    "blocked",
    "active",
    "completed",
    "paused",
    "cancelled",
    "interrupted",
    "cancelling",
}


def session_notice(_state):
    """Projection availability is not a submitted message or a user receipt."""
    return "unavailable"


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _valid_projection(value):
    def timestamp(item):
        return item is None or (type(item) in {int, float} and -1e15 < item < 1e15)

    if type(value) is not dict or value.get("schema") != "local-workflow/watcher-v1":
        return False
    notice = value.get("notification")
    if type(notice) is not dict:
        return False
    identifier = notice.get("id")
    return (
        type(identifier) is str
        and len(identifier) == 64
        and all(c in "0123456789abcdef" for c in identifier)
        and type(notice.get("status")) is str
        and notice["status"]
        in {"pending", "submitting", "submitted", "failed", "unavailable", "uncertain"}
        and type(notice.get("attempts")) is int
        and 0 <= notice["attempts"] <= 3
        and "next_attempt_at" in notice
        and timestamp(notice["next_attempt_at"])
        and value.get("status") in ("watching", "stopped")
        and type(value.get("project_state")) is str
        and value["project_state"] in _STATES
        and value.get("observed_at") is not None
        and timestamp(value["observed_at"])
        and timestamp(value.get("next_check"))
        and timestamp(value.get("last_progress_at"))
        and timestamp(value.get("reminder_at"))
        and timestamp(value.get("next_reminder_at"))
        and type(value.get("coordinator_running")) is bool
        and type(value.get("action")) is str
        and type(value.get("counts")) is dict
        and all(
            type(k) is str and type(n) is int and n >= 0
            for k, n in value["counts"].items()
        )
    )


def observation(directory, *, strict=False):
    """Read current watcher projection, never launch or acknowledge effects."""
    from .supervisor import _read

    path = Path(directory) / "watcher.json"
    if not path.exists() and not path.is_symlink():
        return {"status": "unobserved"}
    from .supervisor import SupervisorError

    try:
        value = _read(path)
        if _valid_projection(value):
            return value
    except (SupervisorError, OSError, ValueError):
        if strict:
            raise
    if strict:
        raise runner.RunnerError("Invalid watcher projection")
    # Advisory state can race atomic replacement. It must not fail product work
    # or become evidence that an execution owner is absent.
    return {"status": "unconfirmed"}


class Observer:
    def __init__(self, directory, *, notify=None, interval=INTERVAL):
        from .supervisor import SupervisorError

        self.directory = Path(directory)
        self.notify, self.interval = notify or session_notice, interval
        self.persistence_failed = False
        try:
            self.current = observation(directory, strict=True)
            self.notifications_safe = True
        except (runner.RunnerError, SupervisorError, OSError, ValueError):
            # Unknown notification history must not be overwritten and replayed.
            self.current, self.notifications_safe = {}, False
            self._warn()

    def _warn(self):
        if not self.persistence_failed:
            print(
                "Workflow watcher advisory persistence unavailable; product scheduling continues.",
                file=sys.stderr,
            )
        self.persistence_failed = True

    def _persist(self, path, value):
        from .supervisor import SupervisorError, _write

        try:
            _write(path, value)
            self.persistence_failed = False
            return True
        except (SupervisorError, OSError, ValueError):
            self._warn()
            return False

    def record(
        self, snapshot, *, running=False, stopped=False, reason=None, report_at=None
    ):
        now = time.time()
        report_at = now if report_at is None else report_at
        state = snapshot["state"]
        counts = {}
        for item in snapshot["items"]:
            counts[item["state"]] = counts.get(item["state"], 0) + 1
        report = watcher_report.build(snapshot, reason=reason)
        # Private reasons stay hashed; session hooks render only safe fixed summaries.
        semantic = _digest({"state": state, "items": snapshot["items"]})
        notice = dict(self.current.get("notification", {}))
        recurring = bool(report["issues"]) and not stopped
        prior_reminder = self.current.get("reminder_at")
        new_reminder = recurring and (
            type(prior_reminder) not in {int, float}
            or report_at >= prior_reminder + self.interval
            or report_at < prior_reminder
        )
        reminder_at = report_at if new_reminder else prior_reminder
        # Stable across extra observations/restarts in the same interval. Each
        # new interval is a new report, not a replay of uncertain delivery.
        if recurring:
            semantic = _digest({"issues_at": reminder_at})
        elif stopped and state not in _TERMINAL and notice:
            semantic = notice["id"]
        if notice.get("id") != semantic:
            notice = {
                "id": semantic,
                "status": "pending",
                "attempts": 0,
                "next_attempt_at": now,
            }
        elif notice.get("status") == "submitting":
            # A crash between submission and receipt must not cause a duplicate.
            notice = {**notice, "status": "uncertain", "next_attempt_at": None}
        action = reason or (
            "recovery_publication_pending"
            if snapshot["pending_amendments"]
            else "coordinator_running"
            if running
            else "root_recovery_required"
            if state == "blocked"
            else "coordinator_dispatch"
            if state == "active"
            else state
        )
        value = {
            "schema": "local-workflow/watcher-v1",
            "status": "stopped" if stopped else "watching",
            "observed_at": now,
            "next_check": None if stopped else now + self.interval,
            "project_state": state,
            "counts": counts,
            "last_progress_at": snapshot["last_progress_at"],
            "coordinator_running": running,
            "action": action,
            "notification": notice,
            "report": report,
            "reminder_at": reminder_at,
            "next_reminder_at": reminder_at + self.interval if recurring else None,
        }
        path = self.directory / "watcher.json"
        if (
            self.notifications_safe
            and not (stopped and state not in _TERMINAL)
            and notice["status"] in {"pending", "failed", "unavailable"}
            and notice["attempts"] < 3
            and now >= (notice["next_attempt_at"] or 0)
        ):
            notice.update(
                status="submitting",
                attempts=notice["attempts"] + 1,
                next_attempt_at=None,
            )
            if not self._persist(path, value):
                # No external notification without a durable intent. Retain the
                # previous projection for a later bounded observation attempt.
                return {**value, "persistence": "unavailable"}
            try:
                outcome = self.notify("issues" if recurring else state)
            except Exception:
                outcome = "uncertain"
            if outcome not in {"submitted", "failed", "unavailable", "uncertain"}:
                outcome = "uncertain"
            notice.update(
                status=outcome,
                next_attempt_at=(
                    now + self.interval
                    if outcome in {"failed", "unavailable"} and notice["attempts"] < 3
                    else None
                ),
            )
        if self.notifications_safe:
            self._persist(path, value)
        self.current = value
        return value


class Tick:
    """Awake cadence plus prompt resume after suspend; never replay missed ticks."""

    def __init__(self, interval):
        self.interval = interval
        self.monotonic_deadline = self.wall_deadline = 0.0
        self.last_wall = 0.0
        self.report_at = None

    def due(self):
        monotonic, wall = time.monotonic(), time.time()
        ready = (
            monotonic >= self.monotonic_deadline
            or wall >= self.wall_deadline
            or wall < self.last_wall
        )
        self.last_wall = wall
        if ready:
            self.report_at = wall
            self.monotonic_deadline, self.wall_deadline = (
                monotonic + self.interval,
                wall + self.interval,
            )
        return ready


def _execute(directory, stopped):
    from .project import Project

    return Project(directory).execute(stop_requested=stopped)


def run(directory, stop_requested, *, execute=_execute, notify=None, interval=INTERVAL):
    """Watch every 60s, including blocked work; only finite execute may dispatch."""
    from .supervisor import _read

    directory = Path(directory)
    config = _read(directory / "project.json")
    store = ProjectStore(config["database"], create=False)
    release = _digest(config["release"])
    observer = Observer(directory, notify=notify, interval=interval)
    halted = threading.Event()
    future, last = None, None
    tick = Tick(interval)
    result, reason, coordinator_failed = {}, None, False

    def stopped():
        return halted.is_set() or stop_requested()

    # This is one coordinator executor, not a second per-batch dispatcher.
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            while not stop_requested():
                ended = future is not None and future.done()
                if ended:
                    try:
                        result = future.result()
                    except runner.ExecutionBusy:
                        reason = "coordinator_busy"
                    except Exception:
                        # Keep reporting an owner failure; a timer is not repair
                        # authority and must not replay an unchanged failed call.
                        coordinator_failed = True
                    future = None
                if tick.due() or ended:
                    try:
                        last = store.continuation_snapshot()
                    except Exception:
                        missing = {
                            "state": "interrupted",
                            "config": config,
                            "items": [],
                            "pending_amendments": [],
                            "last_progress_at": None,
                        }
                        observer.record(
                            missing,
                            running=future is not None,
                            reason="observation_unavailable",
                            report_at=tick.report_at,
                        )
                        time.sleep(min(0.2, interval))
                        continue
                    if _digest(last["config"]["release"]) != release:
                        reason = "runtime_restart_required"
                        break
                    state = last["state"]
                    if state in _TERMINAL and future is None:
                        break
                    # Recovery publishes state=active only after its paired journal.
                    # Pending publication is fenced; ordinary execute rechecks all
                    # run journals and locks before any task reservation.
                    if (
                        future is None
                        and not coordinator_failed
                        and not last["pending_amendments"]
                        and state in {"active", "interrupted", "cancelling"}
                        and reason != "coordinator_busy"
                    ):
                        future = pool.submit(execute, directory, stopped)
                    observer.record(
                        last,
                        running=future is not None,
                        reason="coordinator_failed" if coordinator_failed else reason,
                        report_at=tick.report_at,
                    )
                    reason = None
                time.sleep(0.05 if future is not None else min(0.2, interval))
        finally:
            halted.set()
            if future is not None:
                try:
                    result = future.result()  # The native owner drains exact processes.
                except runner.ExecutionBusy:
                    reason = "coordinator_busy"
                except Exception:
                    reason = "coordinator_failed"
            if last is not None:
                try:
                    last = store.continuation_snapshot()
                except Exception:
                    reason = "observation_unavailable"
                observer.record(
                    last,
                    stopped=True,
                    reason=reason
                    or ("coordinator_failed" if coordinator_failed else None),
                )
    return result or {"state": last["state"] if last else "interrupted"}
