"""Stopped deferral with real Git and explicitly synthetic native exit evidence."""

from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_continuation as continuation
from workflow_state import WorkflowError, digest, read, write
import test_workflow_continuation as continuation_fixtures


class StoppedDeferralTests(unittest.TestCase):
    setUp = continuation_fixtures.ContinuationTests.setUp
    queue = continuation_fixtures.ContinuationTests.queue
    defer = continuation_fixtures.ContinuationTests.defer

    def stopped(self):
        engine.seal_tdd_base(self.run, "FEAT-001", "test: stopped candidate base")
        assignments = engine.prepare_wave(self.run, "FEAT-001", "WAVE-001")
        self.receipts = []
        for assignment in assignments:
            self.fixture.result_start(assignment)
        for assignment in assignments:
            self.fixture.result_write(assignment)
            self.receipts.append(self.fixture.result_ingest(assignment, "blocked"))
        self.queue()
        return assignments

    def shared(self, assignments):
        import workflow_projects as projects
        run = read(self.run / "run.json")
        write(self.run / "run.json", dict(run, shared_admission=True))
        projects.reserve(self.run, run, self.run.parents[2], run["coordinator_session_sha256"])
        self.assertTrue(projects.admit(self.run))
        projects.update(self.run, expected="requested", state="admitted")
        projects.update(self.run, expected="admitted", state="allocated")
        identities = ["FEAT-001/WAVE-001/" + a["task_id"] for a in assignments]
        projects.reserve_resources(self.run, "worktrees", identities + ["FEAT-001/candidate/integration"])
        self.assertEqual(projects.reserve_resources(self.run, "workers", identities, ceiling=4), identities)
        return self.run.parents[2] / "workflow-capacity/reservations.json"

    def test_stopped_blocked_candidate_defers_without_admitting_or_rewriting_workers(self):
        assignments = self.stopped()
        paths = [engine.wave_path(self.run, "FEAT-001", "WAVE-001")]
        paths += [engine.task_path(self.run, "FEAT-001", "WAVE-001", a["task_id"])
                  for a in assignments]
        paths += [engine.assignment_path(self.run, "FEAT-001", "WAVE-001", a["task_id"])
                  for a in assignments]
        paths += [path for receipt, termination, _ in self.receipts for path in (receipt, termination)]
        paths += [self.run / "repairs/FEAT-001/repair-control.json"]
        before = {str(path): path.read_bytes() for path in paths}
        saved = self.defer()
        self.assertEqual(saved, self.defer())
        self.assertEqual(saved, continuation.verify_deferred(self.run, "FEAT-001"))
        self.assertEqual(before, {str(path): path.read_bytes() for path in paths})
        self.assertTrue(all(Path(a["worktree"]).is_dir() for a in assignments))
        self.assertFalse(list((self.run / "execution/FEAT-001/admissions").glob("*.json")))
        self.assertTrue(read(paths[0])["active_task_ids"])
        self.assertFalse((self.run / "delivery/FEAT-001/completion.json").exists())

    def test_missing_foreign_or_successful_receipts_never_release_slots(self):
        self.stopped()
        receipt, termination, _ = self.receipts[0]
        original, observed = read(receipt), read(termination)
        for change in ("missing", "foreign", "success", "attempt"):
            with self.subTest(change=change):
                value, observation = dict(original), dict(observed)
                if change == "missing":
                    receipt.unlink()
                else:
                    if change == "foreign":
                        observation["observer_session_hash"] = "0" * 64
                        value["coordinator_session_hash"] = "0" * 64
                        write(termination, observation)
                        value["termination_sha256"] = digest(observation)
                    elif change == "success":
                        value["worker_result"] = {**value["worker_result"], "status": "implemented"}
                    else:
                        value["attempt"] += 1
                    value["receipt_sha256"] = digest({k: v for k, v in value.items() if k != "receipt_sha256"})
                    write(receipt, value)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.defer()
                self.assertFalse((self.run / "unresolved-queue/executions/FEAT-001.json").exists())
                write(receipt, original)
                write(termination, observed)

    def test_live_peer_validator_and_runtime_guards_remain_required(self):
        self.stopped()
        operation = self.run / "execution/FEAT-001/validation/operations/live.json"
        write(operation, {"status": "running", "target": {}})
        with self.assertRaisesRegex(WorkflowError, "not quiescent"):
            self.defer()
        operation.unlink()
        import workflow_resources
        with mock.patch.object(workflow_resources, "require_released",
                               side_effect=WorkflowError("RESOURCE_BUSY", "synthetic active runtime")):
            with self.assertRaisesRegex(WorkflowError, "runtime"):
                self.defer()
        peer = self.run / "execution/FEAT-002/waves/WAVE-001.json"
        write(peer, {"active_task_ids": ["TASK-001"]})
        with self.assertRaisesRegex(WorkflowError, "peer writer"):
            self.defer()
        self.assertFalse((self.run / "unresolved-queue/executions/FEAT-001.json").exists())

    def test_shared_slots_release_but_physical_worktrees_and_history_remain(self):
        import workflow_task_claims as claims
        from workflow_objectives import _writers_quiescent
        assignments = self.stopped()
        registry = self.shared(assignments)
        before = read(registry)["runs"][str(self.run)]
        self.defer()
        current = read(registry)["runs"][str(self.run)]
        self.assertEqual(current["workers"], [])
        self.assertEqual(current["active_waves"], [])
        self.assertTrue(set(before["worktrees"]) <= set(current["worktrees"]))
        self.assertTrue(all(Path(a["worktree"]).exists() for a in assignments))
        self.assertEqual(claims.inventory(self.run)[:3], ({}, set(), set()))
        _writers_quiescent(self.run)
        self.assertEqual(self.defer(), continuation.verify_deferred(self.run, "FEAT-001"))
        from workflow_capacity import _occupied_worktrees, policy
        occupied = _occupied_worktrees(self.run, self.project, policy(self.run))
        self.assertTrue({("FEAT-001", "WAVE-001", a["task_id"]) for a in assignments} <= occupied)

    def test_interrupted_publication_and_release_require_exact_owner_replay(self):
        import workflow_projects as projects
        import workflow_task_claims as claims
        assignments = self.stopped()
        registry = self.shared(assignments)
        with mock.patch.object(engine, "_save_coordinator", side_effect=OSError("publish interrupted")):
            with self.assertRaisesRegex(OSError, "publish interrupted"):
                self.defer()
        self.assertTrue(read(registry)["runs"][str(self.run)]["workers"])
        with self.assertRaises(WorkflowError):
            claims.inventory(self.run)
        release = projects.release_resources

        def interrupted(run, kind, identities):
            release(run, kind, identities)
            if kind == "workers":
                raise OSError("release interrupted")

        with mock.patch.object(projects, "release_resources", side_effect=interrupted):
            with self.assertRaisesRegex(OSError, "release interrupted"):
                self.defer()
        self.assertFalse(read(registry)["runs"][str(self.run)]["workers"])
        with self.assertRaisesRegex(WorkflowError, "capacity reconciliation"):
            continuation.verify_deferred(self.run, "FEAT-001")
        self.defer()
        self.assertEqual(claims.inventory(self.run)[:3], ({}, set(), set()))

    def test_frozen_candidate_state_receipt_and_wave_tampering_fail_closed(self):
        assignments = self.stopped()
        self.defer()
        from workflow_deferred_writers import require_no_live_writers
        paths = [self.receipts[0][0], engine.task_path(self.run, "FEAT-001", "WAVE-001", assignments[0]["task_id"]),
                 engine.wave_path(self.run, "FEAT-001", "WAVE-001")]
        for path in paths:
            with self.subTest(path=path.name):
                original = read(path)
                write(path, {**original, "undeclared_change": True})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    require_no_live_writers(self.run)
                write(path, original)
        worker = Path(assignments[0]["worktree"])
        target = worker / assignments[0]["write_claims"][0]["path"]
        target.write_text("changed after deferral\n")
        with self.assertRaisesRegex(WorkflowError, "candidate changed"):
            require_no_live_writers(self.run)

    def test_a_deferred_flag_without_a_receipt_never_hides_active_workers(self):
        self.stopped()
        coordinator = engine.coordinator_path(self.run, "FEAT-001")
        write(coordinator, {**read(coordinator), "status": "deferred"})
        from workflow_deferred_writers import require_no_live_writers
        with self.assertRaisesRegex(WorkflowError, "outstanding workers"):
            require_no_live_writers(self.run)


