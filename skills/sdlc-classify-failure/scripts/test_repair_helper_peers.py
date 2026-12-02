"""Pure and private-state peer proof regressions; no native or Git workload.

The real-Git cohort suite owns end-to-end admission and recovery qualification.
"""
import copy
from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_repair_control as fixtures

owner = fixtures.repair_control
owner._workflow_engine()
import repair_helper_peers as peers  # noqa: E402
import workflow_execution as engine  # noqa: E402
from workflow_state import digest, read, write  # noqa: E402


class HelperPeerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="helper-peer-proof-")
        self.addCleanup(self.temporary.cleanup)
        self.run = Path(self.temporary.name).resolve() / "run"
        self.helper = str(Path(engine.__file__))
        self.delta = {self.helper: {"before": "a" * 64, "after": "b" * 64}}
        self.assignment = {"run_dir": str(self.run), "execution_id": "FEAT-002", "wave_id": "WAVE-001",
                           "task_id": "TASK-002", "assignment_digest": "c" * 64, "basis_sha256": "d" * 64}
        self.state = {"status": "running", "attempt": 2, "worker_session_hash": "e" * 64,
                      "heartbeat_sequence": 2, "heartbeat_phase": "implementing",
                      "last_heartbeat_at": "2026-11-28T17:00:00Z", "last_heartbeat_clock": {"fixture": "clock"}}
        self.result = {"status": "ACTIVE", "assignment_digest": self.assignment["assignment_digest"],
                       "worker_session_hash": self.state["worker_session_hash"], "attempt": 2,
                       "operation": {k: self.assignment[k] for k in ("execution_id", "wave_id", "task_id")},
                       "heartbeat_sequence": 2, "heartbeat_phase": "implementing",
                       "observed_at": self.state["last_heartbeat_at"], "clock": self.state["last_heartbeat_clock"]}
        self.command = [str(Path(engine.__file__).with_name("workflow_transition.py")), "task-heartbeat",
                        "--run-dir", str(self.run), "--execution", "FEAT-002", "--wave", "WAVE-001",
                        "--task", "TASK-002", "--assignment-digest", self.assignment["assignment_digest"],
                        "--phase", "implementing"]
        self.entry = {"boundary": "worker-heartbeat", "helpers": [self.helper]}
        self.observation = {"schema": peers.OBSERVATION, "boundary": "worker-heartbeat",
                            "native_call_id": "synthetic-fixture-call", "command": self.command,
                            "assignment_digest": self.assignment["assignment_digest"], "attempt": 2,
                            "native_session_sha256": self.state["worker_session_hash"], "result": self.result}
        failure = fixtures.failure_payload(proposed="VALIDATION_DEFECT", cause_status="proven")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            failure.pop(key)
        self.peer = {"execution_id": "FEAT-002", "wave_id": "WAVE-001", "task_id": "TASK-002",
                     "worker_result_receipt_sha256": "f" * 64, "boundary": "worker-heartbeat", "helpers": [self.helper],
                     "source_qualification_ids": ["1" * 64], "failure": failure, "diagnosis": None}
        self.context = {"cohort_id": "2" * 64, "revision_id": "3" * 64,
                        "selected_revision": {"kind": "stopped-cohort", "revision_id": "3" * 64, "receipt_sha256": "8" * 64},
                        "assignment_digest": self.assignment["assignment_digest"], "old_assignment_digest": "4" * 64,
                        "basis_sha256": self.assignment["basis_sha256"], "old_basis_sha256": "5" * 64,
                        "worker_result_receipt_sha256": "f" * 64}
        self.fp = {"basis": "sha256:" + "d" * 64, "plan": "sha256:" + "6" * 64}

    def operation(self, observation=None, entry=None):
        return peers._operation(owner, self.run, entry or self.entry, observation or self.observation,
                                self.assignment, self.state, self.delta)

    def classification(self, peer=None):
        return peers._peer_classification(owner, peer or self.peer, self.context, self.fp, "a" * 40)

    def test_heartbeat_requires_exact_command_session_and_authoritative_transition(self):
        self.assertEqual(self.operation()["helper_delta"], self.delta)
        for changed in ({"native_session_sha256": "9" * 64}, {"attempt": 1}, {"native_call_id": ""},
                        {"command": ["source-unit-test-only"]}, {"boundary": "task-acceptance-intake"}):
            with self.subTest(changed=changed), self.assertRaises(owner.RepairControlError):
                self.operation({**self.observation, **changed})
        for changed in ({"heartbeat_sequence": 1}, {"status": "failed"}, {"clock": {"fixture": "foreign"}}):
            with self.subTest(changed=changed), self.assertRaises(owner.RepairControlError):
                self.operation({**self.observation, "result": {**self.result, **changed}})

    def test_failed_product_criterion_proves_only_intake_and_remains_failed(self):
        import workflow_task_acceptance as acceptance
        operation = "7" * 32
        key = acceptance._task_key(self.assignment, 2)
        target = {**{name: self.assignment[name] for name in (
            "assignment_digest", "basis_sha256", "execution_id", "wave_id", "task_id")}, "attempt": 2, "key": key}
        value = {"schema": acceptance.RECEIPT, "operation": operation, "target": target, "observations": [], "outcome": "failed"}
        root = acceptance._root(self.run)
        write(root / "operations" / (operation + ".json"), {
            "status": "running", "target": target, "indices": ["tasks/" + key + ".json"],
        })
        path = acceptance._publish(root, operation, value)
        write(root / "tasks" / (key + ".json"), {"path": str(path), "sha256": acceptance.digest(value)})
        assigned = engine.execution_dir(self.run, "FEAT-002") / "assignments/WAVE-001/TASK-002.json"
        write(assigned, self.assignment)
        native = {**self.observation, "boundary": "task-acceptance-intake",
                  "command": [self.command[0], "task-accept", "--assignment", str(assigned)],
                  "result": {"receipt_path": str(path), "outcome": "failed"}}
        result = self.operation(native, {**self.entry, "boundary": "task-acceptance-intake"})
        self.assertEqual(result["qualification_outcome"], "intake_succeeded")
        self.assertEqual(result["acceptance_outcome"], "failed")
        self.assertEqual(read(path), value)
        self.assertEqual(read(root / "operations" / (operation + ".json"))["status"], "verified")

    def test_peer_classification_is_canonical_without_control_or_dispatch_writes(self):
        with mock.patch.object(owner, "_load_control", side_effect=AssertionError("pure classifier read mutable control")):
            event, diagnosis, classification = self.classification()
        self.assertEqual(owner.build_failure_event(event), event)
        self.assertIsNone(diagnosis)
        self.assertEqual(classification, owner._classification_from(event, None))
        self.assertEqual(event["execution_id"], "FEAT-002")
        for changed in ({"cause_status": "unknown"}, {"proposed_classification": "IMPLEMENTATION_DEFECT"}, {"execution_id": "FEAT-001"}):
            with self.subTest(changed=changed), self.assertRaises(owner.RepairControlError):
                self.classification({**self.peer, "failure": {**self.peer["failure"], **changed}})
        self.assertFalse((self.run / "repairs").exists())

    def member_fixture(self):
        old = {**self.assignment, "assignment_digest": self.context["old_assignment_digest"], "basis_sha256": self.context["old_basis_sha256"]}
        receipt = {"cohort_id": self.context["cohort_id"], **self.context["selected_revision"],
                   "blocked_receipt_sha256": "f" * 64, "candidate": {"fixture": "unchanged"},
                   "prior_state": {"fixture": "prior"}, "termination_sha256": "a" * 64, "review": {"files": self.delta}}
        event, diagnosis, classification = self.classification()
        member = {"review": self.peer, "context": self.context, "fingerprints": self.fp, "integration_commit": "a" * 40,
                  "candidate_sha256": digest(receipt["candidate"]), "prior_state_sha256": digest(receipt["prior_state"]),
                  "termination_sha256": receipt["termination_sha256"], "event": event,
                  "diagnosis": diagnosis, "classification": classification}
        return old, receipt, member

    def test_same_issue_never_waives_cohort_boundary_or_helper_identity(self):
        old, receipt, member = self.member_fixture()
        qualified = {"source": {"cohort_id": self.context["cohort_id"]},
                     "operations": [{"boundary": "worker-heartbeat", "helper_delta": self.delta}]}
        with mock.patch.object(peers, "_cohort_member", return_value=(receipt, old, self.assignment, {})):
            peers._verify_member(owner, self.run, member, {"1" * 64: (qualified, member["event"], {})})
            wrong_cohort = copy.deepcopy(qualified)
            wrong_cohort["source"]["cohort_id"] = "9" * 64
            wrong_boundary = copy.deepcopy(qualified)
            wrong_boundary["operations"][0]["boundary"] = "task-acceptance-intake"
            wrong_helper = copy.deepcopy(qualified)
            wrong_helper["operations"][0]["helper_delta"][self.helper]["after"] = "0" * 64
            for changed in (wrong_cohort, wrong_boundary, wrong_helper):
                with self.subTest(changed=changed), self.assertRaises(owner.RepairControlError):
                    peers._verify_member(owner, self.run, member, {"1" * 64: (changed, member["event"], {})})

    def test_completion_intent_is_denied_until_control_commits_and_history_is_retained(self):
        dispatch = "b" * 64
        reference = "repairs/FEAT-001/helper-qualifications/" + dispatch + ".json"
        original = {"dispatch_id": dispatch, "ordinal": 2, "classification_id": "c" * 64,
                    "status": "dispatched", "result": None, "verification_reference": None}
        write(owner._repair_root(self.run, "FEAT-001") / "dispatches" / (dispatch + ".json"), original)
        completion = {"schema": "agentic-sdlc/repair-completion-v1", "execution_id": "FEAT-001", "dispatch_id": dispatch,
                      "result": "succeeded", "verification_reference": reference, "active_seconds_delta": 0}
        completion["sha256"] = owner._digest(completion)
        write(owner._repair_root(self.run, "FEAT-001") / "completions" / (dispatch + ".json"), completion)
        source = {"execution_id": "FEAT-001", "dispatch_id": dispatch, "qualification_id": "1" * 64,
                  "completion_sha256": completion["sha256"]}
        unfinished = {"active_blocker": {"attempts": [original]}, "resumptions": {}}
        succeeded = {**original, "status": "completed", "result": "succeeded", "verification_reference": reference}
        committed = {"active_blocker": {"attempts": [succeeded]}, "resumptions": {}}
        with mock.patch.object(peers, "_verify_qualification", return_value=({"qualification_id": "1" * 64}, {})):
            with mock.patch.object(owner, "_load_control", return_value=unfinished), self.assertRaisesRegex(owner.RepairControlError, "not committed"):
                peers._completed_source(owner, self.run, source)
            with mock.patch.object(owner, "_load_control", return_value=committed):
                value, event, proof = peers._completed_source(owner, self.run, source)
            self.assertEqual(proof["attempt"]["ordinal"], 2)
            with mock.patch.object(owner, "_load_control", side_effect=AssertionError("historical proof reopened current control")):
                self.assertEqual(peers._completed_source(owner, self.run, source, admitted=proof), (value, event, proof))
            changed = {**proof, "attempt": {**proof["attempt"], "ordinal": 3}}
            with self.assertRaises(owner.RepairControlError):
                peers._completed_source(owner, self.run, source, admitted=changed)

    def test_absent_coverage_is_not_recovery_authority(self):
        self.assertIsNone(peers.authority(owner, self.run, "FEAT-002", "f" * 64, "a" * 40))

    def baseline_fixture(self):
        old, receipt, member = self.member_fixture()
        prior = {"schema": engine.TASK_SCHEMA, "status": "running", "attempt": 1,
                 "worker_session_hash": "6" * 64, "worker_session_hash_history": ["6" * 64],
                 "finish_intent": None, "dispatched_clock": None, "worker_started_clock": None,
                 "last_heartbeat_clock": None, "dispatched_at": "2026-11-28T17:00:00Z",
                 "worker_started_at": "2026-11-28T17:00:00Z", "last_heartbeat_at": "2026-11-28T17:00:00Z",
                 "heartbeat_sequence": 1, "heartbeat_phase": "implementing"}
        receipt.update(prior_state=prior, coordinator_session_hash="0" * 64,
                       termination_path=str(self.run / "execution/FEAT-002/terminations/fixture.json"))
        selected = {**receipt, "kind": "stopped-baseline", "revision_id": "9" * 64, "receipt_sha256": "a" * 64,
                    "selected_prior_state": {**prior, "status": "helper_revision_pending"},
                    "candidate": {"fixture": "exact baseline projection"}}
        assignment = {**self.assignment, "base_head": "b" * 40, "assignment_digest": "7" * 64}
        member.update(context=peers._context(receipt, old, assignment, selected),
                      prior_state_sha256=digest(prior), candidate_sha256=digest(selected["candidate"]))
        return old, receipt, member, selected, assignment

    def test_baseline_selection_preserves_exact_original_cohort_and_new_assignment(self):
        import workflow_baseline_revision as baseline
        old, receipt, _member, selected, assignment = self.baseline_fixture()
        context = {"receipt": receipt, "old_assignment": old, "cohort_id": receipt["cohort_id"]}
        selector = peers._selection(selected)
        with mock.patch.object(baseline, "revision", return_value=(selected, old, assignment)), \
                mock.patch.object(baseline, "cohort_context", return_value=context) as ancestor, \
                mock.patch.object(peers, "_cohort_member", return_value=(receipt, old, self.assignment, {})):
            self.assertEqual(peers._selected_member(owner, self.run, "FEAT-002", selector),
                             (receipt, old, assignment, selected))
            ancestor.assert_called_with(self.run, selected, old, assignment)
            for changed in ({**selector, "kind": "another-revision"}, {**selector, "receipt_sha256": "b" * 64}):
                with self.subTest(changed=changed), self.assertRaises(owner.RepairControlError):
                    peers._selected_member(owner, self.run, "FEAT-002", changed)
            ancestor.return_value = {**context, "cohort_id": "c" * 64}
            with self.assertRaisesRegex(owner.RepairControlError, "original cohort lineage"):
                peers._selected_member(owner, self.run, "FEAT-002", selector)

    def test_baseline_authority_binds_selected_pointer_and_exact_recovered_approval(self):
        import workflow_support_revision as support
        from workflow_reconcile import recovery_path
        old, receipt, member, selected, assignment = self.baseline_fixture()
        value = {"coverage_id": "b" * 64, "sha256": "c" * 64, "cohort_id": receipt["cohort_id"],
                 "coordinator_session_sha256": "0" * 64, "members": [member], "sources": []}
        write(peers._index(owner, self.run, "FEAT-002", "f" * 64), peers._index_value(value, member))
        key = "FEAT-002", "WAVE-001", "TASK-002"
        write(support._pointer(self.run, *key), peers._selected_pointer(selected))
        write(self.run / "objective-impact/execution/FEAT-002.json", {
            "schema": "workflow/execution-basis-pointer-v2",
            "path": "bases/FEAT-002/" + assignment["basis_sha256"] + ".json", "sha256": assignment["basis_sha256"]})
        write(engine.task_path(self.run, *key), peers._pending_state(selected))
        with mock.patch.object(peers, "_load_coverage", return_value=(value, {})), \
                mock.patch.object(peers, "_selected_member", return_value=(receipt, old, assignment, selected)), \
                mock.patch("workflow_objectives._current_run", return_value={"coordinator_session_sha256": "0" * 64}):
            authority = peers.authority(owner, self.run, key[0], "f" * 64, "a" * 40)
            self.assertEqual(authority["assignment_digest"], assignment["assignment_digest"])
            self.assertEqual(authority["revision_id"], receipt["revision_id"])
            state = {**receipt["prior_state"], "attempt": 2, "worker_session_hash": "e" * 64,
                     "worker_session_hash_history": ["6" * 64, "e" * 64]}
            write(engine.task_path(self.run, *key), state)
            approval = {"repair_authority": authority, "assignment_digest": assignment["assignment_digest"],
                        "attempt": 1, "next_worker_session_hash": "e" * 64, "prior_worker_session_hash": "6" * 64,
                        "coordinator_session_hash": "0" * 64, "worker_result_receipt_sha256": "f" * 64,
                        "termination_path": receipt["termination_path"], "termination_sha256": receipt["termination_sha256"]}
            approval_path = recovery_path(self.run, key[0], key[2], 1, "0" * 64)
            write(approval_path, approval)
            self.assertEqual(peers.authority(owner, self.run, key[0], "f" * 64, "a" * 40), authority)
            source = {"state": state, "approval": {"path": str(approval_path.relative_to(self.run)), "sha256": digest(approval)},
                      "recovery_authority": authority}
            self.assertEqual(peers._source_state(owner, self.run, source, receipt, assignment), state)
            with self.assertRaises(owner.RepairControlError):
                peers._source_state(owner, self.run, source, receipt, self.assignment)
            write(approval_path, {**approval, "assignment_digest": self.assignment["assignment_digest"]})
            with self.assertRaises(owner.RepairControlError):
                peers.authority(owner, self.run, key[0], "f" * 64, "a" * 40)
            write(approval_path, approval)
            write(engine.task_path(self.run, *key), {**state, "last_heartbeat_clock": {"malformed": True}})
            with self.assertRaises(engine.ExecutionError):
                peers.authority(owner, self.run, key[0], "f" * 64, "a" * 40)
            write(engine.task_path(self.run, *key), peers._pending_state(selected))
            write(support._pointer(self.run, *key), peers._selected_pointer(receipt))
            with self.assertRaises(owner.RepairControlError):
                peers.authority(owner, self.run, key[0], "f" * 64, "a" * 40)

    def test_partial_publication_reuses_frozen_committed_source_and_rechecks_target(self):
        # Source-proof validation is covered above; this case isolates publication
        # replay after an exact index cut and later donor-control advancement.
        _old, _receipt, member = self.member_fixture()
        source = {"execution_id": "FEAT-001", "dispatch_id": "b" * 64,
                  "qualification_id": "1" * 64, "completion_sha256": "c" * 64}
        review = {"schema": peers.PEER_REVIEW, "cohort_id": self.context["cohort_id"],
                  "sources": [source], "peers": [self.peer], "code_review": "passed", "security_review": "passed"}
        review_path = self.run / "context/peer-review.json"
        write(review_path, review)
        reference, _ = peers._reference(owner, self.run, review_path, "context")
        value = peers._signed({"schema": peers.COVERAGE, "run_dir": str(self.run), "review": reference,
            "cohort_id": self.context["cohort_id"], "coordinator_session_sha256": "0" * 64,
            "sources": [source], "source_commitments": {"1" * 64: {"fixture": "committed donor snapshot"}},
            "members": [member]}, "coverage_id")
        path = peers._coverage_path(self.run, value["coverage_id"])
        original_write = peers.write
        def cut(target, record, **options):
            if target.name.endswith(".published.json"):
                raise OSError("synthetic cut after index")
            return original_write(target, record, **options)
        with mock.patch.object(peers, "write", side_effect=cut), self.assertRaisesRegex(OSError, "after index"):
            peers._publish_coverage(owner, self.run, value)
        before = path.read_bytes()
        write(owner._control_path(self.run, "FEAT-001"), {"fixture": "donor advanced after committed helper success"})
        with mock.patch("workflow_objectives.authorize_coordinator", return_value=({"coordinator_session_sha256": "0" * 64}, {})), \
                mock.patch("workflow_objectives.check_dispatch"), \
                mock.patch.object(owner, "_transition_lock", side_effect=lambda *_: nullcontext()), \
                mock.patch.object(peers, "_load_coverage", return_value=(value, {})) as historical, \
                mock.patch.object(peers, "_completed_source", side_effect=AssertionError("replay rebuilt donor control")), \
                mock.patch.object(peers, "_verify_member") as current:
            current.side_effect = owner.RepairControlError("REPAIR_NOT_AUTHORIZED", "current target candidate changed")
            with self.assertRaisesRegex(owner.RepairControlError, "candidate changed"):
                peers.publish(owner, self.run, review_path, "coordinator-fixture")
            self.assertFalse(path.with_suffix(".published.json").exists())
            current.side_effect = None
            result = peers.publish(owner, self.run, review_path, "coordinator-fixture")
            self.assertEqual(result["coverage_id"], value["coverage_id"])
            self.assertEqual(result["status"], "published")
            current.assert_called_with(owner, self.run, member, {}, current=True)
            historical.assert_called_with(owner, self.run, value["coverage_id"], published=False)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(read(path.with_suffix(".published.json")), {"coverage_sha256": value["sha256"]})


if __name__ == "__main__":
    unittest.main()
