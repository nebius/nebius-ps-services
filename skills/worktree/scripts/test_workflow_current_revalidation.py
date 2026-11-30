"""Current authority never turns unknown historical cause into proven repair."""
import copy
import hashlib
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest import mock

import workflow_current_revalidation as fresh
import workflow_unresolved_recovery as recovery
import workflow_execution as engine
import workflow_factory as factory
import workflow_validation as validation
import workflow_task_acceptance as acceptance
import workflow_continuation as continuation
from workflow_state import WorkflowError, digest, read, write
from test_workflow_continuation import rc, repairs
import test_workflow_factory_program_revision as program_fixture
from test_workflow_fixture import prepare_execution, phase_checkpoint


class CurrentContractTests(unittest.TestCase):
    def setUp(self):
        builder = program_fixture.ProgramRevisionTests()
        self.addCleanup(builder.doCleanups)
        f, before, after, review, bundle, epoch = builder.fixture(queue=False, slices=2)
        self.f, self.run, self.execution = f, f.run_dir, "SLICE-001"
        self.builder, self.next_program, self.review, self.epoch = builder, after, review, epoch
        self.plan = self.run / "plans/SLICE-001.plan.v1.md"
        self.plan.write_text(f.plan.read_text().replace("FEAT-001 Plan", "SLICE-001 Plan")
            .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001")
            .replace("pair.py", "slice-001.py"))
        self.plan.with_suffix(".md.lock").write_text("locked\n")
        check = {"id": "core-check", "argv": ["{python}", "-I", "-c", "assert True"],
                 "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}
        wave = {**check, "argv": ["{python}", "-I", "-c",
                "from pathlib import Path; assert Path('slice-001.py').read_text().strip() == 'VALUE = 2'"]}
        write(acceptance.policy_path(self.plan), {"schema": acceptance.SCHEMA, "tasks": {"TASK-001": {
            "requires": [], "criteria": [{"id": "core-check", "purpose": "implementation", "disposition": "check",
            "reason": "Synthetic executable fixture", "prerequisite": None, "resolution_stage": None,
            "check": {"kind": "command", "definition": check}}]}}})
        write(validation.plan_path(self.plan), {"schema": "workflow/validation-plan-v3",
                                               "wave_checks": [wave], "final_checks": [wave],
                                               "task_checks": {"TASK-001": [check]}})
        prepare_execution(self.run, f.project, self.execution, self.plan,
                          read(self.run / "execution-policy.json")["worker_limit"], session=f.session)
        if getattr(self, "stopped_candidate", False):
            self.stop_candidate()
        else:
            builder.finish_candidate_task(f, self.execution)
            engine.integrate_wave(self.run, self.execution, "WAVE-001")
            receipt = validation.produce(self.run, self.execution, "WAVE-001", session=f.session)
            self.assertEqual(receipt["outcome"], "failed")
        c = engine._load_coordinator(self.run, self.execution)
        project = Path(c["selected_project_root"])
        pointer = read(self.run / "objective-impact/execution/SLICE-001.json")
        fingerprints = {"requirements": "sha256:" + hashlib.sha256((project / "docs/requirements.md").read_bytes()).hexdigest(),
                        "design": "sha256:" + hashlib.sha256((project / "docs/design.md").read_bytes()).hexdigest(),
                        "plan": "sha256:" + c["plan_digest"], "basis": "sha256:" + pointer["sha256"]}
        phase_checkpoint(self.run, {"fingerprint_ids": [f"{k}:{v}" for k, v in fingerprints.items()]},
                         execution_id=self.execution, session=f.session)
        if getattr(self, "suspended_parents", False):
            for number in range(3 if getattr(self, "provisional_edge", False) else 2):
                diagnosed = getattr(self, "provisional_edge", False) and number == 1
                if diagnosed:
                    evidence = {"original_acceptance": "sha256:" + hashlib.sha256(
                        acceptance.policy_path(self.plan).read_bytes()).hexdigest()}
                    def capture(payload):
                        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                            payload.pop(key, None)
                        payload["evidence_digests"] = evidence
                        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
                            return rc.capture_worker_failure(self.run, self.execution, "WAVE-001", "TASK-001",
                                self.blocked_receipt["receipt_sha256"], payload)["event"]
                    provisional = capture(repairs.failure_payload(
                        proposed=None, cause_status="unknown", lifecycle="integrated_wave", component="provisional",
                        independent="The unchanged producer failed; precise cause is pending diagnosis."))
                    rc.classify_failure(self.run, self.execution, provisional["event_id"])
                    self.provisional = provisional
                payload = {**repairs.failure_payload(
                    proposed="TEST_DEFECT" if diagnosed else "VALIDATION_DEFECT",
                    lifecycle="integrated_wave", component=f"parent-{number}",
                    independent="A separately observed validation boundary needs its own verification."),
                    "execution_id": self.execution, "fingerprints": fingerprints,
                    "integration_commit": c["integration_head"]}
                event = capture(payload) if diagnosed else rc.record_failure_event(self.run, payload)["event"]
                diagnosis_id = None
                if diagnosed:
                    diagnosis_id = rc.record_diagnosis(self.run, {**repairs.localized_diagnosis(event),
                        "execution_id": self.execution, "result": "test_defect"})["diagnosis"]["diagnosis_id"]
                    self.diagnosed = event
                classification = rc.classify_failure(self.run, self.execution, event["event_id"], diagnosis_id)["classification"]
                rc.begin_remediation(self.run, self.execution, classification["classification_id"], "localized",
                    "Repair the exact synthetic validation operation.", "evidence/parent-operation.json")
        if getattr(self, "stopped_candidate", False):
            payload = repairs.failure_payload(proposed=None, cause_status="unknown",
                independent="A separately observed original acceptance failure with its retained blocked producer.")
            for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
                payload.pop(key)
            with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
                event = rc.capture_worker_failure(self.run, self.execution, "WAVE-001", "TASK-001",
                    self.blocked_receipt["receipt_sha256"], payload)["event"]
        else:
            event = rc.record_failure_event(self.run, {**repairs.failure_payload(lifecycle="integrated_wave", proposed=None,
                cause_status="unknown", independent="A separately observed original acceptance failure."), "execution_id": self.execution, "fingerprints": fingerprints,
                "integration_commit": c["integration_head"]})["event"]
        diagnosis = rc.record_diagnosis(self.run, {**repairs.unresolved_diagnosis(event),
                                                 "execution_id": self.execution})["diagnosis"]
        rc.classify_failure(self.run, self.execution, event["event_id"], diagnosis["diagnosis_id"])
        continuation.defer_execution(self.run, f.session, self.execution)
        import workflow_program_revision
        builder.queue(f, epoch)
        workflow_program_revision.revise(self.run, after, review, expected_epoch=epoch, session=f.session)
        from test_workflow_contracts import DirectExecutionTests
        DirectExecutionTests.settle(f)
        context = recovery.context(self.run, self.execution, f.session)
        evidence = self.run / "evidence/current-decision.json"
        write(evidence, {"observation": "Explicit synthetic root decision; original failed receipt retained."})
        self.refs = [{"path": "evidence/current-decision.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        review = {"files": context["context"]["helper_files"], "code_review": "passed", "security_review": "passed",
                  "checks": [{"command": "real owner qualification fixture", "outcome": "passed"}]}
        recovery.resume(self.run, f.session, {"execution_id": self.execution, "context_sha256": context["context_sha256"],
            "question": "Which original producer failed?", "hypothesis": "Fresh current authority can repeat the original oracle.",
            "review": review, "evidence": self.refs})
        self.candidate = {"execution_id": self.execution, "expected_head": recovery.current(self.run, self.execution)["sha256"],
            "epoch_sha256": digest(factory.epoch(self.run)), "decision": {"approved": True,
            "root_intent_sha256": "a" * 64, "summary": "Execute the unchanged acceptance under current authority."},
            "review": review, "evidence": self.refs, "oracle": "The original core-check must pass.",
            "hypothesis": "The fresh accepted baseline and corrective task can satisfy the original check."}

    def stop_candidate(self):
        from workflow_objectives import session_hash
        from workflow_worker_results import ingest_result
        engine.seal_tdd_base(self.run, self.execution, "test: stopped current-contract candidate")
        assignment, = engine.prepare_wave(self.run, self.execution, "WAVE-001")
        native = "synthetic-retained-current-worker"
        args = self.run, self.execution, "WAVE-001", "TASK-001"
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / "slice-001.py").write_text("VALUE = 1\n")
        observation = self.run / "execution" / self.execution / "terminations/TASK-001.json"
        write(observation, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
              "worker_session_hash": session_hash(native), "observer_session_hash": session_hash(self.f.session),
              "status": "terminated", "native_handle": native, "observation": "Synthetic stopped worker; retained actual Git bytes."})
        receipt = ingest_result(*args, {"task_id": "TASK-001", "assignment_digest": assignment["assignment_digest"],
              "status": "blocked", "summary": "Retained failed command", "decisions": [], "open_risks": [],
              "spec_gaps": [], "validation": "Original command failed", "review": "No acceptance claim"},
              observation, self.f.session)
        self.blocked_receipt = read(Path(receipt["receipt_path"]))

    def test_current_generation_preserves_unknown_history_and_charges_once(self):
        before = rc._load_control(self.run, self.execution)
        historical = (self.run / "unresolved-queue/executions/SLICE-001.json").read_bytes()
        result = fresh.admit(self.run, self.f.session, self.candidate)
        self.assertEqual(result, fresh.admit(self.run, self.f.session, self.candidate))
        control = rc._load_control(self.run, self.execution)
        self.assertEqual(control["active_blocker"]["total_attempts"], 1)
        self.assertEqual(control["current_diagnosis_id"], before["current_diagnosis_id"])
        self.assertEqual(control["suspended_repairs"], before["suspended_repairs"])
        self.assertTrue(all(row in control["invalidations"] for row in before["invalidations"]))
        self.assertEqual(historical, (self.run / "unresolved-queue/executions/SLICE-001.json").read_bytes())
        self.assertEqual(read(engine.wave_path(self.run, self.execution, "WAVE-001"))["status"], "failed")
        self.assertEqual(recovery.current(self.run, self.execution)["state"], "recovering")
        self.assertEqual(factory.binding(self.run, self.execution)["epoch_sha256"], self.candidate["epoch_sha256"])
        self.assertIn("factory_replan_from", engine._load_coordinator(self.run, self.execution))

    def test_diagnosing_context_refresh_is_read_only_and_cannot_readmit(self):
        before = recovery.current(self.run, self.execution)
        control = rc._load_control(self.run, self.execution)
        observed = recovery.context(self.run, self.execution, self.f.session)
        self.assertEqual(observed["context"]["previous"], before["sha256"])
        with self.assertRaisesRegex(WorkflowError, "already has an admission"):
            recovery.resume(self.run, self.f.session, {"execution_id": self.execution,
                "context_sha256": observed["context_sha256"], "question": "Refresh only?",
                "hypothesis": "Do not create another diagnosis admission.", "evidence": self.refs,
                "review": self.review})
        self.assertEqual(recovery.current(self.run, self.execution), before)
        self.assertEqual(rc._load_control(self.run, self.execution), control)

    def test_missing_decision_does_not_spend_allowance(self):
        candidate = copy.deepcopy(self.candidate)
        candidate["decision"]["approved"] = False
        with self.assertRaises(WorkflowError):
            fresh.admit(self.run, self.f.session, candidate)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 0)

    def test_fresh_plan_original_acceptance_and_truthful_resolution(self):
        admitted = fresh.admit(self.run, self.f.session, self.candidate)
        control = rc._load_control(self.run, self.execution)
        diagnosis = control["current_diagnosis_id"]
        plan = self.run / "plans/SLICE-001.plan.v2.md"
        dependency = "none" if getattr(self, "stopped_candidate", False) else "TASK-001"
        plan.write_text(self.plan.read_text().replace("Plan v1", "Plan v2") + f"""

### TASK-002

- Requirements: REQ-001
- Features: FEAT-001
- Goal: implement the original acceptance under current authority
- Depends on: {dependency}
- Write claims: exact: slice-001.py
- Conflict domains: code:pair
- Validation: original core-check
- Done criteria: original core-check passes
- Rollback or stop conditions: stop on unexpected failure
- Diagnosis: {diagnosis}
- Regression oracle: {self.candidate['oracle']}
""")
        plan.with_suffix(".md.lock").write_text("locked\n")
        checks = read(validation.plan_path(self.plan))
        checks["task_checks"]["TASK-002"] = copy.deepcopy(checks["wave_checks"])
        write(validation.plan_path(plan), checks)
        policy = read(acceptance.policy_path(self.plan))
        policy["tasks"]["TASK-002"] = {"requires": [], "criteria": [{"id": "current-core-check", "purpose": "implementation",
            "disposition": "check", "reason": "Original unchanged acceptance", "prerequisite": None,
            "resolution_stage": None, "check": {"kind": "command", "definition": checks["wave_checks"][0]}}]}
        if getattr(self, "stopped_candidate", False):
            with self.assertRaisesRegex(WorkflowError, "stopped-task"):
                fresh.review_plan(self.run, self.execution, engine._load_coordinator(self.run, self.execution),
                                  plan, checks, policy)
            checks["task_checks"]["TASK-002"] += checks["task_checks"]["TASK-001"]
            # Validation definitions need unique IDs inside one producer group.
            checks["task_checks"]["TASK-002"][0] = {**checks["task_checks"]["TASK-002"][0], "id": "current-wave-check"}
            for row in policy["tasks"]["TASK-001"]["criteria"]:
                policy["tasks"]["TASK-002"]["criteria"].append({**row, "id": "retained-" + row["id"]})
            write(validation.plan_path(plan), checks)
        write(acceptance.policy_path(plan), policy)
        from test_workflow_fixture import replan_future, complete_wave
        replan_future(self.run, self.execution, plan, None, session=self.f.session)
        assignment, = engine.prepare_wave(self.run, self.execution, "WAVE-002")
        from workflow_objectives import session_hash
        from workflow_worker_results import ingest_result
        native = "synthetic-current-contract-worker"
        args = self.run, self.execution, "WAVE-002", "TASK-002"
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / "slice-001.py").write_text("VALUE = 2\n")
        self.assertEqual(acceptance.produce(engine.assignment_path(*args), native)["outcome"], "passed")
        observation = self.run / "execution" / self.execution / "terminations/TASK-002.json"
        write(observation, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
              "worker_session_hash": session_hash(native), "observer_session_hash": session_hash(self.f.session),
              "status": "terminated", "native_handle": native, "observation": "Synthetic native exit; actual Git owners."})
        receipt = ingest_result(*args, {"task_id": "TASK-002", "assignment_digest": assignment["assignment_digest"],
              "status": "implemented", "summary": "Original acceptance implemented", "decisions": [], "open_risks": [],
              "spec_gaps": [], "validation": "Actual original command passed", "review": "Exact scoped fixture"},
              observation, self.f.session)
        engine.finish_task(*args, Path(receipt["receipt_path"]), "test: current contract", termination=observation,
                           session_identity=self.f.session, regression_oracle_evidence={
                               "oracle": self.candidate["oracle"], "outcome": "passed", "evidence_reference": self.refs[0]["path"]})
        engine.admit_task(*args, observation)
        engine.integrate_wave(self.run, self.execution, "WAVE-002")
        complete_wave(self.run, self.execution, "WAVE-002", "Original acceptance passed", session=self.f.session)
        result = fresh.resolve(self.run, self.f.session, {"execution_id": self.execution,
            "expected_head": recovery.current(self.run, self.execution)["sha256"],
            "generation": admitted["generation"], "evidence": self.refs})
        self.assertEqual(result["state"], "resolved")
        self.assertEqual(result["payload"]["disposition"], "current_contract_verified")
        if getattr(self, "suspended_parents", False):
            control = rc._load_control(self.run, self.execution)
            self.assertEqual(control["status"], "remediating")
            parent_count = 3 if getattr(self, "provisional_edge", False) else 2
            self.assertEqual(len(control["suspended_repairs"]), parent_count - 1)
            self.assertEqual(result["payload"]["historical_diagnosis_id"], diagnosis)
            frozen = {p: p.read_bytes() for folder in ("suspended", "events", "dispatches")
                      for p in (self.run / "repairs" / self.execution / folder).glob("*.json")}
            count = control["feature_dispatches"]
            for _ in range(parent_count):
                control = rc._load_control(self.run, self.execution)
                pending = next(row for row in control["active_blocker"]["attempts"] if row["result"] is None)
                if getattr(self, "provisional_edge", False) and control["current_event_id"] == self.diagnosed["event_id"]:
                    self.assert_bridge_denials(control, pending)
                verification = self.run / f"evidence/parent-{pending['dispatch_id']}.json"
                write(verification, {"operation": pending["dispatch_id"],
                      "result": "Separately verified synthetic parent operation; not an acceptance transfer."})
                completed = rc.complete_remediation(self.run, self.execution, pending["dispatch_id"], "succeeded",
                                                   str(verification.relative_to(self.run)))
                rc.complete_remediation(self.run, self.execution, pending["dispatch_id"], "succeeded",
                                        str(verification.relative_to(self.run)))
                self.assertEqual(completed["control"]["feature_dispatches"], count)
            self.assertTrue(all(p.read_bytes() == raw for p, raw in frozen.items()))
            for path in (self.run / "repairs" / self.execution / "resumptions").glob("*.json"):
                rc._load_resumption(self.run, self.execution, path.stem)
            control = rc._load_control(self.run, self.execution)
            self.assertEqual(control["suspended_repairs"], [])
            self.assertEqual({row["surface"] for row in control["invalidations"]},
                             {row["surface"] for row in control["revalidation"]["source_continuation"]["invalidations"]})
        else:
            self.assertEqual(rc._load_control(self.run, self.execution)["current_diagnosis_id"], diagnosis)
        self.assertEqual(rc._load_control(self.run, self.execution)["status"], "revalidation_required")
        self.assertFalse((self.run / "delivery" / self.execution / "completion.json").exists())
        continuation.require_resolved(self.run)

    def test_interrupted_activation_replays_without_double_charge(self):
        with mock.patch.object(fresh, "_activate", side_effect=OSError("after charge")):
            with self.assertRaises(OSError):
                fresh.admit(self.run, self.f.session, self.candidate)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 1)
        fresh.admit(self.run, self.f.session, self.candidate)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 1)

    def test_replay_drift_and_forged_completion_fail_closed(self):
        with mock.patch.object(fresh, "_classify", side_effect=OSError("intent only")):
            with self.assertRaises(OSError):
                fresh.admit(self.run, self.f.session, self.candidate)
        coordinator = engine._load_coordinator(self.run, self.execution)
        drift = Path(coordinator["integration_worktree"]) / "unreviewed.txt"
        drift.write_text("foreign candidate bytes\n")
        with self.assertRaisesRegex(WorkflowError, "integration changed"):
            fresh.admit(self.run, self.f.session, self.candidate)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 0)
        self.assertEqual(read(engine.wave_path(self.run, self.execution, "WAVE-001"))["status"], "integrated")
        drift.unlink()
        drift = Path(coordinator["project_root"]) / "unreviewed.txt"
        drift.write_text("foreign aggregate bytes\n")
        with self.assertRaisesRegex(WorkflowError, "aggregate changed"):
            fresh.admit(self.run, self.f.session, self.candidate)
        self.assertEqual(rc._load_control(self.run, self.execution)["active_blocker"]["total_attempts"], 0)
        drift.unlink()
        result = fresh.admit(self.run, self.f.session, self.candidate)
        intent = fresh._intent(self.run, self.execution, result["generation"])
        forged = {"schema": fresh.SCHEMA + "/verification", "execution_id": self.execution,
                  "generation": result["generation"], "dispatch_id": result["dispatch_id"],
                  "intent_sha256": intent["sha256"], "disposition": "current_contract_verified", "records": {}}
        reference = f"evidence/current-contract/{self.execution}/{digest(forged)}.json"
        write(self.run / reference, forged)
        with self.assertRaisesRegex((WorkflowError, rc.RepairControlError), "corrective execution is incomplete"):
            rc.complete_remediation(self.run, self.execution, result["dispatch_id"], "succeeded", reference)
        self.assertEqual(rc._load_control(self.run, self.execution)["status"], "remediating")


