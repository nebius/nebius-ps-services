"""Epoch publication, interrupted activation and conservative cohort fencing."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_factory as factory
import workflow_capacity as capacity
from workflow_state import WorkflowError, digest, read, write


class FactoryEpochTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        write(self.run / "run.json", {"owner": "agentic-sdlc"})
        self.original = {"current_execution": "SLICE-001", "checkpoint_id": "checkpoint-0001", "status": "running"}
        write(self.run / "current-state.json", self.original)
        self.policy = capacity.policy(self.run, initialize=True)
        self.observed = {"objective_sha256": "a" * 64, "inputs": None,
                         "pair": {"requirements": "b" * 64, "design": "c" * 64}}
        for patch in (mock.patch("workflow_objectives.authorize_coordinator", return_value=({"fence": None}, {})),
                      mock.patch.object(factory, "inputs", side_effect=lambda _: self.observed),
                      mock.patch.object(factory, "_quiescent")):
            patch.start()
            self.addCleanup(patch.stop)
        self.activate = lambda: factory.activate(self.run, expected_policy=capacity.digest(self.policy), session="test-owner")

    def queue(self):
        proposal = {"intent": "correct an API boundary"}
        write(self.run / "context/proposal.json", proposal)
        return factory.queue_change(self.run, {"reference": "context/proposal.json", "sha256": digest(proposal),
                                             "reason": "preserve all affected obligations"},
                                    expected_epoch=digest(factory.epoch(self.run)), session="test-owner")

    def test_activation_keeps_old_checkpoint_and_requires_explicit_policy(self):
        with self.assertRaises(WorkflowError):
            factory.activate(self.run, expected_policy="d" * 64, session="test-owner")
        self.assertFalse((self.run / "factory").exists())
        result = self.activate()
        self.assertEqual(result["before"], self.original)
        self.assertIsNone(read(self.run / "current-state.json")["current_execution"])
        self.assertEqual(result, self.activate())
        self.assertTrue(factory.active(self.run))

    def test_activation_crash_replays_exact_original_global_state(self):
        writer = factory.write
        def fail(path, value, **kwargs):
            if path == self.run / "current-state.json":
                raise RuntimeError("crash before state projection")
            return writer(path, value, **kwargs)
        with mock.patch.object(factory, "write", side_effect=fail), self.assertRaises(RuntimeError):
            self.activate()
        with self.assertRaises(WorkflowError):
            factory.active(self.run)
        result = self.activate()
        self.assertEqual(result["before"], self.original)

    def test_queue_blocks_new_admission_while_current_worker_binding_drains(self):
        self.activate()
        old = factory.bind(self.run, "SLICE-002")
        self.queue()
        self.assertEqual(factory.binding(self.run, "SLICE-002"), old)
        with self.assertRaises(WorkflowError):
            factory.bind(self.run, "SLICE-003")
        with mock.patch.object(factory, "_quiescent", side_effect=WorkflowError("WRITERS_ACTIVE", "writer")):
            with self.assertRaises(WorkflowError):
                factory.publication_ready(self.run)
        self.assertEqual(factory.publication_ready(self.run)["scope"], "entire-epoch")

    def test_advance_preserves_old_epoch_and_rejects_stale_candidate(self):
        self.activate()
        old = factory.bind(self.run, "SLICE-002")
        self.queue()
        with self.assertRaises(WorkflowError):
            factory.advance(self.run, expected_epoch=old["epoch_sha256"], session="test-owner")
        self.observed = {**self.observed, "pair": {**self.observed["pair"], "design": "d" * 64}}
        new = factory.advance(self.run, expected_epoch=old["epoch_sha256"], session="test-owner")
        self.assertEqual(new["parent"], old["epoch_sha256"])
        self.assertEqual(factory.binding(self.run, "SLICE-002", current=False), old)
        with self.assertRaises(WorkflowError):
            factory.binding(self.run, "SLICE-002")
        self.assertEqual(factory.bind(self.run, "SLICE-003")["epoch_sha256"], digest(new))
        self.assertEqual(factory.advance(self.run, expected_epoch=old["epoch_sha256"], session="test-owner"), new)

    def test_completion_before_pointer_crash_is_replayable(self):
        self.activate()
        before = digest(factory.epoch(self.run))
        self.queue()
        self.observed = {**self.observed, "objective_sha256": "d" * 64}
        writer = factory.write
        def fail(path, value, **kwargs):
            if path == self.run / "factory/epoch.json":
                raise RuntimeError("crash before epoch pointer")
            return writer(path, value, **kwargs)
        with mock.patch.object(factory, "write", side_effect=fail), self.assertRaises(RuntimeError):
            factory.advance(self.run, expected_epoch=before, session="test-owner")
        with self.assertRaises(WorkflowError):
            factory.admission(self.run)
        value = factory.advance(self.run, expected_epoch=before, session="test-owner")
        self.assertEqual(value, factory.admission(self.run))

    def test_unqueued_drift_and_missing_queue_are_denied(self):
        self.activate()
        old = dict(self.observed)
        self.observed = {**self.observed, "objective_sha256": "d" * 64}
        with self.assertRaises(WorkflowError):
            factory.admission(self.run)
        self.observed = old
        self.queue()
        (self.run / "factory/pending.json").unlink()
        with self.assertRaises(WorkflowError):
            factory.admission(self.run)

    def test_queue_publication_cut_replays_only_exact_request(self):
        self.activate()
        writer = factory.write
        def fail(path, value, **kwargs):
            if path == self.run / "factory/pending.json":
                raise RuntimeError("queue cut")
            return writer(path, value, **kwargs)
        with mock.patch.object(factory, "write", side_effect=fail), self.assertRaises(RuntimeError):
            self.queue()
        # The exact request may finish its interrupted publication; another
        # request must not hide or overwrite the selected unpublished intent.
        self.queue()
        with self.assertRaises(WorkflowError):
            factory.bind(self.run, "SLICE-003")

    def test_selected_request_before_object_cut_denies_another_proposal(self):
        self.activate()
        writer = factory.write
        def fail(path, value, **kwargs):
            if path.parent == self.run / "factory/changes":
                raise RuntimeError("immutable queue object cut")
            return writer(path, value, **kwargs)
        with mock.patch.object(factory, "write", side_effect=fail), self.assertRaises(RuntimeError):
            self.queue()
        self.assertTrue((self.run / "factory/pending.json").exists())
        other = {"intent": "another change"}
        write(self.run / "context/other.json", other)
        with self.assertRaises(WorkflowError):
            factory.queue_change(self.run, {"reference": "context/other.json", "sha256": digest(other), "reason": "other"},
                                 expected_epoch=digest(factory.epoch(self.run)), session="test-owner")
        self.queue()
        self.assertIsNotNone(factory.pending(self.run))


class FactoryQuiescenceTests(unittest.TestCase):
    def test_reserved_composition_without_operation_is_not_quiescent(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve() / "run-test"
            write(run / "factory/compositions" / ("a" * 64) / "intent.json", {"reserved": True})
            with mock.patch("workflow_objectives._writers_quiescent"), mock.patch("workflow_resources.require_released"):
                with self.assertRaises(WorkflowError):
                    factory._quiescent(run)


if __name__ == "__main__":
    unittest.main()
