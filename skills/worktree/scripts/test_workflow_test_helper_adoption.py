"""Real-Git helper activation with stopped mixed waves; native facts are fixtures."""

from pathlib import Path
import unittest
from unittest import mock

import test_workflow_baseline_revision as baseline_fixtures
import workflow_execution as engine
import workflow_impact as impact
import workflow_objectives as objectives
import workflow_reconcile as reconcile
import workflow_revision as revision
import workflow_support_revision as support
from workflow_state import WorkflowError, read, write, digest


class TestHelperAdoptionTests(unittest.TestCase):
    include_future_graph = False
    selected_test_file = "tests/test_helper_activation.txt"

    def setUp(self):
        b = self.base = baseline_fixtures.BaselineRevisionTests(
            "test_same_tasks_preserve_history_and_recover_original_acceptance_then_helper"
            if self.include_future_graph else "test_preflight_and_review_drift_reject_without_git_or_owner_effects")
        self.addCleanup(b.doCleanups)
        initial_seal = engine.seal_tdd_base

        def test_input(run, execution, message):
            integration = Path(engine._load_coordinator(run, execution)["integration_worktree"])
            (integration / self.selected_test_file).write_text("Original synthetic test fixture.\n")
            return initial_seal(run, execution, message)

        with mock.patch.object(engine, "seal_tdd_base", side_effect=test_input):
            b.setUp()
        prepared = b.prepare()
        b.review(prepared)
        b.seal()
        self.run, self.f, self.owner = b.run, b.f, b.owner
        self.receipts, self.terminations = {}, {}
        from workflow_task_acceptance import produce

        def recover(execution, task, session, termination):
            assignment = read(engine.assignment_path(self.run, execution, "WAVE-001", task))
            reconcile.authorize_recovery(self.run, execution, "WAVE-001", task, termination,
                                         self.f.session, objectives.session_hash(session))
            engine.recover_task(self.run, execution, "WAVE-001", task, session,
                                Path(assignment["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
            return assignment

        def admit(assignment, session):
            key = (assignment["execution_id"], assignment["task_id"])
            self.assertEqual(produce(engine.assignment_path(self.run, key[0], "WAVE-001", key[1]),
                                     session)["outcome"], "passed")
            receipt, termination = self.ingest(assignment)
            engine.finish_task(self.run, key[0], "WAVE-001", key[1], receipt,
                "test: exact admitted fixture", termination=termination, session_identity=self.f.session)
            engine.admit_task(self.run, key[0], "WAVE-001", key[1], termination)
            self.receipts[key], self.terminations[key] = receipt, termination

        profile = recover("FEAT-001", "TASK-002", "fresh-profile", b.profile[3])
        admit(profile, "fresh-profile")
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            self.owner.complete_remediation(self.run, "FEAT-001", b.dispatch["dispatch_id"],
                                            "succeeded", "evidence/fixture-baseline-original-acceptance")
        cache = recover("FEAT-001", "TASK-001", "fresh-cohort", b.helper.records[("FEAT-001", "TASK-001")][3])
        heartbeat = engine.heartbeat_task(self.run, "FEAT-001", "WAVE-001", "TASK-001",
            cache["assignment_digest"], "implementing", "fresh-cohort", Path(cache["scope_cwd"]))
        dispatch, qualified = b.qualify_heartbeat(cache, heartbeat)
        receipt, termination = self.ingest(cache, "blocked")
        self.receipts[("FEAT-001", "TASK-001")], self.terminations[("FEAT-001", "TASK-001")] = receipt, termination
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            self.owner.complete_remediation(self.run, "FEAT-001", dispatch, "succeeded", qualified["qualification_path"])
        b.recover_covered_peer(dispatch, qualified)
        peer = read(engine.assignment_path(self.run, "FEAT-002", "WAVE-001", "TASK-002"))
        receipt, termination = self.ingest(peer, "blocked")
        self.receipts[("FEAT-002", "TASK-002")], self.terminations[("FEAT-002", "TASK-002")] = receipt, termination
        server = recover("FEAT-002", "TASK-001", "fresh-server", b.helper.records[("FEAT-002", "TASK-001")][3])
        admit(server, "fresh-server")
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            self.owner.complete_remediation(self.run, "FEAT-002", b.helper.authorities["FEAT-002"]["dispatch_id"],
                                            "succeeded", "evidence/fixture-server-original-acceptance")

        self.classifications, self.dispatches = {}, {}
        for execution, task, error in (("FEAT-001", "TASK-001", "fixture-loop"),
                                       ("FEAT-002", "TASK-002", "fixture-timeout")):
            self.classifications[execution], self.dispatches[execution] = self.classify(execution, task, error)
        self.classification, self.dispatch = self.classifications["FEAT-001"], self.dispatches["FEAT-001"]
        self.assignment = cache
        self.coordinator = engine._load_coordinator(self.run, "FEAT-001")
        self.old = read(self.run / "bases/FEAT-001" / (cache["basis_sha256"] + ".json"))
        changed = str(Path(support.__file__).with_name("workflow_revision.py"))
        identities = {**b.helper.identities, changed: "d" * 64}
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        self.reviews = {}
        for execution, assignment in (("FEAT-001", cache), ("FEAT-002", peer)):
            old = read(self.run / "bases" / execution / (assignment["basis_sha256"] + ".json"))
            review = self.run / "context" / (execution + "-test-helper-review.json")
            write(review, {"schema": support.REVIEW, "old_basis_sha256": assignment["basis_sha256"],
                "old_assignment_digest": assignment["assignment_digest"],
                "worker_result_receipt_sha256": read(self.receipts[(execution, assignment["task_id"])])["receipt_sha256"],
                "candidate_sha256": digest(support._candidate(engine._load_coordinator(self.run, execution), assignment)),
                "files": {changed: {"before": old["identities"][changed], "after": identities[changed]}},
                "code_review": "passed", "security_review": "passed",
                "checks": [{"command": "synthetic stopped mixed-wave regression", "outcome": "passed"}]})
            self.reviews[execution] = review
        self.review_path = self.reviews["FEAT-001"]
        self.controls = {path: path.read_bytes() for path in b.control_paths}

    def classify(self, execution, task, error):
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="TEST_DEFECT", component="frozen test driver",
            operation="run original frozen acceptance", error_class=error,
            source_boundary="test-only fixture execution",
            independent="Exact frozen fixture defect is independent of the completed helper repair.")
        for name in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(name)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            event = self.owner.capture_worker_failure(self.run, execution, "WAVE-001", task,
                read(self.receipts[(execution, task)])["receipt_sha256"], payload)["event"]
            classification = self.owner.classify_failure(self.run, execution, event["event_id"])["classification"]
            dispatch = self.owner.begin_remediation(self.run, execution, classification["classification_id"],
                "localized", "Correct the classified frozen test fixture, retaining accepted behavior.",
                "evidence/test-fixture-proof.json")["attempt"]
        return classification, dispatch

    def ingest(self, assignment, status="implemented"):
        from workflow_worker_results import ingest_result
        execution, wave, task = (assignment[k] for k in ("execution_id", "wave_id", "task_id"))
        state = read(engine.task_path(self.run, execution, wave, task))
        termination = self.run / "execution" / execution / "terminations" / (task + "-attempt2.json")
        write(termination, {"schema": "workflow/worker-termination-v1",
            "assignment_digest": assignment["assignment_digest"], "worker_session_hash": state["worker_session_hash"],
            "observer_session_hash": objectives.session_hash(self.f.session), "status": "terminated",
            "native_handle": "synthetic-adoption-fixture", "observation": "Synthetic stopped fixture; not native proof"})
        result = ingest_result(self.run, execution, wave, task, self.f.result_payload(assignment, status),
                               termination, self.f.session)
        return Path(result["receipt_path"]), termination

    def prepare(self, execution="FEAT-001"):
        return revision.prepare_test_revision(self.run, execution, self.classifications[execution]["classification_id"],
            self.dispatches[execution]["dispatch_id"], [self.terminations[(execution, task)] for task in ("TASK-001", "TASK-002")],
            [self.selected_test_file], self.f.session, helper_review=self.reviews[execution])

    def seal(self, prepared):
        execution = prepared["execution_id"]
        path = Path(engine._load_coordinator(self.run, execution)["integration_worktree"]) / self.selected_test_file
        correction = b"\n# Corrected synthetic test-only fixture.\n"
        if not path.read_bytes().endswith(correction):
            path.write_bytes(path.read_bytes() + correction)
        review = self.run / "evidence" / (execution + "-test-helper-revision-review.json")
        write(review, {"schema": "workflow/test-revision-review-v1", "prepare_sha256": prepared["sha256"],
            "files": {self.selected_test_file: {"before": prepared["test_files"][self.selected_test_file],
                "after": {"mode": "100644", "sha256": engine.sha256_bytes(path.read_bytes())}}},
            "criteria_unchanged": True, "reason": "Synthetic test-only fixture correction; original criteria retained."})
        return revision.seal_test_revision(self.run, execution, self.dispatches[execution]["dispatch_id"], review,
                                           "test: correct the classified fixture", self.f.session)

    def test_stopped_mixed_waves_prepare_preserves_history_and_peer_ownership(self):
        original = {path: path.read_bytes() for path in self.receipts.values()}
        original.update({path: path.read_bytes() for path in (self.run / "execution").glob("*/admissions/*.json")})
        peer = engine.wave_path(self.run, "FEAT-002", "WAVE-001")
        peer_bytes = peer.read_bytes()
        original_wave = read(engine.wave_path(self.run, "FEAT-001", "WAVE-001"))
        save = revision.write
        cut = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-002")

        def interrupt(path, value, **kwargs):
            save(path, value, **kwargs)
            if path == cut and value.get("status") == "superseded":
                raise RuntimeError("exact admitted task-before-wave cut")

        with mock.patch.object(revision, "write", side_effect=interrupt), self.assertRaisesRegex(RuntimeError, "task-before-wave"):
            self.prepare()
        self.assertEqual(read(engine.wave_path(self.run, "FEAT-001", "WAVE-001")), original_wave)
        candidate = Path(self.assignment["worktree"]) / self.assignment["write_claims"][0]["path"]
        before = candidate.read_bytes()
        candidate.write_bytes(before + b"# changed after interrupted retirement\n")
        with self.assertRaises((engine.ExecutionError, WorkflowError)):
            self.prepare()
        candidate.write_bytes(before)
        prepared = self.prepare()
        self.assertEqual(self.prepare(), prepared)
        self.assertEqual(revision.observe_pending_revision(self.run, "FEAT-001"), prepared)
        self.assertEqual(peer.read_bytes(), peer_bytes)
        self.assertEqual(original, {path: path.read_bytes() for path in original})
        self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})
        self.assertEqual(read(engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001"))["attempt"], 2)
        git = revision._git

        def commit_cut(integration, *arguments):
            result = git(integration, *arguments)
            if arguments[0] == "commit":
                raise RuntimeError("exact commit-before-sealed cut")
            return result

        with mock.patch.object(revision, "_git", side_effect=commit_cut), self.assertRaisesRegex(RuntimeError, "commit-before-sealed"):
            self.seal(prepared)
        committed = engine.head(self.base.integration)
        sealed = self.seal(prepared)
        self.assertEqual(self.seal(prepared), sealed)
        self.assertEqual(engine.head(self.base.integration), committed)
        other = self.prepare("FEAT-002")
        self.assertEqual(self.prepare("FEAT-002"), other)
        other_sealed = self.seal(other)
        self.assertEqual(self.seal(other), other_sealed)
        self.assertEqual(original, {path: path.read_bytes() for path in original})
        self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})
        for execution in self.dispatches:
            self.assertIsNone(engine._load_coordinator(self.run, execution)["active_wave"])
            self.assertEqual(read(engine.wave_path(self.run, execution, "WAVE-001"))["status"], "superseded")

    def test_unproven_admission_candidate_native_lease_and_basis_drift_have_no_effects(self):
        intent = revision._directory(self.run, "FEAT-001", self.dispatch["dispatch_id"], "test") / "prepare.json"
        peers = {task: read(engine.assignment_path(self.run, "FEAT-002", "WAVE-001", task))
                 for task in ("TASK-001", "TASK-002")}
        inputs = [
            (self.run / "execution/FEAT-001/admissions/TASK-002.json", b"{}\n"),
            (self.terminations[("FEAT-002", "TASK-002")], b"{}\n"),
            (Path(self.assignment["worktree"]) / self.assignment["write_claims"][0]["path"], b"drift\n"),
            (Path(self.coordinator["plan_path"]), Path(self.coordinator["plan_path"]).read_bytes() + b"\nDrift\n"),
        ]
        for path, changed in inputs:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.write_bytes(changed)
                try:
                    with self.assertRaises((engine.ExecutionError, WorkflowError)):
                        self.prepare()
                    self.assertFalse(intent.exists())
                finally:
                    path.write_bytes(original)
        import workflow_resources as resources
        state = read(engine.task_path(self.run, "FEAT-002", "WAVE-001", "TASK-002"))
        home = self.run.parents[2]
        lease = resources._path(home, "peer-test")
        write(lease, resources._lease(peers["TASK-002"], state, "peer-test"))
        try:
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                self.prepare()
            self.assertFalse(intent.exists())
        finally:
            lease.unlink()
        from workflow_native_launch import reserve, _path
        identity = objectives.session_hash("unclaimed-fresh-fixture")
        reserve(self.run, peers["TASK-002"], identity, recovery_attempt=3)
        try:
            with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "unclaimed native"):
                self.prepare()
            self.assertFalse(intent.exists())
            native = _path(self.run, identity)
            observation = self.run / "execution/FEAT-002/terminations/prestart-fixture.json"
            for observer in (None, "f" * 64):
                with self.subTest(observer=observer):
                    value = {"schema": "workflow/worker-termination-v1",
                        "assignment_digest": peers["TASK-002"]["assignment_digest"],
                        "worker_session_hash": identity, "status": "terminated", "native_handle": "fixture",
                        "observation": "Synthetic invalid retirement observer", "observer_session_hash": observer}
                    write(observation, value)
                    write(native.with_suffix(".retired.json"), {"reservation_sha256": digest(read(native)),
                        "termination_path": str(observation), "termination_sha256": digest(value)})
                    with self.assertRaisesRegex((engine.ExecutionError, WorkflowError), "retired native reservation"):
                        self.prepare()
                    self.assertFalse(intent.exists())
        finally:
            _path(self.run, identity).unlink()
            _path(self.run, identity).with_suffix(".retired.json").unlink(missing_ok=True)
            (self.run / "execution/FEAT-002/terminations/prestart-fixture.json").unlink(missing_ok=True)
        self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})


if __name__ == "__main__":
    unittest.main()
