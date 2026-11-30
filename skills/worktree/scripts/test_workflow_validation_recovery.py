"""Real Git and classifier reconciliation with synthetic native observations."""
import copy
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_validation as validation
import workflow_validation_recovery as owner
import workflow_execution as engine
from workflow_state import read, write, WorkflowError
from workflow_validation import digest
from workflow_objectives import session_hash
import test_workflow_execution as fixture_module
from test_workflow_fixture import phase_checkpoint
from test_workflow_continuation import rc, repairs


class ValidationRecoveryTests(unittest.TestCase):
    def test_counted_orphan_reconciliation_preserves_history_and_never_admits_acceptance(self):
        f = fixture_module.GitLifecycleTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.addCleanup(f.tearDown)
        f.session = "deterministic-coordinator"
        f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
        f.complete_first_wave()
        run, execution = f.run_dir, "FEAT-001"
        identity, _ = validation.target(run, execution, None, None)
        root = validation._root(run, execution)
        operation_id = digest(identity)
        operation = root / "operations" / (operation_id + ".json")
        original = {"schema": "workflow/validation-operation-v1", "status": "running",
                    "target": identity, "plan_sha256": digest(validation.load_plan(run, execution)),
                    "coordinator_session_sha256": session_hash(f.session)}
        write(operation, original, exclusive=True)
        original_bytes = operation.read_bytes()
        raw_sha = hashlib.sha256(original_bytes).hexdigest()
        payload = {**repairs.failure_payload(proposed="VALIDATION_DEFECT", commit=identity["head"],
                   component="validation-finalization"), "phase": "sdlc-validate-codes",
                   "evidence_digests": {"operation": "sha256:" + raw_sha}}
        phase_checkpoint(run, {"fingerprint_ids": [f"{k}:{v}" for k, v in payload["fingerprints"].items()]},
                         execution_id=execution, session=f.session)
        event = rc.record_failure_event(run, payload)["event"]
        classification = rc.classify_failure(run, execution, event["event_id"])["classification"]
        attempt = rc.begin_remediation(run, execution, classification["classification_id"], "localized",
                                      "Repair finalization and retain the failed trial.", "evidence/recovery.json")["attempt"]
        observation = {"schema": "workflow/validation-termination-v1", "operation_sha256": raw_sha,
                       "observer_session_sha256": session_hash(f.session), "native_handle": "synthetic-validator",
                       "status": "terminated", "local_group_quiescent": True, "resources_quiescent": True,
                       "observation": "Synthetic observed producer and child termination.", "evidence": {}}
        for kind in ("producer", "processes", "resources"):
            path = run / "evidence" / (kind + ".json")
            write(path, {"operation_id": operation_id, "observer_session_sha256": session_hash(f.session),
                         "status": "terminated" if kind == "producer" else "quiescent",
                         "native_handle": "synthetic-validator"})
            observation["evidence"][kind] = {"path": str(path.relative_to(run)),
                                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        evidence = root / "terminations" / (operation_id + ".json")
        helper_review = run / "context/validation-helper-review.json"
        write(helper_review, {"files": {}, "code_review": "passed", "security_review": "passed",
                              "checks": [{"command": "synthetic original helper", "outcome": "passed"}]})
        for key, value in (("local_group_quiescent", False), ("resources_quiescent", False),
                           ("observer_session_sha256", "0" * 64), ("operation_sha256", "0" * 64),
                           ("native_handle", "foreign-validator")):
            with self.subTest(key=key):
                write(evidence, {**observation, key: value})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session)
                self.assertEqual(operation.read_bytes(), original_bytes)
        changed = copy.deepcopy(observation)
        changed["evidence"]["processes"]["sha256"] = "0" * 64
        write(evidence, changed)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session)
        write(evidence, observation)
        dispatch_path = rc._repair_root(run, execution) / "dispatches" / (attempt["dispatch_id"] + ".json")
        dispatch_bytes = dispatch_path.read_bytes()
        real_write = owner.write

        def interrupted_write(path, value, **kwargs):
            if path == operation:
                raise OSError("synthetic crash after recovery journal")
            return real_write(path, value, **kwargs)

        with mock.patch.object(owner, "write", side_effect=interrupted_write), self.assertRaises(OSError):
            owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session)
        self.assertEqual(operation.read_bytes(), original_bytes)
        result = owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session)
        self.assertEqual(owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session), result)
        self.assertEqual(result["acceptance"], "not-established")
        journal = read(root / "recoveries" / (operation_id + ".json"))
        self.assertEqual(journal["original_operation"], original)
        self.assertEqual(journal["original_sha256"], raw_sha)
        self.assertEqual(dispatch_path.read_bytes(), dispatch_bytes)
        self.assertTrue(read(operation)["termination_proven"])
        self.assertNotIn("receipt", read(operation))
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "prior validation failed"):
            validation.produce(run, execution, None, session=f.session)
        self.assertFalse((root / "targets" / (operation_id + ".json")).exists())
        # A completed reconciliation is read-only history after current authority
        # moves on; pending repair and current target are no longer prerequisites.
        with mock.patch.object(owner, "_candidate", side_effect=AssertionError("current target read")), \
                mock.patch.object(rc, "_pending_repair", side_effect=AssertionError("pending repair read")):
            self.assertEqual(owner.reconcile(run, execution, operation_id, evidence, helper_review, session=f.session), result)

    def test_snapshot_rejects_replacement_and_symlink(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            path = root / "proof.json"
            replacement = root / "replacement.json"
            write(path, {"status": "quiescent"})
            write(replacement, {"status": "running"})
            real_read = owner.os.read
            changed = []

            def replacing_read(fd, size):
                data = real_read(fd, size)
                if not changed:
                    replacement.replace(path)
                    changed.append(True)
                return data

            with mock.patch.object(owner.os, "read", side_effect=replacing_read), self.assertRaises(WorkflowError):
                owner._snapshot(path)
            path.unlink()
            path.symlink_to(replacement)
            with self.assertRaises(OSError):
                owner._snapshot(path)


if __name__ == "__main__":
    unittest.main()
