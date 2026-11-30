"""Real Git retained candidates; explicit synthetic coordinator/native fixtures."""

import unittest
from unittest import mock
from pathlib import Path

import workflow_unresolved_recovery as recovery
import workflow_continuation as continuation
import workflow_execution as engine
from workflow_state import WorkflowError, digest, read, write
import test_workflow_continuation as fixture_module

rc, repairs = fixture_module.rc, fixture_module.repairs


class RecoveryTests(unittest.TestCase):
    setUp = fixture_module.ContinuationTests.setUp
    queue = fixture_module.ContinuationTests.queue
    defer = fixture_module.ContinuationTests.defer

    def resume(self, *, cli=False):
        self.issue = self.queue()
        self.retained = self.defer()
        evidence = self.run / "evidence/recovery.json"
        write(evidence, {"observation": "Synthetic retained evidence for the fixture."})
        import hashlib
        self.references = [{"path": "evidence/recovery.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        def invoke(action, *args):
            import contextlib
            import io
            import json
            import workflow_intake
            out = io.StringIO()
            with mock.patch.object(workflow_intake, "native_session_id", return_value="deterministic-coordinator"), contextlib.redirect_stdout(out):
                code = workflow_intake.main(["--owner", "agentic-sdlc", action, "--run-dir", str(self.run), *args])
            self.assertEqual(code, 0, out.getvalue())
            return json.loads(out.getvalue())
        observed = (invoke("recovery-context", "--execution", "FEAT-001") if cli
                    else recovery.context(self.run, "FEAT-001", "deterministic-coordinator"))
        self.candidate = {"execution_id": "FEAT-001", "context_sha256": observed["context_sha256"],
            "question": "Which exact boundary caused the retained failure?",
            "hypothesis": "A bounded observation can distinguish fixture and implementation causes.",
            "evidence": self.references,
            "review": {"files": {}, "code_review": "passed", "security_review": "passed",
                       "checks": [{"command": "synthetic fixture qualification", "outcome": "passed"}]}}
        if cli:
            path = self.run / "context/resume.json"
            write(path, self.candidate)
            return invoke("resume-diagnosis", "--candidate", str(path))
        return recovery.resume(self.run, "deterministic-coordinator", self.candidate)

    def operation(self, action, arguments):
        return {"execution_id": "FEAT-001", "expected_head": recovery.current(self.run, "FEAT-001")["sha256"],
                "action": action, "arguments": arguments, "evidence": self.references}

    def admit(self):
        event = rc._load_event(self.run, "FEAT-001", rc._load_control(self.run, "FEAT-001")["current_event_id"])
        def invoke(action, arguments):
            value = recovery.operate(self.run, "deterministic-coordinator", self.operation(action, arguments))
            self.assertIsNone(value["payload"]["error"])
            return value["payload"]["result"]
        diagnosis = invoke("diagnosis", repairs.localized_diagnosis(event))["diagnosis"]
        classification = invoke("classify", {"event_id": event["event_id"],
            "diagnosis_id": diagnosis["diagnosis_id"]})["classification"]
        return invoke("admit", {"classification_id": classification["classification_id"],
            "remedy_scale": "localized", "hypothesis": "Fix the proven source mapping.",
            "evidence_reference": "evidence/recovery.json"})

    def test_diagnosis_admission_preserves_candidate_and_blocks_product(self):
        first = self.resume(cli=True)
        self.assertEqual(first, recovery.resume(self.run, "deterministic-coordinator", self.candidate))
        self.assertEqual(continuation.verify_deferred(self.run, "FEAT-001"), self.retained)
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], "deferred")
        with self.assertRaises(engine.ExecutionError):
            engine.seal_tdd_base(self.run, "FEAT-001", "test: forbidden")
        with self.assertRaisesRegex(rc.RepairControlError, "frozen"):
            rc.record_failure_event(self.run, repairs.failure_payload())
        import workflow_program_revision as program
        with self.assertRaises(WorkflowError):
            program._deferred(self.run, "FEAT-001", {})

    def test_observation_replay_accounts_exactly_once_without_repair(self):
        self.resume()
        before = rc._load_control(self.run, "FEAT-001")
        operation = self.operation("experiment", {
            "question": "Which boundary failed?", "hypothesis": "Captured stage distinguishes it.",
            "evidence_reference": "evidence/recovery.json", "information_gain": "decision_changing",
            "active_intervals": [[100, 107]]})
        value = recovery.operate(self.run, "deterministic-coordinator", operation)
        self.assertIsNone(value["payload"]["error"])
        self.assertEqual(value, recovery.operate(self.run, "deterministic-coordinator", operation))
        after = rc._load_control(self.run, "FEAT-001")
        self.assertEqual(after["active_blocker"]["active_seconds"], before["active_blocker"]["active_seconds"] + 7)
        self.assertEqual(after["feature_dispatches"], before["feature_dispatches"])
        self.assertEqual(after["invalidations"], before["invalidations"])
        continuation.verify_deferred(self.run, "FEAT-001")

    def test_interrupted_observation_requires_exact_replay(self):
        self.resume()
        operation = self.operation("experiment", {"question": "Boundary?", "hypothesis": "Stage distinguishes it.",
            "evidence_reference": "evidence/recovery.json", "information_gain": "decision_changing",
            "active_seconds_delta": 7})
        with mock.patch.object(recovery, "_append", side_effect=OSError("publication interrupted")):
            with self.assertRaises(OSError):
                recovery.operate(self.run, "deterministic-coordinator", operation)
        with self.assertRaises(WorkflowError):
            continuation.verify_deferred(self.run, "FEAT-001")
        changed = {**operation, "arguments": {**operation["arguments"], "active_seconds_delta": 8}}
        with self.assertRaisesRegex(WorkflowError, "interrupted"):
            recovery.operate(self.run, "deterministic-coordinator", changed)
        value = recovery.operate(self.run, "deterministic-coordinator", operation)
        self.assertIsNone(value["payload"]["error"])
        self.assertEqual(rc._load_control(self.run, "FEAT-001")["active_blocker"]["active_seconds"], 7)
        continuation.verify_deferred(self.run, "FEAT-001")

    def test_unknown_cause_cannot_admit_repair(self):
        self.resume()
        control = rc._load_control(self.run, "FEAT-001")
        operation = self.operation("admit", {"classification_id": control["current_classification_id"],
            "remedy_scale": "localized", "hypothesis": "Try again", "evidence_reference": "evidence/recovery.json"})
        outcome = recovery.operate(self.run, "deterministic-coordinator", operation)
        self.assertIn("causal diagnosis", outcome["payload"]["error"]["message"])
        self.assertEqual(control, rc._load_control(self.run, "FEAT-001"))
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], "deferred")

    def test_producer_control_before_result_replays_once(self):
        self.resume()
        operation = self.operation("experiment", {"question": "Boundary?", "hypothesis": "Stage distinguishes it.",
            "evidence_reference": "evidence/recovery.json", "information_gain": "decision_changing",
            "active_intervals": [[100, 107]]})
        put = recovery._put
        def cut(path, value):
            if path.parent.name == "results":
                raise OSError("result publication interrupted")
            return put(path, value)
        with mock.patch.object(recovery, "_put", side_effect=cut), self.assertRaises(OSError):
            recovery.operate(self.run, "deterministic-coordinator", operation)
        value = recovery.operate(self.run, "deterministic-coordinator", operation)
        self.assertIsNone(value["payload"]["error"])
        self.assertEqual(rc._load_control(self.run, "FEAT-001")["active_blocker"]["active_seconds"], 7)

    def test_foreign_session_stale_context_and_mutated_evidence_deny(self):
        self.resume()
        control = rc._load_control(self.run, "FEAT-001")
        with self.assertRaises(WorkflowError):
            recovery.checkpoint(self.run, "foreign-coordinator", {"execution_id": "FEAT-001",
                "stage": "observed", "evidence": self.references})
        with self.assertRaises(WorkflowError):
            recovery.resume(self.run, "deterministic-coordinator", {**self.candidate, "context_sha256": "0" * 64})
        write(self.run / "evidence/recovery.json", {"changed": True})
        with self.assertRaisesRegex(WorkflowError, "evidence changed"):
            recovery.operate(self.run, "deterministic-coordinator", self.operation("experiment", {}))
        self.assertEqual(control, rc._load_control(self.run, "FEAT-001"))

    def test_cli_checkpoint_roundtrip_and_unknown_error_exit(self):
        import contextlib
        import io
        import json
        import workflow_intake
        self.resume()
        path = self.run / "context/checkpoint.json"
        candidate = {"execution_id": "FEAT-001", "stage": "observed", "evidence": self.references}
        write(path, candidate)
        def invoke(action):
            out = io.StringIO()
            with mock.patch.object(workflow_intake, "native_session_id", return_value="deterministic-coordinator"), contextlib.redirect_stdout(out):
                code = workflow_intake.main(["--owner", "agentic-sdlc", action, "--run-dir", str(self.run), "--candidate", str(path)])
            return code, json.loads(out.getvalue())
        code, value = invoke("diagnostic-checkpoint")
        self.assertEqual(code, 0)
        self.assertEqual(read(self.run / value["path"])["evidence"], {r["path"]: r["sha256"] for r in self.references})
        write(path, {**candidate, "command": "unrestricted output is forbidden"})
        self.assertEqual(invoke("diagnostic-checkpoint")[0], 2)
        control = rc._load_control(self.run, "FEAT-001")
        write(path, self.operation("admit", {"classification_id": control["current_classification_id"],
            "remedy_scale": "localized", "hypothesis": "Try again", "evidence_reference": "evidence/recovery.json"}))
        code, value = invoke("recovery-operation")
        self.assertEqual(code, 2)
        self.assertIsNotNone(value["payload"]["error"])

    def test_evidence_symlink_and_public_mode_are_denied(self):
        self.resume()
        evidence = self.run / "evidence/recovery.json"
        evidence.chmod(0o644)
        with self.assertRaises(WorkflowError):
            recovery.checkpoint(self.run, "deterministic-coordinator", {"execution_id": "FEAT-001",
                "stage": "observed", "evidence": self.references})
        evidence.chmod(0o600)
        (self.run / "evidence/alias").symlink_to(self.run / "evidence", target_is_directory=True)
        refs = [{**self.references[0], "path": "evidence/alias/recovery.json"}]
        with self.assertRaises(WorkflowError):
            recovery.checkpoint(self.run, "deterministic-coordinator", {"execution_id": "FEAT-001",
                "stage": "observed", "evidence": refs})

    def test_history_change_denied_after_counted_admission(self):
        self.resume()
        self.admit()
        path = self.run / "unresolved-queue/controls" / (self.issue["repair_control_sha256"] + ".json")
        write(path, {**read(path), "tampered": True})
        with self.assertRaisesRegex(WorkflowError, "historical issue or control changed"):
            recovery.require_execution_open(self.run, "FEAT-001")

    def test_interrupted_admission_restoration_replays_without_new_charge(self):
        self.resume()
        restore = recovery._restore
        with mock.patch.object(recovery, "_restore", side_effect=OSError("before restoration")), self.assertRaises(OSError):
            self.admit()
        pending, = recovery._pending(self.run, "FEAT-001")
        candidate = read(pending)["candidate"]
        before = rc._load_control(self.run, "FEAT-001")
        def cut(*args):
            restore(*args)
            raise OSError("after restoration")
        with mock.patch.object(recovery, "_restore", side_effect=cut), self.assertRaises(OSError):
            recovery.operate(self.run, "deterministic-coordinator", candidate)
        value = recovery.operate(self.run, "deterministic-coordinator", candidate)
        self.assertEqual(value["state"], "recovering")
        self.assertEqual(digest(before), digest(rc._load_control(self.run, "FEAT-001")))
        self.assertEqual(before["active_blocker"]["total_attempts"], 1)

    def test_inherited_parents_and_invalidation_rows_survive_admission(self):
        def queue_with_parents():
            for number in range(4):
                event = rc.record_failure_event(self.run, repairs.failure_payload(
                    component=f"independent-parent-{number}",
                    independent="An independently observed source boundary requires this repair."))["event"]
                classification = rc.classify_failure(self.run, "FEAT-001", event["event_id"])["classification"]
                rc.begin_remediation(self.run, "FEAT-001", classification["classification_id"], "localized",
                                     "Correct this proven independent source boundary.", "evidence/parent.json")
            event = rc.record_failure_event(self.run, repairs.failure_payload(
                component="deferred-child", proposed=None, cause_status="unknown",
                independent="A separate unknown failure is isolated from the four retained repairs."))["event"]
            diagnosis = rc.record_diagnosis(self.run, repairs.unresolved_diagnosis(event))["diagnosis"]
            rc.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis["diagnosis_id"])
            return continuation.issues(self.run)[0]
        self.queue = queue_with_parents
        self.resume()
        before = rc._load_control(self.run, "FEAT-001")
        parents = {name: (self.run / "repairs/FEAT-001/suspended" / (name + ".json")).read_bytes()
                   for name in before["suspended_repairs"]}
        self.assertEqual(len(parents), 4)
        self.admit()
        after = rc._load_control(self.run, "FEAT-001")
        self.assertEqual(after["feature_dispatches"], before["feature_dispatches"] + 1)
        self.assertEqual(after["suspended_repairs"], before["suspended_repairs"])
        self.assertEqual(after["invalidations"][:len(before["invalidations"])], before["invalidations"])
        self.assertEqual(parents, {name: (self.run / "repairs/FEAT-001/suspended" / (name + ".json")).read_bytes()
                                   for name in parents})

    def test_exhausted_lifetime_budget_cannot_resume_diagnosis(self):
        event = rc.record_failure_event(self.run, repairs.failure_payload())["event"]
        for number in range(1, 11):
            diagnosis = None
            scale = "design" if number == 3 else "localized"
            if number > 1:
                payload = repairs.design_diagnosis(event) if scale == "design" else repairs.localized_diagnosis(event)
                payload["causal_chain"] = [f"Observation {number} enters mapper.", f"Boundary {number} selects stale value."]
                payload["evidence_references"] = [f"evidence/diagnosis-{number}"]
                diagnosis = rc.record_diagnosis(self.run, payload)["diagnosis"]["diagnosis_id"]
            classified = rc.classify_failure(self.run, "FEAT-001", event["event_id"], diagnosis)["classification"]
            attempt = rc.begin_remediation(self.run, "FEAT-001", classified["classification_id"], scale,
                f"Evidence-derived repair {number}.", f"evidence/repair-{number}")["attempt"]
            rc.complete_remediation(self.run, "FEAT-001", attempt["dispatch_id"], "failed_same_blocker",
                                    f"Original oracle {number} still fails.")
        self.defer()
        before = rc._load_control(self.run, "FEAT-001")
        with self.assertRaisesRegex(WorkflowError, "cannot renew an exhausted allowance"):
            recovery.context(self.run, "FEAT-001", "deterministic-coordinator")
        self.assertEqual(rc._load_control(self.run, "FEAT-001"), before)
        self.assertEqual(before["active_blocker"]["total_attempts"], 10)
        self.assertFalse(recovery.history(self.run, "FEAT-001"))

    def test_interrupted_redeferral_rechecks_evidence_and_replays_without_charge(self):
        self.resume()
        original = (self.run / "unresolved-queue/executions/FEAT-001.json").read_bytes()
        control = rc._load_control(self.run, "FEAT-001")
        candidate = {"execution_id": "FEAT-001",
                     "expected_head": recovery.current(self.run, "FEAT-001")["sha256"],
                     "reason": "missing_evidence", "evidence": self.references}
        put = recovery._put
        def cut(path, value):
            if path.parent.name == "candidates":
                raise OSError("before snapshot publication")
            return put(path, value)
        with mock.patch.object(recovery, "_put", side_effect=cut), self.assertRaises(OSError):
            recovery.defer(self.run, "deterministic-coordinator", candidate)
        evidence = self.run / "evidence/recovery.json"
        old_evidence = read(evidence)
        write(evidence, {"changed": True})
        with self.assertRaisesRegex(WorkflowError, "evidence changed"):
            recovery.defer(self.run, "deterministic-coordinator", candidate)
        write(evidence, old_evidence)
        with mock.patch.object(recovery, "_append", side_effect=OSError("after coordinator publication")), self.assertRaises(OSError):
            recovery.defer(self.run, "deterministic-coordinator", candidate)
        value = recovery.defer(self.run, "deterministic-coordinator", candidate)
        self.assertEqual(value, recovery.defer(self.run, "deterministic-coordinator", candidate))
        self.assertEqual(value["state"], "deferred")
        continuation.verify_deferred(self.run, "FEAT-001")
        self.assertEqual(original, (self.run / "unresolved-queue/executions/FEAT-001.json").read_bytes())
        self.assertEqual(control, rc._load_control(self.run, "FEAT-001"))

    def test_redeferral_preserves_original_and_reopens_only_diagnosis(self):
        self.resume()
        original = (self.run / "unresolved-queue/executions/FEAT-001.json").read_bytes()
        value = recovery.defer(self.run, "deterministic-coordinator", {
            "execution_id": "FEAT-001", "expected_head": recovery.current(self.run, "FEAT-001")["sha256"],
            "reason": "missing_evidence", "evidence": self.references})
        self.assertEqual(value["state"], "deferred")
        continuation.verify_deferred(self.run, "FEAT-001")
        import workflow_program_revision as program
        records = {}
        saved = program._deferred(self.run, "FEAT-001", records)
        self.assertTrue(records)
        self.assertTrue(saved)
        context = recovery.context(self.run, "FEAT-001", "deterministic-coordinator")
        resumed = recovery.resume(self.run, "deterministic-coordinator", {
            **self.candidate, "context_sha256": context["context_sha256"],
            "hypothesis": "A different evidence source can identify the earliest divergence."})
        self.assertEqual(resumed["sequence"], 3)
        self.assertEqual(original, (self.run / "unresolved-queue/executions/FEAT-001.json").read_bytes())
        self.assertEqual(rc._load_control(self.run, "FEAT-001")["active_blocker"]["total_attempts"], 0)
        self.admit()
        self.assertEqual(engine._load_coordinator(self.run, "FEAT-001")["status"], self.retained["coordinator"]["status"])
        self.assertEqual(rc._load_control(self.run, "FEAT-001")["active_blocker"]["total_attempts"], 1)


