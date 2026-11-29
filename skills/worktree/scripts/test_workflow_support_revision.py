"""Real-Git helper revisions; native identities and exits are synthetic fixtures."""

from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current

import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_support_revision as support
import workflow_task_acceptance as acceptance
from workflow_objectives import session_hash
from workflow_state import WorkflowError, digest, read, write
import test_workflow_contracts as fixtures
from test_workflow_task_acceptance import criterion


class SupportRevisionTests(unittest.TestCase):
    def fixture(self, *, instruction=False, basis_projection=True, deferred=False):
        fixture = fixtures.DirectExecutionTests("test_aggregation_consumes_real_producer_basis_and_rejects_tampering")
        fixture.workflow_owner = "agentic-sdlc"
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.plan.write_text(fixture.plan.read_text().split("### TASK-002")[0])
        from workflow_validation import plan_path
        validation = read(plan_path(fixture.plan))
        validation["task_checks"] = {"TASK-001": validation["task_checks"]["TASK-001"]}
        write(plan_path(fixture.plan), validation)
        fixtures.seed_validation(fixture.plan)
        fixture.plan.chmod(0o600)
        fixture.plan.with_suffix(".md.lock").chmod(0o600)
        policy = read(acceptance.policy_path(fixture.plan))
        policy["tasks"]["TASK-001"]["criteria"] = [criterion()]
        write(acceptance.policy_path(fixture.plan), policy)
        fixture.prepare()
        engine.seal_tdd_base(fixture.run_dir, "FEAT-001", "test: exact helper base")
        assignment, = engine.prepare_wave(fixture.run_dir, "FEAT-001", "WAVE-001")
        fixture.result_start(assignment)
        fixture.result_write(assignment)
        receipt, termination, _ = fixture.result_ingest(assignment, "blocked")
        owner = support._repair_owner()
        from test_repair_control import failure_payload
        payload = failure_payload(proposed=None if deferred else "VALIDATION_DEFECT",
                                  cause_status="unknown" if deferred else "proven")
        current = {"run_id": fixture.run_dir.name, "project_id": read(fixture.run_dir / "run.json")["project_id"],
                   "current_execution": "FEAT-001", "checkpoint_id": "checkpoint-0099",
                   "current_phase": "sdlc-validate-codes", "status": "running", "fingerprint_ids": [
                       "requirements:sha256:" + "a" * 64, "design:sha256:" + "b" * 64,
                       "plan:sha256:" + assignment["plan_digest"], "basis:sha256:" + assignment["basis_sha256"]]}
        if not basis_projection:
            current["fingerprint_ids"] = [value for value in current["fingerprint_ids"]
                                          if not value.startswith("basis:")]
        phase_checkpoint(fixture.run_dir, current)
        write(fixture.run_dir / "checkpoints/checkpoint-0099.json", current)
        write(fixture.run_dir / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0099",
                                                          "path": "checkpoints/checkpoint-0099.json"})
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=fixture.session):
            event = owner.capture_worker_failure(fixture.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                                                  read(receipt)["receipt_sha256"], payload)["event"]
            diagnosis_id = None
            if deferred:
                from test_repair_control import unresolved_diagnosis
                diagnosis_id = owner.record_diagnosis(fixture.run_dir, unresolved_diagnosis(event))["diagnosis"]["diagnosis_id"]
            classification = owner.classify_failure(fixture.run_dir, "FEAT-001", event["event_id"], diagnosis_id)["classification"]
            dispatch = None if deferred else owner.begin_remediation(fixture.run_dir, "FEAT-001", classification["classification_id"],
                                               "localized", "Repair the synthetic helper validation defect.",
                                               "evidence/synthetic-helper.json")["attempt"]
        old = read(fixture.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        identities = copy.deepcopy(old["identities"])
        changed = str(Path(support.__file__).with_name("workflow_task_acceptance.py"))
        identities[changed] = "f" * 64
        instruction_path = str(Path(support.__file__).resolve().parents[2] / "sdlc-implement-plan/SKILL.md")
        if instruction:
            self.assertIn(instruction_path, old["identities"])
            identities[instruction_path] = "e" * 64
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        coordinator = engine._load_coordinator(fixture.run_dir, "FEAT-001")
        review = {"schema": support.REVIEW, "old_basis_sha256": assignment["basis_sha256"],
                  "old_assignment_digest": assignment["assignment_digest"],
                  "worker_result_receipt_sha256": read(receipt)["receipt_sha256"],
                  "candidate_sha256": digest(support._candidate(coordinator, assignment)),
                  "files": {changed: {"before": old["identities"][changed], "after": identities[changed]}},
                  "code_review": "passed", "security_review": "passed",
                  "checks": [{"command": "synthetic reviewed regression", "outcome": "passed"}]}
        if instruction:
            review["files"][instruction_path] = {
                "before": old["identities"][instruction_path], "after": identities[instruction_path]}
        review_path = fixture.run_dir / "context/helper-review.json"
        write(review_path, review)
        return fixture, assignment, receipt, termination, review_path, dispatch, identities

    def authorize(self, fixture):
        f, _, _, termination, review, _, _ = fixture
        return support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review,
                                 termination, session_hash("fresh-native-helper"), f.session)

    def test_exact_revision_preserves_history_and_completes_normal_recovery(self):
        self.assert_exact_revision_completes(self.fixture())

    def test_missing_checkpoint_basis_is_denied_before_capture(self):
        repair = support._repair_owner()
        with self.assertRaisesRegex(repair.RepairControlError, "worker failure checkpoint must bind the selected basis"):
            self.fixture(basis_projection=False)

    def test_changed_blocked_receipt_basis_is_denied(self):
        fx = self.fixture()
        _, _, path, _, _, _, _ = fx
        receipt = read(path)
        receipt["basis_sha256"] = "0" * 64
        receipt["receipt_sha256"] = digest({k: v for k, v in receipt.items()
                                            if k != "receipt_sha256"})
        write(path, receipt)
        with self.assertRaisesRegex(engine.ExecutionError, "receipt identity changed"):
            self.authorize(fx)

    def test_exact_workflow_instruction_revision_preserves_history_and_completes_normal_recovery(self):
        self.assert_exact_revision_completes(self.fixture(instruction=True))

    def assert_exact_revision_completes(self, fx):
        f, old, receipt, _, _, dispatch, _ = fx
        original = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        original_bytes, blocked_bytes = original.read_bytes(), receipt.read_bytes()
        candidate = support._candidate(engine._load_coordinator(f.run_dir, "FEAT-001"), old)
        result = self.authorize(fx)
        new_path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        new = read(new_path)
        self.assertNotEqual(new_path, original)
        self.assertNotEqual(old["assignment_digest"], new["assignment_digest"])
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(receipt.read_bytes(), blocked_bytes)
        self.assertEqual(candidate, support._candidate(engine._load_coordinator(f.run_dir, "FEAT-001"), new))
        self.assertEqual(self.authorize(fx), result)
        from workflow_statistics import snapshot
        pending_statistics = snapshot(f.run_dir)
        self.assertEqual(pending_statistics["tasks"][0]["status"], "blocked")
        with self.assertRaises(engine.ExecutionError):
            engine.heartbeat_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", new["assignment_digest"],
                                  "implementing", "receipt-native-stub-TASK-001", Path(new["scope_cwd"]))
        current = phase_current(f.run_dir, "FEAT-001")
        current["fingerprint_ids"] = ["basis:sha256:" + result["basis_sha256"] if value.startswith("basis:") else value
                                      for value in current["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, current)
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-native-helper",
                            Path(new["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        replay = self.authorize(fx)
        self.assertEqual(replay["status"], "RECOVERY_CLAIMED")
        self.assertNotIn("launch", replay)
        publication = support._root(f.run_dir, "FEAT-001") / result["revision_id"] / "published.json"
        original_publication = read(publication)
        write(publication, {"receipt_sha256": "f" * 64})
        with self.assertRaisesRegex(engine.ExecutionError, "publication changed"):
            self.authorize(fx)
        write(publication, original_publication)
        self.assertEqual(acceptance.produce(new_path, "fresh-native-helper")["outcome"], "passed")
        import workflow_reconcile as reconcile
        self.assertEqual(reconcile.observe_worker_repair(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                         ["repair_authority"]["dispatch_id"], dispatch["dispatch_id"])
        new_receipt, observed, _ = f.result_ingest(new)
        f.result_finish(new, new_receipt, observed)
        engine.admit_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", observed)
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(receipt.read_bytes(), blocked_bytes)
        state = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        self.assertEqual(state["attempt"], 2)
        engine.integrate_wave(f.run_dir, "FEAT-001", "WAVE-001")
        fixtures.fixture_complete_wave(f.run_dir, "FEAT-001", "WAVE-001",
                                       "independent integrated identifier check", session=f.session)
        self.assertEqual(read(engine.wave_path(f.run_dir, "FEAT-001", "WAVE-001"))["status"], "done")
        self.assertFalse(Path(new["worktree"]).exists())
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual(receipt.read_bytes(), blocked_bytes)

    def test_runtime_lease_and_reused_native_identity_block_revision(self):
        fx = self.fixture()
        f, old, _, termination, review, _, _ = fx
        import workflow_resources as resources
        path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        # Acquire against the original closure before simulating installation.
        original = read(f.run_dir / "bases/FEAT-001" / (old["basis_sha256"] + ".json"))["identities"]
        with mock.patch.object(impact, "_identity_files", return_value=original):
            resources.acquire(f.home, path, "test-a", "receipt-native-stub-TASK-001")
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "runtime leases"):
                self.authorize(fx)
        finally:
            resources.release(f.home, path, "test-a", "receipt-native-stub-TASK-001")
        with self.assertRaisesRegex(engine.ExecutionError, "fresh native"):
            support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review, termination,
                              session_hash("receipt-native-stub-TASK-001"), f.session)
        self.assertEqual(read(path), old)

    def test_second_distinct_helper_revision_preserves_both_attempts(self):
        fx = self.fixture()
        f, _, first_receipt, _, first_review, first_dispatch, identities = fx
        first_result = self.authorize(fx)
        first_path = engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        first_assignment = read(first_path)
        first_bytes, failure_bytes = first_path.read_bytes(), first_receipt.read_bytes()
        current = phase_current(f.run_dir, "FEAT-001")
        current["fingerprint_ids"] = ["basis:sha256:" + first_result["basis_sha256"] if value.startswith("basis:") else value
                                      for value in current["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, current)
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-native-helper",
                            Path(first_assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        blocked, termination, _ = f.result_ingest(first_assignment, "blocked")
        owner = support._repair_owner()
        owner.complete_remediation(f.run_dir, "FEAT-001", first_dispatch["dispatch_id"],
                                    "succeeded", "evidence/synthetic-first-boundary.json")
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        payload.update(operation="second-synthetic-helper-boundary",
                       independent_blocker_evidence="A distinct helper boundary failed after the first was repaired.")
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            event = owner.capture_worker_failure(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
                                                 read(blocked)["receipt_sha256"], payload)["event"]
            classification = owner.classify_failure(f.run_dir, "FEAT-001", event["event_id"], None)["classification"]
            second_dispatch = owner.begin_remediation(f.run_dir, "FEAT-001", classification["classification_id"],
                                                       "localized", "Repair a distinct synthetic helper boundary.",
                                                       "evidence/synthetic-second.json")["attempt"]
        changed = next(iter(read(first_review)["files"]))
        before = identities[changed]
        identities[changed] = "e" * 64
        review = {**read(first_review), "old_basis_sha256": first_assignment["basis_sha256"],
                  "old_assignment_digest": first_assignment["assignment_digest"],
                  "worker_result_receipt_sha256": read(blocked)["receipt_sha256"],
                  "files": {changed: {"before": before, "after": identities[changed]}}}
        second_review = f.run_dir / "context/second-helper-review.json"
        write(second_review, review)
        result = support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", second_review,
                                   termination, session_hash("second-native-helper"), f.session)
        current["fingerprint_ids"] = ["basis:sha256:" + result["basis_sha256"] if value.startswith("basis:") else value
                                      for value in current["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, current)
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "second-native-helper",
                            Path(first_assignment["scope_cwd"]), expected_attempt=2, confirmed_stopped=True)
        self.assertEqual(first_path.read_bytes(), first_bytes)
        self.assertEqual(first_receipt.read_bytes(), failure_bytes)
        self.assertEqual(second_dispatch["ordinal"], 1)
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))["attempt"], 3)
        self.assertEqual(acceptance.produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
                                            "second-native-helper")["outcome"], "passed")

    def test_candidate_drift_and_foreign_worker_fail_before_claim(self):
        fx = self.fixture()
        f = fx[0]
        self.authorize(fx)
        assignment = read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        (Path(assignment["worktree"]) / "a.txt").write_text("changed before native claim\n")
        for native, reason in (("fresh-native-helper", "candidate changed"), ("foreign-native", "ownership changed")):
            with self.assertRaisesRegex(engine.ExecutionError, reason):
                engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", native,
                                    Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        state = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        self.assertEqual(state["attempt"], 1)
        self.assertEqual(state["status"], support.PENDING)

    def test_review_cannot_authorize_product_instruction_changes(self):
        fx = self.fixture()
        f, _, _, _, review_path, _, identities = fx
        foreign = str(f.project / "AGENTS.md")
        identities[foreign] = "e" * 64
        review = read(review_path)
        review["files"][foreign] = {"before": None, "after": "e" * 64}
        write(review_path, review)
        with self.assertRaisesRegex(engine.ExecutionError, "product instructions"):
            self.authorize(fx)

    def test_foreign_coordinator_and_partial_helper_install_have_no_effect(self):
        fx = self.fixture()
        f, old, _, termination, review, _, identities = fx
        state_path = engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        before = state_path.read_bytes()
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review,
                              termination, session_hash("fresh-native-helper"), "foreign")
        identities[str(Path(support.__file__).with_name("workflow_statistics.py"))] = "e" * 64
        with self.assertRaisesRegex(engine.ExecutionError, "partial, foreign or unreviewed"):
            self.authorize(fx)
        self.assertEqual(state_path.read_bytes(), before)
        self.assertEqual(read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), old)

    def test_changed_acceptance_or_candidate_cannot_be_rebound(self):
        fx = self.fixture()
        f, old, _, _, _, _, _ = fx
        before = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        real = support._basis
        def altered(*args):
            value = real(*args)
            value["task_acceptance_policy_sha256"] = "e" * 64
            return value
        with mock.patch.object(support, "_basis", side_effect=altered), \
                self.assertRaisesRegex(engine.ExecutionError, "changed objective"):
            self.authorize(fx)
        (Path(old["worktree"]) / "a.txt").write_text("changed after review\n")
        with self.assertRaisesRegex(engine.ExecutionError, "exact passing evidence"):
            self.authorize(fx)
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), before)

    def test_interrupted_pointer_publication_replays_exactly(self):
        fx = self.fixture()
        f = fx[0]
        real_write = support.write
        pointer = support._pointer(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        def interrupted(path, value, **kwargs):
            if path == pointer:
                raise OSError("synthetic interrupted pointer publication")
            return real_write(path, value, **kwargs)
        with mock.patch.object(support, "write", side_effect=interrupted), self.assertRaises(OSError):
            self.authorize(fx)
        result = self.authorize(fx)
        self.assertEqual(self.authorize(fx), result)
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))["attempt"], 1)


