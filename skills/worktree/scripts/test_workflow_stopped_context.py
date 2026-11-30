"""Real-Git stopped diagnostic proof; native termination uses explicit fixtures."""

import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_support_revision as support
from workflow_state import WorkflowError, digest, read, write
import test_workflow_support_revision as revisions


class StoppedContextTests(unittest.TestCase):
    def fixture(self):
        case = revisions.SupportRevisionTests()
        self.addCleanup(case.doCleanups)
        return case.fixture()

    def context(self, fx, *, admitted=None, review=True, session=None):
        f, assignment, receipt, _, review_path, _, _ = fx
        return support.stopped_failure_context(
            f.run_dir, "FEAT-001", assignment, read(receipt)["receipt_sha256"], session or f.session,
            review_path=review_path if review else None, admitted=admitted)

    def test_reviewed_drift_is_diagnostic_only_and_replays_without_state_effects(self):
        fx = self.fixture()
        f, assignment, _, _, _, _, _ = fx
        from workflow_worker_results import _context
        with self.assertRaises(engine.ExecutionError):
            _context(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        before = {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")}
        state, receipt, proof = self.context(fx)
        self.assertEqual(self.context(fx, admitted=proof), (state, receipt, proof))
        self.assertEqual(proof["basis_sha256"], assignment["basis_sha256"])
        self.assertNotEqual(proof["observed_basis_sha256"], proof["basis_sha256"])
        self.assertEqual(proof["helper_review"]["reference"], "context/helper-review.json")
        self.assertEqual(before, {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")})
        # Successful diagnostic proof does not relax the ordinary worker owner.
        with self.assertRaises(engine.ExecutionError):
            _context(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        import workflow_task_acceptance as acceptance
        with self.assertRaises(engine.ExecutionError):
            acceptance.produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
                               "receipt-native-stub-TASK-001")
        self.assertFalse(list((f.run_dir / "task-acceptance/operations").glob("*.json")))

    def test_unchanged_helpers_need_no_review_and_cannot_replay_changed_proof(self):
        fx = self.fixture()
        f, assignment, _, _, _, _, _ = fx
        changed = self.context(fx)[2]
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        with mock.patch.object(impact, "_identity_files", return_value=old["identities"]):
            proof = self.context(fx, review=False)[2]
            self.assertIsNone(proof["helper_review"])
            self.assertEqual(proof["basis_sha256"], proof["observed_basis_sha256"])
            self.assertEqual(proof["helper_delta_sha256"], digest({}))
            with self.assertRaisesRegex(WorkflowError, "stale review"):
                self.context(fx)
            with self.assertRaisesRegex(WorkflowError, "frozen stopped"):
                self.context(fx, review=False, admitted=changed)

    def test_missing_partial_foreign_or_changed_review_is_denied(self):
        fx = self.fixture()
        f, assignment, receipt, _, review_path, _, _ = fx
        proof = self.context(fx)[2]
        with self.assertRaisesRegex(WorkflowError, "exact passing review"):
            self.context(fx, review=False)
        original = read(review_path)
        for field, value in (("files", {}), ("candidate_sha256", "0" * 64),
                             ("old_assignment_digest", "0" * 64), ("security_review", "failed")):
            with self.subTest(field=field):
                write(review_path, {**original, field: value})
                with self.assertRaises(WorkflowError):
                    self.context(fx)
        write(review_path, {**original, "checks": [{"command": "different passing evidence", "outcome": "passed"}]})
        with self.assertRaisesRegex(WorkflowError, "frozen stopped"):
            self.context(fx, admitted=proof)
        write(review_path, original)
        for path in (f.run_dir, f.run_dir / "context/../context/helper-review.json", f.run_dir / "evidence/helper.json"):
            with self.subTest(path=path.name), self.assertRaises(WorkflowError):
                support.stopped_failure_context(f.run_dir, "FEAT-001", assignment,
                    read(receipt)["receipt_sha256"], f.session, review_path=path)

    def test_candidate_or_index_drift_cannot_reuse_frozen_review(self):
        fx = self.fixture()
        f, assignment, _, _, review_path, _, _ = fx
        proof = self.context(fx)[2]
        worker = Path(assignment["worktree"])
        target = worker / assignment["write_claims"][0]["path"]
        before = target.read_bytes()
        target.write_bytes(before + b"\n# additional authored change\n")
        with self.assertRaisesRegex(WorkflowError, "exact passing evidence"):
            self.context(fx)
        review = read(review_path)
        review["candidate_sha256"] = digest(support._candidate(engine._load_coordinator(f.run_dir, "FEAT-001"), assignment))
        write(review_path, review)
        with self.assertRaisesRegex(WorkflowError, "frozen stopped"):
            self.context(fx, admitted=proof)
        target.write_bytes(before)
        engine.git(worker, ["add", "-A"], "stage fixture candidate")
        engine.git(worker, ["update-index", "--assume-unchanged", assignment["write_claims"][0]["path"]], "hide fixture path")
        with self.assertRaises(WorkflowError):
            self.context(fx)
        engine.git(worker, ["update-index", "--no-assume-unchanged", assignment["write_claims"][0]["path"]], "restore fixture path")

    def test_termination_receipt_authority_and_quiescence_are_required(self):
        fx = self.fixture()
        f, assignment, _, termination, _, _, _ = fx
        original = read(termination)
        for field, value in (("status", "running"), ("observer_session_hash", "0" * 64)):
            with self.subTest(field=field):
                write(termination, {**original, field: value})
                with self.assertRaises(WorkflowError):
                    self.context(fx)
        write(termination, original)
        with self.assertRaises(WorkflowError):
            self.context(fx, session="foreign-coordinator")
        import workflow_resources as resources
        assignment_path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        with mock.patch.object(impact, "_identity_files", return_value=old["identities"]):
            resources.acquire(f.home, assignment_path, "test-a", "receipt-native-stub-TASK-001")
        try:
            with self.assertRaisesRegex(WorkflowError, "released runtime leases"):
                self.context(fx)
        finally:
            resources.release(f.home, assignment_path, "test-a", "receipt-native-stub-TASK-001")
        operation = f.run_dir / "execution/FEAT-001/validation/operations/active.json"
        write(operation, {"status": "running", "target": {}})
        with self.assertRaisesRegex(WorkflowError, "not quiescent"):
            self.context(fx)
        operation.unlink()
        path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        state = read(path)
        write(path, {**state, "status": support.PENDING})
        with self.assertRaises(WorkflowError):
            self.context(fx)

    def test_nonhelper_drift_other_slots_and_stale_basis_are_denied(self):
        fx = self.fixture()
        f, assignment, _, _, _, _, _ = fx
        old = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        changed = copy.deepcopy(old)
        changed["plan_digest"] = "0" * 64
        with mock.patch.object(support, "_basis", return_value=changed):
            with self.assertRaisesRegex(WorkflowError, "objective, specifications"):
                self.context(fx)
        changed = copy.deepcopy(old)
        changed["identities"]["/foreign/helpers/unsafe.py"] = "0" * 64
        with mock.patch.object(support, "_basis", return_value=changed):
            with self.assertRaisesRegex(WorkflowError, "product instructions"):
                self.context(fx)
        wave_path = engine.wave_path(f.run_dir, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        write(wave_path, {**wave, "active_task_ids": ["TASK-001", "TASK-002"]})
        with self.assertRaisesRegex(WorkflowError, "wave membership is invalid"):
            self.context(fx)
        write(wave_path, wave)
        pointer = f.run_dir / "objective-impact/execution/FEAT-001.json"
        write(pointer, {**read(pointer), "sha256": "0" * 64})
        with self.assertRaisesRegex(WorkflowError, "no longer selected"):
            self.context(fx)


if __name__ == "__main__":
    unittest.main()
