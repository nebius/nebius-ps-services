"""Count coordinator failures between waves without inventing a live worker."""
from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current

import os
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_publication import _basis
from workflow_state import read, write, WorkflowError
from test_workflow_design_revision import RevisionFixture, fixture_replan_future
import test_workflow_test_revision as revisions


class BetweenWavesRepairTests(RevisionFixture):
    expected_next_skill = "sdlc-validate-codes"
    remedy_hypothesis = "Preserve protected candidates and charge actual retained capacity."
    classify = revisions.TestRevisionTests.classify
    prepare_revision = revisions.TestRevisionTests.prepare_revision
    review = revisions.TestRevisionTests.review
    seal = revisions.TestRevisionTests.seal

    def setUp(self):
        super().setUp()
        prepared = self.prepare_revision()
        self.review(prepared)
        self.seal()
        original = self.fixture.plan.read_text()
        replacement = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
        replacement.write_text(original.replace("Plan v1", "Plan v2")
                               + "### TASK-002" + original.split("### TASK-001", 1)[1])
        replacement.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run_dir, "FEAT-001", replacement, 1)
        c = engine._load_coordinator(self.run_dir, "FEAT-001")
        from test_repair_control import failure_payload
        self.payload = failure_payload(proposed="VALIDATION_DEFECT", lifecycle="between_waves",
            commit=c["integration_head"], component="revision-retirement", operation="wave-prepare",
            independent="A distinct coordinator archive boundary failed after test revision sealed.")
        self.payload.update(phase="sdlc-implement-plan", fingerprints={
            **{key: "sha256:" + value for key, value in self.spec_digests().items()},
            "plan": "sha256:" + c["plan_digest"], "basis": "sha256:" + _basis(self.run_dir, "FEAT-001"),
        })
        phase_checkpoint(self.run_dir, {"current_execution": "FEAT-001",
            "fingerprint_ids": [key + ":" + value for key, value in self.payload["fingerprints"].items()]})

    def event(self):
        return self.repair.record_failure_event(self.run_dir, self.payload)["event"]

    def dispatch_new(self, event):
        classification = self.repair.classify_failure(self.run_dir, "FEAT-001", event["event_id"])["classification"]
        self.assertEqual(classification["next_recommended_skill"], self.expected_next_skill)
        return self.repair.begin_remediation(self.run_dir, "FEAT-001", classification["classification_id"],
            "localized", self.remedy_hypothesis, "evidence/retirement")

    def test_counted_dispatch_preserves_historical_worker_and_suspended_parent(self):
        prior = {p.name: p.read_bytes() for p in (self.run_dir / "repairs/FEAT-001/dispatches").glob("*.json")}
        from workflow_revision_retirement import observe_sealed_termination
        with mock.patch("workflow_revision_retirement.observe_sealed_termination",
                        wraps=observe_sealed_termination) as historical, \
                mock.patch("workflow_reconcile.observe_termination",
                           side_effect=AssertionError("sealed history must not re-admit fresh termination")):
            result = self.dispatch_new(self.event())
            self.assertEqual(historical.call_count, 2)
            historical.assert_called_with(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        self.assertEqual(result["attempt"]["ordinal"], 1)
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        self.assertEqual(len(result["control"]["suspended_repairs"]), 1)
        self.assertEqual(prior, {name: (self.run_dir / "repairs/FEAT-001/dispatches" / name).read_bytes() for name in prior})
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertFalse((self.run_dir / "execution/FEAT-001/assignments/WAVE-002").exists())
        self.assertEqual(self.event()["event_id"], result["attempt"]["event_id"])
        complete = self.repair.complete_remediation(self.run_dir, "FEAT-001",
            result["attempt"]["dispatch_id"], "succeeded", "evidence/fixture-verification")
        self.assertEqual(complete["resumed_dispatch_id"], self.dispatch["dispatch_id"])
        self.assertEqual(complete["control"]["feature_dispatches"], 2)

    def test_rejects_live_or_allocated_wave_and_stale_basis_without_charge(self):
        control_path = self.run_dir / "repairs/FEAT-001/repair-control.json"
        before = control_path.read_bytes()
        path = engine.coordinator_path(self.run_dir, "FEAT-001")
        original = read(path)
        for delta in ({"active_wave": "WAVE-002"}, {"status": "prepared"}):
            with self.subTest(delta=delta):
                write(path, {**original, **delta})
                with self.assertRaises(self.repair.RepairControlError):
                    self.event()
                write(path, original)
        old = self.payload["fingerprints"]["basis"]
        self.payload["fingerprints"]["basis"] = "sha256:" + "f" * 64
        with self.assertRaises(self.repair.RepairControlError):
            self.event()
        self.payload["fingerprints"]["basis"] = old
        dirty = self.integration / "unexpected.txt"
        dirty.write_text("unsealed integration change\n")
        with self.assertRaises(self.repair.RepairControlError):
            self.event()
        dirty.unlink()
        allocation = self.run_dir / "execution/FEAT-001/assignments/WAVE-002/TASK-002.json"
        write(allocation, {"unexpected": "allocated"})
        with self.assertRaises(self.repair.RepairControlError):
            self.event()
        self.assertEqual(control_path.read_bytes(), before)

    def test_rechecks_authority_and_quiescence_before_dispatch(self):
        event = self.event()
        for target in ("workflow_objectives._writers_quiescent", "workflow_resources.require_released",
                       "workflow_validation.require_quiescent"):
            with self.subTest(target=target), mock.patch(target, side_effect=WorkflowError("ACTIVE", "owned work active")):
                with self.assertRaises(self.repair.RepairControlError):
                    self.dispatch_new(event)
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "foreign-coordinator"}):
            with self.assertRaises(self.repair.RepairControlError):
                self.dispatch_new(event)
        state = phase_current(self.run_dir, "FEAT-001")
        phase_checkpoint(self.run_dir, {**state, "fingerprint_ids": [item.replace("basis:sha256:", "stale:sha256:")
              for item in state["fingerprint_ids"]]})
        with self.assertRaises(self.repair.RepairControlError):
            self.dispatch_new(event)
        self.assertEqual(self.repair._load_control(self.run_dir, "FEAT-001")["feature_dispatches"], 1)

    def test_missing_termination_and_active_historical_writer_are_not_between_waves(self):
        wave_path = engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        write(wave_path, {**wave, "active_task_ids": ["TASK-001"]})
        with self.assertRaises(self.repair.RepairControlError):
            self.event()
        write(wave_path, wave)
        original = self.termination.read_bytes()
        self.termination.unlink()
        with self.assertRaises(self.repair.RepairControlError):
            self.event()
        self.termination.write_bytes(original)
        self.termination.chmod(0o600)
        self.assertEqual(self.repair._load_control(self.run_dir, "FEAT-001")["feature_dispatches"], 1)


