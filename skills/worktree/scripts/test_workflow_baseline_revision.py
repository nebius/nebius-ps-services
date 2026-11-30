"""Real-Git same-task baseline repair; native and formatter facts are fixtures."""
from pathlib import Path
import unittest
from unittest import mock

import test_workflow_helper_cohort as cohort_fixtures
import test_workflow_validation_revision as format_fixtures
import workflow_baseline_revision as baseline
import workflow_execution as engine
import workflow_impact as impact
import workflow_objectives as objectives
import workflow_reconcile as reconcile
import workflow_support_revision as support
import workflow_validation_revision as mechanical
from workflow_state import WorkflowError, digest, read, write


class BaselineRevisionTests(unittest.TestCase):
    name = format_fixtures.LocalImportOrderRevisionTests.name
    original = format_fixtures.LocalImportOrderRevisionTests.original
    formatted = format_fixtures.LocalImportOrderRevisionTests.formatted

    def setUp(self):
        self.helper = cohort_fixtures.HelperCohortTests()
        self.addCleanup(self.helper.doCleanups)
        seal = engine.seal_tdd_base
        policy = self.helper.policy
        result_write = cohort_fixtures.fixtures.DirectExecutionTests.result_write

        def add_baseline(run, execution, message):
            integration = Path(engine._load_coordinator(run, execution)["integration_worktree"])
            (integration / "tests").mkdir(exist_ok=True)
            (integration / self.name).write_bytes(self.original)
            (integration / "tests/formatting.toml").write_text("line-length = 88\n")
            for name in (("a.txt", "b.txt") if execution == "FEAT-001" else ("x.txt", "y.txt")):
                (integration / name).write_text("RESULT = 0\n")
            return seal(run, execution, message)

        def baseline_policy(plan):
            if plan.name.startswith("FEAT-001"):
                plan.write_text(plan.read_text().replace("exact: a.txt", "exact: a.txt; exact: candidate.bin"))
                if self._testMethodName == "test_same_tasks_preserve_history_and_recover_original_acceptance_then_helper":
                    plan.write_text(plan.read_text() + "\n### TASK-003\n\n- Requirements: none\n"
                        "- Goal: consume both admitted behaviors\n- Depends on: TASK-001, TASK-002\n"
                        "- Write claims: exact: c.txt\n- Conflict domains: runtime:test-c\n"
                        "- Validation: verify task identifier\n- Done criteria: expected identifier is present\n"
                        "- Rollback or stop conditions: stop on changed scope\n")
                    from test_workflow_fixture import seed_validation
                    from workflow_validation import plan_path
                    seed_validation(plan)
                    checks = read(plan_path(plan))
                    checks["task_checks"]["TASK-003"] = checks["task_checks"]["TASK-001"]
                    write(plan_path(plan), checks)
            else:
                plan.write_text(plan.read_text().replace("exact: candidate.bin", "exact: peer-candidate.bin")
                                .replace("exact: c.txt", "exact: z.txt"))
            policy(plan)
            if plan.name.startswith("FEAT-001"):
                from workflow_task_acceptance import policy_path
                value = read(policy_path(plan))
                criterion = value["tasks"]["TASK-002"]["criteria"][0]
                criterion["check"]["definition"]["argv"][-1] += (
                    "; import hashlib; assert hashlib.sha256(Path(" + repr(self.name)
                    + ").read_bytes()).hexdigest() == " + repr(engine.sha256_bytes(self.formatted)))
                if "TASK-003" in value["tasks"]:
                    value["tasks"]["TASK-003"]["requires"] = ["TASK-001-content", "TASK-002-content"]
                write(policy_path(plan), value)

        def binary_candidate(fixture, assignment):
            result_write(fixture, assignment)
            if assignment["execution_id"] == "FEAT-001" and assignment["task_id"] == "TASK-001":
                path = Path(assignment["worktree"]) / "candidate.bin"
                path.write_bytes(b"\0retained untracked candidate\xff\n")
                path.chmod(0o600)

        self.helper.policy = baseline_policy
        with mock.patch.object(engine, "seal_tdd_base", side_effect=add_baseline), \
                mock.patch.object(cohort_fixtures.fixtures.DirectExecutionTests, "result_write", binary_candidate):
            self.f = self.helper.fixture()
        self.helper.adopt()
        self.run = self.f.run_dir
        self.owner = support._repair_owner()
        from workflow_phase import current
        from test_workflow_fixture import phase_checkpoint
        for execution in self.helper.bases:
            phase = current(self.run, execution)
            basis = read(self.run / "objective-impact/execution" / (execution + ".json"))["sha256"]
            phase["fingerprint_ids"] = ["basis:sha256:" + basis if item.startswith("basis:") else item
                                        for item in phase["fingerprint_ids"]]
            phase_checkpoint(self.run, phase, session=self.f.session)
        from test_repair_control import failure_payload
        payload = failure_payload(proposed="VALIDATION_DEFECT", component="frozen baseline",
            operation="format accepted tests", error_class="I001", source_boundary="function local imports",
            independent="Exact baseline formatting failure is independent of the suspended helper contention.")
        for key in ("execution_id", "phase", "execution_lifecycle", "integration_commit", "fingerprints"):
            payload.pop(key)
        self.profile = self.helper.records[("FEAT-001", "TASK-002")]
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            self.event = self.owner.capture_worker_failure(self.run, "FEAT-001", "WAVE-001", "TASK-002",
                read(self.profile[2])["receipt_sha256"], payload)["event"]
            self.classification = self.owner.classify_failure(self.run, "FEAT-001", self.event["event_id"])["classification"]
            self.dispatch = self.owner.begin_remediation(self.run, "FEAT-001", self.classification["classification_id"],
                "localized", "Correct only exact reviewed baseline imports; retain original acceptance.",
                "evidence/fixture-baseline.json")["attempt"]
        self.integration = Path(engine._load_coordinator(self.run, "FEAT-001")["integration_worktree"])
        self.parent = engine.head(self.integration)
        self.tool = self.f.root / "fixture-formatter"
        self.tool.write_text("synthetic formatter identity; never executed\n")
        self.observation = self.run / "evidence/baseline-formatter-observation.json"
        write(self.observation, {"before": "failed", "after": "passed", "fixture": True})
        self.formatter_path = self.run / "evidence/baseline-formatter.json"
        self.formatter = {"schema": mechanical.DECLARATION,
            "files": {self.name: {"before": {"mode": "100644", "sha256": engine.sha256_bytes(self.original)},
                                  "formatted_sha256": engine.sha256_bytes(self.formatted)}},
            "local_import_order": {self.name: ["test_profile"]},
            "formatter": {"name": "synthetic-formatter", "version": "1", "argv": ["check", "stdin"],
                "executable": {"path": str(self.tool), "sha256": engine.sha256_bytes(self.tool.read_bytes())},
                "configs": {"tests/formatting.toml": engine.sha256_bytes(
                    (self.integration / "tests/formatting.toml").read_bytes())}},
            "evidence": {"path": str(self.observation), "sha256": engine.sha256_bytes(self.observation.read_bytes())}}
        write(self.formatter_path, self.formatter)
        self.selected = {key: read(engine.assignment_path(self.run, key[0], "WAVE-001", key[1]))
                         for key in self.helper.records}
        self.control_paths = [self.owner._control_path(self.run, execution) for execution in self.helper.bases]
        self.controls = {path: path.read_bytes() for path in self.control_paths}
        paths = [item for row in self.helper.records.values() for item in (row[2], row[3])]
        paths.extend((self.run / "execution").glob("*/assignments/*/*.json"))
        paths.extend((self.run / "bases").glob("*/*.json"))
        self.original_evidence = {path: path.read_bytes() for path in paths}

    def prepare(self):
        return baseline.prepare(self.run, "FEAT-001", self.classification["classification_id"],
                                self.dispatch["dispatch_id"], self.formatter_path, self.f.session)

    def review(self, prepared):
        (self.integration / self.name).write_bytes(self.formatted)
        self.review_path = self.run / "evidence/baseline-review.json"
        files = {self.name: {"before": prepared["validation_files"][self.name],
                            "after": {"mode": "100644", "sha256": engine.sha256_bytes(self.formatted)}}}
        self.effect_evidence = self.run / "evidence/baseline-import-effect-evidence.json"
        write(self.effect_evidence, {"fixture": "Synthetic TDD owner review; not native product qualification."})
        effects = self.run / "evidence/baseline-import-effects.json"
        write(effects, {"schema": mechanical.IMPORT_REVIEW, "formatter_sha256": digest(self.formatter),
            "files": files, "functions": self.formatter["local_import_order"], "reviewer_role": "sdlc-tdd",
            "test_inventory_unchanged": True, "import_effects": {self.name: {"test_profile": {
                "reason": "Fixture binds exact import-effect review independently of AST equivalence.",
                "evidence": [{"path": str(self.effect_evidence),
                              "sha256": engine.sha256_bytes(self.effect_evidence.read_bytes())}]}}}})
        write(self.review_path, {"schema": mechanical.REVIEW, "prepare_sha256": prepared["sha256"],
            "formatter_sha256": digest(self.formatter), "files": files, "criteria_unchanged": True,
            "diff_reviewed": True, "source_semantics_unchanged": True,
            "reason": "Exact reviewed local-import permutation with every other test statement unchanged.",
            "local_import_order_review": {"path": str(effects), "sha256": engine.sha256_bytes(effects.read_bytes())}})

    def seal(self):
        return baseline.seal(self.run, "FEAT-001", self.dispatch["dispatch_id"], self.review_path,
                             "style: correct reviewed baseline imports", self.f.session)

    def assert_history(self):
        self.assertEqual(self.original_evidence, {path: path.read_bytes() for path in self.original_evidence})

    def observed(self):
        from workflow_dispatch_status import dispatch_status
        return dispatch_status(self.run, session=self.f.session)

    def test_same_tasks_preserve_history_and_recover_original_acceptance_then_helper(self):
        prepared = self.prepare()
        self.assertEqual(self.prepare(), prepared)
        self.review(prepared)
        publication = self.seal()
        self.assertEqual(self.seal(), publication)
        self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})
        self.assert_history()
        self.assertEqual(len(prepared["repair_chain"]["entries"]), 2)
        for row in publication["members"]:
            key = tuple(row["key"])
            assignment = read(engine.assignment_path(self.run, *key))
            old = self.selected[(key[0], key[2])]
            self.assertEqual(assignment["base_head"], publication["head"])
            self.assertEqual(assignment["task_acceptance"], old["task_acceptance"])
            self.assertEqual(assignment["basis_sha256"], old["basis_sha256"])
            self.assertEqual(engine.head(Path(assignment["worktree"])), publication["head"])
            self.assertEqual(read(engine.task_path(self.run, *key))["attempt"], 1)
            self.assertEqual((Path(assignment["worktree"]) / self.name).read_bytes(), self.formatted)
            self.assertEqual(baseline.pending_context(self.run, assignment, read(engine.task_path(self.run, *key)))
                             ["old_assignment"], self.helper.records[(key[0], key[2])][0])
        self.assertEqual(self.observed()["status"], "observed")
        from workflow_task_claims import inventory
        _tasks, active, reserved, _waves = inventory(self.run)
        self.assertEqual(len(active), 4)
        self.assertTrue(reserved <= active)
        self.assertEqual({tuple(row["key"]) for row in prepared["global_members"]}, active)
        candidate = Path(self.selected[("FEAT-001", "TASK-001")]["worktree"]) / "candidate.bin"
        self.assertEqual(candidate.read_bytes(), b"\0retained untracked candidate\xff\n")
        self.assertEqual(candidate.stat().st_mode & 0o777, 0o600)
        # Historical observation must not execute Git; live recovery has its own checks.
        with mock.patch.object(baseline, "_git", side_effect=AssertionError("historical observer ran Git")), \
                mock.patch.object(baseline, "_git_bytes", side_effect=AssertionError("historical observer ran Git")):
            for row in publication["members"]:
                baseline.revision(self.run, "FEAT-001", row["receipt"]["revision_id"])
            self.assertEqual(self.observed()["status"], "observed")
        target = read(engine.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-002"))
        approval = reconcile.authorize_recovery(self.run, "FEAT-001", "WAVE-001", "TASK-002", self.profile[3],
            self.f.session, objectives.session_hash("fresh-profile"))
        self.assertEqual(approval["repair_authority"]["dispatch_id"], self.dispatch["dispatch_id"])
        engine.recover_task(self.run, "FEAT-001", "WAVE-001", "TASK-002", "fresh-profile", Path(target["scope_cwd"]),
                            expected_attempt=1, confirmed_stopped=True)
        from workflow_task_acceptance import produce
        accepted = produce(engine.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-002"), "fresh-profile")
        self.assertEqual(accepted["outcome"], "passed")
        receipt, termination, _ = self.f.result_ingest(target)
        self.f.result_finish(target, receipt, termination)
        engine.admit_task(self.run, "FEAT-001", "WAVE-001", "TASK-002", termination)
        self.assertEqual(read(engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-002"))["status"], "finished")
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            completed = self.owner.complete_remediation(self.run, "FEAT-001", self.dispatch["dispatch_id"],
                "succeeded", "evidence/fixture-baseline-original-acceptance")
        self.assertEqual(completed["resumed_dispatch_id"], self.helper.authorities["FEAT-001"]["dispatch_id"])
        cache = read(engine.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001"))
        reconcile.authorize_recovery(self.run, "FEAT-001", "WAVE-001", "TASK-001",
            self.helper.records[("FEAT-001", "TASK-001")][3], self.f.session, objectives.session_hash("fresh-cohort"))
        engine.recover_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", "fresh-cohort", Path(cache["scope_cwd"]),
                            expected_attempt=1, confirmed_stopped=True)
        self.assertEqual(produce(engine.assignment_path(self.run, "FEAT-001", "WAVE-001", "TASK-001"),
                                 "fresh-cohort")["outcome"], "passed")
        # Exercise exact cohort -> baseline ancestry in the original heartbeat owner.
        heartbeat = engine.heartbeat_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", cache["assignment_digest"],
                                          "implementing", "fresh-cohort", Path(cache["scope_cwd"]))
        self.assertEqual(heartbeat["status"], "ACTIVE")
        dispatch, qualified = self.qualify_heartbeat(cache, heartbeat)
        receipt, termination, _ = self.f.result_ingest(cache)
        self.f.result_finish(cache, receipt, termination)
        engine.admit_task(self.run, "FEAT-001", "WAVE-001", "TASK-001", termination)
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            self.owner.complete_remediation(self.run, "FEAT-001", dispatch, "succeeded", qualified["qualification_path"])
        self.recover_covered_peer(dispatch, qualified)
        integrated = engine.integrate_wave(self.run, "FEAT-001", "WAVE-001")
        from test_workflow_fixture import complete_wave
        complete_wave(self.run, "FEAT-001", "WAVE-001", "original combined validation", session=self.f.session)
        with self.assertRaises(engine.ExecutionError) as readiness:
            engine.prepare_wave(self.run, "FEAT-001", "WAVE-002")
        self.assertEqual(readiness.exception.code, "STEERING_PENDING")
        # New repair decision evidence requires the normal steering owner.
        # This is synthetic phase completion, not a bypass in the baseline owner.
        from test_workflow_fixture import seed_readiness
        seed_readiness(self.run, "FEAT-001", self.f.plan, session=self.f.session)
        from workflow_capacity import effective, observe
        from workflow_task_claims import select
        replay, eligible, occupied = select(self.run, "FEAT-001", "WAVE-002", ["TASK-003"])
        self.assertEqual((replay, eligible, occupied), ([], ["TASK-003"], 2))
        # The long fixture may outlive its initial native inventory. Preserve
        # conservative stale-observation behavior, then perform the coordinator's
        # ordinary fresh observation. These native facts are explicitly synthetic.
        observed_slots = effective(self.run, 8)
        if observed_slots <= occupied:
            self.assertEqual(engine.prepare_wave(self.run, "FEAT-001", "WAVE-002"), [])
            self.assertEqual(read(engine.wave_path(self.run, "FEAT-001", "WAVE-002"))["ready_task_ids"], ["TASK-003"])
        print("BASELINE_CAPACITY_FIXTURE", {"native_slots_before_refresh": observed_slots,
                                           "occupied": occupied, "eligible": eligible})
        observe(self.run, native_slots=8, evidence="Synthetic fixture native inventory; no live process observation.",
                session=self.f.session)
        self.assertEqual(effective(self.run, 8), 8)
        dependent = engine.prepare_wave(self.run, "FEAT-001", "WAVE-002")
        self.assertEqual(len(dependent), 1)
        self.assertEqual(dependent[0]["task_id"], "TASK-003")
        self.assertEqual(dependent[0]["base_head"], integrated["integration_head"])
        self.assertEqual(dependent[0]["task_acceptance"]["requires"], ["TASK-001-content", "TASK-002-content"])
        self.assertEqual(dependent[0]["task_acceptance"],
                         prepared["basis"]["task_acceptance_policy"]["tasks"]["TASK-003"])
        handoff = read(Path(dependent[0]["incoming_handoff_path"]))
        self.assertEqual(handoff["dependencies"], ["TASK-001", "TASK-002"])
        self.assertEqual(len(handoff["predecessors"]), 2)
        self.assertEqual({row["task_id"] for row in handoff["predecessors"]}, {"TASK-001", "TASK-002"})
        from workflow_task_acceptance import verify_task
        for predecessor in handoff["predecessors"]:
            assignment = read(engine.assignment_path(self.run, "FEAT-001", "WAVE-001", predecessor["task_id"]))
            result = read(engine.result_path(self.run, "FEAT-001", "WAVE-001", predecessor["task_id"]))
            self.assertEqual(predecessor["assignment_digest"], assignment["assignment_digest"])
            self.assertEqual(predecessor["result_digest"], result["result_digest"])
            self.assertEqual(predecessor["acceptance_receipt_sha256"], result["acceptance_receipt_sha256"])
            self.assertRegex(result["task_acceptance_receipt_sha256"], r"^[a-f0-9]{64}$")
            self.assertEqual(result["task_acceptance_receipt_sha256"],
                             verify_task(assignment, result["attempt"], result["tree"]))
        self.assertEqual(self.observed()["status"], "observed")
        self.assert_history()

    def qualify_heartbeat(self, cache, heartbeat):
        observation = self.run / "evidence/baseline-heartbeat.json"
        value = {"schema": "agentic-sdlc/helper-native-observation-v1", "boundary": "worker-heartbeat",
            "native_call_id": "synthetic-baseline-fixture", "command": [
                str(Path(engine.__file__).with_name("workflow_transition.py")), "task-heartbeat",
                "--run-dir", str(self.run), "--execution", "FEAT-001", "--wave", "WAVE-001",
                "--task", "TASK-001", "--assignment-digest", cache["assignment_digest"], "--phase", "implementing"],
            "assignment_digest": cache["assignment_digest"], "attempt": 2,
            "native_session_sha256": objectives.session_hash("fresh-cohort"), "result": heartbeat}
        write(observation, value)
        dispatch = self.helper.authorities["FEAT-001"]["dispatch_id"]
        review = self.run / "context/baseline-heartbeat-review.json"
        write(review, {"schema": "agentic-sdlc/helper-operation-review-v1", "execution_id": "FEAT-001",
            "wave_id": "WAVE-001", "task_id": "TASK-001", "dispatch_id": dispatch,
            "source_operation": self.helper.events["FEAT-001"]["operation"],
            "source_boundary": self.helper.events["FEAT-001"]["source_boundary"],
            "operations": [{"boundary": "worker-heartbeat", "observation_path": str(observation),
                            "observation_sha256": digest(value), "helpers": [str(Path(engine.__file__))]}],
            "code_review": "passed", "security_review": "passed"})
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            qualified = self.owner.qualify_helper_operations(self.run, "FEAT-001", dispatch, review)
        return dispatch, qualified

    def recover_covered_peer(self, dispatch, qualified):
        """A completed baseline-selected donor covers only its exact helper peer."""
        completion = read(self.owner._repair_root(self.run, "FEAT-001") / "completions" / (dispatch + ".json"))
        _original, _prior, blocked, termination = self.helper.records[("FEAT-002", "TASK-002")]
        selected = read(engine.assignment_path(self.run, "FEAT-002", "WAVE-001", "TASK-002"))
        receipt = support._selected_revision(self.run, selected)[0]
        review_path = self.run / "context/baseline-donor-peer-review.json"
        write(review_path, {"schema": "agentic-sdlc/helper-peer-coverage-review-v1", "cohort_id": receipt["cohort_id"],
            "sources": [{"execution_id": "FEAT-001", "dispatch_id": dispatch,
                "qualification_id": qualified["qualification_id"], "completion_sha256": completion["sha256"]}],
            "peers": [{"execution_id": "FEAT-002", "wave_id": "WAVE-001", "task_id": "TASK-002",
                "worker_result_receipt_sha256": read(blocked)["receipt_sha256"], "boundary": "worker-heartbeat",
                "helpers": [str(Path(engine.__file__))], "source_qualification_ids": [qualified["qualification_id"]],
                "failure": self.helper.helper_failure(), "diagnosis": None}],
            "code_review": "passed", "security_review": "passed"})
        controls = {path: path.read_bytes() for path in self.control_paths}
        with mock.patch("workflow_transition.runtime_session_identity", return_value=self.f.session):
            covered = self.owner.publish_helper_peer_coverage(self.run, review_path)
        self.assertEqual(controls, {path: path.read_bytes() for path in controls})
        approval = reconcile.authorize_recovery(self.run, "FEAT-002", "WAVE-001", "TASK-002", termination,
            self.f.session, objectives.session_hash("fresh-baseline-covered-peer"))
        self.assertEqual(approval["repair_authority"]["kind"], "helper-peer-coverage")
        self.assertEqual(approval["repair_authority"]["coverage_id"], covered["coverage_id"])
        engine.recover_task(self.run, "FEAT-002", "WAVE-001", "TASK-002", "fresh-baseline-covered-peer",
                            Path(selected["scope_cwd"]), expected_attempt=1, confirmed_stopped=True)
        from workflow_task_acceptance import produce
        self.assertEqual(produce(engine.assignment_path(self.run, "FEAT-002", "WAVE-001", "TASK-002"),
                                 "fresh-baseline-covered-peer")["outcome"], "passed")
        remaining = read(engine.task_path(self.run, "FEAT-002", "WAVE-001", "TASK-001"))
        self.assertEqual(remaining["status"], support.PENDING)
        self.assertEqual(controls, {path: path.read_bytes() for path in controls})

    def test_preflight_and_review_drift_reject_without_git_or_owner_effects(self):
        worker = Path(self.selected[("FEAT-001", "TASK-001")]["worktree"])
        baseline._git(worker, "add", "--", "a.txt")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.prepare()
        self.assertEqual(engine.head(worker), self.parent)
        baseline._git(worker, "restore", "--staged", "--", "a.txt")
        receipt = read(self.profile[2])["receipt_sha256"]
        coverage = self.run / "repairs/FEAT-001/helper-peer-coverage" / (receipt + ".json")
        write(coverage, {"untransportable": "preexisting coverage fixture"})
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "peer coverage"):
            self.prepare()
        coverage.unlink()
        state_path = engine.task_path(self.run, "FEAT-001", "WAVE-001", "TASK-001")
        prior_state = read(state_path)
        for changes in ({"finish_intent": {"foreign": True}}, {"status": "finished"}, {"commit": "a" * 40}):
            with self.subTest(changes=changes):
                write(state_path, {**prior_state, **changes})
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    self.prepare()
                write(state_path, prior_state)
                self.assertEqual(engine.head(self.integration), self.parent)
        original_termination = self.profile[3].read_bytes()
        write(self.profile[3], {**read(self.profile[3]), "status": "running"})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.prepare()
        self.profile[3].write_bytes(original_termination)
        prepared = self.prepare()
        self.review(prepared)
        from workflow_task_acceptance import policy_path
        from workflow_validation import plan_path
        closure = (self.f.plan, policy_path(self.f.plan), plan_path(self.f.plan),
                   self.run / "factory/bindings/FEAT-001.json")
        for path in (worker / "a.txt", self.tool, self.observation, self.effect_evidence, self.review_path, *closure):
            with self.subTest(path=path.name):
                content = path.read_bytes()
                path.write_bytes(content + b"\nchanged\n")
                with self.assertRaises((WorkflowError, engine.ExecutionError, impact.ObjectiveImpactError, ValueError)):
                    self.seal()
                path.write_bytes(content)
                self.assertEqual(engine.head(self.integration), self.parent)
                self.assertEqual(baseline._git(self.integration, "diff", "--cached", "--name-only"), "")
        foreign = self.run / "factory/native-launches/foreign.json"
        write(foreign, {"foreign": "not in frozen allocation"})
        with self.assertRaisesRegex((WorkflowError, engine.ExecutionError), "allocation"):
            self.seal()
        foreign.unlink()
        self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})
        self.assert_history()
        self.seal()

    def test_crash_cuts_preserve_one_commit_and_fence_mixed_projections(self):
        original_write = baseline.write

        def prepare_cut(path, value, **options):
            if path == self.run / "baseline-revisions/current.json":
                raise OSError("synthetic prepare selection cut")
            return original_write(path, value, **options)

        with mock.patch.object(baseline, "write", side_effect=prepare_cut), self.assertRaisesRegex(OSError, "cut"):
            self.prepare()
        self.assertEqual(self.observed()["status"], "unavailable")
        prepared = self.prepare()
        self.review(prepared)
        original_git, original_write = baseline._git, baseline.write
        for cut in ("commit", "merge", "coordinator", "pointer"):
            interrupted = False

            def git_cut(path, *args):
                nonlocal interrupted
                result = original_git(path, *args)
                if not interrupted and args[0] == cut:
                    interrupted = True
                    raise OSError("synthetic " + cut + " cut")
                return result

            def write_cut(path, value, **options):
                nonlocal interrupted
                result = original_write(path, value, **options)
                match = (cut == "coordinator" and path == engine.coordinator_path(self.run, "FEAT-001")) or (
                    cut == "pointer" and "current-assignments" in path.parts)
                if not interrupted and match:
                    interrupted = True
                    raise OSError("synthetic " + cut + " cut")
                return result

            with self.subTest(cut=cut), mock.patch.object(baseline, "_git", side_effect=git_cut), \
                    mock.patch.object(baseline, "write", side_effect=write_cut), self.assertRaisesRegex(OSError, "cut"):
                self.seal()
            self.assertTrue(interrupted)
            with self.assertRaises(WorkflowError):
                objectives.check_dispatch(self.run)
            observed = self.observed()
            self.assertEqual(observed["status"], "unavailable", observed)
            self.assertEqual(observed["code"], "BASELINE_REVISION_INVALID")
            self.assertEqual(observed["suggested_actions"], [])
            self.assertEqual(baseline._git(self.integration, "rev-list", "--count", self.parent + "..HEAD"), "1")
            self.assertEqual(self.controls, {path: path.read_bytes() for path in self.controls})
            if cut == "commit":
                committed = engine.head(self.integration)
                candidate = Path(self.selected[("FEAT-001", "TASK-001")]["worktree"]) / "candidate.bin"
                for path in (candidate, self.tool, self.effect_evidence):
                    previous = path.read_bytes()
                    path.write_bytes(previous + b"foreign\n")
                    with self.assertRaises((WorkflowError, engine.ExecutionError)):
                        self.seal()
                    path.write_bytes(previous)
                    self.assertEqual(engine.head(self.integration), committed)
        publication = self.seal()
        objectives.check_dispatch(self.run)
        self.assertEqual(self.seal(), publication)
        self.assert_history()
        self.assertEqual(self.observed()["status"], "observed")


if __name__ == "__main__":
    unittest.main()
