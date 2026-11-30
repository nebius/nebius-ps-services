"""Only incorporated execution debt is eligible for a composed delivery proof."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_task_acceptance as acceptance
import workflow_validation as validation
from workflow_state import WorkflowError, write


class FactoryAcceptanceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        write(self.run / "run.json", {"owner": "agentic-sdlc"})
        write(self.run / "execution/SLICE-001/coordinator.json", {"fixture": True})
        self.debt = {"SLICE-001:a": {"purpose": "implementation"}, "SLICE-002:b": {"purpose": "implementation"}}
        for patch in (mock.patch.object(acceptance, "obligations", return_value=self.debt),
                      mock.patch.object(acceptance, "_git", return_value="a" * 40),
                      mock.patch.object(acceptance, "require_resolved")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_peer_trial_does_not_block_selected_snapshot_or_erase_its_debt(self):
        write(acceptance._root(self.run) / "operations/peer.json", {
            "status": "running", "target": {"execution_id": "SLICE-002"}})
        scope = ["SLICE-001"]
        value = acceptance.final_snapshot(self.run, self.run, "HEAD", executions=scope)
        self.assertEqual(value["criteria"], ["SLICE-001:a"])
        acceptance.verify_final_snapshot(self.run, self.run, "HEAD", value, current=True, executions=scope)
        with self.assertRaises(WorkflowError):
            acceptance.verify_final_snapshot(self.run, self.run, "HEAD", value, current=True, executions=["SLICE-001", "SLICE-002"])
        with self.assertRaises(WorkflowError):
            acceptance.final_snapshot(self.run, self.run, "HEAD", executions=["SLICE-001", "SLICE-002"])
        self.debt["SLICE-001:new"] = {"purpose": "implementation"}
        with self.assertRaises(WorkflowError):
            acceptance.verify_final_snapshot(self.run, self.run, "HEAD", value, current=True, executions=scope)

    def test_peer_delivery_evaluator_is_scoped_but_global_quiescence_remains_strict(self):
        write(self.run / "delivery-admission/operations/peer.json", {
            "status": "running", "target": {"execution_id": "SLICE-002"}})
        validation.require_quiescent(self.run, "SLICE-001")
        with self.assertRaises(WorkflowError):
            validation.require_quiescent(self.run, "SLICE-002")
        with self.assertRaises(WorkflowError):
            validation.require_quiescent(self.run)


if __name__ == "__main__":
    unittest.main()
