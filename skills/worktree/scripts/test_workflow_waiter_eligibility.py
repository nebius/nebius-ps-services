"""Real Git repair waiters; host/native observations are synthetic fixture inputs."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import threading
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine
import workflow_projects as projects
from workflow_state import lock, read, write
from test_workflow_fixture import prepare_execution
import test_workflow_prerequisite_lifecycle as lifecycle
from test_workflow_prerequisite_lifecycle import repair


class WaiterEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.fixture = lifecycle.PrerequisiteLifecycleTests(
            "test_admission_replay_drift_and_gate_denial_have_no_effects")
        self.addCleanup(self.fixture.doCleanups)
        complete = repair.complete_remediation

        def queue_before_completion(run, execution, *args, **kwargs):
            self.assertTrue(read(run / "run.json")["shared_admission"])
            self.fixture.phase("sdlc-auto-steering")
            self.fixture.refresh()
            self.fixture.phase("sdlc-implement-plan")
            reserve = projects.reserve_resources

            def deny_only_final_worker_observation(selected, kind, identities, **options):
                if kind == "workers":
                    with mock.patch.object(capacity, "_memory_sample", return_value={"status": "unknown"}):
                        return reserve(selected, kind, identities, **options)
                return reserve(selected, kind, identities, **options)

            # The ordinary owner performs both reservations and publishes the
            # completed-empty running wave. Only host observation is synthetic.
            with mock.patch.object(projects, "reserve_resources", side_effect=deny_only_final_worker_observation):
                self.assertEqual(engine.prepare_wave(run, execution, "WAVE-001"), [])
            empty = read(engine.wave_path(run, execution, "WAVE-001"))
            self.assertEqual(empty["status"], "running")
            self.assertEqual(empty["active_task_ids"], [])
            self.assertIsNone(empty["blocker"])
            self.assertTrue((run / f"resource-reservations/{execution}-WAVE-001.json").is_file())
            return complete(run, execution, *args, **kwargs)

        with mock.patch.object(repair, "complete_remediation", side_effect=queue_before_completion):
            self.fixture.setUp()
        self.run = self.fixture.run
        self.home = self.run.parents[2]
        self.first = "FEAT-001/WAVE-001"
        self.second = "FEAT-002/WAVE-001"
        self.first_ids = [self.first + "/" + task for task in read(
            engine.wave_path(self.run, "FEAT-001", "WAVE-001"))["task_ids"]]
        self.second_ids = [self.second + "/TASK-001"]
        # Prepare a genuinely independent execution in the same Git run. Its
        # native inventory and repaired design evidence remain explicit fixtures.
        plan = self.run / "plans/FEAT-002.plan.v1.md"
        text = self.fixture.f.plan.read_text().split("### TASK-002")[0]
        plan.write_text(text.replace("FEAT-001", "FEAT-002")
                        .replace("a.txt", "peer.txt").replace("runtime:test-a", "runtime:test-peer"))
        plan.with_suffix(".md.lock").write_text("locked\n")
        prepare_execution(self.run, self.fixture.f.project, "FEAT-002", plan, 4,
                          session=self.fixture.f.session)
        engine.seal_tdd_base(self.run, "FEAT-002", "test: independent waiter baseline")
        self.registry = self.home / "workflow-capacity/reservations.json"

    def first_bytes(self):
        roots = [self.run / "execution/FEAT-001", self.run / "repairs/FEAT-001"]
        return {str(path.relative_to(self.run)): path.read_bytes()
                for root in roots for path in root.rglob("*") if path.is_file()} | {
            "physical_receipt": (self.run / "resource-reservations/FEAT-001-WAVE-001.json").read_bytes()}

    def request_second(self, ceiling=8):
        return projects.reserve_resources(self.run, "workers", self.second_ids, ceiling=ceiling)

    @contextmanager
    def changed(self, path, value):
        original = path.read_bytes() if path.exists() else None
        write(path, value)
        try:
            yield
        finally:
            if original is None:
                path.unlink()
            else:
                path.write_bytes(original)

    def test_pending_repair_waiter_does_not_block_independent_execution(self):
        before = self.first_bytes()
        old = read(self.registry)["runs"][str(self.run)]
        assignments = engine.prepare_wave(self.run, "FEAT-002", "WAVE-001")
        self.assertEqual([item["task_id"] for item in assignments], ["TASK-001"])
        after = read(self.registry)["runs"][str(self.run)]
        self.assertEqual(after["waiting_waves"], [self.first])
        self.assertEqual(after["last_wave"], old["last_wave"])
        self.assertEqual(after["sequence"], old["sequence"])
        self.assertEqual([key for key in after["worktrees"] if key.startswith(self.first + "/")], self.first_ids)
        self.assertEqual(self.first_bytes(), before)
        replay = self.registry.read_bytes()
        self.assertEqual(self.request_second(), self.second_ids)
        self.assertEqual(self.registry.read_bytes(), replay)

    def test_normal_prerequisite_begin_restores_original_queue_priority(self):
        before = self.fixture.control_path.read_bytes()
        self.fixture.begin()
        self.assertEqual(self.request_second(), [])
        self.assertEqual(read(self.registry)["runs"][str(self.run)]["waiting_waves"],
                         [self.first, self.second])
        self.fixture.phase("sdlc-auto-steering")
        self.fixture.refresh()
        self.fixture.phase("sdlc-implement-plan")
        assignments = engine.refill_wave(self.run, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in assignments], [key.rsplit("/", 1)[1] for key in self.first_ids])
        self.assertEqual(self.fixture.control_path.read_bytes(), before)

    def test_active_reserved_allocated_and_interrupted_waiters_are_unskippable(self):
        wave_path = engine.wave_path(self.run, "FEAT-001", "WAVE-001")
        coordinator_path = engine.coordinator_path(self.run, "FEAT-001")
        task_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        wave, coordinator, task = read(wave_path), read(coordinator_path), read(task_path)
        cases = [
            (wave_path, {**wave, "active_task_ids": ["TASK-001"]}),
            (wave_path, {**wave, "status": "preparing"}),
            (wave_path, {**wave, "status": "planned"}),
            (wave_path, {**wave, "base_head": "f" * 40}),
            (wave_path, {**wave, "capacity": wave["capacity"] + 1}),
            (coordinator_path, {**coordinator, "active_wave": None}),
            (task_path, {**task, "attempt": 1}),
            (task_path, {**task, "assignment_digest": "a" * 64}),
            (task_path, {**task, "reserved_native_session_sha256": "b" * 64}),
            (task_path, {**task, "dispatched_at": "2026-01-01T00:00:00Z"}),
            (self.run / "resource-reservations/FEAT-001-WAVE-001.json", {"interrupted": True}),
            (self.run / "execution/FEAT-001/recoveries/TASK-001-1-native.json", {"interrupted": True}),
            (self.run / "factory/native-launches" / ("c" * 64 + ".json"), {
                "schema": "workflow/native-launch-v1", "run_id": self.run.name,
                "execution_id": "FEAT-001", "wave_id": "WAVE-001", "task_id": "TASK-001"}),
        ]
        for path, value in cases:
            with self.subTest(path=path, fields=value), self.changed(path, value):
                self.assertEqual(self.request_second(), [])
        for field, value in (("workers", self.first_ids), ("worktrees", self.first_ids[:-1]),
                             ("active_waves", [self.first])):
            state = read(self.registry)
            state["runs"][str(self.run)][field] = value
            with self.subTest(field=field), self.changed(self.registry, state):
                self.assertEqual(self.request_second(), [])
        for relative in ("execution/FEAT-001/assignments/WAVE-001",
                         "execution/FEAT-001/current-assignments/WAVE-001",
                         "worktrees/FEAT-001/waves/WAVE-001"):
            path = self.run / relative
            path.mkdir(parents=True)
            try:
                with self.subTest(relative=relative):
                    self.assertEqual(self.request_second(), [])
            finally:
                path.rmdir()

    def test_unknown_corrupt_and_stale_authority_never_skip(self):
        control = read(self.fixture.control_path)
        for change in ({"status": "resolved"}, {"schema": "unsupported"},
                       {"current_classification_id": "missing"}):
            with self.subTest(change=change), self.changed(self.fixture.control_path, {**control, **change}):
                self.assertEqual(self.request_second(), [])
        original = self.fixture.control_path.read_bytes()
        try:
            self.fixture.control_path.write_text("{malformed")
            self.assertEqual(self.request_second(), [])
        finally:
            self.fixture.control_path.write_bytes(original)
        wave_path = engine.wave_path(self.run, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        for change in ({"execution_id": "FEAT-999"}, {"ready_task_ids": []},
                       {"task_ids": ["TASK-999"]}):
            with self.subTest(change=change), self.changed(wave_path, {**wave, **change}):
                self.assertEqual(self.request_second(), [])

    def test_frozen_plan_membership_and_complete_physical_receipt_are_required(self):
        task_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        task = read(task_path)
        changed = {**task["task"], "goal": "tampered but self-consistent"}
        with self.changed(task_path, {**task, "task": changed, "task_definition_digest": engine.sha256_json(changed)}):
            self.assertEqual(self.request_second(), [])
        plan = self.fixture.f.plan
        original = plan.read_bytes()
        try:
            plan.write_bytes(original + b"\nChanged frozen plan.\n")
            self.assertEqual(self.request_second(), [])
        finally:
            plan.write_bytes(original)
        receipt = self.run / "resource-reservations/FEAT-001-WAVE-001.json"
        value = read(receipt)
        for change in ({"task_ids": value["task_ids"][:-1]}, {"policy_sha256": "f" * 64}):
            with self.subTest(change=change), self.changed(receipt, {**value, **change}):
                self.assertEqual(self.request_second(), [])
        original = receipt.read_bytes()
        receipt.unlink()
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            receipt.write_bytes(original)
            receipt.chmod(0o600)
        self.assertEqual(self.request_second(), self.second_ids)

    def test_integration_branch_and_complete_git_observations_are_required(self):
        integration = Path(self.fixture.coordinator["integration_worktree"])
        original_branch = self.fixture.coordinator["integration_branch"]
        original_head = engine.head(integration)
        engine.git(integration, ["checkout", "--detach", original_head], "detach fixture integration")
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            engine.git(integration, ["checkout", original_branch], "restore fixture branch")
        engine.git(integration, ["checkout", "-b", "fixture-foreign", original_head], "foreign fixture branch")
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            engine.git(integration, ["checkout", original_branch], "restore fixture branch")
            engine.git(integration, ["branch", "-d", "fixture-foreign"], "remove fixture branch")
        git = engine._git_process

        def lookup_error(argv, *args, **kwargs):
            if argv[1] == "show-ref":
                return SimpleNamespace(returncode=1, stdout=b"", stderr=b"synthetic lookup failure")
            return git(argv, *args, **kwargs)

        with mock.patch.object(engine, "_git_process", side_effect=lookup_error):
            self.assertEqual(self.request_second(), [])
        self.assertEqual(self.request_second(), self.second_ids)

    def test_git_orphans_and_moved_integration_are_unskippable(self):
        integration = Path(self.fixture.coordinator["integration_worktree"])
        original = engine.head(integration)
        branch = (f"codex/agentic-sdlc/{engine._safe_id(self.run.name)}/"
                  "feat-001/wave-001/task-001")
        engine.git(integration, ["branch", branch, original], "fixture orphan branch")
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            engine.git(integration, ["branch", "-D", branch], "remove exact fixture branch")
        worker = self.run / "worktrees/FEAT-001/waves/WAVE-001/TASK-001"
        engine.git(integration, ["worktree", "add", "--detach", str(worker), original], "fixture orphan registration")
        moved = self.fixture.f.root / "moved-fixture-worker"
        worker.parent.rename(moved)
        try:
            self.assertFalse(worker.parent.exists())
            self.assertEqual(self.request_second(), [])
        finally:
            moved.rename(worker.parent)
            engine.git(integration, ["worktree", "remove", str(worker)], "remove exact fixture worktree")
            worker.parent.rmdir()
        engine.git(integration, ["commit", "--allow-empty", "-m", "fixture moved integration"], "fixture integration move")
        moved_head = engine.head(integration)
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            engine.git(integration, ["update-ref", "HEAD", original, moved_head], "restore exact fixture integration")
        self.assertEqual(self.request_second(), self.second_ids)

    def test_runtime_leases_and_partial_journals_prevent_exclusion(self):
        lease = self.home / "workflow-resources" / ("a" * 64 + ".json")
        with self.changed(lease, {"schema": "workflow/runtime-lease-v1", "status": "active",
                                 "run_dir": str(self.run), "execution_id": "FEAT-001", "wave_id": "WAVE-001"}):
            self.assertEqual(self.request_second(), [])
        journal = self.run / "execution/FEAT-001/journals/WAVE-001.jsonl"
        journal.write_text('{"event":"worker-allocation-intent"}\n')
        try:
            self.assertEqual(self.request_second(), [])
        finally:
            journal.unlink()
        self.assertEqual(self.request_second(), self.second_ids)

    def test_capacity_lock_rechecks_physical_membership_after_git_observation(self):
        original_lock = projects.lock

        @contextmanager
        def altered_capacity(root, *args, **kwargs):
            if root == self.home / "workflow-capacity":
                state = read(self.registry)
                state["runs"][str(self.run)]["worktrees"].remove(self.first_ids[0])
                write(self.registry, state)
            with original_lock(root, *args, **kwargs):
                yield

        with mock.patch.object(projects, "lock", side_effect=altered_capacity):
            self.assertEqual(self.request_second(), [])

    def test_other_run_waiter_and_diagnostics_keep_existing_fairness(self):
        state = read(self.registry)
        other = self.run.parent / "run-other"
        write(other / "run.json", read(self.run / "run.json"))
        capacity.policy(other, initialize=True)
        state["runs"][str(other)] = {**state["runs"][str(self.run)], "sequence": 0,
                                   "waiting_waves": [self.first]}
        write(self.registry, state)
        with mock.patch.object(projects, "_prohibited_waiter", wraps=projects._prohibited_waiter) as check:
            self.assertEqual(self.request_second(), [])
            self.assertTrue(all(call.args[0] == self.run for call in check.call_args_list))
        with mock.patch.object(projects, "_prohibited_waiter", side_effect=AssertionError("diagnostic fairness")):
            self.assertEqual(projects.reserve_resources(self.run, "diagnostics", ["diagnostic/failure/reader"],
                                                       ceiling=8), ["diagnostic/failure/reader"])

    def test_resource_denials_remain_effective(self):
        from test_workflow_fixture import cpu_observation
        for memory in ({"status": "unknown"}, {"status": "critical", "available_bytes": 1}):
            with self.subTest(memory=memory), mock.patch.object(capacity, "_memory_sample", return_value=memory):
                self.assertEqual(self.request_second(), [])
        with mock.patch.object(capacity, "_cpu_sample", return_value=cpu_observation(status="busy", load=8)):
            self.assertEqual(self.request_second(), [])
        self.assertEqual(self.request_second(ceiling=0), [])
        self.assertEqual(self.request_second(), self.second_ids)

    def test_direct_reservation_locks_project_before_shared_capacity(self):
        entered, finished = threading.Event(), threading.Event()
        errors = []

        def request():
            entered.set()
            try:
                self.assertEqual(self.request_second(), [])
            except BaseException as error:
                errors.append(error)
            finally:
                finished.set()

        with lock(self.run.parent):
            worker = threading.Thread(target=request)
            worker.start()
            self.assertTrue(entered.wait(2))
            self.assertFalse(finished.wait(0.1))
            # If the requester acquired shared capacity first this lock would
            # time out. Publish actual prerequisite authority while it waits.
            with lock(self.home / "workflow-capacity"):
                self.fixture.begin()
        worker.join(15)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])

    def test_unexpected_classifier_error_is_not_treated_as_a_prohibition(self):
        import repair_prerequisite_work
        with mock.patch.object(repair_prerequisite_work, "allocation_prohibition",
                               side_effect=RuntimeError("unexpected classifier defect")):
            with self.assertRaisesRegex(RuntimeError, "unexpected classifier defect"):
                self.request_second()


if __name__ == "__main__":
    unittest.main()
