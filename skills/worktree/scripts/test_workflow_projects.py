"""Cross-owner admission and atomic shared capacity regressions."""
import concurrent.futures
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace
from datetime import datetime, timezone

import workflow_projects as p
from workflow_state import WorkflowError, digest, read, write


class ProjectAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.repo = self.base / "repo"
        self.common = self.repo / ".git"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, capture_output=True)
        import workflow_capacity
        probe = mock.patch.object(workflow_capacity, "_memory_sample", side_effect=lambda: {
            "status": "normal", "available_bytes": 16 * 2**30,
            "observed_at": datetime.now(timezone.utc).isoformat(), "method": "linux_memavailable"})
        probe.start()
        self.addCleanup(probe.stop)
        from test_workflow_fixture import cpu_observation
        cpu_probe = mock.patch("workflow_capacity._cpu_sample", side_effect=lambda *args: cpu_observation())
        cpu_probe.start()
        self.addCleanup(cpu_probe.stop)

    def run_context(self, folder, owner="implement", name="one", memory=None):
        project = self.repo / folder
        project.mkdir(parents=True, exist_ok=True)
        root = "implement" if owner == "implement" else "sdlc-runs"
        run = self.home / root / p.project_id(self.common, folder) / ("run-" + p.project_id(self.common, folder) + "-" + name)
        context = {"owner": owner, "project_root": str(project), "git_root": str(self.repo),
                   "git_common_dir": str(self.common)}
        write(run / "run.json", context)
        from workflow_capacity import policy
        policy(run, initialize=True, min_available_memory_gib=memory)
        return run, context

    def reserve(self, folder, owner="implement", name="one", memory=None):
        run, context = self.run_context(folder, owner, name, memory)
        return run, p.reserve(run, context, self.home, "a" * 64)

    def test_siblings_share_repository_across_owners(self):
        a, _ = self.reserve("project-a")
        b, _ = self.reserve("project-b", "agentic-sdlc")
        self.assertEqual(len(p.records(self.common)), 2)
        self.assertTrue(p.admit(a))
        self.assertTrue(p.admit(b))

    def test_equal_prefix_and_root_scopes_conflict(self):
        self.reserve("project-a")
        for folder in ("project-a", "project-a/nested", "."):
            with self.subTest(folder=folder), self.assertRaises(WorkflowError):
                self.reserve(folder, "agentic-sdlc", "two")
        self.reserve("project-ab")

    def test_shared_claims_are_exclusive_until_cleanup(self):
        a, _ = self.reserve("project-a")
        b, _ = self.reserve("project-b")
        p.claim(a, ["shared/config.json"])
        with self.assertRaises(WorkflowError):
            p.claim(b, ["shared"])
        p.update(a, expected="requested", state="admitted")
        p.update(a, expected="admitted", state="allocated", outer={"name": "owned"})
        p.update(a, expected="allocated", state="aggregation-ready")
        p.update(a, expected="aggregation-ready", state="delivered", delivery={"head": "a" * 40})
        with self.assertRaises(WorkflowError):
            p.claim(b, ["shared/config.json"])
        p.update(a, expected="delivered", state="cleaned")
        p.claim(b, ["shared/config.json"])

    def test_waiting_objectives_allocate_no_worker_capacity(self):
        runs = [self.reserve(f"project-{i}")[0] for i in range(6)]
        self.assertEqual([p.admit(run) for run in runs], [True] * 4 + [False] * 2)
        with self.assertRaises(WorkflowError):
            p.reserve_resources(runs[4], "workers", ["task"])
        p.release(runs[0])
        self.assertFalse(p.admit(runs[5]))
        self.assertTrue(p.admit(runs[4]))

    def test_retained_worktrees_and_unknown_capacity(self):
        a, _ = self.reserve("a")
        b, _ = self.reserve("b")
        p.admit(a)
        p.admit(b)
        p.reserve_resources(a, "worktrees", [str(i) for i in range(12)])
        self.assertEqual(len(p.reserve_resources(b, "worktrees", [str(i) for i in range(5)])), 5)
        with self.assertRaises(WorkflowError):
            p.reserve_resources(a, "worktrees", [str(i) for i in range(17)])
        self.assertEqual(p.reserve_resources(a, "workers", ["w/a", "w/b"], ceiling=1), ["w/a"])
        self.assertEqual(p.reserve_resources(b, "workers", ["w/c"], ceiling=1), [])
        with self.assertRaises(WorkflowError):
            p.release(a)
        p.release_resources(a, "workers", ["w/a"])
        self.assertEqual(p.reserve_resources(b, "workers", ["w/c"], ceiling=1), ["w/c"])

    def test_diagnostics_share_native_pool_without_wave_fairness(self):
        a, _ = self.reserve("a")
        b, _ = self.reserve("b")
        p.admit(a)
        p.admit(b)
        self.assertEqual(p.reserve_resources(a, "workers", ["wave/task"], ceiling=4), ["wave/task"])
        ids = ["diagnostic/event/one", "diagnostic/event/two", "diagnostic/event/three"]
        self.assertEqual(p.reserve_resources(b, "diagnostics", ids, ceiling=4), ids)
        self.assertEqual(p.reserve_resources(a, "workers", ["wave/another"], ceiling=4), [])
        _, state = p._capacity(self.home)
        self.assertEqual(state["runs"][str(b)]["active_waves"], [])
        self.assertEqual(state["runs"][str(b)]["waiting_waves"], [])
        with self.assertRaises(WorkflowError):
            p.release(b)
        p.release_resources(b, "diagnostics", ids)
        self.assertEqual(p.reserve_resources(a, "workers", ["wave/another"], ceiling=4), ["wave/another"])

    def test_processes_cannot_overbook_worker_slots(self):
        runs = [self.reserve(f"project-{i}")[0] for i in range(2)]
        for run in runs:
            p.admit(run)
        source = ("import sys; from pathlib import Path; import workflow_projects as p; "
                  "import workflow_capacity as c; from test_workflow_fixture import cpu_observation; "
                  "from datetime import datetime, timezone; "
                  "c._cpu_sample = lambda *args: cpu_observation(); "
                  "c._memory_sample = lambda: {'status':'normal','available_bytes':16*2**30,"
                  "'method':'linux_memavailable','observed_at':datetime.now(timezone.utc).isoformat()}; "
                  "print(len(p.reserve_resources(Path(sys.argv[1]), 'workers', ['w/1','w/2','w/3','w/4'], ceiling=4)))")
        def invoke(run):
            result = subprocess.run([sys.executable, "-c", source, str(run)],
                                    cwd=Path(__file__).parent, text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            return int(result.stdout)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            totals = list(pool.map(invoke, runs))
        self.assertEqual(sum(totals), 4)

    def test_eight_workers_across_slices_share_one_run_ceiling(self):
        run, _ = self.reserve("parallel", "agentic-sdlc")
        p.admit(run)
        first = [f"SLICE-001/WAVE-001/TASK-{i:03}" for i in range(1, 6)]
        second = [f"SLICE-002/WAVE-001/TASK-{i:03}" for i in range(1, 6)]
        self.assertEqual(p.reserve_resources(run, "workers", first, ceiling=17), first)
        self.assertEqual(p.reserve_resources(run, "workers", second, ceiling=17), second[:3])
        self.assertEqual(p.reserve_resources(run, "workers", first, ceiling=17), first)
        self.assertEqual(len(p._capacity(self.home)[1]["runs"][str(run)]["workers"]), 8)
        p.release_resources(run, "workers", first)
        p.complete_wave(run, "SLICE-001", "WAVE-001")
        self.assertEqual(p._capacity(self.home)[1]["runs"][str(run)]["active_waves"],
                         ["SLICE-002/WAVE-001"])
        self.assertEqual(p.reserve_resources(run, "workers", second, ceiling=17), second)

    def test_different_run_limits_do_not_become_a_shared_four_worker_cap(self):
        a, _ = self.reserve("four", "implement")
        b, _ = self.reserve("eight", "agentic-sdlc")
        p.admit(a)
        p.admit(b)
        self.assertEqual(len(p.reserve_resources(a, "workers", [f"w/{i}" for i in range(9)], ceiling=12)), 4)
        self.assertEqual(len(p.reserve_resources(b, "workers", [f"w/{i}" for i in range(9)], ceiling=12)), 8)

    def test_registry_upgrade_is_explicit_quiescent_and_preserves_retained_claims(self):
        run, _ = self.reserve("upgrade", "agentic-sdlc")
        path = self.home / "workflow-capacity/reservations.json"
        old = {"schema": "workflow/shared-capacity-v1", "next_sequence": 2,
               "runs": {str(run): {"sequence": 1, "admitted": True, "workers": [],
                       "worktrees": ["retained/worker"], "last_wave": 3, "waiting": False,
                       "active_wave": None, "native_ceiling": 17}}}
        write(path, old)
        with self.assertRaises(WorkflowError):
            p.admit(run)
        before = path.read_bytes()
        with mock.patch("workflow_objectives.authorize_coordinator"), \
                mock.patch("workflow_objectives._writers_quiescent"), \
                mock.patch("workflow_resources.require_released"):
            first = p.upgrade_capacity(run, digest(old), "fixture")
            self.assertEqual(p.upgrade_capacity(run, digest(old), "fixture"), first)
        self.assertEqual(first["before"], old)
        self.assertEqual(read(path)["runs"][str(run)]["worktrees"], ["retained/worker"])
        self.assertNotEqual(path.read_bytes(), before)

    def test_registry_upgrade_refuses_uncertain_workers_before_writes(self):
        run, _ = self.reserve("upgrade", "agentic-sdlc")
        path = self.home / "workflow-capacity/reservations.json"
        old = {"schema": "workflow/shared-capacity-v1", "next_sequence": 2,
               "runs": {str(run): {"sequence": 1, "admitted": True, "workers": ["uncertain"],
                       "worktrees": [], "last_wave": 3, "waiting": False,
                       "active_wave": None, "native_ceiling": 17}}}
        write(path, old)
        with mock.patch("workflow_objectives.authorize_coordinator"), self.assertRaises(WorkflowError):
            p.upgrade_capacity(run, digest(old), "fixture")
        self.assertEqual(read(path), old)
        self.assertFalse((path.parent / "upgrades").exists())

    def test_diagnostics_obey_memory_and_held_claim_replay(self):
        import workflow_capacity
        run, _ = self.reserve("diagnostics", "agentic-sdlc")
        p.admit(run)
        held = ["diagnostic/first/one"]
        self.assertEqual(p.reserve_resources(run, "diagnostics", held, ceiling=8), held)
        for value in ({"status": "unknown"}, {"status": "warning", "available_bytes": 4 * 2**30,
                "method": "linux_memavailable", "observed_at": datetime.now(timezone.utc).isoformat()}):
            with self.subTest(value=value), mock.patch.object(workflow_capacity, "_memory_sample", return_value=value):
                self.assertEqual(p.reserve_resources(run, "diagnostics", held + ["diagnostic/second/two"], ceiling=8), held)
        self.assertEqual(read(self.home / "workflow-capacity/reservations.json")["runs"][str(run)]["workers"], held)

    def test_cpu_pressure_retains_claims_and_waiter_fairness_then_refills(self):
        import workflow_capacity
        from test_workflow_fixture import cpu_observation
        first, _ = self.reserve("cpu-first", "agentic-sdlc")
        second, _ = self.reserve("cpu-second", "agentic-sdlc")
        p.admit(first)
        p.admit(second)
        held = ["wave/first"]
        self.assertEqual(p.reserve_resources(first, "workers", held, ceiling=8), held)
        for observation in ({"status": "unknown"}, cpu_observation(status="busy", load=8)):
            with self.subTest(observation=observation), mock.patch.object(workflow_capacity, "_cpu_sample", return_value=observation):
                self.assertEqual(p.reserve_resources(first, "workers", held + ["wave/more"], ceiling=8), held)
                self.assertEqual(p.reserve_resources(second, "workers", ["next/second"], ceiling=8), [])
                self.assertEqual(p.reserve_resources(second, "diagnostics", ["diagnostic/cpu/test"], ceiling=8), [])
        rows = read(self.home / "workflow-capacity/reservations.json")["runs"]
        self.assertEqual(rows[str(first)]["workers"], held)
        self.assertEqual(rows[str(second)]["waiting_waves"], ["next"])
        self.assertEqual(p.reserve_resources(second, "workers", ["next/second"], ceiling=8), ["next/second"])

    def test_replaying_only_held_claims_never_requires_new_cpu_observation(self):
        import workflow_capacity
        run, _ = self.reserve("cpu-replay", "agentic-sdlc")
        p.admit(run)
        held = ["wave/first"]
        p.reserve_resources(run, "workers", held, ceiling=8)
        with mock.patch.object(workflow_capacity, "_cpu_sample", side_effect=AssertionError("no new admission")):
            self.assertEqual(p.reserve_resources(run, "workers", held, ceiling=8), held)

    def test_memory_ineligible_waiter_keeps_age_without_blocking_eligible_run(self):
        import workflow_capacity
        high, _ = self.reserve("high", "agentic-sdlc", memory=8)
        low, _ = self.reserve("low", "agentic-sdlc", memory=4)
        p.admit(high)
        p.admit(low)
        self.assertEqual(p.reserve_resources(high, "workers", ["SLICE-001/WAVE-001/a"], ceiling=0), [])
        self.assertEqual(p.reserve_resources(low, "workers", ["SLICE-002/WAVE-001/b"], ceiling=0), [])
        sample = {"status": "normal", "available_bytes": 6 * 2**30,
                  "method": "linux_memavailable", "observed_at": datetime.now(timezone.utc).isoformat()}
        with mock.patch.object(workflow_capacity, "_memory_sample", return_value=sample):
            self.assertEqual(p.reserve_resources(low, "workers", ["SLICE-002/WAVE-001/b"], ceiling=1),
                             ["SLICE-002/WAVE-001/b"])
        self.assertEqual(read(self.home / "workflow-capacity/reservations.json")["runs"][str(high)]["waiting_waves"],
                         ["SLICE-001/WAVE-001"])
        p.release_resources(low, "workers", ["SLICE-002/WAVE-001/b"])
        p.complete_wave(low, "SLICE-002", "WAVE-001")
        self.assertEqual(p.reserve_resources(high, "workers", ["SLICE-001/WAVE-001/a"], ceiling=1),
                         ["SLICE-001/WAVE-001/a"])

    def test_transition_replay_cannot_release_early(self):
        run, _ = self.reserve("a")
        with self.assertRaises(WorkflowError):
            p.update(run, expected="requested", state="cleaned")
        first = p.update(run, expected="requested", state="admitted")
        self.assertEqual(first, p.update(run, expected="requested", state="admitted"))

    def test_shared_claims_preserve_all_canonical_pair_ownership(self):
        import workflow_execution as execution
        run, _ = self.reserve("project-a")
        p.update(run, expected="requested", state="admitted")
        p.update(run, expected="admitted", state="allocated")
        with mock.patch.object(execution, "validate_run", return_value=({"shared_admission": True}, {})), mock.patch.object(execution, "_reject_special_claims"), mock.patch.object(execution, "git", return_value="100644"):
            for name in ("requirements.md", "design.md"):
                path = "project-b/docs/" + name
                claim = execution.WriteClaim("exact", path)
                task = SimpleNamespace(task_id="TASK-001", write_claims=(claim,))
                with self.assertRaises(execution.ExecutionError):
                    execution._verify_claim_paths(self.repo, "project-a", [task], run)
                p.claim(run, ["project-b"])
                with self.assertRaises(execution.ExecutionError):
                    execution._verify_worker_paths(self.repo, [path], (claim,), "project-a", run)
            ordinary = execution.WriteClaim("exact", "shared/config.json")
            task = SimpleNamespace(task_id="TASK-001", write_claims=(ordinary,))
            execution._verify_claim_paths(self.repo, "project-a", [task], run)
            execution._verify_worker_paths(self.repo, [ordinary.path], (ordinary,), "project-a", run)

    def test_retired_wave_releases_absent_trees_but_retains_uncertain_paths(self):
        import workflow_capacity as capacity
        import workflow_execution as execution
        run, _ = self.reserve("project-a")
        p.admit(run)
        tasks = [f"TASK-{index:03d}" for index in range(1, 9)]
        identities = [f"FEAT-001/WAVE-001/{task}" for task in tasks]
        p.reserve_resources(run, "worktrees", identities)
        write(run / "execution/FEAT-001/coordinator.json", {"owner": "implement", "git_root": str(self.repo)})
        retained = run / "worktrees/FEAT-001/waves/WAVE-001/TASK-001"
        retained.mkdir(parents=True)
        wave = {"wave_id": "WAVE-001", "task_ids": tasks, "status": "superseded"}
        with mock.patch.object(execution, "worktrees", return_value={}), mock.patch.object(execution, "local_branch_exists", return_value=False), mock.patch("workflow_objectives.validate_run", return_value=({"shared_admission": True}, {})):
            capacity.reconcile_retired_wave(run, "FEAT-001", wave)
            from workflow_state import read
            ledger = self.home / "workflow-capacity/reservations.json"
            self.assertEqual(read(ledger)["runs"][str(run)]["worktrees"], identities[:1])
            retained.rmdir()
            capacity.reconcile_retired_wave(run, "FEAT-001", wave)
            self.assertEqual(read(ledger)["runs"][str(run)]["worktrees"], [])
            before = ledger.read_bytes()
            capacity.reconcile_retired_wave(run, "FEAT-001", wave)
            self.assertEqual(ledger.read_bytes(), before)

    def test_another_home_cannot_bypass_repository_claims(self):
        self.reserve("a")
        run, context = self.run_context("b")
        with self.assertRaises(WorkflowError):
            p.reserve(run, context, self.base / "another-home", "b" * 64)


if __name__ == "__main__":
    unittest.main()