class HelperInstructionClosureTests(unittest.TestCase):
    def test_exact_existing_worker_workflow_instruction_is_reviewable(self):
        name = str(Path(support.__file__).resolve().parents[2] / "sdlc-implement-plan/SKILL.md")
        old = {"identities": {name: "a" * 64}, "contract": "unchanged"}
        new = {"identities": {name: "b" * 64}, "contract": "unchanged"}
        self.assertEqual(support._helper_delta(old, new), {name: {"before": "a" * 64, "after": "b" * 64}})

    def test_other_instructions_addition_deletion_and_contract_drift_are_denied(self):
        catalog = Path(support.__file__).resolve().parents[2]
        name = str(catalog / "sdlc-implement-plan/SKILL.md")
        old = {"identities": {name: "a" * 64}, "contract": "unchanged"}
        candidates = [
            {"identities": {}, "contract": "unchanged"},
            {"identities": {name: "b" * 64}, "contract": "changed"},
        ]
        for other in (catalog / "sdlc-tdd/SKILL.md", catalog / "sdlc-implement-plan/README.md",
                      catalog / "sdlc-implement-plan/AGENTS.md", Path("/project/AGENTS.md")):
            candidates.append({"identities": {name: "a" * 64, str(other): "b" * 64}, "contract": "unchanged"})
        for new in candidates:
            with self.subTest(new=new), self.assertRaises(WorkflowError):
                support._helper_delta(old, new)
        with self.assertRaises(WorkflowError):
            support._helper_delta({"identities": {}, "contract": "unchanged"},
                                 {"identities": {name: "b" * 64}, "contract": "unchanged"})


if __name__ == "__main__":
    unittest.main()
