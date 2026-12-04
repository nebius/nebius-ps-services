"""Real-Git scheduling/delivery tests with deterministic native process seams."""

from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from local_workflow import runner


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="local-runner-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(self.root / "registry")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "README.md").write_text("original\n")
        self.state = self.root / "state"

    def plan(self, count=2):
        return {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Add independent files",
            "tasks": [
                {
                    "id": f"task-{i}",
                    "goal": f"Write result-{i}.txt",
                    "write_paths": [f"result-{i}.txt"],
                    "checks": [],
                    "max_attempts": 1,
                    "timeout_seconds": 30,
                }
                for i in range(count)
            ],
            "checks": [[sys.executable, "-c", "print('verified')"]],
        }

    def create(self, plan=None):
        result = runner.start(
            self.source,
            "codex",
            "implement",
            plan or self.plan(),
            state_root=self.state,
        )
        return Path(result["run_dir"])

    def test_independent_workers_overlap_and_deliver_without_touching_source_until_checks(
        self,
    ):
        directory = self.create()
        barrier = threading.Barrier(2)
        observed = []
        lock = threading.Lock()

        def native(
            host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
        ):
            if readonly:
                packet = json.loads(prompt.split("\n", 1)[1])["review_context"]
                self.assertEqual(packet["status"], "ready")
                self.assertTrue(packet["unchanged_inputs"]["matches_baseline"])
                self.assertEqual(len(packet["files"]), 1)
                self.assertIsNone(packet["files"][0]["before"])
                self.assertEqual(packet["files"][0]["after"]["text"], "implemented\n")
                return {
                    "status": "succeeded",
                    "quiescent": True,
                    "result": {
                        "status": "passed",
                        "summary": "Reviewed",
                        "findings": [],
                    },
                }
            spec = json.loads(
                prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
            )["task"]
            on_event({"event": "launch", "pid": 123, "invocation": spec["id"]})
            with lock:
                observed.append(spec["id"])
            barrier.wait(timeout=5)
            (Path(cwd) / spec["write_paths"][0]).write_text("implemented\n")
            self.assertFalse((self.source / spec["write_paths"][0]).exists())
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {
                    "status": "implemented",
                    "summary": "Done",
                    "changed_files": spec["write_paths"],
                },
            }

        def command(argv, cwd, artifacts, timeout, **kwargs):
            self.assertTrue((Path(cwd) / "result-0.txt").exists())
            self.assertTrue((Path(cwd) / "result-1.txt").exists())
            self.assertFalse((self.source / "result-0.txt").exists())
            return {"status": "succeeded", "quiescent": True, "exitcode": 0}

        control = runner.Controller(
            directory,
            native=native,
            command=command,
            observe_resources=lambda: {"admit": True},
        )
        result = control.execute()
        self.assertEqual(result["status"], "delivered", result)
        self.assertEqual(set(observed), {"task-0", "task-1"})
        self.assertEqual((self.source / "README.md").read_text(), "original\n")
        self.assertEqual(control.store.get_run(control.id)["state"], "completed")

    def test_incomplete_review_context_does_not_launch_reviewer(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )
        with (
            patch.object(
                runner.workspace,
                "review_context",
                return_value={
                    "status": "blocked",
                    "reason": "review_bound_exceeded",
                },
            ),
            patch.object(control, "_native_stage") as native,
        ):
            result = control._review(
                self.source,
                {"id": "task-0"},
                directory / "review-refused",
            )
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "review_bound_exceeded")
        native.assert_not_called()

    def test_unknown_native_retains_claim_and_restart_does_not_relaunch(self):
        directory = self.create(self.plan(1))
        calls = []

        def native(host, cwd, prompt, artifacts, *, on_event, **kwargs):
            calls.append(1)
            on_event({"event": "launch", "pid": 123, "invocation": "unresolved"})
            return {
                "status": "unknown",
                "quiescent": False,
                "reason": "unknown descendants",
            }

        control = runner.Controller(
            directory, native=native, observe_resources=lambda: {"admit": True}
        )
        control.execute()
        self.assertEqual(len(calls), 1)
        self.assertEqual(control.store.list_tasks(control.id)[0]["status"], "running")
        with self.assertRaisesRegex(runner.RunnerError, "reconciliation"):
            control.execute()
        self.assertEqual(len(calls), 1)

    def test_check_that_mutates_source_never_counts_as_pass(self):
        directory = self.create(self.plan(1))

        def command(argv, cwd, artifacts, timeout, **kwargs):
            (Path(cwd) / "README.md").write_text("changed by check\n")
            return {"status": "succeeded", "quiescent": True}

        control = runner.Controller(directory, command=command)
        result = control._checks(self.source, [["unused"]], directory / "check", 10)
        self.assertEqual(result["reason"], "checks_changed_inputs")

    def test_uncompleted_checks_preserve_supervisor_cause_and_cannot_retry(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(directory)
        cases = [
            ("blocked", "memory_critical", True, False, None),
            ("blocked", "memory_unknown", True, False, None),
            ("blocked", "process_group_unavailable", True, False, None),
            ("blocked", "native_permission_or_auth_required", True, True, 2),
            ("timed_out", "timeout", True, True, -15),
            ("unknown", "supervision_failed", True, False, None),
            ("unknown", "cleanup_unverified", False, True, 1),
            ("cancelled", "cancelled", True, True, -15),
            ("failed", "command_failed", True, False, 1),
            ("failed", "command_failed", True, True, -9),
        ]
        for index, (status, reason, quiescent, terminal, exitcode) in enumerate(cases):
            outcome = {
                "status": status,
                "reason": reason,
                "quiescent": quiescent,
                "terminal": terminal,
                "exitcode": exitcode,
            }
            with (
                self.subTest(outcome=outcome),
                patch.object(control, "command", return_value=outcome),
            ):
                result = control._checks(
                    self.source, [["unused"]], directory / f"refused-{index}", 10
                )
                self.assertNotEqual(result["reason"], "check_failed")
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["check_outcome"], outcome)
                self.assertEqual(result["quiescent"], quiescent)
                self.assertFalse(
                    control._can_retry(
                        {"attempt": 1, "max_attempts": 3, "result": result}
                    )
                )
        self.assertFalse(
            control._can_retry(
                {"attempt": 1, "max_attempts": 3, "result": {"reason": "check_failed"}}
            )
        )

    def test_real_supervisor_timeout_and_memory_refusal_are_not_failed_checks(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(directory)
        cases = [
            ("memory", {"status": "unknown"}, "raise SystemExit(1)", 5, False),
            (
                "timeout",
                {"status": "normal"},
                "import time; time.sleep(10)",
                0.2,
                False,
            ),
            ("nonzero", {"status": "normal"}, "raise SystemExit(1)", 5, True),
        ]
        for label, memory, body, timeout, retryable in cases:
            with (
                self.subTest(label=label),
                patch.object(runner.hosts, "_memory_sample", return_value=memory),
            ):
                artifacts = directory / label
                result = control._checks(
                    self.source, [[sys.executable, "-c", body]], artifacts, timeout
                )
                terminal = runner.read_json(artifacts / "check-0" / "terminal.json")
                self.assertEqual(
                    result["check_outcome"],
                    {
                        key: terminal[key]
                        for key in (
                            "status",
                            "reason",
                            "quiescent",
                            "terminal",
                            "exitcode",
                        )
                    },
                )
                self.assertEqual(result["reason"] == "check_failed", retryable)
                self.assertEqual(
                    control._can_retry(
                        {"attempt": 1, "max_attempts": 3, "result": result}
                    ),
                    retryable,
                )

    def test_check_setup_refusal_does_not_spend_another_product_attempt(self):
        self._execute_check_failure(
            {
                "status": "blocked",
                "reason": "memory_unknown",
                "quiescent": True,
                "terminal": False,
                "exitcode": None,
            },
            retry_blocked=True,
        )

    def test_retry_disabled_applies_to_same_call_completed_check_failure(self):
        self._execute_check_failure(
            {
                "status": "failed",
                "reason": "command_failed",
                "quiescent": True,
                "terminal": True,
                "exitcode": 1,
            },
            retry_blocked=False,
        )

    def _execute_check_failure(self, outcome, *, retry_blocked):
        plan = self.plan(1)
        plan["tasks"][0].update(max_attempts=3, checks=[["verify-task"]])
        directory = self.create(plan)
        calls = []

        def native(host, cwd, prompt, artifacts, *, on_event, **kwargs):
            calls.append(1)
            on_event({"event": "launch", "pid": 123, "invocation": str(len(calls))})
            (Path(cwd) / "result-0.txt").write_text("retained candidate\n")
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {
                    "status": "implemented",
                    "summary": "Done",
                    "changed_files": ["result-0.txt"],
                },
            }

        control = runner.Controller(
            directory,
            native=native,
            command=lambda *a, **k: dict(outcome),
            observe_resources=lambda: {"admit": True},
        )
        control.execute(retry_blocked=retry_blocked)
        self.assertEqual(calls, [1])
        task = control.store.list_tasks(control.id)[0]
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["attempt"], 1)
        self.assertEqual(task["result"]["check_outcome"], outcome)
        self.assertIsNotNone(task["result"]["candidate"]["commit"])
        self.assertFalse((self.source / "result-0.txt").exists())
        if retry_blocked:
            # A later explicit continue must not turn unchanged setup evidence
            # into permission to spend another product attempt either.
            control.execute()
            self.assertEqual(calls, [1])
            self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 1)

    def test_status_does_not_audit_runtime_or_workspace(self):
        directory = self.create(self.plan(1))
        config = runner.read_json(directory / "run.json")
        Path(config["release"]["root"]).rename(directory / "runtime-unavailable")
        control = runner.Controller(directory)
        before = time.monotonic()
        status = control.status()
        self.assertFalse((self.root / "registry/capacity.sqlite").exists())
        self.assertLess(time.monotonic() - before, 1)
        self.assertIsInstance(status, dict)

    def test_sdlc_requires_requirement_and_milestone_mapping(self):
        plan = self.plan(1)
        plan["profile"] = "sdlc"
        with self.assertRaisesRegex(runner.RunnerError, "milestone"):
            runner.start(self.source, "codex", "sdlc", plan, state_root=self.state)

    def test_second_start_cannot_hide_active_run(self):
        self.create(self.plan(1))
        with self.assertRaisesRegex(runner.RunnerError, "already has a run"):
            self.create(self.plan(1))

    def test_retry_retains_candidate_and_check_diagnostic(self):
        plan = self.plan(1)
        plan["tasks"][0].update(max_attempts=2, checks=[["verify-task"]])
        directory = self.create(plan)
        workers = []

        def native(
            host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
        ):
            if readonly:
                return {
                    "status": "succeeded",
                    "quiescent": True,
                    "result": {
                        "status": "passed",
                        "summary": "Reviewed",
                        "findings": [],
                    },
                }
            body = json.loads(
                prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
            )
            target = Path(cwd) / "result-0.txt"
            workers.append(body)
            on_event({"event": "launch", "pid": 123, "invocation": str(len(workers))})
            if len(workers) == 2:
                self.assertEqual(target.read_text(), "first candidate\n")
                self.assertIn(
                    "expected corrected", body["previous_attempt"]["diagnostic"]
                )
            target.write_text(
                "corrected\n" if len(workers) == 2 else "first candidate\n"
            )
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {
                    "status": "implemented",
                    "summary": "Done",
                    "changed_files": [target.name],
                },
            }

        def command(argv, cwd, artifacts, timeout, **kwargs):
            okay = (Path(cwd) / "result-0.txt").read_text() == "corrected\n"
            return {
                "status": "succeeded" if okay else "failed",
                "quiescent": True,
                "exitcode": 0 if okay else 1,
                "terminal": True,
                "reason": "exited" if okay else "command_failed",
                "stderr": "expected corrected" if not okay else "",
            }

        control = runner.Controller(
            directory,
            native=native,
            command=command,
            observe_resources=lambda: {"admit": True},
        )
        result = control.execute()
        self.assertEqual(result["status"], "delivered", result)
        self.assertEqual(len(workers), 2)
        self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 2)

    def test_completed_native_effect_is_reconciled_without_duplicate_worker(self):
        directory = self.create(self.plan(1))
        calls = []

        def native(
            host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
        ):
            if readonly:
                return {
                    "status": "succeeded",
                    "quiescent": True,
                    "result": {
                        "status": "passed",
                        "summary": "Reviewed",
                        "findings": [],
                    },
                }
            calls.append(1)
            on_event({"event": "launch", "pid": 123, "invocation": "one"})
            (Path(cwd) / "result-0.txt").write_text("complete\n")
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {
                    "status": "implemented",
                    "summary": "Done",
                    "changed_files": ["result-0.txt"],
                },
            }

        control = runner.Controller(
            directory,
            native=native,
            command=lambda *a, **k: {"status": "succeeded", "quiescent": True},
            observe_resources=lambda: {"admit": True},
        )
        with patch.object(
            control.store,
            "complete_task",
            side_effect=RuntimeError("injected crash after receipt"),
        ):
            control.execute()
        self.assertEqual(control.store.list_tasks(control.id)[0]["status"], "running")
        # Adapter terminal/group reconciliation itself has separate process tests.
        with patch.object(
            runner.hosts, "inspect_invocation", return_value={"quiescent": True}
        ):
            result = control.execute()
        self.assertEqual(result["status"], "delivered", result)
        self.assertEqual(calls, [1])

    def test_permission_block_is_not_retried_in_same_execution(self):
        plan = self.plan(1)
        plan["tasks"][0]["max_attempts"] = 3
        directory = self.create(plan)
        calls = []

        def native(*args, **kwargs):
            calls.append(1)
            return {
                "status": "blocked",
                "quiescent": True,
                "reason": "native_permission_or_auth_required",
            }

        control = runner.Controller(
            directory, native=native, observe_resources=lambda: {"admit": True}
        )
        control.execute()
        self.assertEqual(calls, [1])
        self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 1)

    def _native_success(
        self, host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
    ):
        if readonly:
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {"status": "passed", "summary": "Reviewed", "findings": []},
            }
        spec = json.loads(
            prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
        )["task"]
        on_event({"event": "launch", "pid": 123, "invocation": spec["id"]})
        (Path(cwd) / spec["write_paths"][0]).write_text("implemented\n")
        return {
            "status": "succeeded",
            "quiescent": True,
            "result": {
                "status": "implemented",
                "summary": "Done",
                "changed_files": spec["write_paths"],
            },
        }

    def test_shared_pool_primitives_do_not_wait_or_submit_an_entire_batch(self):
        directory = self.create()
        entered, release = threading.Event(), threading.Event()

        def native(*args, readonly=False, **kwargs):
            if not readonly:
                entered.set()
                self.assertTrue(release.wait(5))
            return self._native_success(*args, readonly=readonly, **kwargs)

        control = runner.Controller(
            directory, native=native, observe_resources=lambda: {"admit": True}
        )
        with (
            control.ownership(),
            concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool,
        ):
            try:
                first = control.submit_one(pool)
                self.assertTrue(entered.wait(5))
                self.assertEqual(
                    [task["attempt"] for task in control.store.list_tasks(control.id)],
                    [1, 0],
                )
                self.assertEqual(control.assess_ready()["status"], "ready")
                with self.assertRaisesRegex(runner.RunnerError, "completed future"):
                    control.consume(*first)
                with self.assertRaisesRegex(runner.RunnerError, "Drain"):
                    control.finish_execution()
                second = control.submit_one(pool)
                self.assertIsNotNone(second)
                self.assertEqual(control.assess_ready()["status"], "running")
            finally:
                release.set()
            for future, task in (first, second):
                self.assertEqual(future.result(timeout=10)["status"], "succeeded")
                control.consume(future, task)
            self.assertTrue(control.delivery_ready())
            self.assertTrue(control.finish_execution(deliver=False)["delivery_ready"])
            self.assertEqual(control.capacity.active(), [])
            self.assertFalse((self.source / "result-0.txt").exists())

    def test_shared_capacity_refusal_does_not_spend_attempt_and_task_stages_reuse_slot(
        self,
    ):
        directory = self.create(self.plan(1))
        seen = []
        control = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )
        for number in range(8):
            control.capacity.reserve(
                f"external-{number}",
                {"role": "planner", "host": "claude", "number": number},
            )

        def native(*args, **kwargs):
            slots = control.capacity.active()
            own = [
                entry for entry in slots if entry["owner"].get("run_id") == control.id
            ]
            seen.append((kwargs["readonly"], len(slots), own[0]["lease_id"]))
            return self._native_success(*args, **kwargs)

        control.native = native
        with (
            control.ownership(),
            concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool,
        ):
            self.assertEqual(
                control.assess_ready(), {"status": "wait", "reason": "shared_capacity"}
            )
            self.assertIsNone(control.submit_one(pool))
            self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 0)
            control.capacity.finish(
                "external-0",
                {"role": "planner", "host": "claude", "number": 0},
                {"quiescent": True},
            )
            future, task = control.submit_one(pool)
            future.result(timeout=10)
            control.consume(future, task)
        self.assertEqual([item[:2] for item in seen], [(False, 8), (True, 8)])
        self.assertEqual(len({item[2] for item in seen}), 1)
        self.assertEqual(len(control.capacity.active()), 7)

    def test_taskless_native_stage_has_own_capacity_and_wait_has_no_invocation(self):
        directory = self.create(self.plan(1))
        calls = []
        control = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )
        for number in range(8):
            control.capacity.reserve(f"other-{number}", {"number": number})

        def native(*args, **kwargs):
            calls.append(control.capacity.active())
            return {"status": "blocked", "quiescent": True}

        control.native = native
        with control.ownership():
            result = control._native_stage(
                self.source,
                "Review",
                directory / "taskless",
                role="reviewer",
                readonly=True,
            )
            self.assertEqual(result["status"], "waiting")
            self.assertFalse((directory / "taskless/stage.json").exists())
            self.assertEqual(control.store.operations(control.id), [])
            control.capacity.finish("other-0", {"number": 0}, {"quiescent": True})
            control._native_stage(
                self.source,
                "Review",
                directory / "taskless",
                role="reviewer",
                readonly=True,
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 8)
        self.assertEqual(calls[0][-1]["owner"]["role"], "reviewer")
        self.assertEqual(len(control.capacity.active()), 7)

    def test_unreserved_capacity_cut_reconciles_without_attempt_or_native_launch(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )
        lease = control._reserve_capacity(
            {"run_id": control.id, "task_id": "task-0", "attempt": 1, "role": "task"}
        )
        with control.ownership():
            self.assertEqual(
                control.capacity.lookup(lease["lease_id"])["state"], "released"
            )
            self.assertEqual(control.store.list_tasks(control.id)[0]["attempt"], 0)
            self.assertEqual(control.store.operations(control.id), [])

    def test_destination_lock_covers_checks_and_apply_without_blocking_scheduler(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(
            directory,
            native=self._native_success,
            observe_resources=lambda: {"admit": True},
        )
        checks = []

        def command(*args, **kwargs):
            checks.append(True)
            with self.assertRaises(runner.workspace.DestinationBusy):
                with runner.workspace.destination_lock(control.capture):
                    self.fail("delivery released its destination while checking")
            self.assertFalse((self.source / "result-0.txt").exists())
            return {"status": "succeeded", "quiescent": True}

        control.command = command
        with (
            control.ownership(),
            concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future, task = control.submit_one(pool)
            future.result(timeout=10)
            control.consume(future, task)
            with runner.workspace.destination_lock(control.capture):
                self.assertEqual(
                    control.deliver(locked=True)["reason"], "destination_busy"
                )
            self.assertEqual(checks, [])
            self.assertTrue(control.delivery_ready())
            self.assertEqual(control.deliver(locked=True)["status"], "delivered")
        self.assertEqual(checks, [True])

    def test_disjoint_project_batch_intake_does_not_lock_active_sibling(self):
        project_id = "a" * 64
        first = runner.start(
            self.source,
            "codex",
            "implement",
            self.plan(1),
            state_root=self.state,
            project_id=project_id,
            admission_key="b" * 64,
            allow_independent=True,
        )
        control = runner.Controller(
            first["run_dir"], observe_resources=lambda: {"admit": True}
        )
        with control.ownership():
            other_plan = self.plan(1)
            other_plan["tasks"][0]["id"] = "other"
            other_plan["tasks"][0]["write_paths"] = ["other.txt"]
            second = runner.start(
                self.source,
                "codex",
                "implement",
                other_plan,
                state_root=self.state,
                project_id=project_id,
                admission_key="c" * 64,
                allow_independent=True,
            )
            self.assertNotEqual(first["run_id"], second["run_id"])
            self.assertEqual(control.store.get_run(control.id)["state"], "active")
            # Whole-batch claims remain held before any per-task slot exists.
            with self.assertRaisesRegex(ValueError, "overlaps"):
                runner.start(
                    self.source,
                    "codex",
                    "implement",
                    self.plan(1),
                    state_root=self.state,
                    project_id=project_id,
                    admission_key="d" * 64,
                    allow_independent=True,
                )

    def test_interrupted_delivery_waits_for_destination_then_finishes_original_effect(
        self,
    ):
        directory = self.create(self.plan(1))
        control = runner.Controller(
            directory,
            native=self._native_success,
            command=lambda *args, **kwargs: {"status": "succeeded", "quiescent": True},
            observe_resources=lambda: {"admit": True},
        )
        with (
            control.ownership(),
            concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool,
        ):
            future, task = control.submit_one(pool)
            future.result(timeout=10)
            control.consume(future, task)
            prepared = runner.workspace.prepare_delivery(
                control.capture, directory, writer_state=control._quiescence()
            )
            checked = control._checks(
                Path(prepared["candidate_path"]),
                self.plan(1)["checks"],
                directory / "fixture-checked-delivery",
                30,
            )
            control.store.begin_operation(
                control.id,
                "fixture-delivery",
                "delivery",
                {"prepared": prepared, "checks": checked},
                expected_generation=control.generation,
            )
        # Exact crash cut after durable delivery intent, before any destination write.
        resumed = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )
        with runner.workspace.destination_lock(control.capture):
            with resumed.ownership():
                self.assertTrue(resumed.delivery_ready())
                self.assertEqual(
                    resumed.deliver(locked=True)["reason"], "destination_busy"
                )
                self.assertFalse((self.source / "result-0.txt").exists())
                self.assertEqual(
                    len(resumed.store.operations(resumed.id, pending_only=True)), 1
                )
        with resumed.ownership():
            self.assertEqual(resumed.store.get_run(resumed.id)["state"], "completed")
            self.assertEqual(
                resumed.store.operations(resumed.id, pending_only=True), []
            )
        self.assertEqual((self.source / "result-0.txt").read_text(), "implemented\n")
        deliveries = [
            op
            for op in resumed.store.operations(resumed.id)
            if op["kind"] == "delivery"
        ]
        self.assertEqual(
            [op["operation_id"] for op in deliveries], ["fixture-delivery"]
        )

    def test_pool_submission_refusal_closes_only_its_unlaunched_reservation(self):
        directory = self.create(self.plan(1))
        control = runner.Controller(
            directory, observe_resources=lambda: {"admit": True}
        )

        class RefusedPool:
            def submit(self, *args):
                raise RuntimeError("pool stopped before submission")

        with control.ownership():
            with self.assertRaisesRegex(RuntimeError, "pool stopped"):
                control.submit_one(RefusedPool())
            task = control.store.list_tasks(control.id)[0]
            self.assertEqual((task["status"], task["attempt"]), ("blocked", 1))
            self.assertEqual(task["result"]["reason"], "submission_failed")
            self.assertEqual(control.capacity.active(), [])
            self.assertEqual(control.store.operations(control.id), [])

    def test_executing_catalog_must_match_authenticated_pin(self):
        directory = self.create(self.plan(1))
        release = runner.read_json(directory / "run.json")["release"]
        runner.verify_executing_release(release)
        root = Path(release["root"])
        path = root / "worktree/scripts/local_workflow/runner.py"
        path.chmod(0o600)
        path.write_bytes(path.read_bytes() + b"\n# another authenticated revision\n")
        path.chmod(0o400)
        manifest = runner.read_json(root / "release.json")
        manifest["files"]["worktree/scripts/local_workflow/runner.py"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
        manifest["digest"] = runner.digest(manifest["files"])
        runner.write_json(root / "release.json", manifest)
        release = {**release, "digest": manifest["digest"]}
        runner.verify_release(release)
        with self.assertRaisesRegex(runner.RunnerError, "Executing catalog differs"):
            runner.verify_executing_release(release)


if __name__ == "__main__":
    unittest.main()
