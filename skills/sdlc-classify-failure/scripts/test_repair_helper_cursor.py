"""Cursor-consumer tests; producer/source/native authority is tested separately."""
import copy
import hashlib
import json
import unittest
from unittest import mock

import test_repair_control as fixtures

owner = fixtures.repair_control
digest = fixtures.digest
failure_payload = fixtures.failure_payload
revalidation_payload = fixtures.revalidation_payload


class HelperCursorTests(unittest.TestCase):
    setUp = fixtures.RepairControlTests.setUp
    tearDown = fixtures.RepairControlTests.tearDown
    record_event = fixtures.RepairControlTests.record_event
    classify = fixtures.RepairControlTests.classify

    def fixture(self):
        self.fp = {"requirements": digest("2"), "design": digest("3"), "plan": digest("4")}
        for patcher in (
            mock.patch.object(owner, "_current_fingerprints", return_value=self.fp),
            mock.patch.object(owner, "_current_revalidation_commit", return_value="a" * 40),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        event = self.record_event(failure_payload(proposed="TEST_DEFECT", lifecycle="active_task"))
        classification = self.classify(event)
        attempt = owner.begin_remediation(self.run_dir, "FEAT-001", classification["classification_id"],
                                         "localized", "Adopt exact reviewed inputs.", "evidence/original.json")["attempt"]
        old = owner.complete_remediation(self.run_dir, "FEAT-001", attempt["dispatch_id"],
                                         "succeeded", "evidence/original-pass.json")["control"]["revalidation"]
        self.assertEqual([row["surface"] for row in old["required"]][-2:], ["alignment", "commit"])
        self.assertEqual(len(old["required"]), 9)
        for i, row in enumerate(old["required"][:-2]):
            payload = revalidation_payload(self.run_dir, row["surface"], i, commit="a" * 40)
            owner.record_revalidation(self.run_dir, payload)
        old = owner._load_control(self.run_dir, "FEAT-001")["revalidation"]
        self.old_bytes = {p: p.read_bytes() for p in self.run_dir.rglob("revalidations/*.json")}
        self.assertEqual(len(self.old_bytes), 7)
        event = self.record_event(failure_payload(proposed="VALIDATION_DEFECT", component="phase",
            operation="publish canonical phase", error_class="PHASE_STATE_INVALID",
            independent="The phase validator rejects the next checkpoint after successful product gates."))
        classification = self.classify(event)
        attempt = owner.begin_remediation(self.run_dir, "FEAT-001", classification["classification_id"],
            "localized", "Repair exact phase token admission.", "evidence/phase-failure.json")["attempt"]
        self.dispatch = attempt["dispatch_id"]
        self.control = owner._load_control(self.run_dir, "FEAT-001")
        self.proof = {"schema": "consumer-fixture-not-authority", "execution_id": "FEAT-001",
            "repair": {"event_id": event["event_id"], "classification_id": classification["classification_id"],
                       "dispatch_id": self.dispatch},
            "required": old["required"], "integration_commit": "a" * 40,
            "invalidations": self.control["invalidations"], "fingerprints": self.fp,
            "retained_prefix": [{"reference": str(owner._revalidation_path(self.run_dir, "FEAT-001", identity)
                                                   .relative_to(self.run_dir)),
                                 "sha256": hashlib.sha256(owner._revalidation_path(
                                     self.run_dir, "FEAT-001", identity).read_bytes()).hexdigest()}
                                for identity in old["completed_revalidation_ids"]]}
        self.proof_path = owner._repair_root(self.run_dir, "FEAT-001") / "helper-continuations" / (self.dispatch + ".json")
        owner._write_json_atomic(self.proof_path, self.proof)
        self.ref = {"reference": str(self.proof_path.relative_to(self.run_dir)),
                    "sha256": hashlib.sha256(self.proof_path.read_bytes()).hexdigest()}

        def verify(operation, run, execution, reference, *, current=False):
            self.assertEqual(operation, "verify")
            self.assertEqual(execution, "FEAT-001")
            path = run / reference["reference"]
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != reference["sha256"]:
                raise owner.RepairControlError("STATE_TAMPERED", "fixture proof changed")
            value = owner._read_json(path)
            for row in value["retained_prefix"]:
                if hashlib.sha256((run / row["reference"]).read_bytes()).hexdigest() != row["sha256"]:
                    raise owner.RepairControlError("STATE_TAMPERED", "fixture gate changed")
            return value

        patcher = mock.patch.object(owner, "_helper_continuation_call", side_effect=verify)
        patcher.start()
        self.addCleanup(patcher.stop)

    def complete(self, **kwargs):
        return owner.complete_remediation(self.run_dir, "FEAT-001", self.dispatch, "succeeded",
            "evidence/publication-pass.json", 3, **kwargs)

    def gate(self, surface, index=7):
        return owner.record_revalidation(self.run_dir,
            revalidation_payload(self.run_dir, surface, index, commit="a" * 40))

    def test_retains_seven_original_receipts_then_records_only_two_fresh_gates(self):
        self.fixture()
        result = self.complete(helper_continuation=self.ref)
        cursor = result["control"]["revalidation"]
        self.assertEqual(cursor["cursor"], 7)
        self.assertEqual(cursor["completed_revalidation_ids"], [])
        self.assertEqual(cursor["retained_prefix"], self.proof["retained_prefix"])
        self.assertFalse(self.complete()["updated"])
        self.assertEqual(self.gate("alignment")["control"]["revalidation"]["cursor"], 8)
        result = self.gate("commit", 8)
        self.assertEqual(result["control"]["status"], "resolved")
        self.assertEqual(result["control"]["revalidation"]["cursor"], 9)
        self.assertEqual(len(result["control"]["revalidation"]["completed_revalidation_ids"]), 2)
        self.assertEqual(result["control"]["feature_dispatches"], 2)
        self.assertTrue(all(path.read_bytes() == value for path, value in self.old_bytes.items()))

    def test_missing_or_changed_proof_denies_fresh_completion_before_storage(self):
        self.fixture()
        self.proof_path.unlink()
        before = owner._control_path(self.run_dir, "FEAT-001").read_bytes()
        with self.assertRaises(owner.RepairControlError):
            self.complete(helper_continuation=self.ref)
        self.assertEqual(owner._control_path(self.run_dir, "FEAT-001").read_bytes(), before)
        self.assertFalse((owner._repair_root(self.run_dir, "FEAT-001") / "completions" / (self.dispatch + ".json")).exists())

    def test_prepared_proof_cannot_be_silently_omitted(self):
        self.fixture()
        before = owner._control_path(self.run_dir, "FEAT-001").read_bytes()
        with self.assertRaises(owner.RepairControlError):
            self.complete()
        self.assertEqual(owner._control_path(self.run_dir, "FEAT-001").read_bytes(), before)
        self.assertFalse((owner._repair_root(self.run_dir, "FEAT-001") / "completions" / (self.dispatch + ".json")).exists())

    def test_completion_replay_cannot_omit_change_or_remove_admitted_proof(self):
        self.fixture()
        self.complete(helper_continuation=self.ref)
        changed = {**self.ref, "sha256": "0" * 64}
        with self.assertRaises(owner.RepairControlError):
            self.complete(helper_continuation=changed)
        self.proof_path.unlink()
        with self.assertRaises(owner.RepairControlError):
            self.complete()

    def test_cursor_tampering_and_prior_gate_changes_deny_load(self):
        self.fixture()
        self.complete(helper_continuation=self.ref)
        path = owner._control_path(self.run_dir, "FEAT-001")
        original = path.read_bytes()
        for mutation in ("cursor", "prefix", "missing_reference"):
            with self.subTest(mutation=mutation):
                value = json.loads(original)
                if mutation == "cursor":
                    value["revalidation"]["cursor"] = 8
                elif mutation == "prefix":
                    value["revalidation"]["retained_prefix"].pop()
                else:
                    value["revalidation"].pop("helper_continuation")
                owner._write_json_atomic(path, value)
                with self.assertRaises(owner.RepairControlError):
                    owner._load_control(self.run_dir, "FEAT-001")
                path.write_bytes(original)
        retained = self.run_dir / self.proof["retained_prefix"][0]["reference"]
        retained.write_text('{}\n')
        with self.assertRaises(owner.RepairControlError):
            owner._load_control(self.run_dir, "FEAT-001")

    def test_crash_after_immutable_completion_replays_progress_and_charge_once(self):
        self.fixture()
        original = owner._write_json_atomic
        path = owner._control_path(self.run_dir, "FEAT-001")

        def write(target, value):
            if target == path and value.get("status") == "revalidation_required":
                raise RuntimeError("simulated control cut")
            return original(target, value)

        with mock.patch.object(owner, "_write_json_atomic", side_effect=write), self.assertRaisesRegex(RuntimeError, "control cut"):
            self.complete(helper_continuation=self.ref)
        result = self.complete()
        self.assertEqual(result["control"]["revalidation"]["cursor"], 7)
        self.assertEqual(result["control"]["active_blocker"]["active_seconds"], 3)
        self.assertFalse(self.complete()["updated"])

    def test_later_failure_archives_carried_prefix_and_new_receipt_without_rewrite(self):
        self.fixture()
        self.complete(helper_continuation=self.ref)
        self.gate("alignment")
        before = copy.deepcopy(owner._load_control(self.run_dir, "FEAT-001")["revalidation"])
        self.record_event(failure_payload(proposed="VALIDATION_DEFECT", component="separate-validator",
            independent="A later distinct validator fails after the admitted continuation."))
        archives = [owner._read_json(p) for p in (owner._repair_root(self.run_dir, "FEAT-001") / "cursor-archives").glob("*.json")]
        self.assertTrue(any(row["previous"] == before for row in archives))
        self.assertEqual(before["cursor"], 8)
        self.assertEqual(len(before["retained_prefix"]), 7)
        self.assertEqual(len(before["completed_revalidation_ids"]), 1)

    def test_route_refresh_validates_historical_prefix_then_resets_changed_routes(self):
        self.fixture()
        cursor = self.complete(helper_continuation=self.ref)["control"]["revalidation"]
        with mock.patch.dict(owner.REVALIDATION_ROUTES, {"alignment": "new-align-owner"}):
            result = owner.refresh_revalidation_routes(self.run_dir, "FEAT-001", cursor["cursor_id"], "evidence/routes.json")
            fresh = result["control"]["revalidation"]
            self.assertEqual(fresh["cursor"], 0)
            self.assertNotIn("retained_prefix", fresh)
            self.assertFalse(owner.refresh_revalidation_routes(self.run_dir, "FEAT-001", cursor["cursor_id"],
                                                              "evidence/routes.json")["updated"])
            self.proof_path.unlink()
            with self.assertRaises(owner.RepairControlError):
                owner.refresh_revalidation_routes(self.run_dir, "FEAT-001", cursor["cursor_id"], "evidence/routes.json")

    def test_out_of_order_gate_keeps_prefix_and_cannot_overwrite_old_pass(self):
        self.fixture()
        self.complete(helper_continuation=self.ref)
        before = owner._control_path(self.run_dir, "FEAT-001").read_bytes()
        with self.assertRaises(owner.RepairControlError) as error:
            self.gate("commit", 8)
        self.assertEqual(error.exception.code, "REVALIDATION_OUT_OF_ORDER")
        self.assertEqual(owner._control_path(self.run_dir, "FEAT-001").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
