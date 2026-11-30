"""Candidate admission: real owner records, plus one real-Git input-read fixture."""

from copy import deepcopy
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_factory as factory
from workflow_state import digest, read, write
import test_workflow_factory_candidates as candidate_fixture
import test_workflow_factory_epochs as epoch_fixture


class FactoryAdmissionTests(unittest.TestCase):
    queue = epoch_fixture.FactoryEpochTests.queue

    def setUp(self):
        # Only inputs, coordinator identity and quiescence are synthetic here;
        # activation, selected epochs, binding history and queue records are real.
        epoch_fixture.FactoryEpochTests.setUp(self)
        self.activate()
        self.bound = factory.bind(self.run, "SLICE-001")
        self.coordinator = {"execution_id": "SLICE-001", "factory_epoch": self.bound}
        factory.inputs.reset_mock()

    def admit(self):
        return engine._factory_admission(self.run, self.coordinator)

    def assert_denied(self, code="FACTORY_EPOCH_INVALID"):
        with self.assertRaises(engine.ExecutionError) as caught:
            self.admit()
        self.assertEqual(caught.exception.code, code)

    def test_current_call_path_reads_inputs_once_without_writes(self):
        before = {path: path.read_bytes() for path in self.run.rglob("*.json")}
        with mock.patch.object(factory, "write", side_effect=AssertionError("admission wrote")), \
                mock.patch.object(factory, "immutable", side_effect=AssertionError("admission published")):
            self.assertIsNone(self.admit())
        factory.inputs.assert_called_once_with(self.run)
        self.assertEqual(before, {path: path.read_bytes() for path in before})

    def test_final_input_read_follows_binding_and_observes_intervening_drift(self):
        original = factory.read
        target = self.run / "factory/binding-history" / (digest(self.bound) + ".json")
        entered = []

        def changed(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if path == target and not entered:
                entered.append(True)
                self.observed = {**self.observed, "pair": {**self.observed["pair"], "design": "d" * 64}}
            return value

        with mock.patch.object(factory, "read", side_effect=changed):
            self.assert_denied()
        self.assertTrue(entered)
        self.assertEqual(factory.inputs.call_count, 2)  # Failure rechecks input-fence precedence.

    def test_separate_calls_revalidate_objective_and_spec_inputs(self):
        original = deepcopy(self.observed)
        self.admit()
        for field, changed in (("objective_sha256", "d" * 64),
                               ("inputs", {"changed": True}),
                               ("pair", {"requirements": "e" * 64, "design": "f" * 64})):
            with self.subTest(field=field):
                self.observed = {**original, field: changed}
                self.assert_denied()
                self.observed = deepcopy(original)
                self.assertIsNone(self.admit())
        self.assertEqual(factory.inputs.call_count, 10)  # Four successes and three fresh failure rechecks.

    def test_pending_change_blocks_admission_but_preserves_binding_drain(self):
        self.queue()
        factory.inputs.reset_mock()
        self.assert_denied()
        factory.inputs.assert_not_called()
        self.assertEqual(factory.binding(self.run, "SLICE-001"), self.bound)

    def test_activation_epoch_and_binding_corruption_remain_denied(self):
        paths = [self.run / "factory/activation.json", self.run / "factory/epoch.json",
                 self.run / "factory/epochs" / (self.bound["epoch_sha256"] + ".json"),
                 self.run / "factory/bindings/SLICE-001.json",
                 self.run / "factory/binding-history" / (digest(self.bound) + ".json")]
        for path in paths:
            with self.subTest(path=path.parent.name):
                raw = path.read_bytes()
                value = read(path)
                value["unexpected"] = True
                write(path, value)
                try:
                    self.assert_denied()
                finally:
                    path.write_bytes(raw)
                self.assertIsNone(self.admit())

    def test_new_epoch_and_coordinator_replan_require_fresh_admission(self):
        self.coordinator["factory_replan_from"] = "changed"
        self.assert_denied("REPLAN_REQUIRED")
        del self.coordinator["factory_replan_from"]
        self.coordinator["factory_epoch"] = {**self.bound, "generation": 2}
        self.assert_denied("REPLAN_REQUIRED")
        self.coordinator["factory_epoch"] = self.bound
        self.queue()
        self.observed = {**self.observed, "objective_sha256": "d" * 64}
        factory.advance(self.run, expected_epoch=self.bound["epoch_sha256"], session="test-owner")
        self.assert_denied()
        self.assertEqual(factory.binding(self.run, "SLICE-001", current=False), self.bound)

    def test_missing_binding_preserves_existing_failure_and_does_not_publish(self):
        path = self.run / "factory/bindings/SLICE-001.json"
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.admit()
        self.assertFalse(path.exists())

    def test_input_fence_precedes_missing_corrupt_or_malformed_binding(self):
        path = self.run / "factory/bindings/SLICE-001.json"
        raw = path.read_bytes()
        mode = path.stat().st_mode & 0o777
        self.observed = {**self.observed, "objective_sha256": "d" * 64}
        for malformed in (None, b'{"unexpected": true}', b'{'):
            with self.subTest(binding=malformed):
                if malformed is None:
                    path.unlink()
                else:
                    path.write_bytes(malformed)
                try:
                    self.assert_denied()
                finally:
                    path.write_bytes(raw)
                    path.chmod(mode)

    def test_unexpected_binding_errors_and_cancellation_are_not_intercepted(self):
        for error in (RuntimeError("unexpected fixture error"), KeyboardInterrupt()):
            factory.inputs.reset_mock()
            with mock.patch.object(factory, "binding", side_effect=error), \
                    self.assertRaises(type(error)) as caught:
                self.admit()
            self.assertIs(caught.exception, error)
            factory.inputs.assert_not_called()

    def test_nonfactory_call_does_not_acquire_factory_authority(self):
        self.assertIsNone(engine._factory_admission(self.run, {"execution_id": "SLICE-001"}))
        factory.inputs.assert_not_called()


class RealFactoryAdmissionTests(unittest.TestCase):
    fixture = candidate_fixture.CandidateAdmissionTests.fixture

    def test_real_canonical_input_reads_are_fresh_and_read_only(self):
        fixture = self.fixture()
        coordinator = read(engine.coordinator_path(fixture.run_dir, "FEAT-001"))
        before = {path: path.read_bytes() for path in fixture.run_dir.rglob("*.json")
                  if not path.is_relative_to(fixture.run_dir / "worktrees")}
        with mock.patch.object(factory, "inputs", wraps=factory.inputs) as observed:
            for _ in range(2):
                with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"):
                    self.assertIsNone(engine._factory_admission(fixture.run_dir, coordinator))
                self.assertEqual(observed.call_count, _ + 1)
        self.assertEqual(before, {path: path.read_bytes() for path in before})
        selected = fixture.project / "docs/design.md"
        raw = selected.read_bytes()
        selected.write_bytes(raw + b"\nChanged synthetic design.\n")
        try:
            with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"), \
                    self.assertRaises(engine.ExecutionError) as caught:
                engine._factory_admission(fixture.run_dir, coordinator)
            self.assertEqual(caught.exception.code, "FACTORY_EPOCH_INVALID")
        finally:
            selected.write_bytes(raw)
