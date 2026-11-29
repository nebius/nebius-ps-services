"""Published TEST carry survives a real later plan basis; native IDs are fixtures."""
import copy
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest import mock

import test_workflow_fixture as execution_fixtures
import test_workflow_test_obligations as fixtures
import workflow_capacity as capacity
import workflow_execution as engine
import workflow_objectives as objectives
import workflow_resources as resources
import workflow_task_acceptance as acceptance
import workflow_test_obligations as obligations
import workflow_validation as validation
from test_workflow_fixture import replan_future
from workflow_state import WorkflowError, digest, read, write

ERRORS = (OSError, WorkflowError, engine.ExecutionError)
_ORIGINAL_SEED_VALIDATION = execution_fixtures.seed_validation


def seed_covered_validation(plan):
    """Declare the fixture program's real final command before owner freezing."""
    _ORIGINAL_SEED_VALIDATION(plan)
    policy = read(acceptance.policy_path(plan))
    criterion = policy["tasks"]["TASK-001"]["criteria"][0]
    assert criterion["id"] == "core-check" and criterion["check"]["kind"] == "command"
    final_check = copy.deepcopy(criterion["check"]["definition"])
    final_check["id"] = "core-check"
    path = validation.plan_path(plan)
    checks = read(path)
    if not any(check["id"] == "core-check" for check in checks["final_checks"]):
        checks["final_checks"].append(final_check)
        write(path, checks)


@contextmanager
def fixture_environment():
    """Keep only synthetic CPU sampling stable; outer GCM protects real work."""
    def cpu_sample(memory):
        return {"status": "normal", "method": "host_load_average_1m",
                "observed_at": datetime.now(timezone.utc).isoformat(),
                "host_observed_at": memory["observed_at"], "host_method": memory["method"],
                "logical_cpus": 12, "load_average_1m": 0.0, "load_limit": 0.8 * 12}
    with ExitStack() as stack:
        stack.enter_context(mock.patch.object(execution_fixtures, "seed_validation", side_effect=seed_covered_validation))
        stack.enter_context(mock.patch.object(capacity, "_cpu_sample", side_effect=cpu_sample))
        yield


class HistoricalCarryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(fixture_environment())
        self.f = fixtures._TestFixture()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def test_first_delayed_observation_preserves_published_proof_and_current_guards(self):
        f = self.f
        f.revise()
        assignment = f.replacement()
        review = f.review(assignment)
        with self.assertRaises(ERRORS):
            obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", review, f.session)
        termination = f.finish(assignment)
        carry = obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", review, f.session)
        args = f.run, "SLICE-001", f.env_dispatch["dispatch_id"], carry["path"]
        proof = obligations.observe_replacement_verification(*args)
        carry_path = f.run / carry["path"]
        original_carry = carry_path.read_bytes()
        from workflow_worker_results import receipt_path
        blocked_path = receipt_path(f.assignment, f.blocked["attempt"])
        original_blocked = blocked_path.read_bytes()
        engine.integrate_wave(f.run, "SLICE-001", "WAVE-002")
        receipt = validation.produce(f.run, "SLICE-001", "WAVE-002", session=f.session)
        self.assertEqual(receipt["outcome"], "passed")
        engine.complete_wave(f.run, "SLICE-001", "WAVE-002", Path(receipt["receipt_path"]))
        f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded", "evidence/test-seal.json", 1)
        # Normal future planning advances the selected basis without modifying
        # any accepted assignment, carry, native receipt or test-seal history.
        coordinator = engine._load_coordinator(f.run, "SLICE-001")
        old_plan = Path(coordinator["plan_path"])
        plan = old_plan.with_name("SLICE-001.plan.v3.md")
        text = old_plan.read_text()
        block = text.split("### TASK-002", 1)[1].replace("- Depends on: none", "- Depends on: TASK-002")
        block = block.replace("exact: pair.py", "exact: NOTE.md").replace("code:pair", "code:notes")
        plan.write_text(text.replace("Plan v2", "Plan v3") + "\n### TASK-003" + block)
        plan.with_suffix(".md.lock").write_text("locked\n")
        policy = read(acceptance.policy_path(old_plan))
        policy["tasks"]["TASK-003"] = copy.deepcopy(policy["tasks"]["TASK-002"])
        criterion = policy["tasks"]["TASK-003"]["criteria"][0]
        criterion["id"] = "new-documentation-check"
        criterion["check"]["definition"]["argv"][-1] = "from pathlib import Path; assert Path('NOTE.md').read_text() == 'current docs\\n'"
        write(acceptance.policy_path(plan), policy)
        replan_future(f.run, "SLICE-001", plan, None, session=f.session)
        selected = read(f.run / "objective-impact/execution/SLICE-001.json")["sha256"]
        self.assertNotEqual(selected, assignment["basis_sha256"])
        before = f.repair._load_control(f.run, "SLICE-001")
        with self.assertRaisesRegex(engine.ExecutionError, "superseded execution basis"):
            obligations._finished(f.run, "SLICE-001", assignment)
        # This is a first ENV observation (no admitted replay argument), and is
        # the counterfactual regression point against the original source.
        self.assertEqual(obligations.observe_replacement_verification(*args), proof)
        self.assertEqual(carry_path.read_bytes(), original_carry)
        self.assertFalse(proof["original_task_completed"])
        self.assertTrue(proof["replacement_task_completed"])

        admission = engine.execution_dir(f.run, "SLICE-001") / "admissions/TASK-002.json"
        result = engine.result_path(f.run, "SLICE-001", "WAVE-002", "TASK-002")
        for path, field, value in ((carry_path, "completion", {**carry["completion"], "tree": "0" * 40}),
                                   (admission, "termination_sha256", "0" * 64),
                                   (result, "head", "0" * 40),
                                   (termination, "native_handle", "foreign-native")):
            original = path.read_bytes()
            changed = read(path)
            changed[field] = value
            if path == carry_path:
                changed["sha256"] = digest({k: v for k, v in changed.items() if k != "sha256"})
            try:
                write(path, changed)
                with self.subTest(field=field), self.assertRaises(ERRORS):
                    obligations.observe_replacement_verification(*args)
            finally:
                path.write_bytes(original)
        for path in (carry_path, admission):
            saved = path.with_suffix(".temporarily-missing")
            path.rename(saved)
            try:
                with self.assertRaises(ERRORS):
                    obligations.observe_replacement_verification(*args)
            finally:
                saved.rename(path)
        original_review = review.read_bytes()
        changed = read(review)
        changed["parents"][f.env_dispatch["dispatch_id"]]["original_criteria"] = {}
        try:
            write(review, changed)
            with self.assertRaises(ERRORS):
                obligations.observe_replacement_verification(*args)
        finally:
            review.write_bytes(original_review)
        current_run, current_objective = objectives.validate_run(f.run)
        with mock.patch.object(objectives, "validate_run", return_value=(
                {**current_run, "coordinator_session_sha256": "0" * 64}, current_objective)):
            with self.assertRaisesRegex(engine.ExecutionError, "observer is foreign"):
                obligations.observe_replacement_verification(*args)
            self.assertEqual(obligations.observe_replacement_verification(*args, admitted=proof), proof)

        operation = validation._root(f.run, "SLICE-001") / "operations" / ("f" * 64 + ".json")
        write(operation, {"status": "running", "target": {"execution_id": "SLICE-001", "wave_id": "WAVE-003", "task_id": None}})
        try:
            with self.assertRaises(ERRORS):
                obligations.observe_replacement_verification(*args)
            self.assertEqual(obligations.observe_replacement_verification(*args, admitted=proof), proof)
        finally:
            operation.unlink()
        lease = resources._path(f.run.parents[2], "carry-control")
        write(lease, {"run_dir": str(f.run), "status": "active"})
        try:
            with self.assertRaises(ERRORS):
                obligations.observe_replacement_verification(*args)
        finally:
            lease.unlink()
        wave = engine.wave_path(f.run, "SLICE-001", "WAVE-003")
        original_wave = wave.read_bytes()
        try:
            write(wave, {**read(wave), "active_task_ids": ["TASK-003"], "ready_task_ids": []})
            with self.assertRaises(ERRORS):
                obligations.observe_replacement_verification(*args)
        finally:
            wave.write_bytes(original_wave)
        self.assertEqual(obligations.observe_replacement_verification(*args), proof)
        f.repair.complete_remediation(f.run, "SLICE-001", f.second_environment[2]["dispatch_id"], "succeeded", carry["path"], 1)
        f.repair.complete_remediation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], "succeeded", carry["path"], 1)
        after = f.repair._load_control(f.run, "SLICE-001")
        self.assertEqual(after["feature_dispatches"], before["feature_dispatches"])
        self.assertEqual(after["invalidations"], before["invalidations"])
        self.assertEqual(blocked_path.read_bytes(), original_blocked)
        self.assertEqual(carry_path.read_bytes(), original_carry)
        self.assertEqual(obligations.observe_replacement_verification(*args, admitted=proof), proof)


if __name__ == "__main__":
    unittest.main()
