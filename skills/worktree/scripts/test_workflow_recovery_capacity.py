"""Recovery re-deferral with real shared capacity and synthetic stopped workers."""
import contextlib
import hashlib
import io
import json
import unittest
from unittest import mock

import test_workflow_stopped_deferral as fixtures
import workflow_continuation as continuation
import workflow_execution as engine
import workflow_intake
import workflow_unresolved_recovery as recovery
from workflow_state import WorkflowError, digest, read, write


class SharedRecoveryTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.StoppedDeferralTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.run = fixture.run
        assignments = fixture.stopped()
        self.registry = fixture.shared(assignments)
        self.retained = fixture.defer()
        self.execution = "FEAT-001"
        self.session = "deterministic-coordinator"
        self.evidence = self.run / "evidence/recovery-capacity.json"
        write(self.evidence, {"observation": "Original decisive input remains unavailable."})
        self.references = [{"path": str(self.evidence.relative_to(self.run)),
                            "sha256": hashlib.sha256(self.evidence.read_bytes()).hexdigest()}]
        context = recovery.context(self.run, self.execution, self.session)
        recovery.resume(self.run, self.session, {
            "execution_id": self.execution, "context_sha256": context["context_sha256"],
            "question": "Is the original missing evidence available?",
            "hypothesis": "The retained evidence can establish whether diagnosis can progress.",
            "evidence": self.references,
            "review": {"files": context["context"]["helper_files"], "code_review": "passed",
                       "security_review": "passed", "checks": [{"command": "Shared capacity fixture", "outcome": "passed"}]}})
        observed = recovery.operate(self.run, self.session, {
            "execution_id": self.execution, "expected_head": recovery.current(self.run, self.execution)["sha256"],
            "action": "experiment", "evidence": self.references,
            "arguments": {"question": "Was the original input retained?", "hypothesis": "Retained evidence can answer this.",
                          "evidence_reference": str(self.evidence.relative_to(self.run)),
                          "information_gain": "low", "active_seconds_delta": 22}})
        self.assertIsNone(observed["payload"]["error"])
        self.candidate = {"execution_id": self.execution, "expected_head": observed["sha256"],
                          "reason": "missing_evidence", "evidence": self.references}

    def test_real_shared_redeferral_finishes_and_replays_without_charge(self):
        control = recovery._owner()._load_control(self.run, self.execution)
        original = self.run / "unresolved-queue/executions/FEAT-001.json"
        original_bytes = original.read_bytes()
        candidate_path = self.run / "context/redefer-capacity.json"
        write(candidate_path, self.candidate)
        out = io.StringIO()
        with mock.patch.object(workflow_intake, "native_session_id", return_value=self.session), contextlib.redirect_stdout(out):
            code = workflow_intake.main(["--owner", "agentic-sdlc", "defer-recovery", "--run-dir", str(self.run),
                                        "--candidate", str(candidate_path)])
        self.assertEqual(code, 0, out.getvalue())
        result = json.loads(out.getvalue())
        self.assertEqual(result["state"], "deferred")
        self.assertEqual(result, recovery.defer(self.run, self.session, self.candidate))
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(recovery._owner()._load_control(self.run, self.execution), control)
        self.assertEqual(control["active_blocker"]["total_attempts"], 0)
        self.assertEqual(control["active_blocker"]["active_seconds"], 22)
        self.assertEqual(recovery._pending(self.run, self.execution), [])
        self.assertEqual(continuation.verify_deferred(self.run, self.execution), result["payload"]["deferral"])
        capacity = read(self.registry)["runs"][str(self.run)]
        self.assertEqual(capacity["workers"], [])
        self.assertIn("deferred/FEAT-001/integration", capacity["worktrees"])
        self.assertTrue(engine._load_coordinator(self.run, self.execution)["status"] == "deferred")


    def interrupted(self):
        import workflow_projects as projects
        with mock.patch.object(projects, "retain_deferred_integration", side_effect=OSError("before retention")):
            with self.assertRaisesRegex(OSError, "before retention"):
                recovery.defer(self.run, self.session, self.candidate)
        identity = digest(self.candidate)
        return identity, recovery._root(self.run, self.execution) / "intents" / (identity + ".json")

    def test_exact_interrupted_replay_preserves_pending_guards_and_history(self):
        import workflow_projects as projects
        identity, path = self.interrupted()
        protected = {p: p.read_bytes() for p in recovery._root(self.run, self.execution).rglob("*.json")}
        count = len(recovery.history(self.run, self.execution))
        control = recovery._owner()._load_control(self.run, self.execution)
        for action in (lambda: continuation.verify_deferred(self.run, self.execution),
                       lambda: recovery.require_execution_open(self.run, self.execution),
                       lambda: projects.retain_deferred_integration(self.run, self.execution)):
            with self.assertRaises(WorkflowError):
                action()
        with self.assertRaises(WorkflowError):
            recovery.defer(self.run, self.session, {**self.candidate, "reason": "failed_repair"})
        with mock.patch.object(recovery, "_append", side_effect=OSError("after retention")):
            with self.assertRaisesRegex(OSError, "after retention"):
                recovery.defer(self.run, self.session, self.candidate)
        self.assertEqual(recovery._pending(self.run, self.execution), [path])
        self.assertEqual(len(recovery.history(self.run, self.execution)), count)
        capacity = read(self.registry)["runs"][str(self.run)]
        self.assertEqual(capacity["workers"], [])
        self.assertIn("deferred/FEAT-001/integration", capacity["worktrees"])
        self.assertEqual(recovery._verify_pending_deferral(self.run, self.execution, identity), read(path)["deferral"])
        with self.assertRaises(WorkflowError):
            continuation.verify_deferred(self.run, self.execution)
        done = recovery.defer(self.run, self.session, self.candidate)
        self.assertEqual(done, recovery.defer(self.run, self.session, self.candidate))
        self.assertEqual(len(recovery.history(self.run, self.execution)), count + 1)
        self.assertEqual(recovery._owner()._load_control(self.run, self.execution), control)
        self.assertEqual({p: p.read_bytes() for p in protected}, protected)
        self.assertEqual(continuation.verify_deferred(self.run, self.execution), done["payload"]["deferral"])

    def test_pending_retention_rejects_tampering_and_foreign_capacity(self):
        import copy
        import workflow_projects as projects
        identity, path = self.interrupted()
        original = read(path)
        capacity_bytes = self.registry.read_bytes()
        def retain(operation=identity, execution=self.execution):
            projects.retain_deferred_integration(self.run, execution, recovery_operation=operation)
        for field in ("candidate", "evidence", "control", "deferral", "snapshot", "stopped_writers", "before_coordinator"):
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                if field == "candidate":
                    changed[field]["expected_head"] = "0" * 64
                elif field == "evidence":
                    changed[field] = {}
                elif field == "control":
                    changed[field]["active_blocker"]["active_seconds"] += 1
                elif field == "deferral":
                    changed[field]["issues"] = {}
                elif field == "snapshot":
                    changed[field]["unexpected"] = True
                elif field == "stopped_writers":
                    changed[field]["tasks"] = {}
                else:
                    changed[field]["unexpected"] = True
                write(path, changed)
                with self.assertRaises(WorkflowError):
                    retain()
                self.assertEqual(self.registry.read_bytes(), capacity_bytes)
                write(path, original)
        for operation, execution in (("0" * 64, self.execution), (identity, "FEAT-002")):
            with self.subTest(operation=operation, execution=execution), self.assertRaises(WorkflowError):
                retain(operation, execution)
        duplicate = path.with_name("f" * 64 + ".json")
        write(duplicate, original)
        with self.assertRaises(WorkflowError):
            retain()
        duplicate.unlink()
        old_evidence = read(self.evidence)
        write(self.evidence, {"changed": True})
        with self.assertRaisesRegex(WorkflowError, "evidence changed"):
            retain()
        write(self.evidence, old_evidence)
        coordinator_path = engine.coordinator_path(self.run, self.execution)
        coordinator = read(coordinator_path)
        write(coordinator_path, {**coordinator, "deferred_sha256": "0" * 64})
        with self.assertRaisesRegex(WorkflowError, "coordinator changed"):
            retain()
        write(coordinator_path, coordinator)
        capacity = read(self.registry)
        capacity["runs"][str(self.run)]["workers"] = ["FEAT-002/WAVE-001/TASK-001"]
        write(self.registry, capacity)
        with self.assertRaisesRegex(WorkflowError, "quiescent owner"):
            retain()
        self.registry.write_bytes(capacity_bytes)
        live = self.run / "execution/FEAT-001/validation/operations/live.json"
        write(live, {"status": "running", "target": {}})
        with self.assertRaises(WorkflowError):
            retain()
        live.unlink()
        self.assertEqual(self.registry.read_bytes(), capacity_bytes)
        self.assertEqual(recovery._pending(self.run, self.execution), [path])
        self.assertEqual(recovery.current(self.run, self.execution)["state"], "diagnosing")



