"""Real Git/owners and subprocess locks; native identities are synthetic fixtures."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_reconcile as reconcile
from workflow_state import WorkflowError, read, write


class CompletionProtocolTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_task_claims import TaskClaimTests
        from workflow_validation import produce
        builder = TaskClaimTests()
        self.addCleanup(builder.doCleanups)
        fixture = builder.fixture()
        assigned = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        while assigned:
            for assignment in assigned:
                fixture.result_start(assignment)
                fixture.finish(assignment)
            assigned = engine.refill_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        wave = read(engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001"))
        self.assertEqual(set(wave["admitted_task_ids"]), set(wave["task_ids"]))
        builder.second(fixture, "independent.txt")
        peer, = engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        engine.integrate_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        receipt = produce(fixture.run_dir, "FEAT-001", "WAVE-001", session=fixture.session)
        self.assertEqual(receipt["outcome"], "passed")
        return fixture, peer, receipt["receipt_path"]

    def held_project(self, run):
        process = subprocess.Popen([sys.executable, "-B", "-c",
            "import sys\nfrom pathlib import Path\nfrom workflow_state import lock\n"
            "with lock(Path(sys.argv[1])):\n print('held',flush=True)\n sys.stdin.readline()\n",
            str(run.parent)], cwd=Path(__file__).parent, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.communicate("release\n", timeout=5) if process.poll() is None else None)
        self.assertEqual(process.stdout.readline().strip(), "held")
        return process

    def test_final_contention_authority_drift_and_peer_progress_replay(self):
        fixture, peer, receipt = self.fixture()
        run = fixture.run_dir
        original = reconcile._WorkerInventoryProof
        verified = []
        def proof_then(action):
            def build(*args):
                proof = original(*args)
                verified.append("full-proof")
                action()
                return proof
            return build
        def complete():
            return engine.complete_wave(run, "FEAT-001", "WAVE-001", receipt, session=fixture.session)
        holder = []
        with mock.patch.object(reconcile, "_WorkerInventoryProof",
                side_effect=proof_then(lambda: holder.append(self.held_project(run)))), \
                self.assertRaises(engine.ExecutionError) as busy:
            complete()
        self.assertEqual(busy.exception.code, "WORKFLOW_BUSY")
        holder.pop().communicate("release\n", timeout=5)
        coordinator_path = engine.coordinator_path(run, "FEAT-001")
        cut = coordinator_path.read_bytes()
        self.assertEqual(read(coordinator_path)["active_wave"], "WAVE-001")
        self.assertEqual(read(engine.wave_path(run, "FEAT-001", "WAVE-001"))["status"], "done")
        # The original caller, full basis and selected membership are checked
        # after the real full proof. Each refusal retains the same replay cut.
        run_path = run / "run.json"
        basis_path = run / "objective-impact/execution/FEAT-001.json"
        for path, changed in ((run_path, {**read(run_path), "coordinator_session_sha256": "0" * 64}),
                              (basis_path, {**read(basis_path), "sha256": "0" * 64}),
                              (run_path, {**read(run_path), "fence": "steering", "status": "replan_required"})):
            before = path.read_bytes()
            try:
                with mock.patch.object(reconcile, "_WorkerInventoryProof", side_effect=proof_then(lambda: write(path, changed))), \
                        self.assertRaises((engine.ExecutionError, WorkflowError)):
                    complete()
            finally:
                path.write_bytes(before)
            self.assertEqual(coordinator_path.read_bytes(), cut)
        reached, release = threading.Event(), threading.Event()
        def barrier():
            reached.set()
            if not release.wait(45):
                raise AssertionError("fixture proof barrier timed out")
        with mock.patch.object(reconcile, "_WorkerInventoryProof", side_effect=proof_then(barrier)), \
                ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(complete)
            try:
                self.assertTrue(reached.wait(45))
                with self.assertRaises(engine.ExecutionError) as selected_busy:
                    with engine._execution_transition_lock(run, "FEAT-001"):
                        self.fail("selected execution exclusion was lost")
                self.assertEqual(selected_busy.exception.code, "WORKFLOW_BUSY")
                from workflow_objectives import session_hash
                native = "synthetic-concurrent-peer"
                engine.arm_task(run, "FEAT-002", "WAVE-001", "TASK-001", peer["assignment_digest"],
                                next_session_sha256=session_hash(native))
                started = engine.start_task(run, "FEAT-002", "WAVE-001", "TASK-001", peer["assignment_digest"],
                                            native, Path(peer["scope_cwd"]))
                self.assertEqual(started["assignment_digest"], peer["assignment_digest"])
                task_path = engine.task_path(run, "FEAT-002", "WAVE-001", "TASK-001")
                self.assertEqual(read(task_path)["status"], "running")
                sequence = read(task_path)["heartbeat_sequence"]
                command = [sys.executable, "-B", str(Path(__file__).with_name("workflow_transition.py")),
                    "task-heartbeat", "--run-dir", str(run), "--execution", "FEAT-002", "--wave", "WAVE-001",
                    "--task", "TASK-001", "--assignment-digest", peer["assignment_digest"], "--phase", "implementing"]
                result = subprocess.run(command, cwd=peer["scope_cwd"],
                    env={**os.environ, "CODEX_THREAD_ID": native, "CODEX_HOME": str(fixture.home), "SKILLS_AGENT": "codex"},
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertEqual(json.loads(result.stdout)["result"]["heartbeat_sequence"], sequence + 1)
                self.assertEqual(read(task_path)["heartbeat_sequence"], sequence + 1)
                self.assertFalse(future.done(), "peer progress must occur during retained proof exclusion")
            finally:
                release.set()
            completed = future.result(timeout=45)
        self.assertEqual(completed["status"], "done")
        self.assertIsNone(read(coordinator_path)["active_wave"])
        self.assertEqual(len(verified), 5)
        saved = coordinator_path.read_bytes()
        with mock.patch.object(reconcile, "_WorkerInventoryProof", side_effect=AssertionError("historical no-op rescanned")):
            self.assertEqual(complete(), completed)
        self.assertEqual(coordinator_path.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
