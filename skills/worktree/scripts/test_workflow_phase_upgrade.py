"""One-way phase adoption; synthetic authority/native seams are explicit."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import workflow_phase as phase
import workflow_phase_upgrade as upgrade
import workflow_impact as impact
from workflow_state import WorkflowError, atomic_bytes, digest, read, write


class PhaseUpgradeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-fixture"
        self.execution = "FEAT-001"
        self.coordinator = {"status": "integrated", "active_wave": None, "plan_digest": "b" * 64,
                            "selected_project_root": str(self.run)}
        run_record = {"run_id": self.run.name, "project_id": "fixture", "owner": "agentic-sdlc", "fence": None}
        objective = {"revisions": [{"sha256": "a" * 64}]}
        write(self.run / "run.json", run_record)
        write(self.run / "objective.json", objective)
        write(self.run / "execution-policy.json", {"retained": "old exact policy"})
        write(self.run / "execution/FEAT-001/coordinator.json", self.coordinator)
        write(self.run / "repairs/FEAT-001/repair-control.json", {"feature_dispatches": 60, "pending": ["TEST", "ENV"]})
        helper = str(Path(upgrade.__file__).resolve().parent / "workflow_execution.py")
        self.old_basis = {"identities": {helper: "a" * 64}, "plan_digest": "b" * 64, "policy_sha256": "c" * 64}
        self.new_basis = {**self.old_basis, "identities": {helper: "d" * 64}}
        old_sha = impact.canonical_digest(self.old_basis)
        write(self.run / f"bases/FEAT-001/{old_sha}.json", self.old_basis)
        write(impact._basis_path(self.run, self.execution), {
            "schema": "workflow/execution-basis-pointer-v2", "path": f"bases/FEAT-001/{old_sha}.json", "sha256": old_sha})
        self.old = {"state_version": 2, "run_id": self.run.name, "project_id": "fixture", "current_execution": self.execution,
                    "checkpoint_id": "checkpoint-0019", "iteration": 25, "current_phase": "sdlc-validate-codes",
                    "status": "running", "needs_human": False, "repair": {"pending": "TEST"},
                    "fingerprint_ids": [f"{key}:sha256:{value}" for key, value in
                                        {"requirements": "a" * 64, "design": "b" * 64, "plan": "b" * 64, "basis": old_sha}.items()]}
        write(self.run / "current-state.json", self.old)
        write(self.run / "checkpoints/checkpoint-0019.json", self.old)
        write(self.run / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0019", "path": "checkpoints/checkpoint-0019.json"})
        write(self.run / "steering/auto-steering.json", {"run_id": self.run.name, "current_execution": self.execution,
                                                      "entries": [{"status": "resolved"}], "active_reminders": []})
        atomic_bytes(self.run / "STEERING.md", b"# Retained steering\n")
        self.review = self.run / "context/helper-review.json"
        write(self.review, {"schema": upgrade.REVIEW, "execution_id": self.execution,
              "checkpoint_sha256": digest(self.old), "basis_sha256": old_sha,
              "files": {helper: {"before": "a" * 64, "after": "d" * 64}}})
        for patch in (mock.patch("workflow_objectives.authorize_coordinator", return_value=(run_record, objective)),
                      mock.patch.object(upgrade, "_quiescent", return_value=self.coordinator),
                      mock.patch("workflow_support_revision._basis", side_effect=lambda *a: self.new_basis)):
            patch.start()
            self.addCleanup(patch.stop)

    def adopt(self):
        return upgrade.adopt(self.run, self.execution, expected_checkpoint_sha256=digest(self.old),
                             expected_coordinator_sha256=digest(self.coordinator), review_path=self.review, session="fixture")

    def test_exact_history_single_owner_and_later_phase_replay(self):
        history = upgrade._inventory(self.run)
        before = (self.run / "checkpoints/checkpoint-0019.json").read_bytes()
        value = self.adopt()
        self.assertEqual(upgrade._inventory(self.run), history)
        self.assertEqual((self.run / "checkpoints/checkpoint-0019.json").read_bytes(), before)
        self.assertIsNone(read(self.run / "current-state.json")["current_execution"])
        self.assertEqual(value["repair"], self.old["repair"])
        self.assertEqual(value["fingerprint_ids"], self.old["fingerprint_ids"])
        next_state = {**value, "checkpoint_id": "checkpoint-0020", "iteration": 26}
        fps = read(self.run / "phase/FEAT-001/fingerprints.json")
        phase.publish(self.run, self.execution, next_state, fps, expected_sha256=digest(value), session="fixture")
        self.assertEqual(self.adopt(), next_state)

    def test_all_projection_crash_cuts_deny_read_and_replay_once(self):
        for cut in ("phase-upgrade-intent.json", "upgrade.json", "index.json", "registration.json",
                    "fingerprints.json", "STEERING.md", "upgrade-complete.json"):
            with self.subTest(cut=cut):
                fixture = PhaseUpgradeTests()
                fixture.setUp()
                try:
                    original = phase._immutable
                    seen = False
                    def stop(path, value):
                        nonlocal seen
                        result = original(path, value)
                        if path.name == cut and not seen:
                            seen = True
                            raise RuntimeError("fixture publication cut")
                        return result
                    if cut == "STEERING.md":
                        writer = upgrade.atomic_bytes
                        def ledger(path, value, **kwargs):
                            writer(path, value, **kwargs)
                            raise RuntimeError("fixture ledger cut")
                        patch = mock.patch.object(upgrade, "atomic_bytes", side_effect=ledger)
                    else:
                        patch = mock.patch.object(phase, "_immutable", side_effect=stop)
                    with patch, self.assertRaises(RuntimeError):
                        fixture.adopt()
                    if cut != "upgrade-complete.json":
                        with self.assertRaises((WorkflowError, FileNotFoundError)):
                            phase.current(fixture.run, fixture.execution)
                    result = fixture.adopt()
                    self.assertEqual(result, phase.current(fixture.run, fixture.execution))
                    self.assertEqual(len(list((fixture.run / "phase/upgrades").glob("*.json"))), 1)
                finally:
                    fixture.doCleanups()

    def test_stale_review_nonhelper_and_global_phase_rejected_before_journal(self):
        self.new_basis = {**self.new_basis, "policy_sha256": "e" * 64}
        with self.assertRaises(WorkflowError):
            self.adopt()
        self.assertFalse((self.run / "phase-upgrade-intent.json").exists())
        self.new_basis = {**self.new_basis, "policy_sha256": "c" * 64}
        write(self.review, {**read(self.review), "files": {}})
        with self.assertRaises(WorkflowError):
            self.adopt()
        write(self.run / "current-state.json", {**self.old, "needs_human": True})
        with self.assertRaises(WorkflowError):
            self.adopt()
        self.assertFalse((self.run / "phase").exists())

    def test_partial_history_drift_and_projection_tamper_are_not_overwritten(self):
        writer = phase._immutable
        def stop(path, value):
            writer(path, value)
            if path.name == "index.json":
                raise RuntimeError("fixture cut")
        with mock.patch.object(phase, "_immutable", side_effect=stop), self.assertRaises(RuntimeError):
            self.adopt()
        with self.assertRaises(WorkflowError):
            phase.register(self.run, "FEAT-002", objective_sha256="a" * 64, session="fixture")
        path = self.run / "repairs/FEAT-001/repair-control.json"
        old = read(path)
        write(path, {**old, "feature_dispatches": 61})
        with self.assertRaises(WorkflowError):
            self.adopt()
        write(path, old)
        write(self.run / "phase/FEAT-001/fingerprints.json", {"foreign": True})
        with self.assertRaises(WorkflowError):
            self.adopt()
        self.assertEqual(read(self.run / "phase/FEAT-001/fingerprints.json"), {"foreign": True})

    def test_completed_basis_requires_exact_settlement_and_original_assignment(self):
        state = self.adopt()
        assignment = {"run_dir": str(self.run), "execution_id": self.execution, "wave_id": "WAVE-001",
                      "task_id": "TASK-001", "assignment_digest": "f" * 64,
                      "basis_sha256": impact.canonical_digest(self.old_basis)}
        args = (self.run, self.execution, assignment, state["phase_upgrade_sha256"])
        with self.assertRaises((WorkflowError, FileNotFoundError)):
            upgrade.observe_completed_basis(*args)
        sha = impact.canonical_digest(self.new_basis)
        write(self.run / f"bases/FEAT-001/{sha}.json", self.new_basis)
        write(impact._basis_path(self.run, self.execution), {
            "schema": "workflow/execution-basis-pointer-v2", "path": f"bases/FEAT-001/{sha}.json", "sha256": sha})
        import workflow_execution as engine
        task_path = engine.task_path(self.run, self.execution, "WAVE-001", "TASK-001")
        write(task_path, {"status": "finished"})
        with mock.patch.object(impact, "verify_execution", return_value=self.new_basis):
            proof = upgrade.observe_completed_basis(*args)
            write(task_path, {"status": "running"})
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(*args)
        self.assertEqual(upgrade.observe_completed_basis(*args, admitted=proof), proof)
        with self.assertRaises(WorkflowError):
            upgrade.observe_completed_basis(*args, admitted={**proof, "old_basis_sha256": "e" * 64})

    def completed_followup(self):
        """Synthetic helper identities; all transition and review guards are real."""
        import workflow_execution as engine
        state = self.adopt()
        assignment = {"run_dir": str(self.run), "execution_id": self.execution, "wave_id": "WAVE-001",
                      "task_id": "TASK-001", "assignment_digest": "f" * 64,
                      "basis_sha256": impact.canonical_digest(self.old_basis)}
        first_sha = impact.canonical_digest(self.new_basis)
        write(self.run / f"bases/FEAT-001/{first_sha}.json", self.new_basis)
        helper = next(iter(self.new_basis["identities"]))
        target = {**self.new_basis, "identities": {helper: "e" * 64}}
        target_sha = impact.canonical_digest(target)
        write(self.run / f"bases/FEAT-001/{target_sha}.json", target)
        pointer = {"schema": "workflow/execution-basis-pointer-v2",
                   "path": f"bases/FEAT-001/{target_sha}.json", "sha256": target_sha}
        write(impact._basis_path(self.run, self.execution), pointer)
        task_path = engine.task_path(self.run, self.execution, "WAVE-001", "TASK-001")
        write(task_path, {"status": "finished"})
        review = {"schema": "workflow/completed-basis-followup-review-v1", "execution_id": self.execution,
                  "phase_upgrade_sha256": state["phase_upgrade_sha256"],
                  "assignment_digest": assignment["assignment_digest"],
                  "from_basis_sha256": first_sha, "to_basis_sha256": target_sha,
                  "files": {helper: {"before": "d" * 64, "after": "e" * 64}}}
        return (self.run, self.execution, assignment, state["phase_upgrade_sha256"]), review, target, task_path

    def test_completed_followup_is_explicit_and_retains_original_phase_transition(self):
        args, review, target, task_path = self.completed_followup()
        before = {str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
        with mock.patch.object(impact, "verify_execution", return_value=target):
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(*args)
            proof = upgrade.observe_completed_basis(*args, followup_review=review)
            self.assertEqual(proof["old_basis_sha256"], impact.canonical_digest(self.old_basis))
            self.assertEqual(proof["phase_basis_sha256"], impact.canonical_digest(self.new_basis))
            self.assertEqual(proof["new_basis_sha256"], impact.canonical_digest(target))
            self.assertEqual(proof["followup_review"], review)
            self.assertEqual(proof["followup_review_sha256"], digest(review))
            self.assertEqual({str(p.relative_to(self.run)): p.read_bytes() for p in self.run.rglob("*") if p.is_file()}, before)
            write(task_path, {"status": "running"})
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(*args, followup_review=review)
        # Historical replay checks recorded proof without renewing current authority.
        self.assertEqual(upgrade.observe_completed_basis(*args, followup_review=review, admitted=proof), proof)
        with self.assertRaises(WorkflowError):
            upgrade.observe_completed_basis(*args, admitted=proof)
        with self.assertRaises(WorkflowError):
            upgrade.observe_completed_basis(*args, followup_review=review,
                                            admitted={**proof, "followup_review_sha256": "0" * 64})

    def test_completed_followup_rejects_unreviewed_nonhelper_and_partial_proofs(self):
        import copy
        args, review, target, _ = self.completed_followup()
        cases = []
        for key in ("execution_id", "phase_upgrade_sha256", "assignment_digest", "from_basis_sha256"):
            cases.append({**review, key: "0" * 64})
        cases.extend(({**review, "to_basis_sha256": "../bad"}, {**review, "files": {}},
                      {**review, "extra": True}, {k: v for k, v in review.items() if k != "files"},
                      [], False, {}))
        with mock.patch.object(impact, "verify_execution", return_value=target):
            for changed in cases:
                with self.subTest(review=changed), self.assertRaises(WorkflowError):
                    upgrade.observe_completed_basis(*args, followup_review=changed)
            for changed_target in ({**target, "policy_sha256": "0" * 64},
                                   {**target, "identities": {}},
                                   {**target, "identities": {"/unreviewed/product/AGENTS.md": "e" * 64}}):
                changed = copy.deepcopy(review)
                sha = impact.canonical_digest(changed_target)
                write(self.run / f"bases/FEAT-001/{sha}.json", changed_target)
                changed["to_basis_sha256"] = sha
                with self.subTest(target=changed_target), self.assertRaises(WorkflowError):
                    upgrade.observe_completed_basis(*args, followup_review=changed)
            # A same-name immutable target cannot be rewritten under its digest.
            write(self.run / f"bases/FEAT-001/{review['to_basis_sha256']}.json", {**target, "changed": True})
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(*args, followup_review=review)

    def test_old_checkpoint_drift_after_intent_is_not_adopted(self):
        writer = phase._immutable
        def stop(path, value):
            writer(path, value)
            if path.name == "phase-upgrade-intent.json":
                raise RuntimeError("fixture cut")
        with mock.patch.object(phase, "_immutable", side_effect=stop), self.assertRaises(RuntimeError):
            self.adopt()
        write(self.run / "checkpoints/checkpoint-0019.json", {**self.old, "repair": None})
        with self.assertRaises(WorkflowError):
            self.adopt()
        self.assertFalse((self.run / "phase/upgrade-complete.json").exists())


class PhaseUpgradeRealGitTests(unittest.TestCase):
    def fixture(self):
        from test_workflow_contracts import DirectExecutionTests
        from test_workflow_fixture import seed_validation, complete_wave
        import workflow_execution as engine
        import workflow_task_acceptance as acceptance
        from workflow_validation import plan_path
        f = DirectExecutionTests()
        f.workflow_owner = "agentic-sdlc"
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        f.plan.write_text(f.plan.read_text().split("### TASK-002")[0])
        checks = read(plan_path(f.plan))
        checks["task_checks"] = {"TASK-001": checks["task_checks"]["TASK-001"]}
        write(plan_path(f.plan), checks)
        seed_validation(f.plan)
        f.prepare()
        engine.seal_tdd_base(f.run_dir, "FEAT-001", "test: upgrade legacy fixture")
        assignment, = engine.prepare_wave(f.run_dir, "FEAT-001", "WAVE-001")
        _, native = f.result_start(assignment)
        f.result_write(assignment)
        self.assertEqual(acceptance.produce(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"), native)["outcome"], "passed")
        received, termination, _ = f.result_ingest(assignment)
        f.result_finish(assignment, received, termination)
        engine.admit_task(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001", termination)
        engine.integrate_wave(f.run_dir, "FEAT-001", "WAVE-001")
        complete_wave(f.run_dir, "FEAT-001", "WAVE-001", "Original fixture check", session=f.session)
        # Only the phase representation is an old-format fixture. Actual Git,
        # assignment, task acceptance, admission and combined proof are retained.
        selected = f.run_dir / "phase/FEAT-001"
        steering = read(selected / "steering/auto-steering.json")
        ledger = (selected / "STEERING.md").read_bytes()
        (f.run_dir / "phase").rename(f.run_dir / "fixture-new-phase-preimage")
        pointer = read(impact._basis_path(f.run_dir, "FEAT-001"))
        old_basis = read(f.run_dir / pointer["path"])
        old = {"state_version": 2, "run_id": f.run_dir.name, "project_id": read(f.run_dir / "run.json")["project_id"],
               "current_execution": "FEAT-001", "checkpoint_id": "checkpoint-0042", "iteration": 42,
               "current_phase": "sdlc-validate-codes", "status": "running", "needs_human": False,
               "fingerprint_ids": [f"{key}:sha256:{value}" for key, value in {
                   "requirements": "a" * 64, "design": "b" * 64, "plan": old_basis["plan_digest"], "basis": pointer["sha256"]}.items()]}
        write(f.run_dir / "current-state.json", old)
        write(f.run_dir / "checkpoints/checkpoint-0042.json", old)
        write(f.run_dir / "checkpoints/latest.json", {"checkpoint_id": "checkpoint-0042", "path": "checkpoints/checkpoint-0042.json"})
        write(f.run_dir / "steering/auto-steering.json", steering)
        atomic_bytes(f.run_dir / "STEERING.md", ledger)
        changed = str(Path(engine.__file__).resolve())
        identities = {**old_basis["identities"], changed: "f" * 64}
        review = f.run_dir / "context/phase-upgrade-review.json"
        write(review, {"schema": upgrade.REVIEW, "execution_id": "FEAT-001", "checkpoint_sha256": digest(old),
                       "basis_sha256": pointer["sha256"], "files": {changed: {"before": old_basis["identities"][changed], "after": "f" * 64}}})
        return f, assignment, old, identities, review

    def test_real_integrated_adoption_normal_settlement_and_finished_proof(self):
        import workflow_execution as engine
        f, assignment, old, identities, review = self.fixture()
        coordinator = read(engine.coordinator_path(f.run_dir, "FEAT-001"))
        history = upgrade._inventory(f.run_dir)
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            state = upgrade.adopt(f.run_dir, "FEAT-001", expected_checkpoint_sha256=digest(old),
                                  expected_coordinator_sha256=digest(coordinator), review_path=review, session=f.session)
            self.assertEqual(upgrade._inventory(f.run_dir), history)
            with self.assertRaises((WorkflowError, FileNotFoundError)):
                upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment, state["phase_upgrade_sha256"])
            impact.settle_execution(f.run_dir, "FEAT-001", coordinator["plan_digest"], Path(coordinator["selected_project_root"]))
            proof = upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment, state["phase_upgrade_sha256"])
        self.assertEqual(upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment,
                                                        state["phase_upgrade_sha256"], admitted=proof), proof)
        # A later shared-helper repair is reviewed explicitly against the first
        # adopted target. It neither repeats phase adoption nor renews the task.
        changed = str(Path(engine.__file__).resolve())
        final_identities = {**identities, changed: "e" * 64}
        protected = [engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
                     f.run_dir / "phase-upgrade-intent.json", f.run_dir / "phase/upgrade.json",
                     f.run_dir / "phase/upgrade-complete.json",
                     f.run_dir / "bases/FEAT-001" / (assignment["basis_sha256"] + ".json"),
                     f.run_dir / "bases/FEAT-001" / (proof["new_basis_sha256"] + ".json")]
        before = {str(path): path.read_bytes() for path in protected}
        with mock.patch.object(impact, "_identity_files", return_value=final_identities):
            impact.settle_execution(f.run_dir, "FEAT-001", coordinator["plan_digest"], Path(coordinator["selected_project_root"]))
            final_sha = read(impact._basis_path(f.run_dir, "FEAT-001"))["sha256"]
            followup = {"schema": upgrade.FOLLOWUP_REVIEW, "execution_id": "FEAT-001",
                        "phase_upgrade_sha256": state["phase_upgrade_sha256"],
                        "assignment_digest": assignment["assignment_digest"],
                        "from_basis_sha256": proof["new_basis_sha256"], "to_basis_sha256": final_sha,
                        "files": {changed: {"before": "f" * 64, "after": "e" * 64}}}
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment, state["phase_upgrade_sha256"])
            with self.assertRaises(WorkflowError):
                upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment, state["phase_upgrade_sha256"],
                                                followup_review={**followup, "files": {}})
            final = upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment,
                                                    state["phase_upgrade_sha256"], followup_review=followup)
            self.assertEqual(final["phase_basis_sha256"], proof["new_basis_sha256"])
            self.assertEqual(final["new_basis_sha256"], final_sha)
            from workflow_test_obligations import _finished
            completion = _finished(f.run_dir, "FEAT-001", assignment,
                                   upgrade_sha256=state["phase_upgrade_sha256"], followup_review=followup)
            self.assertEqual(completion["basis_upgrade"], final)
        self.assertEqual({str(path): path.read_bytes() for path in protected}, before)
        self.assertEqual(upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment,
                         state["phase_upgrade_sha256"], followup_review=followup, admitted=final), final)
        self.assertEqual(_finished(f.run_dir, "FEAT-001", assignment, historical=True,
                                   upgrade_sha256=state["phase_upgrade_sha256"], followup_review=followup,
                                   admitted_upgrade=final), completion)
        self.assertEqual(upgrade.observe_completed_basis(f.run_dir, "FEAT-001", assignment,
                                                        state["phase_upgrade_sha256"], admitted=proof), proof)
        self.assertEqual(read(engine.assignment_path(f.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), assignment)
        phase.current(f.run_dir, "FEAT-001")


if __name__ == "__main__":
    unittest.main()
