"""Issue policy, frozen candidates and independent progress with real Git."""
from pathlib import Path
import sys
import unittest
from unittest import mock

import workflow_continuation as policy
import workflow_execution as engine
from workflow_state import WorkflowError, read, write
from workflow_capacity import reserve_integration
import test_workflow_execution as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"))
import test_repair_control as repairs
rc = repairs.repair_control


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.GitLifecycleTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.fixture.run_dir = self.fixture.root / "home/sdlc-runs/project/run-1"
        self.fixture.plan = self.fixture.run_dir / "plans/FEAT-001.plan.v1.md"
        self.fixture.plan.parent.mkdir(parents=True)
        self.fixture.plan.write_text(fixtures.PLAN)
        self.fixture.plan.with_suffix(".md.lock").write_text("locked\n")
        self.run = self.fixture.run_dir
        fixtures.seed_objective_impact(self.run, self.project)
        self.coordinator = self.fixture.prepare()
        self.tree = Path(self.coordinator["integration_worktree"])
        guard = mock.patch.object(rc, "_failure_transition_lock",
            side_effect=lambda run, execution, **_: rc._transition_lock(run, execution))
        guard.start()
        self.addCleanup(guard.stop)

    def queue(self):
        event = rc.record_failure_event(self.run, repairs.failure_payload())["event"]
        diagnosis = rc.record_diagnosis(self.run, repairs.unresolved_diagnosis(event))["diagnosis"]
        rc.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])
        return policy.issues(self.run)[0]

    def defer(self):
        return policy.defer_execution(self.run, "deterministic-coordinator", "FEAT-001")

    def test_deferred_candidate_freezes_and_allows_independent_integration(self):
        (self.tree / "candidate.txt").write_text("unfinished candidate\n")
        (self.tree / ".gitignore").write_text("cache/\n")
        (self.tree / "cache").mkdir()
        (self.tree / "cache/retained.bin").write_bytes(b"retained runtime data")
        self.queue()
        saved = self.defer()
        self.assertEqual(self.defer(), saved)
        reserve_integration(self.run, self.project, "FEAT-002")
        self.assertEqual((self.tree / "candidate.txt").read_text(), "unfinished candidate\n")
        self.assertTrue((self.tree / "cache/retained.bin").exists())
        self.assertFalse((self.run / "delivery/FEAT-001/completion.json").exists())
        with self.assertRaisesRegex(WorkflowError, "required issues"):
            policy.require_resolved(self.run)
        with self.assertRaises(engine.ExecutionError):
            engine.seal_tdd_base(self.run, "FEAT-001", "test: cannot seal deferred work")
        with self.assertRaises(rc.RepairControlError):
            rc.record_failure_event(self.run, repairs.failure_payload())
        (self.tree / "candidate.txt").write_text("changed frozen candidate\n")
        with self.assertRaisesRegex(WorkflowError, "candidate changed"):
            reserve_integration(self.run, self.project, "FEAT-002")

    def test_interrupted_deferral_finishes_exact_intent_without_reset(self):
        self.queue()
        save = engine._save_coordinator
        with mock.patch.object(engine, "_save_coordinator", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.defer()
        receipt = read(self.run / "unresolved-queue/executions/FEAT-001.json")
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], "prepared")
        with mock.patch.object(engine, "_save_coordinator", wraps=save):
            self.assertEqual(self.defer(), receipt)
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], "deferred")

    def test_deferred_execution_cannot_reprepare_or_mutate_retained_worker(self):
        engine.seal_tdd_base(self.run, "FEAT-001", "test: retained candidate")
        assignments = engine.prepare_wave(self.run, "FEAT-001", "WAVE-001")
        for assignment in assignments:
            self.fixture.start_assignment(assignment, "WAVE-001")
            worker = Path(assignment["worktree"])
            (worker / "src").mkdir(exist_ok=True)
            filename = "a.py" if assignment["task_id"] == "TASK-001" else "b.py"
            (worker / "src" / filename).write_text("VALUE = 1\n")
            fixtures.finish_task(self.run, "FEAT-001", "WAVE-001", assignment["task_id"],
                "focused test passed", "review passed", "test: retained worker",
                summary="completed worker; candidate remains unintegrated")
        (worker / "unfinished.txt").write_text("retained worker draft\n")
        self.queue()
        saved = self.defer()
        snapshot = read(self.run / saved["snapshot"])["snapshot"]
        self.assertEqual(len(snapshot["workers"]), len(assignments))
        with self.assertRaisesRegex(engine.ExecutionError, "deferred execution"):
            self.fixture.prepare()
        with self.assertRaisesRegex(engine.ExecutionError, "deferred worker"):
            engine._assert_current_assignment(self.run, "FEAT-001",
                engine._load_coordinator(self.run, "FEAT-001"), assignment)
        reserve_integration(self.run, self.project, "FEAT-002")
        (worker / "unfinished.txt").write_text("unauthorized change\n")
        with self.assertRaisesRegex(WorkflowError, "candidate changed"):
            policy.verify_deferred(self.run, "FEAT-001")

    def test_deferred_unallocated_wave_claims_do_not_consume_capacity(self):
        from workflow_capacity import _occupied_worktrees, policy as limits, reserve_wave
        coordinator = engine._load_coordinator(self.run, "FEAT-001")
        wave = read(engine.wave_path(self.run, "FEAT-001", coordinator["wave_ids"][0]))
        reserve_wave(self.run, self.project, "FEAT-001", wave["wave_id"], wave["task_ids"])
        self.assertEqual(len(_occupied_worktrees(self.run, self.project, limits(self.run))), 1 + len(wave["task_ids"]))
        self.queue()
        self.defer()
        self.assertEqual(_occupied_worktrees(self.run, self.project, limits(self.run)),
                         {("FEAT-001", "candidate", "integration")})

    def test_issue_content_tampering_fails_closed(self):
        issue = self.queue()
        path = self.run / "unresolved-queue/issues" / (issue["issue_id"] + ".json")
        write(path, dict(issue, attempts=0, next_action="pretend complete"))
        with self.assertRaisesRegex(WorkflowError, "content changed"):
            self.defer()

    def test_deferred_candidate_rejects_hidden_tracked_changes(self):
        fixtures.git(self.tree, "update-index", "--assume-unchanged", "README.md")
        self.queue()
        with self.assertRaisesRegex(WorkflowError, "hide tracked files"):
            self.defer()

    def test_prepared_tdd_lint_has_counted_owner_without_false_worker_state(self):
        payload = repairs.failure_payload(proposed="VALIDATION_DEFECT", lifecycle="prepared")
        payload["phase"] = "sdlc-tdd"
        event = rc.record_failure_event(self.run, payload)["event"]
        classification = rc.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
        self.assertEqual(classification["corrective_mode"], "initial_tdd_draft_repair")
        dispatch = rc.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
            "localized", "Format only the exact initial draft.", "evidence/draft-lint")
        self.assertEqual(dispatch["attempt"]["ordinal"], 1)
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], "prepared")

    def test_adoption_preserves_four_independent_receipts(self):
        for index in range(4):
            payload = repairs.failure_payload(component=f"component-{index}",
                independent="Different causal source boundary." if index else None)
            event = rc.record_failure_event(self.run, payload)["event"]
            classification = rc.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
            dispatch = rc.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
                "localized", f"Proven hypothesis {index}.", f"evidence/repair-{index}")
            rc.complete_remediation(self.run, "FEAT-001", dispatch["attempt"]["dispatch_id"],
                "succeeded", "Bounded oracle passed.")
        path = rc._control_path(self.run, "FEAT-001")
        control = rc._read_json(path)
        del control["repair_policy"]
        control["feature_dispatch_limit"] = 4
        control["active_blocker"].update(attempt_limit=3, localized_limit=2, design_limit=1, time_limit_seconds=3600)
        rc._write_json_atomic(path, control)
        prior = {p.name: p.read_bytes() for p in path.parent.joinpath("dispatches").glob("*.json")}
        result = policy.adopt(self.run, "deterministic-coordinator")
        self.assertEqual(result["changed"], ["FEAT-001"])
        adopted = rc._load_control(self.run, "FEAT-001")
        self.assertEqual(adopted["feature_dispatches"], 4)
        self.assertEqual(adopted["active_blocker"]["total_attempts"], 1)
        self.assertEqual(adopted["active_blocker"]["attempt_limit"], 10)
        self.assertEqual(prior, {p.name: p.read_bytes() for p in path.parent.joinpath("dispatches").glob("*.json")})
        self.assertEqual(policy.adopt(self.run, "deterministic-coordinator")["changed"], [])

    def test_dependency_closure_blocks_only_true_dependents(self):
        program = {"phases": [{"id": "P1", "depends_on": []}, {"id": "P2", "depends_on": ["P1"]}],
                   "slices": [{"id": "A", "phase": "P1", "depends_on": []},
                              {"id": "B", "phase": "P1", "depends_on": []},
                              {"id": "C", "phase": "P1", "depends_on": ["A"]},
                              {"id": "D", "phase": "P2", "depends_on": []}]}
        self.assertFalse(policy.blocked_by_deferred(program["slices"][1], program, {"A"}))
        self.assertTrue(policy.blocked_by_deferred(program["slices"][2], program, {"A"}))
        self.assertTrue(policy.blocked_by_deferred(program["slices"][3], program, {"A"}))

    def test_shared_capacity_retains_frozen_tree_without_false_cleanup(self):
        import workflow_projects as projects
        run = read(self.run / "run.json")
        write(self.run / "run.json", dict(run, shared_admission=True))
        projects.reserve(self.run, run, self.run.parents[2], run["coordinator_session_sha256"])
        self.assertTrue(projects.admit(self.run))
        projects.update(self.run, expected="requested", state="admitted")
        projects.update(self.run, expected="admitted", state="allocated")
        self.queue()
        self.defer()
        self.defer()
        row = read(self.run.parents[2] / "workflow-capacity/reservations.json")["runs"][str(self.run)]
        self.assertEqual(row["worktrees"], ["deferred/FEAT-001/integration"])
        self.assertEqual(row["workers"], [])
        self.assertEqual(row["active_waves"], [])
        self.assertTrue(self.tree.exists())
        self.assertTrue(engine.local_branch_exists(self.project, self.coordinator["integration_branch"]))

    def test_final_review_remains_incomplete_and_is_integrity_checked(self):
        issue = self.queue()
        self.assertEqual(policy.status(self.run)["status"], "DEFER_EXECUTION")
        self.defer()
        self.assertEqual(policy.status(self.run)["status"], "UNRESOLVED_REVIEW")
        candidate = {"issue_id": issue["issue_id"], "analysis": "Required evidence is unavailable.",
                     "reimplementation_plan": "Acquire the missing evidence and review a bounded design change."}
        review = policy.review(self.run, "deterministic-coordinator", candidate)
        self.assertFalse(review["budget_renewed"])
        self.assertEqual(policy.status(self.run)["status"], "INCOMPLETE_UNRESOLVED")
        path = self.run / "unresolved-queue/reviews" / (issue["issue_id"] + ".json")
        write(path, dict(review, analysis="modified"))
        with self.assertRaisesRegex(WorkflowError, "review evidence changed"):
            policy.status(self.run)


if __name__ == "__main__":
    unittest.main()
