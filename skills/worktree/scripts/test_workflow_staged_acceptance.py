"""Real Git staged acceptance; native session/termination evidence is synthetic.

The component and final evaluators assert actual Python behavior. These local
workflow regressions do not claim live AEP or native-agent qualification.
"""
import copy
from pathlib import Path
import tempfile
import unittest

import workflow_composition as composition
import workflow_delivery_admission as admission
import workflow_execution as engine
import workflow_validation as validation
from workflow_state import WorkflowError, digest, read, write
import test_workflow_execution as lifecycle
from test_workflow_execution import finish_task, git
from test_workflow_fixture import prepare_execution, seed_validation


def command(identity, code):
    return {"id": identity, "argv": ["{python}", "-I", "-c", code],
            "execution_policy": {"observation_interval_seconds": 30, "deadline": None},
            "environment_keys": []}


class StagedLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.f = lifecycle.GitLifecycleTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.f.tearDown)
        self.run = self.f.run_dir
        self.session = "deterministic-coordinator"

    def staged_plan(self):
        seed_validation(self.f.plan)
        component = command("components", "import runpy; "
            "assert runpy.run_path('src/a.py')['VALUE'] == 1; "
            "assert runpy.run_path('src/b.py')['VALUE'] == 1")
        final = command("assembled-product", "import runpy; "
            "assert runpy.run_path('src/c.py')['VALUE'] == "
            "runpy.run_path('src/a.py')['VALUE'] + runpy.run_path('src/b.py')['VALUE']")
        plan = {"schema": validation.SCHEMA, "wave_checks": [component], "final_checks": [final],
                "task_checks": {f"TASK-{number:03}": [command(f"task-{name}",
                    f"import runpy; assert runpy.run_path('src/{name}.py')['VALUE'] == {value}")]
                    for number, name, value in ((1, "a", 1), (2, "b", 1), (3, "c", 2))}}
        write(validation.plan_path(self.f.plan), plan)
        return plan

    def test_component_wave_progresses_before_final_behavior_exists(self):
        plan = self.staged_plan()
        self.f.complete_first_wave()
        coordinator = engine._load_coordinator(self.run, "FEAT-001")
        integration = Path(coordinator["integration_worktree"])
        first = read(engine.wave_path(self.run, "FEAT-001", "WAVE-001"))
        self.assertEqual(first["status"], "done")
        first_receipt = read(Path(first["combined_evidence"]))
        self.assertEqual([row["id"] for row in first_receipt["outcomes"]], ["components"])
        before = git(integration, "status", "--porcelain")
        incomplete = validation._run_check(validation.checks_for(plan, stage="final")[0], integration)
        self.assertEqual(incomplete["outcome"], "failed")
        self.assertNotEqual(incomplete["exit_code"], 0)
        self.assertFalse((integration / "src/c.py").exists())
        self.assertEqual(git(integration, "status", "--porcelain"), before)

        assignment = engine.prepare_wave(self.run, "FEAT-001", "WAVE-002")[0]
        self.assertEqual(assignment["base_head"], first["integration_head"])
        self.f.start_assignment(assignment, "WAVE-002")
        (Path(assignment["worktree"]) / "src/c.py").write_text("VALUE = 2\n")
        finish_task(self.run, "FEAT-001", "WAVE-002", "TASK-003", "Actual task assertion", "Fixture review",
                    "feat: assembled behavior", summary="Assemble both components")
        engine.integrate_wave(self.run, "FEAT-001", "WAVE-002")
        wave = validation.produce(self.run, "FEAT-001", "WAVE-002", session=self.session)
        self.assertEqual(wave["outcome"], "passed")
        engine.complete_wave(self.run, "FEAT-001", "WAVE-002", Path(wave["receipt_path"]), session=self.session)
        final = validation.produce(self.run, "FEAT-001", None, session=self.session)
        self.assertEqual(final["outcome"], "passed")
        receipt = read(Path(final["receipt_path"]))
        self.assertEqual([row["id"] for row in receipt["outcomes"]], ["assembled-product"])
        self.assertIsNone(receipt["target"]["wave_id"])
        validation.verify(self.run, "FEAT-001", None, supplied=Path(final["receipt_path"]))
        with self.assertRaises(WorkflowError):
            validation.verify(self.run, "FEAT-001", None, supplied=Path(wave["receipt_path"]))

        # Even hash-consistent archived admission cannot make component outcomes
        # satisfy the distinct frozen final evaluator at the same Git target.
        substituted = {**receipt, "outcomes": read(Path(wave["receipt_path"]))["outcomes"]}
        fingerprint = validation.digest(substituted)
        root = validation._root(self.run, "FEAT-001")
        write(root / "receipts" / (fingerprint + ".json"), substituted)
        write(root / "produced" / (fingerprint + ".json"), {
            "receipt_sha256": fingerprint, "target_sha256": validation.digest(receipt["target"])})
        with self.assertRaises(WorkflowError):
            validation._historical_receipt(self.run, "FEAT-001", fingerprint, receipt["target"])

    def test_missing_empty_or_legacy_final_contract_rejected_before_allocation(self):
        original = self.staged_plan()
        missing = {key: value for key, value in original.items() if key != "final_checks"}
        for malformed in (missing, {**original, "final_checks": []},
                          {**missing, "schema": "workflow/validation-plan-v2"}):
            with self.subTest(plan=malformed["schema"], final=malformed.get("final_checks")):
                write(validation.plan_path(self.f.plan), malformed)
                with self.assertRaises((WorkflowError, engine.ExecutionError)) as rejected:
                    self.f.prepare()
                self.assertEqual(rejected.exception.code, "VALIDATION_PLAN_INVALID")
                self.assertFalse(engine.coordinator_path(self.run, "FEAT-001").exists())
                self.assertFalse((self.run / "worktrees").exists())
                self.assertEqual(git(self.f.project, "rev-parse", "HEAD"), self.f.base_head)


