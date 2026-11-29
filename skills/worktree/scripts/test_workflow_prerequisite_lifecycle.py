"""Real Git prerequisite work; native identities/reviews are explicit fixtures."""
from pathlib import Path
import sys
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_state import read, write
from test_workflow_contracts import DirectExecutionTests
from test_workflow_fixture import complete_wave, phase_checkpoint, prepare_execution, seed_readiness

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts"))
import repair_control as repair  # noqa: E402
import repair_prerequisite_work as prerequisite  # noqa: E402
from test_repair_control import design_gate, failure_payload, revalidation_payload  # noqa: E402


class PrerequisiteLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.f = DirectExecutionTests()
        self.f.workflow_owner = "agentic-sdlc"
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.f.tearDown)
        self.run = self.f.run_dir
        if self._testMethodName == "test_admission_replay_drift_and_gate_denial_have_no_effects":
            from workflow_factory import activate
            from workflow_capacity import policy, digest as policy_digest
            run = read(self.run / "run.json")
            write(self.run / "current-state.json", {"state_version": 2, "run_id": self.run.name,
                "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
                "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
            activate(self.run, expected_policy=policy_digest(policy(self.run)), session=self.f.session)
        text = self.f.plan.read_text()
        before, last = text.split("### TASK-003", 1)
        dependent = self._testMethodName != "test_interposed_failure_invalidates_admission_but_running_peer_drains"
        self.f.plan.write_text(before + "### TASK-003" + (last.replace("Depends on: none", "Depends on: TASK-001, TASK-002")
                                                         if dependent else last))
        from test_workflow_helper_cohort import HelperCohortTests
        from workflow_task_acceptance import policy_path
        HelperCohortTests().policy(self.f.plan)
        policy = read(policy_path(self.f.plan))
        if dependent:
            policy["tasks"]["TASK-003"]["requires"] = ["TASK-001-content", "TASK-002-content"]
        write(policy_path(self.f.plan), policy)
        prepare_execution(self.run, self.f.project, "FEAT-001", self.f.plan, 4, session=self.f.session)
        self.coordinator = engine._load_coordinator(self.run, "FEAT-001")
        self.assertEqual(self.coordinator["status"], "prepared")
        from workflow_phase import current
        phase = current(self.run, "FEAT-001")
        payload = failure_payload(proposed="DESIGN_DEFECT", lifecycle="prepared",
            commit=self.coordinator["integration_head"])
        payload["phase"] = "sdlc-create-design"
        payload["design_gate"] = design_gate()
        integration = Path(self.coordinator["integration_worktree"])
        payload["fingerprints"] = {
            name: "sha256:" + engine.sha256_bytes((integration / "docs" / (name + ".md")).read_bytes())
            for name in ("requirements", "design")}
        payload["fingerprints"].update(plan="sha256:" + self.coordinator["plan_digest"],
            basis="sha256:" + read(self.run / "objective-impact/execution/FEAT-001.json")["sha256"])
        phase.update(current_phase="sdlc-create-design", next_recommended_skill="sdlc-create-design")
        phase["fingerprint_ids"] = [key + ":" + value for key, value in payload["fingerprints"].items()]
        phase_checkpoint(self.run, phase, session=self.f.session)
        # The synthetic diagnosis/repair is a fixture input. Actual admission,
        # worktree, locks, task checks, results, integration and gates are real.
        event = repair.record_failure_event(self.run, payload)["event"]
        classification = repair.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
        for name in ("review", "verification"):
            write(self.run / "evidence/FEAT-001" / ("synthetic-design-" + name + ".json"),
                  {"schema": "fixture/repair-evidence-v1", "kind": name,
                   "scope": "Synthetic initial design repair only; no product result is claimed."})
        self.dispatch = repair.begin_remediation(self.run, "FEAT-001", classification["classification_id"],
            "design", "Correct the synthetic design issue before remaining frozen work.",
            "evidence/FEAT-001/synthetic-design-review.json")["attempt"]
        engine.seal_tdd_base(self.run, "FEAT-001", "test: synthetic initial repair sealed frozen inputs")
        self.coordinator = engine._load_coordinator(self.run, "FEAT-001")
        repair.complete_remediation(self.run, "FEAT-001", self.dispatch["dispatch_id"], "succeeded",
                                    "evidence/FEAT-001/synthetic-design-verification.json")
        self.control_path = repair._control_path(self.run, "FEAT-001")
        self.control_bytes = self.control_path.read_bytes()
        self.control = read(self.control_path)
        self.assertEqual(len(self.control["revalidation"]["required"]), 9)
        self.cursor = self.control["revalidation"]["cursor_id"]
        self.refresh()

    def refresh(self):
        seed_readiness(self.run, "FEAT-001", self.f.plan, session=self.f.session)
        from workflow_capacity import observe
        observe(self.run, native_slots=8, evidence="Synthetic fixture native inventory; not live proof",
                session=self.f.session)

    def begin(self):
        result = prerequisite.begin(self.run, "FEAT-001", self.cursor, self.f.session)
        self.identity = result["receipt_sha256"]
        return result

    def allocate(self, wave):
        self.phase("sdlc-auto-steering")
        self.refresh()
        self.phase("sdlc-implement-plan")
        assignments = engine.prepare_wave(self.run, "FEAT-001", wave)
        self.phase("sdlc-auto-steering")
        self.refresh()  # assignment permits are new reviewed decision inputs
        self.phase("sdlc-implement-plan")
        return assignments

    def phase(self, skill):
        from workflow_phase import current
        state = current(self.run, "FEAT-001")
        phase_checkpoint(self.run, {**state, "current_phase": skill, "next_recommended_skill": skill},
                         session=self.f.session)

    def start(self, assignment):
        args = (self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"], assignment["assignment_digest"])
        session = "synthetic-prerequisite-" + assignment["task_id"]
        engine.arm_task(*args)
        engine.start_task(*args, session, Path(assignment["scope_cwd"]))
        return session

    def finish(self, assignment, session):
        from workflow_task_acceptance import produce
        from workflow_worker_results import ingest_result
        from workflow_objectives import session_hash
        self.f.result_write(assignment)
        path = engine.assignment_path(self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"])
        self.assertEqual(produce(path, session)["outcome"], "passed")
        state = read(engine.task_path(self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"]))
        termination = self.run / "execution/FEAT-001/terminations" / (assignment["task_id"] + ".json")
        write(termination, {"schema": "workflow/worker-termination-v1",
            "assignment_digest": assignment["assignment_digest"], "worker_session_hash": state["worker_session_hash"],
            "observer_session_hash": session_hash(self.f.session), "status": "terminated",
            "native_handle": "synthetic-native-handle", "observation": "Synthetic native exit; not live proof"})
        result = ingest_result(self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"],
                               self.f.result_payload(assignment), termination, self.f.session)
        engine.finish_task(self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"],
            Path(result["receipt_path"]), "test: frozen prerequisite task", termination=termination,
            session_identity=self.f.session)
        engine.admit_task(self.run, "FEAT-001", assignment["wave_id"], assignment["task_id"], termination)

    def test_parallel_tasks_then_next_wave_complete_without_cursor_credit(self):
        with self.assertRaises(engine.ExecutionError) as blocked:
            engine.prepare_wave(self.run, "FEAT-001", "WAVE-001")
        self.assertEqual(blocked.exception.code, "PREREQUISITE_WORK_INVALID")
        self.assertTrue(self.begin()["created"])
        self.assertEqual(prerequisite.observe(self.run, "FEAT-001")["next_recommended_skill"], "sdlc-auto-steering")
        with self.assertRaises(repair.RepairControlError):
            prerequisite.require_gates_available(self.run, "FEAT-001")
        first = self.allocate("WAVE-001")
        self.assertEqual({a["task_id"] for a in first}, {"TASK-001", "TASK-002"})
        sessions = {a["task_id"]: self.start(a) for a in first}
        wave = read(engine.wave_path(self.run, "FEAT-001", "WAVE-001"))
        self.assertEqual(set(wave["active_task_ids"]), {"TASK-001", "TASK-002"})
        for assignment in first:
            self.finish(assignment, sessions[assignment["task_id"]])
        engine.integrate_wave(self.run, "FEAT-001", "WAVE-001")
        complete_wave(self.run, "FEAT-001", "WAVE-001", "real combined fixture checks", session=self.f.session)
        second = self.allocate("WAVE-002")
        self.assertEqual([a["task_id"] for a in second], ["TASK-003"])
        self.finish(second[0], self.start(second[0]))
        engine.integrate_wave(self.run, "FEAT-001", "WAVE-002")
        complete_wave(self.run, "FEAT-001", "WAVE-002", "real dependent fixture checks", session=self.f.session)
        self.phase("sdlc-classify-failure")
        completed = prerequisite.complete(self.run, "FEAT-001", self.identity, self.f.session)
        self.assertTrue(completed["created"])
        self.assertNotEqual(completed["completion"]["final_head"], self.coordinator["integration_head"])
        self.assertFalse(prerequisite.complete(self.run, "FEAT-001", self.identity, self.f.session)["created"])
        self.assertEqual(self.control_path.read_bytes(), self.control_bytes)
        self.assertEqual(read(self.control_path)["revalidation"]["cursor"], 0)
        prerequisite.require_gates_available(self.run, "FEAT-001")
        fingerprints = repair._current_fingerprints(self.run, "FEAT-001")
        # Gate assessments are synthetic fixture facts, while their canonical
        # final-HEAD/cursor admission is real. No old-HEAD gate may carry.
        stale = revalidation_payload(self.run, "plan", 1,
            commit=self.coordinator["integration_head"], fingerprints=fingerprints)
        with self.assertRaises(repair.RepairControlError):
            repair.record_revalidation(self.run, stale)
        self.assertEqual(self.control_path.read_bytes(), self.control_bytes)
        for index, surface in enumerate(("plan", "execution_preparation"), 1):
            self.phase(repair.REVALIDATION_ROUTES[surface])
            payload = revalidation_payload(self.run, surface, index,
                commit=completed["completion"]["final_head"], fingerprints=fingerprints)
            repair.record_revalidation(self.run, payload)
        current = repair._load_control(self.run, "FEAT-001")
        self.assertEqual(current["revalidation"]["cursor"], 2)
        self.assertEqual(len(current["revalidation"]["required"]), 9)
        self.assertEqual(current["active_blocker"]["total_attempts"], self.control["active_blocker"]["total_attempts"])
        self.assertEqual(current["feature_dispatches"], self.control["feature_dispatches"])

    def test_admission_replay_drift_and_gate_denial_have_no_effects(self):
        # Actual live shape: an empty running wave has no allocated worker.
        wave_path = engine.wave_path(self.run, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        write(wave_path, {**wave, "status": "running", "base_head": self.coordinator["integration_head"]})
        original_write = repair._write_json_atomic
        def crash_pointer(path, value):
            if path.name == "current.json" and path.parent.name == "prerequisite-work":
                raise RuntimeError("synthetic crash before admission pointer")
            return original_write(path, value)
        with mock.patch.object(repair, "_write_json_atomic", side_effect=crash_pointer), self.assertRaises(RuntimeError):
            self.begin()
        with self.assertRaises(repair.RepairControlError):
            prerequisite.observe(self.run, "FEAT-001")
        with self.assertRaises(repair.RepairControlError):
            prerequisite.require_gates_available(self.run, "FEAT-001")
        # Replay publishes only the identical authenticated intent. Every task
        # admission still requires fresh steering over the newly published input.
        self.begin()
        self.assertFalse(self.begin()["created"])
        root = prerequisite._root(self.run, "FEAT-001")
        self.assertEqual(len(list((root / "receipts").glob("*.json"))), 1)
        self.refresh()
        with self.assertRaises(repair.RepairControlError):
            prerequisite.require_action(self.run, "FEAT-001", "allocate", wave_id="WAVE-099", task_id="TASK-999")
        with self.assertRaises(repair.RepairControlError):
            prerequisite.complete(self.run, "FEAT-001", self.identity, self.f.session)
        with self.assertRaises(repair.RepairControlError):
            repair.record_revalidation(self.run, {"execution_id": "FEAT-001"})
        for relative in ("plans/FEAT-001.plan.v1.md", "objective-impact/execution/FEAT-001.json",
                         "execution/FEAT-001/tasks/WAVE-001/TASK-001.json", "repairs/FEAT-001/repair-control.json",
                         "factory/epoch.json", "factory/bindings/FEAT-001.json"):
            path = self.run / relative
            previous = path.read_bytes()
            try:
                if path.suffix == ".json":
                    record = read(path)
                    if path.name == "repair-control.json":
                        record["feature_dispatches"] += 1
                    elif path.name == "TASK-001.json":
                        record["task"]["goal"] = "unrelated mutable task"
                    else:
                        record["sha256"] = "f" * 64
                    write(path, record)
                else:
                    path.write_bytes(previous + b"\nchanged plan\n")
                with self.assertRaises((repair.RepairControlError, engine.ExecutionError)):
                    prerequisite.require_action(self.run, "FEAT-001", "allocate", wave_id="WAVE-001", task_id="TASK-001")
            finally:
                path.write_bytes(previous)
        self.assertEqual(self.control_path.read_bytes(), self.control_bytes)
        self.assertEqual(engine.head(Path(self.coordinator["integration_worktree"])), self.coordinator["integration_head"])

    def test_interposed_failure_invalidates_admission_but_running_peer_drains(self):
        self.begin()
        first, peer, unclaimed = self.allocate("WAVE-001")
        permit = prerequisite._root(self.run, "FEAT-001") / "assignments" / (first["assignment_digest"] + ".json")
        original_permit = permit.read_bytes()
        permit_mode = permit.stat().st_mode & 0o777
        permit.unlink()
        task_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", first["task_id"])
        original_state = task_path.read_bytes()
        try:
            with self.assertRaises(engine.ExecutionError):
                self.start(first)
            self.assertEqual(task_path.read_bytes(), original_state)
        finally:
            permit.write_bytes(original_permit)
            permit.chmod(permit_mode)
        self.start(first)
        peer_session = self.start(peer)
        engine.arm_task(self.run, "FEAT-001", "WAVE-001", unclaimed["task_id"], unclaimed["assignment_digest"])
        receipt, _termination, _ = self.f.result_ingest(first, "blocked")
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="IMPLEMENTATION_DEFECT", component="independent worker",
            independent="Synthetic worker implementation failure is independent of completed design repair.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            event = repair.capture_worker_failure(self.run, "FEAT-001", "WAVE-001", first["task_id"],
                                                  read(receipt)["receipt_sha256"], payload)["event"]
        self.assertIsNone(prerequisite.observe(self.run, "FEAT-001"))
        self.assertTrue((prerequisite._root(self.run, "FEAT-001") / "invalidations" / (self.identity + ".json")).is_file())
        unclaimed_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", unclaimed["task_id"])
        armed_state = unclaimed_path.read_bytes()
        with self.assertRaises(engine.ExecutionError):
            engine.start_task(self.run, "FEAT-001", "WAVE-001", unclaimed["task_id"], unclaimed["assignment_digest"],
                              "synthetic-never-claimed", Path(unclaimed["scope_cwd"]))
        self.assertEqual(unclaimed_path.read_bytes(), armed_state)
        with self.assertRaises(repair.RepairControlError):
            prerequisite.require_action(self.run, "FEAT-001", "claim", wave_id=first["wave_id"],
                                        task_id=first["task_id"], assignment=first)
        self.finish(peer, peer_session)
        self.assertEqual(read(engine.task_path(self.run, "FEAT-001", "WAVE-001", peer["task_id"]))["status"], "finished")
        self.assertEqual(repair._load_control(self.run, "FEAT-001")["current_event_id"], event["event_id"])
        self.assertEqual(read(self.control_path)["feature_dispatches"], self.control["feature_dispatches"])
        # Replaying or removing the selector cannot authorize the old permit.
        pointer = prerequisite._root(self.run, "FEAT-001") / "current.json"
        saved = pointer.read_bytes()
        pointer_mode = pointer.stat().st_mode & 0o777
        pointer.unlink()
        with self.assertRaises(repair.RepairControlError):
            prerequisite.require_action(self.run, "FEAT-001", "claim", wave_id=peer["wave_id"],
                                        task_id=peer["task_id"], assignment=peer)
        pointer.write_bytes(saved)
        pointer.chmod(pointer_mode)
        self.assertIsNone(prerequisite.observe(self.run, "FEAT-001"))


if __name__ == "__main__":
    unittest.main()
