"""Refill observation reuse; real authority fixtures and explicit effect probes."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_readiness as readiness
import workflow_state as state
import workflow_worker_results as worker_results


class RefillBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.run = Path("/private/refill-observation-fixture/run")
        self.coordinator = {"capacity": 4}
        self.wave = {"status": "running", "ready_task_ids": ["TASK-001"],
                     "active_task_ids": []}
        self.events = []
        self.locked = False

        @contextmanager
        def locked(*_args):
            self.assertFalse(self.locked)
            self.locked = True
            self.events.append("lock")
            try:
                yield
            finally:
                self.locked = False
                self.events.append("unlock")

        self.patch(engine, "_execution_transition_lock", side_effect=locked)
        self.patch(engine, "_load_coordinator", return_value=self.coordinator)
        self.patch(engine, "read_json", side_effect=lambda _path: deepcopy(self.wave))
        self.basis = self.patch(engine, "_verify_execution_objective_impact",
                                side_effect=lambda *_args: self.record("basis"))
        self.steering = self.patch(engine, "_require_steering",
                                   side_effect=lambda *_args: self.record("steering"))
        self.prerequisite = self.patch(engine, "_prerequisite_work", side_effect=self.admit)
        self.deferral = self.patch(engine, "_defer_fresh_allocation",
                                   side_effect=lambda *_a, **_kw: self.record("resource-observation", False))
        self.dispatch = self.patch(worker_results, "require_dispatchable",
                                   side_effect=lambda *_args: self.record("dispatch"))
        self.patch(engine, "effective_capacity", side_effect=lambda *_args: self.record("capacity", 4))
        self.write = self.patch(engine, "write_json_atomic",
                                side_effect=lambda *_args: self.record("write"))
        self.prepare = self.patch(engine, "_prepare_wave", side_effect=self.fresh_prepare)

    def patch(self, owner, name, **kwargs):
        return self.enterContext(mock.patch.object(owner, name, **kwargs))

    def record(self, event, result=None):
        self.assertTrue(self.locked)
        self.events.append(event)
        return result

    def admit(self, *_args, **_kwargs):
        self.record("authorize")
        self.basis()
        self.steering()
        return {"scope": "synthetic-admission"}

    def fresh_prepare(self, *_args):
        self.record("prepare")
        self.admit()
        return [{"task_id": "TASK-001"}]

    def refill(self):
        return engine.refill_wave.__wrapped__(self.run, "FEAT-001", "WAVE-001")

    def test_one_protected_segment_has_no_duplicate_checks_and_ends_at_write(self):
        self.assertEqual(self.refill(), [{"task_id": "TASK-001"}])
        self.assertEqual(self.events, ["lock", "authorize", "basis", "steering",
            "resource-observation", "dispatch", "capacity", "write", "prepare",
            "authorize", "basis", "steering", "unlock"])
        self.prepare.assert_called_once_with(self.run, "FEAT-001", "WAVE-001", self.coordinator)
        self.assertEqual((self.basis.call_count, self.steering.call_count), (2, 2))

    def test_ordinary_path_preserves_resource_then_basis_then_dispatch_then_steering_order(self):
        self.prerequisite.side_effect = lambda *_a, **_kw: self.record("authorize")
        self.prepare.side_effect = lambda *_a: self.record("prepare", [])
        self.refill()
        self.assertEqual(self.events, ["lock", "authorize", "resource-observation", "basis",
            "dispatch", "capacity", "steering", "write", "prepare", "unlock"])

    def test_resource_denial_preserves_fast_path_and_never_writes(self):
        self.prerequisite.side_effect = lambda *_a, **_kw: self.record("authorize")
        self.deferral.side_effect = lambda *_a, **_kw: self.record("resource-observation", True)
        self.assertIsInstance(self.refill(), engine._ResourceDeferral)
        self.assertEqual(self.events, ["lock", "authorize", "resource-observation", "unlock"])
        self.write.assert_not_called()
        self.prepare.assert_not_called()

    def test_dispatch_denial_remains_before_effects(self):
        self.dispatch.side_effect = state.WorkflowError("WORKER_BLOCKED", "synthetic owner denial")
        with self.assertRaises(engine.ExecutionError) as caught:
            self.refill()
        self.assertEqual(caught.exception.code, "WORKER_BLOCKED")
        self.write.assert_not_called()
        self.prepare.assert_not_called()

    def test_another_call_cannot_reuse_previous_admission(self):
        self.refill()
        self.prerequisite.side_effect = engine.ExecutionError("REPAIR_NOT_AUTHORIZED", "authority changed")
        with self.assertRaises(engine.ExecutionError) as caught:
            self.refill()
        self.assertEqual(caught.exception.code, "REPAIR_NOT_AUTHORIZED")
        self.assertEqual(self.write.call_count, 1)
        self.assertEqual(self.events[-2:], ["lock", "unlock"])


class RefillAuthorityTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_prerequisite_lifecycle import PrerequisiteLifecycleTests
        from test_workflow_execution import capacity_fixture
        fixture = PrerequisiteLifecycleTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.begin()
        fixture.phase("sdlc-auto-steering")
        fixture.refresh()
        state.write(fixture.run / "host-capacity.json", capacity_fixture(fixture.run, 1))
        fixture.phase("sdlc-implement-plan")
        first, = engine.prepare_wave(fixture.run, "FEAT-001", "WAVE-001")
        fixture.phase("sdlc-auto-steering")
        fixture.refresh()
        state.write(fixture.run / "host-capacity.json", capacity_fixture(fixture.run, 2))
        fixture.phase("sdlc-implement-plan")
        fixture.start(first)
        return fixture

    def test_full_refill_verifies_again_after_write_and_keeps_explicit_plan_equivalent(self):
        f = self.fixture()
        with engine._execution_transition_lock(f.run, "FEAT-001"):
            self.assertEqual(readiness.require(f.run, "FEAT-001", f.f.plan),
                             readiness.require(f.run, "FEAT-001"))
        events = []
        original_write, original_basis = engine.write_json_atomic, impact._execution_basis

        def record_write(path, value):
            events.append(("write", path))
            return original_write(path, value)

        def record_basis(*args, **kwargs):
            events.append(("basis", None))
            return original_basis(*args, **kwargs)

        with mock.patch.object(impact, "_execution_basis", side_effect=record_basis) as basis, \
                mock.patch.object(readiness, "require", wraps=readiness.require) as steering, \
                mock.patch.object(engine, "write_json_atomic", side_effect=record_write):
            assignments = engine.refill_wave(f.run, "FEAT-001", "WAVE-001")
        self.assertEqual([item["task_id"] for item in assignments], ["TASK-002"])
        self.assertEqual((basis.call_count, steering.call_count), (5, 4))
        first_write = next(index for index, item in enumerate(events) if item[0] == "write")
        self.assertEqual([item[0] for item in events[:first_write]], ["basis"])
        self.assertEqual(sum(item[0] == "basis" for item in events[first_write:]), 4)

    def test_next_operation_rejects_stale_plan_specs_helpers_readiness_and_repair(self):
        f = self.fixture()
        # A completed no-work call cannot carry observations into the next lock.
        with mock.patch.object(engine, "effective_capacity", return_value=1):
            self.assertEqual(engine.refill_wave(f.run, "FEAT-001", "WAVE-001"), [])
        integration = Path(f.coordinator["integration_worktree"])
        paths = [f.f.plan, integration / "docs/design.md",
                 f.run / "steering/readiness/FEAT-001/current.json", f.control_path]
        wave_path = engine.wave_path(f.run, "FEAT-001", "WAVE-001")
        original_wave = wave_path.read_bytes()
        for path in paths:
            with self.subTest(input=path.name):
                original = path.read_bytes()
                try:
                    if path.suffix == ".json":
                        value = state.read(path)
                        if path == f.control_path:
                            value["feature_dispatches"] += 1
                        else:
                            value["inputs_sha256"] = "0" * 64
                        state.write(path, value)
                    else:
                        path.write_bytes(original + b"\nChanged authority input\n")
                    with self.assertRaises(engine.ExecutionError):
                        engine.refill_wave(f.run, "FEAT-001", "WAVE-001")
                    self.assertEqual(wave_path.read_bytes(), original_wave)
                finally:
                    path.write_bytes(original)
        original_identities = impact._identity_files

        def changed_helper(*args, **kwargs):
            value = original_identities(*args, **kwargs)
            value[str(Path(engine.__file__).resolve())] = hashlib.sha256(b"changed helper").hexdigest()
            return value

        with mock.patch.object(impact, "_identity_files", side_effect=changed_helper), \
                self.assertRaises(engine.ExecutionError):
            engine.refill_wave(f.run, "FEAT-001", "WAVE-001")
        self.assertEqual(wave_path.read_bytes(), original_wave)

    def test_post_write_drift_fails_fresh_preparation_before_assignment(self):
        f = self.fixture()
        path = engine.wave_path(f.run, "FEAT-001", "WAVE-001")
        original_plan = f.f.plan.read_bytes()
        original_write = engine.write_json_atomic
        changed = False

        def write_then_drift(target, value):
            nonlocal changed
            original_write(target, value)
            if target == path and not changed:
                changed = True
                f.f.plan.write_bytes(original_plan + b"\nIntervening changed plan\n")

        try:
            with mock.patch.object(engine, "write_json_atomic", side_effect=write_then_drift), \
                    self.assertRaises(engine.ExecutionError):
                engine.refill_wave(f.run, "FEAT-001", "WAVE-001")
            self.assertTrue(changed)
            self.assertFalse(engine.assignment_path(f.run, "FEAT-001", "WAVE-001", "TASK-002").exists())
        finally:
            f.f.plan.write_bytes(original_plan)


if __name__ == "__main__":
    unittest.main()
