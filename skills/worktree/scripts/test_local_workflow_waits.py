"""Real Store/Git fixtures; native workers are deterministic in-process seams."""

import concurrent.futures
import json
from pathlib import Path
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from local_workflow import runner


class WaitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local-workflow-waits-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(self.root / "registry")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "README.md").write_text("original\n")
        self.state = self.root / "state"
        self.workers = []

    def plan(self, paths=("result.txt",)):
        return {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Implement independent fixture files",
            "tasks": [
                {
                    "id": f"t{index}",
                    "goal": "Write " + path,
                    "write_paths": [path],
                    "depends_on": [],
                    "checks": [],
                    "max_attempts": 2,
                    "timeout_seconds": 30,
                }
                for index, path in enumerate(paths)
            ],
            "checks": [[sys.executable, "-c", "pass"]],
        }

    def start(self, plan=None, **kwargs):
        return runner.start(
            self.source,
            "codex",
            "implement",
            plan or self.plan(),
            state_root=self.state,
            **kwargs,
        )

    def native(
        self, host, cwd, prompt, artifacts, *, readonly=False, on_event=None, **kwargs
    ):
        if readonly:
            return {
                "status": "succeeded",
                "quiescent": True,
                "result": {"status": "passed", "summary": "Reviewed", "findings": []},
            }
        task = json.loads(
            prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
        )["task"]
        self.workers.append(task["id"])
        on_event({"event": "launch", "pid": 123, "invocation": task["id"]})
        for path in task["write_paths"]:
            (Path(cwd) / path).write_text("implemented\n")
        return {
            "status": "succeeded",
            "quiescent": True,
            "result": {
                "status": "implemented",
                "summary": "Done",
                "changed_files": task["write_paths"],
            },
        }

    def controller(self, directory, **kwargs):
        return runner.Controller(
            directory,
            native=self.native,
            command=lambda *a, **k: {"status": "succeeded", "quiescent": True},
            observe_resources=kwargs.pop("observe_resources", lambda: {"admit": True}),
            wait_seconds=kwargs.pop("wait_seconds", 0.01),
            **kwargs,
        )

    def test_cpu_wait_stays_active_without_attempt_then_launches_once(self):
        control = self.controller(self.start()["run_dir"])
        observations = []

        def resources():
            state = control.status()
            observations.append(state)
            return {"admit": len(observations) >= 3, "reason": "host_cpu_busy"}

        control.observe_resources = resources
        result = control.execute()
        self.assertEqual(result["status"], "delivered")
        self.assertEqual(self.workers, ["t0"])
        self.assertEqual(observations[1]["state"], "active")
        self.assertEqual(observations[1]["tasks"][0]["attempt"], 0)
        self.assertEqual(observations[1]["wait"]["reason"], "host_cpu_busy")
        self.assertIsInstance(observations[1]["wait"]["next_check"], float)
        self.assertIsNone(control.status()["wait"])

    def test_wait_projection_replaces_prior_observation_without_history_growth(self):
        control = self.controller(self.start()["run_dir"])
        events = control.store.events(control.id)
        for index in range(20):
            control.store.record_wait(control.id, "host_cpu_busy", 1000 + index)
        self.assertEqual(
            control.status()["wait"], {"reason": "host_cpu_busy", "next_check": 1019}
        )
        self.assertEqual(control.store.events(control.id), events)
        self.assertEqual(control.status()["tasks"][0]["attempt"], 0)

    def _shared_wait(self, capacity):
        control = self.controller(self.start()["run_dir"])
        reserved = []
        leases = []
        if capacity:
            for number in range(8):
                lease = {
                    "lease_id": f"other-{number}",
                    "owner": {"host": "claude", "role": "task", "number": number},
                }
                control.capacity.reserve(lease["lease_id"], lease["owner"])
                leases.append(lease)
        else:
            other = self.plan(("result.txt",))
            control.store.create_run(
                "other",
                "implement",
                str(self.source),
                other["objective"],
                other,
                {"max_workers": 8},
            )
            reserved = control.store.reserve_ready("other", 1)
        observed = []
        wait = control._wait_for_admission

        def after_wait(reason):
            result = wait(reason)
            current = control.status()
            observed.append(current)
            self.assertEqual(current["state"], "active")
            self.assertEqual(current["tasks"][0]["attempt"], 0)
            self.assertEqual(
                current["wait"]["reason"],
                "shared_capacity" if capacity else "write_claims",
            )
            self.assertFalse(self.workers)
            for lease in leases:
                control.capacity.finish(
                    lease["lease_id"], lease["owner"], {"quiescent": True}
                )
            for task in reserved:
                control.store.complete_task(
                    "other",
                    task["id"],
                    task["attempt"],
                    "blocked",
                    {"quiescent": True, "reason": "fixture stopped"},
                )
            return result

        with patch.object(control, "_wait_for_admission", side_effect=after_wait):
            self.assertEqual(control.execute()["status"], "delivered")
        self.assertEqual(len(observed), 1)
        self.assertEqual(self.workers, ["t0"])
        self.assertEqual(control.status()["tasks"][0]["attempt"], 1)

    def test_shared_capacity_wait_does_not_consume_attempt(self):
        self._shared_wait(True)

    def test_planning_slot_wait_preserves_attempt_until_verified_release(self):
        control = self.controller(self.start()["run_dir"])
        for number in range(7):
            control.capacity.reserve(
                f"other-{number}", {"role": "task", "host": "claude", "number": number}
            )
        owner = {
            "project_dir": str(self.root / "planning"),
            "invocation": "one",
            "role": "planner",
            "host": "codex",
        }
        control.capacity.reserve("planning", owner)
        observations = []
        wait = control._wait_for_admission

        def after_wait(reason):
            result = wait(reason)
            current = control.status()
            observations.append(current)
            self.assertEqual(current["tasks"][0]["attempt"], 0)
            self.assertEqual(current["wait"]["reason"], "shared_capacity")
            self.assertFalse(self.workers)
            observation = {
                "quiescent": len(observations) == 2,
                "reason": "exact invocation observation",
            }
            control.capacity.finish("planning", owner, observation)
            self.assertEqual(
                control.capacity.lookup("planning")["state"],
                "released" if len(observations) == 2 else "unknown",
            )
            return result

        with patch.object(control, "_wait_for_admission", side_effect=after_wait):
            self.assertEqual(control.execute()["status"], "delivered")
        self.assertEqual(len(observations), 2)
        self.assertEqual(self.workers, ["t0"])
        self.assertEqual(control.status()["tasks"][0]["attempt"], 1)
        self.assertEqual(control.capacity.lookup("planning")["state"], "released")

    def test_claim_wait_does_not_consume_attempt(self):
        self._shared_wait(False)

    def test_genuine_dependency_block_is_not_a_resource_wait(self):
        plan = self.plan(("first.txt", "second.txt"))
        plan["tasks"][1]["depends_on"] = ["t0"]
        control = self.controller(
            self.start(plan)["run_dir"],
            observe_resources=lambda: {"admit": False, "reason": "host_cpu_busy"},
        )
        task = control.store.reserve_ready(control.id, 1)[0]
        control.store.complete_task(
            control.id,
            task["id"],
            task["attempt"],
            "blocked",
            {"quiescent": True, "reason": "external decision needed"},
        )
        with patch.object(
            control, "_wait_for_admission", side_effect=AssertionError("must not wait")
        ):
            result = control.execute()
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["tasks"][1]["attempt"], 0)
        self.assertFalse(self.workers)

    def test_unknown_and_exhausted_attempts_are_not_temporary_capacity(self):
        control = self.controller(self.start()["run_dir"])
        task = control.store.reserve_ready(control.id, 1)[0]
        self.assertEqual(
            control.store.scheduling_assessment(control.id)["reason"],
            "unresolved_attempts",
        )
        control.store.complete_task(
            control.id, task["id"], task["attempt"], "blocked", {"quiescent": True}
        )
        control.store.retry_task(control.id, task["id"])
        task = control.store.reserve_ready(control.id, 1)[0]
        control.store.complete_task(
            control.id, task["id"], task["attempt"], "blocked", {"quiescent": True}
        )
        self.assertEqual(
            control.store.scheduling_assessment(control.id),
            {"status": "blocked", "reason": "attempts_exhausted"},
        )

    def _interrupt_wait(self, action):
        stopped = threading.Event()
        control = self.controller(
            self.start()["run_dir"],
            wait_seconds=60,
            stop_requested=stopped.is_set,
            observe_resources=lambda: {"admit": False, "reason": "host_cpu_busy"},
        )
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(control.execute)
            deadline = time.monotonic() + 5
            while not control.status()["wait"] and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(control.status()["wait"]["reason"], "host_cpu_busy")
            if action == "stop":
                stopped.set()
            elif action == "pause":
                control.store.set_run_state(control.id, "paused")
            else:
                control.store.cancel_run(control.id)
            result = future.result(timeout=3)
        self.assertEqual(
            result["state"], "cancelled" if action == "cancel" else "paused"
        )
        self.assertEqual(result["tasks"][0]["attempt"], 0)
        self.assertEqual(result["cancel_requested"], action == "cancel")
        self.assertFalse(self.workers)
        if action == "stop":
            self.assertEqual(
                result["wait"], {"reason": "app_session_ended", "next_check": None}
            )

    def test_pause_interrupts_sixty_second_wait(self):
        self._interrupt_wait("pause")

    def test_cancel_interrupts_sixty_second_wait(self):
        self._interrupt_wait("cancel")

    def test_cancel_between_resource_observation_and_wait_publication(self):
        def admission():
            control.store.cancel_run(control.id)
            return {"admit": False, "reason": "host_cpu_busy"}

        control = self.controller(self.start()["run_dir"], observe_resources=admission)
        result = control.execute()
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(result["tasks"][0]["attempt"], 0)
        self.assertFalse(self.workers)

    def test_session_stop_pauses_without_permanent_cancellation(self):
        self._interrupt_wait("stop")

    def test_pause_during_reconciliation_is_not_reopened_by_scheduler(self):
        control = self.controller(self.start()["run_dir"])

        def reconcile():
            control.store.set_run_state(control.id, "paused")

        with patch.object(control, "_reconcile", side_effect=reconcile):
            result = control.execute()
        self.assertEqual(result["state"], "paused")
        self.assertEqual(result["tasks"][0]["attempt"], 0)
        self.assertFalse(self.workers)

    def test_session_stop_reaches_owned_native_callback_and_retains_candidate(self):
        control, result = self._stopped_candidate()
        self.assertEqual(result["state"], "paused")
        self.assertFalse(result["cancel_requested"])
        task = control.store.get_task(control.id, "t0")
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["result"]["reason"], "app_session_ended")
        self.assertIsNotNone(task["result"]["candidate"]["commit"])
        self.assertFalse(control._can_retry(task))
        self.assertFalse(control.store.operations(control.id, pending_only=True))
        self.assertFalse((self.source / "result.txt").exists())

    def _stopped_candidate(self):
        stopped = threading.Event()
        control = self.controller(
            self.start()["run_dir"], stop_requested=stopped.is_set
        )

        def native(host, cwd, prompt, artifacts, *, on_event, cancelled, **kwargs):
            on_event(
                {"event": "launch", "pid": 123, "invocation": "stopped-native-fixture"}
            )
            (Path(cwd) / "result.txt").write_text("unfinished candidate\n")
            stopped.set()
            self.assertTrue(cancelled())
            return {"status": "cancelled", "quiescent": True, "reason": "cancelled"}

        control.native = native
        result = control.execute()
        return control, result

    def test_new_entry_resumes_verified_session_stop_with_original_spending(self):
        old, _ = self._stopped_candidate()
        self.assertEqual(old.execute()["state"], "paused")
        self.assertEqual(old.store.get_task(old.id, "t0")["attempt"], 1)
        control = self.controller(old.directory)
        original = control.native

        def native(host, cwd, prompt, artifacts, *, readonly=False, **kwargs):
            if not readonly:
                self.assertEqual(
                    (Path(cwd) / "result.txt").read_text(), "unfinished candidate\n"
                )
            return original(host, cwd, prompt, artifacts, readonly=readonly, **kwargs)

        control.native = native
        with patch.object(
            runner.hosts, "inspect_invocation", return_value={"quiescent": True}
        ) as inspect:
            result = control.execute()
        self.assertEqual(result["status"], "delivered")
        inspect.assert_called_once_with(old.directory / "attempts" / "t0-1" / "worker")
        self.assertEqual(control.store.get_task(control.id, "t0")["attempt"], 2)
        self.assertEqual(self.workers, ["t0"])
        self.assertEqual(
            (old.directory / "workspace/tasks/t0-1/result.txt").read_text(),
            "unfinished candidate\n",
        )

    def test_new_entry_refuses_session_stop_with_unverified_invocation(self):
        old, _ = self._stopped_candidate()
        control = self.controller(old.directory)
        before = control.store.get_task(control.id, "t0")
        with patch.object(
            runner.hosts, "inspect_invocation", return_value={"quiescent": False}
        ):
            with self.assertRaisesRegex(runner.RunnerError, "closure is unverified"):
                control.execute()
        self.assertEqual(control.store.get_task(control.id, "t0"), before)
        self.assertEqual(control.status()["state"], "blocked")
        self.assertFalse(self.workers)

    def test_new_entry_refuses_changed_stopped_candidate_without_spending(self):
        old, _ = self._stopped_candidate()
        (old.directory / "workspace/tasks/t0-1/result.txt").write_text(
            "later human edit\n"
        )
        control = self.controller(old.directory)
        with patch.object(
            runner.hosts, "inspect_invocation", return_value={"quiescent": True}
        ):
            with self.assertRaisesRegex(runner.RunnerError, "retained finished input"):
                control.execute()
        self.assertEqual(control.store.get_task(control.id, "t0")["attempt"], 1)
        self.assertFalse(self.workers)

    def test_dependency_refills_before_unrelated_long_worker_finishes(self):
        plan = self.plan(("a.txt", "b.txt", "c.txt"))
        plan["tasks"][2]["depends_on"] = ["t0"]
        control = self.controller(self.start(plan)["run_dir"])
        original = control.native
        long_started = threading.Event()
        child_started = threading.Event()

        def native(host, cwd, prompt, artifacts, *, readonly=False, **kwargs):
            if not readonly:
                task = json.loads(
                    prompt.split("\n", 1)[1].split("\n\nEngineering procedure", 1)[0]
                )["task"]
                if task["id"] == "t0":
                    self.assertTrue(long_started.wait(5))
                elif task["id"] == "t1":
                    long_started.set()
                    self.assertTrue(child_started.wait(5))
                else:
                    self.assertEqual(
                        control.store.get_task(control.id, "t1")["status"], "reserved"
                    )
                    child_started.set()
            return original(host, cwd, prompt, artifacts, readonly=readonly, **kwargs)

        control.native = native
        with patch.object(
            control, "_wait_for_admission", side_effect=AssertionError("no wave wait")
        ):
            self.assertEqual(control.execute()["status"], "delivered")
        self.assertTrue(child_started.is_set())

    def test_keyed_intake_replay_returns_exact_run_and_rejects_changed_plan(self):
        original = self.start(admission_key="1" * 64, project_id="a" * 64)
        with patch.object(
            runner.workspace, "capture", side_effect=AssertionError("no recapture")
        ):
            replay = self.start(admission_key="1" * 64, project_id="a" * 64)
        self.assertEqual(replay["run_id"], original["run_id"])
        changed = self.plan()
        changed["tasks"][0]["goal"] = "Different goal"
        with self.assertRaisesRegex(runner.RunnerError, "another intake"):
            self.start(changed, admission_key="1" * 64, project_id="a" * 64)
        with self.assertRaisesRegex(runner.RunnerError, "already has a run"):
            self.start()

    def test_capture_completed_before_crash_is_reused_by_same_admission(self):
        capture = runner.workspace.capture

        def crash_after_capture(*args):
            capture(*args)
            raise RuntimeError("fixture capture completed before caller crash")

        with patch.object(runner.workspace, "capture", side_effect=crash_after_capture):
            with self.assertRaisesRegex(RuntimeError, "fixture capture"):
                self.start(admission_key="2" * 64, project_id="a" * 64)
        admission = runner.read_json(self.state / "admissions" / ("2" * 64 + ".json"))
        saved = self.state / "runs" / admission["run_id"] / "workspace" / "capture.json"
        before = saved.read_bytes()
        with patch.object(
            runner.workspace, "capture", side_effect=AssertionError("no recapture")
        ):
            result = self.start(admission_key="2" * 64, project_id="a" * 64)
        self.assertEqual(result["run_id"], admission["run_id"])
        self.assertEqual(saved.read_bytes(), before)
        self.assertEqual(len(list((self.state / "runs").iterdir())), 1)

    def test_partial_capture_is_retained_without_second_run_or_blind_replay(self):
        def partial(source, directory):
            (directory / "workspace").mkdir()
            (directory / "workspace" / "partial").write_text("retained\n")
            raise RuntimeError("fixture partial capture")

        with patch.object(runner.workspace, "capture", side_effect=partial):
            with self.assertRaisesRegex(RuntimeError, "partial capture"):
                self.start(admission_key="3" * 64)
        before = (self.state / "admissions" / ("3" * 64 + ".json")).read_bytes()
        with patch.object(
            runner.workspace, "capture", side_effect=AssertionError("no replay")
        ):
            with self.assertRaisesRegex(runner.RunnerError, "explicit reconciliation"):
                self.start(admission_key="3" * 64)
        self.assertEqual(
            (self.state / "admissions" / ("3" * 64 + ".json")).read_bytes(), before
        )
        self.assertEqual(len(list((self.state / "runs").iterdir())), 1)

    def _publication_crash(self, stage):
        write = runner.write_json
        failed = []

        def crash(path, value):
            if not failed and (
                (stage == "config" and Path(path).name == "run.json")
                or (stage == "pointer" and Path(path).parent.name == "projects")
            ):
                failed.append(str(path))
                raise RuntimeError("fixture publication crash")
            return write(path, value)

        with patch.object(runner, "write_json", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "publication crash"):
                self.start(admission_key="4" * 64)
        reservation = runner.read_json(self.state / "admissions" / ("4" * 64 + ".json"))
        with patch.object(
            runner.workspace, "capture", side_effect=AssertionError("no recapture")
        ):
            replay = self.start(admission_key="4" * 64)
        self.assertEqual(replay["run_id"], reservation["run_id"])
        self.assertEqual(
            runner.discover(self.source, "codex", state_root=self.state),
            Path(replay["run_dir"]),
        )
        with self.controller(replay["run_dir"]).store._connection() as connection:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1
            )

    def test_database_publication_crash_does_not_duplicate_run(self):
        self._publication_crash("config")

    def test_config_publication_crash_repairs_only_missing_current_pointer(self):
        self._publication_crash("pointer")

    def test_standalone_independent_scope_requires_blocked_quiescent_predecessor(self):
        first = self.start(admission_key="5" * 64)
        control = self.controller(first["run_dir"])
        independent = self.plan(("different.txt",))
        with self.assertRaisesRegex(ValueError, "blocked predecessor"):
            self.start(
                independent,
                admission_key="6" * 64,
                allow_independent=True,
            )
        control.store.set_run_state(control.id, "blocked")
        with runner.file_lock(Path(first["run_dir"]) / "execute.lock"):
            with self.assertRaisesRegex(runner.RunnerError, "already executing"):
                self.start(
                    independent,
                    admission_key="6" * 64,
                    allow_independent=True,
                )
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.start(admission_key="6" * 64, allow_independent=True)
        second = self.start(
            independent,
            admission_key="6" * 64,
            allow_independent=True,
        )
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertEqual(control.store.get_run(control.id)["state"], "blocked")
        replay = self.start(admission_key="5" * 64)
        self.assertEqual(replay["run_id"], first["run_id"])
        self.assertEqual(
            runner.discover(self.source, "codex", state_root=self.state),
            Path(second["run_dir"]),
        )

    def test_released_claims_do_not_release_retained_plan_scope(self):
        first = self.start(admission_key="7" * 64)
        control = self.controller(first["run_dir"])
        task = control.store.reserve_ready(control.id, 1)[0]
        control.store.complete_task(
            control.id, task["id"], task["attempt"], "blocked", {"quiescent": True}
        )
        control.store.set_run_state(control.id, "blocked")
        with self.assertRaisesRegex(ValueError, "overlaps"):
            self.start(admission_key="8" * 64, allow_independent=True)
        with self.assertRaisesRegex(runner.RunnerError, "invocation closure"):
            self.start(
                self.plan(("different.txt",)),
                admission_key="8" * 64,
                allow_independent=True,
            )
        self.assertFalse((self.state / "admissions" / ("8" * 64 + ".json")).exists())

    def test_pending_effect_prevents_independent_admission(self):
        first = self.start(admission_key="9" * 64)
        control = self.controller(first["run_dir"])
        control.store.begin_operation(control.id, "pending-effect", "delivery", {})
        control.store.set_run_state(control.id, "blocked")
        with self.assertRaisesRegex(ValueError, "unresolved effects"):
            self.start(
                self.plan(("different.txt",)),
                admission_key="b" * 64,
                allow_independent=True,
            )

    def test_independent_admission_consumes_exact_stopped_invocation_proof(self):
        first = self.start(admission_key="c" * 64)
        control = self.controller(first["run_dir"])
        task = control.store.reserve_ready(control.id, 1)[0]
        control.store.complete_task(
            control.id, task["id"], task["attempt"], "blocked", {"quiescent": True}
        )
        control.store.set_run_state(control.id, "blocked")
        stage = Path(first["run_dir"]) / "attempts" / "t0-1" / "worker"
        runner.write_json(stage / "stage.json", {"kind": "worker"})
        # Host process identity/cleanup verification has separate real-supervisor
        # tests. This seam asserts intake requests that exact retained invocation.
        with patch.object(
            runner.hosts, "inspect_invocation", return_value={"quiescent": True}
        ) as inspect:
            result = self.start(
                self.plan(("different.txt",)),
                admission_key="d" * 64,
                allow_independent=True,
            )
        inspect.assert_called_once_with(stage)
        self.assertNotEqual(result["run_id"], first["run_id"])


if __name__ == "__main__":
    unittest.main()