class StoppedRecoveryTests(unittest.TestCase):
    def test_real_stopped_worker_uses_actual_implementation_cause_and_helper_chain(self):
        from test_workflow_support_revision import SupportRevisionTests
        import workflow_support_revision as support
        helper = SupportRevisionTests()
        self.addCleanup(helper.doCleanups)
        fx = helper.fixture(deferred=True)
        f, assignment, receipt, termination, review, _, identities = fx
        run, execution = f.run_dir, "FEAT-001"
        continuation.defer_execution(run, f.session, execution)
        old_control = rc._load_control(run, execution)
        old_event = rc._load_event(run, execution, old_control["current_event_id"])
        evidence = run / "evidence/recovery.json"
        write(evidence, {"observed": "Synthetic source counterfactual localized the implementation defect."})
        import hashlib
        refs = [{"path": "evidence/recovery.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        context = recovery.context(run, execution, f.session)
        recovery.resume(run, f.session, {"execution_id": execution, "context_sha256": context["context_sha256"],
            "question": "Which source mapping caused the failure?", "hypothesis": "The retained mapping selects a stale value.",
            "evidence": refs, "review": {key: read(review)[key] for key in ("files", "code_review", "security_review", "checks")}})
        def operation(action, arguments):
            result = recovery.operate(run, f.session, {"execution_id": execution,
                "expected_head": recovery.current(run, execution)["sha256"], "action": action,
                "arguments": arguments, "evidence": refs})
            self.assertIsNone(result["payload"]["error"])
            return result["payload"]["result"]
        diagnosis = operation("diagnosis", repairs.localized_diagnosis(old_event))["diagnosis"]
        classification = operation("classify", {"event_id": old_event["event_id"],
                                    "diagnosis_id": diagnosis["diagnosis_id"]})["classification"]
        self.assertEqual(classification["classification"], "IMPLEMENTATION_DEFECT")
        attempt = operation("admit", {"classification_id": classification["classification_id"],
            "remedy_scale": "localized", "hypothesis": "Repair the proven synthetic source mapping.",
            "evidence_reference": "evidence/recovery.json"})["attempt"]
        self.assertEqual(attempt["ordinal"], 1)
        self.assertFalse(recovery.frozen(run, execution))
        self.assertEqual(read(receipt)["worker_result"]["status"], "blocked")
        with mock.patch("workflow_transition.runtime_session_identity", return_value=f.session):
            helper.assert_exact_revision_completes((f, assignment, receipt, termination, review, attempt, identities))
        selected = read(engine.assignment_path(run, execution, "WAVE-001", "TASK-001"))
        receipt_value = support._selected_revision(run, selected)[0]
        self.assertEqual(receipt_value["repair_authority"]["classification"], "IMPLEMENTATION_DEFECT")
        self.assertIn("unresolved_recovery", receipt_value)
        stopped = recovery._anchor(run, execution)["historical_deferral"]["stopped_writers"]["tasks"]["WAVE-001/TASK-001"]
        for name in ("assignment_path", "receipt_path", "termination_path"):
            path = run / stopped[name]
            original = read(path)
            write(path, {**original, "tampered": True})
            with self.assertRaisesRegex(WorkflowError, "historical stopped-writer evidence changed"):
                recovery.require_execution_open(run, execution)
            write(path, original)
        rc.complete_remediation(run, execution, attempt["dispatch_id"], "succeeded", "evidence/recovery.json")
        candidate = {"execution_id": execution, "expected_head": recovery.current(run, execution)["sha256"],
                     "oracle": {"kind": "task", "wave_id": "WAVE-001", "task_id": "TASK-001"}, "evidence": refs}
        resolved = recovery.resolve(run, f.session, candidate)
        self.assertEqual(resolved["state"], "resolved")
        self.assertEqual(resolved, recovery.resolve(run, f.session, candidate))
        continuation.require_resolved(run)
        self.assertEqual(len(continuation.issues(run)), 1)
        self.assertFalse((run / "delivery/FEAT-001/completion.json").exists())
        completion_path = run / "repairs/FEAT-001/completions" / (attempt["dispatch_id"] + ".json")
        completed = read(completion_path)
        write(completion_path, {**completed, "tampered": True})
        with self.assertRaisesRegex(WorkflowError, "resolved issue evidence changed"):
            continuation.require_resolved(run)


class IntegratedRecoveryTests(unittest.TestCase):
    def test_integrated_failed_wave_resumes_diagnosis_and_original_corrective_oracle(self):
        import test_workflow_execution as fixtures
        f = fixtures.GitLifecycleTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.addCleanup(f.doCleanups)
        _, _, _, _, _ = f.integrated_failure_fixture(deferred=True)
        run, execution, session = f.run_dir, "FEAT-001", "deterministic-coordinator"
        continuation.defer_execution(run, session, execution)
        original = (run / "unresolved-queue/executions/FEAT-001.json").read_bytes()
        self.assertNotIn("stopped_writers", read(run / "unresolved-queue/executions/FEAT-001.json"))
        evidence = run / "evidence/recovery.json"
        write(evidence, {"proof": "Synthetic combined oracle source localization."})
        import hashlib
        refs = [{"path": "evidence/recovery.json", "sha256": hashlib.sha256(evidence.read_bytes()).hexdigest()}]
        import workflow_impact as impact
        pointer = read(run / "objective-impact/execution/FEAT-001.json")
        old_basis = read(run / pointer["path"])
        identities = dict(old_basis["identities"])
        changed = str(Path(recovery.__file__).with_name("workflow_progress.py"))
        identities[changed] = "f" * 64
        patch = mock.patch.object(impact, "_identity_files", return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        helper_delta = {changed: {"before": old_basis["identities"][changed], "after": identities[changed]}}
        context = recovery.context(run, execution, session)
        recovery.resume(run, session, {"execution_id": execution, "context_sha256": context["context_sha256"],
            "question": "Which combined source behavior failed?", "hypothesis": "The mapper selected stale data.",
            "evidence": refs, "review": {"files": helper_delta, "code_review": "passed", "security_review": "passed",
                "checks": [{"command": "synthetic unchanged helper review", "outcome": "passed"}]}})
        event = rc._load_event(run, execution, rc._load_control(run, execution)["current_event_id"])
        def operation(action, arguments):
            result = recovery.operate(run, session, {"execution_id": execution,
                "expected_head": recovery.current(run, execution)["sha256"], "action": action,
                "arguments": arguments, "evidence": refs})
            self.assertIsNone(result["payload"]["error"])
            return result["payload"]["result"]
        diagnosis = operation("diagnosis", repairs.localized_diagnosis(event))["diagnosis"]
        classification = operation("classify", {"event_id": event["event_id"],
                                                "diagnosis_id": diagnosis["diagnosis_id"]})["classification"]
        attempt = operation("admit", {"classification_id": classification["classification_id"],
            "remedy_scale": "localized", "hypothesis": "Select accepted data in the proven source mapper.",
            "evidence_reference": "evidence/recovery.json"})["attempt"]
        # Integrated history has no unfinished worker assignment. Adopt the
        # reviewed closure through its ordinary drained same-plan owner.
        fixtures.replan_future(run, execution, f.plan, None)
        new_pointer = read(run / "objective-impact/execution/FEAT-001.json")
        self.assertNotEqual(pointer, new_pointer)
        new_basis = read(run / new_pointer["path"])
        self.assertEqual({k: v for k, v in old_basis.items() if k != "identities"},
                         {k: v for k, v in new_basis.items() if k != "identities"})
        failed = engine.fail_wave(run, execution, "WAVE-002", classification["classification_id"],
                                  attempt["dispatch_id"], "original combined oracle failed")
        addition = f"""

### TASK-004

- Requirements: REQ-001
- Goal: correct the original combined oracle
- Depends on: TASK-003
- Write claims: exact: src/c.py
- Conflict domains: code:c
- Validation: original oracle and combined tests
- Done criteria: original oracle passes
- Rollback or stop conditions: stop on changed repair identity
- Diagnosis: {diagnosis['diagnosis_id']}
- Regression oracle: {diagnosis['regression_oracle']}
"""
        plan = run / "plans/FEAT-001.plan.v2.md"
        plan.write_text(fixtures.PLAN.replace("Plan v1", "Plan v2") + addition)
        plan.with_suffix(".md.lock").write_text("locked\n")
        import copy
        import workflow_task_acceptance as acceptance
        from test_workflow_task_acceptance import criterion
        policy = copy.deepcopy(old_basis["task_acceptance_policy"])
        policy["tasks"]["TASK-004"] = {"requires": [], "criteria": [criterion("corrected-value", code=
            "from pathlib import Path; assert Path('src/c.py').read_text().strip() == 'VALUE = 4'")]}
        write(acceptance.policy_path(plan), policy)
        fixtures.replan_future(run, execution, plan, None)
        assignment, = engine.prepare_wave(run, execution, "WAVE-003")
        f.start_assignment(assignment, "WAVE-003")
        (Path(assignment["worktree"]) / "src/c.py").write_text("VALUE = 4\n")
        produced = acceptance.produce(engine.assignment_path(run, execution, "WAVE-003", "TASK-004"),
                                      "test-session-WAVE-003-TASK-004")
        self.assertEqual(produced["outcome"], "passed")
        fixtures.finish_task(run, execution, "WAVE-003", "TASK-004", "original oracle passed", "review passed",
            "fix: original mapping", summary="corrected original oracle", regression_oracle_evidence={
                "oracle": diagnosis["regression_oracle"], "outcome": "passed", "evidence_reference": "evidence/recovery.json"})
        engine.integrate_wave(run, execution, "WAVE-003")
        fixtures.complete_wave(run, execution, "WAVE-003", "combined original oracle passed", session=session)
        rc.complete_remediation(run, execution, attempt["dispatch_id"], "succeeded", "evidence/recovery.json")
        resolved = recovery.resolve(run, session, {"execution_id": execution,
            "expected_head": recovery.current(run, execution)["sha256"],
            "oracle": {"kind": "wave", "wave_id": "WAVE-002"}, "evidence": refs})
        self.assertEqual(resolved["state"], "resolved")
        continuation.require_resolved(run)
        self.assertEqual(original, (run / "unresolved-queue/executions/FEAT-001.json").read_bytes())
        self.assertEqual(read(engine.wave_path(run, execution, "WAVE-002"))["combined_failure"], failed["combined_failure"])
        self.assertGreater(len(resolved["payload"]["records"]), 9)
        for relative in resolved["payload"]["records"]:
            with self.subTest(record=relative):
                path = run / relative
                original_value = read(path)
                write(path, {**original_value, "tampered": True})
                with self.assertRaisesRegex(WorkflowError, "resolved issue evidence changed"):
                    continuation.require_resolved(run)
                with self.assertRaisesRegex(WorkflowError, "resolved issue evidence changed"):
                    recovery.require_execution_open(run, execution)
                write(path, original_value)
        continuation.require_resolved(run)


class SharedStoppedRecoveryTests(unittest.TestCase):
    resume = RecoveryTests.resume
    operation = RecoveryTests.operation
    # Exercise the actual shared two-worker shape rather than inventing a
    # successful single-slot admission for a broader retained allocation.
    def test_multiple_stopped_tasks_deny_before_count_or_capacity_effects(self):
        from test_workflow_stopped_deferral import StoppedDeferralTests
        helper = StoppedDeferralTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        assignments = helper.stopped()
        registry = helper.shared(assignments)
        helper.defer()
        self.run = helper.run
        self.queue = lambda: continuation.issues(self.run)[0]
        self.defer = lambda: continuation.verify_deferred(self.run, "FEAT-001")
        self.resume()
        before, capacity = rc._load_control(self.run, "FEAT-001"), read(registry)
        with self.assertRaisesRegex(WorkflowError, "one remaining stopped task"):
            recovery.operate(self.run, "deterministic-coordinator", self.operation("admit", {
                "classification_id": before["current_classification_id"], "remedy_scale": "localized",
                "hypothesis": "No invented single-slot capacity", "evidence_reference": "evidence/recovery.json"}))
        self.assertEqual(rc._load_control(self.run, "FEAT-001"), before)
        self.assertEqual(read(registry), capacity)
        self.assertFalse(recovery._pending(self.run, "FEAT-001"))


class RecoveryProgressTests(unittest.TestCase):
    def test_diagnosis_masks_retained_claims_and_preserves_native_unknown(self):
        import copy
        import workflow_progress as progress
        from test_workflow_progress import NOW, sample
        state = sample(2)
        state["executions"][0].update(status="deferred", recovery_state="diagnosing")
        before = copy.deepcopy(state)
        value = progress.view(state, NOW)
        self.assertEqual(state, before)
        self.assertEqual(value["counts"]["workflow_claims"], 0)
        self.assertEqual(value["counts"]["reserved"], 0)
        self.assertIsNone(value["counts"]["native_running"])
        self.assertIn("diagnosis only; frozen", value["tree"])
        self.assertIn("counted recovery admission", value["next"])


if __name__ == "__main__":
    unittest.main()
