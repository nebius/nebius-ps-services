"""Material steering retains verified deferrals while admitting independent work."""

import contextlib
import io
import json
from pathlib import Path
import unittest

import workflow_continuation as continuation
import workflow_execution as engine
import workflow_factory as factory
import workflow_objectives as objectives
import workflow_reconcile as reconcile
from workflow_state import WorkflowError, digest, read, write


class DeferredSteeringTests(unittest.TestCase):
    def setUp(self):
        from test_workflow_factory_program_revision import ProgramRevisionTests
        self.cohort = ProgramRevisionTests()
        self.addCleanup(self.cohort.doCleanups)
        self.fixture, self.program, _, _, _, self.epoch = self.cohort.fixture(
            queue=False, slices=3)
        self.run = self.fixture.run_dir
        self.cohort.prepare_candidate(self.fixture)
        self.assignment = self.stop_candidate()
        self.deferred = self.defer_candidate()

    def stop_candidate(self):
        from workflow_worker_results import ingest_result
        engine.seal_tdd_base(self.run, "SLICE-001", "test: stopped steering candidate")
        assignment = engine.prepare_wave(self.run, "SLICE-001", "WAVE-001")[0]
        args = (self.run, "SLICE-001", "WAVE-001", "TASK-001")
        native = "synthetic-stopped-steering-worker"
        engine.arm_task(*args, assignment["assignment_digest"],
                        next_session_sha256=objectives.session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native,
                          Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text(
            "VALUE = 'unfinished'\n")
        termination = self.run / "execution/SLICE-001/terminations/TASK-001.json"
        write(termination, {
            "schema": "workflow/worker-termination-v1",
            "assignment_digest": assignment["assignment_digest"],
            "worker_session_hash": objectives.session_hash(native),
            "observer_session_hash": objectives.session_hash(self.fixture.session),
            "status": "terminated", "native_handle": native,
            "observation": "Synthetic native exit; real retained Git and owner receipts.",
        })
        ingest_result(*args, {
            "task_id": "TASK-001", "assignment_digest": assignment["assignment_digest"],
            "status": "blocked", "summary": "Required evidence unavailable",
            "decisions": [], "open_risks": ["Unresolved external evidence"],
            "spec_gaps": [], "validation": "No product check executed",
            "review": "Stopped without acceptance",
        }, termination, self.fixture.session)
        return assignment

    def defer_candidate(self):
        # A synthetic unresolved classification supplies the fixture input;
        # issue recording, deferral, capacity and later verification are real.
        control = {"active_blocker": {"blocker_key": "a" * 64, "total_attempts": 0},
                   "current_event_id": "b" * 64, "current_classification_id": "c" * 64}
        write(self.run / "repairs/SLICE-001/repair-control.json", control)
        continuation.record_issue(self.run, "SLICE-001", control,
                                  reason="BLOCKED_MISSING_EVIDENCE")
        return continuation.defer_execution(self.run, self.fixture.session, "SLICE-001")

    def protected(self):
        roots = ("execution/SLICE-001", "repairs/SLICE-001", "bases/SLICE-001",
                 "unresolved-queue")
        return {str(p.relative_to(self.run)): p.read_bytes()
                for root in roots for p in (self.run / root).rglob("*") if p.is_file()}

    def queue_change(self):
        proposal = {"schema": "test/material-steering-v1",
                    "reason": "Prioritize the independent future slice; retain unresolved work."}
        write(self.run / "context/material-steering.json", proposal)
        factory.queue_change(self.run, {
            "reference": "context/material-steering.json", "sha256": digest(proposal),
            "reason": proposal["reason"],
        }, expected_epoch=self.epoch, session=self.fixture.session)

    def steer(self):
        from test_workflow_contracts import DirectExecutionTests
        from workflow_program import admit
        self.queue_change()
        factory.publication_ready(self.run)
        updated = {**self.fixture.objective,
                   "outcome": "Prioritize independent work without resetting unresolved work"}
        result = objectives.accept(self.fixture.project, self.fixture.home, "agentic-sdlc",
                                   self.fixture.session, updated, revise=True)
        self.assertEqual(result["status"], "REPLAN_REQUIRED")
        DirectExecutionTests.settle(self.fixture)
        admit(self.run, self.program)
        self.current_epoch = factory.advance(self.run, expected_epoch=self.epoch,
                                             session=self.fixture.session)
        self.assertEqual(self.current_epoch["number"], 2)

    def test_resume_cli_preserves_deferred_history_and_allows_fresh_independent_work(self):
        import workflow_intake
        before = self.protected()
        self.steer()
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = workflow_intake.main([
                "--owner", "agentic-sdlc", "resume-replanned", "--run-dir", str(self.run)])
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(json.loads(output.getvalue())["status"], "REPLANNED")
        self.assertEqual(self.protected(), before)
        self.assertEqual(continuation.verify_deferred(self.run, "SLICE-001"), self.deferred)
        self.assertIsNone(read(self.run / "run.json")["fence"])
        self.assertEqual(factory.admission(self.run), self.current_epoch)
        self.cohort.prepare_candidate(self.fixture, "SLICE-002")
        engine.seal_tdd_base(self.run, "SLICE-002", "test: independent new epoch")
        fresh = engine.prepare_wave(self.run, "SLICE-002", "WAVE-001")[0]
        basis = read(self.run / "bases/SLICE-002" / (fresh["basis_sha256"] + ".json"))
        self.assertEqual(basis["factory_epoch"]["epoch_sha256"], digest(self.current_epoch))
        self.assertEqual(self.protected(), before)
        self.assertFalse((self.run / "delivery/SLICE-001/completion.json").exists())

    def test_retirement_preserves_stopped_deferred_wave_membership(self):
        before = self.protected()
        self.steer()
        retained = reconcile.retire_fenced_waves(self.run, self.fixture.session)
        self.assertEqual(self.protected(), before)
        self.assertTrue(read(engine.wave_path(self.run, "SLICE-001", "WAVE-001"))["active_task_ids"])
        self.assertTrue(any(row.get("execution_id") == "SLICE-001" for row in retained))
        self.assertEqual(reconcile.resume_replanned(self.run, self.fixture.session)["status"],
                         "REPLANNED")
        self.assertEqual(self.protected(), before)

    def test_cancellation_retains_deferred_resources_and_history(self):
        before = self.protected()
        objectives.fence(self.run, self.fixture.session, "cancelled")
        result = reconcile.cancel_complete(self.run, self.fixture.session)
        self.assertEqual(result["status"], "CANCELLED")
        self.assertTrue(any(row.get("execution_id") == "SLICE-001"
                            for row in result["retained_effects"]))
        self.assertEqual(self.protected(), before)
        self.assertEqual(continuation.verify_deferred(self.run, "SLICE-001"), self.deferred)
        self.assertEqual(reconcile.cancel_complete(self.run, self.fixture.session), result)
        self.assertEqual(self.protected(), before)

    def test_damaged_deferred_proof_never_lifts_fence_or_retires_history(self):
        self.steer()
        paths = [self.run / "unresolved-queue/executions/SLICE-001.json",
                 self.run / "repairs/SLICE-001/repair-control.json",
                 engine.wave_path(self.run, "SLICE-001", "WAVE-001"),
                 self.run / "execution/SLICE-001/terminations/TASK-001.json"]
        for path in paths:
            original = read(path)
            for operation in (reconcile.retire_fenced_waves, reconcile.resume_replanned):
                with self.subTest(path=str(path.relative_to(self.run)), operation=operation.__name__):
                    write(path, {**original, "unapproved_change": True})
                    before = self.protected()
                    fenced = (self.run / "run.json").read_bytes()
                    with self.assertRaises((WorkflowError, engine.ExecutionError)):
                        operation(self.run, self.fixture.session)
                    self.assertEqual((self.run / "run.json").read_bytes(), fenced)
                    self.assertEqual(self.protected(), before)
                    write(path, original)

    def test_non_deferred_candidate_still_requires_current_basis(self):
        from workflow_impact import ObjectiveImpactError
        self.cohort.prepare_candidate(self.fixture, "SLICE-002")
        self.steer()
        before = self.protected()
        fenced = (self.run / "run.json").read_bytes()
        with self.assertRaises((WorkflowError, ObjectiveImpactError)) as observed:
            reconcile.resume_replanned(self.run, self.fixture.session)
        self.assertEqual(observed.exception.code, "FACTORY_EPOCH_INVALID")
        self.assertEqual((self.run / "run.json").read_bytes(), fenced)
        self.assertEqual(self.protected(), before)

    def test_live_peer_still_blocks_retirement_and_resume(self):
        self.cohort.prepare_candidate(self.fixture, "SLICE-002")
        engine.seal_tdd_base(self.run, "SLICE-002", "test: live peer")
        assignment = engine.prepare_wave(self.run, "SLICE-002", "WAVE-001")[0]
        args = (self.run, "SLICE-002", "WAVE-001", "TASK-001")
        native = "synthetic-live-steering-peer"
        engine.arm_task(*args, assignment["assignment_digest"],
                        next_session_sha256=objectives.session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native,
                          Path(assignment["scope_cwd"]))
        self.queue_change()
        objectives.fence(self.run, self.fixture.session, "steering")
        before = self.protected()
        fenced = (self.run / "run.json").read_bytes()
        for operation in (reconcile.retire_fenced_waves, reconcile.resume_replanned):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(WorkflowError) as observed:
                    operation(self.run, self.fixture.session)
                self.assertEqual(observed.exception.code, "WRITERS_ACTIVE")
                self.assertEqual((self.run / "run.json").read_bytes(), fenced)
                self.assertEqual(self.protected(), before)

    def test_bare_deferred_flag_cannot_exempt_a_prepared_peer(self):
        self.cohort.prepare_candidate(self.fixture, "SLICE-002")
        self.steer()
        path = engine.coordinator_path(self.run, "SLICE-002")
        value = read(path)
        write(path, {**value, "status": "deferred"})
        before = self.protected()
        fenced = (self.run / "run.json").read_bytes()
        for operation in (reconcile.retire_fenced_waves, reconcile.resume_replanned):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(FileNotFoundError) as observed:
                    operation(self.run, self.fixture.session)
                self.assertEqual(observed.exception.filename, "SLICE-002.json")
                self.assertEqual((self.run / "run.json").read_bytes(), fenced)
                self.assertEqual(self.protected(), before)

    def test_validator_and_runtime_guards_still_precede_resume_and_retirement(self):
        from unittest import mock
        import workflow_resources
        self.steer()
        before = self.protected()
        fenced = (self.run / "run.json").read_bytes()
        path = self.run / "execution/SLICE-002/validation/operations/live.json"
        write(path, {"status": "running", "target": {}})
        for operation in (reconcile.retire_fenced_waves, reconcile.resume_replanned):
            with self.subTest(operation=operation.__name__, guard="validator"):
                with self.assertRaisesRegex(WorkflowError, "not quiescent"):
                    operation(self.run, self.fixture.session)
                self.assertEqual((self.run / "run.json").read_bytes(), fenced)
                self.assertEqual(self.protected(), before)
        path.unlink()
        with mock.patch.object(workflow_resources, "require_released",
                               side_effect=WorkflowError("RESOURCE_BUSY", "synthetic active runtime")):
            for operation in (reconcile.retire_fenced_waves, reconcile.resume_replanned):
                with self.subTest(operation=operation.__name__, guard="runtime"):
                    with self.assertRaisesRegex(WorkflowError, "active runtime"):
                        operation(self.run, self.fixture.session)
                    self.assertEqual((self.run / "run.json").read_bytes(), fenced)
                    self.assertEqual(self.protected(), before)

    def test_material_resume_preserves_completed_and_deferred_cohort(self):
        self.cohort.prepare_candidate(self.fixture, "SLICE-002")
        self.cohort.deliver_candidate(self.fixture, "SLICE-002")
        before = self.protected()
        roots = ("execution/SLICE-002", "delivery/SLICE-002", "bases/SLICE-002")
        delivered = {p: p.read_bytes() for root in roots
                     for p in (self.run / root).rglob("*") if p.is_file()}
        self.assertTrue((self.run / "delivery/SLICE-002/completion.json").exists())
        self.steer()
        reconcile.retire_fenced_waves(self.run, self.fixture.session)
        self.assertEqual(reconcile.resume_replanned(self.run, self.fixture.session)["status"],
                         "REPLANNED")
        self.assertEqual(self.protected(), before)
        self.assertEqual({p: p.read_bytes() for p in delivered}, delivered)
        self.assertEqual(continuation.verify_deferred(self.run, "SLICE-001"), self.deferred)


if __name__ == "__main__":
    unittest.main()
