"""Resource-only deferral contracts using real Git and synthetic host observations."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import time
import unittest
from unittest import mock

import workflow_capacity as capacity
import workflow_execution as engine
import workflow_projects as projects
import workflow_statistics as statistics
import workflow_task_claims as claims
import workflow_state as state
from test_workflow_execution import capacity_fixture
import test_workflow_factory_candidates as candidates
from workflow_state import WorkflowError, read, write


class ResourceDeferralTests(unittest.TestCase):
    fixture = candidates.CandidateAdmissionTests.fixture
    next_plan = candidates.CandidateAdmissionTests.next_plan

    def running_empty(self, fixture):
        """An empty running wave is a supported resource-wait checkpoint."""
        path = engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001")
        wave = read(path)
        wave.update(status="running", base_head=engine.head(
            Path(read(engine.coordinator_path(fixture.run_dir, "FEAT-001"))["integration_worktree"])))
        write(path, wave)

    def authoritative_bytes(self, fixture):
        paths = [p for p in fixture.run_dir.rglob("*.json")
                 if "statistics" not in p.relative_to(fixture.run_dir).parts
                 and p.name != "workflow-timing.json"]
        paths += list((fixture.home / "workflow-capacity").glob("*.json"))
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}

    def test_empty_resource_deferral_skips_verification_and_statistics_without_mutation(self):
        fixture = self.fixture()
        for operation in (engine.prepare_wave, engine.refill_wave):
            with self.subTest(operation=operation.__name__):
                if operation is engine.refill_wave:
                    self.running_empty(fixture)
                write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 0))
                before = self.authoritative_bytes(fixture)
                with mock.patch.object(engine, "_verify_execution_objective_impact",
                                       wraps=engine._verify_execution_objective_impact) as basis, \
                        mock.patch.object(claims, "select", wraps=claims.select) as select, \
                        mock.patch.object(statistics, "safe_record", wraps=statistics.safe_record) as record:
                    result = operation(fixture.run_dir, "FEAT-001", "WAVE-001")
                self.assertEqual(result, [])
                self.assertIs(type(result), list)
                self.assertEqual(self.authoritative_bytes(fixture), before)
                self.assertEqual((basis.call_count, select.call_count, record.call_count), (0, 0, 0))
        timing = read(fixture.run_dir / "workflow-timing.json")["stages"]
        self.assertGreater(timing["preparation"]["count"], 0)
        self.assertGreater(timing["admission"]["count"], 0)

    def test_host_denials_and_native_fallback_keep_the_existing_capacity_policy(self):
        fixture = self.fixture()
        path = fixture.run_dir / "host-capacity.json"
        for probe, sample in (("_memory_sample", {"status": "unknown"}),
                              ("_cpu_sample", {"status": "busy"})):
            with self.subTest(probe=probe), mock.patch.object(capacity, probe, return_value=sample), \
                    mock.patch.object(engine, "_verify_execution_objective_impact") as basis:
                self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001"), [])
                basis.assert_not_called()
        for observation in (None, {**capacity_fixture(fixture.run_dir, 0),
                                   "observed_at": "2000-01-01T00:00:00+00:00"}):
            if observation is None:
                path.unlink()
            else:
                write(path, observation)
            with mock.patch.object(engine, "_verify_execution_objective_impact",
                                   side_effect=engine.ExecutionError("EXPECTED_FULL_PATH", "basis reached")) as basis:
                with self.assertRaises(engine.ExecutionError) as caught:
                    engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
                self.assertEqual(caught.exception.code, "EXPECTED_FULL_PATH")
                basis.assert_called_once()

    def test_positive_capacity_keeps_basis_readiness_claim_and_policy_checks(self):
        import workflow_readiness as readiness
        fixture = self.fixture()
        original_plan = fixture.plan.read_bytes()
        fixture.plan.write_bytes(original_plan + b"\nchanged basis\n")
        with self.assertRaises(engine.ExecutionError):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        fixture.plan.write_bytes(original_plan)
        for owner, name, code in ((readiness, "require", "READINESS_PENDING"),
                                   (claims, "select", "CLAIM_CONFLICT")):
            with self.subTest(check=name), mock.patch.object(
                    owner, name, side_effect=WorkflowError(code, "synthetic owner denial")) as check:
                with self.assertRaises(engine.ExecutionError) as caught:
                    engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
                self.assertEqual(caught.exception.code, code)
                check.assert_called_once()
        selected = read(fixture.run_dir / "execution-policy.json")
        path = fixture.run_dir / "policies" / (capacity.digest(selected) + ".json")
        original_policy = path.read_bytes()
        value = read(path)
        value["worker_limit"] += 1
        write(path, value)
        with self.assertRaises(engine.ExecutionError) as changed_policy:
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual(changed_policy.exception.code, "RESOURCE_LIMIT")
        path.write_bytes(original_policy)
        with mock.patch.object(engine, "_verify_execution_objective_impact",
                               wraps=engine._verify_execution_objective_impact) as basis, \
                mock.patch.object(claims, "select", wraps=claims.select) as select, \
                mock.patch.object(statistics, "safe_record", wraps=statistics.safe_record) as stats:
            assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertTrue(assignments)
        self.assertGreater(basis.call_count, 0)
        self.assertGreater(select.call_count, 0)
        self.assertGreater(stats.call_count, 0)

    def test_interrupted_reservation_replays_when_fresh_native_capacity_is_zero(self):
        from test_workflow_task_claims import TaskClaimTests
        fixture = self.fixture()
        TaskClaimTests.second(self, fixture, "x.txt")
        original = projects.reserve_resources

        def interrupted(run, kind, identities, **kwargs):
            result = original(run, kind, identities, **kwargs)
            if kind == "workers":
                raise RuntimeError("declared crash after worker reservation")
            return result

        with mock.patch.object(projects, "reserve_resources", side_effect=interrupted), \
                self.assertRaisesRegex(RuntimeError, "declared crash"):
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        _, active, reserved, _ = claims.inventory(fixture.run_dir)
        self.assertFalse(active)
        self.assertTrue(reserved)
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 0))
        with self.assertRaisesRegex(engine.ExecutionError, "reconcile interrupted"):
            engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001")
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual({("FEAT-001", "WAVE-001", row["task_id"]) for row in assignments}, reserved)
        self.assertEqual(claims.inventory(fixture.run_dir)[1], reserved)

    def test_malformed_capacity_and_unauthorized_cli_still_fail(self):
        import workflow_transition as transition
        fixture = self.fixture()
        native = capacity_fixture(fixture.run_dir, 0)
        native["native_slots"] = False
        write(fixture.run_dir / "host-capacity.json", native)
        with self.assertRaises(engine.ExecutionError) as caught:
            engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertEqual(caught.exception.code, "CAPACITY_UNAVAILABLE")
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 0))
        args = transition.parser().parse_args([
            "wave-prepare", "--run-dir", str(fixture.run_dir),
            "--execution", "FEAT-001", "--wave", "WAVE-001"])
        with mock.patch.object(transition, "runtime_session_identity", return_value="foreign-native-session"), \
                mock.patch.object(engine, "prepare_wave") as prepare:
            with self.assertRaises(WorkflowError):
                transition.execute(args)
            prepare.assert_not_called()

    def test_mutating_empty_return_still_records_statistics(self):
        fixture = self.fixture()
        self.running_empty(fixture)
        path = engine.wave_path(fixture.run_dir, "FEAT-001", "WAVE-001")
        wave = read(path)
        wave["status"] = "preparing"
        write(path, wave)
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 0))
        with mock.patch.object(statistics, "safe_record", wraps=statistics.safe_record) as stats:
            self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001"), [])
        self.assertEqual(read(path)["status"], "running")
        stats.assert_called_once()

    def test_peer_workers_remain_unchanged_during_empty_wave_resource_deferral(self):
        from test_workflow_task_claims import TaskClaimTests
        fixture = self.fixture()
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        self.assertTrue(assignments)
        TaskClaimTests.second(self, fixture, "x.txt")
        before = self.authoritative_bytes(fixture)
        with mock.patch.object(capacity, "_cpu_sample", return_value={"status": "busy"}), \
                mock.patch.object(engine, "_verify_execution_objective_impact") as basis, \
                mock.patch.object(claims, "select") as select:
            self.assertEqual(engine.prepare_wave(fixture.run_dir, "FEAT-002", "WAVE-001"), [])
        basis.assert_not_called()
        select.assert_not_called()
        self.assertEqual(self.authoritative_bytes(fixture), before)

    def test_arm_capacity_message_does_not_misattribute_host_denial_to_native_slots(self):
        fixture = self.fixture()
        assignment = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")[0]
        write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 4))
        before = self.authoritative_bytes(fixture)
        with mock.patch.object(capacity, "_cpu_sample", return_value={"status": "busy"}):
            with self.assertRaises(engine.ExecutionError) as caught:
                engine.arm_task(fixture.run_dir, "FEAT-001", "WAVE-001", assignment["task_id"],
                                assignment["assignment_digest"], next_session_sha256="a" * 64)
        self.assertEqual(caught.exception.code, "CAPACITY_WAIT")
        self.assertIn("native or host-resource limits", str(caught.exception))
        self.assertNotIn("native capacity is exhausted", str(caught.exception))
        self.assertEqual(self.authoritative_bytes(fixture), before)


def benchmark(output):
    """Paired invocations on equivalent real-Git fixtures; no stopwatch assertions."""
    case = ResourceDeferralTests()
    rows = []
    try:
        fixture = case.fixture()
        for operation in (engine.prepare_wave, engine.refill_wave):
            if operation is engine.refill_wave:
                case.running_empty(fixture)
            write(fixture.run_dir / "host-capacity.json", capacity_fixture(fixture.run_dir, 0))
            before = case.authoritative_bytes(fixture)
            stats_seconds = [0.0]
            body_seconds = [0.0]
            lock_seconds = [0.0]
            lock_depth = [0]
            original_record, original_lock = statistics.safe_record, state.lock
            import workflow_timing as timing_owner
            original_measure = timing_owner.measure

            def record(*args, **kwargs):
                started = time.monotonic()
                try:
                    return original_record(*args, **kwargs)
                finally:
                    stats_seconds[0] += time.monotonic() - started

            @contextmanager
            def measure(*args, **kwargs):
                with original_measure(*args, **kwargs):
                    started = time.monotonic()
                    try:
                        yield
                    finally:
                        body_seconds[0] += time.monotonic() - started

            @contextmanager
            def owner_lock(root, *args, **kwargs):
                with original_lock(root, *args, **kwargs):
                    outer = Path(root) == fixture.run_dir.parent and not args and not kwargs and lock_depth[0] == 0
                    lock_depth[0] += 1
                    started = time.monotonic()
                    try:
                        yield
                    finally:
                        lock_depth[0] -= 1
                        if outer:
                            lock_seconds[0] += time.monotonic() - started

            with mock.patch.object(statistics, "safe_record", side_effect=record) as stats, \
                    mock.patch.object(state, "lock", side_effect=owner_lock), \
                    mock.patch.object(timing_owner, "measure", side_effect=measure), \
                    mock.patch.object(engine, "_verify_execution_objective_impact",
                                      wraps=engine._verify_execution_objective_impact) as basis, \
                    mock.patch.object(claims, "select", wraps=claims.select) as select:
                started = time.monotonic()
                result = operation(fixture.run_dir, "FEAT-001", "WAVE-001")
                elapsed = time.monotonic() - started
            rows.append({"operation": operation.__name__, "result": result,
                         "elapsed_seconds": elapsed, "outer_lock_seconds": lock_seconds[0],
                         "statistics_seconds": stats_seconds[0],
                         "body_seconds": body_seconds[0],
                         "basis_calls": basis.call_count, "claim_select_calls": select.call_count,
                         "statistics_calls": stats.call_count,
                         "authoritative_state_unchanged": before == case.authoritative_bytes(fixture)})
        Path(output).write_text(json.dumps({"fixture": "real Git factory; three independent ready tasks; synthetic native zero and healthy host", "rows": rows}, indent=2) + "\n")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    unittest.main()