class StoppedCurrentContractTests(unittest.TestCase):
    stopped_candidate = True
    setUp = CurrentContractTests.setUp
    stop_candidate = CurrentContractTests.stop_candidate
    test_stopped_original_task_checks_and_fresh_resolution = CurrentContractTests.test_fresh_plan_original_acceptance_and_truthful_resolution



class SuspendedCurrentContractTests(unittest.TestCase):
    suspended_parents = True
    setUp = CurrentContractTests.setUp
    stop_candidate = CurrentContractTests.stop_candidate
    test_original_parent_restoration_keeps_all_obligations = CurrentContractTests.test_fresh_plan_original_acceptance_and_truthful_resolution


class ProvisionalEdgeTests(unittest.TestCase):
    suspended_parents = True
    provisional_edge = True
    stopped_candidate = True
    setUp = CurrentContractTests.setUp
    stop_candidate = CurrentContractTests.stop_candidate
    test_exact_edge_restores_parent_without_rewriting_history = CurrentContractTests.test_fresh_plan_original_acceptance_and_truthful_resolution

    def assert_bridge_denials(self, control, pending):
        parent = rc._load_suspension(self.run, self.execution, control["suspended_repairs"][-1])
        args = self.run, self.diagnosed, parent, self.provisional, pending["dispatch_id"]
        proof = fresh.resumption_bridge(*args)
        self.assertEqual(proof, fresh.resumption_bridge(*args, admitted=proof))
        for field in ("criterion_id", "integration_commit", "execution_id", "execution_lifecycle", "fingerprints"):
            with self.subTest(field=field):
                altered = {**self.diagnosed, field: "foreign"}
                with self.assertRaises((WorkflowError, rc.RepairControlError, FileNotFoundError)):
                    fresh.resumption_bridge(self.run, altered, parent, self.provisional, pending["dispatch_id"])
        for key in ("original_acceptance", "worker_result"):
            altered = copy.deepcopy(self.diagnosed)
            altered["evidence_digests"][key] = "sha256:" + "0" * 64
            with self.assertRaises((WorkflowError, rc.RepairControlError)):
                fresh.resumption_bridge(self.run, altered, parent, self.provisional, pending["dispatch_id"])
        for key in ("generation", "completion_sha256", "suspension_chain"):
            altered = copy.deepcopy(proof)
            altered["obligations"][key] = list(reversed(altered["obligations"][key])) if key == "suspension_chain" else "0" * 64
            with self.assertRaises((WorkflowError, rc.RepairControlError)):
                fresh.resumption_bridge(*args, admitted=altered)
        with self.assertRaises((WorkflowError, rc.RepairControlError)):
            fresh.resumption_bridge(self.run, self.diagnosed, parent, self.provisional, "0" * 64)
        # Even an inventory receipt absent from mutable counters disqualifies
        # the zero-dispatch provisional edge. This is negative corruption only.
        injected = self.run / "repairs" / self.execution / "dispatches" / ("0" * 64 + ".json")
        write(injected, {"event_id": self.provisional["event_id"]})
        try:
            with self.assertRaisesRegex(WorkflowError, "already has a repair dispatch"):
                fresh.resumption_bridge(*args)
        finally:
            injected.unlink()
        self.assertEqual(rc._load_control(self.run, self.execution), control)



