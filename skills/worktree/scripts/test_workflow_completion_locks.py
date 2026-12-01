"""Real-process acquisition tests; synthetic owner bodies grant no native proof."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest

import workflow_execution as engine
import workflow_state as state


class CompletionLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.processes = []
        self.addCleanup(self.stop)

    def stop(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=5)

    def hold(self, path):
        process = subprocess.Popen([sys.executable, "-B", "-c",
            "import sys\nfrom pathlib import Path\nfrom workflow_state import lock\n"
            "with lock(Path(sys.argv[1])):\n print('held',flush=True)\n sys.stdin.readline()\n",
            str(path)], cwd=Path(__file__).parent, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        self.assertEqual(process.stdout.readline().strip(), "held")
        return process

    def test_try_lock_is_one_attempt_and_does_not_wait(self):
        self.hold(self.root)
        # Real contention plus a forbidden sleep distinguishes try from waiting.
        from unittest import mock
        with mock.patch.object(state.time, "sleep", side_effect=AssertionError("try lock slept")), \
                self.assertRaises(state.WorkflowError) as caught:
            with state.try_lock(self.root):
                self.fail("contended lock admitted")
        self.assertEqual(caught.exception.code, "WORKFLOW_BUSY")

    def test_non_lifo_release_preserves_execution_reentrancy(self):
        project, execution = self.root / "project", self.root / "execution"
        with ExitStack() as outer, ExitStack() as selected:
            outer.enter_context(state.lock(project))
            selected.enter_context(state.lock(execution))
            outer.close()
            # A second descriptor would contend with our first; successful
            # one-attempt entry therefore proves the remaining lock is tracked.
            with state.try_lock(execution), state.try_lock(project):
                self.assertIn(str(execution / "transition.lock"), state._held_locks.paths)
        self.assertNotIn(str(execution / "transition.lock"), state._held_locks.paths)

    def test_execution_contention_unwinds_project_before_body(self):
        run = self.root / "project/run"
        self.hold(engine.execution_dir(run, "FEAT-001"))
        from unittest import mock
        with mock.patch.object(state.time, "sleep", side_effect=AssertionError("execution acquisition waited")), \
                self.assertRaises(engine.ExecutionError) as caught:
            with engine._execution_transition_lock(run, "FEAT-001"):
                self.fail("contended execution admitted")
        self.assertEqual(caught.exception.code, "WORKFLOW_BUSY")
        with state.try_lock(run.parent):
            pass

    def probe(self, path):
        result = subprocess.run([sys.executable, "-B", "-c",
            "import sys\nfrom pathlib import Path\nfrom workflow_state import try_lock\n"
            "with try_lock(Path(sys.argv[1])): print('acquired')\n", str(path)],
            cwd=Path(__file__).parent, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "acquired")

    def test_all_nine_raw_execution_sites_unwind_without_entering_bodies(self):
        """Only pre-lock manifest/auth inputs for the cohort are synthetic."""
        from unittest import mock
        import workflow_revision as revision
        import workflow_current_revalidation as current
        import workflow_projects as projects
        import workflow_phase_upgrade as phase
        import workflow_unresolved_recovery as recovery
        import workflow_helper_cohort as cohort
        run = self.root / "home/project/run"
        execution = "FEAT-002"
        self.hold(engine.execution_dir(run, execution))
        review = run / "review.json"
        state.write(review, {})
        candidates = [
            ("pending revision", lambda: revision.observe_pending_revision(run, execution)),
            ("current admit", lambda: current.admit(run, "fixture", {"execution_id": execution})),
            ("current resolve", lambda: current.resolve(run, "fixture", {
                "execution_id": execution, "expected_head": None, "generation": "a" * 64, "evidence": {}})),
            ("deferred occupancy", lambda: projects.retain_deferred_integration(run, execution)),
            ("phase upgrade", lambda: phase.adopt(run, execution, expected_checkpoint_sha256="a" * 64,
                expected_coordinator_sha256="b" * 64, review_path=review, session="fixture")),
            ("recovery operate", lambda: recovery.operate(run, "fixture", {
                "execution_id": execution, "expected_head": None, "action": "diagnosis", "arguments": {}, "evidence": {}})),
            ("recovery defer", lambda: recovery.defer(run, "fixture", {
                "execution_id": execution, "expected_head": None, "reason": "fixture", "evidence": {}})),
            ("recovery resolve", lambda: recovery.resolve(run, "fixture", {
                "execution_id": execution, "expected_head": None, "oracle": {}, "evidence": {}})),
            ("cohort second execution", lambda: cohort.adopt(run, review, "fixture")),
        ]
        manifest = {"executions": [{"execution_id": "FEAT-001"}, {"execution_id": execution}]}
        with mock.patch.object(cohort, "_owner", return_value=({}, {})), \
                mock.patch.object(cohort, "_manifest", return_value=manifest), \
                mock.patch.object(state.time, "sleep", side_effect=AssertionError("raw acquisition waited")):
            for name, call in candidates:
                with self.subTest(owner=name), self.assertRaises((state.WorkflowError, engine.ExecutionError)) as caught:
                    call()
                self.assertEqual(caught.exception.code, "WORKFLOW_BUSY")
                self.probe(run.parent)
                self.probe(engine.execution_dir(run, "FEAT-001"))
                self.probe(cohort.support._repair_owner()._repair_root(run, "FEAT-001"))
        self.assertEqual(list(run.rglob("*.json")), [review])

    def test_liveness_waits_for_execution_acquisition_and_enters_body_once(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        from unittest import mock
        import workflow_unresolved_recovery as recovery
        run = self.root / "project/run"
        holder = self.hold(engine.execution_dir(run, "FEAT-001"))
        waited = threading.Event()
        resume = threading.Event()
        calls = []
        real_acquire = engine._execution_transition_lock
        from contextlib import contextmanager
        @contextmanager
        def observed(*args, **kwargs):
            try:
                with real_acquire(*args, **kwargs):
                    yield
            except engine.ExecutionError as error:
                if error.code == "WORKFLOW_BUSY":
                    # The owner has unwound the project lock. Keep this retry
                    # paused while the independent process probes that release.
                    waited.set()
                    self.assertTrue(resume.wait(10), "acquisition observer was not released")
                raise
        def heartbeat_task(run, execution):
            calls.append("body")
            return "completed"
        with mock.patch.object(engine, "_execution_transition_lock", observed), \
                mock.patch.object(recovery, "frozen", return_value=False), \
                mock.patch.object(recovery, "require_execution_open"), \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(engine._serialized_transition(heartbeat_task), run, "FEAT-001")
            try:
                self.assertTrue(waited.wait(3))
                self.assertEqual(calls, [])
                self.probe(run.parent)
            finally:
                holder.communicate("release\n", timeout=5)
                resume.set()
            self.assertEqual(future.result(timeout=5), "completed")
        self.assertEqual(calls, ["body"])

    def test_cli_complete_delegates_to_owner_without_coarse_lock(self):
        from unittest import mock
        import workflow_transition as cli
        with mock.patch.object(cli, "_execute", return_value="owner") as execute, \
                mock.patch.object(state, "lock", side_effect=AssertionError("coarse CLI lock")):
            args = SimpleNamespace(command="wave-complete", run_dir=self.root)
            self.assertEqual(cli.execute(args), "owner")
            execute.assert_called_once_with(args)


if __name__ == "__main__":
    unittest.main()
