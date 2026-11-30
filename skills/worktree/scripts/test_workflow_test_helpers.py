"""Test revision with real stopped peers; native identities are synthetic."""

from pathlib import Path
import contextlib
import io
import json
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_revision as revision
import workflow_support_revision as support
from workflow_state import WorkflowError, digest, read, write
from test_workflow_design_revision import RevisionFixture, fixture_replan_future
import test_workflow_test_revision as test_revision_fixtures
from test_workflow_fixture import phase_checkpoint


def test_dispatch(run, execution, assignment, result, session, *, independent=None):
    from test_repair_control import failure_payload
    owner = support._repair_owner()
    coordinator = engine._load_coordinator(run, execution)
    project = Path(coordinator["integration_worktree"]) / coordinator["project_scope"]
    fingerprints = {kind: "sha256:" + engine.sha256_bytes((project / "docs" / (kind + ".md")).read_bytes())
                    for kind in ("requirements", "design")}
    fingerprints.update(plan="sha256:" + coordinator["plan_digest"],
                        basis="sha256:" + assignment["basis_sha256"])
    phase_checkpoint(run, {"run_id": run.name, "project_id": read(run / "run.json")["project_id"],
        "current_execution": execution, "checkpoint_id": "checkpoint-0099",
        "current_phase": "sdlc-implement-plan", "status": "running",
        "fingerprint_ids": [key + ":" + value for key, value in fingerprints.items()]}, session=session)
    payload = failure_payload(proposed="TEST_DEFECT", independent=independent)
    for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
        payload.pop(key)
    with mock.patch("workflow_transition.runtime_session_identity", return_value=session):
        event = owner.capture_worker_failure(run, execution, assignment["wave_id"], assignment["task_id"],
                                             read(result)["receipt_sha256"], payload)["event"]
        classification = owner.classify_failure(run, execution, event["event_id"])["classification"]
        dispatch = owner.begin_remediation(run, execution, classification["classification_id"], "localized",
            "Correct only the proven frozen test; preserve accepted behavior.",
            "evidence/test-fixture-cause.json")["attempt"]
    return event, classification, dispatch


class TestHelperRevisionTests(RevisionFixture):
    review = test_revision_fixtures.TestRevisionTests.review
    seal = test_revision_fixtures.TestRevisionTests.seal

    def classify(self, coordinator):
        self.event, self.classification, self.dispatch = test_dispatch(
            self.run_dir, "FEAT-001", self.assignment, self.result, self.session)

    def prepare_revision(self, helper_review=None):
        return revision.prepare_test_revision(self.run_dir, "FEAT-001",
            self.classification["classification_id"], self.dispatch["dispatch_id"],
            [self.termination], ["tests/contract.txt"], self.session, helper_review=helper_review)

    def helper_review(self):
        old = read(self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"))
        identities = dict(old["identities"])
        changed = str(Path(revision.__file__))
        identities[changed] = "f" * 64
        path = self.run_dir / "context/test-helper-review.json"
        write(path, {"schema": support.REVIEW, "old_basis_sha256": self.old_basis,
            "old_assignment_digest": self.assignment["assignment_digest"],
            "worker_result_receipt_sha256": read(self.result)["receipt_sha256"],
            "candidate_sha256": digest(support._candidate(
                engine._load_coordinator(self.run_dir, "FEAT-001"), self.assignment)),
            "files": {changed: {"before": old["identities"][changed], "after": identities[changed]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "synthetic exact helper regression", "outcome": "passed"}]})
        return identities, path

    def test_reviewed_test_helpers_preserve_originals_through_seal_and_replan(self):
        identities, path = self.helper_review()
        pointer = self.run_dir / "objective-impact/execution/FEAT-001.json"
        originals = {p: p.read_bytes() for p in (pointer, self.result, self.termination,
            engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))}
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            with self.assertRaises(engine.ExecutionError):
                self.prepare_revision()
            reviewed = read(path)
            for change in ({"security_review": "pending"}, {"worker_result_receipt_sha256": "0" * 64}):
                write(path, {**reviewed, **change})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.prepare_revision(path)
                self.assertFalse((self.run_dir / "execution/FEAT-001/test-revisions").exists())
            write(path, reviewed)
            prepared = self.prepare_revision(path)
            self.assertEqual(self.prepare_revision(path), prepared)
            self.assertEqual(revision.observe_pending_revision(self.run_dir, "FEAT-001"), prepared)
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                self.prepare_revision()
            self.review(prepared)
            sealed = self.seal()
            self.assertEqual(self.seal(), sealed)
            self.assertEqual({p: p.read_bytes() for p in originals}, originals)
            self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
            original = self.fixture.plan.read_text()
            replacement = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
            replacement.write_text(original.replace("Plan v1", "Plan v2") + "### TASK-002"
                                   + original.split("### TASK-001", 1)[1])
            replacement.with_suffix(".md.lock").write_text("locked\n")
            fixture_replan_future(self.run_dir, "FEAT-001", replacement, 1)
            fresh, = engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")
            self.assertEqual(fresh["base_head"], sealed["head"])
            self.assertNotEqual(fresh["basis_sha256"], self.old_basis)


