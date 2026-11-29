"""Concurrent candidate admission using real Git; native capacity is a fixture."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine
from workflow_state import WorkflowError, read, write


class CandidateAdmissionTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_contracts import DirectExecutionTests
        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        from workflow_factory import activate
        run = read(fixture.run_dir / "run.json")
        write(fixture.run_dir / "current-state.json", {"state_version": 2, "run_id": fixture.run_dir.name,
              "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
              "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(fixture.run_dir, expected_policy=capacity.digest(capacity.policy(fixture.run_dir)), session=fixture.session)
        fixture.prepare()
        return fixture

    def next_plan(self, fixture, claim="x.txt"):
        from test_workflow_fixture import seed_validation
        path = fixture.run_dir / "plans/FEAT-002.plan.v1.md"
        text = fixture.plan.read_text().split("### TASK-002")[0]
        text = text.replace("FEAT-001", "FEAT-002").replace("a.txt", claim).replace("runtime:test-a", "runtime:independent")
        path.write_text(text)
        path.with_suffix(".md.lock").write_text("locked\n")
        seed_validation(path)
        return path

    def test_disjoint_candidates_prepare_from_same_head_without_mutating_first(self):
        from test_workflow_fixture import prepare_execution, seed_readiness
        fixture = self.fixture()
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        fixture.result_start(assignments[0])
        path = engine.coordinator_path(fixture.run_dir, "FEAT-001")
        before = path.read_bytes()
        plan = self.next_plan(fixture)
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        second = prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        self.assertEqual(path.read_bytes(), before)
        first = read(path)
        self.assertEqual(first["base_head"], second["base_head"])
        self.assertNotEqual(first["integration_worktree"], second["integration_worktree"])
        occupied = capacity._occupied_worktrees(fixture.run_dir, Path(first["git_root"]), capacity.policy(fixture.run_dir))
        self.assertIn(("FEAT-001", "candidate", "integration"), occupied)
        self.assertIn(("FEAT-002", "candidate", "integration"), occupied)
        self.assertGreater(len(occupied), 2)
        self.assertTrue(read(engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001"))["active_task_ids"])

    def test_candidate_admission_retains_overlapping_future_claims(self):
        from test_workflow_fixture import prepare_execution, seed_readiness
        fixture = self.fixture()
        plan = self.next_plan(fixture, "a.txt")
        seed_readiness(fixture.run_dir, "FEAT-002", plan, session=fixture.session)
        candidate = prepare_execution(fixture.run_dir, fixture.project, "FEAT-002", plan, 4, session=fixture.session)
        self.assertTrue(Path(candidate["integration_worktree"]).exists())
        task = read(engine.task_path(fixture.run_dir, "FEAT-002", "WAVE-001", "TASK-001"))
        self.assertEqual(task["task"]["write_claims"], [{"kind": "exact", "path": "a.txt"}])
        self.assertEqual(task["status"], "planned")

    def test_unknown_claims_memory_and_retained_capacity_deny(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve() / "run-fixture"
            write(run / "run.json", {"owner": "agentic-sdlc"})
            capacity.policy(run, initialize=True)
            with mock.patch.object(engine, "worktrees", return_value={}), mock.patch.object(capacity, "resource_capacity", return_value=0):
                with self.assertRaises(WorkflowError):
                    capacity.reserve_integration(run, run.parent, "FEAT-001")
            with mock.patch.object(engine, "worktrees", return_value={}), mock.patch.object(capacity, "resource_capacity", return_value=1), \
                    mock.patch.object(capacity, "_occupied_worktrees", return_value={(str(i), "retained", "tree") for i in range(32)}):
                with self.assertRaises(WorkflowError):
                    capacity.reserve_integration(run, run.parent, "FEAT-001")


if __name__ == "__main__":
    unittest.main()
