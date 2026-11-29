"""Real Git first-launch upgrade; native sessions and helper drift are synthetic."""
import copy
import contextlib
import io
import json
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_prelaunch as prelaunch
import workflow_support_revision as support
import workflow_task_acceptance as acceptance
from workflow_state import WorkflowError, digest, read, write
from workflow_objectives import session_hash
from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current


class PrelaunchTests(unittest.TestCase):
    def fixture(self, tasks=1):
        from test_workflow_dispatch_status import DispatchStatusTests
        case = DispatchStatusTests()
        f = case.fixture(tasks)
        self.addCleanup(case.doCleanups)
        assignments = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        old = assignments[0]
        owner = support._repair_owner()
        state = phase_current(f.run_dir, "FEAT-001")
        state.update(current_phase="sdlc-implement-plan", fingerprint_ids=[
            "requirements:sha256:" + "a" * 64, "design:sha256:" + "b" * 64,
            "plan:sha256:" + old["plan_digest"], "basis:sha256:" + old["basis_sha256"]])
        phase_checkpoint(f.run_dir, state)
        original = read(f.run_dir / "bases/FEAT-001" / (old["basis_sha256"] + ".json"))
        identities = dict(original["identities"])
        key = str(Path(engine.__file__))
        identities[key] = "f" * 64
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start(); self.addCleanup(patch.stop)
        args = (f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        return f, case, owner, old, args

    def records(self, fx):
        f, _, _, old, args = fx
        observed = prelaunch.observe(*args, f.session)
        context = observed["context"]
        review = {"schema": prelaunch.REVIEW, "context_sha256": digest(context),
                  "old_basis_sha256": old["basis_sha256"], "old_assignment_sha256": digest(old),
                  "files": observed["helper_delta"], "code_review": "passed", "security_review": "passed",
                  "checks": [{"command": "synthetic source regression", "outcome": "passed"}]}
        review_path = f.run_dir / "context/prelaunch-review.json"; write(review_path, review)
        evidence = f.run_dir / "evidence/prelaunch.json"; write(evidence, {"source_review": "synthetic proof"})
        finding = {"schema": prelaunch.FINDING, "context_sha256": digest(context), "review_sha256": digest(review),
                   "observation_kind": "source_review", "cause": "Retained deferral was counted as a live dispatch.",
                   "evidence": [{"reference": "evidence/prelaunch.json", "sha256": digest(read(evidence))}]}
        finding_path = f.run_dir / "context/prelaunch-finding.json"; write(finding_path, finding)
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints", "operation"):
            payload.pop(key)
        return payload, finding_path, review_path

    def dispatch(self, fx, records):
        f, _, owner, _, args = fx
        payload, finding, review = records
        event = owner.capture_prelaunch_failure(*args, payload, finding, review)["event"]
        classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"])["classification"]
        dispatch = owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"], "localized",
            "Repair reviewed prelaunch helper and verify actual first claim.", "evidence/prelaunch.json")["attempt"]
        return event, dispatch

    def test_reviewed_upgrade_first_claim_and_historical_consumers(self):
        fx = self.fixture(); f, case, owner, old, args = fx
        records = self.records(fx); event, dispatch = self.dispatch(fx, records)
        original_path = engine.assignment_path(*args)
        task_path = engine.task_path(*args)
        originals = {p: p.read_bytes() for p in (original_path, task_path, engine.coordinator_path(*args[:2]))}
        adopted = prelaunch.authorize(*args, records[2], f.session)
        self.assertEqual({p: p.read_bytes() for p in originals}, originals)
        current_path = engine.assignment_path(*args); new = read(current_path)
        self.assertNotEqual(old["assignment_digest"], new["assignment_digest"])
        self.assertEqual(prelaunch.authorize(*args, records[2], f.session)["status"], "already_selected")
        with self.assertRaises(owner.RepairControlError):
            owner.complete_remediation(f.run_dir, "FEAT-001", dispatch["dispatch_id"], "succeeded", "evidence/prelaunch.json")
        state = phase_current(f.run_dir, "FEAT-001")
        state["fingerprint_ids"] = ["basis:sha256:" + adopted["basis_sha256"] if v.startswith("basis:") else v
                                     for v in state["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, state)
        from test_workflow_fixture import seed_readiness
        seed_readiness(f.run_dir, "FEAT-001", f.plan, session=f.session)
        case.refresh_native(f, 1)
        native = "prelaunch-synthetic-worker"
        engine.arm_task(*args, new["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, new["assignment_digest"], native, Path(new["scope_cwd"]))
        owner.complete_remediation(f.run_dir, "FEAT-001", dispatch["dispatch_id"], "succeeded", "evidence/prelaunch.json")
        self.assertEqual(owner._load_control(f.run_dir, "FEAT-001")["feature_dispatches"], 1)
        self.assertEqual(owner._load_event(f.run_dir, "FEAT-001", event["event_id"]), event)
        self.assertEqual(prelaunch.authorize(*args, records[2], f.session)["status"], "already_selected")
        claim_path = f.run_dir / "factory/sessions" / (session_hash(native) + ".json")
        launch_path = f.run_dir / "factory/native-launches" / (session_hash(native) + ".json")
        for path in (claim_path, launch_path):
            saved = read(path)
            for changed in (None, {**saved, "unexpected": True}):
                if changed is None:
                    path.unlink()
                else:
                    write(path, changed)
                with self.assertRaises(owner.RepairControlError):
                    owner.complete_remediation(f.run_dir, "FEAT-001", dispatch["dispatch_id"], "succeeded", "evidence/prelaunch.json")
                write(path, saved)
        snapshot = read(task_path)
        # Replay is historical: it must not depend on later mutable liveness.
        write(task_path, {**snapshot, "attempt": 2, "worker_session_hash": "f" * 64})
        owner.complete_remediation(f.run_dir, "FEAT-001", dispatch["dispatch_id"], "succeeded", "evidence/prelaunch.json")
        write(task_path, snapshot)
        f.result_write(new)
        self.assertEqual(acceptance.produce(current_path, native)["outcome"], "passed")
        receipt, termination, _ = f.result_ingest(new)
        f.result_finish(new, receipt, termination)
        engine.admit_task(*args, termination)
        import workflow_task_claims
        self.assertEqual(workflow_task_claims.inventory(f.run_dir)[1:3], (set(), set()))
        engine.integrate_wave(*args[:3])
        from test_workflow_contracts import fixture_complete_wave
        fixture_complete_wave(*args[:3], "original composed check", session=f.session)
        self.assertEqual(original_path.read_bytes(), originals[original_path])
        self.assertEqual(read(task_path)["attempt"], 1)
        self.assertFalse(Path(new["worktree"]).exists())
        self.assertEqual(owner._load_event(f.run_dir, "FEAT-001", event["event_id"]), event)
        self.assertEqual(prelaunch.authorize(*args, records[2], f.session)["status"], "already_selected")

    def test_publication_interruptions_resume_without_mutating_original_task(self):
        fx = self.fixture(); f, _, _, _, args = fx
        records = self.records(fx); self.dispatch(fx, records)
        original = engine.assignment_path(*args).read_bytes()
        task = engine.task_path(*args).read_bytes()
        real = prelaunch.write
        def fail_pointer(path, value, **kwargs):
            if path == support._pointer(*args):
                raise OSError("synthetic pointer cut")
            return real(path, value, **kwargs)
        with mock.patch.object(prelaunch, "write", side_effect=fail_pointer), self.assertRaises(OSError):
            prelaunch.authorize(*args, records[2], f.session)
        self.assertEqual(engine.assignment_path(*args).read_bytes(), original)
        self.assertEqual(engine.task_path(*args).read_bytes(), task)
        result = prelaunch.authorize(*args, records[2], f.session)
        self.assertEqual(result["status"], "adopted")
        self.assertEqual(engine.task_path(*args).read_bytes(), task)
        changed = read(records[2]); changed["checks"][0]["command"] = "different review"
        write(records[2], changed)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            prelaunch.authorize(*args, records[2], f.session)

    def test_dirty_started_reserved_and_foreign_contexts_deny_before_publication(self):
        fx = self.fixture(); f, _, _, old, args = fx
        self.records(fx)
        state_path = engine.task_path(*args); original = read(state_path)
        for delta in ({"dispatched_at": "2026-11-01T00:00:00Z"}, {"attempt": 1},
                      {"worker_session_hash": "a" * 64}, {"result_digest": "b" * 64},
                      {"status": "running"}, {"heartbeat_sequence": 1}):
            with self.subTest(delta=delta):
                write(state_path, {**original, **delta})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    prelaunch.observe(*args, f.session)
                write(state_path, original)
        path = Path(old["worktree"]) / "dirty.txt"; path.write_text("unclaimed candidate edit\n")
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "worker changed"):
            prelaunch.observe(*args, f.session)
        path.unlink()
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            prelaunch.observe(*args, "foreign-coordinator")
        import workflow_factory
        with mock.patch.object(workflow_factory, "active", return_value=False):
            with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "active software factory"):
                prelaunch.observe(*args, f.session)
        import workflow_resources
        with mock.patch.object(workflow_resources, "active_leases", return_value=[{"active": True}]):
            with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "leases"):
                prelaunch.observe(*args, f.session)
        operation = f.run_dir / "execution/FEAT-001/validation/operations/live.json"
        write(operation, {"status": "running", "target": {}})
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "quiescent"):
            prelaunch.observe(*args, f.session)
        operation.unlink()
        native_claim = f.run_dir / "factory/sessions" / ("d" * 64 + ".json")
        write(native_claim, {"execution_id": "FEAT-001"})
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "native claim"):
            prelaunch.observe(*args, f.session)
        native_claim.unlink()
        launch = f.run_dir / "factory/native-launches" / ("e" * 64 + ".json")
        write(launch, {"execution_id": "FEAT-001"})
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "native launch"):
            prelaunch.observe(*args, f.session)

    def test_unreviewed_or_generic_intake_and_competing_allocation_deny(self):
        fx = self.fixture(); f, _, owner, _, args = fx
        records = self.records(fx)
        with self.assertRaises(owner.RepairControlError):
            prelaunch.authorize(*args, records[2], f.session)
        payload = copy.deepcopy(records[0]); payload.update(execution_id="FEAT-001", phase="sdlc-implement-plan",
            execution_lifecycle="prelaunch", operation="arm-task", integration_commit="a" * 40, fingerprints={"basis": "sha256:" + "a" * 64})
        with self.assertRaises(owner.RepairControlError):
            owner.record_failure_event(f.run_dir, payload)
        event, _ = self.dispatch(fx, records)
        proof = owner._prelaunch_call("historical", f.run_dir, event)
        changed = copy.deepcopy(proof); changed["context"]["task_state"]["attempt"] = 1
        import repair_prelaunch
        proof_path = repair_prelaunch._path(owner, f.run_dir, "FEAT-001", event["prelaunch"]["sha256"])
        write(proof_path, changed)
        with self.assertRaises(owner.RepairControlError):
            owner._load_event(f.run_dir, "FEAT-001", event["event_id"])
        write(proof_path, proof)

    def test_other_allocated_task_cannot_be_silently_rebound(self):
        fx = self.fixture(2); f, _, _, _, args = fx
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "sole allocation"):
            prelaunch.observe(*args, f.session)

    def test_cli_projection_binds_full_context_for_typed_intake(self):
        import workflow_transition as cli
        fx = self.fixture(); f, _, owner, _, args = fx
        records = self.records(fx)
        captured = io.StringIO()
        argv = ["workflow_transition.py", "prelaunch-context", "--run-dir", str(f.run_dir),
                "--execution", "FEAT-001", "--wave", "WAVE-001", "--task", "TASK-001"]
        with mock.patch("sys.argv", argv), contextlib.redirect_stdout(captured):
            self.assertEqual(cli.main(), 0)
        displayed = json.loads(captured.getvalue())["result"]
        full = prelaunch.observe(*args, f.session)
        for key in ("goal", "done_criteria", "validation"):
            self.assertIn(key, full["context"]["task_state"]["task"])
            self.assertNotIn(key, displayed["context"]["task_state"]["task"])
        self.assertNotEqual(digest(displayed["context"]), digest(full["context"]))
        self.assertEqual(displayed["context_sha256"], digest(full["context"]))
        review = read(records[2]); finding = read(records[1])
        for invalid in (digest(displayed["context"]), "0" * 64):
            write(records[2], {**review, "context_sha256": invalid})
            with self.assertRaisesRegex(WorkflowError, "review is incomplete or changed"):
                prelaunch.review(f.run_dir, records[2], full)
        review["context_sha256"] = displayed["context_sha256"]
        review["files"] = displayed["helper_delta"]
        finding["context_sha256"] = displayed["context_sha256"]
        finding["review_sha256"] = digest(review)
        write(records[2], review); write(records[1], finding)
        self.assertEqual(prelaunch.review(f.run_dir, records[2], full), review)
        event, _ = self.dispatch(fx, records)
        self.assertEqual(owner._prelaunch_call("historical", f.run_dir, event)["context"], full["context"])


if __name__ == "__main__":
    unittest.main()
