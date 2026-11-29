"""Complete source mappings and objective/epoch CAS across future-edge revision."""
import copy
import hashlib
from pathlib import Path
import unittest
from unittest import mock

import workflow_factory as factory
import workflow_program_revision as revision
from workflow_state import WorkflowError, digest, read, write


class ProgramRevisionTests(unittest.TestCase):
    def fixture(self, *, queue=True, slices=2):
        from test_workflow_program import SourceTests
        from test_workflow_spec_bootstrap import SdlcContractPreparationTests
        source = SourceTests()
        source.setUp()
        self.addCleanup(source.doCleanups)
        before = source.program()
        before["phases"] = [{"id": "P1", "depends_on": [], "exit_criteria": source.ids}]
        template = before["slices"][0]
        chunks = [source.ids[i * len(source.ids) // slices:(i + 1) * len(source.ids) // slices] for i in range(slices)]
        before["slices"] = [{**template, "id": f"SLICE-{index:03}", "phase": "P1",
                             "depends_on": ["SLICE-001"] if index == slices else [],
                             "criteria": ids, "regression_criteria": [],
                             "implementation_coverage": {item: ["core-check"] for item in ids}}
                            for index, ids in enumerate(chunks, 1)]
        source.manifest["planning"] = source.planning(before, mode="derived")
        bundle = source.validate()
        fixture = SdlcContractPreparationTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        raw = (source.project / "docs/contracts/manifest.json").read_bytes()
        fixture.program = before
        fixture.objective["inputs"] = {"manifest": "docs/contracts/manifest.json", "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                                       "program_sha256": digest(before)}
        fixture.bundle_files = {"docs/contracts/manifest.json": raw,
                               "docs/contracts/acceptance.json": (source.project / "docs/contracts/acceptance.json").read_bytes()}
        if slices > 2:
            import workflow_objectives as objectives
            from test_workflow_execution import git
            git(fixture.repo, "switch", "-qc", "cohort-fixture")
            fixture.objective["completion"] = {"boundary": "local-promoted", "live_operations": [], "allow_nonruntime_na": True}
            accept = objectives.accept
            def select_outer(*args, **kwargs):
                result = accept(*args, **kwargs)
                fixture.project = Path(read(Path(result["run_dir"]) / "run.json")["project_root"])
                fixture.repo = Path(git(fixture.project, "rev-parse", "--show-toplevel"))
                return result
            with mock.patch.object(objectives, "accept", side_effect=select_outer):
                fixture.publish_and_plan()
        else:
            fixture.publish_and_plan()
        run = fixture.run_dir
        from workflow_capacity import policy, digest as policy_digest
        write(run / "current-state.json", {"current_execution": None, "checkpoint_id": "checkpoint-0001", "status": "running"})
        factory.activate(run, expected_policy=policy_digest(policy(run)), session=fixture.session)
        after = copy.deepcopy(before)
        after["slices"][-1]["depends_on"] = []
        evidence = {"kind": "synthetic independence review", "source_sha256": bundle["manifest_sha256"] if "manifest_sha256" in bundle else digest(source.manifest),
                    "finding": "Fixture source criteria describe independent values; no data, runtime or code dependency."}
        write(run / "context/independence.json", evidence)
        epoch = digest(factory.epoch(run))
        review = {"schema": "workflow/program-independence-review-v1", "objective_sha256": factory.epoch(run)["inputs"]["objective_sha256"],
                  "before_sha256": digest(before), "after_sha256": digest(after), "coverage_sha256": digest(bundle["coverage"]),
                  "obligation_basis_sha256": digest(bundle["obligation_basis"]), "independence": [{
                      "execution_id": f"SLICE-{slices:03}", "predecessor": "SLICE-001",
                      "rationale": "Fixture review proves independent source values and isolated runtime ownership.",
                      "evidence": [{"reference": "context/independence.json", "sha256": digest(evidence)}]}]}
        proposal = {"schema": "workflow/program-revision-proposal-v1", "program_sha256": digest(after), "review_sha256": digest(review)}
        write(run / "context/program-proposal.json", proposal)
        if queue:
            self.queue(fixture, epoch)
        return fixture, before, after, review, bundle, epoch

    def queue(self, fixture, epoch):
        run = fixture.run_dir
        proposal = read(run / "context/program-proposal.json")
        return factory.queue_change(run, {"reference": "context/program-proposal.json", "sha256": digest(proposal),
            "reason": "Review independent future work without changing its acceptance."},
            expected_epoch=epoch, session=fixture.session)

    def prepare_candidate(self, fixture, execution="SLICE-001"):
        from workflow_task_acceptance import policy_path, SCHEMA
        from test_workflow_fixture import prepare_execution
        path = fixture.run_dir / "plans" / (execution + ".plan.v1.md")
        path.write_text(fixture.plan.read_text().replace("FEAT-001 Plan", execution + " Plan")
                        .replace("- Requirements: REQ-001", "- Requirements: REQ-001\n- Features: FEAT-001")
                        .replace("pair.py", execution.lower() + ".py"))
        path.with_suffix(".md.lock").write_text("locked\n")
        check = {"kind": "command", "definition": {"id": "core-check", "argv": ["{python}", "-I", "-c", "assert True"],
                 "execution_policy": {"observation_interval_seconds": 30, "deadline": None}, "environment_keys": []}}
        write(policy_path(path), {"schema": SCHEMA, "tasks": {"TASK-001": {"requires": [], "criteria": [{
            "id": "core-check", "purpose": "implementation", "disposition": "check", "reason": "Synthetic executable fixture",
            "prerequisite": None, "resolution_stage": None, "check": check}]}}})
        from workflow_validation import plan_path
        write(plan_path(path), {"schema": "workflow/validation-plan-v3", "wave_checks": [check["definition"]],
                               "final_checks": [check["definition"]],
                               "task_checks": {"TASK-001": [check["definition"]]}})
        return path, prepare_execution(fixture.run_dir, fixture.project, execution, path, read(fixture.run_dir / "execution-policy.json")["worker_limit"], session=fixture.session)

    def test_clean_prepared_cohort_can_revise_without_adopting_old_plan(self):
        fixture, _before, after, review, _bundle, epoch = self.fixture(queue=False)
        plan, coordinator = self.prepare_candidate(fixture)
        self.queue(fixture, epoch)
        result = revision.revise(fixture.run_dir, after, review, expected_epoch=epoch, session=fixture.session)
        self.assertEqual(result["epoch"]["number"], 2)
        self.assertEqual(read(fixture.run_dir / "execution/SLICE-001/coordinator.json"), coordinator)
        self.assertEqual(plan.read_text().splitlines()[0], "# SLICE-001 Plan v1")

    def finish_candidate_task(self, fixture, execution):
        import workflow_execution as engine
        import workflow_task_acceptance as acceptance
        from workflow_objectives import session_hash
        from workflow_worker_results import ingest_result
        run = fixture.run_dir
        engine.seal_tdd_base(run, execution, "test: seal cohort candidate")
        assignment = engine.prepare_wave(run, execution, "WAVE-001")[0]
        native = "synthetic-cohort-worker-" + execution
        args = (run, execution, "WAVE-001", "TASK-001")
        engine.arm_task(*args, assignment["assignment_digest"], next_session_sha256=session_hash(native))
        engine.start_task(*args, assignment["assignment_digest"], native, Path(assignment["scope_cwd"]))
        (Path(assignment["worktree"]) / assignment["write_claims"][0]["path"]).write_text("VALUE = 1\n")
        acceptance.produce(engine.assignment_path(*args), native)
        observation = run / "execution" / execution / "terminations/TASK-001.json"
        write(observation, {"schema": "workflow/worker-termination-v1", "assignment_digest": assignment["assignment_digest"],
              "worker_session_hash": session_hash(native), "observer_session_hash": session_hash(fixture.session),
              "status": "terminated", "native_handle": native, "observation": "Synthetic native exit; actual Git owners."})
        receipt = ingest_result(*args, {"task_id": "TASK-001", "assignment_digest": assignment["assignment_digest"],
              "status": "implemented", "summary": "Fixture source completed", "decisions": [], "open_risks": [],
              "spec_gaps": [], "validation": "Actual command passed", "review": "Exact scoped fixture"}, observation, fixture.session)
        engine.finish_task(*args, Path(receipt["receipt_path"]), "test: cohort task", termination=observation, session_identity=fixture.session)
        engine.admit_task(*args, observation)
        return assignment

    def deliver_candidate(self, fixture, execution="SLICE-001"):
        import workflow_execution as engine
        import workflow_composition as composition
        from test_workflow_fixture import complete_wave
        from workflow_delivery_admission import admit
        from workflow_delivery import complete_local
        run = fixture.run_dir
        self.finish_candidate_task(fixture, execution)
        engine.integrate_wave(run, execution, "WAVE-001")
        complete_wave(run, execution, "WAVE-001", "Actual combined check", session=fixture.session)
        coordinator = engine.finalize_candidate(run, execution, "Fixture review", "test: finalize cohort")
        composition.prepare(run, execution, expected_outer_head=engine.head(Path(coordinator["project_root"])), session=fixture.session)
        composition.validate(run, execution, session=fixture.session)
        engine.seal_feature(run, execution, "Actual aggregate passed", "test: seal aggregate")
        engine.promote_feature(run, execution, "Actual clean aggregate")
        # Promoted status alone is not a completed-cohort publication boundary.
        before = fixture.program
        after = copy.deepcopy(before)
        after["slices"][-1]["depends_on"] = []
        with self.assertRaises(WorkflowError):
            revision._cohort(run, before, after)
        return complete_local(run, execution, admit(run, execution))

    def defer_candidate(self, fixture, execution):
        # The unresolved observation is a deterministic fixture; recording,
        # deferral, Git snapshots and every later verifier are real owners.
        from workflow_continuation import record_issue, defer_execution
        self.finish_candidate_task(fixture, execution)
        control = {"active_blocker": {"blocker_key": "a" * 64, "total_attempts": 0},
                   "current_event_id": "b" * 64, "current_classification_id": "c" * 64}
        write(fixture.run_dir / "repairs" / execution / "repair-control.json", control)
        record_issue(fixture.run_dir, execution, control, reason="BLOCKED_MISSING_EVIDENCE")
        # The frozen issue's earlier control and the current deferral control
        # are distinct; only the former has an archived issue-control path.
        write(fixture.run_dir / "repairs" / execution / "repair-control.json",
              {**control, "fixture_observation": "later control projection before deferral"})
        return defer_execution(fixture.run_dir, fixture.session, execution)

    def continue_prepared(self, fixture, plan, result):
        import shutil
        import workflow_execution as engine
        from workflow_factory_source import rebind_unallocated
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_readiness, replan_future
        run = fixture.run_dir
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            engine.prepare_wave(run, "SLICE-003", "WAVE-001")
        rebind_unallocated(run, "SLICE-003", expected_epoch=digest(result["epoch"]), session=fixture.session)
        DirectExecutionTests.settle(fixture)
        seed_readiness(run, "SLICE-003", plan, session=fixture.session)
        try:
            engine.replan_future(run, "SLICE-003", plan, None)
        except engine.ExecutionError as error:
            self.assertEqual(error.code, "REPLAN_REQUIRED")
            self.assertIn("distinct immutable plan", str(error))
        self.assertTrue(engine._load_coordinator(run, "SLICE-003")["factory_replan_from"])
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            engine.prepare_wave(run, "SLICE-003", "WAVE-001")
        self.assertFalse(list((run / "execution/SLICE-003/assignments").glob("*/*.json")))
        newer = plan.with_name("SLICE-003.plan.v2.md")
        newer.write_text(plan.read_text().replace("Plan v1", "Plan v2"))
        newer.with_suffix(".md.lock").write_text("locked\n")
        from workflow_task_acceptance import policy_path
        from workflow_validation import plan_path
        for sidecar in (policy_path, plan_path):
            shutil.copy2(sidecar(plan), sidecar(newer))
        replan_future(run, "SLICE-003", newer, None, session=fixture.session)
        engine.seal_tdd_base(run, "SLICE-003", "test: new epoch TDD")
        seed_readiness(run, "SLICE-003", newer, session=fixture.session)
        current = engine._load_coordinator(run, "SLICE-003")
        self.assertNotIn("factory_replan_from", current)
        assignments = engine.prepare_wave(run, "SLICE-003", current["wave_ids"][-1])
        self.assertTrue(assignments)
        return assignments

    def test_mixed_cohort_rebind_distinct_plan_and_historical_replay(self):
        import workflow_execution as engine
        from workflow_continuation import verify_deferred
        fixture, before, after, review, _bundle, epoch = self.fixture(queue=False, slices=4)
        run = fixture.run_dir
        self.prepare_candidate(fixture, "SLICE-001")
        delivered = self.deliver_candidate(fixture)
        self.prepare_candidate(fixture, "SLICE-002")
        deferred = self.defer_candidate(fixture, "SLICE-002")
        plan, prepared = self.prepare_candidate(fixture, "SLICE-003")
        self.queue(fixture, epoch)
        with mock.patch.object(factory, "advance", side_effect=RuntimeError("after objective CAS")), self.assertRaises(RuntimeError):
            revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        result = revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        kinds = {key: row["kind"] for key, row in result["revision"]["cohort"]["executions"].items()}
        self.assertEqual(kinds, {"SLICE-001": "done", "SLICE-002": "deferred", "SLICE-003": "prepared"})
        self.assertEqual(read(run / "delivery/SLICE-001/completion.json"), delivered)
        self.assertEqual(verify_deferred(run, "SLICE-002"), deferred)
        self.assertEqual(engine._load_coordinator(run, "SLICE-003"), prepared)
        altered = copy.deepcopy(result["revision"]["cohort"])
        altered["executions"]["SLICE-002"]["proof"]["control"]["current_event_id"] = "d" * 64
        with self.assertRaises(WorkflowError):
            revision._verify_cohort(run, altered, before, after)
        self.continue_prepared(fixture, plan, result)
        # Replay is historical after rebind/allocation; it neither rereads the
        # prepared checkout nor grants its original epoch new execution power.
        objective = read(run / "objective.json")
        revision.verify_objective_revision(run, objective["revisions"][-2], objective["revisions"][-1],
                                           read(run / objective["revisions"][-1]["snapshot"]))
        self.assertEqual(verify_deferred(run, "SLICE-002"), deferred)
        self.assertEqual(read(run / "program" / (digest(before) + ".json")), before)

    def test_prepared_dirty_sealed_allocated_and_registered_row_denials_are_pre_effect(self):
        import workflow_execution as engine
        fixture, before, after, review, bundle, epoch = self.fixture(queue=False)
        run = fixture.run_dir
        _plan, coordinator = self.prepare_candidate(fixture)
        self.queue(fixture, epoch)
        original = (run / "objective.json").read_bytes()
        epoch_bytes = (run / "factory/epoch.json").read_bytes()
        checkpoint = (run / "phase/SLICE-001/current-state.json").read_bytes()
        target = Path(coordinator["integration_worktree"]) / "unfinished.py"
        task_path = engine.task_path(run, "SLICE-001", "WAVE-001", "TASK-001")
        task = read(task_path)
        assignment = run / "execution/SLICE-001/assignments/WAVE-001/TASK-001.json"
        reservation = run / "resource-reservations/SLICE-001-WAVE-001.json"
        for mutation in ("dirty", "allocated", "reservation", "attempt", "result", "worker", "registered_row", "sealed"):
            with self.subTest(mutation=mutation):
                if mutation == "dirty":
                    target.write_text("unsealed draft\n")
                elif mutation == "allocated":
                    write(assignment, {"synthetic": "denial fixture only"})
                elif mutation == "reservation":
                    write(reservation, {"synthetic": "denial fixture only"})
                elif mutation in {"attempt", "result", "worker"}:
                    key = {"attempt": "attempt", "result": "result_digest", "worker": "worker_session_hash"}[mutation]
                    write(task_path, {**task, key: 1 if mutation == "attempt" else "a" * 64})
                elif mutation == "sealed":
                    engine.seal_tdd_base(run, "SLICE-001", "test: real seal is ineligible")
                else:
                    changed = copy.deepcopy(after)
                    changed["slices"][0]["depends_on"] = ["SLICE-002"]
                    with self.assertRaises((WorkflowError, ValueError)):
                        revision.reviewed_delta(run, before, changed, review, bundle, review["objective_sha256"])
                    continue
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
                self.assertEqual((run / "objective.json").read_bytes(), original)
                self.assertEqual((run / "factory/epoch.json").read_bytes(), epoch_bytes)
                self.assertEqual((run / "phase/SLICE-001/current-state.json").read_bytes(), checkpoint)
                if mutation == "dirty":
                    target.unlink()
                elif mutation == "allocated":
                    assignment.unlink()
                elif mutation == "reservation":
                    reservation.unlink()
                elif mutation in {"attempt", "result", "worker"}:
                    write(task_path, task)

    def test_historical_cohort_tamper_rejects_without_current_checkout_recheck(self):
        fixture, before, after, review, _bundle, epoch = self.fixture(queue=False)
        run = fixture.run_dir
        self.prepare_candidate(fixture)
        self.queue(fixture, epoch)
        result = revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        cohort = result["revision"]["cohort"]
        for mutation in ("list", "rows", "kind", "position", "evidence", "registration", "basis_shape"):
            altered = copy.deepcopy(cohort)
            if mutation == "list":
                altered = []
            elif mutation == "rows":
                altered["executions"] = {}
            elif mutation == "kind":
                altered["executions"]["SLICE-001"]["kind"] = "tdd_sealed"
            elif mutation == "position":
                altered["executions"]["SLICE-001"]["position"] = 1
            elif mutation == "evidence":
                altered["records"][next(iter(altered["records"]))] = "a" * 64
            elif mutation == "registration":
                altered["phase_index"]["executions"]["SLICE-001"]["sha256"] = "a" * 64
            else:
                altered["executions"]["SLICE-001"]["proof"]["basis"] = None
            with self.subTest(mutation=mutation), self.assertRaises(WorkflowError):
                revision._verify_cohort(run, altered, before, after)
        path = run / next(iter(cohort["records"]))
        old = path.read_bytes()
        path.write_bytes(old + b" ")
        with self.assertRaises(WorkflowError):
            revision._verify_cohort(run, cohort, before, after)
        path.write_bytes(old)
        # Unallocated current work can acquire edits later without rewriting
        # the admission observation retained in objective revision ancestry.
        checkout = Path(cohort["executions"]["SLICE-001"]["coordinator"]["integration_worktree"])
        (checkout / "later.py").write_text("later draft\n")
        revision._verify_cohort(run, cohort, before, after)

    def test_registered_unprepared_rows_are_frozen_without_allocating_resources(self):
        from workflow_phase import register
        fixture, _before, after, review, _bundle, epoch = self.fixture(queue=False)
        run = fixture.run_dir
        register(run, "SLICE-001", objective_sha256=review["objective_sha256"], session=fixture.session)
        self.queue(fixture, epoch)
        result = revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        row = result["revision"]["cohort"]["executions"]["SLICE-001"]
        self.assertEqual(row["kind"], "registered")
        self.assertIsNone(row["coordinator"])
        self.assertFalse((run / "execution/SLICE-001").exists())

    def test_actual_revision_preserves_complete_coverage_and_replays_objective_write_cut(self):
        fixture, before, after, review, bundle, epoch = self.fixture()
        run = fixture.run_dir
        original = read(run / "objective.json")
        old_snapshot = (run / original["revisions"][-1]["snapshot"]).read_bytes()
        original_advance = factory.advance
        with mock.patch.object(factory, "advance", side_effect=RuntimeError("after objective CAS")), self.assertRaises(RuntimeError):
            revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        self.assertEqual(len(read(run / "objective.json")["revisions"]), len(original["revisions"]) + 1)
        result = revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session)
        self.assertEqual(result["epoch"]["number"], 2)
        self.assertEqual(result, revision.revise(run, after, review, expected_epoch=epoch, session=fixture.session))
        self.assertEqual((run / original["revisions"][-1]["snapshot"]).read_bytes(), old_snapshot)
        from workflow_program import verify_inputs
        current = verify_inputs(run, fixture.project)
        self.assertEqual(current["bundle"]["obligation_basis"], bundle["obligation_basis"])
        self.assertEqual(read(run / "program" / (digest(before) + ".json")), before)
        self.assertIs(factory.advance, original_advance)

    def test_review_and_frozen_future_row_guards_precede_any_objective_write(self):
        fixture, before, after, review, bundle, epoch = self.fixture()
        run = fixture.run_dir
        objective = (run / "objective.json").read_bytes()
        for mutation in ("missing", "coverage", "mapping", "phase", "claimed"):
            changed, reviewed = copy.deepcopy(after), copy.deepcopy(review)
            if mutation == "missing":
                reviewed["independence"] = []
            elif mutation == "coverage":
                reviewed["obligation_basis_sha256"] = "a" * 64
            elif mutation == "mapping":
                changed["slices"][1]["implementation_coverage"][next(iter(changed["slices"][1]["implementation_coverage"]))] = ["other-check"]
            elif mutation == "phase":
                changed["phases"][0]["exit_criteria"].pop()
            else:
                write(run / "program/claims/SLICE-002.json", {"schema": "workflow/program-claim-v1", "execution_id": "SLICE-002",
                      "program_sha256": digest(before), "position": 1, "slice": before["slices"][1]})
            with self.subTest(mutation=mutation), self.assertRaises((WorkflowError, ValueError)):
                revision.reviewed_delta(run, before, changed, reviewed, bundle, review["objective_sha256"])
            self.assertEqual((run / "objective.json").read_bytes(), objective)

    def test_reviewed_edge_removal_can_retain_an_earlier_required_ancestor(self):
        fixture, before, _after, review, bundle, _epoch = self.fixture()
        second = before["slices"][1]
        identities = second["criteria"]
        second["criteria"] = identities[:150]
        second["implementation_coverage"] = {key: ["core-check"] for key in second["criteria"]}
        third = {**copy.deepcopy(second), "id": "SLICE-003", "depends_on": ["SLICE-002"],
                 "criteria": identities[150:],
                 "implementation_coverage": {key: ["core-check"] for key in identities[150:]}}
        before["slices"].append(third)
        after = copy.deepcopy(before)
        after["slices"][2]["depends_on"] = ["SLICE-001"]
        review.update(before_sha256=digest(before), after_sha256=digest(after))
        review["independence"][0].update(execution_id="SLICE-003", predecessor="SLICE-002")
        delta = revision.reviewed_delta(fixture.run_dir, before, after, review, bundle, review["objective_sha256"])
        self.assertEqual(delta["retained_ancestor_edges"], [{"execution_id": "SLICE-003", "predecessor": "SLICE-001"}])
        # Adding a future/non-ancestor dependency is not this bounded operation.
        after["slices"][1]["depends_on"] = ["SLICE-003"]
        with self.assertRaises((WorkflowError, ValueError)):
            revision.reviewed_delta(fixture.run_dir, before, after, review, bundle, review["objective_sha256"])


if __name__ == "__main__":
    unittest.main()
