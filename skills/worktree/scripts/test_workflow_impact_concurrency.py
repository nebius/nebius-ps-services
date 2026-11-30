"""Real-Git sibling impact settlements; native capacity is a fixture only."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
from workflow_refinement import settle
from workflow_state import WorkflowError, read, write
import test_workflow_factory_candidates as candidate_fixtures
from test_workflow_fixture import prepare_execution, seed_readiness


class ImpactConcurrencyTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_validation
        from workflow_factory import activate
        from workflow_capacity import policy, digest
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.plan.write_text(fixture.plan.read_text().split("### TASK-002")[0])
        from workflow_validation import plan_path
        checks = read(plan_path(fixture.plan))
        checks["task_checks"] = {"TASK-001": checks["task_checks"]["TASK-001"]}
        write(plan_path(fixture.plan), checks)
        seed_validation(fixture.plan)
        run = read(fixture.run_dir / "run.json")
        write(fixture.run_dir / "current-state.json", {"state_version": 2, "run_id": fixture.run_dir.name,
              "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(fixture.run_dir, expected_policy=digest(policy(fixture.run_dir)), session=fixture.session)
        fixture.prepare()
        plan = candidate_fixtures.CandidateAdmissionTests.next_plan(self, fixture)
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        second = prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4,
                                   session=fixture.session)
        self.first = engine._load_coordinator(fixture.run_dir, "FEAT-001")
        self.second = second
        self.f = fixture
        return fixture

    def verify(self, execution="FEAT-001"):
        coordinator = self.first if execution == "FEAT-001" else self.second
        return impact.verify_execution(self.f.run_dir, execution, coordinator["plan_digest"],
                                       Path(coordinator["selected_project_root"]))

    def settle_second(self, claim=None):
        return settle(self.f.run_dir, claim or read(self.f.run_dir / "objective-impact-claim.json"),
                      execution_id="FEAT-002")

    def test_peer_settlement_preserves_basis_and_both_wave_admissions(self):
        f = self.fixture()
        frozen = {execution: self.verify(execution) for execution in ("FEAT-001", "FEAT-002")}
        before = {path: path.read_bytes() for path in (f.run_dir / "objective-impact/execution").glob("*.json")}
        original = impact.load_current(f.run_dir)
        self.settle_second()
        current = impact.load_current(f.run_dir)
        self.assertNotEqual(original[1], current[1], "must exercise location-sensitive sibling receipt")
        self.assertEqual(original[0]["requirements_sha256"], current[0]["requirements_sha256"])
        self.assertEqual(original[0]["design_sha256"], current[0]["design_sha256"])
        for execution, expected in frozen.items():
            with self.subTest(execution=execution):
                self.assertEqual(self.verify(execution), expected)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        # Replayed settlement remains stable; no synthetic peer rebinding.
        impact.settle_execution(f.run_dir, "FEAT-002", self.second["plan_digest"],
                                Path(self.second["selected_project_root"]))
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        engine.seal_tdd_base(f.run_dir, "FEAT-002", "test: independent candidate")
        from test_workflow_execution import capacity_fixture
        write(f.run_dir / "host-capacity.json", capacity_fixture(f.run_dir, 2))
        first = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        second = engine.prepare_wave(f.run_dir, "FEAT-002", "WAVE-001")
        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(self.verify(), frozen["FEAT-001"])

    def test_material_claim_and_reversion_do_not_reuse_old_basis(self):
        f = self.fixture()
        claim = read(f.run_dir / "objective-impact-claim.json")
        revised = {**claim, "declared_effects": [], "declared_plan_action": "retain_plan",
                   "dispositions": [{**row, "disposition": "non_contract", "effects": [],
                                     "reason": "workflow_directive"} for row in claim["dispositions"]]}
        self.settle_second(revised)
        with self.assertRaisesRegex(impact.ObjectiveImpactError, "immutable execution basis is stale"):
            self.verify()
        self.settle_second(claim)
        with self.assertRaisesRegex(impact.ObjectiveImpactError, "immutable execution basis is stale"):
            self.verify()

    def test_peer_settlement_keeps_objective_spec_plan_and_authority_guards(self):
        f = self.fixture()
        self.settle_second()
        self.verify()
        project = Path(self.first["integration_worktree"]) / self.first["project_scope"]
        design = project / "docs/design.md"
        previous = design.read_bytes()
        try:
            design.write_bytes(previous + b"\nChanged specification\n")
            with self.assertRaisesRegex(impact.ObjectiveImpactError, "specs drifted"):
                self.verify()
        finally:
            design.write_bytes(previous)
        plan = Path(self.first["plan_path"])
        previous = plan.read_bytes()
        try:
            plan.write_bytes(previous + b"\nChanged plan\n")
            with self.assertRaises(impact.ObjectiveImpactError):
                self.verify()
        finally:
            plan.write_bytes(previous)
        run_path = f.run_dir / "run.json"
        run = read(run_path)
        try:
            write(run_path, {**run, "fence": "steering"})
            with self.assertRaises(WorkflowError) as caught:
                self.verify()
            self.assertEqual(caught.exception.code, "EXECUTION_FENCED")
        finally:
            write(run_path, run)
        objective_path = f.run_dir / "objective.json"
        objective = read(objective_path)
        try:
            changed = {**objective, "objective_id": "objective-" + "2" * 32}
            write(objective_path, changed)
            with self.assertRaises(impact.ObjectiveImpactError):
                impact.verify_current(f.run_dir, project, execution_id="FEAT-001")
        finally:
            write(objective_path, objective)
        self.assertEqual(self.verify()["plan_digest"], self.first["plan_digest"])


class ReceiptAncestryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-fixture"
        self.root = self.run / "objective-impact"
        self.root.mkdir(parents=True, mode=0o700)
        self.old = {"schema": impact.RECEIPT_SCHEMA, "workflow": "agentic-sdlc",
                    "generation": 1, "prior_impact_sha256": None,
                    "spec_receipt_sha256": "1" * 64, "spec_transition": None,
                    "spec_transition_sha256": None, "plan_action": "retain_plan",
                    "coverage": [{"statement": "outcome:0001"}]}
        self.old_sha = impact.canonical_digest(self.old)
        write(self.root / "attempt-0001.json", self.old)
        basis = {"owner": "agentic-sdlc", "execution_id": "FEAT-001", "impact_sha256": self.old_sha}
        fingerprint = impact.canonical_digest(basis)
        path = f"bases/FEAT-001/{fingerprint}.json"
        write(self.run / path, basis)
        write(self.root / "execution/FEAT-001.json",
              {"schema": "workflow/execution-basis-pointer-v2", "path": path, "sha256": fingerprint})
        self.current = {**self.old, "generation": 3, "prior_impact_sha256": self.old_sha,
                        "spec_receipt_sha256": "3" * 64}

    def select(self):
        return impact._execution_receipt(self.run, "FEAT-001", self.current,
                                         impact.canonical_digest(self.current))

    def test_unpublished_gap_does_not_break_authenticated_ancestry(self):
        write(self.root / "attempt-0002.json", {**self.old, "generation": 2,
                                              "coverage": [{"statement": "unpublished"}]})
        self.assertEqual(self.select(), (self.old, self.old_sha))

    def test_unknown_semantic_field_requires_current_basis(self):
        self.current["future_authority_scope"] = "new-scope"
        self.assertEqual(self.select(), (self.current, impact.canonical_digest(self.current)))

    def test_intermediate_semantic_change_cannot_be_hidden_by_reversion(self):
        changed = {**self.old, "generation": 2, "prior_impact_sha256": self.old_sha,
                   "plan_action": "replan_required"}
        write(self.root / "attempt-0002.json", changed)
        self.current["prior_impact_sha256"] = impact.canonical_digest(changed)
        self.assertEqual(self.select(), (self.current, impact.canonical_digest(self.current)))

    def test_changed_missing_or_foreign_receipt_cannot_authorize_basis(self):
        path = self.root / "attempt-0001.json"
        for value in ({**self.old, "coverage": []}, None):
            with self.subTest(value=value):
                if value is None:
                    path.unlink()
                else:
                    write(path, value)
                with self.assertRaisesRegex(impact.ObjectiveImpactError, "missing from published ancestry"):
                    self.select()
        write(self.root / "attempt-0002.json", self.old)
        with self.assertRaisesRegex(impact.ObjectiveImpactError, "ancestry is invalid"):
            self.select()

    def test_unsafe_receipt_is_rejected(self):
        path = self.root / "attempt-0001.json"
        outside = self.run / "untrusted.json"
        path.rename(outside)
        path.symlink_to(outside)
        with self.assertRaisesRegex(impact.ObjectiveImpactError, "unsafe"):
            self.select()

    def test_history_work_is_bounded(self):
        for bound in ("MAX_RECEIPT_HISTORY_RECORDS", "MAX_RECEIPT_HISTORY_BYTES"):
            with self.subTest(bound=bound), mock.patch.object(impact, bound, 1):
                with self.assertRaisesRegex(impact.ObjectiveImpactError, "exceeds its .* bound"):
                    self.select()


if __name__ == "__main__":
    unittest.main()
