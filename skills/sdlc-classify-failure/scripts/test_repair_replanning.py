"""Real Git revision boundaries; native termination uses the existing fixture."""

import hashlib
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import workflow_execution as engine
from workflow_publication import _basis
from workflow_state import read, write, WorkflowError
from test_workflow_design_revision import RevisionFixture
from test_workflow_test_revision import TestRevisionTests
from test_repair_control import failure_payload


from test_workflow_fixture import phase_checkpoint

class ReplanningTests(RevisionFixture):
    classify = TestRevisionTests.classify
    prepare_revision = TestRevisionTests.prepare_revision
    review = TestRevisionTests.review
    seal = TestRevisionTests.seal

    def setUp(self):
        super().setUp()
        prepared = self.prepare_revision()
        self.review(prepared)
        self.sealed = self.seal()
        c = engine._load_coordinator(self.run_dir, "FEAT-001")
        phase_checkpoint(self.run_dir, {"current_execution": "FEAT-001", "fingerprint_ids": [
            *[k + ":sha256:" + v for k, v in self.spec_digests().items()],
            "plan:sha256:" + c["plan_digest"], "basis:sha256:" + _basis(self.run_dir, "FEAT-001")]})
        self.replacement = self.run_dir / "plans/FEAT-001.plan.v2.md"
        self.replacement.write_text(self.fixture.plan.read_text().replace("Plan v1", "Plan v2"))
        self.replacement.with_suffix(".md.lock").write_text("locked\n")
        for suffix in (".acceptance.json", ".validation.json"):
            write(Path(str(self.replacement) + suffix), {"rejected": "fixture policy"})
        criterion = {"id": "duplicate", "purpose": "implementation", "disposition": "not_applicable",
                     "reason": "fixture", "prerequisite": None, "resolution_stage": None, "check": None}
        write(Path(str(self.replacement) + ".acceptance.json"), {
            "schema": "workflow/task-acceptance-policy-v3", "tasks": {
                task: {"criteria": [criterion], "requires": []} for task in ("TASK-001", "TASK-002")}})
        self.observed = self.run_dir / "context/replan-failure.json"
        write(self.observed, {
            "schema": "agentic-sdlc/replan-failure-observation-v1",
            "command": [sys.executable, str(Path(engine.__file__).with_name("workflow_transition.py")),
                        "replan-future", "--run-dir", str(self.run_dir), "--execution", "FEAT-001",
                        "--plan", str(self.replacement), "--capacity", "1"],
            "exit_code": 1, "result": {"code": "TASK_ACCEPTANCE_INVALID", "status": "error",
                                       "message": "criterion IDs must be unique within the execution"},
            "files": {str(p.relative_to(self.run_dir)): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in [self.replacement, *[Path(str(self.replacement) + suffix)
                                for suffix in (".lock", ".acceptance.json", ".validation.json")]]},
        })

    def capture(self, *, kind="plan", review=None):
        payload = failure_payload(proposed="PLAN_DEFECT" if kind == "plan" else "VALIDATION_DEFECT",
            component="replacement-plan" if kind == "plan" else "revision-intake",
            independent="This new plan policy refusal is independent of the sealed test correction.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints", "operation"):
            payload.pop(key)
        return owner.capture_replan_failure(self.run_dir, "FEAT-001", payload, self.observed,
                                            kind=kind, helper_review=review)

    def charge(self, event):
        c = owner.classify_failure(self.run_dir, "FEAT-001", event["event_id"])["classification"]
        self.assertEqual(c["next_recommended_skill"], "sdlc-create-plan")
        return owner.begin_remediation(self.run_dir, "FEAT-001", c["classification_id"], "localized",
            "Preserve historical policies and give the new criterion a unique ID.", "evidence/replan")

    def test_counts_after_seal_before_future_wave_without_rewriting_history(self):
        basis = (self.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes()
        event = self.capture()["event"]
        self.assertEqual(event["execution_lifecycle"], "revision_replanning")
        result = self.charge(event)
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        self.assertEqual(len(result["control"]["suspended_repairs"]), 1)
        self.assertFalse(self.capture()["created"])
        self.assertEqual(basis, (self.run_dir / "objective-impact/execution/FEAT-001.json").read_bytes())
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(engine._load_coordinator(self.run_dir, "FEAT-001")["wave_ids"], ["WAVE-001"])
        done = owner.complete_remediation(self.run_dir, "FEAT-001", result["attempt"]["dispatch_id"],
                                         "succeeded", "evidence/synthetic-plan-verification")
        self.assertEqual(done["resumed_dispatch_id"], self.dispatch["dispatch_id"])

    def test_owner_gap_restores_revision_after_undispatched_plan_interruption(self):
        import repair_replanning
        context = repair_replanning._context(owner, self.run_dir, "FEAT-001", None)
        rejected = failure_payload(proposed="PLAN_DEFECT", lifecycle="prepared",
            component="replacement-plan", independent="Plan identity is independent of the test revision.")
        rejected.update(phase="sdlc-create-plan", operation="replan-future",
                        integration_commit=context["integration_commit"], fingerprints=context["fingerprints"],
                        observed="criterion IDs must be unique within the execution")
        prior = owner.record_failure_event(self.run_dir, rejected)["event"]
        prior_class = owner.classify_failure(self.run_dir, "FEAT-001", prior["event_id"])["classification"]
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(self.run_dir, "FEAT-001", prior_class["classification_id"],
                "localized", "Correct the new criterion identity.", "evidence/rejected-plan")
        before = {p: p.read_bytes() for p in (self.run_dir / "repairs/FEAT-001/suspended").glob("*.json")}
        event = self.capture(kind="owner-gap")["event"]
        charged = self.charge(event)
        parent = owner._load_suspension(self.run_dir, "FEAT-001", charged["control"]["suspended_repairs"][-1])
        for altered in ({**prior, "observed": "Unrelated refusal"},
                        {**prior, "proposed_classification": "IMPLEMENTATION_DEFECT"}):
            with self.assertRaises(owner.RepairControlError):
                repair_replanning.resumption_bridge(owner, self.run_dir, event, parent, altered, count=2)
        counted = self.run_dir / "repairs/FEAT-001/dispatches" / ("f" * 64 + ".json")
        write(counted, {"dispatch_id": "f" * 64, "blocker_key": prior["blocker_key"]})
        with self.assertRaises(owner.RepairControlError):
            repair_replanning.resumption_bridge(owner, self.run_dir, event, parent, prior, count=3)
        counted.unlink()
        done = owner.complete_remediation(self.run_dir, "FEAT-001", charged["attempt"]["dispatch_id"],
                                         "succeeded", "evidence/synthetic-intake-verification")
        self.assertEqual(done["resumed_dispatch_id"], self.dispatch["dispatch_id"])
        self.assertEqual(done["control"]["feature_dispatches"], 2)
        self.assertEqual(owner._issue_count(self.run_dir, "FEAT-001", prior["blocker_key"]), 0)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(owner._load_event(self.run_dir, "FEAT-001", prior["event_id"]), prior)
        replay = owner.complete_remediation(self.run_dir, "FEAT-001", charged["attempt"]["dispatch_id"],
                                           "succeeded", "evidence/synthetic-intake-verification")
        self.assertFalse(replay["updated"])
        # Later repair of the retained plan must not invalidate historical proof.
        planned = self.charge(self.capture()["event"])
        self.assertEqual(planned["control"]["feature_dispatches"], 3)
        identity = done["control"]["resumptions"][charged["attempt"]["dispatch_id"]]
        owner._load_resumption(self.run_dir, "FEAT-001", identity)

    def test_rejects_live_stale_dirty_and_unsealed_context_without_publication(self):
        cp = engine.coordinator_path(self.run_dir, "FEAT-001")
        c = read(cp)
        for delta in ({"active_wave": "WAVE-001"}, {"status": "test_revision_pending"},
                      {"integration_head": self.tdd}, {"plan_digest": "f" * 64}):
            with self.subTest(delta=delta):
                write(cp, {**c, **delta})
                with self.assertRaises(owner.RepairControlError):
                    self.capture()
                write(cp, c)
        for target in ("workflow_objectives._writers_quiescent", "workflow_resources.require_released",
                       "workflow_validation.require_quiescent"):
            with mock.patch(target, side_effect=WorkflowError("ACTIVE", "owned work active")):
                with self.assertRaises(owner.RepairControlError):
                    self.capture()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "foreign-coordinator"}):
            with self.assertRaises(owner.RepairControlError):
                self.capture()
        self.assertEqual(owner._load_control(self.run_dir, "FEAT-001")["feature_dispatches"], 1)

    def test_rechecks_candidate_and_termination_before_dispatch(self):
        event = self.capture()["event"]
        previous = self.replacement.read_bytes()
        self.replacement.write_text("tampered plan\n")
        with self.assertRaises(owner.RepairControlError):
            self.charge(event)
        self.replacement.write_bytes(previous)
        self.termination.unlink()
        with self.assertRaises(owner.RepairControlError):
            self.charge(event)
        self.assertEqual(owner._load_control(self.run_dir, "FEAT-001")["feature_dispatches"], 1)

    def test_rejects_false_observation_and_generic_lifecycle_without_charge(self):
        value = read(self.observed)
        before = owner._control_path(self.run_dir, "FEAT-001").read_bytes()
        for key, change in (("exit_code", True), ("exit_code", 0), ("command", ["arbitrary"]),
                            ("result", {"code": "UNKNOWN", "status": "error", "message": "unknown"})):
            write(self.observed, {**value, key: change})
            with self.assertRaises(owner.RepairControlError):
                self.capture()
        write(self.observed, value)
        with self.assertRaises(owner.RepairControlError):
            owner.record_failure_event(self.run_dir, failure_payload(proposed="PLAN_DEFECT", lifecycle="revision_replanning"))
        self.assertEqual(before, owner._control_path(self.run_dir, "FEAT-001").read_bytes())
        self.assertFalse((self.run_dir / "repairs/FEAT-001/replan-failures").exists())

    def test_exact_reviewed_helper_delta_is_diagnostic_and_tampering_is_denied(self):
        from workflow_state import digest
        from workflow_support_revision import _basis as original_basis
        old = read(self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"))
        c = engine._load_coordinator(self.run_dir, "FEAT-001")
        changed = original_basis(self.run_dir, "FEAT-001", c, old)
        path = str(Path(owner.__file__).with_name("repair_replanning.py"))
        before = changed["identities"][path]
        changed["identities"][path] = "f" * 64
        review = self.run_dir / "context/helper-review.json"
        write(review, {"schema": "agentic-sdlc/replan-helper-review-v1", "execution_id": "FEAT-001",
                      "basis_sha256": self.old_basis, "sealed_sha256": self.sealed["sha256"],
                      "files": {path: {"before": before, "after": "f" * 64}},
                      "code_review": "passed", "security_review": "passed",
                      "checks": [{"command": "bounded fixture regression", "outcome": "passed"}]})
        with mock.patch("workflow_support_revision._basis", return_value=changed):
            with self.assertRaises(owner.RepairControlError):
                self.capture(kind="owner-gap")
            event = self.capture(kind="owner-gap", review=review)["event"]
            result = self.charge(event)
            self.assertEqual(result["control"]["feature_dispatches"], 2)
            self.assertEqual(_basis(self.run_dir, "FEAT-001"), self.old_basis)
            saved = read(review)
            write(review, {**saved, "checks": []})
            with self.assertRaises(owner.RepairControlError):
                owner._load_event(self.run_dir, "FEAT-001", event["event_id"])
            write(review, saved)
            self.assertEqual(digest(read(review)), digest(saved))


if __name__ == "__main__":
    unittest.main()