class PreparedSharedFailureTests(unittest.TestCase):
    import test_workflow_unresolved_recovery as cases
    setUp = cases.RecoveryTests.setUp
    queue = cases.RecoveryTests.queue
    defer = cases.RecoveryTests.defer
    resume = cases.RecoveryTests.resume
    operation = cases.RecoveryTests.operation
    admit = cases.RecoveryTests.admit

    def test_failed_counted_repair_can_redefer_without_renewing_allowance(self):
        self.resume()
        registry = fixtures.StoppedDeferralTests.shared(self, [])
        admitted = self.admit()["attempt"]
        recovery._owner().complete_remediation(self.run, "FEAT-001", admitted["dispatch_id"],
                                               "failed_same_blocker", "evidence/recovery.json")
        control = recovery._owner()._load_control(self.run, "FEAT-001")
        self.assertEqual(control["active_blocker"]["total_attempts"], 1)
        candidate = {"execution_id": "FEAT-001", "expected_head": recovery.current(self.run, "FEAT-001")["sha256"],
                     "reason": "failed_repair", "evidence": self.references}
        result = recovery.defer(self.run, "deterministic-coordinator", candidate)
        self.assertEqual(result["state"], "deferred")
        self.assertEqual(result, recovery.defer(self.run, "deterministic-coordinator", candidate))
        self.assertEqual(recovery._owner()._load_control(self.run, "FEAT-001"), control)
        self.assertEqual(continuation.verify_deferred(self.run, "FEAT-001"), result["payload"]["deferral"])
        capacity = read(registry)["runs"][str(self.run)]
        self.assertEqual(capacity["workers"], [])
        self.assertIn("deferred/FEAT-001/integration", capacity["worktrees"])


if __name__ == "__main__":
    unittest.main()
