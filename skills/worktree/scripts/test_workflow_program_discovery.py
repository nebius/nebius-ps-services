"""Current-record discovery oracles; none of these observations admit work."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_program_discovery as discovery
from workflow_dispatch_status import Snapshot
from workflow_state import WorkflowError, digest, write


def definition(count=4):
    return {"schema": "workflow/program-v2", "uat_criteria": [],
            "phases": [{"id": "P1", "depends_on": [], "exit_criteria": ["AC1"]},
                       {"id": "P2", "depends_on": ["P1"], "exit_criteria": ["AC2"]}],
            "slices": [{"id": f"SLICE-{i:03d}", "phase": "P1", "depends_on": [],
                        "feature_ids": ["FEAT-001"], "requirement_ids": ["REQ-001"],
                        "criteria": [f"AC{i}"], "regression_criteria": [], "change_kind": "non-runtime",
                        "implementation_coverage": {f"AC{i}": [f"check{i}"]}}
                       for i in range(1, count + 1)]}


class ProgramDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run = self.root / "run-test"
        self.program = definition()
        self.program["slices"][2]["depends_on"] = ["SLICE-001"]
        self.program["slices"][3]["phase"] = "P2"

    def save(self, program=None):
        program = self.program if program is None else program
        identity = digest(program)
        write(self.run / "program" / (identity + ".json"), program)
        return {"inputs": {"inputs": {"program_sha256": identity}}}

    def inventory(self):
        return {path.relative_to(self.root).as_posix():
                (path.stat().st_mode, hashlib.sha256(path.read_bytes()).hexdigest())
                for path in self.root.rglob("*") if path.is_file()}

    def observe(self, epoch, registered=()):
        snapshot = Snapshot()
        value = discovery.observe(self.run, epoch, registered, read_record=snapshot.get)
        snapshot.verify()
        return value

    def complete(self, execution):
        write(self.run / "delivery" / execution / "completion.json", {
            "schema": "workflow/local-delivery-completion-v1", "status": "local-promoted",
            "execution_id": execution})

    def test_independent_siblings_visible_without_history_reads_or_writes(self):
        epoch = self.save()
        before = self.inventory()
        with mock.patch("workflow_program.validate_run", side_effect=AssertionError("history")), \
             mock.patch("workflow_program.slice_basis", side_effect=AssertionError("admission")), \
             mock.patch.object(Path, "glob", side_effect=AssertionError("history glob")):
            observed = self.observe(epoch)
        rows = observed["candidates"]
        self.assertEqual([row["execution_id"] for row in rows if row["suggested_action"]],
                         ["SLICE-001", "SLICE-002"])
        self.assertEqual(rows[2]["blockers"], ["dependency_delivery_pending:SLICE-001"])
        self.assertEqual(rows[3]["blockers"], ["phase_exit_pending:P1"])
        self.assertTrue(all(row["eligibility"] == "requires_owner_recheck" for row in rows))
        self.assertFalse(observed["history_verified"])
        self.assertEqual(self.inventory(), before)

    def test_completed_unregistered_and_registered_rows_are_not_dispatched(self):
        epoch = self.save()
        self.complete("SLICE-001")
        observed = self.observe(epoch, ["SLICE-002"])
        self.assertEqual([row["execution_id"] for row in observed["candidates"]], ["SLICE-003", "SLICE-004"])
        self.assertEqual((observed["completion_observed_count"], observed["registered_count"]), (1, 1))
        self.assertEqual(observed["candidates"][0]["suggested_action"], "review-and-register-program-slice")
        self.assertEqual(set(observed["candidates"][0]["dependency_completions_observed"]), {"SLICE-001"})

    def test_transitive_retained_deferrals_require_review_without_replaying_recovery(self):
        self.program["slices"][1]["depends_on"] = ["SLICE-001"]
        self.program["slices"][2]["depends_on"] = ["SLICE-002"]
        epoch = self.save()
        self.complete("SLICE-001")
        self.complete("SLICE-002")
        write(self.run / "unresolved-queue/executions/SLICE-001.json", {
            "schema": "workflow/deferred-execution-v1", "execution_id": "SLICE-001"})
        with mock.patch("workflow_unresolved_recovery.current", side_effect=AssertionError("history")):
            value = self.observe(epoch)
        first, phase_wait = value["candidates"]
        self.assertEqual(first["blockers"], ["retained_deferral_requires_owner_review"])
        self.assertEqual(first["suggested_action"], "review-retained-program-slice")
        self.assertEqual(set(first["retained_deferrals_observed"]), {"SLICE-001"})
        self.assertIn("retained_deferral_requires_owner_review", phase_wait["blockers"])
        self.assertIsNone(phase_wait["suggested_action"])

    def test_unrelated_deferral_does_not_add_order_barrier(self):
        epoch = self.save()
        write(self.run / "unresolved-queue/executions/SLICE-001.json", {
            "schema": "workflow/deferred-execution-v1", "execution_id": "SLICE-001"})
        value = self.observe(epoch)
        independent = value["candidates"][1]
        self.assertEqual(independent["blockers"], [])
        self.assertEqual(independent["suggested_action"], "review-and-register-program-slice")

    def test_unregistered_started_slice_requests_reconciliation(self):
        epoch = self.save()
        write(self.run / "program/claims/SLICE-001.json", {
            "schema": "workflow/program-claim-v1", "execution_id": "SLICE-001",
            "program_sha256": epoch["inputs"]["inputs"]["program_sha256"],
            "position": 0, "slice": self.program["slices"][0]})
        from workflow_execution import COORDINATOR_SCHEMA
        write(self.run / "execution/SLICE-002/coordinator.json", {
            "schema": COORDINATOR_SCHEMA, "owner": "agentic-sdlc", "execution_id": "SLICE-002",
            "status": "prepared"})
        for row in self.observe(epoch)["candidates"][:2]:
            self.assertIn("existing_execution_requires_owner_review", row["blockers"])
            self.assertEqual(row["suggested_action"], "review-existing-program-slice")

    def test_transitive_phase_exits_are_observed(self):
        self.program["phases"].append({"id": "P3", "depends_on": ["P2"], "exit_criteria": ["AC3"]})
        self.program["slices"][-1]["phase"] = "P3"
        epoch = self.save()
        phase = self.program["phases"][1]
        write(self.run / "program/phase-exits/P2.json", {
            "schema": "workflow/phase-exit-v2", "phase": "P2", "definition_sha256": digest(phase)})
        row = self.observe(epoch)["candidates"][-1]
        self.assertEqual(row["blockers"], ["phase_exit_pending:P1"])
        self.assertIsNone(row["suggested_action"])

    def test_phase_exit_identity_is_observed_but_does_not_certify_acceptance(self):
        epoch = self.save()
        phase = self.program["phases"][0]
        path = self.run / "program/phase-exits/P1.json"
        value = {"schema": "workflow/phase-exit-v2", "phase": "P1", "definition_sha256": digest(phase)}
        write(path, value)
        observed = self.observe(epoch)["candidates"][-1]
        self.assertEqual(observed["phase_exits_observed"], {"P1": digest(value)})
        self.assertEqual(observed["eligibility"], "requires_owner_recheck")
        write(path, dict(value, definition_sha256="0" * 64))
        with self.assertRaises(WorkflowError):
            self.observe(epoch)

    def test_foreign_or_malformed_current_records_fail_closed(self):
        epoch = self.save()
        for relative, value in (
            ("delivery/SLICE-001/completion.json", {"schema": "workflow/local-delivery-completion-v1",
                                                  "status": "local-promoted", "execution_id": "SLICE-002"}),
            ("unresolved-queue/executions/SLICE-001.json", {"schema": "workflow/deferred-execution-v1",
                                                         "execution_id": "SLICE-002"}),
        ):
            with self.subTest(relative=relative):
                path = self.run / relative
                write(path, value)
                with self.assertRaises(WorkflowError):
                    self.observe(epoch)
                path.unlink()
        selected = self.run / "program" / (epoch["inputs"]["inputs"]["program_sha256"] + ".json")
        write(selected, {**self.program, "uat_criteria": ["changed"]})
        with self.assertRaises(WorkflowError):
            self.observe(epoch)

    def test_snapshot_detects_absent_prerequisite_publication(self):
        epoch = self.save()
        snapshot = Snapshot()
        discovery.observe(self.run, epoch, (), read_record=snapshot.get)
        self.complete("SLICE-001")
        with self.assertRaises(WorkflowError) as caught:
            snapshot.verify()
        self.assertEqual(caught.exception.code, "DISPATCH_STATUS_CHANGED")

    def test_full_large_program_and_explicit_bounds(self):
        program = definition(190)
        epoch = self.save(program)
        value = self.observe(epoch)
        self.assertEqual(value["slice_count"], 190)
        self.assertEqual(len(value["candidates"]), 190)
        with mock.patch.object(discovery, "MAX_NODES", 189), self.assertRaises(WorkflowError):
            self.observe(epoch)
        with mock.patch.object(discovery, "MAX_OUTPUT_BYTES", 1024), self.assertRaises(WorkflowError):
            self.observe(epoch)
        with mock.patch.object(discovery, "MAX_EDGES", 0), self.assertRaises(WorkflowError):
            self.observe(self.save())

    def test_selected_program_symlink_is_not_followed(self):
        epoch = self.save()
        selected = self.run / "program" / (epoch["inputs"]["inputs"]["program_sha256"] + ".json")
        target = self.root / "foreign-program.json"
        selected.rename(target)
        selected.symlink_to(target)
        with self.assertRaises((WorkflowError, OSError)):
            self.observe(epoch)

    def test_unknown_and_cyclic_edges_or_duplicate_rows_fail_closed(self):
        for edit in (lambda p: p["slices"][0].update(depends_on=["SLICE-999"]),
                     lambda p: p["slices"][0].update(depends_on=["SLICE-003"]),
                     lambda p: p["slices"].append(p["slices"][0]),
                     lambda p: p["phases"][0].update(depends_on=["P2"])):
            changed = copy.deepcopy(self.program)
            edit(changed)
            with self.assertRaises(WorkflowError):
                self.observe(self.save(changed))

    def test_non_program_objective_has_no_discovery_work(self):
        before = self.inventory()
        value = self.observe({"inputs": {"inputs": None}})
        self.assertEqual(value["status"], "not-applicable")
        self.assertEqual(value["candidates"], [])
        self.assertEqual(self.inventory(), before)


if __name__ == "__main__":
    unittest.main()
