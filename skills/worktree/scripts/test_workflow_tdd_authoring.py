"""Real-Git initial authoring beside a fixture-native worker, without new leases."""
from pathlib import Path
import unittest

import workflow_execution as engine
import workflow_tdd_authoring as authoring
from workflow_state import WorkflowError, read, write
import test_workflow_factory_candidates as candidates
from test_workflow_fixture import phase_checkpoint, prepare_execution, seed_readiness


class InitialTDDAuthoringTests(unittest.TestCase):
    def fixture(self, *, domain="runtime:independent", declaration=True, prefix=False, active_peer=True):
        fixture = candidates.CandidateAdmissionTests.fixture(self)
        if active_peer:
            assigned = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
            fixture.result_start(assigned[0])
        plan = candidates.CandidateAdmissionTests.next_plan(self, fixture)
        text = plan.read_text().replace("runtime:independent", domain)
        if declaration:
            claim = "prefix: tests/fixtures/boundary" if prefix else "exact: tests/test_initial.py"
            text = text.replace("## Task Graph", "- Initial TDD write claims: " + claim + "\n\n## Task Graph")
        plan.write_text(text)
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        prepared = prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        phase_checkpoint(fixture.run_dir, {"current_phase": "sdlc-tdd", "status": "running"},
                         execution_id="FEAT-002", session=fixture.session)
        return fixture, Path(prepared["integration_worktree"]), plan

    def observe(self, fixture):
        return authoring.observe(fixture.run_dir, "FEAT-002", session=fixture.session)

    def test_disjoint_authoring_with_active_peer_preserves_all_owner_records(self):
        fixture, checkout, plan = self.fixture()
        run = fixture.run_dir
        def records():
            return {path: path.read_bytes()
                    for folder in ("execution", "bases", "phase", "factory", "resource-reservations")
                    for path in (run / folder).rglob("*.json")}
        before = records()
        result = self.observe(fixture)
        self.assertTrue(result["read_only"])
        self.assertTrue(result["peer_writers"])
        self.assertFalse(result["runtime_effects_authorized"])
        (checkout / "tests").mkdir()
        (checkout / "tests/test_initial.py").write_text("def test_contract():\n    assert True\n")
        self.assertEqual(self.observe(fixture)["head"], engine.head(checkout))
        seed_readiness(run, "FEAT-002", plan, session=fixture.session)
        with self.assertRaises(engine.ExecutionError) as blocked:
            engine.prepare_wave(run, "FEAT-002", "WAVE-001")
        self.assertEqual(blocked.exception.code, "EXECUTION_STATE_INVALID")
        self.assertEqual(records(), before)
        self.assertEqual(read(engine.coordinator_path(run, "FEAT-002"))["status"], "prepared")
        self.assertFalse(list((run / "execution/FEAT-002/assignments").glob("*/*.json")))

    def test_shared_runtime_denies_before_authoring(self):
        fixture, checkout, _ = self.fixture(domain="runtime:test-a")
        with self.assertRaisesRegex(WorkflowError, "conflicts"):
            self.observe(fixture)
        self.assertTrue(engine.clean(checkout))

    def test_global_migration_still_denies_before_authoring(self):
        fixture, checkout, _ = self.fixture(domain="migration:shared; runtime:independent")
        with self.assertRaisesRegex(WorkflowError, "conflicts"):
            self.observe(fixture)
        self.assertTrue(engine.clean(checkout))

    def test_missing_declaration_foreign_owner_and_production_edit_deny(self):
        fixture, _, _ = self.fixture(declaration=False)
        with self.assertRaisesRegex(WorkflowError, "declaration"):
            self.observe(fixture)
        with self.assertRaises(WorkflowError):
            authoring.observe(fixture.run_dir, "FEAT-002", session="foreign")

    def test_dirty_production_symlink_and_sealed_candidate_deny(self):
        fixture, checkout, _ = self.fixture()
        (checkout / "x.txt").write_text("outside declared initial tests\n")
        with self.assertRaisesRegex(WorkflowError, "outside"):
            self.observe(fixture)
        (checkout / "x.txt").unlink()
        (checkout / "tests").symlink_to(checkout.parent, target_is_directory=True)
        with self.assertRaises(engine.ExecutionError):
            self.observe(fixture)
        (checkout / "tests").unlink()
        engine.seal_tdd_base(fixture.run_dir, "FEAT-002", "test: seal initial tests")
        with self.assertRaisesRegex(WorkflowError, "sealed"):
            self.observe(fixture)

    def test_frozen_plan_drift_denies(self):
        fixture, _, plan = self.fixture()
        plan.write_text(plan.read_text().replace("tests/test_initial.py", "tests/other.py"))
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe(fixture)

    def test_prefix_children_cannot_publish_instructions_or_canonical_inputs(self):
        fixture, checkout, _ = self.fixture(prefix=True)
        self.observe(fixture)
        root = checkout / "tests/fixtures/boundary"
        for name in ("AGENTS.md", "AGENTS.override.md", ".codex/policy.json", "docs/requirements.md", "docs/design.md"):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("retained negative fixture\n")
            with self.subTest(name=name), self.assertRaisesRegex(WorkflowError, "shared instructions"):
                self.observe(fixture)
            path.unlink()

    def test_wrong_phase_allocation_and_checkout_identity_deny(self):
        fixture, checkout, _ = self.fixture()
        run = fixture.run_dir
        phase_checkpoint(run, {"current_phase": "sdlc-create-plan", "status": "running"},
                         execution_id="FEAT-002", session=fixture.session)
        with self.assertRaisesRegex(WorkflowError, "checkpoint"):
            self.observe(fixture)
        phase_checkpoint(run, {"current_phase": "sdlc-tdd", "status": "running"},
                         execution_id="FEAT-002", session=fixture.session)
        assignment = engine.assignment_path(run, "FEAT-002", "WAVE-001", "TASK-001")
        write(assignment, {"test": "unexpected allocation marker"})
        with self.assertRaises(WorkflowError):
            self.observe(fixture)
        assignment.unlink()
        original = engine.branch(checkout)
        engine.git(checkout, ["switch", "-c", "test/foreign-authoring"], "fixture branch drift")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe(fixture)
        engine.git(checkout, ["switch", original], "restore fixture branch")
        self.observe(fixture)

    def test_claim_declaration_cannot_escape_or_name_production(self):
        for value in ("exact: api.py", "prefix: ../tests/unit", "exact: tests/AGENTS.md",
                      "exact: tests/.github/config.yml", "none", "exact: tests/a.py; exact: tests/a.py"):
            with self.subTest(value=value), self.assertRaises((WorkflowError, engine.ExecutionError)):
                authoring.claims("- Initial TDD write claims: " + value, ".")


if __name__ == "__main__":
    unittest.main()
