"""Real CLI processes exercise composition locks; neighboring guards are fixtures.

These are deterministic lock regressions, not native-worker overlap or speed
qualification. The evaluator barrier establishes ordering without timing a
simulated workload.
"""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import test_workflow_factory_composition as fixture_module
import workflow_composition as composition
import workflow_state
import workflow_validation
from workflow_state import read, write, WorkflowError


def _fixture_cli():
    """Invoke the real CLI with the composition suite's neighboring seams."""
    import workflow_execution as engine
    import workflow_transition as transition

    config = read(Path(sys.argv.pop(1)))
    run_dir = Path(transition.parser().parse_args().run_dir)
    with ExitStack() as stack:
        for patch in (
            fixture_module.composition_process_fixture(run_dir),
            mock.patch.object(transition, "runtime_session_identity", return_value="fixture-owner"),
            mock.patch("workflow_objectives.authorize_coordinator", return_value=(
                {"coordinator_session_sha256": "f" * 64}, {})),
            mock.patch("workflow_objectives.observe_coordinator", return_value={
                "coordinator_session_sha256": "f" * 64}),
            mock.patch("workflow_objectives.check_dispatch"),
            mock.patch.object(composition, "admission"),
            mock.patch("workflow_continuation.feature_ids", side_effect=lambda r, e: [e.replace("SLICE", "FEAT")]),
            mock.patch.object(composition, "candidate_admission", side_effect=lambda _r, ex: {
                **config["binding"], "execution_id": ex}),
            mock.patch.object(composition, "binding", side_effect=lambda _r, ex: {
                **config["binding"], "execution_id": ex}),
            mock.patch.object(composition, "execution_quiescent"),
            mock.patch.object(engine, "_load_coordinator", side_effect=lambda r, ex: read(
                r / "execution" / ex / "coordinator.json")),
            mock.patch.object(engine, "_require_resolved_failures"),
            mock.patch.object(engine, "_verify_execution_objective_impact"),
            mock.patch.object(composition, "_checks", side_effect=lambda _r, exs, **_: [
                config["checks"][e] for e in exs]),
            mock.patch.object(composition, "_historical_checks", side_effect=lambda _r, intent: [
                config["checks"][e] for e in [*sorted(intent["incorporated"]), intent["execution_id"]]]),
            mock.patch("workflow_delivery.verify_completion", side_effect=lambda _r, value: value),
        ):
            stack.enter_context(patch)
        raise SystemExit(transition.main())


class TransitionConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture_module.CompositionTests()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.root, self.run = self.fixture.root, self.fixture.run
        self.config = self.root / "cli-fixture.json"
        self.entered, self.release = self.root / "entered", self.root / "release"

    def launch(self, *arguments):
        process = subprocess.Popen(
            [sys.executable, "-B", "-c",
             "from test_workflow_transition_concurrency import _fixture_cli; _fixture_cli()",
             str(self.config), *arguments],
            cwd=Path(__file__).parent, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        return process

    def result(self, process, *, timeout=10):
        stdout, stderr = process.communicate(timeout=timeout)
        self.assertFalse(stderr, stderr)
        return process.returncode, json.loads(stdout)

    def test_composition_cli_allows_peer_coordination_but_preserves_single_writer(self):
        check = self.fixture.checks["SLICE-001"]["check"]
        check["argv"] = [sys.executable, "-B", "-c", (
            "from pathlib import Path\nimport time\n"
            "assert Path('a.txt').read_text() == 'a'\n"
            f"Path({str(self.entered)!r}).touch()\n"
            "deadline = time.monotonic() + 30\n"
            f"while not Path({str(self.release)!r}).exists():\n"
            "    assert time.monotonic() < deadline, 'evaluator barrier timed out'\n"
            "    time.sleep(.01)\n"
        )]
        write(self.config, {"binding": self.fixture.binding, "checks": self.fixture.checks})
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.fixture.base, session="owner")
        pointer = self.run / "factory/aggregate-operation.json"
        original_pointer = pointer.read_bytes()
        root, _ = composition._selected(self.run)
        evaluator = self.launch("composition-validate", "--run-dir", str(self.run), "--execution", "SLICE-001")
        processes = [evaluator]
        evaluator_output = None
        try:
            deadline = time.monotonic() + 10
            while not self.entered.exists() and evaluator.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            if not self.entered.exists():
                self.fail(f"CLI evaluator did not enter its check: {evaluator.communicate(timeout=5)!r}")

            # A real coordination transition must publish while the evaluator
            # is still active, rather than succeeding only after its release.
            peer = self.launch("observe-capacity", "--run-dir", str(self.run), "--native-slots", "4",
                               "--evidence", "synthetic CLI concurrency fixture")
            processes.append(peer)
            try:
                code, result = self.result(peer, timeout=3)
            except subprocess.TimeoutExpired:
                self.fail("composition CLI retained the run lock across evaluator execution")
            self.assertEqual(code, 0, result)
            self.assertEqual(read(self.run / "host-capacity.json")["native_slots"], 4)
            self.assertIsNone(evaluator.poll())
            self.assertFalse(self.release.exists())
            self.assertEqual(read(root / "operation.json")["status"], "validating")

            # Releasing the generic lock must not release the logical aggregate
            # writer reservation or allow another candidate to replace it.
            competing = self.launch("composition-prepare", "--run-dir", str(self.run),
                                    "--execution", "SLICE-002", "--expected-outer-head", self.fixture.base)
            processes.append(competing)
            code, result = self.result(competing, timeout=3)
            self.assertEqual(code, 1, result)
            self.assertEqual(result["code"], "COMPOSITION_BLOCKED")
            self.assertIn("another", result["message"])
            self.assertEqual(pointer.read_bytes(), original_pointer)
            self.assertEqual(read(root / "operation.json")["status"], "validating")
        finally:
            self.release.touch()
            for process in processes:
                try:
                    output = process.communicate(timeout=20)
                    if process is evaluator:
                        evaluator_output = output
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.communicate(timeout=5)
        self.assertEqual(evaluator.returncode, 0, evaluator_output)
        self.assertEqual(read(root / "operation.json")["status"], "verified")
        self.assertTrue((root / "produced.json").is_file())

    def finalization_contention(self, *, original_error=None):
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.fixture.base, session="owner")
        root, _ = composition._selected(self.run)
        contended = threading.Event()
        original_check, original_lock = workflow_validation._run_check, composition.lock
        peer = None

        def checked(*args, **options):
            nonlocal peer
            result = original_check(*args, **options)
            # A separate process owns the actual run lock across evaluator exit.
            peer = subprocess.Popen(
                [sys.executable, "-B", "-c", (
                    "import sys\nfrom pathlib import Path\nfrom workflow_state import lock\n"
                    "with lock(Path(sys.argv[1])):\n"
                    "    print('held', flush=True)\n    sys.stdin.read(1)\n"
                ), str(self.run.parent)], cwd=Path(__file__).parent,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            if peer.stdout.readline().strip() != "held":
                raise RuntimeError("peer did not acquire the real run lock")
            if original_error is not None:
                original_error.observation = {"local_group_quiescent": result["local_group_quiescent"]}
                raise original_error
            return result

        @contextmanager
        def observed_lock(*args, **kwargs):
            with ExitStack() as acquired:
                try:
                    acquired.enter_context(original_lock(*args, **kwargs))
                except WorkflowError as error:
                    if error.code == "WORKFLOW_BUSY":
                        contended.set()
                    raise
                yield

        # Only shorten lock acquisition's ten-second fixture deadline to .1s;
        # the production flock, safe paths, and actual external holder remain.
        quick_clock = SimpleNamespace(monotonic=lambda: time.monotonic() * 100, sleep=time.sleep)
        with mock.patch.object(workflow_state, "time", quick_clock), \
                mock.patch.object(composition, "lock", side_effect=observed_lock), \
                mock.patch.object(workflow_validation, "_run_check", side_effect=checked), \
                ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(composition.validate, self.run, "SLICE-001", session="owner")
            try:
                self.assertTrue(contended.wait(5), "finalizer did not encounter the held lock")
                with self.assertRaises(FutureTimeout, msg="finalizer abandoned observations on transient contention"):
                    future.result(timeout=.3)
                self.assertEqual(read(root / "operation.json")["status"], "validating")
                self.assertFalse((root / "produced.json").exists())
            finally:
                if peer is not None:
                    _, stderr = peer.communicate("x", timeout=5)
                    self.assertEqual(peer.returncode, 0, stderr)
            if original_error is None:
                future.result(timeout=5)
            else:
                with self.assertRaises(WorkflowError) as raised:
                    future.result(timeout=5)
                self.assertIs(raised.exception, original_error)
        return root

    def test_finalization_waits_for_real_peer_lock_and_retains_completed_outcomes(self):
        root = self.finalization_contention()
        self.assertEqual(read(root / "operation.json")["status"], "verified")
        self.assertEqual(read(root / "attempt.json")["outcomes"][0]["result"]["outcome"], "passed")

    def test_error_publication_waits_for_real_peer_lock_and_preserves_original_error(self):
        original = WorkflowError("OWNERSHIP_INVALID", "original evaluator authority failure")
        root = self.finalization_contention(original_error=original)
        failed = read(root / "failure.json")
        self.assertEqual(failed["failure_code"], "OWNERSHIP_INVALID")
        self.assertTrue(failed["termination_proven"])
        self.assertEqual(failed["outcomes"], [])
        self.assertFalse((root / "produced.json").exists())

    def test_finalization_body_busy_error_is_not_retried(self):
        composition.prepare(self.run, "SLICE-001", expected_outer_head=self.fixture.base, session="owner")
        root, _ = composition._selected(self.run)
        original = WorkflowError("WORKFLOW_BUSY", "original protected-body failure")
        with mock.patch.object(composition, "_checks", side_effect=original) as checks:
            with self.assertRaises(WorkflowError) as raised:
                composition.validate(self.run, "SLICE-001", session="owner")
            self.assertIs(raised.exception, original)
            checks.assert_called_once()
        failed = read(root / "failure.json")
        self.assertEqual(failed["failure_code"], "WORKFLOW_BUSY")
        self.assertEqual(failed["outcomes"][0]["result"]["outcome"], "passed")
        self.assertFalse((root / "produced.json").exists())


if __name__ == "__main__":
    unittest.main()
