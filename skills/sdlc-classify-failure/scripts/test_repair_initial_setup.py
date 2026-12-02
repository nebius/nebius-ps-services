"""Prepared setup uses original command evidence and producer-owned results."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from test_repair_control import repair_control as owner
import repair_initial_setup as setup


class InitialSetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name).resolve()
        self.integration = self.run / "integration"
        self.integration.mkdir()
        (self.integration / "test.py").write_text("# retained draft\n")
        (self.integration / "docs").mkdir()
        for name in ("requirements", "design"):
            (self.integration / f"docs/{name}.md").write_text(name + "\n")
        self.execution, self.identity = "FEAT-001", "a" * 64
        self.event = {"execution_id": self.execution, "event_id": "b" * 64,
                      "integration_commit": "c" * 40, "fingerprints": {"plan": "d" * 64}}
        self.classification = {"classification_id": "e" * 64, "corrective_mode": "initial_tdd_setup_retry"}
        self.dispatch = {"dispatch_id": self.identity, "event_id": self.event["event_id"]}
        self.coordinator = {"status": "prepared", "integration_head": self.event["integration_commit"],
                            "integration_worktree": str(self.integration), "project_scope": "."}
        owner._workflow_engine()
        from workflow_state import write
        from project_specs_lib.contracts import canonical_digest
        plan = self.run / "plans/FEAT-001.plan.v1.md"
        plan.parent.mkdir()
        plan.write_text("original locked plan\n")
        self.coordinator.update(plan_path=str(plan), plan_digest=hashlib.sha256(plan.read_bytes()).hexdigest())
        basis = {"execution_id": self.execution, "plan_path": str(plan),
                 "plan_digest": self.coordinator["plan_digest"]}
        identity = canonical_digest(basis)
        path = f"bases/{self.execution}/{identity}.json"
        write(self.run / path, basis)
        write(self.run / f"objective-impact/execution/{self.execution}.json",
              {"schema": "workflow/execution-basis-pointer-v2", "path": path, "sha256": identity})
        self.event["fingerprints"] = {"basis": identity, "plan": self.coordinator["plan_digest"],
             **{name: hashlib.sha256((self.integration / f"docs/{name}.md").read_bytes()).hexdigest()
                for name in ("requirements", "design")}}
        self.event["fingerprints"] = {name: "sha256:" + value for name, value in self.event["fingerprints"].items()}
        self.phase = {"fingerprint_ids": ["basis:sha256:" + identity, "plan:sha256:" + self.coordinator["plan_digest"],
                                          "context:sha256:" + "f" * 64]}
        self.engine = SimpleNamespace(_load_coordinator=lambda *_: self.coordinator,
                                      head=lambda _: self.coordinator["integration_head"],
                                      git=lambda *_: "test.py\0")
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        owner._workflow_engine()
        for patch in (
            mock.patch.object(owner, "_workflow_engine", return_value=self.engine),
            mock.patch.object(owner, "_phase_state", return_value=self.phase),
            mock.patch("workflow_objectives._writers_quiescent"),
        ):
            self.stack.enter_context(patch)
        self.observation = {"argv": [sys.executable, "-c", "print('collected')"],
                            "cwd": str(self.integration), "exit_code": 130}
        self.reference = "observation.json"
        raw = json.dumps(self.observation).encode()
        (self.run / self.reference).write_bytes(raw)
        (self.run / self.reference).chmod(0o600)
        self.event["evidence_digests"] = {"observation": "sha256:" + hashlib.sha256(raw).hexdigest()}

    def admit(self):
        return setup.admit(owner, self.run, self.event, self.classification, self.reference)

    def produce(self):
        from workflow_validation import _run_check
        from workflow_validation import require_quiescent
        from workflow_state import WorkflowError
        inputs = self.admit()
        def execute(check, cwd, **kwargs):
            with self.assertRaisesRegex(WorkflowError, "not quiescent"):
                require_quiescent(self.run, self.execution)
            self.assertEqual(kwargs["control"](), "continue")
            return _run_check(check, cwd, control=kwargs["control"])
        # Exercise the real bounded process producer; the disposable fixture
        # supplies coordinator identity/locks, not a synthetic command result.
        with mock.patch.object(owner, "_failure_transition_lock", side_effect=lambda *a, **k: contextlib.nullcontext()), \
                mock.patch.object(owner, "_load_control", return_value={}), \
                mock.patch.object(owner, "_pending_repair", return_value=(self.classification, self.dispatch)), \
                mock.patch.object(owner, "_load_event", return_value=self.event), \
                mock.patch("workflow_objectives.authorize_coordinator"), \
                mock.patch("workflow_transition.runtime_session_identity", return_value="fixture"), \
                mock.patch("workflow_validation._run_check", side_effect=execute) as call:
            receipt = setup.run_retry(owner, self.run, self.execution, self.identity)
            self.assertEqual(setup.run_retry(owner, self.run, self.execution, self.identity), receipt)
            self.assertEqual(call.call_count, 1)
        reference = f"repairs/{self.execution}/initial-setup/{self.identity}.result.json"
        return inputs, receipt, reference

    def test_original_invocation_is_required(self):
        self.observation["argv"] = ["different-command"]
        (self.run / self.reference).write_text(json.dumps(self.observation))
        with self.assertRaisesRegex(owner.RepairControlError, "original failure"):
            self.admit()

    def test_large_retained_report_is_fully_hashed_with_bounded_reads(self):
        report = self.integration / "review.json"
        chunk = b"a" * (1024 * 1024)
        expected = hashlib.sha256()
        with report.open("wb") as stream:
            for _ in range(6):
                stream.write(chunk)
                expected.update(chunk)
        self.engine.git = lambda *_: "test.py\0review.json\0"
        original = os.fdopen
        test = self
        class BoundedReader:
            def __init__(self, stream): self.stream = stream
            def __enter__(self): return self
            def __exit__(self, *args): self.stream.close()
            def fileno(self): return self.stream.fileno()
            def read(self, size):
                test.assertTrue(0 < size <= 1024 * 1024)
                return self.stream.read(size)
        def opened(*args, **kwargs):
            stream = original(*args, **kwargs)
            return BoundedReader(stream) if os.fstat(stream.fileno()).st_ino == report.stat().st_ino else stream
        with mock.patch.object(setup.os, "fdopen", side_effect=opened):
            context = setup._snapshot(owner, self.run, self.event)
        self.assertEqual(context["files"]["review.json"]["sha256"], expected.hexdigest())
        with report.open("wb") as stream:
            stream.truncate(1024**3 + 1)
        with self.assertRaisesRegex(owner.RepairControlError, "inventory exceeds 1 GiB"):
            setup._snapshot(owner, self.run, self.event)

    def test_prepared_phase_derives_exact_original_contract_without_rewriting_phase(self):
        self.assertEqual(setup.fingerprints(owner, self.run, self.event), self.event["fingerprints"])
        self.assertNotIn("requirements", " ".join(self.phase["fingerprint_ids"]))
        (self.integration / "docs/design.md").write_text("changed contract\n")
        with self.assertRaisesRegex(owner.RepairControlError, "inputs or worker"):
            self.admit()
        self.phase["fingerprint_ids"][0] = "basis:" + "0" * 64
        with self.assertRaisesRegex(owner.RepairControlError, "basis differs"):
            setup.fingerprints(owner, self.run, self.event)

    def test_actual_retry_and_completion_preserve_drafts(self):
        inputs, receipt, reference = self.produce()
        self.assertEqual(receipt["result"]["exit_code"], 0)
        with mock.patch.object(owner, "_load_event", return_value=self.event):
            self.assertEqual(setup.completion(owner, self.run, self.execution, self.classification,
                                             self.dispatch, reference, historical=False), receipt)
            (self.integration / "test.py").write_text("# changed\n")
            with self.assertRaisesRegex(owner.RepairControlError, "drafts changed"):
                setup.completion(owner, self.run, self.execution, self.classification,
                                 self.dispatch, reference, historical=False)
        self.assertEqual(setup.completion(owner, self.run, self.execution, self.classification,
                                         self.dispatch, reference, historical=True), receipt)
        self.assertEqual(inputs["check"]["argv"], self.observation["argv"])

    def test_selected_author_custody_prevents_start(self):
        from workflow_state import WorkflowError
        with mock.patch("workflow_author_operations.selection", return_value=(
                {"operation_id": "f" * 64, "execution_id": self.execution}, {"status": "running"})):
            with self.assertRaisesRegex(WorkflowError, "selected author custody"):
                self.produce()
        root = self.run / "repairs" / self.execution / "initial-setup"
        self.assertFalse((root / (self.identity + ".started.json")).exists())
        self.assertFalse((root / (self.identity + ".result.json")).exists())

    def test_failed_producer_replays_once_and_authenticates_failed_completion(self):
        self.observation["argv"] = [sys.executable, "-c", "raise SystemExit(3)"]
        raw = json.dumps(self.observation).encode()
        (self.run / self.reference).write_bytes(raw)
        self.event["evidence_digests"]["observation"] = "sha256:" + hashlib.sha256(raw).hexdigest()
        _, receipt, reference = self.produce()
        self.assertEqual(receipt["result"]["exit_code"], 3)
        self.assertEqual(receipt["result"]["outcome"], "failed")
        from workflow_state import write
        write(self.run / f"repairs/{self.execution}/dispatches/{self.identity}.json",
              {**self.dispatch, "classification_id": self.classification["classification_id"]})
        with mock.patch.object(owner, "_load_event", return_value=self.event), \
                mock.patch.object(owner, "_load_classification", return_value=self.classification):
            with self.assertRaisesRegex(owner.RepairControlError, "successful collection"):
                setup.completion(owner, self.run, self.execution, self.classification,
                                 self.dispatch, reference, historical=False)
            proof = owner._verify_failed_qualification(self.run, self.execution, self.identity, reference)
            self.assertEqual(proof, {"initial_setup_receipt_sha256": owner._digest(receipt)})
            (self.integration / "test.py").write_text("# later draft repair\n")
            self.assertEqual(owner._verify_failed_qualification(
                self.run, self.execution, self.identity, reference, admitted=proof), proof)
            changed = {**receipt, "result": {**receipt["result"], "exit_code": 4}}
            (self.run / reference).write_text(json.dumps(changed))
            with self.assertRaisesRegex(owner.RepairControlError, "receipt changed"):
                owner._verify_failed_qualification(
                    self.run, self.execution, self.identity, reference, admitted=proof)

    def test_pending_material_adoption_prevents_start(self):
        from workflow_state import WorkflowError
        with mock.patch("workflow_material_adoption.selection", return_value=(
                {}, {"status": "running", "stage": "prepare", "sequence": 1})), \
                mock.patch("workflow_material_adoption._Operation.unresolved_children", return_value=False):
            with self.assertRaisesRegex(WorkflowError, "pending material adoption"):
                self.produce()
        root = self.run / "repairs" / self.execution / "initial-setup"
        self.assertFalse((root / (self.identity + ".started.json")).exists())

    def test_arbitrary_or_failed_result_cannot_complete(self):
        _, receipt, reference = self.produce()
        with self.assertRaisesRegex(owner.RepairControlError, "producer receipt"):
            setup.completion(owner, self.run, self.execution, self.classification,
                             self.dispatch, "arbitrary.json", historical=False)
        for change in ({"exit_code": 1}, {"check_sha256": "0" * 64}, {"local_group_quiescent": False}):
            with self.subTest(change=change):
                value = {**receipt, "result": {**receipt["result"], **change}}
                (self.run / reference).write_text(json.dumps(value))
                with self.assertRaisesRegex(owner.RepairControlError, "successful collection"):
                    setup.completion(owner, self.run, self.execution, self.classification,
                                     self.dispatch, reference, historical=True)


if __name__ == "__main__":
    unittest.main()
