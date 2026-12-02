"""Real assignment/claim lifecycle; native observations are explicitly synthetic."""
import json
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_objectives import session_hash
from workflow_state import read, write


class NativeLaunchTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_factory_candidates import CandidateAdmissionTests
        fixture = CandidateAdmissionTests.fixture(self)
        assignments = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        return fixture, assignments

    def test_identity_first_exact_argv_and_cross_task_reuse_denied(self):
        fixture, assignments = self.fixture()
        first, second = assignments
        args = (fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"], first["assignment_digest"])
        path = engine.task_path(*args[:4])
        before = path.read_bytes()
        with self.assertRaisesRegex(engine.ExecutionError, "native worker identity"):
            engine.arm_task(*args)
        self.assertEqual(path.read_bytes(), before)
        native = "fixture-first-native"
        armed = engine.arm_task(*args, next_session_sha256=session_hash(native))
        launch = armed["launch"]
        self.assertEqual(launch["schema"], "workflow/worker-launch-v4")
        self.assertEqual(launch["native_session_sha256"], session_hash(native))
        self.assertIn(json.dumps(launch["claim_command"]), launch["prompt"])
        self.assertEqual(launch["claim_command"][3], "task-start")
        self.assertEqual(engine.arm_task(*args, next_session_sha256=session_hash(native))["launch"], launch)
        with self.assertRaises(engine.ExecutionError):
            engine.start_task(*args, "wrong-native", Path(first["scope_cwd"]))
        self.assertEqual(read(path)["attempt"], 0)
        engine.start_task(*args, native, Path(first["scope_cwd"]))
        with self.assertRaises(engine.ExecutionError):
            engine.arm_task(fixture.run_dir, "FEAT-001", "WAVE-001", second["task_id"],
                            second["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, native, Path(first["scope_cwd"]))

    def test_prestart_retirement_requires_exact_observation_and_replays_write_cut(self):
        fixture, assignments = self.fixture()
        first = assignments[0]
        args = (fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"], first["assignment_digest"])
        native = session_hash("fixture-unused-native")
        armed = engine.arm_task(*args, next_session_sha256=native)
        with self.assertRaises(engine.ExecutionError):
            engine.requeue_task(*args, armed["dispatched_at"], confirmed_stopped=True)
        evidence = fixture.run_dir / "execution/FEAT-001/terminations/prestart.json"
        write(evidence, {"schema": "workflow/worker-termination-v1", "assignment_digest": first["assignment_digest"],
              "worker_session_hash": native, "observer_session_hash": session_hash(fixture.session),
              "status": "terminated", "native_handle": "synthetic-only", "observation": "Fixture observed idle terminal session."})
        original = engine.write_json_atomic
        task_path = engine.task_path(*args[:4])
        def crash(path, value, *positional, **kwargs):
            if path == task_path and value.get("dispatched_at") is None:
                raise RuntimeError("fixture write cut")
            return original(path, value, *positional, **kwargs)
        with mock.patch.object(engine, "write_json_atomic", side_effect=crash), self.assertRaises(RuntimeError):
            engine.requeue_task(*args, armed["dispatched_at"], confirmed_stopped=True, termination=evidence)
        engine.requeue_task(*args, armed["dispatched_at"], confirmed_stopped=True, termination=evidence)
        with self.assertRaises(engine.ExecutionError):
            engine.arm_task(*args, next_session_sha256=native)
        engine.arm_task(*args, next_session_sha256=session_hash("fixture-replacement-native"))

    def test_recovery_command_uses_same_canonical_builder(self):
        from workflow_worker_contract import claim_command
        assignment = {"run_dir": "/private/fixture run", "execution_helper": "/private/fixture/helper.py",
                      "execution_id": "SLICE-001", "wave_id": "WAVE-001", "task_id": "TASK-001",
                      "assignment_digest": "a" * 64, "scope_cwd": "/private/fixture scope"}
        with mock.patch("workflow_runtime.assignment_helper", return_value=Path(assignment["execution_helper"])):
            command = claim_command(assignment, recovery_attempt=3)
        self.assertEqual(command[3], "task-recover")
        self.assertNotIn("--assignment-digest", command)
        self.assertEqual(command[-3:], ["--expected-attempt", "3", "--confirmed-stopped"])
        self.assertEqual(command[command.index("--scope-cwd") + 1], assignment["scope_cwd"])

    def test_recovery_rejects_reserved_and_retired_peers_then_claims_fresh_identity(self):
        import workflow_reconcile as reconcile
        fixture, assignments = self.fixture()
        first, peer = assignments
        fixture.result_start(first)
        args = (fixture.run_dir, "FEAT-001", "WAVE-001", first["task_id"])
        observation = fixture.result_observation(first)
        other = (fixture.run_dir, "FEAT-001", "WAVE-001", peer["task_id"], peer["assignment_digest"])
        reserved = session_hash("fixture-peer-reservation")
        armed = engine.arm_task(*other, next_session_sha256=reserved)
        with self.assertRaisesRegex(Exception, "reserved for another assignment"):
            reconcile.authorize_recovery(*args, observation, fixture.session, reserved)
        termination = fixture.run_dir / "execution/FEAT-001/terminations/peer-prestart.json"
        write(termination, {"schema": "workflow/worker-termination-v1", "assignment_digest": peer["assignment_digest"],
              "worker_session_hash": reserved, "observer_session_hash": session_hash(fixture.session),
              "status": "terminated", "native_handle": "synthetic-only", "observation": "Fixture terminated before claim."})
        engine.requeue_task(*other, armed["dispatched_at"], confirmed_stopped=True, termination=termination)
        with self.assertRaisesRegex(Exception, "cannot be reused"):
            reconcile.authorize_recovery(*args, observation, fixture.session, reserved)
        native = "fixture-fresh-recovery"
        result = reconcile.authorize_recovery(*args, observation, fixture.session, session_hash(native))
        self.assertEqual(result["launch"]["native_session_sha256"], session_hash(native))
        self.assertEqual(result["launch"]["claim_command"][3], "task-recover")
        recovered = engine.recover_task(*args, native, Path(first["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        self.assertEqual(recovered["assignment_digest"], first["assignment_digest"])
        self.assertEqual(read(engine.task_path(*args))["attempt"], 2)


if __name__ == "__main__":
    unittest.main()
