"""Pure continuation proof tests; native identity, basis and Git reads are synthetic."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

import repair_helper_continuation as helper
import test_repair_control as fixture

owner = fixture.repair_control


class HelperContinuationTests(unittest.TestCase):
    def setUp(self):
        self.machine = fixture.RepairControlTests()
        self.machine.setUp()
        self.addCleanup(self.machine.tearDown)
        self.addCleanup(self.machine.doCleanups)
        self.run = self.machine.run_dir
        self.execution = "FEAT-001"
        self.head = "a" * 40
        self.catalog = Path(helper.__file__).resolve().parents[2]
        self.phase_path = str(self.catalog / helper._PHASE)
        current_source = Path(self.phase_path).read_bytes()
        assert current_source.count(helper._NEW) == 1
        original_source = current_source.replace(helper._NEW, helper._OLD)
        self.before_ref = self.put("context/phase-before.py", original_source)
        self.after_ref = self.put("context/phase-after.py", current_source)
        self.old_basis = {"schema": "workflow/objective-impact-execution-basis-v3", "execution_id": self.execution,
                          "plan_digest": "4" * 64, "owner": "agentic-sdlc", "identities": {self.phase_path: self.before_ref["sha256"]}}
        self.new_basis = {**self.old_basis, "identities": {self.phase_path: self.after_ref["sha256"]}}
        self.old_id = helper._basis_digest(self.old_basis)
        self.new_id = helper._basis_digest(self.new_basis)
        old_ref = self.put(f"bases/{self.execution}/{self.old_id}.json", self.old_basis)
        new_ref = self.put(f"bases/{self.execution}/{self.new_id}.json", self.new_basis)
        self.old_fp = {"requirements": "sha256:" + "2" * 64, "design": "sha256:" + "3" * 64,
                       "plan": "sha256:" + "4" * 64, "basis": "sha256:" + self.old_id}
        self.new_fp = {**self.old_fp, "basis": "sha256:" + self.new_id}
        self.put("current-state.json", {"fingerprint_ids": self.fingerprint_ids(self.old_fp)})
        commit = mock.patch.object(owner, "_current_revalidation_commit", return_value=self.head)
        commit.start()
        self.addCleanup(commit.stop)
        payload = fixture.failure_payload(proposed="TEST_DEFECT", lifecycle="active_task", commit=self.head)
        payload["fingerprints"] = self.old_fp
        original = self.machine.record_event(payload)
        classified = self.machine.classify(original)
        dispatch = owner.begin_remediation(self.run, self.execution, classified["classification_id"],
                                           "localized", "Correct the plan input.", "evidence/plan.json")
        owner.complete_remediation(self.run, self.execution, dispatch["attempt"]["dispatch_id"],
                                   "succeeded", "evidence/plan-result.json")
        required = owner._load_control(self.run, self.execution)["revalidation"]["required"]
        for index, row in enumerate(required[:7]):
            evidence = fixture.revalidation_payload(self.run, row["surface"], index, commit=self.head, fingerprints=self.old_fp)
            owner.record_revalidation(self.run, evidence)
        self.archived_cursor = copy.deepcopy(owner._load_control(self.run, self.execution)["revalidation"])
        owner._workflow_engine()
        import workflow_phase as phase
        self.phase = phase
        self.run_record = {"run_id": self.run.name, "project_id": "fixture", "owner": "agentic-sdlc", "project_root": str(self.run)}
        self.put("run.json", self.run_record)
        authority = mock.patch("workflow_objectives.authorize_coordinator",
                               return_value=(self.run_record, {"revisions": [{"sha256": "a" * 64}]}))
        authority.start()
        self.addCleanup(authority.stop)
        initial = phase.register(self.run, self.execution, objective_sha256="a" * 64, session="fixture")
        original_state = {**initial, "checkpoint_id": "checkpoint-0002", "current_phase": "sdlc-update-documents",
                          "fingerprint_ids": self.fingerprint_ids(self.old_fp)}
        phase.publish(self.run, self.execution, original_state, self.old_fp,
                      expected_sha256=helper._phase_digest(initial), session="fixture")
        failure = {"execution_id": self.execution, "status": "failed", "exit_code": 1,
                   "operation": "workflow_phase.publish after documentation",
                   "observed": "PHASE_STATE_INVALID: invalid phase fields", "cursor": self.archived_cursor,
                   "failing_input_fields": {"checkpoint_id": "checkpoint-0003", "current_phase": "align", "next_recommended_skill": "align"},
                   "source_path": self.phase_path, "source_sha256": self.before_ref["sha256"],
                   "predecessor_checkpoint": "checkpoint-0002", "predecessor_sha256": helper._phase_digest(original_state)}
        failure_ref = self.put("evidence/phase-failure.json", failure)
        payload = fixture.failure_payload(proposed="VALIDATION_DEFECT", commit=self.head,
                                  component="phase validator", operation="publish checkpoint", error_class="phase token",
                                  independent="A distinct phase validator failed after the prior gates passed.")
        payload.update(fingerprints=self.old_fp, phase="sdlc-validate-codes",
                       evidence_digests={"failure": "sha256:" + failure_ref["sha256"]})
        self.event = self.machine.record_event(payload)
        self.classification = self.machine.classify(self.event)
        admitted = owner.begin_remediation(self.run, self.execution, self.classification["classification_id"],
                                           "localized", "Repair only canonical token validation.", "evidence/phase-failure.json")
        self.dispatch_id = admitted["attempt"]["dispatch_id"]
        transition = owner._digest({"action": "record-failure", "event_id": self.event["event_id"]})
        archive_ref = self.ref(f"repairs/{self.execution}/cursor-archives/{transition}.json")
        self.repair = {"schema": "agentic-sdlc/repair-state-pointer-v1", "control": f"repairs/{self.execution}/repair-control.json",
                       "classification": f"repairs/{self.execution}/classifications/{self.classification['classification_id']}.json",
                       "failure_event": f"repairs/{self.execution}/events/{self.event['event_id']}.json", "diagnosis": None}
        previous = {**original_state, "checkpoint_id": "checkpoint-0003", "current_phase": "sdlc-validate-codes",
                    "repair": self.repair, "fingerprint_ids": self.fingerprint_ids(self.new_fp)}
        phase.publish(self.run, self.execution, previous, self.new_fp,
                      expected_sha256=helper._phase_digest(original_state), session="fixture")
        self.success = {**previous, "checkpoint_id": "checkpoint-0004", "current_phase": "align", "next_recommended_skill": "align"}
        phase.publish(self.run, self.execution, self.success, self.new_fp,
                      expected_sha256=helper._phase_digest(previous), session="fixture")
        intent = {"before": helper._phase_digest(previous), "checkpoint": {"state": self.success, "fingerprints": self.new_fp}}
        delta = {"path": self.phase_path, "before": self.before_ref["sha256"], "after": self.after_ref["sha256"],
                 "before_source": self.before_ref, "after_source": self.after_ref}
        source_ref = self.source_review([delta])
        self.review = {"schema": helper.REVIEW, "execution_id": self.execution, "rule": helper.RULE,
                       "dispatch_id": self.dispatch_id, "archive": archive_ref, "old_basis": old_ref, "new_basis": new_ref,
                       "failure": failure_ref, "publication": self.ref(f"phase/{self.execution}/publications/{helper._phase_digest(intent)}.json"),
                       "predecessor": self.ref(f"phase/{self.execution}/checkpoints/checkpoint-0003.json"),
                       "helper_delta": [delta], "source_review": source_ref}
        self.review_ref = self.put("context/review.json", self.review)
        self.put("current-state.json", {"fingerprint_ids": self.fingerprint_ids(self.new_fp)})
        engine = owner._workflow_engine()
        coordinator = mock.patch.object(engine, "_load_coordinator", return_value={"status": "integrated"})
        basis = mock.patch.object(engine, "_verify_execution_objective_impact", side_effect=lambda *_: self.new_basis)
        coordinator.start()
        basis.start()
        self.addCleanup(coordinator.stop)
        self.addCleanup(basis.stop)

    @staticmethod
    def fingerprint_ids(values):
        return [f"{key}:{value}" for key, value in sorted(values.items())]

    def put(self, name, value):
        path = self.run / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else (json.dumps(value, sort_keys=True, indent=2) + "\n").encode())
        path.chmod(0o600)
        return self.ref(name)

    def ref(self, name):
        return {"reference": name, "sha256": hashlib.sha256((self.run / name).read_bytes()).hexdigest()}

    def source_review(self, rows):
        reviewed = [{key: row[key] for key in ("path", "before", "after")} | {
            "contract": helper._CONTRACTS[Path(row["path"]).relative_to(self.catalog).as_posix()]} for row in rows]
        return self.put("context/source-review.json", {"schema": helper.SOURCE_REVIEW, "scope": helper.RULE,
                                                       "status": "reviewed", "reviewed_rows": reviewed})

    def prepare(self):
        self.review_ref = self.put("context/review.json", self.review)
        return helper.prepare(owner, self.run, self.execution, self.dispatch_id, self.review_ref)

    def test_actual_phase_publication_produces_retained_receipts_not_new_passes(self):
        before = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        ref = self.prepare()
        proof = helper.verify(owner, self.run, self.execution, ref, current=True)
        self.assertEqual(len(proof["retained_prefix"]), 7)
        self.assertEqual(proof["required"][7]["next_recommended_skill"], "align")
        self.assertTrue(proof["validator"]["publication_verified"])
        self.assertFalse(proof["validator"]["failed_payload_available"])
        self.assertEqual(proof["invalidations"], owner._load_control(self.run, self.execution)["invalidations"])
        self.assertEqual(ref, self.prepare())
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        self.assertEqual(len(list((self.run / f"repairs/{self.execution}/helper-continuations").glob("*.json"))), 1)

    def test_historical_read_never_loads_current_control_or_live_helper(self):
        ref = self.prepare()
        with mock.patch.object(owner, "_load_control", side_effect=AssertionError("live control read")), \
                mock.patch.object(owner, "_verify_revalidation_authority", side_effect=AssertionError("recursive gate read")), \
                mock.patch.object(helper, "_current", side_effect=AssertionError("live owner read")):
            self.assertEqual(helper.verify(owner, self.run, self.execution, ref)["repair"]["dispatch_id"], self.dispatch_id)

    def test_historical_routes_remain_readable_after_current_route_refresh(self):
        ref = self.prepare()
        with mock.patch.dict(owner.REVALIDATION_ROUTES, {"alignment": "review-alignment"}):
            proof = helper.verify(owner, self.run, self.execution, ref)
            self.assertEqual(proof["required"][7]["next_recommended_skill"], "align")
            with self.assertRaisesRegex(owner.RepairControlError, "current revalidation route"):
                helper.verify(owner, self.run, self.execution, ref, current=True)

    def test_unsettled_current_basis_denies_without_losing_history(self):
        ref = self.prepare()
        engine = owner._workflow_engine()
        with mock.patch.object(engine, "_verify_execution_objective_impact", return_value=self.old_basis):
            with self.assertRaisesRegex(owner.RepairControlError, "current settled helper basis"):
                helper.verify(owner, self.run, self.execution, ref, current=True)
            helper.verify(owner, self.run, self.execution, ref)

    def test_publication_cas_and_repair_pointer_cannot_be_rebound(self):
        original = json.loads((self.run / self.review["publication"]["reference"]).read_text())
        for change in ("cas", "repair"):
            with self.subTest(change=change):
                altered = copy.deepcopy(original)
                if change == "cas":
                    altered["before"] = "f" * 64
                else:
                    altered["checkpoint"]["state"]["repair"]["classification"] = "repairs/FEAT-999/classifications/foreign.json"
                name = f"phase/{self.execution}/publications/{helper._phase_digest(altered)}.json"
                self.review["publication"] = self.put(name, altered)
                with self.assertRaises(owner.RepairControlError):
                    self.prepare()

    def test_duplicate_json_and_symlinked_review_deny(self):
        duplicate = self.put("context/duplicate.json", b'{"schema":"one","schema":"two"}')
        with self.assertRaisesRegex(owner.RepairControlError, "duplicate fields"):
            helper.prepare(owner, self.run, self.execution, self.dispatch_id, duplicate)
        link = self.run / "context/link.json"
        link.symlink_to(self.run / self.review_ref["reference"])
        with self.assertRaisesRegex(owner.RepairControlError, "symlinked"):
            helper.prepare(owner, self.run, self.execution, self.dispatch_id,
                           {"reference": "context/link.json", "sha256": self.review_ref["sha256"]})

    def test_fifo_input_denies_without_waiting_for_a_writer(self):
        os.mkfifo(self.run / "context/pipe.json", 0o600)
        script = """import sys
