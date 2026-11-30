"""Real Git preparation recovery; native identity uses existing test fixtures."""
import hashlib
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_preparation as preparation
from workflow_state import WorkflowError, read, write
import test_workflow_factory_candidates as candidates
from test_workflow_fixture import prepare_execution, seed_readiness


class PreparationRetirementTests(unittest.TestCase):
    def fixture(self):
        fixture = candidates.CandidateAdmissionTests.fixture(self)
        plan = candidates.CandidateAdmissionTests.next_plan(self, fixture, "a.txt")
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        # Overlapping future claims are retained at dispatch, not refused at
        # admission; a deterministic headroom denial produces the refused
        # preparation this recovery suite exercises.
        import workflow_capacity as capacity
        with mock.patch.object(capacity, "resource_capacity", return_value=0), \
                self.assertRaises(engine.ExecutionError) as failed:
            prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        self.assertEqual(failed.exception.code, "RESOURCE_LIMIT")
        base = fixture.run_dir / "prepared-bases/FEAT-002.json"
        self.assertFalse(base.exists())
        # The old installed ordering was independently reproduced before repair.
        # Seed exactly its four-field orphan, never an execution/basis receipt.
        write(base, read(fixture.run_dir / "prepared-bases/FEAT-001.json"))
        raw = base.read_bytes()
        return fixture, plan, base, raw, hashlib.sha256(raw).hexdigest()

    def retire(self, fixture, fingerprint):
        return preparation.retire(fixture.run_dir, "FEAT-002", fingerprint, session=fixture.session)

    def test_real_admission_denial_delivery_advance_retirement_and_new_preparation(self):
        import workflow_composition as composition
        import workflow_task_acceptance as acceptance
        from test_workflow_fixture import complete_wave
        fixture, plan, base, raw, fingerprint = self.fixture()
        run = fixture.run_dir
        old = engine.head(fixture.project)
        assignments = engine.prepare_wave(run, "FEAT-001", "WAVE-001")
        while assignments:
            for assignment in assignments:
                _, native = fixture.result_start(assignment)
                fixture.result_write(assignment)
                proof = acceptance.produce(engine.assignment_path(
                    run, "FEAT-001", "WAVE-001", assignment["task_id"]), native)
                self.assertEqual(proof["outcome"], "passed")
                receipt, observation, _ = fixture.result_ingest(assignment)
                fixture.result_finish(assignment, receipt, observation)
                engine.admit_task(run, "FEAT-001", "WAVE-001", assignment["task_id"], observation)
            assignments = engine.refill_wave(run, "FEAT-001", "WAVE-001")
        engine.integrate_wave(run, "FEAT-001", "WAVE-001")
        complete_wave(run, "FEAT-001", "WAVE-001", "Actual combined fixture checks", session=fixture.session)
        engine.finalize_candidate(run, "FEAT-001", "Fixture review", "test: finish first candidate")
        composition.prepare(run, "FEAT-001", expected_outer_head=old, session=fixture.session)
        composition.validate(run, "FEAT-001", session=fixture.session)
        engine.seal_feature(run, "FEAT-001", "Actual aggregate proof", "test: seal first candidate")
        engine.promote_feature(run, "FEAT-001", "Actual aggregate proof")
        advanced = engine.head(fixture.project)
        self.assertNotEqual(advanced, old)
        with self.assertRaises(engine.ExecutionError) as stale:
            prepare_execution(run, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        self.assertEqual(stale.exception.code, "SOURCE_DRIFT")
        self.assertEqual(base.read_bytes(), raw)
        first = engine.coordinator_path(run, "FEAT-001").read_bytes()
        receipt = self.retire(fixture, fingerprint)
        self.assertFalse(base.exists())
        operation = run / "preparation-retirements/FEAT-002" / fingerprint
        self.assertEqual((operation / "prepared-base.json").read_bytes(), raw)
        second = prepare_execution(run, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        self.assertEqual(second["base_head"], advanced)
        new_base = base.read_bytes()
        self.assertEqual(self.retire(fixture, fingerprint), receipt)
        self.assertEqual(base.read_bytes(), new_base)
        self.assertEqual(engine.coordinator_path(run, "FEAT-001").read_bytes(), first)

    def test_foreign_owner_digest_and_any_admitted_history_deny_without_retirement(self):
        fixture, _, base, raw, fingerprint = self.fixture()
        run = fixture.run_dir
        with self.assertRaises(WorkflowError):
            preparation.retire(run, "FEAT-002", fingerprint, session="foreign")
        with self.assertRaises(WorkflowError):
            self.retire(fixture, "0" * 64)
        for relative in ("execution/FEAT-002/coordinator.json", "bases/FEAT-002/old.json",
                         "objective-impact/execution/FEAT-002.json", "factory/bindings/FEAT-002.json",
                         "delivery/FEAT-002/source.json", "contract-commits/FEAT-002.json",
                         "factory/binding-history/retained.json", "factory/finalizations/retained.json",
                         "factory/compositions/retained/intent.json", "unresolved-queue/executions/FEAT-002.json",
                         "resource-reservations/retained.json"):
            with self.subTest(relative=relative):
                path = run / relative
                write(path, {"execution_id": "FEAT-002"})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.retire(fixture, fingerprint)
                path.unlink()
                if relative.startswith(("execution/", "bases/", "delivery/")):
                    path.parent.rmdir()
                self.assertEqual(base.read_bytes(), raw)
        self.assertFalse((run / "preparation-retirements/FEAT-002").exists())

    def test_git_resource_and_shared_reservation_deny(self):
        from test_workflow_execution import git
        from workflow_projects import release_resources, reserve_resources
        fixture, _, base, raw, fingerprint = self.fixture()
        run = fixture.run_dir
        branch = f"codex/agentic-sdlc/{engine._safe_id(run.name)}/feat-002/integration"
        git(fixture.project, "branch", branch)
        with self.assertRaises(WorkflowError):
            self.retire(fixture, fingerprint)
        git(fixture.project, "branch", "-D", branch)
        identity = "FEAT-002/candidate/integration"
        reserve_resources(run, "worktrees", [identity])
        with self.assertRaises(WorkflowError):
            self.retire(fixture, fingerprint)
        release_resources(run, "worktrees", [identity])
        self.assertEqual(base.read_bytes(), raw)
        self.retire(fixture, fingerprint)

    def crash(self, cut):
        fixture, plan, base, raw, fingerprint = self.fixture()
        run = fixture.run_dir
        writer = preparation.write
        archiver = preparation.atomic_bytes

        def publish(path, value, **options):
            if cut == "unlink" and path.name == "complete.json":
                raise RuntimeError("cut after selector removal")
            result = writer(path, value, **options)
            if cut == "intent" and path.name == "intent.json":
                raise RuntimeError("cut after intent")
            return result

        def archive(path, value, **options):
            result = archiver(path, value, **options)
            if cut == "archive":
                raise RuntimeError("cut after archive")
            return result

        with mock.patch.object(preparation, "write", side_effect=publish), \
                mock.patch.object(preparation, "atomic_bytes", side_effect=archive), \
                self.assertRaises(RuntimeError):
            self.retire(fixture, fingerprint)
        with self.assertRaises(engine.ExecutionError) as pending:
            engine.prepare_execution(run, fixture.project, "FEAT-002", plan, 4)
        self.assertEqual(pending.exception.code, "RECOVERY_REQUIRED")
        receipt = self.retire(fixture, fingerprint)
        self.assertEqual(self.retire(fixture, fingerprint), receipt)
        self.assertFalse(base.exists())
        operation = run / "preparation-retirements/FEAT-002" / fingerprint
        self.assertEqual((operation / "prepared-base.json").read_bytes(), raw)
        self.assertEqual(len(list(operation.parent.iterdir())), 1)
        preparation.require_complete(run, "FEAT-002")
        saved = (operation / "complete.json").read_bytes()
        write(operation / "complete.json", {"schema": "tampered"})
        with self.assertRaises(WorkflowError):
            preparation.require_complete(run, "FEAT-002")
        (operation / "complete.json").write_bytes(saved)
        write(base, {"fresh": "later selector must survive replay"})
        self.assertEqual(self.retire(fixture, fingerprint), receipt)
        self.assertEqual(read(base), {"fresh": "later selector must survive replay"})

    def test_crash_after_archive(self):
        self.crash("archive")

    def test_crash_after_intent(self):
        self.crash("intent")

    def test_crash_after_unlink(self):
        self.crash("unlink")

    def test_cli_exposes_only_exact_retirement_identity(self):
        import workflow_transition as transition
        args = transition.parser().parse_args([
            "retire-unadmitted-preparation", "--run-dir", "/private/fixture", "--execution", "SLICE-012",
            "--expected-base-sha256", "a" * 64])
        self.assertEqual(args.execution, "SLICE-012")
        self.assertEqual(args.expected_base_sha256, "a" * 64)


if __name__ == "__main__":
    unittest.main()
