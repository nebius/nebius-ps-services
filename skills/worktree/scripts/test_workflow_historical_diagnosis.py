"""Historical diagnosis through real program, epoch and recovery owners."""
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_factory as factory
import workflow_program_revision as revision
import workflow_unresolved_recovery as recovery
import workflow_execution as engine
import workflow_continuation as continuation
from workflow_state import WorkflowError, read, write
from workflow_impact import ObjectiveImpactError
import test_workflow_unresolved_program as program_fixtures
from test_workflow_continuation import rc, repairs


class HistoricalDiagnosisTests(unittest.TestCase):
    setUp = program_fixtures.SliceRecoveryReviewTests.setUp
    cli_context = program_fixtures.SliceRecoveryReviewTests.cli_context

    def advance_epoch(self):
        self.builder.queue(self.fixture, self.epoch)
        value = revision.revise(self.run, self.next_definition, self.revision_review,
                                expected_epoch=self.epoch, session=self.fixture.session)
        from test_workflow_contracts import DirectExecutionTests
        DirectExecutionTests.settle(self.fixture)
        return value

    def resume(self):
        observed = self.cli_context()
        evidence = self.run / "evidence/historical-diagnosis.json"
        write(evidence, {"finding": "Review frozen failure without adopting the current program."})
        self.references = [{"path": str(evidence.relative_to(self.run)),
                            "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        self.candidate = {"execution_id": self.execution, "context_sha256": observed["context_sha256"],
            "question": "Which retained boundary failed?", "hypothesis": "A frozen observation can distinguish causes.",
            "review": {"files": observed["context"]["helper_files"], "code_review": "passed",
                       "security_review": "passed", "checks": [{"command": "Historical program fixture", "outcome": "passed"}]},
            "evidence": self.references}
        return recovery.resume(self.run, self.fixture.session, self.candidate)

    def operation(self, action, arguments):
        return {"execution_id": self.execution, "expected_head": recovery.current(self.run, self.execution)["sha256"],
                "action": action, "arguments": arguments, "evidence": self.references}

    def causal_admission(self):
        control = rc._load_control(self.run, self.execution)
        event = rc._load_event(self.run, self.execution, control["current_event_id"])
        value = recovery.operate(self.run, self.fixture.session, self.operation("diagnosis", {
            **repairs.localized_diagnosis(event), "execution_id": self.execution}))
        self.assertIsNone(value["payload"]["error"])
        diagnosis = value["payload"]["result"]["diagnosis"]
        value = recovery.operate(self.run, self.fixture.session, self.operation("classify", {
            "event_id": event["event_id"], "diagnosis_id": diagnosis["diagnosis_id"]}))
        self.assertIsNone(value["payload"]["error"])
        classification = value["payload"]["result"]["classification"]
        return self.operation("admit", {"classification_id": classification["classification_id"],
            "remedy_scale": "localized", "hypothesis": "Repair the proven mapping.",
            "evidence_reference": self.references[0]["path"]})

    def test_old_epoch_diagnosis_replay_and_redeferral_preserve_execution_freeze(self):
        pointer_path = self.run / "objective-impact/execution" / (self.execution + ".json")
        pointer = read(pointer_path)
        old_basis = read(self.run / pointer["path"])
        control = rc._load_control(self.run, self.execution)
        result = self.advance_epoch()
        self.assertNotEqual(old_basis["factory_epoch"]["epoch_sha256"], factory.digest(result["epoch"]))
        with self.assertRaisesRegex(WorkflowError, "fresh planning"):
            factory.binding(self.run, self.execution)
        import workflow_impact as impact
        identities = dict(old_basis["identities"])
        changed = next(name for name in identities if name.endswith("/workflow_program.py"))
        identities[changed] = "e" * 64
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        first = self.resume()
        self.assertEqual(set(self.candidate["review"]["files"]), {changed})
        self.assertEqual(first, recovery.resume(self.run, self.fixture.session, self.candidate))
        self.assertEqual(read(pointer_path), pointer)
        self.assertEqual(rc._load_control(self.run, self.execution), control)
        self.assertEqual(continuation.verify_deferred(self.run, self.execution), self.retained)
        operation = self.operation("experiment", {"question": "Which boundary?", "hypothesis": "Stage evidence distinguishes it.",
            "evidence_reference": self.references[0]["path"], "information_gain": "low", "active_seconds_delta": 3})
        value = recovery.operate(self.run, self.fixture.session, operation)
        self.assertIsNone(value["payload"]["error"])
        self.assertEqual(value, recovery.operate(self.run, self.fixture.session, operation))
        with self.assertRaises(WorkflowError):
            recovery.require_execution_open(self.run, self.execution)
        deferred = recovery.defer(self.run, self.fixture.session, {
            "execution_id": self.execution, "expected_head": value["sha256"],
            "reason": "missing_evidence", "evidence": self.references})
        self.assertEqual(deferred["state"], "deferred")
        continuation.verify_deferred(self.run, self.execution)
        self.assertEqual(read(pointer_path), pointer)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 0)

    def test_old_epoch_causal_admission_is_denied_before_intent_or_attempt(self):
        self.advance_epoch()
        self.resume()
        candidate = self.causal_admission()
        control = rc._load_control(self.run, self.execution)
        events = recovery.history(self.run, self.execution)
        root = recovery._root(self.run, self.execution)
        intents = sorted((root / "intents").glob("*.json"))
        with self.assertRaisesRegex((WorkflowError, ObjectiveImpactError), "fresh planning"):
            recovery.operate(self.run, self.fixture.session, candidate)
        self.assertEqual(rc._load_control(self.run, self.execution), control)
        self.assertEqual(recovery.history(self.run, self.execution), events)
        self.assertEqual(sorted((root / "intents").glob("*.json")), intents)
        self.assertEqual(engine._load_coordinator(self.run, self.execution)["status"], "deferred")

    def check_current_admission_interruption(self):
        self.resume()
        candidate = self.causal_admission()
        with mock.patch.object(recovery, "_append", side_effect=OSError("after admission effects")):
            with self.assertRaises(OSError):
                recovery.operate(self.run, self.fixture.session, candidate)
        control = rc._load_control(self.run, self.execution)
        self.assertEqual(control["active_blocker"]["total_attempts"], 1)
        result = recovery.operate(self.run, self.fixture.session, candidate)
        self.assertEqual(result["state"], "recovering")
        self.assertEqual(result, recovery.operate(self.run, self.fixture.session, candidate))
        self.assertEqual(rc._load_control(self.run, self.execution), control)

    def test_historical_plan_and_policy_drift_cannot_authorize_diagnosis(self):
        self.advance_epoch()
        from workflow_validation import plan_path
        sidecar = plan_path(self.plan)
        original = sidecar.read_bytes()
        write(sidecar, {"changed": "unreviewed acceptance"})
        with self.assertRaisesRegex(WorkflowError, "historical plan or validation"):
            recovery.context(self.run, self.execution, self.fixture.session)
        sidecar.write_bytes(original)
        self.resume()
        before = rc._load_control(self.run, self.execution)
        original = self.plan.read_bytes()
        self.plan.write_bytes(original + b"\nchanged plan\n")
        with self.assertRaisesRegex(WorkflowError, "historical plan or validation"):
            recovery.operate(self.run, self.fixture.session, self.operation("experiment", {}))
        self.assertEqual(rc._load_control(self.run, self.execution), before)

    def test_reviewed_helpers_must_remain_exact_at_current_admission(self):
        import workflow_impact as impact
        self.resume()
        candidate = self.causal_admission()
        control = rc._load_control(self.run, self.execution)
        identities = dict(recovery._anchor(self.run, self.execution)["basis"]["current"]["identities"])
        changed = next(name for name in identities if name.endswith("/workflow_program.py"))
        identities[changed] = "f" * 64
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            with self.assertRaisesRegex(WorkflowError, "reviewed diagnostic projection"):
                recovery.operate(self.run, self.fixture.session, candidate)
        self.assertEqual(rc._load_control(self.run, self.execution), control)


