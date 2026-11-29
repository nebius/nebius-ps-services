#!/usr/bin/env python3
"""Source revision authority and inherited completion boundary tests."""

from __future__ import annotations

import copy
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from test_repair_control import failure_payload, localized_diagnosis, repair_control as owner


class SourceRepairCases(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.run = self.root / "run"
        # Synthetic classifier records; actual worker provenance is exercised by
        # the Worktree source-revision real-Git suite.
        for patcher in (
            mock.patch.object(owner, "_validate_worker_failure"),
            mock.patch.object(owner, "_failure_transition_lock", side_effect=lambda run, execution, **_: owner._transition_lock(run, execution)),
            mock.patch.object(owner, "_carried_verification_required", return_value=False),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, kind="SPEC_GAP", *, diagnosis=True, charged=True, lifecycle="active_task", name="source", worker_receipt=True):
        payload = failure_payload(proposed=kind, lifecycle=lifecycle, component=name,
                                  independent="evidence/independent-cause.json")
        payload["phase"] = "sdlc-implement-plan"
        payload["fingerprints"]["basis"] = "sha256:" + "9" * 64
        if worker_receipt:
            payload["evidence_digests"]["worker_result"] = "sha256:" + "5" * 64
        event = owner.record_failure_event(self.run, payload)["event"]
        diagnosed = None
        if diagnosis:
            value = localized_diagnosis(event)
            value["result"] = {"SPEC_GAP": "spec_gap", "ENVIRONMENT_DEFECT": "environment_defect",
                               "VALIDATION_DEFECT": "validation_defect"}[kind]
            diagnosed = owner.record_diagnosis(self.run, value)["diagnosis"]
        classification = owner.classify_failure(
            self.run, "FEAT-001", event["event_id"], diagnosed["diagnosis_id"] if diagnosed else None,
        )["classification"]
        attempt = None
        if charged:
            attempt = owner.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
                                             "localized", "A bounded source correction resolves this cause.",
                                             "evidence/source-cause.json")["attempt"]
        return event, classification, attempt

    def authority(self, classification, attempt, **kwargs):
        return owner.prepared_source_authority(self.run, "FEAT-001", classification["classification_id"],
                                               attempt["dispatch_id"] if attempt else "0" * 64, **kwargs)

    def snapshot(self):
        return {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}

    def test_source_authority_requires_proven_charged_spec_and_preserves_bytes(self):
        event, classification, attempt = self.create()
        before = self.snapshot()
        proof = self.authority(classification, attempt)
        self.assertEqual(proof["event_id"], event["event_id"])
        self.assertEqual(proof["worker_result_receipt_sha256"], "5" * 64)
        self.assertEqual(proof["fingerprints"], event["fingerprints"])
        self.assertEqual(before, self.snapshot())

    def test_source_authority_denies_missing_diagnosis_charge_and_wrong_owner(self):
        for options in ({"diagnosis": False}, {"charged": False}, {"kind": "VALIDATION_DEFECT"},
                        {"lifecycle": "waves_completed"}):
            with self.subTest(options=options):
                self.run = self.root / ("run-" + str(len(list(self.root.iterdir()))))
                _, classification, attempt = self.create(**options)
                with self.assertRaises((owner.RepairControlError, OSError)):
                    self.authority(classification, attempt)

    def test_source_authority_denies_suspended_effects_but_keeps_historical_reader(self):
        _, classification, attempt = self.create()
        self.create("VALIDATION_DEFECT", name="helper")
        with self.assertRaises(owner.RepairControlError):
            self.authority(classification, attempt)
        self.assertEqual(self.authority(classification, attempt, require_active=False)["dispatch_id"], attempt["dispatch_id"])

    def test_source_authority_denies_wrong_route_receipt_and_tampering(self):
        _, classification, attempt = self.create()
        for changed in ({"corrective_mode": "design_revision"}, {"next_recommended_skill": "sdlc-tdd"},
                        {"confidence": "probable"}):
            with self.subTest(changed=changed), mock.patch.object(owner, "_load_classification", return_value={**classification, **changed}):
                with self.assertRaises(owner.RepairControlError):
                    self.authority(classification, attempt, require_active=False)
        path = owner._repair_root(self.run, "FEAT-001") / "dispatches" / (attempt["dispatch_id"] + ".json")
        original = path.read_bytes()
        value = owner._read_json(path)
        value["event_id"] = "6" * 64
        owner._write_json_atomic(path, value)
        with self.assertRaises(owner.RepairControlError):
            self.authority(classification, attempt, require_active=False)
        path.write_bytes(original)
        event = owner._load_event(self.run, "FEAT-001", classification["event_id"])
        event["evidence_digests"].pop("worker_result")
        with mock.patch.object(owner, "_load_event", return_value=event), self.assertRaises(owner.RepairControlError):
            self.authority(classification, attempt, require_active=False)

    def test_pending_environment_contract_preserves_exact_lineage_and_records(self):
        event, classification, attempt = self.create("ENVIRONMENT_DEFECT", name="dependency")
        self.create(name="source")
        self.create("VALIDATION_DEFECT", name="helper")
        before = self.snapshot()
        proof = owner.pending_verification_obligations(self.run, "FEAT-001")
        self.assertEqual(len(proof["suspension_chain"]), 2)
        self.assertEqual(len(proof["contexts"]), 1)
        row = proof["contexts"][0]
        self.assertEqual(row["event"], event)
        self.assertEqual(row["classification"], classification)
        self.assertEqual(row["dispatch"], attempt)
        self.assertTrue(row["verification_contract"]["requires_normal_task_completion"])
        self.assertEqual(row["worker_result_receipt_sha256"], "5" * 64)
        self.assertEqual(before, self.snapshot())

    def test_pending_reader_retains_caller_parent_without_inventing_worker_obligation(self):
        caller, _, caller_attempt = self.create("ENVIRONMENT_DEFECT", name="coordinator-caller",
                                                worker_receipt=False, diagnosis=False)
        worker, _, worker_attempt = self.create("ENVIRONMENT_DEFECT", name="worker")
        self.create(name="source")
        before = self.snapshot()
        proof = owner.pending_verification_obligations(self.run, "FEAT-001")
        self.assertEqual(len(proof["suspension_chain"]), 2)
        self.assertEqual([row["dispatch"]["dispatch_id"] for row in proof["contexts"]],
                         [worker_attempt["dispatch_id"]])
        frame = owner._load_suspension(self.run, "FEAT-001", proof["suspension_chain"][0])
        self.assertEqual(frame["dispatch_id"], caller_attempt["dispatch_id"])
        self.assertEqual(frame["context"]["current_event_id"], caller["event_id"])
        self.assertTrue(all(row in proof["invalidations"] for row in frame["invalidations"]))
        self.assertEqual(before, self.snapshot())
        original = owner._load_event
        for bad in (None, "", "not-a-receipt"):
            def observed(run, execution, identity):
                value = original(run, execution, identity)
                return {**value, "evidence_digests": {**value["evidence_digests"], "worker_result": bad}} if identity == worker["event_id"] else value
            with self.subTest(bad=bad), mock.patch.object(owner, "_load_event", side_effect=observed):
                with self.assertRaises(owner.RepairControlError):
                    owner.pending_verification_obligations(self.run, "FEAT-001")
        self.assertEqual(before, self.snapshot())

    def test_pending_reader_rejects_reordered_foreign_lineage_and_control_race(self):
        self.create("ENVIRONMENT_DEFECT", name="dependency")
        self.create(name="source")
        self.create("VALIDATION_DEFECT", name="helper")
        path = owner._control_path(self.run, "FEAT-001")
        original = owner._read_json(path)
        changed = copy.deepcopy(original)
        changed["suspended_repairs"].reverse()
        owner._write_json_atomic(path, changed)
        with self.assertRaises(owner.RepairControlError):
            owner.pending_verification_obligations(self.run, "FEAT-001")
        owner._write_json_atomic(path, original)
        original_read = owner._read_json
        count = 0

        def drifting_read(candidate):
            nonlocal count
            value = original_read(candidate)
            if candidate == path:
                count += 1
                if count > 1:
                    value["updated_at"] = "2026-07-28T12:00:00Z"
            return value

        with mock.patch.object(owner, "_read_json", side_effect=drifting_read), self.assertRaises(owner.RepairControlError):
            owner.pending_verification_obligations(self.run, "FEAT-001")

    def test_pending_reader_excludes_completed_and_non_environment_obligations(self):
        self.create()
        self.assertEqual(owner.pending_verification_obligations(self.run, "FEAT-001")["contexts"], [])
        self.run = self.root / "completed"
        _, _, attempt = self.create("ENVIRONMENT_DEFECT")
        owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", "evidence/task-finished.json")
        self.assertEqual(owner.pending_verification_obligations(self.run, "FEAT-001")["contexts"], [])

    def test_carried_environment_cannot_complete_with_only_a_prose_reference(self):
        _, _, attempt = self.create("ENVIRONMENT_DEFECT")
        before = self.snapshot()
        with mock.patch.object(owner, "_carried_verification_required", return_value=True, create=True), \
                mock.patch.object(owner, "_verify_replacement_verification", create=True,
                                  side_effect=owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "replacement incomplete")):
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded",
                                           "evidence/explanatory-note.json")
        self.assertEqual(before, self.snapshot())

    def test_carried_completion_persists_proof_and_revalidates_resumption_replay(self):
        self.create(name="spec-parent")
        _, _, attempt = self.create("ENVIRONMENT_DEFECT", name="dependency-child")
        proof = {"schema": "workflow/source-replacement-verification-v1", "dispatch_id": attempt["dispatch_id"]}
        reference = "evidence/replacement-verification.json"
        with mock.patch.object(owner, "_carried_verification_required", return_value=True, create=True), \
                mock.patch.object(owner, "_verify_replacement_verification", return_value=proof, create=True) as verify:
            result = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 3)
            self.assertIn("resumed_dispatch_id", result)
            path = owner._repair_root(self.run, "FEAT-001") / "completions" / (attempt["dispatch_id"] + ".json")
            self.assertEqual(owner._read_json(path)["replacement_verification"], proof)
            replay = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 3)
            self.assertFalse(replay["updated"])
            self.assertEqual(verify.call_args.kwargs["admitted"], proof)
            before = self.snapshot()
            verify.side_effect = owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "replacement drift")
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 3)
            self.assertEqual(before, self.snapshot())

    def test_carried_completion_rejects_missing_inventory_and_changed_frozen_proof(self):
        _, _, attempt = self.create("ENVIRONMENT_DEFECT")
        proof = {"schema": "workflow/source-replacement-verification-v1", "dispatch_id": attempt["dispatch_id"]}
        reference = "evidence/replacement-verification.json"
        with mock.patch.object(owner, "_carried_verification_required", return_value=True, create=True), \
                mock.patch.object(owner, "_verify_replacement_verification", return_value=proof, create=True):
            owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference)
        before = self.snapshot()
        with mock.patch.object(owner, "_carried_verification_required", return_value=False, create=True):
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference)
        self.assertEqual(before, self.snapshot())
        path = owner._repair_root(self.run, "FEAT-001") / "completions" / (attempt["dispatch_id"] + ".json")
        altered = owner._read_json(path)
        altered["replacement_verification"]["dispatch_id"] = "0" * 64
        owner._write_json_atomic(path, altered)
        with mock.patch.object(owner, "_carried_verification_required", return_value=True, create=True), \
                mock.patch.object(owner, "_verify_replacement_verification", create=True) as verify:
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference)
            verify.assert_not_called()

        path.unlink()
        with mock.patch.object(owner, "_carried_verification_required", return_value=True), \
                mock.patch.object(owner, "_verify_replacement_verification") as verify:
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference)
            verify.assert_not_called()

    def test_carried_completion_crash_replay_counts_once_and_reuses_exact_proof(self):
        _, _, attempt = self.create("ENVIRONMENT_DEFECT")
        proof = {"schema": "workflow/source-replacement-verification-v1", "dispatch_id": attempt["dispatch_id"]}
        reference = "evidence/replacement-verification.json"
        control_path = owner._control_path(self.run, "FEAT-001")
        before = control_path.read_bytes()
        original_write = owner._write_json_atomic

        def interrupted(path, value):
            if path == control_path:
                raise OSError("injected completion publication cut")
            return original_write(path, value)

        with mock.patch.object(owner, "_carried_verification_required", return_value=True), \
                mock.patch.object(owner, "_verify_replacement_verification", return_value=proof) as verify:
            with mock.patch.object(owner, "_write_json_atomic", side_effect=interrupted), self.assertRaises(OSError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 7)
            self.assertEqual(before, control_path.read_bytes())
            result = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 7)
            self.assertEqual(verify.call_args.kwargs["admitted"], proof)
            self.assertEqual(result["control"]["feature_dispatches"], 1)
            self.assertEqual(result["control"]["active_blocker"]["active_seconds"], 7)
            replay = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", reference, 7)
            self.assertFalse(replay["updated"])
            self.assertEqual(replay["control"]["active_blocker"]["active_seconds"], 7)

    def test_source_obligation_projection_and_completion_are_storage_bounded(self):
        _, _, attempt = self.create("ENVIRONMENT_DEFECT")
        before = self.snapshot()
        with mock.patch.object(owner, "MAX_REPAIR_RECORD_BYTES", 64), self.assertRaises(owner.RepairControlError):
            owner.pending_verification_obligations(self.run, "FEAT-001")
        self.assertEqual(before, self.snapshot())
        proof = {"schema": "workflow/source-replacement-verification-v1", "payload": "x" * 1000}
        with mock.patch.object(owner, "_carried_verification_required", return_value=True), \
                mock.patch.object(owner, "_verify_replacement_verification", return_value=proof), \
                mock.patch.object(owner, "MAX_REPAIR_RECORD_BYTES", 900):
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded",
                                           "evidence/replacement-verification.json")
        self.assertEqual(before, self.snapshot())

    def test_sealed_source_retains_broader_design_through_every_ancestor_and_cursor(self):
        _, _, original = self.create("ENVIRONMENT_DEFECT", name="original")
        _, _, middle = self.create("VALIDATION_DEFECT", name="middle")
        _, _, source = self.create(name="source")
        control = owner._load_control(self.run, "FEAT-001")
        frozen = copy.deepcopy(control["invalidations"])
        proofs = {attempt["dispatch_id"]: {
            "schema": "workflow/source-invalidation-continuation-v1",
            "parent_dispatch_id": attempt["dispatch_id"], "invalidations": frozen,
            "source_revision_id": "a" * 64,
        } for attempt in (original, middle)}

        def source_reader(action, _run, _execution, dispatch, **_kwargs):
            self.assertEqual(action, "observe_source_invalidation_continuation")
            return proofs.get(dispatch)

        with mock.patch.object(owner, "_source_obligation_call", side_effect=source_reader):
            result = owner.complete_remediation(self.run, "FEAT-001", source["dispatch_id"], "succeeded", "evidence/source-sealed.json")
            self.assertEqual(result["resumed_dispatch_id"], middle["dispatch_id"])
            self.assertEqual(result["control"]["invalidations"], frozen)
            owner.complete_remediation(self.run, "FEAT-001", middle["dispatch_id"], "succeeded", "evidence/middle-verified.json")
            final = owner.complete_remediation(self.run, "FEAT-001", original["dispatch_id"], "succeeded", "evidence/original-verified.json")
            self.assertEqual(final["control"]["invalidations"], frozen)
            cursor = final["control"]["revalidation"]
            self.assertEqual(cursor["required"][0]["surface"], "design")
            self.assertEqual(cursor["source_continuation"], proofs[original["dispatch_id"]])
            owner._verify_revalidation_authority(self.run, final["control"], cursor, require_current_gate=False)
            stale = copy.deepcopy(final["control"])
            stale_cursor = stale["revalidation"]
            stale_cursor["required"][0]["next_recommended_skill"] = "retired-design-route"
            stale_cursor["cursor_id"] = owner._digest({key: stale_cursor[key] for key in (
                "schema", "classification_id", "repair_dispatch_id", "required", "source_continuation",
            )})
            owner._write_json_atomic(owner._control_path(self.run, "FEAT-001"), stale)
            refreshed = owner.refresh_revalidation_routes(self.run, "FEAT-001", stale_cursor["cursor_id"],
                                                         "evidence/route-owner-correction.json")["control"]
            self.assertEqual(refreshed["revalidation"]["source_continuation"], proofs[original["dispatch_id"]])
            self.assertEqual(refreshed["revalidation"]["required"][0], {
                "surface": "design", "next_recommended_skill": owner.REVALIDATION_ROUTES["design"],
            })
            # Replay the first completed child after both later restorations.
            self.assertFalse(owner.complete_remediation(self.run, "FEAT-001", source["dispatch_id"], "succeeded",
                                                       "evidence/source-sealed.json")["updated"])
            changed = copy.deepcopy(final["control"])
            changed["revalidation"].pop("source_continuation")
            with self.assertRaises(owner.RepairControlError):
                owner._verify_revalidation_authority(self.run, changed, changed["revalidation"], require_current_gate=False)
        with mock.patch.object(owner, "_source_obligation_call", return_value=None):
            with self.assertRaises(owner.RepairControlError):
                owner._load_control(self.run, "FEAT-001")

    def test_broader_source_resumption_without_exact_proof_denies_before_completion_write(self):
        self.create("ENVIRONMENT_DEFECT", name="original")
        _, _, source = self.create(name="source")
        before = self.snapshot()
        with mock.patch.object(owner, "_source_obligation_call", return_value=None):
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(self.run, "FEAT-001", source["dispatch_id"], "succeeded", "evidence/source-sealed.json")
        self.assertEqual(before, self.snapshot())

    def test_unrelated_validation_completion_does_not_consume_partial_source_inventory(self):
        _, _, attempt = self.create("VALIDATION_DEFECT")
        with mock.patch.object(owner, "_carried_verification_required", side_effect=AssertionError("unrelated inventory queried")) as inventory:
            result = owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", "evidence/validator-fixed.json")
            self.assertEqual(result["attempt"]["result"], "succeeded")
            inventory.assert_not_called()

    def test_non_environment_completion_denies_unexpected_saved_carry_proof(self):
        _, _, attempt = self.create("VALIDATION_DEFECT")
        path = owner._repair_root(self.run, "FEAT-001") / "completions" / (attempt["dispatch_id"] + ".json")
        owner._write_json_atomic(path, {"replacement_verification": {"schema": "workflow/source-replacement-verification-v1"}})
        with self.assertRaises(owner.RepairControlError):
            owner.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "succeeded", "evidence/validator-fixed.json")


if __name__ == "__main__":
    unittest.main()
