"""Real-Git recovery of immutable predecessor captures.

Only the new capture guard is disabled while seeding predecessor events. All
capture/classification/dispatch/phase/receipt transitions use their real owners;
native termination is the existing explicit synthetic fixture. No live evidence
or installed state is modified by this suite.
"""

import copy
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_revision as revision
import workflow_support_revision as support
from workflow_state import digest, read, write
from test_workflow_fixture import phase_checkpoint
from test_workflow_design_revision import RevisionFixture, fixture_replan_future


class WorkerBindingTests(RevisionFixture):
    def classify(self, coordinator):
        from test_repair_control import failure_payload
        self.fingerprints = {**{k: "sha256:" + v for k, v in self.before.items()},
                             "plan": "sha256:" + coordinator["plan_digest"],
                             "execution_basis": "sha256:" + self.old_basis}
        self.checkpoint(self.fingerprints)
        self.receipt_sha = read(self.result)["receipt_sha256"]

        def capture(proposed, operation, evidence=None, independent=None):
            payload = failure_payload(proposed=proposed, operation=operation, independent=independent)
            for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                payload.pop(key)
            payload["evidence_digests"].update(evidence or {})
            with mock.patch.object(self.repair, "_require_worker_basis"):
                event = self.repair.capture_worker_failure(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                                                         self.receipt_sha, payload)["event"]
                classification = self.repair.classify_failure(self.run_dir, "FEAT-001", event["event_id"])["classification"]
                attempt = self.repair.begin_remediation(self.run_dir, "FEAT-001", classification["classification_id"],
                    "localized", "Repair the independently established local cause.", "evidence/fixture-proof.json")["attempt"]
            return event, classification, attempt

        self.outer = capture("VALIDATION_DEFECT", "capture missing operation")
        self.parent = capture("TEST_DEFECT", "correct fixture login marker", independent="Fixture setup is distinct from capture input.")
        self.classification, self.dispatch = self.parent[1:]
        with self.assertRaisesRegex(engine.ExecutionError, "basis"):
            self.prepare()
        self.refusal = self.run_dir / "evidence/prepare-refusal.json"
        write(self.refusal, {"fixture": True, "error": "REVISION_INVALID", "operation": "prepare-test-revision"})
        self.child = capture("VALIDATION_DEFECT", "correct missing canonical basis", {
            "binding_event": "sha256:" + self.parent[0]["event_id"],
            "binding_refusal": "sha256:" + hashlib.sha256(self.refusal.read_bytes()).hexdigest(),
        }, independent="Checkpoint identity omission is separate from the unchanged fixture failure.")
        self.initial_control = self.repair._load_control(self.run_dir, "FEAT-001")
        self.assertEqual(len(self.initial_control["invalidations"]), 18)
        self.assertEqual(self.child[1]["invalidates"], self.parent[1]["invalidates"])
        self.review_path = self.run_dir / "evidence/binding-review.json"
        write(self.review_path, {"schema": "agentic-sdlc/worker-binding-correction-review-v1",
            "event_id": self.parent[0]["event_id"], "dispatch_id": self.child[2]["dispatch_id"],
            "refusal": {"path": str(self.refusal.relative_to(self.run_dir)),
                        "sha256": hashlib.sha256(self.refusal.read_bytes()).hexdigest()},
            "reason": "Only canonical basis is missing; derive it from the selected receipt and assignment.",
            "code_review": "passed", "security_review": "passed"})
        old = read(self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"))
        self.identities = copy.deepcopy(old["identities"])
        name = str(Path(support.__file__).with_name("workflow_revision.py"))
        self.identities[name] = "f" * 64
        self.helper_review = self.run_dir / "context/binding-helper-review.json"
        write(self.helper_review, {"schema": support.REVIEW, "old_basis_sha256": self.old_basis,
            "old_assignment_digest": self.assignment["assignment_digest"],
            "worker_result_receipt_sha256": self.receipt_sha,
            "candidate_sha256": digest(support._candidate(coordinator, self.assignment)),
            "files": {name: {"before": old["identities"][name], "after": self.identities[name]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "fixture exact helper delta", "outcome": "passed"}]})

    def checkpoint(self, fingerprints):
        phase_checkpoint(self.run_dir, {"current_execution": "FEAT-001", "current_phase": "sdlc-tdd",
            "status": "running", "fingerprint_ids": [key + ":" + value for key, value in fingerprints.items()]})

    def publish(self):
        with mock.patch.object(impact, "_identity_files", return_value=self.identities):
            return self.repair.publish_worker_binding_correction(self.run_dir, "FEAT-001",
                self.child[2]["dispatch_id"], self.review_path, self.helper_review)

    def prepare(self, helper=False):
        return revision.prepare_test_revision(self.run_dir, "FEAT-001", self.classification["classification_id"],
            self.dispatch["dispatch_id"], [self.termination], ["tests/contract.txt"], self.session,
            helper_review=self.helper_review if helper else None)

    def complete_caller(self):
        path = "repairs/FEAT-001/binding-corrections/" + self.child[2]["dispatch_id"] + ".json"
        return self.repair.complete_remediation(self.run_dir, "FEAT-001", self.child[2]["dispatch_id"],
                                                "succeeded", path)

    def test_correction_restoration_original_prepare_and_historical_seal_replan(self):
        protected = [self.result, self.termination,
                     engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")]
        protected.extend((self.run_dir / "repairs/FEAT-001/events").glob("*.json"))
        frozen = {path: path.read_bytes() for path in protected}
        control_before = self.repair._control_path(self.run_dir, "FEAT-001").read_bytes()
        proof = self.publish()
        self.assertEqual(self.publish(), proof)
        self.assertEqual(self.repair._control_path(self.run_dir, "FEAT-001").read_bytes(), control_before)
        with self.assertRaises(self.repair.RepairControlError):
            self.complete_caller()
        self.checkpoint(proof["fingerprints"])
        with self.assertRaises(self.repair.RepairControlError):
            self.repair.prepared_test_authority(self.run_dir, "FEAT-001", self.classification["classification_id"],
                                               self.dispatch["dispatch_id"], require_active=False)
        self.complete_caller()
        self.complete_caller()
        restored = self.repair._load_control(self.run_dir, "FEAT-001")
        self.assertEqual(restored["current_event_id"], self.parent[0]["event_id"])
        self.assertEqual(restored["invalidations"], self.initial_control["invalidations"])
        self.assertEqual(restored["feature_dispatches"], 3)
        self.assertEqual(len(restored["suspended_repairs"]), 1)
        with mock.patch.object(impact, "_identity_files", return_value=self.identities):
            prepared = self.prepare(helper=True)
            self.assertEqual(self.prepare(helper=True), prepared)
            path = self.integration / "tests/contract.txt"
            path.write_text("corrected fixture; accepted behavior unchanged\n")
            review = self.run_dir / "evidence/test-review.json"
            write(review, {"schema": "workflow/test-revision-review-v1", "prepare_sha256": prepared["sha256"],
                "files": {"tests/contract.txt": {"before": prepared["test_files"]["tests/contract.txt"],
                    "after": {"mode": "100644", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}}},
                "criteria_unchanged": True, "reason": "Correct only fixture setup."})
            sealed = revision.seal_test_revision(self.run_dir, "FEAT-001", self.dispatch["dispatch_id"],
                                                 review, "test: correct fixture", self.session)
            with self.assertRaisesRegex(engine.ExecutionError, "no pending typed revision"):
                revision.observe_pending_revision(self.run_dir, "FEAT-001")
            original = self.fixture.plan.read_text()
            replacement = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
            replacement.write_text(original.replace("Plan v1", "Plan v2") + "### TASK-002"
                                   + original.split("### TASK-001", 1)[1])
            replacement.with_suffix(".md.lock").write_text("locked\n")
            fixture_replan_future(self.run_dir, "FEAT-001", replacement, 1)
            fresh = engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")[0]
            self.assertEqual(fresh["base_head"], sealed["head"])
        self.assertEqual(self.publish(), proof)  # exact replay uses immutable history
        self.repair._load_control(self.run_dir, "FEAT-001")
        self.assertEqual({p: p.read_bytes() for p in protected}, frozen)

    def test_future_capture_rejects_missing_or_wrong_basis_before_publication(self):
        from test_repair_control import failure_payload
        payload = failure_payload(operation="future caller", independent="Separate future evidence.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        before = {p: p.read_bytes() for p in (self.run_dir / "repairs").rglob("*.json")}
        for fingerprints in (self.fingerprints, {**self.fingerprints, "basis": "sha256:" + "0" * 64}):
            self.checkpoint(fingerprints)
            with self.assertRaisesRegex(self.repair.RepairControlError, "selected basis"):
                self.repair.capture_worker_failure(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                                                   self.receipt_sha, payload)
        self.assertEqual({p: p.read_bytes() for p in (self.run_dir / "repairs").rglob("*.json")}, before)

    def test_review_forgery_drift_and_obligation_loss_deny_without_publication(self):
        source = read(self.review_path)
        for patch in ({"event_id": "0" * 64}, {"security_review": "pending"}, {"dispatch_id": self.outer[2]["dispatch_id"]}):
            write(self.review_path, {**source, **patch})
            with self.assertRaises(self.repair.RepairControlError):
                self.publish()
        write(self.review_path, source)
        self.refusal.write_bytes(self.refusal.read_bytes() + b"\n")
        with self.assertRaises(self.repair.RepairControlError):
            self.publish()
        self.assertFalse((self.run_dir / "repairs/FEAT-001/binding-corrections").exists())

    def test_completion_requires_corrected_checkpoint_and_exact_receipt(self):
        proof = self.publish()
        with self.assertRaises(self.repair.RepairControlError):
            self.complete_caller()
        self.checkpoint({**proof["fingerprints"], "context": "sha256:" + "a" * 64})
        with self.assertRaises(self.repair.RepairControlError):
            self.complete_caller()
        self.checkpoint(proof["fingerprints"])
        with self.assertRaisesRegex(self.repair.RepairControlError, "exact correction"):
            self.repair.complete_remediation(self.run_dir, "FEAT-001", self.child[2]["dispatch_id"],
                                             "succeeded", "evidence/unrelated.json")
        self.complete_caller()
        changed = read(self.review_path)
        write(self.review_path, {**changed, "reason": "changed after publication"})
        with self.assertRaises(self.repair.RepairControlError):
            self.repair.prepared_test_authority(self.run_dir, "FEAT-001", self.classification["classification_id"],
                                               self.dispatch["dispatch_id"])

    def test_atomic_receipt_survives_interrupted_return_without_owner_replay(self):
        original = self.repair._write_json_atomic
        control = self.repair._control_path(self.run_dir, "FEAT-001").read_bytes()
        def interrupted(path, value):
            original(path, value)
            if path.parent.name == "binding-corrections":
                raise OSError("fixture interrupted after atomic correction publication")
        with mock.patch.object(self.repair, "_write_json_atomic", side_effect=interrupted):
            with self.assertRaises(self.repair.RepairControlError):
                self.publish()
        saved = list((self.run_dir / "repairs/FEAT-001/binding-corrections").glob("*.json"))
        self.assertEqual(len(saved), 1)
        before = saved[0].read_bytes()
        proof = self.publish()
        self.assertEqual(saved[0].read_bytes(), before)
        self.assertEqual(self.repair._control_path(self.run_dir, "FEAT-001").read_bytes(), control)
        self.checkpoint(proof["fingerprints"])
        self.complete_caller()

    def test_signed_projections_cannot_rebind_receipt_basis_or_drop_obligations(self):
        proof = self.publish()
        mutations = []
        item = copy.deepcopy(proof); item["invalidations"] = item["invalidations"][:-1]; mutations.append(item)
        item = copy.deepcopy(proof); item["fingerprints"]["basis"] = "sha256:" + "1" * 64; mutations.append(item)
        item = copy.deepcopy(proof); item["receipt_sha256"] = "2" * 64; mutations.append(item)
        item = copy.deepcopy(proof); item["feature_dispatches"] -= 1; mutations.append(item)
        item = copy.deepcopy(proof); item["original_event_id"] = self.outer[0]["event_id"]; mutations.append(item)
        for item in mutations:
            item["sha256"] = self.repair._digest({k: v for k, v in item.items() if k != "sha256"})
            with self.subTest(changed=item["sha256"]), self.assertRaises(self.repair.RepairControlError):
                self.repair._worker_binding_call("verify", self.run_dir, "FEAT-001", item)


class FullCallerChainTests(unittest.TestCase):
    def test_real_replacement_acceptance_and_original_caller_restoration(self):
        from test_workflow_test_obligations import _TestFixture
        import workflow_test_obligations as obligations
        from workflow_phase import current
        class Fixture(_TestFixture):
            def checkpoint(f):
                super().checkpoint()
                state = current(f.run, "SLICE-001")
                ids = [item.replace("basis:sha256:", "execution_basis:sha256:", 1)
                       if item.startswith("basis:") else item for item in state["fingerprint_ids"]]
                phase_checkpoint(f.run, {"current_execution": "SLICE-001", "fingerprint_ids": ids})

            def classify(f, kind, component):
                from test_repair_control import failure_payload
                payload = failure_payload(proposed="TEST_DEFECT" if kind == "SPEC_GAP" else "VALIDATION_DEFECT",
                    component=component, independent="Fixture defect and caller-input defect have separate causes.")
                for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                    payload.pop(key)
                with mock.patch.object(f.repair, "_require_worker_basis"):
                    event = f.repair.capture_worker_failure(f.run, "SLICE-001", "WAVE-001", "TASK-001",
                                                            f.blocked["receipt_sha256"], payload)["event"]
                    classification = f.repair.classify_failure(f.run, "SLICE-001", event["event_id"])["classification"]
                    attempt = f.repair.begin_remediation(f.run, "SLICE-001", classification["classification_id"],
                        "localized", "Correct the exact proven causal owner.", "evidence/causal-proof.json")["attempt"]
                return event, classification, attempt

        f = Fixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        from test_repair_control import failure_payload
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            with self.assertRaisesRegex(engine.ExecutionError, "basis"):
                f.revise()
            refusal = f.run / "evidence/binding-refusal.json"
            write(refusal, {"fixture": True, "code": "REVISION_INVALID"})
            payload = failure_payload(proposed="VALIDATION_DEFECT", component="caller-basis",
                independent="Missing checkpoint identity is distinct from the unchanged test fixture.")
            for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                payload.pop(key)
            payload["evidence_digests"].update(binding_event="sha256:" + f.event["event_id"],
                binding_refusal="sha256:" + hashlib.sha256(refusal.read_bytes()).hexdigest())
            with mock.patch.object(f.repair, "_require_worker_basis"):
                event = f.repair.capture_worker_failure(f.run, "SLICE-001", "WAVE-001", "TASK-001",
                                                        f.blocked["receipt_sha256"], payload)["event"]
                classified = f.repair.classify_failure(f.run, "SLICE-001", event["event_id"])["classification"]
                child = f.repair.begin_remediation(f.run, "SLICE-001", classified["classification_id"], "localized",
                    "Derive only the missing canonical basis.", "evidence/binding-refusal.json")["attempt"]
            before = f.repair._load_control(f.run, "SLICE-001")
            self.assertEqual(len(before["invalidations"]), 18)
            review = f.run / "evidence/binding-review.json"
            write(review, {"schema": "agentic-sdlc/worker-binding-correction-review-v1",
                "event_id": f.event["event_id"], "dispatch_id": child["dispatch_id"],
                "refusal": {"path": str(refusal.relative_to(f.run)),
                            "sha256": hashlib.sha256(refusal.read_bytes()).hexdigest()},
                "reason": "Canonical basis alone is missing.", "code_review": "passed", "security_review": "passed"})
            old = read(f.run / "bases/SLICE-001" / (f.basis + ".json"))
            identities = copy.deepcopy(old["identities"])
            name = str(Path(support.__file__).with_name("workflow_revision.py"))
            identities[name] = "f" * 64
            helper = f.run / "context/binding-helper-review.json"
            coordinator = engine._load_coordinator(f.run, "SLICE-001")
            write(helper, {"schema": support.REVIEW, "old_basis_sha256": f.basis,
                "old_assignment_digest": f.assignment["assignment_digest"],
                "worker_result_receipt_sha256": f.blocked["receipt_sha256"],
                "candidate_sha256": digest(support._candidate(coordinator, f.assignment)),
                "files": {name: {"before": old["identities"][name], "after": identities[name]}},
                "code_review": "passed", "security_review": "passed",
                "checks": [{"command": "fixture helper-only proof", "outcome": "passed"}]})
            with mock.patch.object(impact, "_identity_files", return_value=identities):
                # Exercise the actual CLI serialization, not a reconstructed return.
                import contextlib
                import io
                import json
                import sys
                output = io.StringIO()
                argv = ["repair_control", "publish-worker-binding-correction", "--run-dir", str(f.run),
                        "--execution", "SLICE-001", "--dispatch", child["dispatch_id"],
                        "--review", str(review), "--helper-review", str(helper)]
                with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
                    self.assertEqual(f.repair.main(), 0)
                correction = json.loads(output.getvalue())
                phase_checkpoint(f.run, {"current_execution": "SLICE-001", "fingerprint_ids": [
                    key + ":" + value for key, value in correction["fingerprints"].items()]})
                reference = "repairs/SLICE-001/binding-corrections/" + child["dispatch_id"] + ".json"
                f.repair.complete_remediation(f.run, "SLICE-001", child["dispatch_id"], "succeeded", reference)
                prepare = revision.prepare_test_revision
                def reviewed(*args, **kwargs):
                    return prepare(*args, **kwargs, helper_review=helper)
                with mock.patch.object(revision, "prepare_test_revision", side_effect=reviewed):
                    f.revise()
                assignment = f.replacement()
                f.finish(assignment)
                carry_review = f.run / "context/test-carry.json"
                write(carry_review, {"schema": obligations.REVIEW, "revision_id": f.dispatch["dispatch_id"],
                    "assignment_digest": assignment["assignment_digest"], "basis_upgrade_sha256": None,
                    "basis_followup_review": None, "parents": {}})
                carry = obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002",
                                                               carry_review, f.session)
                self.assertEqual(carry["eligibility"]["origins"], {})
                f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded",
                                             "evidence/test-correction-and-original-acceptance.json")
                f.repair.complete_remediation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], "succeeded",
                                             "evidence/original-caller-operation.json")
                final = f.repair._load_control(f.run, "SLICE-001")
                self.assertEqual(final["invalidations"], before["invalidations"])
                self.assertEqual(final["feature_dispatches"], 3)
                self.assertEqual(final["suspended_repairs"], [])
                self.assertEqual(final["revalidation"]["cursor"], 0)
                self.assertEqual(len(final["revalidation"]["required"]), 9)
                self.assertEqual(f.repair.prepared_test_authority(f.run, "SLICE-001",
                    f.classification["classification_id"], f.dispatch["dispatch_id"], require_active=False)["fingerprints"],
                    correction["fingerprints"])


if __name__ == "__main__":
    unittest.main()