from pathlib import Path
import repair_helper_continuation as helper
from test_repair_control import repair_control as owner
try:
    helper._bytes(owner, Path(sys.argv[1]), 'context/pipe.json', {'context'})
except owner.RepairControlError as error:
    print(error.code)
    raise SystemExit(0)
raise SystemExit(2)
"""
        result = subprocess.run([sys.executable, "-B", "-c", script, str(self.run)],
                                cwd=Path(helper.__file__).parent, capture_output=True, text=True, timeout=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "REPAIR_NOT_AUTHORIZED")

    def test_phase_semantic_change_denied_with_fully_rebound_hashes(self):
        raw = (self.run / self.after_ref["reference"]).read_bytes() + b"# unrelated semantic scope\n"
        after = self.put("context/phase-after.py", raw)
        self.review["helper_delta"][0].update(after=after["sha256"], after_source=after)
        self.new_basis["identities"][self.phase_path] = after["sha256"]
        identity = helper._basis_digest(self.new_basis)
        self.review["new_basis"] = self.put(f"bases/{self.execution}/{identity}.json", self.new_basis)
        self.review["source_review"] = self.source_review(self.review["helper_delta"])
        with self.assertRaisesRegex(owner.RepairControlError, "outside the approved token"):
            self.prepare()

    def test_nonhelper_basis_drift_denied(self):
        self.new_basis["plan_digest"] = "9" * 64
        identity = helper._basis_digest(self.new_basis)
        self.review["new_basis"] = self.put(f"bases/{self.execution}/{identity}.json", self.new_basis)
        with self.assertRaisesRegex(owner.RepairControlError, "non-helper"):
            self.prepare()

    def test_original_gate_evidence_or_completion_cannot_disappear(self):
        ref = self.prepare()
        gate = self.run / f"evidence/{self.execution}/plan.json"
        old = gate.read_bytes()
        gate.write_bytes(old + b" ")
        with self.assertRaises(owner.RepairControlError):
            helper.verify(owner, self.run, self.execution, ref)
        gate.write_bytes(old)
        completion = self.run / f"repairs/{self.execution}/completions/{self.archived_cursor['repair_dispatch_id']}.json"
        completion.unlink()
        with self.assertRaises(owner.RepairControlError):
            helper.verify(owner, self.run, self.execution, ref)

    def test_missing_or_replaced_continuation_is_not_replay(self):
        ref = self.prepare()
        path = self.run / ref["reference"]
        original = path.read_bytes()
        path.write_bytes(original + b" ")
        with self.assertRaises(owner.RepairControlError):
            helper.verify(owner, self.run, self.execution, ref)
        path.unlink()
        with self.assertRaises(owner.RepairControlError):
            helper.verify(owner, self.run, self.execution, ref)

    def test_rehashed_original_completion_cannot_change_after_preparation(self):
        ref = self.prepare()
        name = f"repairs/{self.execution}/completions/{self.archived_cursor['repair_dispatch_id']}.json"
        original = (self.run / name).read_bytes()
        changed = json.loads(original)
        changed["active_seconds_delta"] += 1
        changed["sha256"] = owner._digest({key: value for key, value in changed.items() if key != "sha256"})
        self.put(name, changed)
        with self.assertRaisesRegex(owner.RepairControlError, "immutable evidence"):
            helper.verify(owner, self.run, self.execution, ref)
        (self.run / name).write_bytes(original)
        helper.verify(owner, self.run, self.execution, ref)

    def test_false_source_review_and_alias_or_oversized_inputs_deny(self):
        self.review["source_review"] = self.put("context/source-review.json", {"schema": helper.SOURCE_REVIEW,
            "scope": helper.RULE, "status": "reviewed", "reviewed_rows": []})
        with self.assertRaises(owner.RepairControlError):
            self.prepare()
        for name in ("../escape.json", "/tmp/foreign.json", "context/../context/review.json"):
            with self.subTest(name=name), self.assertRaises(owner.RepairControlError):
                helper.prepare(owner, self.run, self.execution, self.dispatch_id,
                               {"reference": name, "sha256": "a" * 64})
        oversized = self.put("context/oversized.json", b" " * (helper.LIMIT + 1))
        with self.assertRaises(owner.RepairControlError):
            helper.prepare(owner, self.run, self.execution, self.dispatch_id, oversized)

    def test_current_publication_may_not_be_replaced_but_history_remains_valid(self):
        ref = self.prepare()
        later = {**self.success, "checkpoint_id": "checkpoint-0005", "current_phase": "sdlc-validate-codes"}
        self.phase.publish(self.run, self.execution, later, self.new_fp,
                           expected_sha256=helper._phase_digest(self.success), session="fixture")
        self.assertEqual(len(helper.verify(owner, self.run, self.execution, ref)["retained_prefix"]), 7)
        with self.assertRaisesRegex(owner.RepairControlError, "current authoritative checkpoint"):
            helper.verify(owner, self.run, self.execution, ref, current=True)

    def test_cycle_guard_and_missing_publication_deny(self):
        ref = self.prepare()
        with mock.patch.object(helper, "_derive", side_effect=lambda *_: helper.verify(owner, self.run, self.execution, ref)):
            with self.assertRaisesRegex(owner.RepairControlError, "cycle or depth"):
                helper.verify(owner, self.run, self.execution, ref)
        (self.run / self.review["publication"]["reference"]).unlink()
        with self.assertRaises(owner.RepairControlError):
            helper.verify(owner, self.run, self.execution, ref)


if __name__ == "__main__":
    unittest.main()
