"""Real-Git TEST continuation; native termination is explicitly synthetic here."""

import copy
import hashlib
import unittest
from pathlib import Path
from unittest import mock

import workflow_execution as engine
import workflow_revision as revision
import workflow_test_obligations as obligations
from test_workflow_source_revision import SourceFixture
from workflow_state import WorkflowError, digest, read, write


class _TestFixture(SourceFixture):
    receiptless_second = False

    def extra_bundle_files(self):
        from test_workflow_execution import git
        path = self.fixture.repo / "tests/fixture.txt"
        path.parent.mkdir()
        path.write_text("original fixture\n")
        git(self.fixture.repo, "add", "-A")
        git(self.fixture.repo, "commit", "-qm", "baseline: test fixture")
        git(self.fixture.repo, "push", "-q", "origin", "main")
        return {}

    def classify(self, kind, component):
        from test_repair_control import failure_payload, localized_diagnosis
        if kind == "SPEC_GAP":
            self.second_environment = self.classify("ENVIRONMENT_DEFECT", "environment-second")
        if self.receiptless_second and component == "environment-second":
            payload = failure_payload(proposed="ENVIRONMENT_DEFECT", component="coordinator-caller",
                                      independent="evidence/independent-cause.json")
            for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                payload[key] = self.env_event[key]
            payload["evidence_digests"] = {"caller_failure": "sha256:" + "6" * 64}
            event = self.repair.record_failure_event(self.run, payload)["event"]
            classification = self.repair.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
            dispatch = self.repair.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                                                     "Correct only the rejected coordinator input.", "evidence/caller-input.json")["attempt"]
            return event, classification, dispatch
        kind = "TEST_DEFECT" if kind == "SPEC_GAP" else kind
        payload = failure_payload(proposed=kind, component=component, independent="evidence/independent-cause.json")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.session):
            event = self.repair.capture_worker_failure(self.run, "SLICE-001", "WAVE-001", "TASK-001",
                                                       self.blocked["receipt_sha256"], payload)["event"]
            diagnosis = localized_diagnosis(event)
            diagnosis.update(execution_id="SLICE-001", result="test_defect" if kind == "TEST_DEFECT" else "environment_defect")
            diagnosis = self.repair.record_diagnosis(self.run, diagnosis)["diagnosis"]
            classification = self.repair.classify_failure(self.run, "SLICE-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
            dispatch = self.repair.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                                                     "Correct the fixture without changing accepted behavior.", "evidence/causal-proof.json")["attempt"]
        return event, classification, dispatch

    def revise(self):
        prepared = revision.prepare_test_revision(self.run, "SLICE-001", self.classification["classification_id"],
                                                  self.dispatch["dispatch_id"], [self.termination], ["tests/fixture.txt"], self.session)
        path = self.integration / "tests/fixture.txt"
        path.write_text("corrected fixture\n")
        review = self.run / "evidence/test-review.json"
        write(review, {"schema": "workflow/test-revision-review-v1", "prepare_sha256": prepared["sha256"],
                       "files": {"tests/fixture.txt": {"before": prepared["test_files"]["tests/fixture.txt"],
                                  "after": {"mode": "100644", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}},
                       "criteria_unchanged": True, "reason": "Correct fixture only; executable value acceptance stays exact."})
        return revision.seal_test_revision(self.run, "SLICE-001", self.dispatch["dispatch_id"], review,
                                           "test: correct fixture", self.session)

    def replacement(self):
        from test_workflow_fixture import replan_future
        from workflow_task_acceptance import policy_path
        original = self.fixture.plan.read_text()
        plan = self.fixture.plan.with_name("SLICE-001.plan.v2.md")
        plan.write_text(original.replace("Plan v1", "Plan v2") + "\n### TASK-002" + original.split("### TASK-001", 1)[1])
        plan.with_suffix(".md.lock").write_text("locked\n")
        policy = read(policy_path(self.fixture.plan))
        replacement = copy.deepcopy(policy["tasks"]["TASK-001"])
        replacement["criteria"][0]["id"] = "replacement-check"
        policy["tasks"]["TASK-002"] = replacement
        write(policy_path(plan), policy)
        replan_future(self.run, "SLICE-001", plan, None, session=self.session)
        return engine.prepare_wave(self.run, "SLICE-001", "WAVE-002")[0]

    def review(self, assignment):
        path = self.run / "context/test-continuation-review.json"
        write(path, {"schema": obligations.REVIEW, "revision_id": self.dispatch["dispatch_id"],
                     "assignment_digest": assignment["assignment_digest"], "basis_upgrade_sha256": None,
                     "basis_followup_review": None, "parents": {
                         dispatch["dispatch_id"]: {"original_criteria": {"core-check": "replacement-check"},
                             "operation_criteria": ["replacement-check"], "reviews": {
                                 "original_environment_operation": "The exact executable value check still observes the candidate.",
                                 "original_oracle": "Unchanged command, environment and execution policy.",
                                 "criteria_preservation": "One original executable check maps one to one."}}
                         for event, dispatch in ((self.env_event, self.env_dispatch), (self.second_environment[0], self.second_environment[2]))
                         if "worker_result" in event["evidence_digests"]}})
        return path

    def finish(self, assignment, *, admit=True):
        from workflow_task_acceptance import produce
        from workflow_worker_results import receipt_path
        native = self.start(assignment)
        (Path(assignment["worktree"]) / "pair.py").write_text("VALUE = 1\n")
        produced = produce(engine.assignment_path(self.run, "SLICE-001", "WAVE-002", "TASK-002"), native)
        self.assertEqual(produced["outcome"], "passed")
        received, termination = self.intake(assignment, "implemented")
        engine.finish_task(self.run, "SLICE-001", "WAVE-002", "TASK-002",
                           receipt_path(assignment, received["attempt"]), "feat: replacement",
                           termination=termination, session_identity=self.session)
        if admit:
            engine.admit_task(self.run, "SLICE-001", "WAVE-002", "TASK-002", termination)
        return termination


class TestObligationTests(unittest.TestCase):
    def setUp(self):
        self.f = _TestFixture()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def publish(self, review):
        f = self.f
        return obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", review, f.session)

    def prepared(self):
        f = self.f
        f.revise()
        assignment = f.replacement()
        return assignment, f.review(assignment)

    def test_real_replacement_completion_preserves_original_and_full_gate_union(self):
        f = self.f
        original = copy.deepcopy(f.blocked)
        assignment, review = self.prepared()
        self.assertTrue(obligations.carried_verification_required(f.run, "SLICE-001", f.env_dispatch["dispatch_id"]))
        with self.assertRaises((OSError, WorkflowError, engine.ExecutionError)):
            self.publish(review)
        self.assertFalse((f.run / "execution/SLICE-001/test-obligations").exists())
        f.finish(assignment)
        before = f.repair._load_control(f.run, "SLICE-001")
        carry = self.publish(review)
        self.assertEqual(self.publish(review), carry)
        args = (f.run, "SLICE-001", f.env_dispatch["dispatch_id"], carry["path"])
        proof = obligations.observe_replacement_verification(*args)
        self.assertFalse(proof["original_task_completed"])
        self.assertTrue(proof["replacement_task_completed"])
        f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded", "evidence/test-seal.json", 1)
        f.repair.complete_remediation(f.run, "SLICE-001", f.second_environment[2]["dispatch_id"], "succeeded", carry["path"], 1)
        f.repair.complete_remediation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], "succeeded", carry["path"], 1)
        after = f.repair._load_control(f.run, "SLICE-001")
        self.assertEqual(after["feature_dispatches"], before["feature_dispatches"])
        self.assertEqual(after["invalidations"], before["invalidations"])
        self.assertIn("implementation", {row["surface"] for row in after["invalidations"]})
        self.assertEqual(obligations.observe_replacement_verification(*args, admitted=proof), proof)
        from workflow_worker_results import receipt_path
        self.assertEqual(read(receipt_path(f.assignment, f.blocked["attempt"])), original)

    def test_missing_carry_cannot_downgrade_inherited_environment_completion(self):
        f = self.f
        assignment, review = self.prepared()
        f.finish(assignment)
        before = (f.run / "repairs/SLICE-001/repair-control.json").read_bytes()
        with self.assertRaises(f.repair.RepairControlError):
            f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded", "evidence/untyped.json", 0)
        self.assertEqual((f.run / "repairs/SLICE-001/repair-control.json").read_bytes(), before)
        self.assertFalse((f.run / "execution/SLICE-001/test-obligations").exists())

    def test_review_must_cover_every_original_criterion(self):
        f = self.f
        assignment, review = self.prepared()
        f.finish(assignment)
        good = read(review)
        bad = copy.deepcopy(good)
        bad["parents"][f.env_dispatch["dispatch_id"]]["original_criteria"] = {}
        write(review, bad)
        with self.assertRaises(engine.ExecutionError):
            self.publish(review)
        write(review, good)
        carry = self.publish(review)
        write(review, bad)
        with self.assertRaises(engine.ExecutionError):
            obligations.observe_replacement_verification(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], carry["path"])

    def test_rehashed_carry_cannot_omit_parent_or_invalidation(self):
        f = self.f
        assignment, review = self.prepared()
        f.finish(assignment)
        carry = self.publish(review)
        path = f.run / carry["path"]
        good = read(path)
        for change in ("parent", "invalidation", "counter", "increased_counter"):
            with self.subTest(change=change):
                bad = copy.deepcopy(good)
                if change == "parent":
                    bad["eligibility"]["origins"] = {}
                    bad["eligibility"]["pending"]["contexts"] = []
                elif change == "invalidation":
                    bad["eligibility"]["invalidation_continuation"]["invalidations"] = []
                    bad["eligibility"]["pending"]["invalidations"] = []
                elif change == "counter":
                    bad["feature_dispatches"] = 0
                else:
                    bad["feature_dispatches"] += 1
                bad["sha256"] = digest({k: v for k, v in bad.items() if k != "sha256"})
                write(path, bad)
                with self.assertRaises(engine.ExecutionError):
                    obligations.observe_test_invalidation_continuation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"])
                write(path, good)

    def test_integrated_replacement_publishes_without_reopening_wave(self):
        import workflow_validation as validation
        f = self.f
        assignment, review = self.prepared()
        f.finish(assignment)
        engine.integrate_wave(f.run, "SLICE-001", "WAVE-002")
        receipt = validation.produce(f.run, "SLICE-001", "WAVE-002", session=f.session)
        self.assertEqual(receipt["outcome"], "passed")
        engine.complete_wave(f.run, "SLICE-001", "WAVE-002", Path(receipt["receipt_path"]))
        coordinator = engine._load_coordinator(f.run, "SLICE-001")
        self.assertEqual(coordinator["status"], "integrated")
        self.assertIsNone(coordinator["active_wave"])
        carry = self.publish(review)
        self.assertEqual(engine._load_coordinator(f.run, "SLICE-001"), coordinator)
        proof = obligations.observe_replacement_verification(
            f.run, "SLICE-001", f.env_dispatch["dispatch_id"], carry["path"])
        self.assertTrue(proof["replacement_task_completed"])

    def test_no_test_revision_does_not_require_carry(self):
        f = self.f
        self.assertFalse(obligations.carried_verification_required(f.run, "SLICE-001", f.env_dispatch["dispatch_id"]))
        self.assertFalse(obligations.carried_verification_required(f.run, "SLICE-999", f.env_dispatch["dispatch_id"]))
        self.assertIsNone(obligations.observe_test_invalidation_continuation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"]))

    def test_completion_requires_admission_and_unchanged_termination(self):
        f = self.f
        assignment, review = self.prepared()
        termination = f.finish(assignment, admit=False)
        with self.assertRaises((OSError, WorkflowError, engine.ExecutionError)):
            self.publish(review)
        engine.admit_task(f.run, "SLICE-001", "WAVE-002", "TASK-002", termination)
        carry = self.publish(review)
        changed = read(termination)
        changed["native_handle"] = "different-native-fixture"
        write(termination, changed)
        with self.assertRaises(engine.ExecutionError):
            obligations.observe_replacement_verification(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], carry["path"])


