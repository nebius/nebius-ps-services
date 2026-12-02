#!/usr/bin/env python3
"""Real-Git handoff controls; native fresh-context creation is a separate trial."""
from pathlib import Path
from contextlib import redirect_stdout
import io
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import workflow_handoff as handoff
import workflow_objectives as objectives
from workflow_state import WorkflowError, read, write


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.home = self.root / "agent"
        self.home.mkdir(mode=0o700)
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home),
                                               "CODEX_THREAD_ID": "session-a", "SKILLS_AGENT": "codex"})
        self.env.start()
        for args in (("init", "-b", "main"), ("config", "user.email", "fixture@example.com"),
                     ("config", "user.name", "Fixture")):
            self.git(*args)
        (self.repo / "README.md").write_text("fixture\n")
        self.git("add", "-A")
        self.git("commit", "-m", "fixture")
        self.git("remote", "add", "origin", str(self.root / "origin.git"))
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.git("checkout", "-b", "feature/renewal")
        objective = {"outcome": "Implement the selected feature", "scope": ["application"],
                     "constraints": ["No remote writes"], "acceptance_criteria": ["Required checks pass"],
                     "clarifications": [], "provenance": {"kind": "direct_request", "source_sha256": "a" * 64}}
        with redirect_stdout(io.StringIO()):
            accepted = objectives.accept(self.repo, self.home, "agentic-sdlc", "session-a", objective)
        self.run = Path(accepted["run_dir"])
        self.project = Path(accepted["project_root"])
        self.current = {"state_version": 2, "project_id": accepted["project_id"],
                        "run_id": self.run.name, "checkpoint_id": "checkpoint-0001",
                        "current_phase": "sdlc-start", "next_recommended_skill": "sdlc-create-requirements",
                        "status": "running", "needs_human": False, "blocked_reason": None,
                        "repair": None, "iteration": 17, "iteration_count": 17,
                        "retry_counts": {"implementation": 2}, "current_execution": None}
        self.checkpoint(self.current)
        self.candidate = {"authorization_sha256": "b" * 64, "reason": "explicit-user-request",
                          "context": "Continue the same objective. Preserve every prior failure and remaining budget."}

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.DEVNULL, text=True).strip()

    def checkpoint(self, current):
        write(self.run / "checkpoints/checkpoint-0001.json", current)
        write(self.run / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0001",
                                                   "path": "checkpoints/checkpoint-0001.json"})
        write(self.run / "current-state.json", current)

    def prepare(self):
        return handoff.prepare(self.run, "session-a", self.candidate)

    def launch(self):
        self.prepare()
        self.assertEqual(handoff.arm(self.run, "session-a", "codex-create-thread")["status"], "LAUNCH_ONCE")
        handoff.bind(self.run, "session-a", "session-b")

    def resume(self, session="session-b"):
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": session}):
            return objectives.continue_run(self.repo, self.home, "agentic-sdlc", session)

    def test_release_fences_before_launch_and_replays_without_new_request(self):
        first = self.prepare()
        self.assertEqual(self.prepare(), first)
        with self.assertRaises(WorkflowError):
            objectives.authorize_coordinator(self.run, "session-a")
        with self.assertRaises(WorkflowError):
            objectives.check_dispatch(self.run)
        with self.assertRaises(WorkflowError):
            self.resume("session-a")
        self.assertEqual(len(list((self.run / "session-handoffs").iterdir())), 1)

    def test_public_hq_intake_preserves_pending_cooperative_handoff(self):
        candidate = self.root / "candidate.json"
        write(candidate, self.candidate)
        cli = Path(__file__).with_name("workflow_intake.py")
        for action in (
            ["handoff-prepare", "--run-dir", str(self.run), "--candidate", str(candidate)],
            ["handoff-arm", "--run-dir", str(self.run), "--adapter", "codex-create-thread"],
            ["handoff-bind", "--run-dir", str(self.run), "--target-session", "session-b"],
            ["continue", "--project-root", str(self.repo)],
        ):
            env = {**os.environ, "CODEX_THREAD_ID": "session-b" if action[0] == "continue" else "session-a"}
            result = subprocess.run([sys.executable, "-B", str(cli), "--owner", "agentic-sdlc", *action],
                                    env=env, text=True, capture_output=True)
            if action[0] == 'continue':
                self.assertNotEqual(result.returncode, 0)
            else:
                self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.resume()["status"], "CONTINUE")
        self.assertEqual(handoff.status(self.run)["status"], "CLAIMED")

    def test_successor_preserves_checkpoint_objective_lease_and_counters(self):
        frozen = {path: (self.run / path).read_bytes() for path in
                  ("current-state.json", "checkpoints/latest.json", "objective.json", "execution/interop.json")}
        original = self.git("rev-parse", "HEAD")
        self.launch()
        self.assertEqual(self.resume()["status"], "CONTINUE")
        for path, content in frozen.items():
            self.assertEqual((self.run / path).read_bytes(), content, path)
        self.assertEqual(self.git("rev-parse", "HEAD"), original)
        self.assertEqual(handoff.status(self.run)["status"], "CLAIMED")
        with self.assertRaisesRegex(WorkflowError, "transferred"):
            self.resume("session-a")
        objectives.authorize_coordinator(self.run, "session-b")

    def test_launch_intent_is_one_shot_and_ambiguous_launch_stays_pending(self):
        self.prepare()
        first = handoff.arm(self.run, "session-a", "codex-create-thread")
        second = handoff.arm(self.run, "session-a", "codex-create-thread")
        self.assertEqual(first["status"], "LAUNCH_ONCE")
        self.assertEqual(second["status"], "LAUNCH_UNCERTAIN")
        with self.assertRaisesRegex(WorkflowError, "wait for"):
            self.resume()
        self.assertIsNone(read(self.run / "run.json")["coordinator_session_sha256"])

    def test_only_exact_distinct_successor_can_claim(self):
        self.launch()
        with self.assertRaises(WorkflowError):
            handoff.bind(self.run, "session-a", "session-c")
        with self.assertRaises(WorkflowError):
            self.resume("session-c")
        self.resume()
        self.assertEqual(self.resume()["status"], "CONTINUE")
        with self.assertRaisesRegex(WorkflowError, "bound successor"):
            self.resume("session-c")

    def test_same_session_or_history_copy_adapter_is_rejected(self):
        self.prepare()
        for adapter in ("codex-resume", "codex-fork", "claude-new-session"):
            with self.assertRaises(WorkflowError):
                handoff.arm(self.run, "session-a", adapter)
        handoff.arm(self.run, "session-a", "codex-create-thread")
        with self.assertRaises(WorkflowError):
            handoff.bind(self.run, "session-a", "session-a")

    def test_stale_checkpoint_and_dirty_source_do_not_transfer(self):
        self.launch()
        self.checkpoint({**self.current, "iteration": 18})
        with self.assertRaisesRegex(WorkflowError, "changed"):
            self.resume()
        self.checkpoint(self.current)
        (self.project / "README.md").write_text("changed\n")
        with self.assertRaisesRegex(WorkflowError, "clean"):
            self.resume()

    def test_altered_request_is_rejected_without_releasing_new_owner(self):
        result = self.prepare()
        path = Path(result["handoff"])
        value = read(path)
        value["context"] = "Altered context"
        write(path, value)
        with self.assertRaisesRegex(WorkflowError, "changed"):
            handoff.arm(self.run, "session-a", "codex-create-thread")

    def test_active_or_blocked_work_is_not_a_context_refresh(self):
        for update in ({"status": "paused"}, {"needs_human": True}, {"blocked_reason": "pending"},
                       {"repair": {"control": "repairs/control.json"}}):
            with self.subTest(update=update):
                self.checkpoint({**self.current, **update})
                with self.assertRaises(WorkflowError):
                    self.prepare()
        self.checkpoint(self.current)
        write(self.run / "execution/SLICE-001/coordinator.json", {"status": "integrated"})
        with self.assertRaisesRegex(WorkflowError, "between completed"):
            self.prepare()

    def test_worker_and_evaluator_quiescence_is_required(self):
        worker = self.run / "execution/SLICE-001/waves/WAVE-001.json"
        write(worker, {"active_task_ids": ["TASK-001"]})
        with self.assertRaisesRegex(WorkflowError, "outstanding workers"):
            self.prepare()
        write(worker, {"active_task_ids": []})
        write(self.run / "delivery-admission/operations/op.json", {"status": "running"})
        with self.assertRaisesRegex(WorkflowError, "not quiescent"):
            self.prepare()

    def test_runtime_leases_block_release(self):
        write(self.home / "workflow-resources/resource.json", {"run_dir": str(self.run), "status": "active"})
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_resolved_repair_history_survives_and_unfinished_repair_blocks(self):
        fixture_path = Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts/test_repair_control.py"
        spec = importlib.util.spec_from_file_location("handoff_repair_fixture", fixture_path)
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        case = fixture.RepairControlTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        self.addCleanup(case.doCleanups)
        case.run_dir = self.run
        event, _, payload, integration = case.environment_recovery_fixture()
        owner = fixture.repair_control
        recovered = owner.record_environment_recovery(self.run, payload)["control"]
        coordinator = self.run / "execution/FEAT-001/coordinator.json"
        coordinator.chmod(0o600)
        # Another completed recovery reuses the gate path at a later commit.
        # Old immutable receipts remain historical, not current gate bindings.
        subprocess.run(["git", "-C", str(integration), "commit", "--allow-empty", "-m", "next"],
                       check=True, capture_output=True)
        head = subprocess.check_output(["git", "-C", str(integration), "rev-parse", "HEAD"], text=True).strip()
        event = case.record_event(fixture.failure_payload(proposed="ENVIRONMENT_DEFECT", commit=head))
        classification = case.classify(event)
        write(coordinator, {**read(coordinator), "integration_head": head})
        payload = fixture.revalidation_payload(self.run, "evaluation", 0, commit=head)
        payload.update(schema="agentic-sdlc/environment-recovery-v2", event_id=event["event_id"],
                       classification_id=classification["classification_id"])
        recovered = owner.record_environment_recovery(self.run, payload)["control"]
        self.assertEqual(len(list((self.run / "repairs/FEAT-001/environment-recoveries").glob("*.json"))), 2)
        write(coordinator, {**read(coordinator), "status": "done"})
        shutil.rmtree(integration)  # Only the disposable test fixture checkout.
        pointer = {"schema": "agentic-sdlc/repair-state-pointer-v1",
                   "control": "repairs/FEAT-001/repair-control.json",
                   "failure_event": f"repairs/FEAT-001/events/{event['event_id']}.json"}
        self.checkpoint({**self.current, "current_execution": "FEAT-001", "repair": pointer})
        control_path = self.run / pointer["control"]
        for update in ({"status": "revalidation_required"}, {"suspended_repairs": ["c" * 64]}):
            write(control_path, {**recovered, **update})
            with self.assertRaises(WorkflowError):
                self.prepare()
        write(control_path, recovered)
        frozen = control_path.read_bytes()
        self.launch()
        self.resume()
        self.assertEqual(control_path.read_bytes(), frozen)
        self.assertEqual(read(self.run / "current-state.json")["repair"], pointer)

    def test_foreign_host_and_predecessor_cannot_bind(self):
        self.prepare()
        with self.assertRaises(WorkflowError):
            handoff.arm(self.run, "session-c", "codex-create-thread")
        with mock.patch.dict(os.environ, {"SKILLS_AGENT": "claude", "CODEX_THREAD_ID": ""}):
            with self.assertRaises(WorkflowError):
                handoff.status(self.run)

    def test_crash_after_completion_receipt_reuses_exact_evidence(self):
        self.launch()
        original_write = handoff.write

        def fail_run(path, value, **kwargs):
            if path == self.run / "run.json":
                raise OSError("simulated interruption")
            return original_write(path, value, **kwargs)

        with mock.patch.object(handoff, "write", side_effect=fail_run):
            with self.assertRaises(OSError):
                self.resume()
        before = next((self.run / "session-handoffs").glob("*/completion.json")).read_bytes()
        self.resume()
        self.assertEqual(next((self.run / "session-handoffs").glob("*/completion.json")).read_bytes(), before)
        self.assertEqual(len(read(self.run / "run.json")["coordinator_history"]), 1)

    def test_interrupted_atomic_receipts_recover_without_duplicate_launch(self):
        self.prepare()
        real_link = os.link

        def interrupted_link(source, destination, **kwargs):
            real_link(source, destination, **kwargs)
            raise OSError("simulated crash after atomic publication")

        with mock.patch.object(handoff.os, "link", side_effect=interrupted_link):
            with self.assertRaises(OSError):
                handoff.arm(self.run, "session-a", "codex-create-thread")
        self.assertEqual(handoff.arm(self.run, "session-a", "codex-create-thread")["status"], "LAUNCH_UNCERTAIN")
        with mock.patch.object(handoff.os, "link", side_effect=interrupted_link):
            with self.assertRaises(OSError):
                handoff.bind(self.run, "session-a", "session-b")
        self.assertEqual(handoff.bind(self.run, "session-a", "session-b")["status"], "BOUND")
        with mock.patch.object(handoff.os, "link", side_effect=interrupted_link):
            with self.assertRaises(OSError):
                self.resume()
        self.assertEqual(self.resume()["status"], "CONTINUE")
        self.assertFalse(list((self.run / "session-handoffs").rglob("*.pending")))

    def test_unsafe_checkpoint_path_and_mismatched_projection_reject(self):
        write(self.run / "checkpoints/latest.json", {"path": "../outside.json"})
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.checkpoint(self.current)
        write(self.run / "current-state.json", {**self.current, "iteration": 18})
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_cancelled_or_steering_fenced_runs_are_not_restarted(self):
        for fence in ("steering", "cancelled"):
            with self.subTest(fence=fence):
                run = read(self.run / "run.json")
                run["fence"] = fence
                write(self.run / "run.json", run)
                with self.assertRaises(WorkflowError):
                    self.prepare()


if __name__ == "__main__":
    unittest.main()