class IndependentContinuationTests(unittest.TestCase):
    def test_deferral_allows_real_peer_validation_and_reports_zero_deferred_workers(self):
        from test_workflow_dispatch_status import DispatchStatusTests
        from test_workflow_task_claims import TaskClaimTests
        from test_workflow_execution import finish_task
        from test_workflow_fixture import complete_wave, prepare_execution, seed_readiness
        from test_workflow_continuation import rc, repairs
        from workflow_objectives import session_hash
        import workflow_dispatch_status as dispatch
        import workflow_validation as validation

        case = DispatchStatusTests()
        self.addCleanup(case.doCleanups)
        f = case.fixture(2)
        assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        for assignment in assignments:
            f.result_start(assignment)
        for assignment in assignments:
            f.result_write(assignment)
            f.result_ingest(assignment, "blocked")
        with mock.patch.object(rc, "_failure_transition_lock",
                               side_effect=lambda run, execution, **_: rc._transition_lock(run, execution)):
            event = rc.record_failure_event(f.run_dir, repairs.failure_payload())["event"]
            diagnosis = rc.record_diagnosis(f.run_dir, repairs.unresolved_diagnosis(event))["diagnosis"]
            rc.classify_failure(f.run_dir, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])
        continuation.defer_execution(f.run_dir, f.session, "FEAT-001")
        value = dispatch.dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(value["status"], "observed", value)
        self.assertEqual(value["workflow_running_count"], 0)
        self.assertEqual(value["capacity"]["run_reserved"], 0)
        helper = TaskClaimTests()
        self.addCleanup(helper.doCleanups)
        plan = helper.next_plan(f, "independent.txt")
        seed_readiness(f.run_dir, "FEAT-002", plan, session=f.session)
        prepare_execution(f.run_dir, f.project, "FEAT-002", plan, 8, session=f.session)
        engine.seal_tdd_base(f.run_dir, "FEAT-002", "test: independent peer base")
        assignment, = engine.prepare_wave(f.run_dir, "FEAT-002", "WAVE-001")
        args = (f.run_dir, "FEAT-002", "WAVE-001", "TASK-001", assignment["assignment_digest"])
        native = "synthetic-independent-peer"
        # A single observed native slot is sufficient: the two stopped historical
        # allocations are retained evidence, not live worker occupancy.
        case.refresh_native(f, 1)
        # Dispatch still fails closed when the historical proof or its completed
        # shared-capacity release no longer verifies. No launch may be reserved.
        receipt_path = f.run_dir / "unresolved-queue/executions/FEAT-001.json"
        registry_path = f.home / "workflow-capacity/reservations.json"
        task_path = engine.task_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001")
        unarmed = task_path.read_bytes()
        receipt, registry = read(receipt_path), read(registry_path)
        for change in ("missing_receipt", "changed_receipt", "incomplete_release"):
            with self.subTest(change=change):
                if change == "missing_receipt":
                    receipt_path.unlink()
                elif change == "changed_receipt":
                    write(receipt_path, {**receipt, "undeclared_change": True})
                else:
                    changed = read(registry_path)
                    changed["runs"][str(f.run_dir)]["workers"].append("FEAT-001/WAVE-001/TASK-001")
                    write(registry_path, changed)
                with self.assertRaises((WorkflowError, engine.ExecutionError, OSError)):
                    engine.arm_task(*args, next_session_sha256=session_hash(native))
                self.assertEqual(task_path.read_bytes(), unarmed)
                write(receipt_path, receipt)
                write(registry_path, registry)
        case.refresh_native(f, 1)
        engine.arm_task(*args, next_session_sha256=session_hash(native))
        engine.start_task(*args, native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text("TASK-001\n")
        finish_task(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001", "synthetic check", "scoped review",
                    "test: independent task", summary="independent result", coordinator_identity=f.session)
        engine.integrate_wave(f.run_dir, "FEAT-002", "WAVE-001")
        complete_wave(f.run_dir, "FEAT-002", "WAVE-001", "combined fixture", session=f.session)
        result = validation.produce(f.run_dir, "FEAT-002", None, None, session=f.session)
        self.assertEqual(result["outcome"], "passed")
        self.assertEqual(continuation.verify_deferred(f.run_dir, "FEAT-001")["execution_id"], "FEAT-001")

    def test_dispatched_unstarted_peer_still_consumes_the_native_slot(self):
        from test_workflow_dispatch_status import DispatchStatusTests
        from workflow_objectives import session_hash
        case = DispatchStatusTests()
        self.addCleanup(case.doCleanups)
        f = case.fixture(2)
        first, second = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        case.refresh_native(f, 1)
        engine.arm_task(f.run_dir, "FEAT-001", "WAVE-001", first["task_id"],
                        first["assignment_digest"], next_session_sha256=session_hash("synthetic-first"))
        first_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", first["task_id"])
        second_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", second["task_id"])
        before = {path: path.read_bytes() for path in (first_path, second_path)}
        self.assertEqual(read(first_path)["status"], "assigned")
        self.assertIsNotNone(read(first_path)["dispatched_at"])
        with self.assertRaises(engine.ExecutionError) as caught:
            engine.arm_task(f.run_dir, "FEAT-001", "WAVE-001", second["task_id"],
                            second["assignment_digest"], next_session_sha256=session_hash("synthetic-second"))
        self.assertEqual(caught.exception.code, "CAPACITY_WAIT")
        self.assertEqual(before, {path: path.read_bytes() for path in before})


if __name__ == "__main__":
    unittest.main()