class CallerParentTests(unittest.TestCase):
    def test_caller_parent_keeps_own_completion_and_all_inherited_gates(self):
        class MixedFixture(_TestFixture):
            receiptless_second = True
        f = MixedFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.revise()
        assignment = f.replacement()
        f.finish(assignment)
        caller_id = f.second_environment[2]["dispatch_id"]
        self.assertFalse(obligations.carried_verification_required(f.run, "SLICE-001", caller_id))
        original = copy.deepcopy(f.blocked)
        before = f.repair._load_control(f.run, "SLICE-001")
        carry = obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", f.review(assignment), f.session)
        self.assertEqual(set(carry["eligibility"]["origins"]), {f.env_dispatch["dispatch_id"]})
        frames = carry["eligibility"]["invalidation_continuation"]["frames"]
        self.assertIn(caller_id, {frame["dispatch_id"] for frame in frames})
        with self.assertRaises(engine.ExecutionError):
            obligations.observe_replacement_verification(f.run, "SLICE-001", caller_id, carry["path"])
        self.assertEqual(f.repair._load_control(f.run, "SLICE-001"), before)
        f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded", "evidence/test-seal.json", 1)
        current = f.repair._load_control(f.run, "SLICE-001")
        self.assertEqual(f.repair._pending_repair(f.run, "SLICE-001", current)[1]["dispatch_id"], caller_id)
        write(f.run / "evidence/caller-original-operation.json", {"status": "passed", "operation": "corrected caller input", "worker_substitution": False})
        f.repair.complete_remediation(f.run, "SLICE-001", caller_id, "succeeded", "evidence/caller-original-operation.json", 1)
        f.repair.complete_remediation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], "succeeded", carry["path"], 1)
        after = f.repair._load_control(f.run, "SLICE-001")
        self.assertEqual(after["feature_dispatches"], before["feature_dispatches"])
        self.assertEqual(after["invalidations"], before["invalidations"])
        from workflow_worker_results import receipt_path
        self.assertEqual(read(receipt_path(f.assignment, f.blocked["attempt"])), original)


if __name__ == "__main__":
    unittest.main()