class DeferredPeerRevisionTests(unittest.TestCase):
    def test_verified_deferred_peer_allows_test_revision_and_tampering_denies(self):
        from test_workflow_stopped_deferral import StoppedDeferralTests
        from test_workflow_fixture import prepare_execution, seed_readiness
        import workflow_continuation as continuation
        case = StoppedDeferralTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.stopped()
        deferred = case.defer()
        f, run = case.fixture, case.run
        plan = run / "plans/FEAT-002.plan.v1.md"
        plan.write_text(f.plan.read_text().split("### TASK-002", 1)[0].replace("FEAT-001", "FEAT-002")
                        .replace("src/a.py", "src/peer.py").replace("code:a", "code:peer"))
        plan.with_suffix(".md.lock").write_text("locked\n")
        seed_readiness(run, "FEAT-002", plan, session="deterministic-coordinator")
        coordinator = prepare_execution(run, f.project, "FEAT-002", plan, 2, session="deterministic-coordinator")
        integration = Path(coordinator["integration_worktree"])
        (integration / "tests").mkdir()
        (integration / "tests/peer.txt").write_text("frozen test fixture\n")
        engine.seal_tdd_base(run, "FEAT-002", "test: peer baseline")
        assignment, = engine.prepare_wave(run, "FEAT-002", "WAVE-001")
        from workflow_objectives import session_hash
        from workflow_worker_results import ingest_result
        args = (run, "FEAT-002", "WAVE-001", "TASK-001")
        native = "synthetic-peer-test-worker"
        engine.arm_task(*args, assignment["assignment_digest"])
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        f.result_write(assignment)
        termination = run / "execution/FEAT-002/terminations/peer.json"
        write(termination, {"schema": "workflow/worker-termination-v1",
            "assignment_digest": assignment["assignment_digest"], "worker_session_hash": session_hash(native),
            "observer_session_hash": session_hash("deterministic-coordinator"), "status": "terminated",
            "native_handle": "synthetic-peer-handle", "observation": "Synthetic native exit, not live proof."})
        received = ingest_result(*args, f.result_payload(assignment, "blocked"), termination,
                                 "deterministic-coordinator")
        result = Path(received["receipt_path"])
        _, classification, dispatch = test_dispatch(run, "FEAT-002", assignment, result,
                                                      "deterministic-coordinator")
        args = (run, "FEAT-002", classification["classification_id"], dispatch["dispatch_id"],
                [termination], ["tests/peer.txt"], "deterministic-coordinator")
        peer = run / "unresolved-queue/executions/FEAT-001.json"
        original = read(peer)
        target = engine.coordinator_path(run, "FEAT-002")
        before = target.read_bytes()
        for altered in (None, {**original, "unexpected": True}):
            if altered is None:
                peer.unlink()
            else:
                write(peer, altered)
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                revision.prepare_test_revision(*args)
            self.assertEqual(target.read_bytes(), before)
            write(peer, original)
        preserved = {p: p.read_bytes() for p in (run / "execution/FEAT-001").rglob("*.json")}
        prepared = revision.prepare_test_revision(*args)
        pending = target.read_bytes()
        live_peer = run / "execution/FEAT-002/waves/WAVE-999.json"
        write(live_peer, {"active_task_ids": ["TASK-001"]})
        with self.assertRaisesRegex(engine.ExecutionError, "task claim wave inventory differs from its coordinator") as denied:
            revision.prepare_test_revision(*args)
        self.assertEqual(denied.exception.code, "RECOVERY_REQUIRED")
        self.assertEqual(target.read_bytes(), pending)
        live_peer.unlink()
        self.assertEqual(revision.prepare_test_revision(*args), prepared)
        self.assertEqual({p: p.read_bytes() for p in preserved}, preserved)
        self.assertEqual(continuation.verify_deferred(run, "FEAT-001"), deferred)


