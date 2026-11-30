"""Canonical counted repair state; Git/final-proof peer is explicitly isolated."""

import copy
import unittest
from unittest import mock

import test_repair_control as fixture

owner = fixture.repair_control


class CompletedPinAuthorityTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.RepairControlTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.addCleanup(f.doCleanups)
        self.run = f.run_dir
        event = f.record_event(fixture.failure_payload(proposed="PLAN_DEFECT", lifecycle="integrated_wave"))
        diagnosis = fixture.localized_diagnosis(event)
        diagnosis["result"] = "plan_defect"
        diagnosis = owner.record_diagnosis(self.run, diagnosis)["diagnosis"]
        parent = f.classify(event, diagnosis)
        first = owner.begin_remediation(self.run, "FEAT-001", parent["classification_id"], "localized",
            "Preserve the original full validation obligation.", "evidence/parent-first.json")
        owner.complete_remediation(self.run, "FEAT-001", first["attempt"]["dispatch_id"], "failed_same_blocker", "evidence/parent-failed.json")
        retry = fixture.localized_diagnosis(event, created_at="2026-07-28T10:06:00Z")
        retry["result"] = "plan_defect"
        retry["bounded_repair_target"] = "The newly isolated exact command directory, retaining the failed attempt."
        parent = f.classify(event, owner.record_diagnosis(self.run, retry)["diagnosis"])
        self.parent = owner.begin_remediation(self.run, "FEAT-001", parent["classification_id"], "localized",
            "Use the independently confirmed bounded correction.", "evidence/parent-second.json")
        payload = fixture.failure_payload(proposed="TEST_DEFECT", component="literal dependency pin",
            operation="verify frozen input", error_class="frozen-input-drift", source_boundary="incoming check driver",
            independent="The sealed dependency correction leaves one exact incoming literal pin stale.")
        payload["fingerprints"]["basis"] = "sha256:" + "a" * 64
        payload["evidence_digests"]["final_validation_receipt"] = "sha256:" + "f" * 64
        self.event = f.record_event(payload)
        diagnosis = fixture.localized_diagnosis(self.event)
        diagnosis["result"] = "test_defect"
        diagnosis = owner.record_diagnosis(self.run, diagnosis)["diagnosis"]
        self.classification = f.classify(self.event, diagnosis)
        self.charged = owner.begin_remediation(self.run, "FEAT-001", self.classification["classification_id"], "localized",
            "Derive only the proved dependency union and literal pin.", "evidence/pin-cause.json")
        self.dispatch = self.charged["attempt"]["dispatch_id"]
        self.reference = "execution/FEAT-001/validation/receipts/" + "e" * 64 + ".json"
        owner._workflow_engine()

    def authority(self, **kwargs):
        return owner.completed_test_pin_authority(self.run, "FEAT-001", self.classification["classification_id"],
                                                   self.dispatch, "f" * 64, **kwargs)

    def proof(self):
        return {"schema": "workflow/completed-test-pin-qualification-v1", "execution_id": "FEAT-001",
                "dispatch_id": self.dispatch, "parent": self.authority()["parent"], "sealed_sha256": "d" * 64}

    def complete(self):
        return owner.complete_remediation(self.run, "FEAT-001", self.dispatch, "succeeded", self.reference)

    def select_pin(self):
        """Only the Git proof peer is stubbed; selection records use their owning codec."""
        import workflow_completed_test_revision as pin
        from workflow_state import write
        self.pin_directory = pin._directory(self.run, "FEAT-001", self.dispatch)
        prepared = pin._save(self.pin_directory / "prepare.json", {"schema": pin.PIN_PREFIX + "prepare-v1",
            "execution_id": "FEAT-001", "revision_id": self.dispatch,
            "authority": {"classification_id": self.classification["classification_id"]}})
        sealed = pin._save(self.pin_directory / "sealed.json", {"schema": pin.PIN_PREFIX + "sealed-v1",
            "execution_id": "FEAT-001", "revision_id": self.dispatch, "prepare_sha256": prepared["sha256"]})
        self.coordinator_path = pin.engine.coordinator_path(self.run, "FEAT-001")
        write(self.coordinator_path, {pin.HISTORY: [{"revision_id": self.dispatch, "sha256": sealed["sha256"]}]})

    def test_counted_authority_binds_exact_failure_and_parent_two_of_ten(self):
        value = self.authority()
        self.assertEqual(value["parent"]["dispatch_id"], self.parent["attempt"]["dispatch_id"])
        frame = owner._load_suspension(self.run, "FEAT-001", value["parent"]["suspension_id"])
        self.assertEqual(frame["context"]["active_blocker"]["total_attempts"], 2)
        self.assertEqual(frame["context"]["active_blocker"]["attempt_limit"], 10)
        before = {p: p.read_bytes() for p in self.run.rglob("*.json")}
        self.assertEqual(self.authority(require_active=False, parent=value["parent"]), value)
        with self.assertRaises(owner.RepairControlError):
            owner.completed_test_pin_authority(self.run, "FEAT-001", self.classification["classification_id"], self.dispatch, "0" * 64)
        with self.assertRaises(owner.RepairControlError):
            self.authority(parent={**value["parent"], "context_sha256": "0" * 64})
        self.assertEqual(before, {p: p.read_bytes() for p in self.run.rglob("*.json")})

    def test_wrong_route_lifecycle_and_exhaustion_deny(self):
        for change in ({"corrective_mode": "test_revision"}, {"confidence": "probable"}, {"next_recommended_skill": "sdlc-create-plan"}):
            with self.subTest(change=change), mock.patch.object(owner, "_load_classification", return_value={**self.classification, **change}), self.assertRaises(owner.RepairControlError):
                self.authority()
        with mock.patch.object(owner, "_load_event", return_value={**self.event, "execution_lifecycle": "active_task"}), self.assertRaises(owner.RepairControlError):
            self.authority()
        control = owner._load_control(self.run, "FEAT-001")
        with mock.patch.object(owner, "_load_control", return_value={**control, "status": "exhausted"}), self.assertRaises(owner.RepairControlError):
            self.authority()

    def test_missing_or_stale_final_denies_before_completion_writes(self):
        from workflow_state import WorkflowError
        self.select_pin()
        before = {p: p.read_bytes() for p in self.run.rglob("*.json")}
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion", side_effect=WorkflowError("INVALID", "stale final")), self.assertRaises(owner.RepairControlError):
            self.complete()
        self.assertEqual(before, {p: p.read_bytes() for p in self.run.rglob("*.json")})
        self.assertFalse((owner._repair_root(self.run, "FEAT-001") / "completions" / (self.dispatch + ".json")).exists())

    def test_fresh_proof_restores_exact_parent_and_replay_cannot_add_late_proof(self):
        self.select_pin()
        proof = self.proof()
        def verified(*args, admitted=None, historical=False):
            self.assertEqual(args[2:4], (self.dispatch, self.reference))
            if historical:
                self.assertEqual(admitted, proof)
            return copy.deepcopy(proof)
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion", side_effect=verified):
            done = self.complete()
            self.assertEqual(done["control"]["active_blocker"], self.parent["control"]["active_blocker"])
            self.assertEqual(done["control"]["active_blocker"]["total_attempts"], 2)
            self.assertEqual(done["control"]["feature_dispatches"], 3)
            self.assertEqual(done["control"]["invalidations"], self.charged["control"]["invalidations"])
            completion_path = owner._repair_root(self.run, "FEAT-001") / "completions" / (self.dispatch + ".json")
            completion = owner._read_json(completion_path)
            self.assertEqual(completion["completed_test_pin_qualification"], proof)
            resumption = owner._load_resumption(self.run, "FEAT-001", done["control"]["resumptions"][self.dispatch])
            self.assertEqual(resumption["completed_test_pin_qualification"], proof)
            self.assertFalse(self.complete()["updated"])
            del completion["completed_test_pin_qualification"]
            completion["sha256"] = owner._digest({k: v for k, v in completion.items() if k != "sha256"})
            owner._write_json_atomic(completion_path, completion)
            with self.assertRaises(owner.RepairControlError):
                self.complete()

    def test_completion_publication_cut_preserves_one_proof_and_one_parent(self):
        self.select_pin()
        proof = self.proof()
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion", return_value=proof):
            with mock.patch.object(owner, "_commit_resumption", side_effect=RuntimeError("resumption publication cut")), self.assertRaises(RuntimeError):
                self.complete()
            completion_path = owner._repair_root(self.run, "FEAT-001") / "completions" / (self.dispatch + ".json")
            before = completion_path.read_bytes()
            result = self.complete()
            self.assertEqual(completion_path.read_bytes(), before)
            self.assertEqual(result["control"]["active_blocker"]["total_attempts"], 2)

    def test_non_pin_final_test_stays_generic_and_cannot_later_adopt_pin_evidence(self):
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion") as verified:
            result = self.complete()
            verified.assert_not_called()
            self.assertEqual(result["control"]["active_blocker"], self.parent["control"]["active_blocker"])
            self.assertFalse(self.complete()["updated"])
            saved = owner._read_json(owner._repair_root(self.run, "FEAT-001") / "completions" / (self.dispatch + ".json"))
            self.assertNotIn("completed_test_pin_qualification", saved)
            self.select_pin()
            with self.assertRaisesRegex(owner.RepairControlError, "pin proof is missing"):
                self.complete()
            verified.assert_not_called()

    def test_missing_selected_prepare_denies_without_generic_fallback(self):
        self.select_pin()
        (self.pin_directory / "prepare.json").unlink()
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion") as verified:
            with self.assertRaisesRegex(owner.RepairControlError, "owner selection"):
                self.complete()
            verified.assert_not_called()
        self.assertEqual(owner._load_control(self.run, "FEAT-001"), self.charged["control"])

    def test_stale_foreign_and_unselected_projection_intents_cannot_complete(self):
        import workflow_completed_test_revision as pin
        from workflow_state import digest, write
        path = pin._directory(self.run, "FEAT-001", self.dispatch) / "projection-before-intent.json"
        original = {"schema": pin.PIN_PREFIX + "projection-intent-v1", "execution_id": "FEAT-001",
                    "revision_id": self.dispatch, "classification_id": self.classification["classification_id"]}
        for changed in ({"execution_id": "FEAT-999"}, {"revision_id": "f" * 64}, {"classification_id": "e" * 64}):
            value = {**original, **changed}
            write(path, {**value, "sha256": digest(value)})
            with self.subTest(changed=changed), self.assertRaisesRegex(owner.RepairControlError, "owner selection"):
                self.complete()
        write(path, {**original, "sha256": digest(original)})
        # A valid but incomplete intent selects the strict verifier, which denies
        # the absent sealed owner. It cannot route to generic completion.
        with self.assertRaisesRegex(owner.RepairControlError, "exact completed pin seal"):
            self.complete()
        self.assertEqual(owner._load_control(self.run, "FEAT-001"), self.charged["control"])

    def test_saved_pin_proof_survives_deleted_selection_only_as_a_denial(self):
        self.select_pin()
        proof = self.proof()
        with mock.patch("workflow_completed_test_revision.verify_completed_test_pin_completion", return_value=proof):
            self.complete()
        for path in (self.pin_directory / "prepare.json", self.pin_directory / "sealed.json", self.coordinator_path):
            path.unlink()
        with self.assertRaisesRegex(owner.RepairControlError, "exact completed pin seal"):
            self.complete()


if __name__ == "__main__":
    unittest.main()