class IntegratedHistoricalDiagnosisTests(unittest.TestCase):
    integrated_candidate = True
    setUp = program_fixtures.SliceRecoveryReviewTests.setUp
    cli_context = program_fixtures.SliceRecoveryReviewTests.cli_context
    advance_epoch = HistoricalDiagnosisTests.advance_epoch
    resume = HistoricalDiagnosisTests.resume
    operation = HistoricalDiagnosisTests.operation
    causal_admission = HistoricalDiagnosisTests.causal_admission
    test_old_epoch_integrated_wave = HistoricalDiagnosisTests.test_old_epoch_diagnosis_replay_and_redeferral_preserve_execution_freeze
    test_current_admission_interruption = HistoricalDiagnosisTests.check_current_admission_interruption

    def test_pending_admission_rejects_changed_specs_and_epoch(self):
        self.resume()
        candidate = self.causal_admission()
        with mock.patch.object(recovery, "_restore", side_effect=OSError("before restoration")):
            with self.assertRaises(OSError):
                recovery.operate(self.run, self.fixture.session, candidate)
        control = rc._load_control(self.run, self.execution)
        self.assertEqual(control["active_blocker"]["total_attempts"], 1)
        history = recovery.history(self.run, self.execution)
        coordinator = engine._load_coordinator(self.run, self.execution)
        design = Path(coordinator["selected_project_root"]) / "docs/design.md"
        original = design.read_bytes()
        design.write_bytes(original + b"\nUnreviewed current design change.\n")
        try:
            with self.assertRaisesRegex(WorkflowError, "fresh planning"):
                recovery.operate(self.run, self.fixture.session, candidate)
        finally:
            design.write_bytes(original)
        with mock.patch.object(factory, "binding", side_effect=WorkflowError("FACTORY_EPOCH_INVALID", "epoch changed")):
            with self.assertRaisesRegex(WorkflowError, "epoch changed"):
                recovery.operate(self.run, self.fixture.session, candidate)
        self.assertEqual(rc._load_control(self.run, self.execution), control)
        self.assertEqual(recovery.history(self.run, self.execution), history)
        self.assertEqual(engine._load_coordinator(self.run, self.execution), coordinator)
        result = recovery.operate(self.run, self.fixture.session, candidate)
        self.assertEqual(result["state"], "recovering")
        self.assertEqual(rc._load_control(self.run, self.execution), control)


if __name__ == "__main__":
    unittest.main()
