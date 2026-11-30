"""Real Git/process/classifier supersession; native and basis observers are seams."""
import copy
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import test_workflow_factory_composition as fixtures
import workflow_composition as composition
import workflow_composition_recovery as recovery
import workflow_execution as engine
from workflow_state import WorkflowError, digest, read, write


class CompositionHelperRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.CompositionTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.run = self.f.run
        self.helper = str(Path(__file__).with_name("workflow_state.py"))
        self.old, self.new = {}, {}
        for execution in ("SLICE-001", "SLICE-002"):
            coordinator = read(self.run / "execution" / execution / "coordinator.json")
            old = {"execution_id": execution, "plan_digest": coordinator["plan_digest"],
                   "input_dependencies_sha256": None, "identities": {self.helper: "a" * 64}}
            identity = engine.canonical_digest(old)
            write(self.run / "bases" / execution / (identity + ".json"), old)
            write(self.run / "objective-impact/execution" / (execution + ".json"), {
                "sha256": identity, "path": f"bases/{execution}/{identity}.json"})
            self.f.checks[execution]["basis_sha256"] = identity
            self.old[execution] = old
            self.new[execution] = {**old, "identities": {self.helper: "b" * 64}}
        self.execution = "SLICE-002"
        self.repair_execution = "SLICE-001"
        self.produced = self.f.compose(self.execution)
        self.reference = self.produced["reference"]
        self.root = self.run / "factory/compositions" / self.reference
        self.original = {name: (self.root / name).read_bytes() for name in ("intent.json", "attempt.json", "produced.json")}
        self.review = self.run / "context/helper-review.json"
        write(self.review, {"files": {self.helper: {"before": "a" * 64, "after": "b" * 64}},
                            "code_review": "passed", "security_review": "passed",
                            "checks": [{"command": "focused helper regression", "outcome": "passed"}]})
        self.evidence = self.root / "helper-termination.json"
        references = {}
        for kind in ("producer", "processes", "resources"):
            relative = "evidence/" + kind + ".json"
            path = self.run / relative
            value = {"composition_id": self.reference, "observer_session_sha256": "f" * 64,
                     "status": "terminated" if kind == "producer" else "quiescent"}
            if kind == "producer":
                value["native_handle"] = "native-fixture"
            write(path, value)
            references[kind] = {"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        write(self.evidence, {"schema": "workflow/composition-termination-v1", "composition_sha256": self.reference,
              "observer_session_sha256": "f" * 64, "native_handle": "native-fixture", "status": "terminated",
              "local_group_quiescent": True, "resources_quiescent": True,
              "observation": "Synthetic native terminal and independent resource observations.", "evidence": references})
        self.attempt = self.charge()
        for patch in (
            mock.patch("workflow_support_revision._basis", side_effect=lambda r, e, c, o: copy.deepcopy(self.new[e])),
            mock.patch("workflow_validation.require_quiescent"), mock.patch("workflow_resources.require_released"),
            mock.patch.object(composition, "admission"),
            # Faithful to the product: historical checks rebuild from the
            # intent's frozen basis fingerprints, never current pointers.
            mock.patch.object(composition, "_historical_checks", side_effect=lambda _r, intent: [
                {**self.f.checks[row["execution_id"]], "basis_sha256": row["basis_sha256"]}
                for row in intent["checks"]]),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def charge(self):
        from workflow_support_revision import _repair_owner
        owner = _repair_owner()
        from test_repair_control import failure_payload, validation_diagnosis
        coordinator = read(self.run / "execution" / self.repair_execution / "coordinator.json")
        causal = self.run / "evidence/helper-causality.json"
        write(causal, {"cause": "shared helper closure changed after produced composition"})
        payload = failure_payload(proposed="VALIDATION_DEFECT", lifecycle="waves_completed",
                                  commit=coordinator["integration_head"])
        payload["execution_id"] = self.repair_execution
        payload["fingerprints"].update(plan="sha256:" + coordinator["plan_digest"],
            basis="sha256:" + engine.canonical_digest(self.old[self.repair_execution]))
        payload["evidence_digests"] = {"causality": "sha256:" + hashlib.sha256(causal.read_bytes()).hexdigest()}
        with mock.patch.object(owner, "_validate_worker_failure"), mock.patch.object(
                owner, "_failure_transition_lock", side_effect=lambda r, e, **_: owner._transition_lock(r, e)), mock.patch.object(
                owner, "_phase_state", side_effect=lambda r, e: read(r / "current-state.json")):
            event = owner.record_failure_event(self.run, payload)["event"]
            value = validation_diagnosis(event)
            value["execution_id"] = self.repair_execution
            diagnosis = owner.record_diagnosis(self.run, value)["diagnosis"]
            classification = owner.classify_failure(self.run, self.repair_execution, event["event_id"], diagnosis["diagnosis_id"])["classification"]
            write(self.run / "current-state.json", {"fingerprint_ids": [
                key + ":" + value for key, value in event["fingerprints"].items()]})
            return owner.begin_remediation(self.run, self.repair_execution, classification["classification_id"], "localized",
                "Qualify the exact shared helper correction", "evidence/helper-causality.json")["attempt"]

    def supersede(self):
        return recovery.supersede(self.run, self.execution, self.reference, self.repair_execution,
                                  self.attempt["dispatch_id"], self.review, self.evidence, session="owner")

    def test_success_preserves_receipts_and_requires_fresh_basis_and_validation(self):
        ledger = {path: path.read_bytes() for path in (self.run / "repairs").rglob("*.json")}
        trees = engine.worktrees(self.f.repo)
        result = self.supersede()
        self.assertEqual(result["status"], "superseded")
        self.assertEqual(result["acceptance"], "historical-only")
        for name, raw in self.original.items():
            self.assertEqual((self.root / name).read_bytes(), raw)
        self.assertTrue((self.root / "checkout").is_dir())
        self.assertEqual(engine.worktrees(self.f.repo), trees)
        self.assertEqual({path: path.read_bytes() for path in (self.run / "repairs").rglob("*.json")}, ledger)
        composition.require_candidate_mutable(self.run, self.execution)
        with self.assertRaises(WorkflowError):
            composition.proof(self.run, self.execution)
        self.assertEqual(composition.proof(self.run, self.execution, reference=self.reference, historical=True), self.produced)
        with self.assertRaises(WorkflowError):
            composition.prepare(self.run, self.execution, expected_outer_head=self.f.base, session="owner")
        # Simulated ordinary same-plan basis owner publication, followed by the
        # real composition owner rerunning its unchanged process checks.
        following = self.new[self.execution]
        sha = engine.canonical_digest(following)
        write(self.run / "bases" / self.execution / (sha + ".json"), following)
        write(self.run / "objective-impact/execution" / (self.execution + ".json"), {
            "sha256": sha, "path": f"bases/{self.execution}/{sha}.json"})
        self.f.checks[self.execution]["basis_sha256"] = sha
        count = len(self.f.counter.read_text().splitlines())
        current = self.f.compose(self.execution)
        self.assertNotEqual(current["reference"], self.reference)
        self.assertEqual(current["intent"]["generation"], 2)
        self.assertEqual(current["intent"]["predecessor"], self.reference)
        self.assertEqual(len(self.f.counter.read_text().splitlines()), count + 1)
        self.assertEqual(recovery.supersession(self.run, self.reference)["candidate"]["new_basis_sha256"], sha)

    def test_active_child_or_resource_owner_denial_prevents_any_publication(self):
        for owner in ("workflow_validation.require_quiescent", "workflow_resources.require_released"):
            with self.subTest(owner=owner), mock.patch(owner, side_effect=WorkflowError("LIVE", "owned resource remains")), \
                 self.assertRaises(WorkflowError):
                self.supersede()
            self.assertFalse((self.root / "helper-supersession.json").exists())
            self.assertEqual(read(self.root / "operation.json")["status"], "verified")

    def test_factory_quiescence_accepts_only_verified_supersession(self):
        from workflow_factory import _quiescent
        with mock.patch("workflow_objectives._writers_quiescent"), self.assertRaises(WorkflowError):
            _quiescent(self.run)
        self.supersede()
        with mock.patch("workflow_objectives._writers_quiescent"):
            _quiescent(self.run)
        journal = read(self.root / "helper-supersession.json")
        journal["candidate"]["new_basis"]["plan_digest"] = "0" * 64
        write(self.root / "helper-supersession.json", journal)
        with mock.patch("workflow_objectives._writers_quiescent"), self.assertRaises(WorkflowError):
            _quiescent(self.run)

    def test_historical_replay_does_not_need_pending_budget_or_current_basis(self):
        first = self.supersede()
        from workflow_support_revision import _repair_owner
        with mock.patch.object(_repair_owner(), "_pending_repair", side_effect=AssertionError("historical budget")), \
             mock.patch.object(recovery, "_basis_pair", side_effect=AssertionError("historical basis")):
            self.assertEqual(self.supersede(), first)

    def test_partial_publication_requires_exact_current_inputs_and_active_dispatch(self):
        writer = recovery.write
        def interrupted(path, value, **kwargs):
            if path.name == "operation.json" and value.get("status") == "superseded":
                raise RuntimeError("journal-before-projection")
            return writer(path, value, **kwargs)
        with mock.patch.object(recovery, "write", side_effect=interrupted), self.assertRaisesRegex(RuntimeError, "journal-before"):
            self.supersede()
        self.assertTrue((self.root / "helper-supersession.json").exists())
        self.assertEqual(read(self.root / "operation.json")["status"], "verified")
        from workflow_support_revision import _repair_owner
        with mock.patch.object(_repair_owner(), "_pending_repair", side_effect=WorkflowError("REPAIR_NOT_AUTHORIZED", "inactive")), \
             self.assertRaises(WorkflowError):
            self.supersede()
        self.assertEqual(self.supersede()["status"], "superseded")

    def test_stale_nonhelper_cross_execution_or_unreviewed_changes_reject_before_effect(self):
        original = copy.deepcopy(self.new)
        for change in (lambda: self.new[self.execution].update(plan_digest="c" * 64),
                       lambda: self.new[self.repair_execution]["identities"].update({self.helper: "c" * 64}),
                       lambda: self.new[self.execution]["identities"].update({"/foreign/helper.py": "d" * 64}),
                       lambda: self.new[self.execution]["identities"].clear()):
            self.new = copy.deepcopy(original)
            change()
            with self.assertRaises(WorkflowError):
                self.supersede()
            self.assertFalse((self.root / "helper-supersession.json").exists())
        self.new = original
        write(self.review, {**read(self.review), "files": {}})
        with self.assertRaises(WorkflowError):
            self.supersede()

    def test_live_producer_or_foreign_termination_cannot_supersede(self):
        operation = read(self.root / "operation.json")
        write(self.root / "operation.json", dict(operation, status="validating"))
        with self.assertRaises(WorkflowError):
            self.supersede()
        write(self.root / "operation.json", operation)
        evidence = read(self.evidence)
        for changes in ({"local_group_quiescent": False}, {"observer_session_sha256": "0" * 64},
                        {"composition_sha256": "0" * 64}):
            write(self.evidence, dict(evidence, **changes))
            with self.assertRaises(WorkflowError):
                self.supersede()
            self.assertFalse((self.root / "helper-supersession.json").exists())
        write(self.evidence, evidence)
        proof = self.run / evidence["evidence"]["producer"]["path"]
        write(proof, {**read(proof), "native_handle": "foreign"})
        with self.assertRaises(WorkflowError):
            self.supersede()

    def test_historical_tamper_is_rejected_and_no_failure_is_fabricated(self):
        self.supersede()
        self.assertFalse((self.root / "failure.json").exists())
        value = read(self.root / "attempt.json")
        value["outcomes"][0]["result"]["outcome"] = "failed"
        write(self.root / "attempt.json", value)
        with self.assertRaises(WorkflowError):
            recovery.supersession(self.run, self.reference)


if __name__ == "__main__":
    unittest.main()
