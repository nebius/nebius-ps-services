"""Private real-Git revision fixtures; native/repair/delivery peers are explicit stubs."""

from contextlib import nullcontext
import copy
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import workflow_completed_test_revision as owner
import workflow_execution as engine
import workflow_revision as ordinary
from workflow_state import WorkflowError, digest, read, write


def git(path, *arguments):
    return subprocess.check_output(["git", *arguments], cwd=path, stderr=subprocess.PIPE).decode().strip()


class CompletedTestRevisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="completed-test-fixture-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.run, self.repo = self.root / "run-test", self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "candidate")
        git(self.repo, "config", "user.name", "Test Owner")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        (self.repo / "tests").mkdir()
        (self.repo / "tests/driver.py").write_text("assert True\n")
        (self.repo / "product.py").write_text("value = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "delivered")
        delivered = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "product.py").write_text("value = 2\n")
        git(self.repo, "commit", "-qam", "incoming candidate")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.execution, self.dispatch, self.classification = "SLICE-002", "d" * 64, "c" * 64
        self.specs = {"requirements": "a" * 64, "design": "b" * 64}
        self.plan_bytes = b"original locked plan\n"
        self.plan_sha = hashlib.sha256(self.plan_bytes).hexdigest()
        self.validation = {"schema": "fixture-full-validation", "task_checks": {"TASK-001": []},
                           "wave_checks": [{"id": "wave", "argv": ["true"]}],
                           "final_checks": [{"id": "final", "argv": ["true"]}]}
        self.basis_value = {"execution_id": self.execution, "plan_digest": self.plan_sha,
                            "identities": {str(Path(owner.__file__).resolve()): "a" * 64}, "owner": "agentic-sdlc"}
        self.basis = engine.canonical_digest(self.basis_value)
        write(self.run / "bases" / self.execution / (self.basis + ".json"), self.basis_value)
        self.original = {"execution_id": self.execution, "status": "integrated", "active_wave": None,
                         "factory_epoch": {"generation": 1}, "plan_digest": self.plan_sha,
                         "integration_head": self.head, "integration_worktree": str(self.repo),
                         "integration_branch": "candidate", "selected_project_root": str(self.repo),
                         "project_root": str(self.repo), "project_scope": ".", "wave_ids": ["WAVE-001"],
                         "task_waves": {"TASK-001": "WAVE-001"}, "factory_finalization": "f" * 64}
        write(engine.coordinator_path(self.run, self.execution), self.original)
        self.wave_path = engine.wave_path(self.run, self.execution, "WAVE-001")
        self.task_path = engine.task_path(self.run, self.execution, "WAVE-001", "TASK-001")
        write(self.wave_path, {"status": "done", "task_ids": ["TASK-001"], "integration_head": self.head})
        write(self.task_path, {"status": "finished", "attempt": 3, "acceptance": "original"})
        self.completion = {"execution_id": "SLICE-001", "result_sha": delivered}
        self.completion_path = self.run / "delivery/SLICE-001/completion.json"
        write(self.completion_path, self.completion)
        self.checks = [{"execution_id": "SLICE-001", "basis_sha256": "1" * 64, "plan_sha256": "2" * 64,
                        "check": {"id": "same", "argv": ["{python}", "-B", "tests/driver.py", "all"]}},
                       {"execution_id": self.execution, "basis_sha256": self.basis, "plan_sha256": self.plan_sha,
                        "check": {"id": "same", "argv": ["{python}", "-B", "product-check.py", "all"]}}]
        self.intent = {"execution_id": self.execution, "candidate_head": self.head,
                       "incorporated": {"SLICE-001": digest(self.completion)}, "checks": self.checks}
        self.reference = digest(self.intent)
        write(self.run / "factory/compositions" / self.reference / "intent.json", self.intent)
        self.retired = {"failure": {"schema": "workflow/composition-failure-v1", "candidate_head": self.head,
                                   "candidate_plan": self.plan_sha, "failure_sha256": "e" * 64},
                        "authority": {"dispatch_id": self.dispatch}}
        self.authority = {"classification_id": self.classification, "dispatch_id": self.dispatch,
                          "integration_commit": self.head, "fingerprints": {
                              **{k: "sha256:" + v for k, v in self.specs.items()},
                              "plan": "sha256:" + self.plan_sha, "basis": "sha256:" + self.basis}}
        self.objective = {"revisions": [{"sha256": "o" * 64}]}
        self.evidence = {"path": "evidence/controls.json", "sha256": digest({"fixture": "passed"})}
        write(self.run / self.evidence["path"], {"fixture": "passed"})
        self.before = {"mode": "100644", "sha256": hashlib.sha256(b"assert True\n").hexdigest()}
        self.declaration = {"schema": owner.PREFIX + "declaration-v1", "composition_reference": self.reference,
                            "files": {"tests/driver.py": {"owner_execution": "SLICE-001",
                                "completion_sha256": digest(self.completion), "check_sha256": digest(self.checks[0]),
                                "before": self.before}}, "causal_evidence": self.evidence,
                            "helper_reviews": [], "reason": "Correct the inherited launcher while retaining its assertions."}
        self.declaration_path, self.review_path = self.run / "evidence/declaration.json", self.run / "evidence/review.json"
        write(self.declaration_path, self.declaration)
        self.quiescent = []
        patches = [
            mock.patch.object(engine, "_execution_transition_lock", side_effect=lambda *_: nullcontext()),
            mock.patch.object(engine, "_load_coordinator", side_effect=lambda r, e: read(engine.coordinator_path(r, e))),
            mock.patch.object(engine, "_wave_satisfied", return_value=True),
            mock.patch("workflow_factory.active", return_value=True),
            mock.patch("workflow_factory.binding", side_effect=lambda *_: self.original["factory_epoch"]),
            mock.patch.object(engine, "_verify_execution_objective_impact", side_effect=lambda *_, **__: self.basis_value),
            mock.patch("workflow_impact.verify_execution", side_effect=lambda *_, **__: self.basis_value),
            mock.patch.object(owner, "authorize_coordinator", return_value=({}, self.objective)),
            mock.patch.object(owner, "validate_run", return_value=({}, self.objective)),
            mock.patch.object(owner, "check_dispatch"),
            mock.patch.object(owner, "_basis", side_effect=lambda *_: self.basis),
            mock.patch.object(ordinary, "_basis", side_effect=lambda *_: self.basis),
            mock.patch.object(ordinary, "_checkout"),
            mock.patch.object(ordinary, "_specs", side_effect=lambda _: (self.repo, self.specs)),
            mock.patch.object(owner, "_authority", side_effect=lambda *_, **__: copy.deepcopy(self.authority)),
            mock.patch("workflow_composition.retirement", side_effect=lambda *_: copy.deepcopy(self.retired)),
            mock.patch("workflow_composition._historical_checks", side_effect=lambda *_: copy.deepcopy(self.checks)),
            mock.patch("workflow_delivery.verify_completion", side_effect=lambda _, value: value),
            mock.patch("workflow_impact._identity_files", side_effect=lambda *_, **__: self.basis_value["identities"]),
            mock.patch("workflow_validation.load_frozen_plan", side_effect=lambda *_, **__: copy.deepcopy(self.validation)),
            mock.patch("workflow_author_operations.guard_mutation", side_effect=lambda *_: self.quiescent.append("author")),
            mock.patch("workflow_composition.require_candidate_mutable", side_effect=lambda *_: self.quiescent.append("composition")),
            mock.patch("workflow_composition.execution_quiescent", side_effect=lambda *_: self.quiescent.append("execution")),
            mock.patch("workflow_validation.require_quiescent", side_effect=lambda *_: self.quiescent.append("validators")),
            mock.patch("workflow_resources.require_released", side_effect=lambda *_: self.quiescent.append("leases")),
            mock.patch("workflow_deferred_writers.require_no_live_writers", side_effect=lambda *_: self.quiescent.append("writers")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def prepare(self):
        return owner.prepare_completed_test_revision(self.run, self.execution, self.classification, self.dispatch,
                                                     self.reference, self.declaration_path, "fixture-native")

    def edit_review(self, prepared):
        (self.repo / "tests/driver.py").write_text("# corrected launcher\nassert True\n")
        after = {"mode": "100644", "sha256": hashlib.sha256((self.repo / "tests/driver.py").read_bytes()).hexdigest()}
        review = {"schema": owner.PREFIX + "review-v1", "prepare_sha256": prepared["sha256"],
                  "files": {"tests/driver.py": {"before": self.before, "after": after}},
                  "original_checks_sha256": digest(self.checks), "controls": [self.evidence],
                  "reason": "Assertions and negative controls preserved; private fixture verifies the launcher."}
        review.update({k: True for k in ("test_only", "criteria_unchanged", "assertions_preserved",
                                        "negative_controls_preserved", "full_original_aggregate_required")})
        write(self.review_path, review)
        return review

    def seal(self):
        return owner.seal_completed_test_revision(self.run, self.execution, self.dispatch, self.review_path,
                                                  "test: correct inherited launcher", "fixture-native")

    def coordinator(self):
        return read(engine.coordinator_path(self.run, self.execution))

    def test_full_prepare_seal_and_replay_preserve_original_history(self):
        history = {p: p.read_bytes() for p in (self.wave_path, self.task_path, self.completion_path)}
        prepared = self.prepare()
        self.assertEqual(self.prepare(), prepared)
        self.assertEqual(owner.observe_completed_test_revision(self.run, self.execution), prepared)
        self.edit_review(prepared)
        sealed = self.seal()
        self.assertEqual(self.seal(), sealed)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^"), self.head)
        self.assertEqual(git(self.repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"), "tests/driver.py")
        self.assertEqual({p: p.read_bytes() for p in history}, history)
        self.assertEqual(self.coordinator()["factory_replan_from"], self.original["plan_digest"])
        self.assertEqual(self.coordinator()["factory_finalization"], self.original["factory_finalization"])
        self.assertNotIn(owner.MARKER, self.coordinator())
        self.assertEqual(set(self.quiescent), {"author", "composition", "execution", "validators", "leases", "writers"})

    def test_unselected_prepare_is_inert_and_exact_clean_replay_only(self):
        original_save = engine._save_coordinator
        with mock.patch.object(engine, "_save_coordinator", side_effect=RuntimeError("publication cut")):
            with self.assertRaisesRegex(RuntimeError, "publication cut"):
                self.prepare()
        self.assertEqual(self.coordinator(), self.original)
        with self.assertRaises(WorkflowError):
            owner.observe_completed_test_revision(self.run, self.execution)
        (self.repo / "tests/driver.py").write_text("assert False\n")
        with self.assertRaises(WorkflowError):
            self.prepare()
        (self.repo / "tests/driver.py").write_text("assert True\n")
        self.assertTrue(original_save)
        self.prepare()
        self.assertEqual(self.coordinator()[owner.MARKER], self.dispatch)

    def test_crash_after_commit_recovers_only_exact_journaled_child(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        original_save = owner._save
        def interrupted(path, value):
            if path.name == "sealed.json":
                raise RuntimeError("seal publication cut")
            return original_save(path, value)
        with mock.patch.object(owner, "_save", side_effect=interrupted):
            with self.assertRaisesRegex(RuntimeError, "seal publication cut"):
                self.seal()
        committed = git(self.repo, "rev-parse", "HEAD")
        self.assertNotEqual(committed, self.head)
        with mock.patch("workflow_impact.verify_execution", return_value=self.basis_value) as verify:
            self.assertEqual(self.seal()["head"], committed)
            verify.assert_called_once_with(self.run, self.execution, self.plan_sha, self.repo, strict_head=False)

    def test_current_input_drift_after_prepare_denies_staging(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        with mock.patch.object(engine, "_verify_execution_objective_impact",
                               return_value={**self.basis_value, "execution_policy": "changed"}):
            with self.assertRaises(WorkflowError):
                self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "")

    def queue_factory_change(self):
        request = {"schema": "workflow/input-change-v1", "run_id": self.run.name,
                   "before": "a" * 64}
        write(self.run / "factory/changes" / (digest(request) + ".json"), request)
        write(self.run / "factory/pending.json", {"sha256": digest(request), "request": request})

    def test_pending_factory_change_denies_prepare_without_basis_drift(self):
        self.queue_factory_change()
        with self.assertRaisesRegex(engine.ExecutionError, "publication is queued"):
            self.prepare()
        self.assertEqual(self.coordinator(), self.original)
        self.assertFalse(owner._directory(self.run, self.execution, self.dispatch).exists())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_pending_factory_change_denies_staging_without_basis_drift(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        self.queue_factory_change()
        with self.assertRaisesRegex(engine.ExecutionError, "publication is queued"):
            self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "")

    def test_factory_change_after_staging_denies_commit(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        original_git = ordinary._git
        def queue_after_stage(path, *arguments):
            result = original_git(path, *arguments)
            if arguments == ("add", "-A"):
                self.queue_factory_change()
            return result
        with mock.patch.object(ordinary, "_git", side_effect=queue_after_stage):
            with self.assertRaisesRegex(engine.ExecutionError, "publication is queued"):
                self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "tests/driver.py")

    def test_current_input_drift_after_staging_denies_commit(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        with mock.patch.object(engine, "_verify_execution_objective_impact", side_effect=[
                self.basis_value, WorkflowError("REPLAN_REQUIRED", "current resource scope changed")]) as verify:
            with self.assertRaises(WorkflowError):
                self.seal()
            self.assertEqual(verify.call_count, 2)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "tests/driver.py")

    def test_unjournaled_commit_cannot_use_relaxed_current_basis_check(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        git(self.repo, "commit", "-qam", "unjournaled child")
        with mock.patch("workflow_impact.verify_execution") as verify:
            with self.assertRaises((WorkflowError, FileNotFoundError)):
                self.seal()
            verify.assert_not_called()

    def test_closed_replay_rejects_branch_lifecycle_and_foreign_owner(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        self.seal()
        original = self.coordinator()
        for delta in ({"status": "sealed"}, {"test_revision_id": "f" * 64}, {"active_wave": "WAVE-001"}):
            write(engine.coordinator_path(self.run, self.execution), {**original, **delta})
            with self.subTest(delta=delta), self.assertRaises(WorkflowError):
                self.seal()
        write(engine.coordinator_path(self.run, self.execution), original)
        git(self.repo, "switch", "-c", "foreign-branch")
        with self.assertRaises(WorkflowError):
            self.seal()

    def test_erased_empty_and_truncated_history_cannot_disable_hooks(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        self.seal()
        current = self.coordinator()
        missing = {k: v for k, v in current.items() if k != owner.HISTORY}
        for value in (missing, {**current, owner.HISTORY: []}):
            with self.subTest(value=value), self.assertRaises(WorkflowError):
                owner.require_original_checks(self.run, self.execution, value, [])
        extra = owner._directory(self.run, self.execution, "f" * 64) / "sealed.json"
        write(extra, {"fixture": "unlisted immutable seal"})
        with self.assertRaises(WorkflowError):
            owner._completed(self.run, self.execution, current)

    def test_history_order_requires_exact_recorded_prefix(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        sealed = self.seal()
        current = self.coordinator()
        prior = current[owner.HISTORY][0]
        later = {"revision_id": "f" * 64, "sha256": "e" * 64}
        directory = owner._directory(self.run, self.execution, later["revision_id"])
        write(directory / "sealed.json", {"fixture": "later immutable seal"})
        original_record = owner._record
        later_prepared = {**prepared, "coordinator": {**prepared["coordinator"], owner.HISTORY: [prior]}}
        intent = read(owner._directory(self.run, self.execution, self.dispatch) / "commit.json")
        later_sealed = {**sealed, "sha256": later["sha256"]}
        def record(path, kind):
            if path.parent == directory:
                return {"prepare": later_prepared, "sealed": later_sealed, "commit": intent}[kind]
            return original_record(path, kind)
        with mock.patch.object(owner, "_record", side_effect=record), self.assertRaises(WorkflowError):
            owner._completed(self.run, self.execution, {**current, owner.HISTORY: [later, prior]})

    def test_normal_finalization_owner_requires_fresh_guard_before_its_receipt(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        sealed = self.seal()
        with mock.patch.object(engine, "_prerequisite_work"):
            with self.assertRaises(WorkflowError):
                engine.finalize_candidate(self.run, self.execution, "fixture final evidence", "fixture finalization")
        self.assertFalse((self.run / "factory/finalizations").exists())
        current = self.coordinator()
        current.update(plan_digest="9" * 64)
        current.pop("factory_replan_from")
        write(engine.coordinator_path(self.run, self.execution), current)
        with mock.patch.object(engine, "_prerequisite_work"), mock.patch("workflow_validation.load_plan", return_value=self.validation), \
                mock.patch("workflow_issue_resolution.seal_evidence", return_value=None), \
                mock.patch("workflow_validation.verify", side_effect=WorkflowError("RESULT_INVALID", "stale receipt")):
            with self.assertRaises(WorkflowError):
                engine.finalize_candidate(self.run, self.execution, "fixture final evidence", "fixture finalization")
        self.assertFalse((self.run / "factory/finalizations").exists())
        with mock.patch.object(engine, "_prerequisite_work"), mock.patch("workflow_validation.load_plan", return_value=self.validation), \
                mock.patch("workflow_issue_resolution.seal_evidence", return_value=None), \
                mock.patch("workflow_validation.verify", return_value=(Path("fixture-fresh.json"), {})) as verified:
            finalized = engine.finalize_candidate(self.run, self.execution, "fixture final evidence", "fixture finalization")
            verified.assert_called_once_with(self.run, self.execution, None)
        receipt = read(self.run / "factory/finalizations" / (finalized["factory_finalization"] + ".json"))
        self.assertEqual(receipt["head"], sealed["head"])
        self.assertEqual(receipt["plan_sha256"], "9" * 64)

    def test_pending_rejects_foreign_revision_and_changed_history(self):
        self.prepare()
        coordinator = self.coordinator()
        write(engine.coordinator_path(self.run, self.execution), {**coordinator, "test_revision_id": "f" * 64})
        with self.assertRaises(WorkflowError):
            owner.observe_completed_test_revision(self.run, self.execution)
        write(engine.coordinator_path(self.run, self.execution), coordinator)
        write(self.task_path, {**read(self.task_path), "attempt": 0})
        with self.assertRaises(WorkflowError):
            owner.observe_completed_test_revision(self.run, self.execution)

    def test_rejects_authoring_checkpoints_and_nonintegrated_lifecycle(self):
        for change in ({"authoring_checkpoints": ["a" * 64]}, {"status": "waves_running"},
                       {"status": "done"}, {"active_wave": "WAVE-001"}, {"promoted_head": self.head}):
            with self.subTest(change=change):
                write(engine.coordinator_path(self.run, self.execution), {**self.original, **change})
                with self.assertRaises(WorkflowError):
                    self.prepare()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_rejects_unowned_or_changed_delivered_driver(self):
        selected = self.declaration["files"]["tests/driver.py"]
        for change in ({"owner_execution": self.execution}, {"check_sha256": "f" * 64},
                       {"completion_sha256": "e" * 64}, {"before": {**self.before, "mode": "100755"}}):
            with self.subTest(change=change):
                bad = {**self.declaration, "files": {"tests/driver.py": {**selected, **change}}}
                write(self.declaration_path, bad)
                with self.assertRaises(WorkflowError):
                    self.prepare()
        self.assertEqual(self.coordinator(), self.original)

    def test_wrong_retirement_dispatch_or_candidate_head_denied(self):
        original = copy.deepcopy(self.retired)
        self.retired["authority"]["dispatch_id"] = "f" * 64
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.retired = original
        self.authority["integration_commit"] = "f" * 40
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.assertEqual(self.coordinator(), self.original)

    def test_rejects_product_path_even_when_tracked_and_reviewed(self):
        bad = copy.deepcopy(self.declaration)
        bad["files"] = {"product.py": {**bad["files"]["tests/driver.py"],
                          "before": {"mode": "100644", "sha256": hashlib.sha256(b"value = 2\n").hexdigest()}}}
        write(self.declaration_path, bad)
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_quiescence_failure_precedes_prepare_effects(self):
        for name in ("workflow_author_operations.guard_mutation", "workflow_validation.require_quiescent",
                     "workflow_resources.require_released", "workflow_deferred_writers.require_no_live_writers"):
            with self.subTest(name=name), mock.patch(name, side_effect=WorkflowError("BUSY", "live owner")):
                with self.assertRaises(WorkflowError):
                    self.prepare()
                self.assertEqual(self.coordinator(), self.original)
                self.assertFalse(owner._directory(self.run, self.execution, self.dispatch).exists())

    def test_material_or_author_custody_denies_seal_before_git_effects(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        with mock.patch("workflow_author_operations.guard_mutation", side_effect=WorkflowError("BUSY", "custody")) as guard:
            with self.assertRaises(WorkflowError):
                self.seal()
            guard.assert_called_once_with(self.run, "helpers", self.execution)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "")

    def test_prepare_seal_bridges_only_reviewed_current_helper_basis(self):
        old = self.basis
        helper = next(iter(self.basis_value["identities"]))
        self.basis_value = {**self.basis_value, "identities": {helper: "b" * 64}}
        self.basis = engine.canonical_digest(self.basis_value)
        write(self.run / "bases" / self.execution / (self.basis + ".json"), self.basis_value)
        review = {"schema": "workflow/completed-test-helper-review-v1", "execution_id": self.execution,
                  "from_basis_sha256": old, "to_basis_sha256": self.basis,
                  "files": {helper: {"before": "a" * 64, "after": "b" * 64}}}
        write(self.run / "evidence/helpers.json", review)
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.declaration["helper_reviews"] = [{"path": "evidence/helpers.json", "sha256": digest(review)}]
        write(self.declaration_path, self.declaration)
        with mock.patch("workflow_impact._identity_files", return_value={helper: "c" * 64}):
            with self.assertRaises(WorkflowError):
                self.prepare()
        prepared = self.prepare()
        self.assertEqual(prepared["authority"]["fingerprints"]["basis"], "sha256:" + old)
        self.assertEqual(prepared["basis_sha256"], self.basis)
        self.edit_review(prepared)
        self.assertEqual(self.seal()["parent"], self.head)

    def test_spec_helper_bridge_keeps_current_identity_fence_before_effects(self):
        catalog = Path(owner.__file__).resolve().parents[2]
        helpers = [str(catalog / "maintain-project-specs/scripts/project_specs_lib" / name)
                   for name in ("contracts.py", "targets.py", "transaction.py")]
        helpers.append(str(catalog / "sdlc-start/SKILL.md"))
        old_value = {**self.basis_value, "identities": {
            **self.basis_value["identities"], **{name: "a" * 64 for name in helpers}}}
        old = engine.canonical_digest(old_value)
        write(self.run / "bases" / self.execution / (old + ".json"), old_value)
        self.authority["fingerprints"]["basis"] = "sha256:" + old
        self.checks[1]["basis_sha256"] = old
        self.reference = digest(self.intent)
        write(self.run / "factory/compositions" / self.reference / "intent.json", self.intent)
        self.declaration["composition_reference"] = self.reference
        self.basis_value = {**old_value, "identities": {
            **old_value["identities"], **{name: "b" * 64 for name in helpers}}}
        self.basis = engine.canonical_digest(self.basis_value)
        write(self.run / "bases" / self.execution / (self.basis + ".json"), self.basis_value)
        review = {"schema": "workflow/completed-test-helper-review-v1", "execution_id": self.execution,
                  "from_basis_sha256": old, "to_basis_sha256": self.basis,
                  "files": {name: {"before": "a" * 64, "after": "b" * 64} for name in helpers}}
        write(self.run / "evidence/spec-helper-review.json", review)
        self.declaration["helper_reviews"] = [{"path": "evidence/spec-helper-review.json", "sha256": digest(review)}]
        write(self.declaration_path, self.declaration)
        changed = {**self.basis_value["identities"], helpers[-1]: "c" * 64}
        with mock.patch("workflow_impact._identity_files", return_value=changed), self.assertRaises(WorkflowError):
            self.prepare()
        self.assertFalse(owner._directory(self.run, self.execution, self.dispatch).exists())
        prepared = self.prepare()
        self.edit_review(prepared)
        with mock.patch("workflow_impact._identity_files", return_value=changed), self.assertRaises(WorkflowError):
            self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "")
        self.assertEqual(self.seal()["parent"], self.head)

    def test_review_rejects_weakened_flags_original_checks_and_control_evidence(self):
        prepared = self.prepare()
        good = self.edit_review(prepared)
        for key in ("test_only", "criteria_unchanged", "assertions_preserved", "negative_controls_preserved",
                    "full_original_aggregate_required", "original_checks_sha256", "prepare_sha256"):
            with self.subTest(key=key):
                write(self.review_path, {**good, key: False})
                with self.assertRaises(WorkflowError):
                    self.seal()
        write(self.review_path, {**good, "controls": [{**self.evidence, "sha256": "e" * 64}]})
        with self.assertRaises(WorkflowError):
            self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_unrelated_dirty_path_and_changed_mode_prevent_commit(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        (self.repo / "product.py").write_text("value = 99\n")
        with self.assertRaises(WorkflowError):
            self.seal()
        (self.repo / "product.py").write_text("value = 2\n")
        (self.repo / "tests/driver.py").chmod(0o755)
        with self.assertRaises(engine.ExecutionError):
            self.seal()
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_symlink_and_untracked_driver_rejected(self):
        path = self.repo / "tests/driver.py"
        path.unlink()
        path.symlink_to(self.repo / "product.py")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.prepare()
        self.assertEqual(self.coordinator(), self.original)

    def test_continuation_requires_full_contract_new_plan_and_fresh_receipt(self):
        prepared = self.prepare()
        self.edit_review(prepared)
        self.seal()
        coordinator = self.coordinator()
        plan = self.root / "plan-v2.md"
        plan.write_bytes(self.plan_bytes)
        with self.assertRaises(WorkflowError):
            owner.review_replan(self.run, self.execution, coordinator, plan, self.validation)
        plan.write_text("distinct locked plan\n")
        owner.review_replan(self.run, self.execution, coordinator, plan, self.validation)
        with self.assertRaises(WorkflowError):
            owner.review_replan(self.run, self.execution, coordinator, plan, {**self.validation, "task_checks": {}})
        with self.assertRaises(WorkflowError):
            owner.require_final_validation(self.run, self.execution, coordinator)
        coordinator = {**coordinator, "plan_digest": hashlib.sha256(plan.read_bytes()).hexdigest()}
        coordinator.pop("factory_replan_from")
        with mock.patch("workflow_validation.load_plan", return_value=self.validation), mock.patch(
                "workflow_validation.verify", side_effect=WorkflowError("RESULT_INVALID", "stale final PASS")) as verify:
            with self.assertRaises(WorkflowError):
                owner.require_final_validation(self.run, self.execution, coordinator)
            verify.assert_called_once_with(self.run, self.execution, None)
        with mock.patch("workflow_validation.load_plan", return_value=self.validation), mock.patch(
                "workflow_validation.verify", return_value=(Path("fresh.json"), {"head": git(self.repo, "rev-parse", "HEAD")})):
            owner.require_final_validation(self.run, self.execution, coordinator)
            checks = [self.checks[0], {**self.checks[1], "plan_sha256": coordinator["plan_digest"]}]
            owner.require_original_checks(self.run, self.execution, coordinator, checks)
            owner.require_original_checks(self.run, self.execution, coordinator, [*checks,
                {"execution_id": "SLICE-003", "check": {"id": "new-peer"}}])
            for altered in (checks[1:], [checks[0], {**checks[1], "check": {"id": "same", "argv": ["true"]}}],
                            [{**checks[0], "basis_sha256": "f" * 64}, checks[1]]):
                with self.subTest(altered=altered), self.assertRaises(WorkflowError):
                    owner.require_original_checks(self.run, self.execution, coordinator, altered)

    def test_absent_revision_hooks_are_no_effect(self):
        with mock.patch.object(owner, "_verify_archive", side_effect=AssertionError("unrelated archive read")):
            owner.review_replan(self.run, self.execution, self.original, Path("absent"), {})
            owner.require_final_validation(self.run, self.execution, self.original)
            owner.require_original_checks(self.run, self.execution, self.original, [])


class CompletedTestHelperBridgeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="completed-test-bridge-")
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name).resolve() / "run-test"
        self.execution = "SLICE-002"
        helper = str(Path(owner.__file__).resolve())
        self.values = [{"execution_id": self.execution, "plan_digest": "a" * 64,
                        "requirements_sha256": "b" * 64, "identities": {helper: value * 64}}
                       for value in ("a", "b", "c")]
        self.identities = [self.save(value) for value in self.values]
        self.authority = {"fingerprints": {"basis": "sha256:" + self.identities[0]}}
        self.refs = [self.review(index, helper) for index in range(2)]

    def save(self, value):
        identity = engine.canonical_digest(value)
        write(self.run / "bases" / self.execution / (identity + ".json"), value)
        return identity

    def review(self, index, helper):
        value = {"schema": "workflow/completed-test-helper-review-v1", "execution_id": self.execution,
                 "from_basis_sha256": self.identities[index], "to_basis_sha256": self.identities[index + 1],
                 "files": {helper: {"before": self.values[index]["identities"][helper],
                                     "after": self.values[index + 1]["identities"][helper]}}}
        path = f"evidence/hop-{index}.json"
        write(self.run / path, value)
        return {"path": path, "sha256": digest(value)}

    def spec_values(self):
        catalog = Path(owner.__file__).resolve().parents[2]
        paths = [str(catalog / "maintain-project-specs/scripts/project_specs_lib" / name)
                 for name in ("contracts.py", "targets.py", "transaction.py")]
        before = copy.deepcopy(self.values[0])
        before["identities"].update({name: "a" * 64 for name in paths})
        after = {**before, "identities": {name: "b" * 64 for name in before["identities"]}}
        return before, after, paths

    def observed_bridge(self, before, after, *, omitted=None):
        source, target = self.save(before), self.save(after)
        files = {name: {"before": before["identities"].get(name), "after": after["identities"].get(name)}
                 for name in set(before["identities"]) | set(after["identities"])
                 if before["identities"].get(name) != after["identities"].get(name) and name != omitted}
        value = {"schema": "workflow/completed-test-helper-review-v1", "execution_id": self.execution,
                 "from_basis_sha256": source, "to_basis_sha256": target, "files": files}
        write(self.run / "evidence/spec-helpers.json", value)
        return owner._helper_bridge(self.run, self.execution, {"fingerprints": {"basis": "sha256:" + source}}, target,
            [{"path": "evidence/spec-helpers.json", "sha256": digest(value)}])

    def coordinator_values(self):
        name = str(Path(owner.__file__).resolve().parents[2] / "sdlc-start/SKILL.md")
        before = copy.deepcopy(self.values[0])
        before["identities"][name] = "a" * 64
        after = {**before, "identities": {**before["identities"], name: "b" * 64}}
        return before, after, name

    def test_existing_coordinator_skill_in_exact_reviewed_completed_test_bridge(self):
        before, after, name = self.coordinator_values()
        observed = self.observed_bridge(before, after)
        self.assertEqual(observed["reviews"][0]["review"]["files"],
                         {name: {"before": "a" * 64, "after": "b" * 64}})

    def test_retained_workflow_instruction_chain_requires_exact_review(self):
        from workflow_support_revision import _helper_delta
        catalog = Path(owner.__file__).resolve().parents[2]
        paths = [str(catalog / relative) for relative in (
            "implement/SKILL.md", "implement/references/implementation-loop.md",
            "sdlc-start/references/state-schema.md")]
        before = copy.deepcopy(self.values[0])
        before["identities"].update({name: "a" * 64 for name in paths})
        after = {**before, "identities": {**before["identities"], **{name: "b" * 64 for name in paths}}}
        observed = self.observed_bridge(before, after)
        self.assertEqual(set(observed["reviews"][0]["review"]["files"]), set(paths))
        with self.assertRaises(WorkflowError):
            _helper_delta(before, after)
        for name in paths:
            with self.subTest(omitted=name), self.assertRaises(WorkflowError):
                self.observed_bridge(before, after, omitted=name)
        with self.assertRaises(WorkflowError):
            self.observed_bridge(before, {**after, "plan_digest": "changed"})

    def test_coordinator_skill_preserves_ordinary_and_unresolved_modes(self):
        from workflow_support_revision import _helper_delta
        before, after, name = self.coordinator_values()
        for keywords in ({}, {"completed_test": False}):
            with self.subTest(keywords=keywords), self.assertRaises(WorkflowError):
                _helper_delta(before, after, **keywords)
        self.assertEqual(_helper_delta(before, after, unresolved=True),
                         {name: {"before": "a" * 64, "after": "b" * 64}})

    def test_coordinator_skill_rejects_foreign_alias_and_sibling_identities(self):
        before, after, canonical = self.coordinator_values()
        invalid = [canonical.replace("/sdlc-start/", "/sdlc-start/./"),
                   canonical.replace("/sdlc-start/", "/sdlc-start//"),
                   canonical.replace("/sdlc-start/", "/sdlc-start/../sdlc-start/"),
                   "/foreign/catalog/sdlc-start/SKILL.md",
                   str(Path(canonical).with_name("README.md")),
                   str(Path(canonical).parents[1] / "other-skill/SKILL.md"),
                   "/private/fixture/product/AGENTS.md"]
        for name in invalid:
            old = {**before, "identities": {name: "a" * 64}}
            new = {**after, "identities": {name: "b" * 64}}
            with self.subTest(name=name), self.assertRaises(WorkflowError):
                self.observed_bridge(old, new)

    def test_coordinator_skill_rejects_added_deleted_missing_and_invalid_hashes(self):
        before, after, name = self.coordinator_values()
        for location, value in (("before", None), ("after", None), ("before", "bad"),
                                ("after", "bad"), ("before", "A" * 64), ("after", 1)):
            old, new = copy.deepcopy(before), copy.deepcopy(after)
            identities = old["identities"] if location == "before" else new["identities"]
            if value is None:
                identities.pop(name)
            else:
                identities[name] = value
            with self.subTest(location=location, value=value), self.assertRaises(WorkflowError):
                self.observed_bridge(old, new)
        with self.assertRaises(WorkflowError):
            self.observed_bridge(before, after, omitted=name)

    def test_coordinator_skill_rejects_nonidentity_contract_drift(self):
        before, after, _ = self.coordinator_values()
        for key in ("plan_digest", "requirements_sha256", "execution_policy", "task_acceptance_policy"):
            with self.subTest(key=key), self.assertRaises(WorkflowError):
                self.observed_bridge(before, {**after, key: "changed"})

    def test_exact_three_spec_helpers_in_reviewed_completed_test_bridge(self):
        before, after, paths = self.spec_values()
        observed = self.observed_bridge(before, after)
        self.assertTrue(set(paths) <= set(observed["reviews"][0]["review"]["files"]))

    def test_each_spec_helper_is_individually_reviewable(self):
        before, after, paths = self.spec_values()
        for name in paths:
            with self.subTest(name=name):
                single = {**before, "identities": {**before["identities"], name: after["identities"][name]}}
                observed = self.observed_bridge(before, single)
                self.assertEqual(set(observed["reviews"][0]["review"]["files"]), {name})

    def test_ordinary_and_unresolved_helpers_still_deny_spec_helpers(self):
        from workflow_support_revision import _helper_delta
        before, after, _ = self.spec_values()
        for keywords in ({}, {"unresolved": True}, {"completed_test": False}):
            with self.subTest(keywords=keywords), self.assertRaises(WorkflowError):
                _helper_delta(before, after, **keywords)

    def test_typed_selector_rejects_mixed_and_nonboolean_modes(self):
        from workflow_support_revision import _helper_delta
        before, after, _ = self.spec_values()
        for keywords in ({"completed_test": True, "unresolved": True}, {"completed_test": 1},
                         {"completed_test": "completed_test"}, {"completed_test": None}):
            with self.subTest(keywords=keywords), self.assertRaises(WorkflowError):
                _helper_delta(before, after, **keywords)

    def test_spec_bridge_rejects_siblings_foreign_roots_and_aliases(self):
        before, after, paths = self.spec_values()
        canonical = paths[0]
        invalid = [str(Path(canonical).with_name("source_bundle.py")),
                   "/foreign/catalog/maintain-project-specs/scripts/project_specs_lib/contracts.py",
                   canonical.replace("/project_specs_lib/", "/project_specs_lib/./"),
                   canonical.replace("/project_specs_lib/", "/project_specs_lib/../project_specs_lib/"),
                   canonical.replace("/project_specs_lib/", "/project_specs_lib//")]
        for name in invalid:
            old = {**before, "identities": {name: "a" * 64}}
            new = {**after, "identities": {name: "b" * 64}}
            with self.subTest(name=name), self.assertRaises(WorkflowError):
                self.observed_bridge(old, new)

    def test_spec_bridge_rejects_addition_deletion_and_bad_hashes(self):
        before, after, paths = self.spec_values()
        for name in paths:
            for location, value in (("before", None), ("after", None), ("before", "bad"), ("after", "bad")):
                old, new = copy.deepcopy(before), copy.deepcopy(after)
                identities = old["identities"] if location == "before" else new["identities"]
                if value is None:
                    identities.pop(name)
                else:
                    identities[name] = value
                with self.subTest(name=name, location=location, value=value), self.assertRaises(WorkflowError):
                    self.observed_bridge(old, new)

    def test_spec_bridge_rejects_nonidentity_drift_and_incomplete_review(self):
        before, after, paths = self.spec_values()
        for key in ("plan_digest", "requirements_sha256", "execution_policy", "task_acceptance_policy"):
            with self.subTest(key=key), self.assertRaises(WorkflowError):
                self.observed_bridge(before, {**after, key: "changed"})
        for name in paths:
            with self.subTest(omitted=name), self.assertRaises(WorkflowError):
                self.observed_bridge(before, after, omitted=name)

    def test_same_one_and_two_hop_exact_provenance(self):
        for count in (0, 1, 2):
            value = owner._helper_bridge(self.run, self.execution, self.authority, self.identities[count], self.refs[:count])
            self.assertEqual(value["event_basis_sha256"], self.identities[0])
            self.assertEqual(len(value["reviews"]), count)

    def test_missing_reversed_extra_and_unrelated_hops_rejected(self):
        for refs in ([], self.refs[:1], self.refs[::-1], [self.refs[1]], [*self.refs, self.refs[0]]):
            with self.subTest(refs=refs), self.assertRaises((WorkflowError, RuntimeError)):
                owner._helper_bridge(self.run, self.execution, self.authority, self.identities[2], refs)

    def test_hash_changes_and_mixed_nonhelper_basis_rejected(self):
        reference = self.refs[0]
        value = read(self.run / reference["path"])
        write(self.run / reference["path"], {**value, "execution_id": "SLICE-003"})
        with self.assertRaises(WorkflowError):
            owner._helper_bridge(self.run, self.execution, self.authority, self.identities[1], [reference])
        changed = {**self.values[1], "requirements_sha256": "f" * 64}
        identity = self.save(changed)
        altered = {**value, "to_basis_sha256": identity}
        write(self.run / reference["path"], altered)
        with self.assertRaises(RuntimeError):
            owner._helper_bridge(self.run, self.execution, self.authority, identity,
                                 [{**reference, "sha256": digest(altered)}])

    def test_helper_deletion_and_foreign_product_identity_denied(self):
        for identities in ({}, {"/private/fixture/product.py": "f" * 64}):
            after = {**self.values[0], "identities": identities}
            target = self.save(after)
            before = self.values[0]["identities"]
            value = {"schema": "workflow/completed-test-helper-review-v1", "execution_id": self.execution,
                     "from_basis_sha256": self.identities[0], "to_basis_sha256": target,
                     "files": {name: {"before": before.get(name), "after": identities.get(name)}
                               for name in set(before) | set(identities) if before.get(name) != identities.get(name)}}
            write(self.run / "evidence/invalid.json", value)
            with self.subTest(identities=identities), self.assertRaises(RuntimeError):
                owner._helper_bridge(self.run, self.execution, self.authority, target,
                                     [{"path": "evidence/invalid.json", "sha256": digest(value)}])


class CompletedTestAuthorityTests(unittest.TestCase):
    def setUp(self):
        from workflow_task_acceptance import _repair_owner
        self.rc = _repair_owner()
        self.run, self.execution = Path("/private/fixture/run"), "SLICE-002"
        self.proof = {"schema": "workflow/composition-failure-v1", "failure_sha256": "f" * 64}
        self.event = {"event_id": "e" * 64, "execution_id": self.execution,
                      "execution_lifecycle": "waves_completed", "integration_commit": "a" * 40,
                      "evidence_digests": {"composition_failure": "sha256:" + digest(self.proof)},
                      "fingerprints": {"plan": "sha256:" + "b" * 64}, "blocker_key": "fixture"}
        self.classification = {"classification_id": "c" * 64, "event_id": self.event["event_id"],
                               "diagnosis_id": "d" * 64, "execution_id": self.execution,
                               "classification": "TEST_DEFECT", "status": "routed", "confidence": "proven",
                               "corrective_mode": "test_repair", "next_recommended_skill": "sdlc-tdd"}
        self.diagnosis = {"result": "test_defect", "confidence": "proven"}
        identity = {"blocker_key": "fixture", "ordinal": 3, "classification_id": "c" * 64,
                    "remedy_scale": "localized", "hypothesis": "repair fixture", "evidence_reference": "exact proof"}
        self.dispatch = self.rc._digest(identity)
        self.receipt = {**identity, "dispatch_id": self.dispatch, "event_id": self.event["event_id"],
                        "diagnosis_id": "d" * 64, "status": "dispatched", "result": None}
        self.control = {"status": "remediating", "current_classification_id": "c" * 64,
                        "active_blocker": {"attempts": [self.receipt], "total_attempts": 3}}
        patches = [mock.patch.object(self.rc, "_load_classification", side_effect=lambda *_: self.classification),
                   mock.patch.object(self.rc, "_load_event", side_effect=lambda *_: self.event),
                   mock.patch.object(self.rc, "_load_diagnosis", side_effect=lambda *_: self.diagnosis),
                   mock.patch.object(self.rc, "_read_json", side_effect=lambda *_: self.receipt),
                   mock.patch.object(self.rc, "_load_control", side_effect=lambda *_: self.control),
                   mock.patch.object(self.rc, "_pending_repair", side_effect=lambda *_: (self.classification, self.receipt))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def authority(self, fingerprint=None, active=True):
        return self.rc.completed_test_authority(self.run, self.execution, "c" * 64, self.dispatch,
                                               fingerprint or digest(self.proof), require_active=active)

    def test_exact_counted_proven_authority_preserves_accounting(self):
        before = copy.deepcopy(self.control)
        value = self.authority()
        self.assertEqual(value["dispatch_id"], self.dispatch)
        self.assertEqual(value["fingerprints"], self.event["fingerprints"])
        self.assertEqual(self.control, before)

    def test_nested_and_compact_failure_hashes_are_not_aliases(self):
        import json
        compact = hashlib.sha256(json.dumps(self.proof, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertNotEqual(compact, digest(self.proof))
        for fingerprint in (self.proof["failure_sha256"], compact):
            with self.subTest(fingerprint=fingerprint), self.assertRaises(self.rc.RepairControlError):
                self.authority(fingerprint)

    def test_wrong_class_mode_confidence_or_lifecycle_is_denied(self):
        for key, value in (("classification", "IMPLEMENTATION_DEFECT"), ("corrective_mode", "test_revision"),
                           ("confidence", "hypothesis"), ("next_recommended_skill", "sdlc-implement-plan")):
            original = self.classification[key]
            with self.subTest(key=key):
                self.classification[key] = value
                with self.assertRaises(self.rc.RepairControlError):
                    self.authority()
                self.classification[key] = original
        self.event["execution_lifecycle"] = "active_task"
        with self.assertRaises(self.rc.RepairControlError):
            self.authority()

    def test_no_completed_dispatch_or_inactive_effect_authority(self):
        self.control["status"] = "diagnosis_required"
        with self.assertRaises(self.rc.RepairControlError):
            self.authority()
        self.assertEqual(self.authority(active=False)["dispatch_id"], self.dispatch)
        self.receipt["result"] = "failed_same_blocker"
        with self.assertRaises(self.rc.RepairControlError):
            self.authority(active=False)

    def test_ordinary_active_wave_owner_does_not_accept_completed_lifecycle(self):
        with self.assertRaises(self.rc.RepairControlError):
            self.rc.prepared_test_authority(self.run, self.execution, "c" * 64, self.dispatch)


class CompletedTestWiringTests(unittest.TestCase):
    def test_private_cli_delegates_exact_arguments(self):
        import workflow_transition as cli
        cases = [
            ("prepare-completed-test-pin-revision", ["--classification-id", "c" * 64, "--dispatch-id", "d" * 64,
             "--declaration", "/private/fixture/declaration.json"], "prepare_completed_test_pin_revision",
             (Path("/private/fixture/run"), "SLICE-002", "c" * 64, "d" * 64,
              Path("/private/fixture/declaration.json"), "fixture-native")),
            ("prepare-completed-test-revision", ["--classification-id", "c" * 64, "--dispatch-id", "d" * 64,
             "--composition-reference", "e" * 64, "--declaration", "/private/fixture/declaration.json"],
             "prepare_completed_test_revision", (Path("/private/fixture/run"), "SLICE-002", "c" * 64,
             "d" * 64, "e" * 64, Path("/private/fixture/declaration.json"), "fixture-native")),
            ("observe-completed-test-revision", [], "observe_completed_test_revision",
             (Path("/private/fixture/run"), "SLICE-002")),
            ("seal-completed-test-revision", ["--revision-id", "d" * 64, "--review", "/private/fixture/review.json",
             "--message", "test: repair fixture"], "seal_completed_test_revision",
             (Path("/private/fixture/run"), "SLICE-002", "d" * 64, Path("/private/fixture/review.json"),
              "test: repair fixture", "fixture-native")),
        ]
        for command, arguments, name, expected in cases:
            with self.subTest(command=command), mock.patch.object(cli, "runtime_session_identity", return_value="fixture-native"), \
                    mock.patch("workflow_objectives.authorize_coordinator", return_value=({}, {})), \
                    mock.patch.object(owner, name, return_value={"observed": True}) as called:
                args = cli.parser().parse_args([command, "--run-dir", "/private/fixture/run", "--execution", "SLICE-002", *arguments])
                self.assertEqual(cli._execute(args), {"observed": True})
                called.assert_called_once_with(*expected)


if __name__ == "__main__":
    unittest.main()
