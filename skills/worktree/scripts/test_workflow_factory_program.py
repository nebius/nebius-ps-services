"""Declared dependency readiness and immutable started rows, not order barriers."""
from pathlib import Path
import copy
import tempfile
import unittest
from unittest import mock

import workflow_program as program
from workflow_state import WorkflowError, digest, write


class FactoryProgramTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        self.definition = {"phases": [{"id": "P1", "depends_on": []}], "slices": [
            {"id": "SLICE-001", "phase": "P1", "depends_on": [], "criteria": ["AC1"]},
            {"id": "SLICE-002", "phase": "P1", "depends_on": [], "criteria": ["AC2"]},
            {"id": "SLICE-003", "phase": "P1", "depends_on": ["SLICE-001"], "criteria": ["AC3"]},
        ]}
        self.inputs = {"definition": self.definition, "inputs": {"program_sha256": digest(self.definition)}}
        patch = mock.patch("workflow_continuation.deferred", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def test_unfinished_earlier_sibling_is_not_an_implicit_dependency(self):
        with mock.patch.object(program, "_delivery", side_effect=AssertionError("unexpected delivery read")):
            result = program._slice_basis(self.run, "SLICE-002", self.inputs)
        self.assertEqual(result["predecessor_evidence"], {})

    def test_declared_dependency_requires_actual_owner_completion(self):
        with mock.patch.object(program, "_delivery", side_effect=WorkflowError("DELIVERY_PENDING", "no completion")) as read:
            with self.assertRaises(WorkflowError):
                program._slice_basis(self.run, "SLICE-003", self.inputs)
            read.assert_called_once_with(self.run, "SLICE-001")
        with mock.patch.object(program, "_delivery", return_value="f" * 64) as read:
            result = program._slice_basis(self.run, "SLICE-003", self.inputs)
            self.assertEqual(result["predecessor_evidence"], {"SLICE-001": "f" * 64})
            read.assert_called_once_with(self.run, "SLICE-001")

    def test_phase_dependency_is_not_removed_with_order_barrier(self):
        self.definition["phases"].append({"id": "P2", "depends_on": ["P1"]})
        self.definition["slices"][1]["phase"] = "P2"
        with self.assertRaises((WorkflowError, FileNotFoundError)):
            program._slice_basis(self.run, "SLICE-002", self.inputs)

    def test_reserved_row_is_frozen_and_untouched_future_row_can_change(self):
        identity = digest(self.definition)
        write(self.run / "program" / (identity + ".json"), self.definition)
        write(self.run / "program/claims/SLICE-001.json", {
            "schema": "workflow/program-claim-v1", "execution_id": "SLICE-001",
            "program_sha256": identity, "position": 0, "slice": self.definition["slices"][0],
        })
        changed = copy.deepcopy(self.definition)
        changed["slices"][1]["criteria"] = ["AC2", "AC4"]
        program._preserve_started_slices(self.run, changed)
        for field, value in (("criteria", ["AC1", "AC4"]), ("depends_on", ["SLICE-002"]), ("id", "SLICE-004")):
            changed = copy.deepcopy(self.definition)
            changed["slices"][0][field] = value
            with self.subTest(field=field), self.assertRaises(WorkflowError):
                program._preserve_started_slices(self.run, changed)
        with self.assertRaises(WorkflowError):
            program._preserve_started_slices(self.run, {"slices": list(reversed(self.definition["slices"]))})

    def test_prepared_historical_basis_cannot_be_reinterpreted(self):
        from workflow_impact import canonical_digest
        identity = digest(self.definition)
        write(self.run / "program" / (identity + ".json"), self.definition)
        basis = {"execution_id": "SLICE-001", "program_basis": {
            "inputs": {"program_sha256": identity}, "slice": self.definition["slices"][0]}}
        sha = canonical_digest(basis)
        write(self.run / "bases/SLICE-001" / (sha + ".json"), basis)
        write(self.run / "objective-impact/execution/SLICE-001.json", {"sha256": sha, "path": f"bases/SLICE-001/{sha}.json"})
        write(self.run / "execution/SLICE-001/coordinator.json", {"status": "waves_running"})
        program._preserve_started_slices(self.run, self.definition)
        changed = copy.deepcopy(self.definition)
        changed["slices"][0]["criteria"] = ["different"]
        with self.assertRaises(WorkflowError):
            program._preserve_started_slices(self.run, changed)


if __name__ == "__main__":
    unittest.main()
