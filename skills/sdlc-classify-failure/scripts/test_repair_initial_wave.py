"""Real-Git initial-wave admission; native/resource observations are fixtures."""
import copy
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
import repair_control as owner
import repair_initial_wave as initial
import test_workflow_impact_concurrency as fixtures
import test_repair_control as repair_fixtures
import workflow_execution as engine
import workflow_impact as impact
from workflow_state import digest, read, write
from workflow_support_revision import _basis, _helper_delta
from test_workflow_fixture import phase_checkpoint


class InitialWaveTests(unittest.TestCase):
    fixture = fixtures.ImpactConcurrencyTests.fixture

    def setUp(self):
        with redirect_stdout(io.StringIO()):
            f = self.fixture()
        self.run = f.run_dir
        self.coordinator = engine._load_coordinator(self.run, "FEAT-001")
        self.pointer = read(self.run / "objective-impact/execution/FEAT-001.json")
        self.old = read(self.run / self.pointer["path"])
        receipt, _ = impact.verify_current(self.run, f.project, execution_id="FEAT-001")
        self.assertIn(str(Path(initial.__file__)), self.old["identities"])
        phase_checkpoint(self.run, {"current_phase": "sdlc-implement-plan", "fingerprint_ids": [
            "requirements:sha256:" + receipt["requirements_sha256"],
            "design:sha256:" + receipt["design_sha256"],
            "plan:sha256:" + self.coordinator["plan_digest"],
            "basis:sha256:" + self.pointer["sha256"]]}, execution_id="FEAT-001", session=f.session)
        real = impact._identity_files
        self.helper = str(Path(impact.__file__))
        def changed(*args, **kwargs):
            result = real(*args, **kwargs)
            result[self.helper] = "f" * 64
            return result
        patch = mock.patch.object(impact, "_identity_files", side_effect=changed)
        patch.start()
        self.addCleanup(patch.stop)
        self.review_path = "context/initial-wave-review.json"
        result = self.evidence("basis-refusal", {"status": "error", "code": "REPLAN_REQUIRED",
            "message": "objective impact execution basis is stale: immutable execution basis is stale"})
        self.operation = {"schema": initial.FAILURE, "execution_id": "FEAT-001", "wave_id": "WAVE-001",
            "argv": [sys.executable, "-B", str(Path(engine.__file__).with_name("workflow_transition.py")),
                     "wave-prepare", "--run-dir", str(self.run), "--execution", "FEAT-001", "--wave", "WAVE-001"],
            "exit_code": 1, "result": result}
        self.review = {"schema": initial.REVIEW, "execution_id": "FEAT-001", "wave_id": "WAVE-001",
            "integration_commit": self.coordinator["integration_head"],
            "coordinator_sha256": digest(self.coordinator), "basis_sha256": self.pointer["sha256"],
            "plan_sha256": self.coordinator["plan_digest"],
            "files": _helper_delta(self.old, _basis(self.run, "FEAT-001", self.coordinator, self.old)),
            "failed_operation": self.evidence("operation", self.operation),
            "checks": {name: self.evidence(name, {"outcome": "passed", "scope": "synthetic unit qualification"})
                       for name in ("counterfactual", "regression", "code_review", "security_review", "alignment")}}
        self.event = repair_fixtures.failure_payload(proposed="VALIDATION_DEFECT", lifecycle="prepared",
            commit=self.coordinator["integration_head"], component="impact-receipt-selection", operation="wave-prepare")
        self.event["phase"] = "sdlc-implement-plan"
        self.event["fingerprints"] = owner._current_fingerprints(self.run, "FEAT-001")
        self.publish_review()

    def evidence(self, name, value):
        relative = "evidence/" + name + ".json"
        write(self.run / relative, value)
        return {"reference": relative, "sha256": digest(value)}

    def publish_review(self):
        write(self.run / self.review_path, self.review)
        self.event["evidence_digests"] = {
            "initial_wave_review": "sha256:" + digest(self.review),
            "failed_operation": "sha256:" + self.review["failed_operation"]["sha256"]}

    def validate(self):
        return initial.validate(SimpleNamespace(**vars(owner)), self.run, self.event, self.review_path)

    def test_counted_dispatch_replays_and_prepare_adopts_only_helpers(self):
        # Unchanged peers may settle independently before this helper adoption.
        fixtures.ImpactConcurrencyTests.settle_second(self)
        with self.assertRaisesRegex(impact.ObjectiveImpactError, "immutable execution basis is stale"):
            impact.verify_execution(self.run, "FEAT-001", self.coordinator["plan_digest"], self.f.project)
        self.validate()
        event = owner.record_failure_event(self.run, self.event)["event"]
        classification = owner.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
        args = (self.run, "FEAT-001", classification["classification_id"], "localized",
                "Repair exact sibling receipt selection and initial-wave helper admission.", self.review_path)
        control = owner._control_path(self.run, "FEAT-001")
        unchanged = control.read_bytes()
        # Counterfactual: the unchanged original prepared/TDD guard refuses
        # this exact sealed context. The new exception is the causal repair.
        with mock.patch.object(initial, "selected", return_value=False), \
                self.assertRaisesRegex(owner.RepairControlError, "initial TDD repair requires"):
            owner.begin_remediation(*args)
        self.assertEqual(control.read_bytes(), unchanged)
        for changes, scale in (({"classification": "DESIGN_DEFECT"}, "design"),
                               ({"next_recommended_skill": "sdlc-tdd"}, "localized"),
                               ({"corrective_mode": "initial_tdd_draft_repair"}, "localized")):
            with self.subTest(changes=changes), mock.patch.object(owner, "_load_classification",
                    return_value={**classification, **changes}), self.assertRaises(owner.RepairControlError):
                owner.begin_remediation(*args[:3], scale, *args[4:])
            self.assertEqual(control.read_bytes(), unchanged)
        first = owner.begin_remediation(*args)
        self.assertEqual(first["control"]["active_blocker"]["total_attempts"], 1)
        self.assertFalse(owner.begin_remediation(*args)["created"])
        root = self.run / "execution/FEAT-001"
        retained = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
        historical = self.run / self.pointer["path"]
        before = historical.read_bytes()
        # The new counted repair is decision evidence: ordinary readiness must
        # review it before prepare can adopt anything, even with unchanged plan.
        with self.assertRaisesRegex(engine.ExecutionError, "steering readiness is pending"):
            engine.prepare_execution(self.run, self.f.project, "FEAT-001", self.f.plan, 4)
        from workflow_readiness import inputs, issue
        projection = inputs(self.run, "FEAT-001", self.f.plan)
        issue(self.run, "FEAT-001", projection["inputs_sha256"], self.f.session, self.f.plan)
        prepared = engine.prepare_execution(self.run, self.f.project, "FEAT-001", self.f.plan, 4)
        self.assertEqual(prepared, self.coordinator)
        self.assertEqual(retained, {p: p.read_bytes() for p in retained})
        self.assertEqual(before, historical.read_bytes())
        new_pointer = read(self.run / "objective-impact/execution/FEAT-001.json")
        self.assertNotEqual(new_pointer["sha256"], self.pointer["sha256"])
        self.assertEqual(_helper_delta(self.old, read(self.run / new_pointer["path"])), self.review["files"])
        self.assertFalse(owner.begin_remediation(*args)["created"], "historical dispatch replay must not re-admit")
        from test_workflow_execution import capacity_fixture
        write(self.run / "host-capacity.json", capacity_fixture(self.run, 2))
        self.assertTrue(engine.prepare_wave(self.run, "FEAT-001", "WAVE-001"))

    def test_changed_proof_and_contract_are_denied_without_effects(self):
        self.validate()
        original = copy.deepcopy(self.review)
        for key, value in (("schema", "wrong"), ("basis_sha256", "a" * 64),
                           ("coordinator_sha256", "b" * 64), ("integration_commit", "c" * 40),
                           ("plan_sha256", "d" * 64), ("wave_id", "WAVE-002"),
                           ("files", {}), ("checks", {})):
            with self.subTest(key=key):
                self.review = {**original, key: value}
                self.publish_review()
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
        self.review = original
        self.publish_review()
        for key, value in (("cause_status", "probable"), ("proposed_classification", "PLAN_DEFECT"),
                           ("operation", "prepare"), ("phase", "sdlc-tdd"),
                           ("fingerprints", {}), ("integration_commit", "c" * 40)):
            before = copy.deepcopy(self.event)
            with self.subTest(key=key):
                self.event[key] = value
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
            self.event = before
        foreign = list(self.operation["argv"])
        foreign[2] = "/foreign/workflow_transition.py"
        for key, value in (("exit_code", 0), ("exit_code", True), ("wave_id", "WAVE-002"),
                           ("argv", []), ("argv", foreign)):
            with self.subTest(key=key):
                operation = {**self.operation, key: value}
                self.review["failed_operation"] = self.evidence("operation", operation)
                self.publish_review()
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
        self.review["failed_operation"] = self.evidence("operation", self.operation)
        self.publish_review()
        plan_bytes = self.f.plan.read_bytes()
        self.f.plan.write_bytes(plan_bytes + b"\nUnreviewed plan change\n")
        with self.assertRaises(owner.RepairControlError):
            self.validate()
        self.f.plan.write_bytes(plan_bytes)
        self.validate()
        self.assertFalse(owner._control_path(self.run, "FEAT-001").exists())
        self.assertEqual(read(self.run / "objective-impact/execution/FEAT-001.json"), self.pointer)

    def test_allocations_history_and_active_peers_are_denied(self):
        coordinator_path = engine.coordinator_path(self.run, "FEAT-001")
        for key, value in (("status", "prepared"), ("active_wave", "WAVE-001")):
            with self.subTest(key=key):
                write(coordinator_path, {**self.coordinator, key: value})
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
        write(coordinator_path, self.coordinator)
        wave_path = engine.wave_path(self.run, "FEAT-001", "WAVE-001")
        wave = read(wave_path)
        for key, value in (("status", "done"), ("base_head", self.coordinator["integration_head"]),
                           ("active_task_ids", ["TASK-001"]), ("admitted_task_ids", ["TASK-001"]),
                           ("integrated_task_ids", ["TASK-001"]), ("cleanup_retained", ["some-task"])):
            with self.subTest(key=key):
                write(wave_path, {**wave, key: value})
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
        write(wave_path, wave)
        task_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        task = read(task_path)
        for key, value in (("attempt", 1), ("assignment_digest", "a" * 64),
                           ("worker_session_hash_history", ["b" * 64]), ("heartbeat_sequence", 1)):
            with self.subTest(key=key):
                write(task_path, {**task, key: value})
                with self.assertRaises(owner.RepairControlError):
                    self.validate()
        write(task_path, task)
        for relative in ("execution/FEAT-001/assignments/WAVE-001/TASK-001.json",
                         "execution/FEAT-001/results/WAVE-001/TASK-001.json",
                         "factory/native-launches/first.json", "factory/sessions/first.json",
                         "resource-reservations/FEAT-001-WAVE-001.json"):
            path = self.run / relative
            write(path, {"execution_id": "FEAT-001"})
            with self.subTest(relative=relative), self.assertRaises(owner.RepairControlError):
                self.validate()
            path.unlink()
        journal = engine.journal_path(self.run, "FEAT-001", "WAVE-001")
        journal.write_text("retained history\n")
        with self.assertRaises(owner.RepairControlError):
            self.validate()
        journal.unlink()
        worker_root = self.run / "worktrees/FEAT-001/waves/WAVE-001"
        worker_root.parent.mkdir(exist_ok=True)
        worker_root.symlink_to(self.run / "absent-worker")
        with self.assertRaises(owner.RepairControlError):
            self.validate()
        worker_root.unlink()
        registered = engine.worktrees(Path(self.coordinator["git_root"]))
        with mock.patch.object(engine, "worktrees", return_value={**registered, worker_root / "TASK-001": {}}), \
                self.assertRaises(owner.RepairControlError):
            self.validate()
        peer = engine.wave_path(self.run, "FEAT-002", "WAVE-001")
        prior = read(peer)
        write(peer, {**prior, "active_task_ids": ["TASK-004"]})
        with self.assertRaises(owner.RepairControlError):
            self.validate()
        write(peer, prior)
        self.validate()