class BetweenWavesProjectSelectionRepairTests(BetweenWavesRepairTests):
    expected_next_skill = "sdlc-prepare-execution"
    remedy_hypothesis = "Use the recorded selected project for prepare without changing execution history."

    def setUp(self):
        super().setUp()
        self.payload.update(
            phase="sdlc-prepare-execution", operation="prepare-project-selection",
            component="execution-project-caller", proposed_classification="WORKTREE_CONFLICT",
            observed="Prepare rejected the integration path instead of the selected project before effects.",
        )

    def test_rejects_mismatched_route_pairs_without_charge(self):
        path = self.run_dir / "repairs/FEAT-001/repair-control.json"
        before = path.read_bytes()
        original = dict(self.payload)
        pairs = (
            ("sdlc-implement-plan", "prepare-project-selection", "WORKTREE_CONFLICT"),
            ("sdlc-prepare-execution", "wave-prepare", "WORKTREE_CONFLICT"),
            ("sdlc-prepare-execution", "prepare-project-selection", "VALIDATION_DEFECT"),
            ("sdlc-prepare-execution", "prepare", "WORKTREE_CONFLICT"),
        )
        for phase, operation, classification in pairs:
            with self.subTest(phase=phase, operation=operation, classification=classification):
                self.payload = {**original, "phase": phase, "operation": operation,
                                "proposed_classification": classification}
                with self.assertRaises(self.repair.RepairControlError):
                    self.event()
                self.assertEqual(path.read_bytes(), before)
        self.payload = original

    def test_original_preparation_phase_wave_validation_route_remains_supported(self):
        self.payload.update(operation="wave-prepare", proposed_classification="VALIDATION_DEFECT")
        self.expected_next_skill = "sdlc-validate-codes"
        result = self.dispatch_new(self.event())
        self.assertEqual(result["attempt"]["ordinal"], 1)
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        self.assertEqual(len(result["control"]["suspended_repairs"]), 1)

    def test_diagnosis_relabel_cannot_dispatch_the_caller_route_or_spend_budget(self):
        from test_repair_control import validation_diagnosis
        event = self.event()
        diagnosis = self.repair.record_diagnosis(self.run_dir, validation_diagnosis(event))["diagnosis"]
        classification = self.repair.classify_failure(
            self.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        self.assertEqual(classification["classification"], "VALIDATION_DEFECT")
        control_path = self.run_dir / "repairs/FEAT-001/repair-control.json"
        before = control_path.read_bytes()
        history = self.run_dir / "repairs/FEAT-001/dispatches"
        dispatches = {p.name: p.read_bytes() for p in history.glob("*.json")}
        with self.assertRaisesRegex(self.repair.RepairControlError, "requires its preparation owner"):
            self.repair.begin_remediation(
                self.run_dir, "FEAT-001", classification["classification_id"], "localized",
                "A different diagnosed owner must not inherit the caller exception.",
                "evidence/diagnosis-relabel", active_seconds_delta=17)
        self.assertEqual(control_path.read_bytes(), before)
        self.assertEqual(dispatches, {p.name: p.read_bytes() for p in history.glob("*.json")})
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)


if __name__ == "__main__":
    unittest.main()
