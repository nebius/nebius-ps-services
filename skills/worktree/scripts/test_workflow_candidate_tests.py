"""Real Git eligibility/recovery; native exits and classifier seams are fixtures."""

from test_workflow_fixture import phase_checkpoint

import copy
import hashlib
import os
from pathlib import Path
import unittest
from unittest import mock

import workflow_candidate_tests as candidate
import workflow_execution as engine
import workflow_impact as impact
import workflow_reconcile as reconcile
import workflow_support_revision as support
import workflow_task_acceptance as acceptance
from workflow_objectives import session_hash
from workflow_state import WorkflowError, read, write
import test_workflow_contracts as fixtures
from test_workflow_fixture import prepare_execution, seed_validation
from test_workflow_task_acceptance import criterion


def candidate_fixture(case, *, protected=False):
    """Return fixture, assignment, blocked receipt, termination, exact test paths.

    Claims/policy precede preparation. Baseline tests use the real TDD seal;
    candidate changes precede blocked-result intake. No immutable assignment edit.
    """
    f = fixtures.DirectExecutionTests("test_aggregation_consumes_real_producer_basis_and_rejects_tampering")
    f.workflow_owner = "agentic-sdlc"
    f.setUp()
    case.addCleanup(f.doCleanups)
    case.addCleanup(f.tearDown)
    f.plan.write_text(f.plan.read_text().split("### TASK-002")[0].replace(
        "- Write claims: exact: a.txt", "- Write claims: exact: a.txt; prefix: tests/candidate"))
    from workflow_validation import plan_path
    validation = read(plan_path(f.plan))
    validation["task_checks"] = {"TASK-001": validation["task_checks"]["TASK-001"]}
    write(plan_path(f.plan), validation)
    seed_validation(f.plan)
    f.plan.chmod(0o600)
    f.plan.with_suffix(".md.lock").chmod(0o600)
    policy = read(acceptance.policy_path(f.plan))
    policy["tasks"]["TASK-001"]["criteria"] = [criterion()]
    baseline = b"def test_existing():\n    assert True\n"
    if protected:
        definition = criterion("protected-container")
        definition["check"] = {
            "kind": "container", "image": "sha256:" + "a" * 64, "platform": "linux/arm64", "uid": 1000,
            "collect_argv": ["python", "-m", "pytest", "--collect-only"],
            "run_argv": ["python", "-m", "pytest"],
            "execution_policy": {"observation_interval_seconds": 30, "deadline": None},
            "suite_sha256": "a" * 64,
            "harness": {"tests/candidate/test_existing.py": hashlib.sha256(baseline).hexdigest()},
            "runner": {"name": "pytest", "version": "synthetic"}, "resource": "test-a"}
        policy["tasks"]["TASK-001"]["criteria"].append(definition)
    write(acceptance.policy_path(f.plan), policy)
    coordinator = prepare_execution(f.run_dir, f.project, "FEAT-001", f.plan, 4, session=f.session)
    integration = Path(coordinator["integration_worktree"])
    (integration / "tests/candidate").mkdir(parents=True)
    for name in ("test_existing.py", "test_unchanged.py"):
        (integration / "tests/candidate" / name).write_bytes(baseline)
    engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: candidate repair baseline")
    assignment, = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
    f.result_start(assignment)
    f.result_write(assignment)
    worker = Path(assignment["worktree"])
    files = ["tests/candidate/test_existing.py", "tests/candidate/test_new.py"]
    (worker / files[0]).write_text("def test_existing():\n    assert 1 == 2\n")
    (worker / files[1]).write_text("def test_new():\n    assert 1 == 2\n")
    receipt, termination, _ = f.result_ingest(assignment, "blocked")
    current = {"run_id": f.run_dir.name, "project_id": read(f.run_dir / "run.json")["project_id"],
               "current_execution": "FEAT-001", "checkpoint_id": "checkpoint-0099",
               "current_phase": "sdlc-tdd", "status": "running", "fingerprint_ids": [
                   "requirements:sha256:" + "a" * 64, "design:sha256:" + "b" * 64,
                   "plan:sha256:" + assignment["plan_digest"], "basis:sha256:" + assignment["basis_sha256"]]}
    phase_checkpoint(f.run_dir, current)
    write(f.run_dir / "checkpoints/checkpoint-0099.json", current)
    write(f.run_dir / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0099",
                                               "path": "checkpoints/checkpoint-0099.json"})
    return f, assignment, receipt, termination, files


