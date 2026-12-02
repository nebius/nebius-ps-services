"""HQ intake and successor claim using real Git and separate CLI processes."""
from pathlib import Path
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_workflow_handoff as handoff_tests
import workflow_hq as hq
import workflow_objectives as objectives
from workflow_state import WorkflowError, digest, read, write


class HQTests(unittest.TestCase):
    setUp = handoff_tests.HandoffTests.setUp
    tearDown = handoff_tests.HandoffTests.tearDown
    git = handoff_tests.HandoffTests.git
    checkpoint = handoff_tests.HandoffTests.checkpoint

    def entry(self, session="hq-a"):
        return hq.continue_project(self.repo, self.home, session)

    def observe(self, status="incapable"):
        return hq.observe(self.run, "hq-a", 1, {
            "schema": hq.OBSERVATION, "session_sha256": objectives.session_hash("session-a"),
            "native_session": "session-a",
            "status": status, "source": "codex-native", "evidence_sha256": "b" * 64})

    def claimed(self):
        self.entry()
        self.observe()
        reserved = hq.arm(self.run, "hq-a", 1)
        nonce = reserved["launch"]["nonce"]
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-b")
        hq.claim(self.run, self.home, "coordinator-b", nonce)
        return nonce

    def test_hq_rebinding_does_not_touch_coordinator_pause_or_pending_author(self):
        write(self.run / "author-operations/pending.json", {"retained": "unknown"})
        paths = [self.run / "run.json", self.run / "current-state.json",
                 self.run / "objective.json", self.run / "author-operations/pending.json",
                 self.run.parent / "active.lock"]
        before = [p.read_bytes() for p in paths]
        first = self.entry()
        second = self.entry("hq-b")
        self.assertEqual(first["coordinator_generation"], second["coordinator_generation"])
        self.assertEqual(second["hq_generation"], 2)
        self.assertEqual(before, [p.read_bytes() for p in paths])
        objectives.authorize_coordinator(self.run, "session-a")
        with self.assertRaises(WorkflowError):
            objectives.authorize_coordinator(self.run, "hq-b")
        with self.assertRaises(WorkflowError):
            hq.arm(self.run, "hq-a", 1)

    def test_healthy_or_unknown_coordinator_is_not_replaced(self):
        self.entry()
        for state in ("healthy", "unknown"):
            self.observe(state)
            with self.assertRaises(WorkflowError):
                hq.arm(self.run, "hq-a", 1)
        self.assertEqual(read(self.run / "run.json")["coordinator_session_sha256"],
                         objectives.session_hash("session-a"))

    def bound_retirement(self):
        self.entry()
        self.observe()
        nonce = hq.arm(self.run, "hq-a", 1)["launch"]["nonce"]
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-b")
        return {"nonce": nonce, "observation": {
            "schema": hq.OBSERVATION, "session_sha256": objectives.session_hash("coordinator-b"),
            "native_session": "coordinator-b", "status": "crashed", "source": "codex-native",
            "evidence_sha256": "f" * 64}}

    def test_failed_unclaimed_launch_can_be_retired_without_transferring_ownership(self):
        candidate = self.bound_retirement()
        before = (self.run / "run.json").read_bytes()
        hq.retire_launch(self.run, "hq-a", 1, candidate)
        hq.retire_launch(self.run, "hq-a", 1, candidate)
        self.assertEqual((self.run / "run.json").read_bytes(), before)
        self.assertEqual(hq.current(self.run)["mode"], "draining")
        self.assertEqual(hq.current(self.run)["coordinator_history"], [])
        with self.assertRaises(WorkflowError):
            hq.claim(self.run, self.home, "coordinator-b", candidate["nonce"])
        with self.assertRaises(WorkflowError):
            self.entry("coordinator-b")
        nonce = hq.arm(self.run, "hq-a", 1)["launch"]["nonce"]
        self.assertNotEqual(nonce, candidate["nonce"])
        hq.retire_launch(self.run, "hq-a", 1, candidate)
        self.assertEqual(hq.current(self.run)["launch"]["nonce"], nonce)
        with self.assertRaises(WorkflowError):
            hq.bind(self.run, "hq-a", 1, nonce, "coordinator-b")
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-c")
        hq.claim(self.run, self.home, "coordinator-c", nonce)
        self.assertEqual(hq.current(self.run)["coordinator_generation"], 2)

    def test_launch_retirement_write_cut_blocks_claim_and_replays(self):
        candidate = self.bound_retirement()
        with patch.object(hq, "write", side_effect=OSError("interrupted after retirement receipt")):
            with self.assertRaises(OSError):
                hq.retire_launch(self.run, "hq-a", 1, candidate)
        self.assertIsNotNone(hq.current(self.run)["launch"])
        with self.assertRaises(WorkflowError):
            hq.claim(self.run, self.home, "coordinator-b", candidate["nonce"])
        with self.assertRaises(WorkflowError):
            hq.bind(self.run, "hq-a", 1, candidate["nonce"], "coordinator-b")
        hq.retire_launch(self.run, "hq-a", 1, candidate)
        self.assertIsNone(hq.current(self.run)["launch"])

    def test_launch_retirement_rejects_uncertainty_changed_owner_and_partial_claim(self):
        candidate = self.bound_retirement()
        for status in ("unknown", "healthy"):
            with self.subTest(status=status), self.assertRaises(WorkflowError):
                hq.retire_launch(self.run, "hq-a", 1, {**candidate, "observation": {
                    **candidate["observation"], "status": status}})
        value = hq.current(self.run)
        original = read(self.run / "run.json")
        write(self.run / "run.json", {**original, "status": "paused"})
        with self.assertRaises(WorkflowError):
            hq.retire_launch(self.run, "hq-a", 1, candidate)
        write(self.run / "run.json", original)
        value["launch"]["claim"] = {"before": original, "after": original}
        write(hq.path(self.run), value)
        with self.assertRaises(WorkflowError):
            hq.retire_launch(self.run, "hq-a", 1, candidate)
        del value["launch"]["claim"]
        value["launch"].update(state="reserved", target_session_sha256=None, target_native=None)
        write(hq.path(self.run), value)
        with self.assertRaises(WorkflowError):
            hq.retire_launch(self.run, "hq-a", 1, candidate)

    def test_rejected_coordinator_cannot_leave_hq_metadata(self):
        with self.assertRaises(WorkflowError):
            self.entry("session-a")
        self.assertFalse(hq.path(self.run).exists())

    def test_pending_successor_cannot_take_hq(self):
        self.entry()
        self.observe()
        nonce = hq.arm(self.run, "hq-a", 1)["launch"]["nonce"]
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-b")
        with self.assertRaises(WorkflowError):
            self.entry("coordinator-b")
        self.assertEqual(hq.current(self.run)["hq_generation"], 1)

    def test_recovery_coordinator_can_be_replaced_and_retired_identity_cannot_return(self):
        self.claimed()
        hq.observe(self.run, "hq-a", 1, {"schema": hq.OBSERVATION,
            "native_session": "coordinator-b",
            "session_sha256": objectives.session_hash("coordinator-b"), "status": "crashed",
            "source": "codex-native", "evidence_sha256": "c" * 64})
        nonce = hq.arm(self.run, "hq-a", 1)["launch"]["nonce"]
        with self.assertRaises(WorkflowError):
            hq.bind(self.run, "hq-a", 1, nonce, "session-a")
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-c")
        hq.claim(self.run, self.home, "coordinator-c", nonce)
        self.assertEqual(hq.current(self.run)["coordinator_generation"], 3)
        with self.assertRaises(WorkflowError):
            hq.authorize_recovery(self.run, "coordinator-b", 2, "author-close")

    def test_completed_recovery_allows_later_successor_and_exact_claim_replay(self):
        nonce = self.claimed()
        hq.finish(self.run, "coordinator-b", 2)
        self.assertIsNone(hq.current(self.run)["launch"])
        self.assertEqual(hq.claim(self.run, self.home, "coordinator-b", nonce)["status"], "CLAIMED")
        hq.observe(self.run, "hq-a", 1, {"schema": hq.OBSERVATION,
            "native_session": "coordinator-b",
            "session_sha256": objectives.session_hash("coordinator-b"), "status": "incapable",
            "source": "codex-native", "evidence_sha256": "d" * 64})
        self.assertTrue(hq.arm(self.run, "hq-a", 1)["launch_allowed"])

    def test_fresh_public_accept_keeps_hq_out_of_execution(self):
        project = self.root / "fresh"
        subprocess.run(["git", "clone", "--no-local", str(self.repo), str(project)], check=True, capture_output=True)
        value = {"outcome": "Add the fixture", "scope": ["fixture"], "constraints": [],
                 "acceptance_criteria": ["Fixture passes"], "clarifications": [],
                 "provenance": {"kind": "direct_request", "source_sha256": "e" * 64}}
        accepted = objectives.accept(project, self.home, "agentic-sdlc", "hq-a", value, hq_session="hq-a")
        run = Path(accepted["run_dir"])
        self.assertIsNone(read(run / "run.json")["coordinator_session_sha256"])
        self.assertFalse((run / "current-state.json").exists())
        self.assertEqual(hq.current(run)["mode"], "unclaimed")
        with self.assertRaises(WorkflowError):
            objectives.authorize_coordinator(run, "hq-a")
        nonce = hq.arm(run, "hq-a", 1)["launch"]["nonce"]
        hq.bind(run, "hq-a", 1, nonce, "fresh-coordinator")
        hq.claim(run, self.home, "fresh-coordinator", nonce)
        for relative in ("resource-reservations/orphan.json", "factory/native-launches/orphan.json",
                         "execution/FEAT-001/waves/WAVE-001.json"):
            write(run / relative, {"fixture": "orphaned allocation"})
            with self.assertRaisesRegex(WorkflowError, "retained allocations"):
                hq.finish(run, "fresh-coordinator", 1)
            (run / relative).unlink()
            for parent in (run / relative).parents:
                if parent == run:
                    break
                if not any(parent.iterdir()):
                    parent.rmdir()
                else:
                    break
        hq.finish(run, "fresh-coordinator", 1)
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "fresh-coordinator"}):
            resumed = hq.resume(run, self.home, "fresh-coordinator")
        self.assertNotEqual(resumed["project_root"], str(project))

    def test_private_native_routes_survive_finish_and_hq_rebinding(self):
        self.claimed()
        hq.finish(self.run, "coordinator-b", 2)
        hq.continue_project(self.repo, self.home, "hq-b")
        observed = hq.routing_status(self.run, "coordinator-b")
        self.assertEqual(observed["role"], "coordinator")
        routes = observed["routing"]
        self.assertEqual(routes["hq"]["session_id"], "hq-b")
        self.assertEqual(routes["coordinator"]["session_id"], "coordinator-b")
        self.assertEqual(routes["retired_hq"][0]["session_id"], "hq-a")
        self.assertIsNone(routes["pending_coordinator"])
        public = json.dumps(hq.project_status(self.repo, self.home, "observer"))
        self.assertNotIn('"session_id"', public)
        self.assertNotIn('"identity"', public)

    def test_native_routing_mismatch_is_rejected_before_effects(self):
        self.entry()
        value = hq.current(self.run)
        value["hq_native"] = hq.native_route("foreign-hq")
        write(hq.path(self.run), value)
        with self.assertRaisesRegex(WorkflowError, "routing handle differs"):
            hq.arm(self.run, "hq-a", 1)

    def test_claude_route_preserves_native_session_and_agent_identity(self):
        from agent_runtime import claude_session_identity
        for payload in ({"session_id": "root-session"}, {"session_id": "ab:c", "agent_id": "worker:xy"}):
            identity = claude_session_identity(payload)
            route = hq.native_route(identity, "claude-native")
            self.assertEqual({key: route[key] for key in payload}, payload)
            hq.verify_route(route, objectives.session_hash(identity))
        with self.assertRaises(WorkflowError):
            hq.native_route("4:abc:xy", "claude-native")

    def test_later_hq_pause_prevents_private_resume(self):
        self.entry()
        hq.control(self.run, "hq-a", 1, "pause")
        with self.assertRaises(WorkflowError):
            hq.resume(self.run, self.home, "session-a")
        with self.assertRaises(WorkflowError):
            hq.require_execution_ready(self.run)
        self.assertEqual(hq.consume_control(self.run, "session-a")["status"], "CONTROL_APPLIED")
        with self.assertRaises(WorkflowError):
            objectives.authorize_coordinator(self.run, "session-a")

    def paused_checkpoint(self):
        state = {**self.current, "status": "paused", "blocked_reason": "Explicit user pause",
                 "evidence": {"original": "evidence/original.json"}}
        self.checkpoint(state)
        self.entry()
        return state

    def test_private_resume_publishes_running_checkpoint_and_preserves_history(self):
        before = self.paused_checkpoint()
        original = (self.run / "checkpoints/checkpoint-0001.json").read_bytes()
        result = self.cli("session-a", "coordinator-resume", "--run-dir", str(self.run))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        after = read(self.run / "current-state.json")
        self.assertEqual(after["status"], "running")
        self.assertEqual(after["checkpoint_id"], "checkpoint-0002")
        self.assertIsNone(after["blocked_reason"])
        for key in set(before) - {"status", "blocked_reason", "checkpoint_id", "updated_at"}:
            self.assertEqual(after[key], before[key])
        self.assertEqual((self.run / "checkpoints/checkpoint-0001.json").read_bytes(), original)
        self.assertEqual(read(self.run / "checkpoints/checkpoint-0002.json"), after)
        latest = read(self.run / "checkpoints/latest.json")
        self.assertEqual(latest["checkpoint_id"], after["checkpoint_id"])
        self.assertEqual(latest["sha256"], digest(after))
        self.assertTrue((self.run / "history/iteration-0002.md").is_file())
        again = self.cli("session-a", "coordinator-resume", "--run-dir", str(self.run))
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(read(self.run / "current-state.json"), after)
        self.assertEqual(len(list((self.run / "checkpoints").glob("checkpoint-*.json"))), 2)

    def test_private_resume_recovers_write_cuts_after_hq_replacement(self):
        import workflow_checkpoint_resume as resume_owner
        for boundary in ("intent", "pointer", "checkpoint", "latest", "current", "history", "complete"):
            with self.subTest(boundary=boundary):
                fixture = HQTests(methodName="runTest")
                fixture.setUp()
                try:
                    before = fixture.paused_checkpoint()
                    key = digest(before)
                    paths = {
                        "intent": f"continuation/resumes/{key}.json",
                        "pointer": "continuation/resume.json",
                        "checkpoint": "checkpoints/checkpoint-0002.json",
                        "latest": "checkpoints/latest.json", "current": "current-state.json",
                        "history": "history/iteration-0002.md", "complete": f"continuation/resumed/{key}.json"}
                    def cut(original):
                        def write_then_fail(path, *args, **kwargs):
                            original(path, *args, **kwargs)
                            if path == fixture.run / paths[boundary]:
                                raise OSError("interrupted checkpoint publication")
                        return write_then_fail
                    with patch.object(resume_owner, "write", side_effect=cut(resume_owner.write)), \
                            patch.object(resume_owner, "atomic_bytes", side_effect=cut(resume_owner.atomic_bytes)):
                        with self.assertRaises(OSError):
                            hq.resume(fixture.run, fixture.home, "session-a")
                    fixture.entry("hq-b")
                    outcome = fixture.cli("session-a", "coordinator-resume", "--run-dir", str(fixture.run))
                    self.assertEqual(outcome.returncode, 0, outcome.stdout + outcome.stderr)
                    after = read(fixture.run / "current-state.json")
                    self.assertEqual(after["status"], "running")
                    self.assertEqual(read(fixture.run / "checkpoints/checkpoint-0001.json"), before)
                    self.assertEqual(read(fixture.run / "checkpoints/checkpoint-0002.json"), after)
                    self.assertTrue((fixture.run / paths["complete"]).exists())
                    self.assertTrue((fixture.run / paths["history"]).exists())
                    self.assertEqual(len(list((fixture.run / "checkpoints").glob("checkpoint-*.json"))), 2)
                finally:
                    fixture.tearDown()

    def test_private_resume_rejects_changed_pause_or_incoherent_checkpoint_before_intake(self):
        before = self.paused_checkpoint()
        for kind in ("later-pause", "human-gate", "checkpoint", "next-checkpoint", "fence"):
            with self.subTest(kind=kind):
                self.checkpoint(before)
                original_run = read(self.run / "run.json")
                if kind == "later-pause":
                    write(self.run / "current-state.json", {**before, "blocked_reason": "Later pause"})
                elif kind == "human-gate":
                    self.checkpoint({**before, "needs_human": True})
                    self.entry()
                elif kind == "checkpoint":
                    write(self.run / "checkpoints/checkpoint-0001.json", {**before, "iteration": 999})
                elif kind == "next-checkpoint":
                    write(self.run / "checkpoints/checkpoint-0002.json", {"foreign": True})
                else:
                    write(self.run / "run.json", {**original_run, "fence": "steering"})
                with patch.object(objectives, "continue_run") as ordinary:
                    with self.assertRaises(WorkflowError):
                        hq.resume(self.run, self.home, "session-a")
                    ordinary.assert_not_called()
                self.assertFalse((self.run / "continuation/resume.json").exists())
                (self.run / "checkpoints/checkpoint-0002.json").unlink(missing_ok=True)
                write(self.run / "run.json", original_run)
                self.checkpoint(before)
                self.entry()

    def test_private_resume_keeps_pause_when_ordinary_intake_cannot_continue(self):
        before = self.paused_checkpoint()
        with patch.object(objectives, "continue_run", return_value={"status": "CAPACITY_WAIT"}):
            self.assertEqual(hq.resume(self.run, self.home, "session-a")["status"], "CAPACITY_WAIT")
        self.assertEqual(read(self.run / "current-state.json"), before)
        self.assertFalse((self.run / "continuation/resume.json").exists())

    def test_private_resume_preserves_checkpoint_only_evidence(self):
        before = self.paused_checkpoint()
        checkpoint = {**before, "created_at": "2026-01-01T00:00:00Z", "fingerprint_ids": ["retained"]}
        write(self.run / "checkpoints/checkpoint-0001.json", checkpoint)
        outcome = self.cli("session-a", "coordinator-resume", "--run-dir", str(self.run))
        self.assertEqual(outcome.returncode, 0, outcome.stdout + outcome.stderr)
        after = read(self.run / "checkpoints/checkpoint-0002.json")
        self.assertEqual(after["fingerprint_ids"], checkpoint["fingerprint_ids"])
        self.assertEqual(after["created_at"], read(self.run / "current-state.json")["updated_at"])
        self.assertEqual(read(self.run / "checkpoints/checkpoint-0001.json"), checkpoint)

    def test_healthy_coordinator_can_enter_recovery_without_launch_or_replacement(self):
        self.entry()
        before = read(self.run / "run.json")
        value = self.cli("session-a", "coordinator-recover", "--run-dir", str(self.run))
        self.assertEqual(value.returncode, 0, value.stdout + value.stderr)
        self.assertEqual(hq.current(self.run)["mode"], "recovering")
        self.assertIsNone(hq.current(self.run)["launch"])
        self.assertEqual(read(self.run / "run.json"), before)
        hq.finish(self.run, "session-a", 1)
        objectives.authorize_coordinator(self.run, "session-a")

    def test_cancel_is_retained_and_cannot_be_cleared_by_public_continue(self):
        self.entry()
        hq.control(self.run, "hq-a", 1, "cancel")
        before = hq.path(self.run).read_bytes()
        with self.assertRaises(WorkflowError):
            self.entry("hq-b")
        self.assertEqual(hq.path(self.run).read_bytes(), before)
        hq.consume_control(self.run, "session-a")
        self.assertEqual(read(self.run / "run.json")["status"], "cancelled")

    def test_launch_unknown_survives_hq_death_without_second_dispatch(self):
        self.entry()
        self.observe()
        first = hq.arm(self.run, "hq-a", 1)
        self.entry("hq-b")
        second = hq.arm(self.run, "hq-b", 2)
        self.assertEqual(second["status"], "RECONCILE_LAUNCH")
        self.assertFalse(second["launch_allowed"])
        self.assertEqual(first["launch"], second["launch"])
        hq.bind(self.run, "hq-b", 2, first["launch"]["nonce"], "coordinator-b")

    def test_successor_is_recovery_only_and_original_coordinator_is_fenced(self):
        nonce = self.claimed()
        for session in ("session-a", "hq-a", "coordinator-b"):
            with self.subTest(session=session), self.assertRaises(WorkflowError):
                objectives.authorize_coordinator(self.run, session)
        hq.authorize_recovery(self.run, "coordinator-b", 2, "author-close")
        with self.assertRaises(WorkflowError):
            hq.authorize_recovery(self.run, "coordinator-b", 2, "author-body")
        with self.assertRaises(WorkflowError):
            hq.authorize_recovery(self.run, "coordinator-b", 1, "author-close")
        self.assertEqual(hq.claim(self.run, self.home, "coordinator-b", nonce)["status"], "CLAIMED")
        self.assertEqual(len(hq.current(self.run)["coordinator_history"]), 1)

    def test_claim_recovers_write_after_run_before_binding(self):
        self.entry()
        self.observe()
        nonce = hq.arm(self.run, "hq-a", 1)["launch"]["nonce"]
        hq.bind(self.run, "hq-a", 1, nonce, "coordinator-b")
        with patch.object(objectives, "_bind", side_effect=OSError("injected write cut")):
            with self.assertRaises(OSError):
                hq.claim(self.run, self.home, "coordinator-b", nonce)
        self.assertEqual(hq.claim(self.run, self.home, "coordinator-b", nonce)["status"], "CLAIMED")

    def cli(self, session, *args):
        return subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("workflow_intake.py")),
                               "--owner", "agentic-sdlc", *args],
                              cwd=self.repo, env={**os.environ, "CODEX_THREAD_ID": session},
                              text=True, capture_output=True)

    def test_public_continue_defaults_to_current_project_in_fresh_process(self):
        before = digest(read(self.run / "run.json"))
        outcome = self.cli("hq-a", "continue")
        self.assertEqual(outcome.returncode, 0, outcome.stdout + outcome.stderr)
        self.assertEqual(json.loads(outcome.stdout)["role"], "hq")
        self.assertEqual(before, digest(read(self.run / "run.json")))

    def test_public_and_private_status_are_read_only(self):
        self.entry()
        before = {str(p): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
        for action in (("status",), ("hq-status", "--run-dir", str(self.run))):
            result = self.cli("hq-a", *action)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)["role"], "hq")
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.run.rglob("*") if p.is_file()})

    def test_concurrent_launch_reservations_have_one_winner(self):
        self.entry()
        self.observe()
        command = [sys.executable, "-B", str(Path(__file__).with_name("workflow_intake.py")),
                   "--owner", "agentic-sdlc", "hq-arm", "--run-dir", str(self.run), "--generation", "1"]
        jobs = [subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 env={**os.environ, "CODEX_THREAD_ID": "hq-a"}, text=True) for _ in range(2)]
        results = []
        for job in jobs:
            out, err = job.communicate(timeout=60)
            self.assertEqual(job.returncode, 0, out + err)
            results.append(json.loads(out))
        self.assertEqual(sorted(r["status"] for r in results), ["LAUNCH_ONCE", "RECONCILE_LAUNCH"])
        self.assertEqual(results[0]["launch"], results[1]["launch"])


if __name__ == "__main__":
    unittest.main()