class InitialTDDGuardTests(unittest.TestCase):
    def test_unsealed_tdd_repair_retains_its_existing_guard(self):
        fixture = repair_fixtures.RepairControlTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        retained_owner = repair_fixtures.repair_control
        payload = repair_fixtures.failure_payload(proposed="VALIDATION_DEFECT", lifecycle="prepared")
        payload["phase"] = "sdlc-tdd"
        event = fixture.record_event(payload)
        classification = fixture.classify(event)
        coordinator = {"status": "prepared", "integration_head": "a" * 40,
                       "integration_worktree": str(fixture.run_dir / "worktrees/integration")}
        fake = SimpleNamespace(_load_coordinator=lambda *_: coordinator, head=lambda _: "a" * 40)
        args = (fixture.run_dir, "FEAT-001", classification["classification_id"], "localized",
                "Repair the original unsealed draft.", "evidence/tdd-draft.json")
        with mock.patch.object(retained_owner, "_workflow_engine", return_value=fake), \
                mock.patch("workflow_objectives._writers_quiescent"):
            coordinator["status"] = "tdd_sealed"
            with self.assertRaisesRegex(retained_owner.RepairControlError, "initial TDD repair requires"):
                retained_owner.begin_remediation(*args)
            coordinator["status"] = "prepared"
            result = retained_owner.begin_remediation(*args)
        self.assertEqual(result["control"]["active_blocker"]["total_attempts"], 1)
        self.assertEqual(classification["corrective_mode"], "initial_tdd_draft_repair")


if __name__ == "__main__":
    unittest.main()
