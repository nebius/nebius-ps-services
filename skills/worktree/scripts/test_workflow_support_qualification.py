"""Failed helper qualification with real Git and synthetic native observations."""

from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current

import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_support_revision as support
from workflow_state import digest, read, write
import test_workflow_support_revision as revisions


class SupportQualificationTests(unittest.TestCase):
    def fixture(self):
        case = revisions.SupportRevisionTests()
        self.addCleanup(case.doCleanups)
        fx = case.fixture()
        f, _, _, _, review_path, dispatch, _ = fx
        revision = case.authorize(fx)
        assignment = read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-native-helper",
                            Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        blocked, _, _ = f.result_ingest(assignment, "blocked")
        evidence = f.run_dir / "context/helper-regression-observation.json"
        write(evidence, {"observation": "Synthetic installed helper API disappeared before oracle replay."})
        record = {
            "schema": "workflow/support-helper-qualification-failure-v1",
            "execution_id": "FEAT-001", "wave_id": "WAVE-001", "task_id": "TASK-001",
            "dispatch_id": dispatch["dispatch_id"], "helper_revision_id": revision["revision_id"],
            "worker_result_receipt_sha256": read(blocked)["receipt_sha256"],
            "original_oracle_status": "not_run", "reason": "introduced_helper_regression",
            "causality": "proven", "changed_helpers": read(review_path)["files"],
            "regression_evidence": str(evidence.relative_to(f.run_dir)),
            "regression_evidence_sha256": digest(read(evidence)),
        }
        path = f.run_dir / "evidence/helper-qualification.json"
        write(path, record)
        return f, assignment, dispatch, path

    def complete(self, f, dispatch, path, seconds=7):
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            return support._repair_owner().complete_remediation(
                f.run_dir, "FEAT-001", dispatch["dispatch_id"], "failed_verification",
                str(path.relative_to(f.run_dir)), seconds)

    def test_failed_qualification_keeps_spend_and_requires_new_diagnosis(self):
        f, assignment, dispatch, path = self.fixture()
        owner = support._repair_owner()
        before = copy.deepcopy(owner._load_control(f.run_dir, "FEAT-001"))
        result = self.complete(f, dispatch, path)
        control = result["control"]
        self.assertEqual(control["status"], "diagnosis_required")
        self.assertEqual(control["feature_dispatches"], before["feature_dispatches"])
        self.assertEqual(control["suspended_repairs"], before["suspended_repairs"])
        self.assertEqual(control["invalidations"], before["invalidations"])
        self.assertEqual(control["active_blocker"]["total_attempts"], 1)
        self.assertEqual(control["active_blocker"]["attempts"][0]["result"], "failed_verification")
        self.assertIsNone(result["resumed_dispatch_id"])
        self.assertIsNone(control["revalidation"])
        self.assertFalse(self.complete(f, dispatch, path)["updated"])
        self.assertEqual(read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), assignment)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            with self.assertRaises(owner.RepairControlError):
                owner.begin_remediation(f.run_dir, "FEAT-001", dispatch["classification_id"],
                    "localized", "Restore the missing API and retest both helper owners.",
                    "evidence/new-helper-observation.json")
        from test_repair_control import failure_payload, validation_diagnosis
        checkpoint = phase_current(f.run_dir, "FEAT-001")
        checkpoint["fingerprint_ids"] = ["basis:sha256:" + assignment["basis_sha256"]
            if item.startswith("basis:") else item for item in checkpoint["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, checkpoint)
        write(f.run_dir / "checkpoints/checkpoint-0099.json", checkpoint)
        payload = failure_payload(proposed="VALIDATION_DEFECT")
        payload["observed"] = "The introduced helper regression prevented original oracle replay."
        completion = read(owner._repair_root(f.run_dir, "FEAT-001") / "completions"
                          / (dispatch["dispatch_id"] + ".json"))
        payload["evidence_digests"]["helper_qualification"] = "sha256:" + completion["sha256"]
        import workflow_impact as impact
        identities = copy.deepcopy(impact._identity_files.return_value)
        identities[str(Path(support.__file__).with_name("workflow_task_acceptance.py"))] = "e" * 64
        installed = mock.patch.object(impact, "_identity_files", return_value=identities)
        installed.start()
        self.addCleanup(installed.stop)
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                read(path)["worker_result_receipt_sha256"], payload)["event"]
            diagnosis = owner.record_diagnosis(f.run_dir, validation_diagnosis(event))["diagnosis"]
            classified = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"],
                                               diagnosis["diagnosis_id"])["classification"]
            next_attempt = owner.begin_remediation(f.run_dir, "FEAT-001", classified["classification_id"],
                "localized", "Restore the original helper API and isolate the new collector.",
                "evidence/new-helper-observation.json")
        self.assertEqual(next_attempt["attempt"]["ordinal"], 2)
        self.assertEqual(next_attempt["control"]["feature_dispatches"], 2)
        self.assertEqual(next_attempt["control"]["active_blocker"]["attempt_limit"], 10)
        self.assertEqual(next_attempt["control"]["active_blocker"]["attempts"][0]["result"], "failed_verification")
        self.assertIn("helper_delta", event["evidence_digests"])
        self.assertEqual(event["fingerprints"]["basis"], "sha256:" + assignment["basis_sha256"])
        # Diagnostic intake does not make the drifted helper closure executable.
        with self.assertRaises(engine.ExecutionError):
            engine._assert_current_assignment(f.run_dir, "FEAT-001",
                engine._load_coordinator(f.run_dir, "FEAT-001"), assignment)
        from workflow_objectives import session_hash
        from workflow_worker_results import read_receipt
        state = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        _, blocked = read_receipt(assignment, state)
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        changed = {name: {"before": old["identities"].get(name), "after": value}
                   for name, value in identities.items() if old["identities"].get(name) != value}
        review = {"schema": support.REVIEW, "old_basis_sha256": assignment["basis_sha256"],
                  "old_assignment_digest": assignment["assignment_digest"],
                  "worker_result_receipt_sha256": blocked["receipt_sha256"],
                  "candidate_sha256": digest(support._candidate(engine._load_coordinator(f.run_dir, "FEAT-001"), assignment)),
                  "files": changed, "code_review": "passed", "security_review": "passed",
                  "checks": [{"command": "synthetic corrected helper qualification", "outcome": "passed"}]}
        review_path = f.run_dir / "context/next-helper-review.json"
        write(review_path, review)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            adopted = support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review_path,
                Path(blocked["termination_path"]), session_hash("second-qualified-native"), f.session)
        fresh = read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        self.assertEqual(fresh["basis_sha256"], adopted["basis_sha256"])
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "second-qualified-native",
                            Path(fresh["scope_cwd"]), expected_attempt=2, confirmed_stopped=True)
        import workflow_task_acceptance as acceptance
        self.assertEqual(acceptance.produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
                                           "second-qualified-native")["outcome"], "passed")

    def intake_fixture(self):
        f, assignment, dispatch, path = self.fixture()
        self.complete(f, dispatch, path)
        owner = support._repair_owner()
        completion_path = owner._repair_root(f.run_dir, "FEAT-001") / "completions" / (dispatch["dispatch_id"] + ".json")
        checkpoint = phase_current(f.run_dir, "FEAT-001")
        checkpoint["fingerprint_ids"] = ["basis:sha256:" + assignment["basis_sha256"]
            if item.startswith("basis:") else item for item in checkpoint["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, checkpoint)
        write(f.run_dir / "checkpoints/checkpoint-0099.json", checkpoint)
        import workflow_impact as impact
        identities = copy.deepcopy(impact._identity_files.return_value)
        identities[str(Path(support.__file__).with_name("workflow_task_acceptance.py"))] = "e" * 64
        installed = mock.patch.object(impact, "_identity_files", return_value=identities)
        installed.start()
        self.addCleanup(installed.stop)
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT")
        payload["evidence_digests"]["helper_qualification"] = "sha256:" + read(completion_path)["sha256"]
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        return f, assignment, path, completion_path, identities, payload

    def capture(self, f, path, payload):
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            return support._repair_owner().capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                read(path)["worker_result_receipt_sha256"], payload)

    def test_intake_rejects_changed_identity_issue_candidate_and_completion_without_effects(self):
        f, assignment, path, completion, identities, payload = self.intake_fixture()
        owner = support._repair_owner()
        root = owner._repair_root(f.run_dir, "FEAT-001")
        before = owner._control_path(f.run_dir, "FEAT-001").read_bytes()
        events = {p.name for p in (root / "events").glob("*.json")}

        def denied(value=payload):
            with self.assertRaises(owner.RepairControlError):
                self.capture(f, path, value)
            self.assertEqual(owner._control_path(f.run_dir, "FEAT-001").read_bytes(), before)
            self.assertEqual({p.name for p in (root / "events").glob("*.json")}, events)

        denied({**payload, "operation": "unrelated-issue"})
        denied({**payload, "evidence_digests": {**payload["evidence_digests"], "helper_qualification": "sha256:" + "f" * 64}})
        denied({**payload, "evidence_digests": {**payload["evidence_digests"], "helper_delta": "sha256:" + "f" * 64}})
        foreign = "/outside/catalog/helper.py"
        identities[foreign] = "a" * 64
        denied()
        del identities[foreign]
        original_basis = support._basis
        with mock.patch.object(support, "_basis", side_effect=lambda *args: {**original_basis(*args), "policy_sha256": "f" * 64}):
            denied()
        content = read(completion)
        write(completion, {**content, "active_seconds_delta": 999})
        denied()
        write(completion, content)
        candidate = Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]
        candidate.write_bytes(candidate.read_bytes() + b"\n# changed\n")
        denied()

    def test_intake_rechecks_observed_delta_at_classification_and_dispatch(self):
        f, _, path, _, identities, payload = self.intake_fixture()
        owner = support._repair_owner()
        event = self.capture(f, path, payload)["event"]
        from test_repair_control import validation_diagnosis
        changed = str(Path(support.__file__).with_name("workflow_task_acceptance.py"))
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            diagnosis = owner.record_diagnosis(f.run_dir, validation_diagnosis(event))["diagnosis"]
            identities[changed] = "d" * 64
            with self.assertRaises(owner.RepairControlError):
                owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])
            identities[changed] = "e" * 64
            classified = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])["classification"]
            identities[changed] = "d" * 64
            before = owner._control_path(f.run_dir, "FEAT-001").read_bytes()
            with self.assertRaises(owner.RepairControlError):
                owner.begin_remediation(f.run_dir, "FEAT-001", classified["classification_id"],
                    "localized", "Restore the original helper API and isolate the new collector.", "evidence/new-proof.json")
            self.assertEqual(owner._control_path(f.run_dir, "FEAT-001").read_bytes(), before)

    def assert_denied_without_effects(self, f, dispatch, path):
        owner = support._repair_owner()
        control_path = owner._control_path(f.run_dir, "FEAT-001")
        before = control_path.read_bytes()
        with self.assertRaises(owner.RepairControlError):
            self.complete(f, dispatch, path)
        self.assertEqual(control_path.read_bytes(), before)
        self.assertFalse((owner._repair_root(f.run_dir, "FEAT-001") / "completions"
                          / (dispatch["dispatch_id"] + ".json")).exists())

    def test_changed_missing_foreign_and_noncausal_proof_denied(self):
        f, _, dispatch, path = self.fixture()
        original = read(path)
        changes = [
            {"original_oracle_status": "failed"}, {"dispatch_id": "a" * 64},
            {"helper_revision_id": "b" * 64}, {"worker_result_receipt_sha256": "c" * 64},
            {"changed_helpers": {}}, {"regression_evidence_sha256": "d" * 64},
            {"regression_evidence": "context/missing.json"}, {"causality": "probable"},
            {"regression_evidence": "context/../evidence/helper-qualification.json"},
        ]
        for change in changes:
            with self.subTest(change=change):
                write(path, {**original, **change})
                self.assert_denied_without_effects(f, dispatch, path)
        write(path, original)
        self.assert_denied_without_effects(f, dispatch, f.run_dir / "evidence/missing.json")

    def test_candidate_termination_claim_and_oracle_reservation_denied(self):
        f, assignment, dispatch, path = self.fixture()
        candidate = Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]
        before = candidate.read_bytes()
        candidate.write_bytes(before + b"\n# changed candidate\n")
        self.assert_denied_without_effects(f, dispatch, path)
        candidate.write_bytes(before)
        from workflow_worker_results import read_receipt
        state_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        state = read(state_path)
        _, blocked = read_receipt(assignment, state)
        termination = Path(blocked["termination_path"])
        observation = read(termination)
        write(termination, {**observation, "observer_session_hash": "f" * 64})
        self.assert_denied_without_effects(f, dispatch, path)
        write(termination, observation)
        write(state_path, {**state, "worker_session_hash": "e" * 64})
        self.assert_denied_without_effects(f, dispatch, path)
        write(state_path, state)
        import workflow_task_acceptance as acceptance
        key = acceptance._task_key(assignment, state["attempt"])
        index = acceptance._root(f.run_dir) / "tasks" / (key + ".json")
        write(index, {"operation": "reserved"})
        self.assert_denied_without_effects(f, dispatch, path)
        index.unlink()
        write(acceptance._root(f.run_dir) / "operations/synthetic.json",
              {"status": "verified", "target": {"key": key}})
        self.assert_denied_without_effects(f, dispatch, path)

    def test_stale_coordinator_and_active_resources_denied(self):
        f, _, dispatch, path = self.fixture()
        owner = support._repair_owner()
        before = owner._control_path(f.run_dir, "FEAT-001").read_bytes()
        with mock.patch("workflow_transition.runtime_session_identity", return_value="foreign-native"):
            with self.assertRaises(owner.RepairControlError):
                owner.complete_remediation(f.run_dir, "FEAT-001", dispatch["dispatch_id"],
                                           "failed_verification", str(path.relative_to(f.run_dir)))
        self.assertEqual(owner._control_path(f.run_dir, "FEAT-001").read_bytes(), before)
        with mock.patch("workflow_resources.active_leases", return_value=[{"lease": "synthetic"}]):
            self.assert_denied_without_effects(f, dispatch, path)

    def test_completion_crash_replay_and_immutable_historical_proof(self):
        f, assignment, dispatch, path = self.fixture()
        owner = support._repair_owner()
        control_path = owner._control_path(f.run_dir, "FEAT-001")
        original_write = owner._write_json_atomic
        before = control_path.read_bytes()

        def interrupt(target, value):
            if target == control_path:
                raise OSError("synthetic interruption after immutable completion")
            return original_write(target, value)

        with mock.patch.object(owner, "_write_json_atomic", side_effect=interrupt):
            with self.assertRaises(OSError):
                self.complete(f, dispatch, path)
        self.assertEqual(control_path.read_bytes(), before)
        completed = self.complete(f, dispatch, path)["control"]
        # Historical replay must not reauthorize a later candidate as the old trial.
        (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text("# later retained work\n")
        replay = self.complete(f, dispatch, path)
        self.assertFalse(replay["updated"])
        self.assertEqual(replay["control"], completed)
        with self.assertRaises(owner.RepairControlError):
            self.complete(f, dispatch, path, seconds=8)
        record = read(path)
        write(path, {**record, "reason": "different"})
        with self.assertRaises(owner.RepairControlError):
            self.complete(f, dispatch, path)
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001"), completed)


if __name__ == "__main__":
    unittest.main()
