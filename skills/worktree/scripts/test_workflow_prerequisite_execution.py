"""Effect-boundary tests; prerequisite authority and Git observations are synthetic.

The composed owner suite supplies real Git, locks and ordinary acceptance proof.
These tests call the undecorated effect bodies so a denial can be isolated before
allocation or native effects without creating any private workflow state.
"""
from contextlib import nullcontext
import importlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_native_launch as native
from workflow_support_revision import _repair_owner


class PrerequisiteExecutionTests(unittest.TestCase):
    def setUp(self):
        self.owner = _repair_owner()
        self.authority = importlib.import_module("repair_prerequisite_work")
        self.run = Path("/private/prerequisite-boundary-fixture/run")
        self.args = (self.run, "FEAT-001", "WAVE-001", "TASK-001")
        self.assignment = {
            "execution_id": "FEAT-001", "wave_id": "WAVE-001", "task_id": "TASK-001",
            "assignment_digest": "a" * 64, "branch": "fixture-worker",
            "worktree": str(self.run / "worker"), "scope_cwd": str(self.run / "worker"),
            "git_common_dir": str(self.run / "common"),
        }
        self.coordinator = {"execution_id": "FEAT-001", "plan_digest": "b" * 64,
                            "selected_project_root": str(self.run / "project")}
        self.task = {"status": "assigned", "assignment_digest": "a" * 64}
        self.wave = {"status": "running", "task_ids": ["TASK-001"],
                     "active_task_ids": ["TASK-001"]}
        self.writes = self.patch(engine, "write_json_atomic")
        self.patch(engine, "_execution_transition_lock", side_effect=lambda *a: nullcontext())
        self.patch(engine, "_load_coordinator", return_value=self.coordinator)
        self.patch(engine, "_factory_admission")

    def patch(self, target, name, **kwargs):
        return self.enterContext(mock.patch.object(target, name, **kwargs))

    def deny(self):
        return self.patch(self.authority, "require_action", side_effect=self.owner.RepairControlError(
            "REPAIR_NOT_AUTHORIZED", "prerequisite scope is absent or stale"))

    def assignment_preflight(self):
        self.patch(engine, "_verify_execution_objective_impact", return_value={})
        self.patch(engine, "_require_steering")
        self.patch(engine, "_validate_assignment_record")
        self.patch(engine, "_assert_assignment_basis")
        self.patch(engine, "_require_shared_slot", return_value=set())
        self.patch(engine, "_validate_task_liveness")
        self.patch(engine, "_validate_assignment_handoff")
        self.patch(engine, "_task_plan_from_state")

    def test_wave_and_refill_denial_precede_provisional_mutation(self):
        import workflow_capacity
        reserve = self.patch(workflow_capacity, "reserve_wave")
        blocked = self.deny()
        for operation in (lambda: engine._prepare_wave(*self.args[:3], self.coordinator),
                          lambda: engine.refill_wave.__wrapped__(*self.args[:3])):
            with self.subTest(operation=operation), self.assertRaises(engine.ExecutionError) as caught:
                operation()
            self.assertEqual(caught.exception.code, "REPAIR_NOT_AUTHORIZED")
        self.assertEqual(blocked.call_count, 2)
        reserve.assert_not_called()
        self.writes.assert_not_called()

    def test_arm_denial_precedes_native_identity_reservation(self):
        self.assignment_preflight()
        self.patch(engine, "read_json", side_effect=[self.assignment, self.task])
        import workflow_worker_results
        self.patch(workflow_worker_results, "require_dispatchable")
        reserve = self.patch(native, "reserve")
        blocked = self.deny()
        with self.assertRaises(engine.ExecutionError):
            engine.arm_task.__wrapped__(*self.args, self.assignment["assignment_digest"], next_session_sha256="c" * 64)
        blocked.assert_called_once_with(self.run, "FEAT-001", "arm", wave_id="WAVE-001",
                                        task_id="TASK-001", assignment=self.assignment)
        reserve.assert_not_called()
        self.writes.assert_not_called()

    def start_preflight(self):
        self.assignment_preflight()
        self.patch(engine, "read_json", side_effect=[self.assignment, self.task, self.wave])
        self.patch(engine, "branch", return_value=self.assignment["branch"])
        self.patch(engine, "git_common_dir", return_value=Path(self.assignment["git_common_dir"]))
        import workflow_factory
        self.patch(workflow_factory, "active", return_value=True)
        return self.patch(native, "claim"), self.patch(engine, "_claim_worker_session")

    def test_first_claim_denial_precedes_native_claim_and_session_registration(self):
        claim, register = self.start_preflight()
        blocked = self.deny()
        with self.assertRaises(engine.ExecutionError):
            engine.start_task.__wrapped__(*self.args, self.assignment["assignment_digest"], "fresh-native",
                                          Path(self.assignment["scope_cwd"]))
        blocked.assert_called_once_with(self.run, "FEAT-001", "claim", wave_id="WAVE-001",
                                        task_id="TASK-001", assignment=self.assignment)
        claim.assert_not_called()
        register.assert_not_called()
        self.writes.assert_not_called()

    def test_same_worker_start_replay_uses_historical_drain(self):
        self.task.update(status="running", worker_session_hash=engine._session_hash("existing-native"))
        claim, register = self.start_preflight()
        import workflow_candidate_preservation
        self.patch(workflow_candidate_preservation, "verify_started")

        def historical_only(run, execution, action, **kwargs):
            if action != "drain":
                raise self.owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "new repair fenced admission")
            return {"historical": True}

        allowed = self.patch(self.authority, "require_action", side_effect=historical_only)
        self.assertEqual(engine.start_task.__wrapped__(
            *self.args, self.assignment["assignment_digest"], "existing-native",
            Path(self.assignment["scope_cwd"])), self.assignment)
        self.assertEqual(allowed.call_args.args[2], "drain")
        claim.assert_called_once()
        register.assert_called_once()
        self.writes.assert_not_called()

    def test_admission_denies_changed_historical_permit_before_releasing_slot(self):
        self.assignment_preflight()
        self.patch(engine, "read_json", side_effect=[self.wave, self.assignment])
        blocked = self.deny()
        with self.assertRaises(engine.ExecutionError):
            engine.admit_task.__wrapped__(*self.args, self.run / "termination.json")
        self.assertEqual(blocked.call_args.args[2], "drain")
        self.writes.assert_not_called()

    def test_finish_denies_changed_historical_permit_before_commit(self):
        self.patch(engine, "_impact")
        self.patch(engine, "read_json", return_value=self.assignment)
        self.patch(engine, "_validate_assignment_record")
        self.patch(engine, "_assert_current_assignment")
        git = self.patch(engine, "git")
        blocked = self.deny()
        with self.assertRaises(engine.ExecutionError):
            engine._finish_task_locked(*self.args, self.run / "result.json", "fixture finish",
                termination=self.run / "termination.json", session_identity="coordinator",
                regression_oracle_evidence=None, clock=engine._system_clock)
        self.assertEqual(blocked.call_args.args[2], "drain")
        git.assert_not_called()
        self.writes.assert_not_called()

    def test_integration_preflights_all_historical_permits_before_first_write(self):
        second = {**self.assignment, "task_id": "TASK-002", "assignment_digest": "d" * 64}
        self.wave["task_ids"].append("TASK-002")
        self.patch(engine, "_impact", return_value={})
        self.patch(engine, "read_json", side_effect=[self.wave, self.assignment, second])
        git = self.patch(engine, "git")

        def historical(run, execution, action, **kwargs):
            self.assertEqual(action, "drain")
            if kwargs["assignment"] == second:
                raise self.owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "second permit changed")

        verified = self.patch(self.authority, "require_action", side_effect=historical)
        with self.assertRaises(engine.ExecutionError):
            engine.integrate_wave.__wrapped__(*self.args[:3])
        self.assertEqual(verified.call_count, 2)
        git.assert_not_called()
        self.writes.assert_not_called()

    def test_active_prerequisite_blocks_seal_and_candidate_finalization(self):
        import workflow_composition
        import workflow_factory
        import workflow_issue_resolution
        self.coordinator.update(status="integrated", integration_worktree=str(self.run / "integration"),
                                integration_head="e" * 40)
        self.patch(engine, "_verify_execution_objective_impact")
        self.patch(engine, "_require_resolved_failures")
        self.patch(workflow_issue_resolution, "seal_evidence", return_value=None)
        self.patch(workflow_composition, "require_candidate_mutable")
        self.patch(engine, "head", return_value="e" * 40)
        self.patch(engine, "clean", return_value=True)
        saved = self.patch(engine, "_save_coordinator")
        journal = self.patch(engine, "append_journal")
        git = self.patch(engine, "git")
        immutable = self.patch(workflow_factory, "immutable")
        gate = self.patch(self.authority, "require_gates_available",
            side_effect=self.owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "prerequisite work remains active"))
        for finalize in (False, True):
            self.coordinator.update(status="integrated", factory_epoch="fixture-epoch" if finalize else None)
            with self.subTest(finalize=finalize):
                with self.assertRaises(engine.ExecutionError) as caught:
                    engine._seal_feature_locked(self.run, "FEAT-001", "fixture evidence", "fixture seal",
                                                finalize_only=finalize)
                self.assertEqual(caught.exception.code, "REPAIR_NOT_AUTHORIZED")
        self.assertEqual(gate.call_args_list, [mock.call(self.run, "FEAT-001")] * 2)
        for effect in (saved, journal, git, immutable, self.writes):
            effect.assert_not_called()

    def test_active_prerequisite_blocks_promotion_before_first_effect(self):
        import workflow_revision_retirement
        self.coordinator.update(status="sealed", delivery_mode="feature", wave_ids=[],
            integration_worktree=str(self.run / "integration"), integration_head="e" * 40,
            integration_branch="fixture-integration")
        self.patch(engine, "_require_resolved_failures")
        self.patch(workflow_revision_retirement, "retire_sealed_revision_workers")
        self.patch(engine, "_impact")
        self.patch(engine, "head", return_value="e" * 40)
        self.patch(engine, "clean", return_value=True)
        self.patch(engine, "branch", return_value="fixture-integration")
        self.patch(engine, "_retained_worker_inventory", return_value=[])
        saved = self.patch(engine, "_save_coordinator")
        journal = self.patch(engine, "append_journal")
        git = self.patch(engine, "git")
        gate = self.patch(self.authority, "require_gates_available",
            side_effect=self.owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "prerequisite work remains active"))
        with self.assertRaises(engine.ExecutionError) as caught:
            engine.promote_feature.__wrapped__(self.run, "FEAT-001", "fixture evidence")
        self.assertEqual(caught.exception.code, "REPAIR_NOT_AUTHORIZED")
        gate.assert_called_once_with(self.run, "FEAT-001")
        for effect in (saved, journal, git, self.writes):
            effect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