class AssertionUnionTests(unittest.TestCase):
    def test_reviewed_union_preserves_both_sides_and_normal_merge_ancestry(self):
        with tempfile.TemporaryDirectory(prefix="current-contract-union-test-") as temporary:
            root = Path(temporary).resolve()
            repo, evidence = root / "repo", root / "run"
            repo.mkdir(); evidence.mkdir()
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo, stderr=subprocess.DEVNULL, text=True).strip()
            git("init", "-b", "current")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.test")
            path = repo / "tests/test_oracle.py"
            path.parent.mkdir()
            path.write_text("def test_value():\n    assert 1 == 1\n")
            git("add", "-A"); git("commit", "-m", "base")
            git("branch", "retained")
            path.write_text("def test_value():\n    assert 1 == 1\n    assert 2 > 0\n")
            git("add", "-A"); git("commit", "-m", "current assertion")
            aggregate = git("rev-parse", "HEAD")
            git("checkout", "retained")
            path.write_text("def test_value():\n    assert 1 == 1\n    assert 3 > 0\n")
            git("add", "-A"); git("commit", "-m", "retained assertion")
            parent = git("rev-parse", "HEAD")
            with self.assertRaisesRegex(WorkflowError, "explicit assertion-union review"):
                fresh._merge_preview(repo, parent, aggregate, [], evidence, "")
            base = git("merge-base", parent, aggregate)
            blob = git("merge-file", "--union", "--object-id", git("rev-parse", parent+":tests/test_oracle.py"),
                       git("rev-parse", base+":tests/test_oracle.py"), git("rev-parse", aggregate+":tests/test_oracle.py"))
            raw = subprocess.check_output(["git", "cat-file", "blob", blob], cwd=repo)
            review = {"schema": "workflow/current-contract-merge-review-v1", "parent": parent,
                      "aggregate": aggregate, "files": {"tests/test_oracle.py": hashlib.sha256(raw).hexdigest()},
                      "code_review": "passed", "security_review": "passed",
                      "checks": "preserved both assertion sets; Python syntax passed"}
            write(evidence / "review.json", review)
            refs = [{"path": "review.json"}]
            preview = fresh._merge_preview(repo, parent, aggregate, refs, evidence, "")
            self.assertEqual(git("rev-parse", "HEAD"), parent)
            self.assertEqual(git("status", "--porcelain"), "")
            write(evidence / "review.json", {**review, "files": {"tests/test_oracle.py": "0" * 64}})
            with self.assertRaisesRegex(WorkflowError, "reviewed bytes"):
                fresh._merge_preview(repo, parent, aggregate, refs, evidence, "")
            write(evidence / "review.json", review)
            fresh._merge_baseline(repo, aggregate, preview)
            self.assertEqual(git("rev-parse", "HEAD^{tree}"), preview["tree"])
            self.assertEqual(git("show", "-s", "--format=%P", "HEAD").split(), [parent, aggregate])
            self.assertEqual(git("status", "--porcelain"), "")
            self.assertIn("assert 2 > 0", path.read_text())
            self.assertIn("assert 3 > 0", path.read_text())


if __name__ == "__main__":
    unittest.main()
