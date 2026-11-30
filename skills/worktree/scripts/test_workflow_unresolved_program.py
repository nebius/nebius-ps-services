"""Deferred helper review with real admitted SLICE program dependencies."""
import hashlib
import json
from unittest import mock
import unittest
from pathlib import Path

import workflow_continuation as continuation
import workflow_execution as engine
import workflow_program as program
import workflow_unresolved_recovery as recovery
from workflow_state import WorkflowError, read, write
import test_workflow_factory_program_revision as program_fixtures
from test_workflow_fixture import phase_checkpoint
from test_workflow_continuation import rc, repairs


class SliceRecoveryReviewTests(unittest.TestCase):
    def setUp(self):
        builder = program_fixtures.ProgramRevisionTests()
        self.addCleanup(builder.doCleanups)
        from test_workflow_program import SourceTests
        original_setup = SourceTests.setUp
        def small_program(source):
            original_setup(source)
            source.ids = source.ids[:2]
            source.coverage = source.coverage[:2]
            body = json.dumps([{"id": value} for value in source.ids]).encode()
            (source.project / "docs/contracts/acceptance.json").write_bytes(body)
            source.manifest["coverage"] = source.coverage
            source.manifest["sources"][0].update(ids=source.ids, sha256=hashlib.sha256(body).hexdigest())
        # Reduce fixture data only; every program/classifier/recovery guard is real.
        with mock.patch.object(SourceTests, "setUp", new=small_program):
            (self.fixture, self.definition, self.next_definition, self.revision_review,
             self.bundle, self.epoch) = builder.fixture(queue=False, slices=2)
        self.builder = builder
        self.run = self.fixture.run_dir
        self.execution = "SLICE-001"
        self.plan, self.coordinator = builder.prepare_candidate(self.fixture, self.execution)
        lifecycle = "prepared"
        if getattr(self, "integrated_candidate", False):
            builder.finish_candidate_task(self.fixture, self.execution)
            engine.integrate_wave(self.run, self.execution, "WAVE-001")
            self.coordinator = engine._load_coordinator(self.run, self.execution)
            lifecycle = "integrated_wave"
        project = Path(self.coordinator["selected_project_root"])
        pointer = read(self.run / "objective-impact/execution/SLICE-001.json")
        fingerprints = {
            "requirements": "sha256:" + hashlib.sha256((project / "docs/requirements.md").read_bytes()).hexdigest(),
            "design": "sha256:" + hashlib.sha256((project / "docs/design.md").read_bytes()).hexdigest(),
            "plan": "sha256:" + hashlib.sha256(self.plan.read_bytes()).hexdigest(),
            "basis": "sha256:" + pointer["sha256"],
        }
        phase_checkpoint(self.run, {"fingerprint_ids": [f"{k}:{v}" for k, v in fingerprints.items()]},
                         execution_id=self.execution, session=self.fixture.session)
        payload = {**repairs.failure_payload(lifecycle=lifecycle, proposed=None, cause_status="unknown"),
                   "execution_id": self.execution, "fingerprints": fingerprints,
                   "integration_commit": engine.head(Path(self.coordinator["integration_worktree"]))}
        event = rc.record_failure_event(self.run, payload)["event"]
        diagnosis = rc.record_diagnosis(self.run, {
            **repairs.unresolved_diagnosis(event), "execution_id": self.execution})["diagnosis"]
        rc.classify_failure(self.run, self.execution, event["event_id"], diagnosis["diagnosis_id"])
        self.retained = continuation.defer_execution(self.run, self.fixture.session, self.execution)

    def cli_context(self):
        import contextlib
        import io
        import workflow_intake
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = workflow_intake.main(["--owner", "agentic-sdlc", "recovery-context",
                                        "--run-dir", str(self.run), "--execution", self.execution])
        self.assertEqual(code, 0, out.getvalue())
        return json.loads(out.getvalue())

    def test_real_slice_helper_review_does_not_release_execution_or_dependents(self):
        coordinator = engine._load_coordinator(self.run, self.execution)
        inputs = program.verify_inputs(self.run, Path(coordinator["selected_project_root"]), execution_id=self.execution)
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, self.execution, inputs)
        observed = self.cli_context()
        reviewed = recovery._reviewed_basis(self.run, self.execution, coordinator, {
            "files": {}, "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "Real admitted SLICE fixture", "outcome": "passed"}]})
        self.assertEqual(reviewed["old"], reviewed["current"])
        self.assertEqual(observed["context"]["helper_files"], {})
        self.assertEqual(continuation.verify_deferred(self.run, self.execution), self.retained)
        self.assertIsNone(recovery.current(self.run, self.execution))
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, self.execution, inputs)
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, "SLICE-002", inputs)
        with self.assertRaises(WorkflowError):
            recovery.require_execution_open(self.run, self.execution)
        evidence = self.run / "evidence/program-review.json"
        write(evidence, {"finding": "Actual program self review preserves declared dependency."})
        candidate = {"execution_id": self.execution, "context_sha256": observed["context_sha256"],
                     "question": "Which boundary caused the retained issue?",
                     "hypothesis": "A bounded observation can identify the original divergence.",
                     "evidence": [{"path": "evidence/program-review.json",
                                   "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}],
                     "review": reviewed["review"]}
        control = rc._load_control(self.run, self.execution)
        changed = {**candidate, "review": {**candidate["review"], "files": {"unreviewed": {}}}}
        with self.assertRaisesRegex(WorkflowError, "exact passing helper review"):
            recovery.resume(self.run, self.fixture.session, changed)
        self.assertIsNone(recovery.current(self.run, self.execution))
        admitted = recovery.resume(self.run, self.fixture.session, candidate)
        self.assertEqual(admitted["state"], "diagnosing")
        self.assertEqual(control, rc._load_control(self.run, self.execution))
        self.assertEqual(continuation.verify_deferred(self.run, self.execution), self.retained)
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, self.execution, inputs)
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, "SLICE-002", inputs)

    def test_scope_is_exact_and_preserves_real_predecessor_guard(self):
        import workflow_support_revision as support
        coordinator = engine._load_coordinator(self.run, self.execution)
        inputs = program.verify_inputs(self.run, Path(coordinator["selected_project_root"]), execution_id=self.execution)
        original = support._basis
        def inspect(*args):
            self.assertTrue(recovery._reviewing_own_deferred_basis(self.run, self.execution, self.retained))
            self.assertFalse(recovery._reviewing_own_deferred_basis(self.run, "SLICE-002", self.retained))
            self.assertFalse(recovery._reviewing_own_deferred_basis(self.run.parent / "another-run", self.execution, self.retained))
            self.assertFalse(recovery._reviewing_own_deferred_basis(self.run, self.execution, {**self.retained, "changed": True}))
            with self.assertRaisesRegex(WorkflowError, "unresolved work"):
                program._slice_basis(self.run, "SLICE-002", inputs)
            return original(*args)
        with mock.patch.object(support, "_basis", side_effect=inspect):
            recovery._helper_basis(self.run, self.execution, coordinator)
        self.assertFalse(recovery._reviewing_own_deferred_basis(self.run, self.execution, self.retained))
        with mock.patch.object(support, "_basis", side_effect=RuntimeError("scope interruption")):
            with self.assertRaisesRegex(RuntimeError, "scope interruption"):
                recovery._helper_basis(self.run, self.execution, coordinator)
        self.assertFalse(recovery._reviewing_own_deferred_basis(self.run, self.execution, self.retained))
        with self.assertRaisesRegex(WorkflowError, "unresolved work"):
            program._slice_basis(self.run, self.execution, inputs)

    def test_tampered_self_deferral_cannot_acquire_review_scope(self):
        path = self.run / "unresolved-queue/executions/SLICE-001.json"
        write(path, {**read(path), "candidate_sha256": "0" * 64})
        with self.assertRaises(WorkflowError):
            recovery.context(self.run, self.execution, self.fixture.session)
        self.assertFalse(recovery._reviewing_own_deferred_basis(self.run, self.execution, self.retained))
        self.assertIsNone(recovery.current(self.run, self.execution))

    def test_cli_binds_nonempty_helper_delta_without_adopting_it(self):
        import workflow_impact as impact
        pointer_path = self.run / "objective-impact/execution/SLICE-001.json"
        pointer = read(pointer_path)
        old = read(self.run / pointer["path"])
        prior_context = self.cli_context()
        identities = dict(old["identities"])
        changed = next(name for name in identities if name.endswith("/workflow_program.py"))
        identities[changed] = "f" * 64
        expected = {changed: {"before": old["identities"][changed], "after": identities[changed]}}
        evidence = self.run / "evidence/helper-update.json"
        write(evidence, {"finding": "Synthetic helper identity change; real program and recovery owners."})
        control = rc._load_control(self.run, self.execution)
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            observed = self.cli_context()
            self.assertEqual(observed["context"]["helper_files"], expected)
            self.assertNotEqual(observed["context"]["helper_basis_sha256"], pointer["sha256"])
            candidate = {"execution_id": self.execution, "context_sha256": prior_context["context_sha256"],
                         "question": "Which boundary failed?", "hypothesis": "Bounded diagnosis can distinguish causes.",
                         "review": {"files": observed["context"]["helper_files"], "code_review": "passed",
                                    "security_review": "passed", "checks": [{"command": "Synthetic helper review", "outcome": "passed"}]},
                         "evidence": [{"path": "evidence/helper-update.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]}
            with self.assertRaisesRegex(WorkflowError, "diagnosis context changed"):
                recovery.resume(self.run, self.fixture.session, candidate)
            self.assertIsNone(recovery.current(self.run, self.execution))
            admitted = recovery.resume(self.run, self.fixture.session, {
                **candidate, "context_sha256": observed["context_sha256"]})
            self.assertEqual(admitted["state"], "diagnosing")
            self.assertEqual(control, rc._load_control(self.run, self.execution))
            self.assertEqual(read(pointer_path), pointer)
            self.assertEqual(continuation.verify_deferred(self.run, self.execution), self.retained)


if __name__ == "__main__":
    unittest.main()