class SelectedPrelaunchTestRevisionTests(unittest.TestCase):
    def test_cli_adopts_test_helpers_after_completed_prelaunch_first_claim(self):
        from test_workflow_prelaunch import PrelaunchTests
        from test_workflow_fixture import seed_readiness
        from workflow_objectives import session_hash
        import workflow_prelaunch as prelaunch
        import workflow_transition as cli
        case = PrelaunchTests()
        self.addCleanup(case.doCleanups)
        seal_tdd = engine.seal_tdd_base

        def baseline(run, execution, message):
            integration = Path(engine._load_coordinator(run, execution)["integration_worktree"])
            (integration / "tests").mkdir(exist_ok=True)
            (integration / "tests/revision.txt").write_text("frozen oracle\n")
            return seal_tdd(run, execution, message)

        with mock.patch.object(engine, "seal_tdd_base", side_effect=baseline):
            fx = case.fixture()
        f, status, owner, old, args = fx
        records = case.records(fx)
        _, first_dispatch = case.dispatch(fx, records)
        original_path = engine.assignment_path(*args)
        original = original_path.read_bytes()
        adopted = prelaunch.authorize(*args, records[2], f.session)
        assignment_path = engine.assignment_path(*args)
        assignment = read(assignment_path)
        selected = assignment_path.read_bytes()
        from workflow_phase import current
        state = current(f.run_dir, "FEAT-001")
        state["fingerprint_ids"] = ["basis:sha256:" + adopted["basis_sha256"] if v.startswith("basis:") else v
                                    for v in state["fingerprint_ids"]]
        phase_checkpoint(f.run_dir, state, session=f.session)
        seed_readiness(f.run_dir, "FEAT-001", f.plan, session=f.session)
        status.refresh_native(f, 1)
        native = "synthetic-prelaunch-then-test"
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        owner.complete_remediation(f.run_dir, "FEAT-001", first_dispatch["dispatch_id"],
                                   "succeeded", "evidence/prelaunch.json")
        result, termination, _ = f.result_ingest(assignment, "blocked")
        _, classification, dispatch = test_dispatch(f.run_dir, "FEAT-001", assignment, result, f.session,
            independent="The frozen oracle defect was observed after the prelaunch helper repair completed.")
        coordinator = engine._load_coordinator(f.run_dir, "FEAT-001")
        old_basis = read(f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"))
        identities = dict(old_basis["identities"])
        key = str(Path(revision.__file__))
        identities[key] = "e" * 64
        path = f.run_dir / "context/selected-test-helper.json"
        write(path, {"schema": support.REVIEW, "old_basis_sha256": assignment["basis_sha256"],
            "old_assignment_digest": assignment["assignment_digest"],
            "worker_result_receipt_sha256": read(result)["receipt_sha256"],
            "candidate_sha256": digest(support._candidate(coordinator, assignment)),
            "files": {key: {"before": old_basis["identities"][key], "after": identities[key]}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "synthetic selected-assignment regression", "outcome": "passed"}]})
        argv = ["workflow_transition.py", "prepare-test-revision", "--run-dir", str(f.run_dir),
                "--execution", "FEAT-001", "--classification-id", classification["classification_id"],
                "--dispatch-id", dispatch["dispatch_id"], "--termination", str(termination),
                "--file", "tests/revision.txt", "--helper-review", str(path)]
        pointer = f.run_dir / "objective-impact/execution/FEAT-001.json"
        preserved = {p: p.read_bytes() for p in (pointer, result, termination)}
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            captured = io.StringIO()
            with mock.patch("sys.argv", argv), contextlib.redirect_stdout(captured):
                self.assertEqual(cli.main(), 0)
            displayed = json.loads(captured.getvalue())["result"]
            prepared = revision.observe_pending_revision(f.run_dir, "FEAT-001")
            self.assertEqual(displayed["sha256"], prepared["sha256"])
            self.assertEqual(prepared["helper_adoption"]["assignment_digest"], assignment["assignment_digest"])
            self.assertNotEqual(assignment["assignment_digest"], old["assignment_digest"])
            test_file = Path(coordinator["integration_worktree"]) / "tests/revision.txt"
            test_file.write_text("corrected frozen oracle\n")
            review = f.run_dir / "evidence/selected-test-review.json"
            write(review, {"schema": "workflow/test-revision-review-v1", "prepare_sha256": prepared["sha256"],
                "files": {"tests/revision.txt": {"before": prepared["test_files"]["tests/revision.txt"],
                    "after": {"mode": "100644", "sha256": engine.sha256_bytes(test_file.read_bytes())}}},
                "criteria_unchanged": True, "reason": "Only the frozen oracle error is corrected."})
            worker_change = Path(assignment["worktree"]) / "job1.txt"
            self.assertFalse(worker_change.exists())
            worker_change.write_text("unreviewed retained change\n")
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                revision.seal_test_revision(f.run_dir, "FEAT-001", dispatch["dispatch_id"], review,
                                            "test: preserve selected provenance", f.session)
            worker_change.unlink()
            sealed = revision.seal_test_revision(f.run_dir, "FEAT-001", dispatch["dispatch_id"], review,
                                                 "test: preserve selected provenance", f.session)
            self.assertEqual(revision.seal_test_revision(f.run_dir, "FEAT-001", dispatch["dispatch_id"], review,
                             "test: preserve selected provenance", f.session), sealed)
        self.assertEqual(original_path.read_bytes(), original)
        self.assertEqual(assignment_path.read_bytes(), selected)
        self.assertEqual({p: p.read_bytes() for p in preserved}, preserved)
        self.assertEqual(read(engine.task_path(*args))["attempt"], 1)


if __name__ == "__main__":
    unittest.main()
