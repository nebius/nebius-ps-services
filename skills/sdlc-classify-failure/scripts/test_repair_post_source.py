"""Real-Git source-history intake; native identities and failed CLI output are fixtures."""
import copy
import hashlib

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_post_source as post
import workflow_execution as engine
import workflow_source_revision as source
from workflow_phase import root as phase_root
from test_repair_control import failure_payload
from test_workflow_source_revision import SourceFixture
from workflow_state import read, write


class PostSourceTests(SourceFixture):
    def setUp(self):
        super().setUp()
        self.prepared = self.prepare()
        self.author(self.prepared)
        self.sealed = self.seal()
        patch = mock.patch("workflow_transition.runtime_session_identity", return_value=self.session)
        patch.start()
        self.addCleanup(patch.stop)
        self.observation_path = self.run / "context/steering-failure.json"
        catalog = Path(__file__).resolve().parents[2]
        plan = self.fixture.plan
        write(self.observation_path, {
            "schema": post.OBSERVATION,
            "command": [sys.executable, "-B", str(catalog / "worktree/scripts/workflow_transition.py"),
                        "steering-inputs", "--run-dir", str(self.run), "--execution", "SLICE-001",
                        "--plan", str(plan)],
            "exit_code": 1, "result": {"code": "READINESS_INVALID", "status": "error",
                                       "message": "readiness input file inventory exceeds its bound"},
            "readiness_sha256": hashlib.sha256((catalog / "worktree/scripts/workflow_readiness.py").read_bytes()).hexdigest(),
            "plan_sha256": hashlib.sha256(plan.read_bytes()).hexdigest(),
        })

    def payload(self, kind="owner-gap"):
        value = failure_payload(proposed="VALIDATION_DEFECT", component="post-source-" + kind,
            independent="The quiescent diagnostic owner and history inventory are distinct from the source contract omission.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints", "operation"):
            value.pop(key)
        return value

    def capture(self, payload=None, *, kind="owner-gap", review=None):
        return owner.capture_post_source_failure(self.run, "SLICE-001", payload or self.payload(kind),
                                                self.observation_path, kind=kind, helper_review=review)

    def charge(self, event):
        classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "post_source_validation_repair")
        self.assertEqual(classification["next_recommended_skill"], "sdlc-auto-steering")
        self.assertEqual(classification["invalidates"], self.classification["invalidates"])
        attempt = owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
            "Qualify the exact bounded post-source coordinator repair.", "evidence/post-source-regression.json")["attempt"]
        return classification, attempt

    def test_two_distinct_counted_repairs_resume_exact_spec_without_basis_or_worker_authority(self):
        from workflow_readiness import inputs, issue, require
        original = owner._load_control(self.run, "SLICE-001")
        basis_path = self.run / "objective-impact/execution/SLICE-001.json"
        before = basis_path.read_bytes()
        prepared_path = self.run / "execution/SLICE-001/source-revisions" / self.dispatch["dispatch_id"] / "prepare.json"
        prepared_bytes = prepared_path.read_bytes()
        for index, kind in enumerate(("owner-gap", "inventory-capacity"), 1):
            event = self.capture(kind=kind)["event"]
            self.assertEqual(event["execution_lifecycle"], "post_source_revision")
            self.assertFalse(self.capture(kind=kind)["created"])
            _, attempt = self.charge(event)
            self.assertEqual(attempt["ordinal"], 1)
            control = owner._load_control(self.run, "SLICE-001")
            self.assertEqual(control["feature_dispatches"], original["feature_dispatches"] + index)
            self.assertEqual(len(control["suspended_repairs"]), len(original["suspended_repairs"]) + 1)
            source.quiescent_source_context(self.run, "SLICE-001", self.session)
            result = owner.complete_remediation(self.run, "SLICE-001", attempt["dispatch_id"], "succeeded",
                "evidence/synthetic-readiness-owner-proof.json")
            self.assertEqual(result["resumed_dispatch_id"], self.dispatch["dispatch_id"])
            self.assertFalse(self.capture(kind=kind)["created"])
        # A current readiness receipt is still issued only by its original owner.
        for index in range(300):
            write(self.run / "evidence/SLICE-001" / f"decision-{index:03}.json", {"decision": index})
        steering = read(phase_root(self.run, "SLICE-001") / "steering/auto-steering.json")
        latest = read(self.run / "objective.json")["revisions"][-1]
        steering["entries"].append({"status": "resolved", "disposition": "resolved",
                                    "objective_sha256": latest["sha256"], "objective_revision": latest["revision"]})
        write(phase_root(self.run, "SLICE-001") / "steering/auto-steering.json", steering)
        projection = inputs(self.run, "SLICE-001", self.fixture.plan)
        self.assertGreater(len(projection["inputs"]), 256)
        issue(self.run, "SLICE-001", projection["inputs_sha256"], self.session, self.fixture.plan)
        require(self.run, "SLICE-001", self.fixture.plan)
        self.assertEqual(before, basis_path.read_bytes())
        self.assertEqual(prepared_bytes, prepared_path.read_bytes())
        self.assertEqual(engine._load_coordinator(self.run, "SLICE-001")["integration_head"], self.sealed["head"])
        self.assertIsNone(engine._load_coordinator(self.run, "SLICE-001")["active_wave"])

    def test_alias_unknown_input_and_invalid_observation_denied_without_publication(self):
        original = read(self.observation_path)
        control = owner._control_path(self.run, "SLICE-001").read_bytes()
        for payload in ({**self.payload(), "operation": "wave-prepare"},
                        {**self.payload(), "ignored_field": "do-not-persist"},
                        {**self.payload(), "expected": " " * 65537}):
            with self.assertRaises(owner.RepairControlError):
                self.capture(payload)
        for key, value in (("exit_code", True), ("plan_sha256", "0" * 64),
                           ("readiness_sha256", "0" * 64),
                           ("command", [sys.executable, "arbitrary.py"]),
                           ("result", {"status": "error", "code": "OTHER", "message": "unknown"})):
            write(self.observation_path, {**original, key: value})
            with self.assertRaises(owner.RepairControlError):
                self.capture()
        write(self.observation_path, original)
        self.assertEqual(control, owner._control_path(self.run, "SLICE-001").read_bytes())
        self.assertFalse((self.run / "repairs/SLICE-001/post-source-failures").exists())
        with self.assertRaises(owner.RepairControlError):
            owner.record_failure_event(self.run, {**self.payload(), "execution_id": "SLICE-001",
                                                 "execution_lifecycle": "post_source_revision"})

    def test_candidate_drift_rechecked_before_classification_and_dispatch(self):
        event = self.capture()["event"]
        candidate = Path(self.assignment["worktree"]) / "pair.py"
        original = candidate.read_bytes()
        candidate.write_bytes(original + b"# changed\n")
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(self.run, "SLICE-001", event["event_id"])
        candidate.write_bytes(original)
        classification = owner.classify_failure(self.run, "SLICE-001", event["event_id"])["classification"]
        candidate.write_bytes(original + b"# changed again\n")
        with self.assertRaises(owner.RepairControlError):
            owner.begin_remediation(self.run, "SLICE-001", classification["classification_id"], "localized",
                                    "Qualify exact context", "evidence/proof.json")
        candidate.write_bytes(original)

    def test_reviewed_helper_intake_is_not_adoption_and_live_drift_denies(self):
        import workflow_impact as impact
        import workflow_quiescent_source as quiescent
        from test_workflow_quiescent_source import QuiescentFixture
        proof = source.quiescent_source_context(self.run, "SLICE-001", self.session)
        basis_path = self.run / "objective-impact/execution/SLICE-001.json"
        before = basis_path.read_bytes()
        key = str(Path(quiescent.__file__).resolve())
        target = {**proof["identities"], key: "f" * 64}
        review = QuiescentFixture.review(self, proof["identities"], target)
        with mock.patch.object(impact, "_identity_files", return_value=target):
            with self.assertRaises(owner.RepairControlError):
                self.capture()
            event = self.capture(review=review)["event"]
            classification, attempt = self.charge(event)
            self.assertEqual(attempt["ordinal"], 1)
        self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)
        with self.assertRaises(owner.RepairControlError):
            owner.classify_failure(self.run, "SLICE-001", event["event_id"])
        self.assertEqual(classification["corrective_mode"], "post_source_validation_repair")
        self.assertEqual(basis_path.read_bytes(), before)
        self.assertIsNone(engine._load_coordinator(self.run, "SLICE-001")["active_wave"])

    def _crash_capture(self, cut):
        original = owner._store_immutable if cut != "journal" else owner._append_journal
        raised = False
        def interrupted(*args, **kwargs):
            nonlocal raised
            result = original(*args, **kwargs)
            selected = ((cut == "proof" and "post-source-failures" in str(args[0]))
                        or (cut == "event" and "/events/" in str(args[0]))
                        or (cut == "journal" and args[2] == "failure-recorded"))
            if selected and not raised:
                raised = True
                raise RuntimeError("post-source crash cut")
            return result
        name = "_store_immutable" if cut != "journal" else "_append_journal"
        with mock.patch.object(owner, name, side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "crash cut"):
            self.capture()
        event = self.capture()["event"]
        _, attempt = self.charge(event)
        self.assertEqual(attempt["ordinal"], 1)
        self.assertFalse(self.capture()["created"])
        root = self.run / "repairs/SLICE-001"
        self.assertEqual(len(list((root / "post-source-failures").glob("*.json"))), 1)
        self.assertEqual(len(list((root / "post-source-publications").glob("*.json"))), 1)

    def test_crash_after_proof_recovers_once(self):
        self._crash_capture("proof")

    def test_crash_after_event_recovers_once(self):
        self._crash_capture("event")

    def test_crash_before_publication_recovers_journal_once(self):
        self._crash_capture("journal")

    def test_historical_observation_tamper_and_missing_source_receipt_deny(self):
        event = self.capture()["event"]
        observed = read(self.observation_path)
        changed = copy.deepcopy(observed)
        changed["result"]["message"] = "readiness traversal exceeds its bound"
        write(self.observation_path, changed)
        with self.assertRaises(owner.RepairControlError):
            owner._load_event(self.run, "SLICE-001", event["event_id"])
        write(self.observation_path, observed)
        seal_path = self.run / "execution/SLICE-001/source-revisions" / self.dispatch["dispatch_id"] / "sealed.json"
        data = seal_path.read_bytes()
        seal_path.unlink()
        with self.assertRaises(owner.RepairControlError):
            owner._load_event(self.run, "SLICE-001", event["event_id"])
        seal_path.write_bytes(data)
        seal_path.chmod(0o600)
        self.assertEqual(owner._load_event(self.run, "SLICE-001", event["event_id"]), event)


if __name__ == "__main__":
    unittest.main()
