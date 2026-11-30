"""Lightweight owner authority boundaries, separate from real-Git lifecycle."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as repair
import repair_prerequisite_work as owner


class PrerequisiteAuthorityTests(unittest.TestCase):
    def test_execution_basis_filename_uses_its_producer_digest(self):
        engine = repair._workflow_engine()
        from workflow_state import write
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            basis = {"schema": "workflow/execution-basis-v1", "description": "fixture é"}
            identity = engine.canonical_digest(basis)
            self.assertNotEqual(identity, owner._record_digest(basis))
            relative = "bases/FEAT-001/" + identity + ".json"
            for path, value in ((run / relative, basis), (run / "objective.json", {}),
                                (run / "objective-impact/execution/FEAT-001.json", {"sha256": identity})):
                write(path, value)
            with mock.patch.object(owner, "_basis_digest", side_effect=owner._record_digest), \
                    self.assertRaisesRegex(repair.RepairControlError, "missing or oversized"):
                owner._input_records(run, "FEAT-001", {"factory_epoch": None}, basis)
            records = owner._input_records(run, "FEAT-001", {"factory_epoch": None}, basis)
            self.assertIn(relative, records)

    def test_failure_during_partial_admission_preserves_and_invalidates_preparation(self):
        from test_repair_control import failure_payload
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            root = owner._root(run, "FEAT-001")
            control = {"status": "revalidation_required", "revalidation": {"cursor_id": "a" * 64}}
            value = owner._seal({"schema": owner.SCHEMA, "run_dir": str(run), "execution_id": "FEAT-001",
                                 "repair": control})
            repair._write_json_atomic(root / "prepare.json", value)
            control_path = run / "repairs/FEAT-001/repair-control.json"
            repair._write_json_atomic(control_path, control)
            event = repair.build_failure_event(failure_payload())
            repair._write_json_atomic(run / "repairs/FEAT-001/events" / (event["event_id"] + ".json"), event)
            owner.invalidate_for_failure(run, "FEAT-001", event, control)
            self.assertTrue((root / "invalidations" / (value["sha256"] + ".json")).is_file())
            self.assertEqual(repair._read_json(root / "receipts" / (value["sha256"] + ".json")), value)
            # Tombstone is written before the failure owner replaces control.
            # A crash at that cut must not reopen the original gate cursor.
            with self.assertRaises(repair.RepairControlError):
                owner.require_gates_available(run, "FEAT-001")
            repair._write_json_atomic(control_path, {"status": "active", "current_event_id": event["event_id"],
                                                    "revalidation": None})
            self.assertIsNone(owner.observe(run, "FEAT-001"))
            next_control = {"status": "revalidation_required", "current_event_id": event["event_id"],
                            "revalidation": {"cursor_id": "b" * 64}}
            repair._write_json_atomic(control_path, next_control)
            self.assertEqual(owner._preparation(run, "FEAT-001", next_control, "b" * 64),
                             (value, None, False))
            with self.assertRaisesRegex(repair.RepairControlError, "cannot be reactivated"):
                owner._preparation(run, "FEAT-001", next_control, "a" * 64)
            self.assertEqual(repair._read_json(root / "receipts" / (value["sha256"] + ".json")), value)

    def test_advisory_readiness_never_authorizes_implementation_or_blocks_steering(self):
        projection = {"status": "active", "receipt_sha256": "a" * 64,
                      "next_recommended_skill": "sdlc-implement-plan",
                      "phase_skills": ["sdlc-auto-steering", "sdlc-implement-plan"]}
        with mock.patch.object(owner, "observe", return_value=projection), \
                mock.patch.object(owner, "_historical", return_value={}), \
                mock.patch.object(owner, "_live", side_effect=repair.RepairControlError("STEERING_PENDING", "stale")) as live:
            owner.require_phase(Path("/run"), "FEAT-001", {"current_phase": "sdlc-auto-steering",
                "next_recommended_skill": "sdlc-auto-steering", "status": "active"})
            live.assert_not_called()
            for skill in ("sdlc-implement-plan", "sdlc-create-plan"):
                with self.subTest(skill=skill), self.assertRaises(repair.RepairControlError):
                    owner.require_phase(Path("/run"), "FEAT-001", {"current_phase": skill,
                        "next_recommended_skill": skill, "status": "active"})
            live.assert_called_once_with(Path("/run"), "FEAT-001", {}, readiness=True)

    def test_partial_admission_fences_observation_and_gate_credit_without_git(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary).resolve()
            root = owner._root(run, "FEAT-001")
            repair._write_json_atomic(root / "prepare.json", owner._seal({"schema": owner.SCHEMA}))
            with mock.patch("subprocess.run", side_effect=AssertionError("observer must not run Git")):
                for operation in (owner.observe, owner.require_gates_available):
                    with self.subTest(operation=operation.__name__), self.assertRaises(repair.RepairControlError):
                        operation(run, "FEAT-001")

    def test_private_cli_preserves_canonical_guard_error(self):
        engine = repair._workflow_engine()
        with mock.patch("workflow_transition.runtime_session_identity", return_value="fixture"), \
                mock.patch.object(owner, "begin", side_effect=engine.ExecutionError("STEERING_PENDING", "fresh review required")):
            with self.assertRaises(repair.RepairControlError) as denied:
                repair.prerequisite_work(Path("/run"), "FEAT-001", "a" * 64)
            self.assertEqual(denied.exception.code, "STEERING_PENDING")
        for command, flag in (("begin-prerequisite-work", "--cursor"),
                              ("complete-prerequisite-work", "--receipt-sha256")):
            args = repair._parser().parse_args([command, "--run-dir", "/run", "--execution", "FEAT-001", flag, "a" * 64])
            self.assertEqual(args.command, command)


if __name__ == "__main__":
    unittest.main()