class StagedSourceCoverageTests(unittest.TestCase):
    def test_wave_only_source_coverage_rejected_before_candidate_allocation(self):
        from test_workflow_factory_delivery import FactoryDeliveryTests
        builder = FactoryDeliveryTests()
        self.addCleanup(builder.doCleanups)
        f = builder.fixture()
        execution = "SLICE-001"
        plan_path = f.plans[execution]
        plan = read(validation.plan_path(plan_path))
        plan["wave_checks"], plan["final_checks"] = plan["final_checks"], plan["wave_checks"]
        write(validation.plan_path(plan_path), plan)
        before = git(f.repo, "worktree", "list", "--porcelain")
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "frozen final checks"):
            prepare_execution(f.run_dir, f.project, execution, plan_path, None, session=f.session)
        self.assertFalse(engine.coordinator_path(f.run_dir, execution).exists())
        self.assertEqual(git(f.repo, "worktree", "list", "--porcelain"), before)

    def test_composition_selects_frozen_final_source_checks(self):
        from test_workflow_factory_delivery import FactoryDeliveryTests
        builder = FactoryDeliveryTests()
        self.addCleanup(builder.doCleanups)
        f = builder.fixture()
        execution = "SLICE-001"
        prepare_execution(f.run_dir, f.project, execution, f.plans[execution], None, session=f.session)
        rows = composition._checks(f.run_dir, [execution])
        self.assertEqual([row["check"]["id"] for row in rows], ["core-1"])


class HistoricalValidationTests(unittest.TestCase):
    def test_archived_v2_final_receipt_keeps_original_wave_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            repo = root / "repo"
            repo.mkdir()
            git(repo, "init", "-q", "-b", "historical")
            git(repo, "config", "user.name", "Historical Fixture")
            git(repo, "config", "user.email", "test@example.invalid")
            (repo / "component.py").write_text("VALUE = 7\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "historical component")
            check = command("original-combined", "import runpy; assert runpy.run_path('component.py')['VALUE'] == 7")
            plan = {"schema": "workflow/validation-plan-v2", "wave_checks": [check], "task_checks": {}}
            unchanged = copy.deepcopy(plan)
            with self.assertRaises(WorkflowError):
                validation.validate_plan(plan, [])
            for stage in ("wave", "final", "composition", "delivery"):
                self.assertEqual(validation.checks_for(plan, stage=stage, historical=True), [check])
            run = root / "run-history"
            archive = validation._root(run, "FEAT-001")
            producer = "a" * 64
            frozen_plan = run / "plans/FEAT-001.plan.v1.md"
            basis = {"schema": "workflow/objective-impact-execution-basis-v3", "execution_id": "FEAT-001",
                     "plan_path": str(frozen_plan), "plan_digest": "b" * 64,
                     "validation_plan_sha256": validation.digest(plan),
                     "identities": {str(Path(validation.__file__).resolve()): producer}}
            identity = {"run_id": run.name, "execution_id": "FEAT-001", "wave_id": None, "task_id": None,
                        "basis_sha256": validation.digest(basis), "head": git(repo, "rev-parse", "HEAD"),
                        "tree": git(repo, "rev-parse", "HEAD^{tree}"), "inputs": {"historical": True}}
            receipt = {"schema": validation.RECEIPT, "target": identity,
                       "plan_sha256": validation.digest(plan), "producer_sha256": producer,
                       "outcomes": [validation._run_check(check, repo)]}
            fingerprint = validation.digest(receipt)
            write(run / "bases/FEAT-001" / (validation.digest(basis) + ".json"), basis)
            write(validation.plan_path(frozen_plan), plan)
            write(archive / "plans" / (validation.digest(plan) + ".json"), plan)
            write(archive / "receipts" / (fingerprint + ".json"), receipt)
            write(archive / "produced" / (fingerprint + ".json"), {
                "receipt_sha256": fingerprint, "target_sha256": validation.digest(identity)})
            _, verified = validation._historical_receipt(run, "FEAT-001", fingerprint, identity)
            self.assertEqual(verified, receipt)
            row = {"execution_id": "FEAT-001", "plan_sha256": basis["plan_digest"],
                   "basis_sha256": validation.digest(basis), "check": check}
            intent = {"execution_id": "FEAT-001", "incorporated": {}, "checks": [row]}
            self.assertEqual(composition._historical_checks(run, intent), [row])
            self.assertEqual(admission._checks(run, "FEAT-001", digest(basis), historical=True), [check])
            with self.assertRaises(WorkflowError):
                admission._checks(run, "FEAT-001", digest(basis))
            self.assertEqual(read(archive / "plans" / (validation.digest(plan) + ".json")), unchanged)
            self.assertEqual(plan, unchanged)


if __name__ == "__main__":
    unittest.main()
