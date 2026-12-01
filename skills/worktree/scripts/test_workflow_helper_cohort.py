"""Real-Git stopped cohorts; native exits and helper installation are fixtures."""
import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_helper_cohort as cohort
import workflow_impact as impact
import workflow_objectives as objectives
import workflow_reconcile as reconcile
import workflow_support_revision as support
from workflow_state import WorkflowError, digest, read, write
from workflow_worker_results import ingest_result, require_dispatchable, successful_result
import test_workflow_contracts as fixtures
from test_workflow_execution import capacity_fixture
from test_workflow_fixture import phase_checkpoint, prepare_execution, seed_readiness, seed_validation


class HelperCohortTests(unittest.TestCase):
    def fixture(self):
        f = fixtures.DirectExecutionTests()
        f.workflow_owner, f.worker_limit = "agentic-sdlc", 8
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        self.f = f
        f.plan.write_text(f.plan.read_text().split("### TASK-003")[0])
        from workflow_validation import plan_path
        checks = read(plan_path(f.plan))
        checks["task_checks"] = {key: value for key, value in checks["task_checks"].items() if key != "TASK-003"}
        write(plan_path(f.plan), checks)
        seed_validation(f.plan)
        self.policy(f.plan)
        from workflow_factory import activate
        from workflow_capacity import policy, digest as policy_digest
        run = read(f.run_dir / "run.json")
        write(f.run_dir / "current-state.json", {"state_version": 2, "run_id": f.run_dir.name,
            "project_id": run["project_id"], "current_execution": None, "checkpoint_id": "checkpoint-0001",
            "current_phase": "sdlc-auto-steering", "status": "running", "needs_human": False})
        activate(f.run_dir, expected_policy=policy_digest(policy(f.run_dir)), session=f.session)
        prepare_execution(f.run_dir, f.project, "FEAT-001", f.plan, 8, session=f.session)
        engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: first cohort base")
        second = f.run_dir / "plans/FEAT-002.plan.v1.md"
        second.write_text(f.plan.read_text().replace("FEAT-001", "FEAT-002").replace("a.txt", "x.txt")
                          .replace("b.txt", "y.txt").replace("runtime:test-", "runtime:peer-"))
        second.with_suffix(".md.lock").write_text("locked\n")
        seed_validation(second)
        self.policy(second)
        seed_readiness(f.run_dir, "FEAT-002", second, session=f.session)
        prepare_execution(f.run_dir, f.project, "FEAT-002", second, 8, session=f.session)
        engine.seal_tdd_base(f.run_dir, "FEAT-002", "test: peer cohort base")
        write(f.run_dir / "host-capacity.json", capacity_fixture(f.run_dir, 8))
        assignments = []
        for execution in ("FEAT-001", "FEAT-002"):
            assignments.extend(engine.prepare_wave(f.run_dir, execution, "WAVE-001"))
        self.assertEqual(len(assignments), 4)
        # Start all peers before ingesting any blocked result; all native facts are fixtures.
        for assignment in assignments:
            key = f.run_dir, assignment["execution_id"], assignment["wave_id"], assignment["task_id"]
            native = "cohort-native-" + "-".join(key[1:])
            engine.arm_task(*key, assignment["assignment_digest"], next_session_sha256=objectives.session_hash(native))
            engine.start_task(*key, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
            f.result_write(assignment)
        rows, executions = [], []
        self.records = {}
        for assignment in assignments:
            execution, wave, task = (assignment[k] for k in ("execution_id", "wave_id", "task_id"))
            state = read(engine.task_path(f.run_dir, execution, wave, task))
            termination = f.run_dir / "execution" / execution / "terminations" / (task + ".json")
            write(termination, {"schema": "workflow/worker-termination-v1",
                "assignment_digest": assignment["assignment_digest"], "worker_session_hash": state["worker_session_hash"],
                "observer_session_hash": objectives.session_hash(f.session), "status": "terminated",
                "native_handle": "synthetic-cohort-native", "observation": "Synthetic stopped fixture; no native proof"})
            result = ingest_result(f.run_dir, execution, wave, task, f.result_payload(assignment, "blocked"), termination, f.session)
            rows.append({"execution_id": execution, "wave_id": wave, "task_id": task, "termination_path": str(termination)})
            self.records[(execution, task)] = (assignment, state, Path(result["receipt_path"]), termination)
        owner = support._repair_owner()
        self.events = {}
        self.authorities = {}
        self.bases = {}
        for execution in ("FEAT-001", "FEAT-002"):
            assignment, _, receipt, _ = self.records[(execution, "TASK-001")]
            old = read(f.run_dir / "bases" / execution / (assignment["basis_sha256"] + ".json"))
            self.bases[execution] = old
            specs, _ = impact.verify_current(f.run_dir, f.project, execution_id=execution)
            phase_checkpoint(f.run_dir, {"run_id": f.run_dir.name, "project_id": run["project_id"],
                "current_execution": execution, "checkpoint_id": "checkpoint-0099",
                "current_phase": "sdlc-implement-plan", "status": "running", "fingerprint_ids": [
                    "requirements:sha256:" + specs["requirements_sha256"], "design:sha256:" + specs["design_sha256"],
                    "plan:sha256:" + assignment["plan_digest"], "basis:sha256:" + assignment["basis_sha256"]]}, session=f.session)
            payload = self.helper_failure()
            with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
                event = owner.capture_worker_failure(f.run_dir, execution, "WAVE-001", "TASK-001",
                    read(receipt)["receipt_sha256"], payload)["event"]
                classification = owner.classify_failure(f.run_dir, execution, event["event_id"], None)["classification"]
                dispatch = owner.begin_remediation(f.run_dir, execution, classification["classification_id"],
                    "localized", "Repair exact shared helper contention without resuming unrelated blocked work.",
                    "evidence/synthetic-cohort-review.json")["attempt"]
            self.events[execution] = event
            self.authorities[execution] = dispatch
            executions.append({"execution_id": execution, "wave_id": "WAVE-001",
                "classification_id": classification["classification_id"], "dispatch_id": dispatch["dispatch_id"],
                "review_path": str(f.run_dir / "context" / (execution + "-helper-review.json"))})
        changed = str(Path(support.__file__).with_name("workflow_task_acceptance.py"))
        heartbeat_helper = str(Path(engine.__file__))
        identities = {**self.bases["FEAT-001"]["identities"], changed: "f" * 64, heartbeat_helper: "e" * 64}
        self.assertEqual(self.bases["FEAT-001"]["identities"], self.bases["FEAT-002"]["identities"])
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        self.identities = identities
        for entry in executions:
            execution = entry["execution_id"]
            assignment, _, receipt, _ = self.records[(execution, "TASK-001")]
            old = self.bases[execution]
            write(Path(entry["review_path"]), {"schema": support.REVIEW,
                "old_basis_sha256": assignment["basis_sha256"], "old_assignment_digest": assignment["assignment_digest"],
                "worker_result_receipt_sha256": read(receipt)["receipt_sha256"],
                "candidate_sha256": digest(support._candidate(engine._load_coordinator(f.run_dir, execution), assignment)),
                "files": {path: {"before": old["identities"][path], "after": identities[path]}
                          for path in (changed, heartbeat_helper)},
                "code_review": "passed", "security_review": "passed",
                "checks": [{"command": "synthetic cohort regression", "outcome": "passed"}]})
        self.manifest = f.run_dir / "context/cohort.json"
        write(self.manifest, {"schema": "workflow/stopped-helper-cohort-v1", "executions": executions, "terminations": rows})
        return f

    @staticmethod
    def helper_failure():
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT", cause_status="proven",
            component="workflow", operation="worker coordination", error_class="WORKFLOW_BUSY",
            source_boundary="lifecycle acquisition")
        payload.update(expected="Eligible peer operations wait for the lifecycle owner.",
            observed="The exact original helper call failed during valid peer admission.",
            reproduction="Run the retained acquisition-contention regression.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        return payload

    def policy(self, plan):
        from test_workflow_task_acceptance import criterion
        from workflow_task_acceptance import policy_path
        value = read(policy_path(plan))
        for task in engine.parse_locked_plan(plan.read_text()):
            name = task.write_claims[0].path
            value["tasks"][task.task_id]["criteria"] = [criterion(task.task_id + "-content", code=
                "from pathlib import Path; assert Path(" + repr(name) + ").read_text() == 'RESULT = 1\\n'")]
        write(policy_path(plan), value)

    def adopt(self):
        return cohort.adopt(self.f.run_dir, self.manifest, self.f.session)

    def test_helper_maintenance_observes_stopped_writers_without_deferring_them(self):
        f = self.fixture()
        from workflow_deferred_writers import repair_quiescence
        before = {p: p.read_bytes() for p in (f.run_dir / "execution").rglob("*.json")}
        proof = repair_quiescence(f.run_dir)
        self.assertEqual(set(proof), {"FEAT-001", "FEAT-002"})
        self.assertEqual(sum(len(value["tasks"]) for value in proof.values()), 4)
        self.assertEqual(before, {p: p.read_bytes() for p in (f.run_dir / "execution").rglob("*.json")})
        _, _, _, termination = self.records[("FEAT-001", "TASK-001")]
        value = read(termination)
        write(termination, {**value, "status": "running"})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            repair_quiescence(f.run_dir)

    def assert_no_recovery_effects(self):
        for path in (self.f.run_dir / "execution").glob("*/recoveries/*.json"):
            self.fail("cohort adoption wrote recovery authorization: " + str(path))
        for (execution, task), (_, prior, _, _) in self.records.items():
            state = read(engine.task_path(self.f.run_dir, execution, "WAVE-001", task))
            self.assertEqual(state, {**prior, "status": support.PENDING})

    def test_exact_cohort_preserves_four_blockers_and_requires_individual_recovery(self):
        f = self.fixture()
        assignment, _, receipt, termination = self.records[("FEAT-001", "TASK-001")]
        review = Path(read(self.manifest)["executions"][0]["review_path"])
        with self.assertRaisesRegex(engine.ExecutionError, "remaining task"):
            support.authorize(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", review, termination,
                              objectives.session_hash("fresh-cohort"), f.session)
        original = {p: p.read_bytes() for p in (f.run_dir / "execution").glob("*/assignments/*/*.json")}
        original.update({row[2]: row[2].read_bytes() for row in self.records.values()})
        result = self.adopt()
        self.assertEqual(len(result["members"]), 4)
        self.assert_no_recovery_effects()
        self.assertEqual(original, {p: p.read_bytes() for p in original})
        from workflow_dispatch_status import dispatch_status
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "observed", observed)
        self.assertEqual(sum(task.get("worker_result", {}).get("status") == "blocked"
                             for row in observed["executions"] for task in row["tasks"]), 4)
        for execution in self.bases:
            with self.assertRaises(WorkflowError) as blocked:
                require_dispatchable(f.run_dir, execution)
            self.assertEqual(blocked.exception.code, "WORKER_BLOCKED")
            from workflow_phase import current
            phase = current(f.run_dir, execution)
            basis = read(f.run_dir / "objective-impact/execution" / (execution + ".json"))["sha256"]
            phase["fingerprint_ids"] = ["basis:sha256:" + basis if value.startswith("basis:") else value
                                        for value in phase["fingerprint_ids"]]
            phase_checkpoint(f.run_dir, phase, session=f.session)
        new = read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        pending = read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        with self.assertRaises(WorkflowError):
            successful_result(new, pending, receipt)
        # A sibling's separate blocked receipt never inherits the anchor dispatch.
        other = self.records[("FEAT-001", "TASK-002")]
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            diagnostic = support._repair_owner()._worker_failure_context(
                f.run_dir, "FEAT-001", read(other[2])["receipt_sha256"], wave_id="WAVE-001", task_id="TASK-002")
        self.assertEqual(diagnostic["assignment"], other[0])
        self.assertEqual(diagnostic["worker_state"], other[1])
        self.assertEqual(diagnostic["binding"]["fingerprints"]["basis"],
                         "sha256:" + diagnostic["cohort_context"]["basis_sha256"])
        with self.assertRaises(WorkflowError):
            reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-002", other[3], f.session,
                                         objectives.session_hash("unclassified-sibling"))
        approved = reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination,
                                                f.session, objectives.session_hash("fresh-cohort"))
        self.assertEqual(approved["repair_authority"]["dispatch_id"], self.authorities["FEAT-001"]["dispatch_id"])
        engine.recover_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", "fresh-cohort", Path(new["scope_cwd"]),
                            expected_attempt=1, confirmed_stopped=True)
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))["attempt"], 2)
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "observed", observed)
        self.assertEqual(sum(task.get("worker_result", {}).get("status") == "blocked"
                             for row in observed["executions"] for task in row["tasks"]), 3)
        # A recovered peer is not a new global-quiescence barrier for the second anchor.
        second = read(engine.assignment_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001"))
        reconcile.authorize_recovery(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001",
            self.records[("FEAT-002", "TASK-001")][3], f.session, objectives.session_hash("fresh-peer"))
        engine.recover_task(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001", "fresh-peer", Path(second["scope_cwd"]),
                            expected_attempt=1, confirmed_stopped=True)
        from workflow_task_acceptance import produce
        self.assertEqual(produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
                                 "fresh-cohort")["outcome"], "passed")
        self.assertEqual(produce(engine.assignment_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-001"),
                                 "fresh-peer")["outcome"], "passed")
        self.peer_recovery(f, new)
        self.assertEqual(self.adopt()["status"], "already_published")
        self.assertEqual(original, {p: p.read_bytes() for p in original})
        # Historical publication cannot re-fence an already claimed replacement.
        self.assertEqual(read(engine.task_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))["status"], "running")

    def peer_recovery(self, f, source):
        """A third peer reuses proved helper success; the fourth cause stays blocked."""
        owner = support._repair_owner()
        heartbeat = engine.heartbeat_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001",
            source["assignment_digest"], "implementing", "fresh-cohort", Path(source["scope_cwd"]))
        observation = f.run_dir / "evidence/FEAT-001/helper-heartbeat.json"
        value = {"schema": "agentic-sdlc/helper-native-observation-v1", "boundary": "worker-heartbeat",
            "native_call_id": "synthetic-fixture-call", "command": [
                str(Path(engine.__file__).with_name("workflow_transition.py")), "task-heartbeat",
                "--run-dir", str(f.run_dir), "--execution", "FEAT-001", "--wave", "WAVE-001",
                "--task", "TASK-001", "--assignment-digest", source["assignment_digest"], "--phase", "implementing"],
            "assignment_digest": source["assignment_digest"], "attempt": 2,
            "native_session_sha256": objectives.session_hash("fresh-cohort"), "result": heartbeat}
        write(observation, value)
        changed = str(Path(engine.__file__))
        source_review = f.run_dir / "context/helper-operations.json"
        dispatch = self.authorities["FEAT-001"]["dispatch_id"]
        write(source_review, {"schema": "agentic-sdlc/helper-operation-review-v1",
            "execution_id": "FEAT-001", "wave_id": "WAVE-001", "task_id": "TASK-001", "dispatch_id": dispatch,
            "source_operation": self.events["FEAT-001"]["operation"],
            "source_boundary": self.events["FEAT-001"]["source_boundary"],
            "operations": [{"boundary": "worker-heartbeat", "observation_path": str(observation),
                "observation_sha256": digest(value), "helpers": [changed]}],
            "code_review": "passed", "security_review": "passed"})
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            qualified = owner.qualify_helper_operations(f.run_dir, "FEAT-001", dispatch, source_review)
            owner.complete_remediation(f.run_dir, "FEAT-001", dispatch, "succeeded", qualified["qualification_path"])
        from workflow_dispatch_status import dispatch_status
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "observed", observed)
        self.assertEqual(sum(task.get("worker_result", {}).get("status") == "blocked"
                             for row in observed["executions"] for task in row["tasks"]), 2)
        self.assertEqual(self.adopt()["status"], "already_published")
        completion = read(owner._repair_root(f.run_dir, "FEAT-001") / "completions" / (dispatch + ".json"))
        original, _, blocked, termination = self.records[("FEAT-002", "TASK-002")]
        selected = read(engine.assignment_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-002"))
        selected_revision = support._selected_revision(f.run_dir, selected)[0]
        review = {"schema": "agentic-sdlc/helper-peer-coverage-review-v1",
            "cohort_id": selected_revision["cohort_id"],
            "sources": [{"execution_id": "FEAT-001", "dispatch_id": dispatch,
                "qualification_id": qualified["qualification_id"], "completion_sha256": completion["sha256"]}],
            "peers": [{"execution_id": "FEAT-002", "wave_id": "WAVE-001", "task_id": "TASK-002",
                "worker_result_receipt_sha256": read(blocked)["receipt_sha256"], "boundary": "worker-heartbeat",
                "helpers": [changed], "source_qualification_ids": [qualified["qualification_id"]],
                "failure": self.helper_failure(), "diagnosis": None}],
            "code_review": "passed", "security_review": "passed"}
        review_path = f.run_dir / "context/helper-peer.json"
        controls = {owner._control_path(f.run_dir, execution): owner._control_path(f.run_dir, execution).read_bytes()
                    for execution in self.bases}
        bad = copy.deepcopy(review)
        bad["peers"][0]["boundary"] = "task-acceptance-intake"
        write(review_path, bad)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session), self.assertRaises(owner.RepairControlError):
            owner.publish_helper_peer_coverage(f.run_dir, review_path)
        write(review_path, review)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            published = owner.publish_helper_peer_coverage(f.run_dir, review_path)
        self.assertTrue(published["coverage_id"])
        self.assertEqual(controls, {path: path.read_bytes() for path in controls})
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "observed", observed)
        approval = reconcile.authorize_recovery(f.run_dir, "FEAT-002", "WAVE-001", "TASK-002", termination,
            f.session, objectives.session_hash("fresh-covered-peer"))
        self.assertEqual(approval["repair_authority"]["kind"], "helper-peer-coverage")
        self.assertEqual(approval["repair_authority"]["coverage_id"], published["coverage_id"])
        engine.recover_task(f.run_dir, "FEAT-002", "WAVE-001", "TASK-002", "fresh-covered-peer",
            Path(original["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        self.assertEqual(reconcile.observe_worker_repair(f.run_dir, "FEAT-002", "WAVE-001", "TASK-002")
            ["repair_authority"], approval["repair_authority"])
        from workflow_task_acceptance import produce
        self.assertEqual(produce(engine.assignment_path(f.run_dir, "FEAT-002", "WAVE-001", "TASK-002"),
                                 "fresh-covered-peer")["outcome"], "passed")
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "observed", observed)
        self.assertEqual(sum(task.get("worker_result", {}).get("status") == "blocked"
                             for row in observed["executions"] for task in row["tasks"]), 1)
        remaining = self.records[("FEAT-001", "TASK-002")]
        with self.assertRaises(WorkflowError):
            reconcile.authorize_recovery(f.run_dir, "FEAT-001", "WAVE-001", "TASK-002", remaining[3], f.session,
                                         objectives.session_hash("uncovered-cause"))
        self.assertEqual(controls, {path: path.read_bytes() for path in controls})

    def test_omitted_peer_candidate_drift_and_foreign_authority_have_no_effect(self):
        f = self.fixture()
        manifest = read(self.manifest)
        before = {p: p.read_bytes() for p in (f.run_dir / "objective-impact/execution").glob("*.json")}
        bad = copy.deepcopy(manifest)
        bad["terminations"].pop()
        write(self.manifest, bad)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.adopt()
        write(self.manifest, manifest)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            cohort.adopt(f.run_dir, self.manifest, "foreign")
        entry = manifest["executions"][0]
        review = Path(entry["review_path"])
        good = read(review)
        write(review, {**good, "candidate_sha256": "0" * 64})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.adopt()
        write(review, good)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertFalse((f.run_dir / "helper-cohorts/current.json").exists())

    def test_partial_publication_fences_dispatch_and_replays_without_new_attempts(self):
        f = self.fixture()
        original_write = cohort.write
        interrupted = False
        def crash(path, value, **options):
            nonlocal interrupted
            if not interrupted and "current-assignments" in path.parts:
                original_write(path, value, **options)
                interrupted = True
                raise OSError("synthetic publication cut")
            return original_write(path, value, **options)
        with mock.patch.object(cohort, "write", side_effect=crash), self.assertRaisesRegex(OSError, "publication cut"):
            self.adopt()
        self.assertTrue(interrupted)
        with self.assertRaises(WorkflowError):
            objectives.check_dispatch(f.run_dir)
        from workflow_dispatch_status import dispatch_status
        observed = dispatch_status(f.run_dir, session=f.session)
        self.assertEqual(observed["status"], "unavailable")
        self.assertEqual(observed["code"], "HELPER_COHORT_INVALID")
        self.assertEqual(observed["suggested_actions"], [])
        candidate = Path(self.records[("FEAT-001", "TASK-002")][0]["worktree"]) / "b.txt"
        previous = candidate.read_bytes()
        candidate.write_bytes(previous + b"foreign change\n")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.adopt()
        candidate.write_bytes(previous)
        owner = support._repair_owner()
        control_path = owner._control_path(f.run_dir, "FEAT-002")
        prior_control = read(control_path)
        write(control_path, {**prior_control, "status": "diagnosis_required"})
        with self.assertRaises((WorkflowError, engine.ExecutionError, owner.RepairControlError)):
            self.adopt()
        write(control_path, prior_control)
        foreign = f.run_dir / "factory/native-launches/foreign.json"
        write(foreign, {"foreign": "unlisted fixture reservation"})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.adopt()
        foreign.unlink()
        with self.assertRaises(WorkflowError):
            objectives.check_dispatch(f.run_dir)
        result = self.adopt()
        self.assertEqual(result["status"], "published")
        self.assert_no_recovery_effects()
        objectives.check_dispatch(f.run_dir)


if __name__ == "__main__":
    unittest.main()
