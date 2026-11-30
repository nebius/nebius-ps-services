"""Real-Git typed intake; native identities and termination are test fixtures."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import workflow_execution as engine
import workflow_impact as impact
import workflow_support_revision as support
from workflow_state import read, write
import test_workflow_support_revision as revisions
from test_repair_control import failure_payload, localized_diagnosis, validation_diagnosis


class ReviewedStoppedTests(unittest.TestCase):
    def fixture(self, *, parents=0, instruction=False):
        case = revisions.SupportRevisionTests()
        self.addCleanup(case.doCleanups)
        fx = case.fixture(instruction=instruction)
        f, assignment, receipt, *_ = fx
        patch = mock.patch("workflow_transition.runtime_session_identity", return_value=f.session)
        patch.start()
        self.addCleanup(patch.stop)
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        with mock.patch.object(impact, "_identity_files", return_value=old["identities"]):
            for number in range(parents):
                event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                    read(receipt)["receipt_sha256"], self.payload(f"independent-prior-{number}"))["event"]
                classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
                owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                    f"Repair prior independent boundary {number}.", f"evidence/prior-{number}.json")
        return fx

    def payload(self, component="missing-stopped-owner"):
        payload = failure_payload(proposed="VALIDATION_DEFECT", component=component,
            independent="Owner intake rejects otherwise unchanged stopped evidence independently of the product cause.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        return payload

    def capture(self, fx, payload=None):
        f, _, receipt, _, review, *_ = fx
        return owner.capture_reviewed_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], payload or self.payload(), review)

    def dispatch(self, fx, event):
        run = fx[0].run_dir
        diagnosis = owner.record_diagnosis(run, validation_diagnosis(event))["diagnosis"]
        classification = owner.classify_failure(run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        return owner.begin_remediation(run, "FEAT-001", classification["classification_id"], "localized",
            "Qualify the exact reviewed helper correction without changing product acceptance.", "evidence/owner-proof.json")

    def test_fifth_child_counts_once_adopts_helpers_and_retains_every_parent(self):
        fx = self.fixture(parents=4, instruction=True)
        f, assignment, receipt, termination, review, *_ = fx
        before = owner._load_control(f.run_dir, "FEAT-001")
        snapshot = assignment.copy(), receipt.read_bytes()
        result = self.capture(fx)
        event = result["event"]
        self.assertEqual(len(result["control"]["suspended_repairs"]), 5)
        self.assertEqual(result["control"]["suspended_repairs"][:-1], before["suspended_repairs"])
        self.assertEqual(self.capture(fx)["event"], event)
        attempt = self.dispatch(fx, event)["attempt"]
        self.assertEqual(attempt["ordinal"], 1)
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001")["feature_dispatches"], 6)
        self.assertEqual(self.dispatch(fx, event)["attempt"], attempt)
        from workflow_objectives import session_hash
        adopted = support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review,
            termination, session_hash("fresh-reviewed-stopped-worker"), f.session)
        self.assertIn("launch", adopted)
        self.assertEqual(receipt.read_bytes(), snapshot[1])
        self.assertNotEqual(adopted["basis_sha256"], snapshot[0]["basis_sha256"])
        self.assertEqual(owner._load_event(f.run_dir, "FEAT-001", event["event_id"]), event)
        self.assertEqual(self.capture(fx)["event"], event)  # historical replay grants no claim

    def test_untyped_alias_unknown_and_oversized_input_never_publish(self):
        fx = self.fixture()
        f = fx[0]
        before = {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")}
        for payload in ({**self.payload(), "ignored_extra": "harmless ignored field"},
                        {**self.payload(), "observed": " " * 65536 + "observation"},
                        {**self.payload(), "stopped_failure": {"kind": "reviewed-helper", "sha256": "0" * 64}}):
            with self.subTest(keys=sorted(payload)), self.assertRaises(owner.RepairControlError):
                self.capture(fx, payload)
        self.assertEqual(before, {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")})
        event = self.capture(fx)["event"]
        with self.assertRaisesRegex(owner.RepairControlError, "typed capture"):
            owner.record_failure_event(f.run_dir, event)
        with self.assertRaises(owner.RepairControlError):
            owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                read(fx[2])["receipt_sha256"], event)
        proof = owner._stopped_call("historical", f.run_dir, event)
        self.assertNotIn("input", proof)

    def test_candidate_and_review_drift_deny_live_classification_and_dispatch(self):
        fx = self.fixture()
        f, assignment, _, _, review, *_ = fx
        event = self.capture(fx)["event"]
        target = Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]
        original = target.read_bytes()
        target.write_bytes(original + b"\n# changed candidate\n")
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])
        target.write_bytes(original)
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
        saved_review = read(review)
        changed_review = copy.deepcopy(saved_review)
        changed_review["checks"] = [{"command": "different evidence", "outcome": "passed"}]
        write(review, changed_review)
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                "The changed review cannot reuse admission.", "evidence/changed-review.json")
        write(review, saved_review)
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001")["feature_dispatches"], 1)

    def test_crash_after_control_before_journal_replays_without_recharge(self):
        self.assert_crash_replay("journal")

    def test_crash_after_proof_before_event_replays_without_recharge(self):
        self.assert_crash_replay("proof")

    def test_crash_after_event_before_control_replays_without_recharge(self):
        self.assert_crash_replay("control")

    def assert_crash_replay(self, boundary):
        fx = self.fixture()
        f = fx[0]
        journal = owner._append_journal
        original_store, original_write = owner._store_immutable, owner._write_json_atomic
        def interrupt_journal(run, execution, action, *args, **kwargs):
            if action == "failure-recorded":
                raise OSError("synthetic interruption before journal")
            return journal(run, execution, action, *args, **kwargs)
        def interrupt_store(path, value, label):
            result = original_store(path, value, label)
            if label == "stopped failure proof":
                raise OSError("synthetic interruption after proof")
            return result
        def interrupt_control(path, value):
            if path == owner._control_path(f.run_dir, "FEAT-001"):
                raise OSError("synthetic interruption before control")
            return original_write(path, value)
        name, effect = {"journal": ("_append_journal", interrupt_journal),
                        "proof": ("_store_immutable", interrupt_store),
                        "control": ("_write_json_atomic", interrupt_control)}[boundary]
        with mock.patch.object(owner, name, side_effect=effect):
            with self.assertRaises(owner.RepairControlError):
                self.capture(fx)
        state = owner._load_control(f.run_dir, "FEAT-001")
        replay = self.capture(fx)
        if boundary == "journal":
            self.assertEqual(replay["control"], state)
            self.assertFalse(replay["created"])
        self.assertEqual(replay["control"]["feature_dispatches"], state["feature_dispatches"])
        self.assertEqual(self.capture(fx)["control"], replay["control"])
        lines = owner._journal_path(f.run_dir, "FEAT-001").read_text().splitlines()
        records = [json.loads(line) for line in lines]
        self.assertEqual(sum(record.get("event_id") == replay["event"]["event_id"]
                             and record.get("event") == "failure-recorded" for record in records), 1)

    def test_wrong_cause_and_pending_same_issue_deny_before_publication(self):
        fx = self.fixture()
        f = fx[0]
        for proposed in ("TEST_DEFECT", "IMPLEMENTATION_DEFECT", "POLICY_BLOCK"):
            with self.subTest(proposed=proposed), self.assertRaises(owner.RepairControlError):
                self.capture(fx, {**self.payload(), "proposed_classification": proposed})
        event = self.capture(fx)["event"]
        self.dispatch(fx, event)
        before = {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")}
        with self.assertRaisesRegex(owner.RepairControlError, "pending same issue"):
            self.capture(fx, {**self.payload(), "observed": "A changed description must not replace a pending dispatch."})
        self.assertEqual(before, {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")})


class CandidateStoppedTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_candidate_tests import candidate_fixture
        fx = candidate_fixture(self)
        patch = mock.patch("workflow_transition.runtime_session_identity", return_value=fx[0].session)
        patch.start()
        self.addCleanup(patch.stop)
        return fx

    def payload(self, proposed="TEST_DEFECT", component="candidate-test-setup"):
        value = failure_payload(proposed=proposed, component=component,
            independent="The introduced test setup fails independently of the pending production behavior.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            value.pop(key)
        return value

    def capture(self, fx):
        f, _, receipt, _, files = fx
        return owner.capture_candidate_test_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], self.payload(), files)

    def diagnosis(self, fx, event, *, files=None):
        value = localized_diagnosis(event)
        value.update(result="test_defect", affected_files=fx[4] if files is None else files,
                     bounded_repair_target="Only the independently proven candidate test setup.",
                     required_regression_test="Run the original unchanged oracle and the affected test boundary.")
        return owner.record_diagnosis(fx[0].run_dir, value)["diagnosis"]

    def test_real_classifier_chain_authorizes_fresh_test_only_recovery_and_parent_restoration(self):
        from workflow_objectives import session_hash
        import workflow_reconcile as reconcile
        fx = self.fixture()
        f, assignment, receipt, termination, files = fx
        parent_event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], self.payload("IMPLEMENTATION_DEFECT", "pending-product"))["event"]
        parent_class = owner.classify_failure(f.run_dir, "FEAT-001", parent_event["event_id"])["classification"]
        parent = owner.begin_remediation(f.run_dir, "FEAT-001", parent_class["classification_id"], "localized",
            "Repair the original product invariant.", "evidence/production-cause.json")["attempt"]
        event = self.capture(fx)["event"]
        diagnosis = self.diagnosis(fx, event)
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "candidate_test_repair")
        self.assertEqual(classification["next_recommended_skill"], "sdlc-tdd")
        self.assertNotIn("plan", classification["invalidates"])
        self.assertNotIn("execution_preparation", classification["invalidates"])
        child = owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
            "Correct only the diagnosed candidate test setup.", "evidence/test-cause.json")["attempt"]
        authority = owner.worker_recovery_authority(f.run_dir, "FEAT-001", read(receipt)["receipt_sha256"],
                                                     assignment["base_head"])
        self.assertEqual(sorted(authority["candidate_test"]["files"]), sorted(files))
        reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination,
            f.session, session_hash("fresh-candidate-test-worker"))
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-candidate-test-worker",
            Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        worker = Path(assignment["worktree"])
        for name in files:
            (worker / name).write_text("def test_corrected_setup():\n    assert 1 == 1\n")
        engine.heartbeat_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", assignment["assignment_digest"],
            "implementing", "fresh-candidate-test-worker", Path(assignment["scope_cwd"]))
        self.assertEqual(reconcile.observe_worker_repair(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                         ["repair_authority"], authority)
        # A synthetic passing source-repair reference qualifies state restoration,
        # not a native worker or product oracle result in this disposable fixture.
        result = owner.complete_remediation(f.run_dir, "FEAT-001", child["dispatch_id"], "succeeded",
                                             "evidence/synthetic-test-verification.json")["control"]
        self.assertEqual(result["current_event_id"], parent["event_id"])
        self.assertEqual(result["active_blocker"]["attempts"], [parent])
        self.assertEqual(result["feature_dispatches"], 2)
        self.assertFalse(result["suspended_repairs"])

    def test_candidate_diagnosis_requires_exact_files_and_unchanged_live_proof(self):
        fx = self.fixture()
        f, assignment, _, _, files = fx
        event = self.capture(fx)["event"]
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])
        wrong = self.diagnosis(fx, event, files=[files[0]])
        with self.assertRaisesRegex(owner.RepairControlError, "exactly the admitted"):
            owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], wrong["diagnosis_id"])
        correct = self.diagnosis(fx, event)
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], correct["diagnosis_id"])["classification"]
        target = Path(assignment["worktree"]) / files[1]
        target.write_text("def test_changed_after_intake():\n    assert True\n")
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
                "This stale candidate cannot receive repair authority.", "evidence/stale.json")
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001")["feature_dispatches"], 0)

    def test_frozen_baseline_test_route_is_not_converted_without_typed_candidate_proof(self):
        fx = self.fixture()
        f, _, receipt, _, _ = fx
        event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            read(receipt)["receipt_sha256"], self.payload())["event"]
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "test_revision")
        owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
            "The baseline route still needs its guarded revision.", "evidence/baseline.json")
        with self.assertRaises(owner.RepairControlError):
            owner.worker_recovery_authority(f.run_dir, "FEAT-001", read(receipt)["receipt_sha256"], fx[1]["base_head"])


if __name__ == "__main__":
    unittest.main()