ERRORS = (WorkflowError, engine.ExecutionError)


class CandidateTestTests(unittest.TestCase):
    def context(self, fx, *, files=None, admitted=None, session=None):
        f, assignment, receipt, _, selected = fx
        return candidate.candidate_test_context(f.run_dir, "FEAT-001", assignment,
            read(receipt)["receipt_sha256"], session or f.session,
            selected if files is None else files, admitted=admitted)

    def test_exact_new_and_changed_source_proof_has_no_publication_effect(self):
        fx = candidate_fixture(self)
        f, assignment, receipt, _, files = fx
        before = {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")}
        proof = self.context(fx)
        self.assertIsNotNone(proof["files"][files[0]]["before"])
        self.assertIsNone(proof["files"][files[1]]["before"])
        self.assertEqual(proof["base_head"], assignment["base_head"])
        self.assertEqual(self.context(fx, admitted=proof), proof)
        self.assertEqual(candidate.revalidate_candidate_test_context(f.run_dir, "FEAT-001", assignment,
                         read(receipt)["receipt_sha256"], proof), proof)
        self.assertEqual(before, {str(p.relative_to(f.run_dir)): p.read_bytes() for p in f.run_dir.rglob("*.json")})
        with self.assertRaises(ERRORS):
            self.context(fx, session="foreign-coordinator")

    def test_non_test_unchanged_outside_and_noncanonical_paths_are_denied(self):
        fx = candidate_fixture(self)
        for files in ([], [fx[4][0]] * 2, ["../test_escape.py"], ["/tests/test_escape.py"],
                      ["tests//candidate/test_new.py"], ["a.txt"], ["tests/candidate/test_unchanged.py"],
                      ["tests/candidate/conftest.py"], ["tests/candidate/fixtures/test_helper.py"],
                      ["tests/candidate/vitest.config.ts"], ["docs/design.md"], ["AGENTS.md"],
                      ["tests/candidate/\0test_bad.py"], ["tests/candidate/test_new.py"] * 33):
            with self.subTest(files=files), self.assertRaises(ERRORS):
                self.context(fx, files=files)
        outside = Path(fx[1]["worktree"]) / "tests/test_outside.py"
        outside.write_text("def test_outside():\n    assert True\n")
        with self.assertRaises(ERRORS):
            self.context(fx, files=["tests/test_outside.py"])

    def test_deleted_unsafe_binary_oversized_or_mode_changed_files_are_denied(self):
        fx = candidate_fixture(self)
        worker = Path(fx[1]["worktree"])
        path = worker / fx[4][0]
        original = path.read_bytes()
        for content in (b"\xff", b"\0", b"x" * (candidate.MAXIMUM_FILE + 1)):
            with self.subTest(size=len(content)):
                path.write_bytes(content)
                with self.assertRaises(ERRORS):
                    self.context(fx)
        path.write_bytes(original)
        path.chmod(0o755)
        with self.assertRaises(ERRORS):
            self.context(fx)
        path.chmod(0o644)
        path.unlink()
        with self.assertRaises(ERRORS):
            self.context(fx)
        path.symlink_to(worker / fx[4][1])
        with self.assertRaises(ERRORS):
            self.context(fx)
        path.unlink()
        os.link(worker / fx[4][1], path)
        with self.assertRaises(ERRORS):
            self.context(fx)

    def test_frozen_harness_and_declared_input_cannot_be_candidate_repairs(self):
        fx = candidate_fixture(self, protected=True)
        with self.assertRaisesRegex(ERRORS, "frozen acceptance"):
            self.context(fx)
        # The explicit-input reader is separately owned and verified against its
        # immutable digest. This seam proves its claims cannot be overlooked.
        original = candidate._protected
        def declared(run, assignment):
            protected, claims = original(run, assignment)
            return protected, [*claims, {"kind": "prefix", "path": "tests/candidate"}]
        with mock.patch.object(candidate, "_protected", side_effect=declared):
            with self.assertRaisesRegex(ERRORS, "declared input"):
                self.context(fx, files=[fx[4][1]])

    def test_frozen_proof_rejects_candidate_index_receipt_and_helper_drift(self):
        fx = candidate_fixture(self)
        f, assignment, receipt, _, files = fx
        proof = self.context(fx)
        worker, path = Path(assignment["worktree"]), Path(assignment["worktree"]) / files[1]
        before = path.read_bytes()
        path.write_bytes(before + b"# changed after admission\n")
        with self.assertRaisesRegex(ERRORS, "frozen candidate"):
            self.context(fx, admitted=proof)
        path.write_bytes(before)
        engine.git(worker, ["add", "-A"], "stage fixture candidate")
        with self.assertRaisesRegex(ERRORS, "frozen candidate"):
            self.context(fx, admitted=proof)
        engine.git(worker, ["reset", "--mixed", "HEAD"], "restore fixture index")
        with self.assertRaises(ERRORS):
            candidate.candidate_test_context(f.run_dir, "FEAT-001", assignment, "0" * 64, f.session, files)
        basis = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        changed = copy.deepcopy(basis["identities"])
        changed[str(Path(support.__file__))] = "f" * 64
        with mock.patch.object(impact, "_identity_files", return_value=changed):
            with self.assertRaisesRegex(ERRORS, "exact passing review"):
                self.context(fx)
        self.assertTrue(receipt.exists())

    def test_termination_runtime_and_evaluator_quiescence_are_mandatory(self):
        fx = candidate_fixture(self)
        f, assignment, _, termination, _ = fx
        original = read(termination)
        write(termination, {**original, "status": "running"})
        with self.assertRaises(ERRORS):
            self.context(fx)
        write(termination, original)
        import workflow_resources as resources
        path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        resources.acquire(f.home, path, "test-a", "receipt-native-stub-TASK-001")
        try:
            with self.assertRaisesRegex(ERRORS, "released runtime"):
                self.context(fx)
        finally:
            resources.release(f.home, path, "test-a", "receipt-native-stub-TASK-001")
        operation = f.run_dir / "execution/FEAT-001/validation/operations/active.json"
        write(operation, {"status": "running", "target": {}})
        with self.assertRaisesRegex(ERRORS, "not quiescent"):
            self.context(fx)

    def test_recovery_owners_recheck_before_claim_but_not_after_legitimate_edit(self):
        fx = candidate_fixture(self)
        f, assignment, receipt, termination, files = fx
        proof = self.context(fx)
        # Worktree seam only: classifier's actual capture/diagnosis/dispatch is
        # exercised by its separate complete real-Git integration suite.
        authority = {"classification": "TEST_DEFECT", "corrective_mode": "candidate_test_repair",
                     "candidate_test": proof, "dispatch_id": "f" * 64}
        owner = support._repair_owner()
        worker = Path(assignment["worktree"])
        path = worker / files[1]
        before = path.read_bytes()
        with mock.patch.object(owner, "worker_recovery_authority", return_value=authority):
            path.write_bytes(before + b"# stale before authorization\n")
            with self.assertRaisesRegex(ERRORS, "frozen candidate"):
                reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                    termination, f.session, session_hash("fresh-test-worker"))
            self.assertFalse(list((f.run_dir / "execution/FEAT-001/recoveries").glob("*.json")))
            path.write_bytes(before)
            reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                termination, f.session, session_hash("fresh-test-worker"))
            state_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
            state = state_path.read_bytes()
            path.write_bytes(before + b"# stale before claim\n")
            with self.assertRaises(ERRORS):
                engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-test-worker",
                    Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
            self.assertEqual(state_path.read_bytes(), state)
            path.write_bytes(before)
            engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-test-worker",
                Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
            path.write_text("def test_new():\n    assert 1 == 1\n")
            engine.heartbeat_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", assignment["assignment_digest"],
                                  "implementing", "fresh-test-worker", Path(assignment["scope_cwd"]))
            self.assertEqual(reconcile.observe_worker_repair(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                             ["repair_authority"], authority)
        self.assertEqual(read(state_path)["attempt"], 2)
        self.assertTrue(receipt.exists())


if __name__ == "__main__":
    unittest.main()
