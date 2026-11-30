"""Factory policy, historical binding and admission boundary regressions."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine
from workflow_state import WorkflowError, read, write


class FactoryCapacityTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.run = Path(self.temporary.name).resolve() / "run-fixture"
        write(self.run / "run.json", {"owner": "agentic-sdlc"})
        from test_workflow_fixture import cpu_observation
        cpu_probe = mock.patch("workflow_capacity._cpu_sample", side_effect=lambda *args: cpu_observation())
        cpu_probe.start()
        self.addCleanup(cpu_probe.stop)

    def test_owner_defaults_and_invalid_options(self):
        value = capacity.make_policy("agentic-sdlc")
        self.assertEqual((value["worker_limit"], value["wave_task_limit"],
                          value["worker_worktree_limit"], value["min_available_memory_bytes"]),
                         (8, 16, 32, 4 * 2**30))
        self.assertEqual(capacity.make_policy("implement")["worker_limit"], 4)
        for workers in (True, 0, -1, 1.5, 65):
            with self.subTest(workers=workers), self.assertRaises(WorkflowError):
                capacity.make_policy("agentic-sdlc", worker_limit=workers)
        for memory in (True, 0, 1.99, float("nan"), float("inf")):
            with self.subTest(memory=memory), self.assertRaises(WorkflowError):
                capacity.make_policy("agentic-sdlc", min_available_memory_gib=memory)

    def test_memory_threshold_and_unknown_are_admission_only(self):
        value = capacity.policy(self.run, initialize=True)
        threshold = value["min_available_memory_bytes"]
        current = datetime.now(timezone.utc).isoformat()
        for available, expected in ((threshold - 1, 0), (threshold, 0), (threshold + 1, 8)):
            observation = {"status": "normal", "available_bytes": available,
                           "observed_at": current, "method": "linux_memavailable"}
            with self.subTest(available=available), mock.patch.object(capacity, "_memory_sample", return_value=observation):
                self.assertEqual(capacity.resource_capacity(self.run, 8), expected)
        observations = [
            {"status": "unknown", "observed_at": current},
            {"status": "normal", "available_bytes": threshold + 1, "observed_at": current,
             "method": "container_memavailable"},
            {"status": "normal", "available_bytes": threshold + 1,
             "observed_at": (datetime.now(timezone.utc) - timedelta(seconds=61)).isoformat(),
             "method": "linux_memavailable"},
        ]
        for observation in observations:
            with self.subTest(observation=observation), mock.patch.object(capacity, "_memory_sample", return_value=observation):
                self.assertEqual(capacity.resource_capacity(self.run, 8), 0)
        # The admission reader cannot terminate workers or alter workflow records.
        self.assertFalse((self.run / "execution").exists())

    def test_cpu_pressure_and_unknown_deny_new_workers_and_candidates(self):
        from test_workflow_fixture import cpu_observation
        limits = capacity.policy(self.run, initialize=True)
        memory = {"status": "normal", "available_bytes": 16 * 2**30,
                  "observed_at": datetime.now(timezone.utc).isoformat(), "method": "linux_memavailable"}
        before = (self.run / "execution-policy.json").read_bytes()
        with mock.patch.object(capacity, "_memory_sample", return_value=memory):
            for cpu in ({"status": "unknown"}, cpu_observation(status="busy", load=8.0)):
                with self.subTest(cpu=cpu), mock.patch.object(capacity, "_cpu_sample", return_value=cpu):
                    self.assertEqual(capacity.resource_capacity(self.run, 8), 0)
                    with mock.patch.object(capacity, "effective", return_value=8):
                        self.assertEqual(engine.effective_capacity(self.run, 8), 0)
                    with mock.patch.object(engine, "worktrees", return_value={}), self.assertRaises(WorkflowError):
                        capacity.reserve_integration(self.run, self.run.parent, "FEAT-001")
            with mock.patch.object(capacity, "_cpu_sample", return_value=cpu_observation()) as probe:
                self.assertEqual(capacity.resource_capacity(self.run, 8), 8)
                probe.assert_called_once_with(memory)
        self.assertEqual((self.run / "execution-policy.json").read_bytes(), before)
        self.assertEqual(capacity.policy(self.run), limits)

    def test_historical_policy_remains_exact_after_future_upgrade(self):
        original = {"schema": "workflow/execution-policy-v1", "worker_limit": 3,
                    "wave_task_limit": 6, "worker_worktree_limit": 12}
        write(self.run / "execution-policy.json", original)
        coordinator = self.run / "execution/SLICE-001/coordinator.json"
        write(coordinator, {"policy_sha256": capacity.digest(original), "status": "done"})
        before = coordinator.read_bytes()
        with mock.patch("workflow_objectives.authorize_coordinator", return_value=({"owner": "agentic-sdlc"}, {})), \
                mock.patch("workflow_objectives._writers_quiescent"), \
                mock.patch("workflow_resources.require_released"), \
                mock.patch("workflow_delivery.verify_completion"):
            write(self.run / "delivery/SLICE-001/completion.json", {"fixture": "independently verified"})
            revised = capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                             worker_limit=8, session="fixture")
            replay = capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                            worker_limit=8, session="fixture")
        self.assertEqual(revised, replay)
        self.assertEqual(capacity.policy(self.run, execution_id="SLICE-001"), original)
        self.assertEqual(capacity.policy(self.run)["worker_limit"], 8)
        self.assertEqual(coordinator.read_bytes(), before)
        archived = self.run / "policies" / (capacity.digest(original) + ".json")
        broken = read(archived)
        broken["worker_limit"] = 4
        write(archived, broken)
        with self.assertRaises(WorkflowError):
            capacity.policy(self.run, execution_id="SLICE-001")

    def test_prepared_execution_blocks_policy_upgrade_before_effects(self):
        original = capacity.policy(self.run, initialize=True)
        write(self.run / "execution/SLICE-001/coordinator.json",
              {"policy_sha256": capacity.digest(original), "status": "waves_running"})
        before = {path.relative_to(self.run): path.read_bytes() for path in self.run.rglob("*.json")}
        with mock.patch("workflow_objectives.authorize_coordinator", return_value=({"owner": "agentic-sdlc"}, {})), \
                mock.patch("workflow_objectives._writers_quiescent"), \
                mock.patch("workflow_resources.require_released"), self.assertRaises(WorkflowError):
            capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                   worker_limit=12, session="fixture")
        self.assertEqual({path.relative_to(self.run): path.read_bytes() for path in self.run.rglob("*.json")}, before)

    def test_interrupted_policy_revision_fences_claims_and_replays_once(self):
        original = capacity.policy(self.run, initialize=True)
        original_write = capacity.write

        def cut(path, value, **options):
            if path == self.run / "execution-policy.json":
                raise OSError("synthetic interruption after immutable revision")
            return original_write(path, value, **options)

        with mock.patch("workflow_objectives.authorize_coordinator", return_value=({"owner": "agentic-sdlc"}, {})), \
                mock.patch("workflow_objectives._writers_quiescent"), \
                mock.patch("workflow_resources.require_released"):
            with mock.patch.object(capacity, "write", side_effect=cut), self.assertRaises(OSError):
                capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                       worker_limit=12, session="fixture")
            with self.assertRaisesRegex(WorkflowError, "pending policy revision"):
                capacity.policy(self.run)
            receipt = capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                             worker_limit=12, session="fixture")
            self.assertEqual(receipt, capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                                            worker_limit=12, session="fixture"))
        self.assertEqual(len(list((self.run / "policies/revisions").glob("*.json"))), 1)
        write(self.run / "execution-policy.json", original)
        with self.assertRaisesRegex(WorkflowError, "pending policy revision"):
            capacity.policy(self.run)

    def test_returning_to_previous_limit_is_a_new_revision_not_a_cycle(self):
        original = capacity.policy(self.run, initialize=True)
        with mock.patch("workflow_objectives.authorize_coordinator", return_value=({"owner": "agentic-sdlc"}, {})), \
                mock.patch("workflow_objectives._writers_quiescent"), \
                mock.patch("workflow_resources.require_released"):
            same = capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                          worker_limit=8, session="fixture")
            self.assertEqual(same["status"], "unchanged")
            capacity.revise_policy(self.run, expected_sha256=capacity.digest(original),
                                   worker_limit=12, session="fixture")
            middle = capacity.policy(self.run)
            capacity.revise_policy(self.run, expected_sha256=capacity.digest(middle),
                                   worker_limit=8, session="fixture")
        final = capacity.policy(self.run)
        self.assertEqual(final["worker_limit"], 8)
        self.assertEqual(final["revision"], 3)
        self.assertNotEqual(capacity.digest(final), capacity.digest(original))


class PreparationCapacityTests(unittest.TestCase):
    """Real Git and CLI preparation; native identity/readiness are fixtures."""

    def fixture(self, worker_limit=None):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_readiness

        fixture = DirectExecutionTests()
        fixture.workflow_owner = "agentic-sdlc"
        fixture.worker_limit = worker_limit
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        seed_readiness(fixture.run_dir, "FEAT-001", fixture.plan, session=fixture.session)
        return fixture

    def prepare_cli(self, fixture, *options):
        return subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("workflow_transition.py")),
             "prepare", "--run-dir", str(fixture.run_dir), "--project-root", str(fixture.project),
             "--execution", "FEAT-001", "--plan", str(fixture.plan), *options],
            cwd=fixture.project, capture_output=True, text=True, check=False,
        )

    def assert_prepared_policy(self, fixture, expected, options=()):
        policy_path = fixture.run_dir / "execution-policy.json"
        frozen_policy = policy_path.read_bytes()
        result = self.prepare_cli(fixture, *options)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "ok")
        coordinator = read(engine.coordinator_path(fixture.run_dir, "FEAT-001"))
        self.assertEqual(coordinator["capacity"], expected)
        self.assertEqual(coordinator["policy_sha256"], capacity.digest(read(policy_path)))
        self.assertEqual(policy_path.read_bytes(), frozen_policy)
        self.assertEqual(coordinator["status"], "prepared")
        self.assertIsNone(coordinator["active_wave"])
        integration = Path(coordinator["integration_worktree"])
        self.assertIn(integration, engine.worktrees(fixture.project))
        self.assertEqual(engine.head(integration), coordinator["base_head"])
        from test_workflow_execution import git
        self.assertEqual(git(integration, "status", "--porcelain"), "")
        self.assertTrue(coordinator["wave_ids"])
        for wave_id in coordinator["wave_ids"]:
            wave = read(engine.wave_path(fixture.run_dir, "FEAT-001", wave_id))
            self.assertEqual(wave["status"], "planned")
            for task_id in wave["task_ids"]:
                task = read(engine.task_path(fixture.run_dir, "FEAT-001", wave_id, task_id))
                self.assertEqual(task["status"], "planned")
                self.assertFalse(engine.assignment_path(fixture.run_dir, "FEAT-001", wave_id, task_id).exists())

    def test_prepare_cli_omission_uses_default_policy(self):
        self.assert_prepared_policy(self.fixture(), 8)

    def test_prepare_cli_omission_uses_configured_policy(self):
        self.assert_prepared_policy(self.fixture(worker_limit=3), 3)

    def test_prepare_cli_matching_explicit_capacity_retains_policy(self):
        self.assert_prepared_policy(self.fixture(worker_limit=3), 3, ("--capacity", "3"))

    def test_prepare_cli_invalid_or_mismatched_capacity_has_no_allocation_effects(self):
        from test_workflow_execution import git

        fixture = self.fixture()
        before = {path.relative_to(fixture.run_dir): path.read_bytes()
                  for path in fixture.run_dir.rglob("*") if path.is_file()}
        worktrees = engine.worktrees(fixture.project)
        refs = git(fixture.project, "for-each-ref", "--format=%(refname) %(objectname)")
        for requested, code in (("0", "RESOURCE_LIMIT"), ("-1", "RESOURCE_LIMIT"),
                                ("65", "RESOURCE_LIMIT"), ("3", "REPLAN_REQUIRED")):
            with self.subTest(capacity=requested):
                result = self.prepare_cli(fixture, "--capacity", requested)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["code"], code)
                after = {path.relative_to(fixture.run_dir): path.read_bytes()
                         for path in fixture.run_dir.rglob("*") if path.is_file()}
                # The owner records failed-operation timing, never allocation authority.
                self.assertEqual(set(after), set(before))
                for relative, raw in before.items():
                    if relative != Path("workflow-timing.json"):
                        self.assertEqual(after[relative], raw, str(relative))
                self.assertEqual(engine.worktrees(fixture.project), worktrees)
                self.assertEqual(git(fixture.project, "for-each-ref", "--format=%(refname) %(objectname)"), refs)
                for relative in ("execution/FEAT-001", "bases/FEAT-001", "prepared-bases/FEAT-001.json",
                                 "worktrees/FEAT-001", "objective-impact/execution/FEAT-001.json"):
                    self.assertFalse((fixture.run_dir / relative).exists(), relative)

    def test_prepare_cli_rejects_capacity_before_external_shared_claim(self):
        from test_workflow_fixture import seed_readiness, seed_validation
        from test_workflow_spec_bootstrap import SdlcContractPreparationTests
        import workflow_projects as projects

        fixture = SdlcContractPreparationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.project = fixture.repo / "service"
        fixture.publish_and_plan()
        fixture.plan.write_text(fixture.plan.read_text().replace("service/pair.py", "shared/config.json"))
        seed_validation(fixture.plan)
        seed_readiness(fixture.run_dir, "FEAT-001", fixture.plan, session=fixture.session)
        run = read(fixture.run_dir / "run.json")
        self.assertTrue(run["shared_admission"])
        self.assertEqual(projects.get(fixture.run_dir)["claims"], ["service"])
        registry = projects.registry(Path(run["git_common_dir"]))
        before = {path.relative_to(registry): path.read_bytes()
                  for path in registry.rglob("*") if path.is_file()}
        for requested, code in (("0", "RESOURCE_LIMIT"), ("-1", "RESOURCE_LIMIT"),
                                ("65", "RESOURCE_LIMIT"), ("3", "REPLAN_REQUIRED")):
            with self.subTest(capacity=requested):
                result = self.prepare_cli(fixture, "--capacity", requested)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertEqual(json.loads(result.stdout)["code"], code)
                self.assertEqual({path.relative_to(registry): path.read_bytes()
                                  for path in registry.rglob("*") if path.is_file()}, before)
                self.assertFalse(engine.coordinator_path(fixture.run_dir, "FEAT-001").exists())
                self.assertFalse((fixture.run_dir / "prepared-bases/FEAT-001.json").exists())
                self.assertFalse((fixture.run_dir / "worktrees/FEAT-001").exists())
        self.assert_prepared_policy(fixture, 8)
        self.assertEqual(projects.get(fixture.run_dir)["claims"], ["service", "shared/config.json"])


if __name__ == "__main__":
    unittest.main()
