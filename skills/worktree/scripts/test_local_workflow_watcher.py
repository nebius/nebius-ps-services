"""App-session continuation controls using isolated real project ledgers."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

from local_workflow import (
    project,
    recovery,
    runner,
    supervisor,
    watcher,
    watcher_report,
)
import test_local_workflow_project as fixtures
import test_local_workflow_amendment as amendments
import test_local_workflow_project_parallel as parallel


class WatcherTests(unittest.TestCase):
    setUp = fixtures.ProjectTests.setUp
    plan = fixtures.ProjectTests.plan
    backlog = fixtures.ProjectTests.backlog
    admit = fixtures.ProjectTests.admit

    def test_suspend_and_clock_changes_trigger_one_fresh_tick(self):
        tick = watcher.Tick(60)
        with (
            patch.object(watcher.time, "monotonic", return_value=10),
            patch.object(watcher.time, "time", return_value=100),
        ):
            self.assertTrue(tick.due())
            self.assertFalse(tick.due())
        # Some platform monotonic clocks exclude suspend; wall time still advances.
        with (
            patch.object(watcher.time, "monotonic", return_value=11),
            patch.object(watcher.time, "time", return_value=700),
        ):
            self.assertTrue(tick.due())
            self.assertFalse(tick.due(), "must not replay ten missed ticks")
        with (
            patch.object(watcher.time, "monotonic", return_value=71),
            patch.object(watcher.time, "time", return_value=701),
        ):
            self.assertTrue(tick.due())
        with (
            patch.object(watcher.time, "monotonic", return_value=72),
            patch.object(watcher.time, "time", return_value=1),
        ):
            self.assertTrue(tick.due(), "clock correction must not strand observation")
            self.assertFalse(tick.due())

    def test_unreadable_notification_history_does_not_replay_or_stop_observer(self):
        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        (directory / "watcher.json").write_text("invalid")
        calls = []
        observer = watcher.Observer(directory, notify=lambda state: calls.append(state))
        observer.record(snapshot)
        self.assertEqual(calls, [])
        self.assertEqual((directory / "watcher.json").read_text(), "invalid")

    def test_valid_json_with_invalid_advisory_shape_is_isolated(self):
        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        valid = watcher.Observer(directory, notify=lambda _: "submitted").record(
            snapshot
        )
        for malformed in (
            [],
            None,
            3,
            {**valid, "notification": None},
            {**valid, "notification": {**valid["notification"], "attempts": "one"}},
            {**valid, "notification": {**valid["notification"], "next_attempt_at": {}}},
        ):
            with self.subTest(value=malformed):
                supervisor._write(directory / "watcher.json", malformed)
                self.assertEqual(
                    watcher.observation(directory), {"status": "unconfirmed"}
                )
                calls = []
                watcher.Observer(
                    directory, notify=lambda state: calls.append(state)
                ).record(snapshot)
                self.assertEqual(calls, [])
                self.assertEqual(
                    json.loads((directory / "watcher.json").read_text()), malformed
                )

    def test_advisory_write_failure_does_not_stop_coordinator(self):
        directory = Path(self.admit()["project_dir"])
        store = project.Project(directory).store
        stopped, entered, finish = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        calls = []

        def execute(_directory, stop):
            entered.set()
            while not finish.wait(0.01):
                self.assertFalse(stop(), "advisory failure stopped product work")
            store.set_state("paused")
            return {"state": "paused"}

        with (
            patch("local_workflow.supervisor._write", side_effect=OSError("fixture")),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future = pool.submit(
                watcher.run,
                directory,
                stopped.is_set,
                execute=execute,
                notify=lambda state: calls.append(state),
                interval=0.02,
            )
            try:
                self.assertTrue(entered.wait(2))
                time.sleep(0.08)
                self.assertFalse(future.done())
                self.assertEqual(calls, [], "notification needs persisted intent")
                finish.set()
                self.assertEqual(future.result(timeout=3)["state"], "paused")
            finally:
                finish.set()
                stopped.set()

    def test_executing_pin_is_checked_under_lock_before_project_effects(self):
        directory = Path(self.admit()["project_dir"])
        owner = project.Project(directory)
        before = owner.store.continuation_snapshot()
        with patch.object(
            runner,
            "verify_executing_release",
            side_effect=runner.RunnerError("stale executing code"),
        ):
            with self.assertRaisesRegex(runner.RunnerError, "stale executing code"):
                owner.execute()
        self.assertEqual(owner.store.continuation_snapshot(), before)

    def test_blocked_project_keeps_observing_without_dispatch_or_spend(self):
        admitted = self.admit()
        directory = Path(admitted["project_dir"])
        owner = project.Project(directory)
        owner.store.set_state("blocked")
        before = owner.store.items()
        stopped = threading.Event()
        with (
            patch("local_workflow.watcher.session_notice", return_value="unavailable"),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future = pool.submit(supervisor._execute, directory, stopped.is_set)
            try:
                time.sleep(0.15)
                self.assertFalse(
                    future.done(), "blocked watcher exited before recovery"
                )
                record = json.loads((directory / "watcher.json").read_text())
                self.assertEqual(record["action"], "root_recovery_required")
                self.assertAlmostEqual(record["next_check"] - record["observed_at"], 60)
                self.assertEqual(owner.store.items(), before)
            finally:
                stopped.set()
                future.result(timeout=3)

    def test_issues_repeat_each_interval_without_same_interval_duplicates(self):
        admitted = self.admit()
        directory = Path(admitted["project_dir"])
        owner = project.Project(directory)
        owner.store.set_state("blocked")
        snapshot = owner.store.continuation_snapshot()
        calls = []
        observer = watcher.Observer(
            directory, notify=lambda state: calls.append(state) or "failed"
        )
        with patch.object(watcher.time, "time", return_value=100):
            observer.record(snapshot)
            observer.record(snapshot)
        self.assertEqual(calls, ["issues"])
        with patch.object(watcher.time, "time", return_value=161):
            observer.record(snapshot)
        with patch.object(watcher.time, "time", return_value=222):
            observer.record(snapshot)
        with patch.object(watcher.time, "time", return_value=283):
            observer.record(snapshot)
        self.assertEqual(calls, ["issues"] * 4)
        self.assertEqual(observer.current["notification"]["status"], "failed")
        self.assertEqual(observer.current["action"], "root_recovery_required")

    def test_issue_reconnect_uncertain_and_resolution(self):
        directory = Path(self.admit()["project_dir"])
        owner = project.Project(directory)
        owner.store.set_state("blocked")
        snapshot = owner.store.continuation_snapshot()
        calls = []

        def notify(state):
            return calls.append(state) or "uncertain"

        with patch.object(watcher.time, "time", return_value=100):
            first = watcher.Observer(directory, notify=notify).record(snapshot)
        with patch.object(watcher.time, "time", return_value=120):
            repeated = watcher.Observer(directory, notify=notify).record(snapshot)
        self.assertEqual(first["notification"]["id"], repeated["notification"]["id"])
        self.assertEqual(calls, ["issues"])
        with patch.object(watcher.time, "time", return_value=160):
            fresh = watcher.Observer(directory, notify=notify).record(snapshot)
        self.assertNotEqual(first["notification"]["id"], fresh["notification"]["id"])
        self.assertEqual(calls, ["issues", "issues"])
        owner.store.set_state("active")
        with patch.object(watcher.time, "time", return_value=221):
            resolved = watcher.Observer(directory, notify=notify).record(
                owner.store.continuation_snapshot()
            )
        self.assertEqual(resolved["report"]["issues"], [])
        self.assertIsNone(resolved["next_reminder_at"])

    def test_stop_and_reconnect_preserves_minute_delivery_identity(self):
        directory = Path(self.admit()["project_dir"])
        owner = project.Project(directory)
        owner.store.set_state("blocked")
        snapshot = owner.store.continuation_snapshot()
        calls = []

        def notify(state):
            return calls.append(state) or "submitted"

        observer = watcher.Observer(directory, notify=notify)
        with patch.object(watcher.time, "time", return_value=100):
            first = observer.record(snapshot)
        with patch.object(watcher.time, "time", return_value=110):
            observer.record(snapshot, stopped=True)
        with patch.object(watcher.time, "time", return_value=120):
            restarted = watcher.Observer(directory, notify=notify).record(snapshot)
        self.assertEqual(calls, ["issues"])
        self.assertEqual(first["notification"]["id"], restarted["notification"]["id"])

    def test_slow_first_report_does_not_skip_next_scheduled_minute(self):
        directory = Path(self.admit()["project_dir"])
        owner = project.Project(directory)
        owner.store.set_state("blocked")
        snapshot = owner.store.continuation_snapshot()
        calls = []
        observer = watcher.Observer(
            directory, notify=lambda state: calls.append(state) or "submitted"
        )
        with patch.object(watcher.time, "time", return_value=115):
            observer.record(snapshot, report_at=100)
        with patch.object(watcher.time, "time", return_value=161):
            observer.record(snapshot, report_at=160)
        self.assertEqual(calls, ["issues", "issues"])

    def test_coordinator_exception_is_reported_without_automatic_replay(self):
        directory = Path(self.admit()["project_dir"])
        stopped = threading.Event()
        executions, notices = [], []

        def execute(*args):
            executions.append(1)
            raise RuntimeError("private exception prose")

        def notify(state):
            notices.append(state)
            if notices.count("issues") == 2:
                stopped.set()
            return "submitted"

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                watcher.run,
                directory,
                stopped.is_set,
                execute=execute,
                notify=notify,
                interval=0.05,
            )
            try:
                future.result(timeout=3)
            finally:
                stopped.set()
        self.assertEqual(executions, [1])
        self.assertEqual(notices.count("issues"), 2)
        self.assertNotIn("private exception", (directory / "watcher.json").read_text())

    def test_project_wait_does_not_mislabel_blocked_work_as_resource_pressure(self):
        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        for reason, category in (
            ("no_eligible_unblocked_backlog", "blocked"),
            ("cancellation_effects_unresolved", "unknown_effects"),
            ("shared_native_capacity", "resource_wait"),
            ("private unclassified exception", "coordinator_wait"),
        ):
            snapshot["wait_reason"] = reason
            report = watcher_report.build(snapshot)
            self.assertEqual(report["issues"][0]["category"], category)
            self.assertNotIn("private unclassified", json.dumps(report))

    def test_all_issues_during_independent_work_and_partial_coverage(self):
        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        snapshot["items"] = [
            {
                "id": "held",
                "state": "blocked",
                "held": True,
                "reason": "private hold prose",
            },
            {"id": "working", "state": "running", "run_dir": "bound"},
            {"id": "unreadable", "state": "running", "run_dir": "missing"},
            {"id": "later", "state": "pending", "depends_on": ["held"]},
        ]

        def read_run(path, project_id):
            if path == "missing":
                raise OSError("private error prose")
            return {
                "observed_at": 1,
                "wait": True,
                "pending_amendments": 1,
                "tasks": [
                    {
                        "task_id": "failed",
                        "status": "blocked",
                        "attempt": 2,
                        "max_attempts": 3,
                        "reason": "check_failed",
                    },
                    {
                        "task_id": "exhausted",
                        "status": "blocked",
                        "attempt": 3,
                        "max_attempts": 3,
                        "reason": None,
                    },
                    {
                        "task_id": "unknown",
                        "status": "unknown",
                        "attempt": 1,
                        "max_attempts": 3,
                        "reason": {"raw": "private prose"},
                    },
                ],
            }

        report = watcher_report.build(snapshot, read_run=read_run)
        self.assertEqual(
            {row["category"] for row in report["issues"]},
            {
                "declared_hold",
                "resource_wait",
                "recovery_pending",
                "check_failed",
                "budget_exhausted",
                "unknown_effects",
                "observation_unavailable",
            },
        )
        self.assertFalse(report["coverage"]["complete"])
        self.assertNotIn("private", json.dumps(report))
        self.assertEqual(
            report["dependencies"], [{"item_id": "later", "waiting_on": ["held"]}]
        )
        calls = []
        with patch.object(watcher.watcher_report, "build", return_value=report):
            observer = watcher.Observer(
                directory, notify=lambda state: calls.append(state) or "submitted"
            )
            with patch.object(watcher.time, "time", return_value=100):
                observer.record(snapshot, running=True)
            with patch.object(watcher.time, "time", return_value=160):
                observer.record(snapshot, running=True)
        self.assertEqual(calls, ["issues", "issues"])

    def test_exact_bound_run_current_report_has_budget_without_history_reads(self):
        fixture = amendments.AmendmentTests("runTest")
        self.addCleanup(fixture.doCleanups)
        f = fixture.fixture(attempts=1)
        before_task = f["store"].get_task(f["run_id"], "task")
        before_events = f["store"].events(f["run_id"])
        report = watcher_report.build(f["project"].continuation_snapshot())
        self.assertTrue(report["coverage"]["complete"])
        task_issue = next(
            row for row in report["issues"] if row.get("task_id") == "task"
        )
        self.assertEqual(task_issue["category"], "budget_exhausted")
        self.assertEqual(task_issue["remaining_attempts"], 0)
        self.assertEqual(f["store"].get_task(f["run_id"], "task"), before_task)
        self.assertEqual(f["store"].events(f["run_id"]), before_events)

    def test_submitted_notification_survives_restart_without_duplicates(self):
        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        calls = []

        def notify(state):
            calls.append(state)
            return "submitted"

        watcher.Observer(directory, notify=notify).record(snapshot)
        watcher.Observer(directory, notify=notify).record(snapshot)
        self.assertEqual(calls, ["active"])
        path = directory / "watcher.json"
        interrupted = json.loads(path.read_text())
        interrupted["notification"]["status"] = "submitting"
        supervisor._write(path, interrupted)
        result = watcher.Observer(directory, notify=notify).record(snapshot)
        self.assertEqual(result["notification"]["status"], "uncertain")
        self.assertEqual(calls, ["active"])

    def test_default_session_projection_never_invokes_desktop_or_subprocess(self):
        import subprocess

        directory = Path(self.admit()["project_dir"])
        snapshot = project.Project(directory).store.continuation_snapshot()
        snapshot["state"] = "blocked"
        before = project.Project(directory).store.items()
        with (
            patch.object(subprocess, "run") as run,
            patch.object(subprocess, "Popen") as popen,
        ):
            observer = watcher.Observer(directory)
            for now in (1000.0, 1001.0, 1060.0, 1120.0):
                with patch.object(watcher.time, "time", return_value=now):
                    result = observer.record(snapshot, report_at=now)
                self.assertEqual(result["notification"]["status"], "unavailable")
                self.assertTrue(result["report"]["issues"])
            run.assert_not_called()
            popen.assert_not_called()
        self.assertEqual(project.Project(directory).store.items(), before)
        self.assertFalse(hasattr(watcher, "desktop_notice"))

    def test_blocked_pause_and_cancellation_never_launch_product_work(self):
        for action in ("pause", "cancel"):
            with self.subTest(action=action):
                backlog = self.backlog()
                backlog["objective"] += " " + action
                directory = Path(self.admit(backlog)["project_dir"])
                owner = project.Project(directory)
                owner.store.set_state("blocked")
                before = owner.store.items()
                stopped = threading.Event()
                notices = []
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(
                        watcher.run,
                        directory,
                        stopped.is_set,
                        notify=lambda state: notices.append(state) or "submitted",
                        interval=0.02,
                    )
                    try:
                        deadline = time.monotonic() + 2
                        while "blocked" not in notices and time.monotonic() < deadline:
                            time.sleep(0.01)
                        owner.control(action)
                        future.result(timeout=3)
                    finally:
                        stopped.set()
                self.assertEqual(
                    owner.store.project()["state"],
                    "paused" if action == "pause" else "cancelled",
                )
                self.assertTrue(
                    all(row["run_dir"] is None for row in owner.store.items())
                )
                self.assertEqual(
                    [r["planning_attempts"] for r in owner.store.items()],
                    [r["planning_attempts"] for r in before],
                )
                # Each control needs its own accepted objective.
                if action == "pause":
                    owner.control("cancel")
                    owner.execute()

    def test_runtime_change_requires_stopped_replacement_not_hot_loading(self):
        directory = Path(self.admit()["project_dir"])
        store = project.Project(directory).store
        store.set_state("blocked")
        snapshot = store.continuation_snapshot()
        changed = {
            **snapshot,
            "config": {**snapshot["config"], "release": {"different": True}},
        }
        with (
            patch.object(type(store), "continuation_snapshot", return_value=changed),
            patch.object(watcher, "_execute") as execute,
        ):
            result = watcher.run(
                directory, lambda: False, notify=lambda _: "submitted", interval=0.02
            )
            self.assertEqual(result["state"], "blocked")
            self.assertEqual(
                watcher.observation(directory)["action"], "runtime_restart_required"
            )
            execute.assert_not_called()


class WatcherRecoveryTests(unittest.TestCase):
    fixture = amendments.AmendmentTests.fixture

    def test_interrupted_run_completion_keeps_project_ineligible(self):
        f = self.fixture()
        with patch.object(
            type(f["store"]), "finish_amendment", side_effect=RuntimeError("crash cut")
        ):
            with self.assertRaisesRegex(RuntimeError, "crash cut"):
                recovery.apply(f["directory"], f["request_path"])
        snapshot = f["project"].continuation_snapshot()
        self.assertTrue(
            snapshot["pending_amendments"], "project eligible before run publication"
        )
        self.assertEqual(snapshot["state"], "blocked")
        recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(f["project"].continuation_snapshot()["pending_amendments"], [])
        self.assertEqual(f["store"].get_task(f["run_id"], "task")["attempt"], 1)

    def test_actual_amendment_wakes_same_watcher_and_preserves_original_budget(self):
        f = self.fixture()
        calls, observations = [], []
        stopped = threading.Event()

        def native(*args, **kwargs):
            self.assertTrue(
                kwargs["readonly"], "retained validation must not code again"
            )
            calls.append("review")
            if kwargs.get("on_event"):
                kwargs["on_event"](
                    {"event": "launch", "pid": 123, "invocation": "review-fixture"}
                )
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {"status": "passed", "summary": "Reviewed", "findings": []},
            }

        def execute(directory, stop):
            def controller(path, **kwargs):
                return runner.Controller(
                    path,
                    native=native,
                    command=lambda *args, **kwargs: {
                        "status": "succeeded",
                        "quiescent": True,
                        "exitcode": 0,
                    },
                    observe_resources=lambda: {"admit": True},
                    **kwargs,
                )

            return project.Project(
                directory,
                controller=controller,
                observe_resources=lambda: {"admit": True},
            ).execute(stop_requested=stop)

        original = watcher.Observer.record

        def record(observer, snapshot, **kwargs):
            observations.append(snapshot["state"])
            return original(observer, snapshot, **kwargs)

        with (
            patch.object(watcher.Observer, "record", new=record),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future = pool.submit(
                watcher.run,
                f["directory"],
                stopped.is_set,
                execute=execute,
                notify=lambda _: "submitted",
                interval=0.02,
            )
            try:
                deadline = time.monotonic() + 3
                while observations.count("blocked") < 2 and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertGreaterEqual(observations.count("blocked"), 2)
                self.assertFalse(calls)
                self.assertEqual(f["store"].get_task(f["run_id"], "task")["attempt"], 1)
                recovered = recovery.apply(f["directory"], f["request_path"])
                self.assertEqual(recovered["consumed_attempts"], 1)
                try:
                    result = future.result(timeout=10)
                except TimeoutError:
                    self.fail(
                        str(
                            {
                                "project": f["project"].status(),
                                "task": f["store"].get_task(f["run_id"], "task"),
                            }
                        )
                    )
            finally:
                stopped.set()
        self.assertEqual(result["state"], "completed", result)
        current = f["store"].get_task(f["run_id"], "task")
        self.assertEqual((current["attempt"], current["max_attempts"]), (2, 3))
        self.assertEqual(current["status"], "succeeded")
        self.assertTrue(calls)


class WatcherDispatchTests(unittest.TestCase):
    setUp = fixtures.ProjectTests.setUp
    plan = fixtures.ProjectTests.plan
    backlog = fixtures.ProjectTests.backlog
    admit = fixtures.ProjectTests.admit
    native = fixtures.ProjectTests.native
    task = staticmethod(parallel.ParallelProjectTests.task)
    independent = parallel.ParallelProjectTests.independent
    owner = parallel.ParallelProjectTests.owner

    def test_three_parallel_tasks_then_serial_dependents_through_watcher(self):
        backlog = self.independent()
        for name in ("three", "four", "five"):
            item = project.from_plan(self.plan(name))["items"][0]
            item["id"] = name
            item["dependencies"] = (
                []
                if name == "three"
                else (["one", "two", "three"] if name == "four" else ["four"])
            )
            backlog["items"].append(item)
        barrier, lock = threading.Barrier(3), threading.Lock()
        finished, entered = set(), []

        def native(*args, **kwargs):
            if kwargs.get("readonly"):
                return self.native(*args, **kwargs)
            identifier = self.task(args[2])["id"]
            with lock:
                entered.append(identifier)
                if identifier == "task-four":
                    self.assertTrue(
                        {"task-one0", "task-two0", "task-three"} <= finished
                    )
                if identifier == "task-five":
                    self.assertIn("task-four", finished)
            if identifier in {"task-one0", "task-two0", "task-three"}:
                barrier.wait(timeout=5)
            result = self.native(*args, **kwargs)
            with lock:
                finished.add(identifier)
            return result

        owner = self.owner(backlog, native, maximum=8)
        result = watcher.run(
            owner.directory,
            lambda: False,
            execute=lambda _, stop: owner.execute(stop_requested=stop),
            notify=lambda _: "submitted",
            interval=0.02,
        )
        self.assertEqual(result["state"], "completed", result)
        self.assertEqual(entered[-2:], ["task-four", "task-five"])
        self.assertEqual(result["managed_native_slots"], 0)


if __name__ == "__main__":
    unittest.main()
