"""Real-process lifecycle contention; worker effect bodies remain test fixtures."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine
import workflow_objectives as objectives
import workflow_state as state
import workflow_transition as cli
import workflow_task_acceptance as acceptance
import test_workflow_contracts as fixtures
import test_workflow_task_acceptance as acceptance_fixtures
from workflow_state import read, write, WorkflowError


class LivenessLockTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.DirectExecutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        self.f = fixture
        self.run = fixture.run_dir
        self.processes = []
        self.addCleanup(self.stop_processes)

    def stop_processes(self):
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
            process.communicate(timeout=5)

    def hold(self, state_path=None):
        process = subprocess.Popen([sys.executable, "-B", "-c", (
            "import sys,json\nfrom pathlib import Path\nfrom workflow_state import lock,read,write\n"
            "run=Path(sys.argv[1])\nwith lock(run.parent):\n"
            " print('held',flush=True)\n changes=json.loads(sys.stdin.readline())\n"
            " if changes: write(Path(sys.argv[2]),{**read(Path(sys.argv[2])),**changes})\n"
        ), str(self.run), str(state_path or self.run / "run.json")], cwd=Path(__file__).parent, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        self.assertEqual(process.stdout.readline().strip(), "held")
        return process

    def release(self, process, changes=None):
        _, errors = process.communicate(json.dumps(changes or {}) + "\n", timeout=5)
        self.assertEqual(process.returncode, 0, errors)

    def test_capacity_cli_refreshes_during_held_lifecycle_lock(self):
        holder = self.hold()
        process = subprocess.Popen([sys.executable, "-B", str(Path(cli.__file__)), "observe-capacity",
            "--run-dir", str(self.run), "--native-slots", "8", "--evidence", "isolated contention fixture"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        try:
            stdout, stderr = process.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            self.fail("capacity observation is blocked behind the held lifecycle lock")
        self.assertEqual(process.returncode, 0, stderr + stdout)
        self.assertEqual(json.loads(stdout)["result"]["native_slots"], 8)
        self.assertIsNone(holder.poll())
        self.assertEqual(capacity.effective_observation(read(self.run / "run.json"),
                                                       read(self.run / "host-capacity.json"), 8), 8)
        self.release(holder)

    def test_observation_rejects_foreign_or_changing_authority_without_overwrite(self):
        before = (self.run / "host-capacity.json").read_bytes()
        with self.assertRaises(WorkflowError):
            capacity.observe(self.run, native_slots=8, evidence="fixture", session="foreign")
        self.assertEqual((self.run / "host-capacity.json").read_bytes(), before)
        run = read(self.run / "run.json")
        changed = {**run, "coordinator_session_sha256": hashlib.sha256(b"foreign").hexdigest()}
        with mock.patch.object(objectives, "observe_coordinator", side_effect=[run, changed]), \
                self.assertRaises(WorkflowError):
            capacity.observe(self.run, native_slots=8, evidence="fixture", session=self.f.session)
        self.assertEqual((self.run / "host-capacity.json").read_bytes(), before)

    def contend(self, name, *, fence=False, recovery_cli=False):
        holder = self.hold()
        contended = threading.Event()
        calls = []
        original_lock = state.lock
        @contextmanager
        def observed_lock(*args, **kwargs):
            try:
                with original_lock(*args, **kwargs):
                    yield
            except WorkflowError as error:
                if error.code == "WORKFLOW_BUSY":
                    contended.set()
                raise
        def body(run, *args, **kwargs):
            calls.append("entered")
            objectives.check_dispatch(run)
            calls.append("effect")
            return "completed"
        body.__name__ = name
        transition = engine._serialized_transition(body)
        argument = self.run
        if recovery_cli:
            transition = cli.execute
            argument = SimpleNamespace(command="task-recover", run_dir=self.run,
                execution="FEAT-001", wave="WAVE-001", task="TASK-001",
                scope_cwd=Path.cwd(), expected_attempt=1, confirmed_stopped=True)
        quick_clock = SimpleNamespace(monotonic=lambda: time.monotonic() * 100, sleep=time.sleep)
        with mock.patch.object(state, "time", quick_clock), mock.patch.object(state, "lock", observed_lock), \
                mock.patch.object(engine, "_recover_task_locked", side_effect=body) as recovery, \
                mock.patch.object(cli, "runtime_session_identity", return_value=self.f.session), \
                mock.patch("workflow_statistics.safe_record"), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(transition, argument)
            try:
                self.assertTrue(contended.wait(5), "did not exercise real acquisition contention")
                with self.assertRaises(FutureTimeout):
                    future.result(timeout=.15)
                self.assertEqual(calls, [])
            finally:
                self.release(holder, {"fence": "steering"} if fence else None)
            if fence:
                with self.assertRaises(engine.ExecutionError) as caught:
                    future.result(timeout=5)
                self.assertEqual(caught.exception.code, "EXECUTION_FENCED")
                self.assertEqual(calls, ["entered"])
            else:
                self.assertEqual(future.result(timeout=5), "completed")
                self.assertEqual(calls, ["entered", "effect"])
            if recovery_cli:
                recovery.assert_called_once()

    def test_start_and_heartbeat_wait_only_for_acquisition(self):
        for name in ("start_task", "heartbeat_task"):
            with self.subTest(name=name):
                self.contend(name)

    def test_authority_is_rechecked_after_acquiring_contended_lock(self):
        self.contend("start_task", fence=True)

    def test_recovery_cli_waits_before_one_claim(self):
        self.contend("recover_task", recovery_cli=True)

    def test_recovery_cli_rechecks_authority_after_acquisition(self):
        self.contend("recover_task", fence=True, recovery_cli=True)

    def test_recovery_owner_body_busy_is_not_retried(self):
        with mock.patch.object(engine, "_recover_task_locked",
                               side_effect=WorkflowError("WORKFLOW_BUSY", "recovery body failure")) as body, \
                self.assertRaisesRegex(engine.ExecutionError, "recovery body failure"):
            engine.recover_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", self.f.session,
                                Path.cwd(), expected_attempt=1, confirmed_stopped=True)
        body.assert_called_once()

    def test_recovery_nonbusy_acquisition_denial_is_immediate(self):
        with mock.patch.object(state, "lock", side_effect=WorkflowError("UNSAFE_STATE", "unsafe lock owner")) as lock, \
                mock.patch.object(engine, "_recover_task_locked") as body, \
                self.assertRaisesRegex(engine.ExecutionError, "unsafe lock owner"):
            engine.recover_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", self.f.session,
                                Path.cwd(), expected_attempt=1, confirmed_stopped=True)
        lock.assert_called_once()
        body.assert_not_called()

    def test_body_busy_error_is_not_retried(self):
        calls = []
        def heartbeat_task(run):
            calls.append("effect")
            raise WorkflowError("WORKFLOW_BUSY", "body failure after effect")
        with self.assertRaisesRegex(engine.ExecutionError, "body failure after effect"):
            engine._serialized_transition(heartbeat_task)(self.run)
        self.assertEqual(calls, ["effect"])

    def test_noncontention_acquisition_error_propagates_before_effects(self):
        calls = []
        def heartbeat_task(run):
            calls.append("effect")
        with mock.patch.object(state, "lock", side_effect=WorkflowError("UNSAFE_STATE", "unsafe lock owner")), \
                self.assertRaisesRegex(engine.ExecutionError, "unsafe lock owner"):
            engine._serialized_transition(heartbeat_task)(self.run)
        self.assertEqual(calls, [])

    def test_cli_delegates_worker_liveness_to_the_serialized_owner(self):
        for command in ("task-start", "task-heartbeat", "task-recover", "task-accept"):
            with self.subTest(command=command), mock.patch.object(cli, "_execute", return_value="owner") as execute, \
                    mock.patch.object(state, "lock", side_effect=AssertionError("coarse CLI lock")):
                args = SimpleNamespace(command=command, run_dir=self.run)
                self.assertEqual(cli.execute(args), "owner")
                execute.assert_called_once_with(args)

    def test_interruption_evidence_waits_for_acquisition_without_reexecuting(self):
        operation = "interrupted-trial"
        path = self.run / "task-acceptance/operations" / (operation + ".json")
        original = {"status": "running", "target": {"fixture": True}}
        write(path, original)
        holder = self.hold()
        contended = threading.Event()
        original_lock = acceptance.lock
        @contextmanager
        def observed_lock(*args, **kwargs):
            try:
                with original_lock(*args, **kwargs):
                    yield
            except WorkflowError as error:
                if error.code == "WORKFLOW_BUSY":
                    contended.set()
                raise
        quick_clock = SimpleNamespace(monotonic=lambda: time.monotonic() * 100, sleep=time.sleep)
        with mock.patch.object(state, "time", quick_clock), \
                mock.patch.object(acceptance, "lock", observed_lock), \
                ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(acceptance._interrupt, self.run, operation, original["target"],
                                 RuntimeError("failed trial"), [])
            try:
                self.assertTrue(contended.wait(5))
                with self.assertRaises(FutureTimeout):
                    future.result(timeout=.15)
                self.assertEqual(read(path), original)
            finally:
                self.release(holder)
            self.assertIsNone(future.result(timeout=5))
        self.assertEqual(read(path), {**original, "status": "interrupted", "termination_proven": True})

    def test_waiting_worker_remains_interruptible_before_effects(self):
        holder = self.hold()
        marker = self.run / "effect-marker"
        process = subprocess.Popen([sys.executable, "-B", "-c", (
            "import sys,time\nfrom pathlib import Path\nfrom contextlib import contextmanager\n"
            "from types import SimpleNamespace\nimport workflow_execution as e\nimport workflow_state as s\n"
            "original=s.lock\ns.time=SimpleNamespace(monotonic=lambda:time.monotonic()*100,sleep=time.sleep)\n"
            "@contextmanager\ndef observed(*args,**kwargs):\n"
            " try:\n  with original(*args,**kwargs): yield\n"
            " except s.WorkflowError as error:\n"
            "  if error.code=='WORKFLOW_BUSY': print('contended',flush=True)\n  raise\n"
            "s.lock=observed\n"
            "def heartbeat_task(run): (run/'effect-marker').touch()\n"
            "e._serialized_transition(heartbeat_task)(Path(sys.argv[1]))\n"
        ), str(self.run)], cwd=Path(__file__).parent, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.processes.append(process)
        self.assertEqual(process.stdout.readline().strip(), "contended")
        process.send_signal(signal.SIGINT)
        _, errors = process.communicate(timeout=5)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("KeyboardInterrupt", errors)
        self.assertFalse(marker.exists())
        self.assertIsNone(holder.poll())
        self.release(holder)


class AcceptanceLockTests(unittest.TestCase):
    hold = LivenessLockTests.hold
    release = LivenessLockTests.release
    stop_processes = LivenessLockTests.stop_processes

    def setUp(self):
        factory = acceptance_fixtures.TaskAcceptanceTests()
        self.addCleanup(factory.doCleanups)
        self.f, _ = factory.fixture()
        self.assignment, self.assignment_path, self.session = factory.start(self.f)
        self.run = self.f.run_dir
        self.processes = []
        self.addCleanup(self.stop_processes)

    def test_acceptance_admission_waits_then_rechecks_current_worker(self):
        for revoke in (False, True):
            with self.subTest(revoke=revoke):
                state_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", self.assignment["task_id"])
                holder = self.hold(state_path)
                contended = threading.Event()
                original_lock = acceptance.lock
                @contextmanager
                def observed_lock(*args, **kwargs):
                    try:
                        with original_lock(*args, **kwargs):
                            yield
                    except WorkflowError as error:
                        if error.code == "WORKFLOW_BUSY":
                            contended.set()
                        raise
                quick_clock = SimpleNamespace(monotonic=lambda: time.monotonic() * 100, sleep=time.sleep)
                with mock.patch.object(state, "time", quick_clock), \
                        mock.patch.object(acceptance, "lock", observed_lock), \
                        mock.patch.object(acceptance, "_checks", wraps=acceptance._checks) as checks, \
                        ThreadPoolExecutor(max_workers=1) as pool:
                    future = pool.submit(acceptance.produce, self.assignment_path, self.session)
                    try:
                        self.assertTrue(contended.wait(5), "did not exercise admission contention")
                        with self.assertRaises(FutureTimeout):
                            future.result(timeout=.15)
                        checks.assert_not_called()
                    finally:
                        self.release(holder, {"worker_session_hash": "0" * 64} if revoke else None)
                    if revoke:
                        with self.assertRaisesRegex(WorkflowError, "current running worker"):
                            future.result(timeout=10)
                        checks.assert_not_called()
                    else:
                        self.assertEqual(future.result(timeout=10)["outcome"], "passed")
                        checks.assert_called_once()
                operations = list((self.run / "task-acceptance/operations").glob("*.json"))
                self.assertEqual(len(operations), 1)

    def test_acceptance_admission_body_and_nonbusy_errors_do_not_retry(self):
        for error in (WorkflowError("WORKFLOW_BUSY", "admission body rejected"),
                      WorkflowError("UNSAFE_STATE", "unsafe lock owner"), KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__ + str(error)):
                target = "_load_coordinator" if getattr(error, "code", None) == "WORKFLOW_BUSY" else None
                patch = (mock.patch.object(engine, target, side_effect=error) if target
                         else mock.patch.object(acceptance, "lock", side_effect=error))
                with patch as attempted, mock.patch.object(acceptance, "_checks") as checks, \
                        self.assertRaises(type(error)) as caught:
                    acceptance.produce(self.assignment_path, self.session)
                self.assertIs(caught.exception, error)
                attempted.assert_called_once()
                checks.assert_not_called()
                self.assertFalse(list((self.run / "task-acceptance/operations").glob("*.json")))


if __name__ == "__main__":
    unittest.main()
