"""Admission concurrency tests with private state and controlled check execution.

Git/basis and native identities are fixtures here. The real producer, reservation,
publication and lifecycle locks run; no real workload or native session is used.
"""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import ExitStack
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

import workflow_execution as execution
import workflow_resources as resources
import workflow_task_acceptance as acceptance
from workflow_objectives import session_hash
from workflow_state import WorkflowError, digest, lock, read, write


class AcceptanceQueueTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="acceptance-queue-")
        self.addCleanup(self.temporary.cleanup)
        self.run = Path(self.temporary.name).resolve() / "run"
        self.policy = {"criteria": [{"id": "owned-check", "purpose": "implementation", "disposition": "check",
                                    "check": {"kind": "command"}}]}
        self.assignments = {}
        self.sessions = {}
        self.paths = {}
        self.entered = {}
        self.release = {}
        self.counts = {}
        self.mutex = threading.Lock()
        self.executing = 0
        self.maximum = 0
        for number in range(1, 4):
            task = f"TASK-{number:03d}"
            path = self.run / "assignments" / (task + ".json")
            assignment = {"run_dir": str(self.run), "execution_id": "FEAT-001", "wave_id": "WAVE-001",
                          "task_id": task, "assignment_digest": digest({"task": task}),
                          "basis_sha256": "a" * 64, "base_head": "b" * 40,
                          "worktree": str(self.run / task), "scope_cwd": str(self.run / task)}
            self.assignments[path] = assignment
            self.paths[task], self.sessions[task] = path, "native-" + task
            self.entered[task], self.release[task] = threading.Event(), threading.Event()
            self.counts[task] = 0
            write(self.state_path(self.run, "FEAT-001", "WAVE-001", task), {
                "status": "running", "attempt": 1, "worker_session_hash": session_hash(self.sessions[task])})
        self.patches = ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(mock.patch.object(resources, "historical_assignment",
                                                     side_effect=lambda path: dict(self.assignments[path])))
        self.patches.enter_context(mock.patch.object(execution, "task_path", side_effect=self.state_path))
        self.patches.enter_context(mock.patch.object(execution, "_load_coordinator", return_value={}))
        self.current = self.patches.enter_context(mock.patch.object(execution, "_assert_current_assignment"))
        self.patches.enter_context(mock.patch.object(acceptance, "assignment_policy", return_value=self.policy))
        self.patches.enter_context(mock.patch.object(acceptance, "snapshot_tree", return_value="c" * 40))
        self.patches.enter_context(mock.patch.object(acceptance, "_checks", side_effect=self.checks))
        # Real workflow setup creates the lifecycle lock before any worker starts.
        with lock(self.run.parent):
            pass
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.addCleanup(self.close_pool)

    @staticmethod
    def state_path(run, execution_id, wave, task):
        return run / "states" / (task + ".json")

    def close_pool(self):
        for event in self.release.values():
            event.set()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def checks(self, criteria, cwd, tree, operation, *, run_dir, assignment, session):
        self.assertEqual(run_dir, self.run)
        task = self.assignments[assignment]["task_id"]
        with self.mutex:
            self.counts[task] += 1
            self.executing += 1
            self.maximum = max(self.maximum, self.executing)
        self.entered[task].set()
        try:
            if not self.release[task].wait(6):
                raise AssertionError("controlled check was not released")
            return [{"criterion": row["id"], "check_sha256": acceptance.digest(row["check"]),
                     "observation": {"outcome": "passed", "local_group_quiescent": True}} for row in criteria]
        finally:
            with self.mutex:
                self.executing -= 1

    def start(self, task):
        return self.pool.submit(acceptance.produce, self.paths[task], self.sessions[task])

    def two_active(self):
        futures = [self.start(task) for task in ("TASK-001", "TASK-002")]
        for task, future in zip(("TASK-001", "TASK-002"), futures):
            if not self.entered[task].wait(3):
                future.result(timeout=0)
                self.fail("controlled check did not start")
        return futures

    def operations(self):
        return [read(path) for path in (self.run / "task-acceptance/operations").glob("*.json")]

    def test_three_distinct_requests_wait_without_reservation_then_execute_once(self):
        first, second = self.two_active()
        third = self.start("TASK-003")
        with self.assertRaises(FutureTimeout):
            third.result(timeout=0.15)
        # A queued invocation must release the lifecycle lock and own no trial.
        with lock(self.run.parent):
            self.assertEqual(len(self.operations()), 2)
            self.assertEqual(len(list((self.run / "task-acceptance/tasks").glob("*.json"))), 2)
        self.release["TASK-001"].set()
        first_result = first.result(timeout=3)
        self.assertEqual(first_result["outcome"], "passed", read(Path(first_result["receipt_path"])))
        self.assertTrue(self.entered["TASK-003"].wait(3))
        self.release["TASK-002"].set()
        self.release["TASK-003"].set()
        self.assertEqual(second.result(timeout=3)["outcome"], "passed")
        self.assertEqual(third.result(timeout=3)["outcome"], "passed")
        self.assertEqual(self.maximum, 2)
        self.assertEqual(self.counts, {"TASK-001": 1, "TASK-002": 1, "TASK-003": 1})
        self.assertEqual(len(self.operations()), 3)
        self.assertTrue(all(row["status"] == "verified" for row in self.operations()))

    def test_queued_request_rechecks_worker_before_reserving(self):
        first, _ = self.two_active()
        third = self.start("TASK-003")
        with self.assertRaises(FutureTimeout):
            third.result(timeout=0.15)
        path = self.state_path(self.run, "FEAT-001", "WAVE-001", "TASK-003")
        with lock(self.run.parent):
            write(path, {**read(path), "worker_session_hash": "d" * 64})
        self.release["TASK-001"].set()
        first.result(timeout=3)
        with self.assertRaisesRegex(WorkflowError, "current running worker"):
            third.result(timeout=3)
        self.assertEqual(self.counts["TASK-003"], 0)
        self.assertEqual(len(self.operations()), 2)

    def test_queued_request_rechecks_canonical_assignment(self):
        first, _ = self.two_active()
        third = self.start("TASK-003")
        with self.assertRaises(FutureTimeout):
            third.result(timeout=0.15)
        with lock(self.run.parent):
            self.assignments[self.paths["TASK-003"]]["basis_sha256"] = "d" * 64
        self.release["TASK-001"].set()
        first.result(timeout=3)
        with self.assertRaises(WorkflowError):
            third.result(timeout=3)
        self.assertEqual(self.counts["TASK-003"], 0)
        self.assertEqual(len(self.operations()), 2)

    def test_same_assignment_active_trial_requires_recovery_without_waiting(self):
        self.start("TASK-001")
        self.assertTrue(self.entered["TASK-001"].wait(3))
        with self.assertRaises(WorkflowError) as raised:
            acceptance.produce(self.paths["TASK-001"], self.sessions["TASK-001"])
        self.assertEqual(raised.exception.code, "RECOVERY_REQUIRED")
        self.assertEqual(self.counts["TASK-001"], 1)
        self.assertEqual(len(self.operations()), 1)

    def test_cancelled_capacity_wait_creates_no_reservation_or_interruption(self):
        self.two_active()
        stopped = KeyboardInterrupt("cancelled queued request")
        with mock.patch.object(acceptance, "time", SimpleNamespace(sleep=mock.Mock(side_effect=stopped))):
            with self.assertRaises(KeyboardInterrupt) as raised:
                acceptance.produce(self.paths["TASK-003"], self.sessions["TASK-003"])
        self.assertIs(raised.exception, stopped)
        self.assertEqual(len(self.operations()), 2)
        self.assertTrue(all(row["status"] == "running" for row in self.operations()))
        self.assertEqual(self.counts["TASK-003"], 0)

    def test_check_body_error_is_not_retried_or_reclassified_as_capacity(self):
        failure = WorkflowError("WORKFLOW_BUSY", "body failure must propagate")
        with mock.patch.object(acceptance, "_checks", side_effect=failure) as checks:
            with self.assertRaises(WorkflowError) as raised:
                acceptance.produce(self.paths["TASK-003"], self.sessions["TASK-003"])
        self.assertIs(raised.exception, failure)
        checks.assert_called_once()
        self.assertEqual(len(self.operations()), 1)
        self.assertEqual(self.operations()[0]["status"], "interrupted")
        self.assertFalse(self.operations()[0]["termination_proven"])


if __name__ == "__main__":
    unittest.main()
