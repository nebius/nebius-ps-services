"""Caller-only ancestry through actual TEST owners; native observations synthetic."""
import copy
from pathlib import Path
import unittest
from unittest import mock

from test_workflow_test_obligations import _TestFixture
import workflow_execution as engine
import workflow_test_obligations as obligations
from workflow_state import read, write


class _CallerOnlyFixture(_TestFixture):
    def classify(self, kind, component):
        if kind != 'ENVIRONMENT_DEFECT':
            value = super().classify('TEST_DEFECT', component)
            write(self.run / 'evidence/caller-original-operation.json', {
                'status': 'passed', 'operation': 'capture-worker-failure',
                'event_id': value[0]['event_id'], 'worker_substitution': False})
            return value
        from test_repair_control import failure_payload
        payload = failure_payload(
            proposed='VALIDATION_DEFECT', lifecycle='active_task', component='coordinator-caller',
            operation='capture-worker-failure', error_class='missing required operation',
            source_boundary='private event payload', independent='evidence/independent-cause.json')
        payload.update(execution_id='SLICE-001', phase='sdlc-implement-plan',
                       integration_commit=engine.head(self.integration),
                       fingerprints=self.repair._current_fingerprints(self.run, 'SLICE-001'),
                       evidence_digests={'caller_failure': 'sha256:' + '6' * 64})
        event = self.repair.record_failure_event(self.run, payload)['event']
        classification = self.repair.classify_failure(self.run, 'SLICE-001', event['event_id'])['classification']
        dispatch = self.repair.begin_remediation(
            self.run, 'SLICE-001', classification['classification_id'], 'localized',
            'Correct only the rejected coordinator input.', 'evidence/caller-original-operation.json')['attempt']
        self.assertEqual(classification['invalidates'], [])
        return event, classification, dispatch

    def replacement(self, *, docs=False):
        if not docs:
            return super().replacement()
        from test_workflow_fixture import replan_future
        from workflow_task_acceptance import policy_path
        original = self.fixture.plan.read_text()
        section = original.split("### TASK-001", 1)[1]
        document = section.replace("- Depends on: none", "- Depends on: TASK-002")
        document = document.replace("pair.py", "docs/result.md").replace("implement", "document")
        plan = self.fixture.plan.with_name("SLICE-001.plan.v2.md")
        plan.write_text(original.replace("Plan v1", "Plan v2")
                        + "\n### TASK-002" + section + "\n### TASK-003" + document)
        plan.with_suffix(".md.lock").write_text("locked\n")
        policy = read(policy_path(self.fixture.plan))
        for task, criterion in (("TASK-002", "replacement-check"), ("TASK-003", "docs-check")):
            row = copy.deepcopy(policy["tasks"]["TASK-001"])
            row["criteria"][0]["id"] = criterion
            row["requires"] = ["replacement-check"] if task == "TASK-003" else []
            policy["tasks"][task] = row
        write(policy_path(plan), policy)
        replan_future(self.run, "SLICE-001", plan, None, session=self.session)
        return engine.prepare_wave(self.run, "SLICE-001", "WAVE-002")[0]

    def complete_wave(self, wave):
        from test_workflow_fixture import complete_wave
        engine.integrate_wave(self.run, "SLICE-001", wave)
        complete_wave(self.run, "SLICE-001", wave, "Original fixture check", session=self.session)

    def finish_docs(self):
        from workflow_task_acceptance import produce
        from workflow_worker_results import receipt_path
        assignment = engine.prepare_wave(self.run, "SLICE-001", "WAVE-003")[0]
        native = self.start(assignment)
        path = Path(assignment["worktree"]) / "docs/result.md"
        path.write_text("# Result\n\nThe implemented value is one.\n")
        self.assertEqual(produce(engine.assignment_path(self.run, "SLICE-001", "WAVE-003", "TASK-003"), native)["outcome"], "passed")
        received, termination = self.intake(assignment, "implemented")
        engine.finish_task(self.run, "SLICE-001", "WAVE-003", "TASK-003",
                           receipt_path(assignment, received["attempt"]), "docs: explain result",
                           termination=termination, session_identity=self.session)
        engine.admit_task(self.run, "SLICE-001", "WAVE-003", "TASK-003", termination)
        self.complete_wave("WAVE-003")
        return assignment

    def review(self, assignment):
        path = self.run / 'context/test-continuation-review.json'
        write(path, {'schema': obligations.REVIEW, 'revision_id': self.dispatch['dispatch_id'],
                     'assignment_digest': assignment['assignment_digest'], 'basis_upgrade_sha256': None,
                     'basis_followup_review': None, 'parents': {}})
        return path


class CallerOnlyTests(unittest.TestCase):
    def test_caller_only_restoration_keeps_nine_gates_and_separate_verification(self):
        f = _CallerOnlyFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.revise()
        assignment = f.replacement()
        f.finish(assignment)
        before = f.repair._load_control(f.run, 'SLICE-001')
        original = copy.deepcopy(f.blocked)
        self.assertEqual(len(before['invalidations']), 9)
        self.assertFalse(f.repair.pending_verification_obligations(f.run, 'SLICE-001')['contexts'])
        carry = obligations.publish_test_verification(
            f.run, 'SLICE-001', 'WAVE-002', 'TASK-002', f.review(assignment), f.session)
        self.assertEqual(carry['eligibility']['origins'], {})
        caller = f.env_dispatch['dispatch_id']
        with self.assertRaises(engine.ExecutionError):
            obligations.observe_replacement_verification(f.run, 'SLICE-001', caller, carry['path'])
        f.repair.complete_remediation(f.run, 'SLICE-001', f.dispatch['dispatch_id'],
                                      'succeeded', 'evidence/test-seal.json', 1)
        current = f.repair._load_control(f.run, 'SLICE-001')
        self.assertEqual(f.repair._pending_repair(f.run, 'SLICE-001', current)[1]['dispatch_id'], caller)
        f.repair.complete_remediation(f.run, 'SLICE-001', caller, 'succeeded',
                                      'evidence/caller-original-operation.json', 1)
        after = f.repair._load_control(f.run, 'SLICE-001')
        self.assertEqual(after['invalidations'], before['invalidations'])
        self.assertEqual(after['feature_dispatches'], before['feature_dispatches'])
        from workflow_worker_results import receipt_path
        self.assertEqual(read(receipt_path(f.assignment, f.blocked['attempt'])), original)


    def fixture(self, *, docs=False, admit=True):
        f = _CallerOnlyFixture()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.revise()
        assignment = f.replacement(docs=docs)
        termination = f.finish(assignment, admit=admit)
        return f, assignment, termination

    def test_caller_only_still_requires_normal_admission(self):
        from workflow_state import WorkflowError
        f, assignment, termination = self.fixture(admit=False)
        with self.assertRaises((OSError, WorkflowError, engine.ExecutionError)):
            obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", f.review(assignment), f.session)
        self.assertFalse((f.run / "execution/SLICE-001/test-obligations").exists())
        engine.admit_task(f.run, "SLICE-001", "WAVE-002", "TASK-002", termination)
        self.assertEqual(obligations.publish_test_verification(
            f.run, "SLICE-001", "WAVE-002", "TASK-002", f.review(assignment), f.session)["eligibility"]["origins"], {})

    def test_completed_docs_frontier_with_explicit_helper_settlement(self):
        import workflow_impact as impact
        from workflow_state import digest
        f, implementation, _ = self.fixture(docs=True)
        f.complete_wave("WAVE-002")
        docs = f.finish_docs()
        review_path = f.review(docs)
        old = read(f.run / "bases/SLICE-001" / (docs["basis_sha256"] + ".json"))
        changed = str(Path(obligations.__file__).resolve())
        identities = {**old["identities"], changed: "e" * 64}
        coordinator = engine._load_coordinator(f.run, "SLICE-001")
        protected = [engine.assignment_path(f.run, "SLICE-001", a["wave_id"], a["task_id"])
                     for a in (f.assignment, implementation, docs)]
        protected += [f.run / "bases/SLICE-001" / (docs["basis_sha256"] + ".json"),
                      f.run / "repairs/SLICE-001/repair-control.json"]
        before = {str(p): p.read_bytes() for p in protected}
        args = (f.run, "SLICE-001", "WAVE-003", "TASK-003", review_path, f.session)
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            with self.assertRaises(engine.ExecutionError):
                obligations.publish_test_verification(*args)
            target = impact.settle_execution(f.run, "SLICE-001", coordinator["plan_digest"], Path(coordinator["selected_project_root"]))
            helper_review = {"schema": obligations.COMPLETED_HELPER_REVIEW,
                             "execution_id": "SLICE-001", "assignment_digest": docs["assignment_digest"],
                             "from_basis_sha256": docs["basis_sha256"],
                             "to_basis_sha256": impact.canonical_digest(target),
                             "files": {changed: {"before": old["identities"][changed], "after": "e" * 64}}}
            good = {**read(review_path), "basis_followup_review": helper_review}
            for field in ("execution_id", "assignment_digest", "from_basis_sha256", "to_basis_sha256", "files"):
                bad = copy.deepcopy(good)
                bad["basis_followup_review"][field] = {} if field == "files" else "0" * 64
                write(review_path, bad)
                with self.subTest(field=field), self.assertRaises((OSError, engine.ExecutionError)):
                    obligations.publish_test_verification(*args)
            write(review_path, good)
            carry = obligations.publish_test_verification(*args)
            self.assertEqual(obligations.publish_test_verification(*args), carry)
        self.assertEqual({str(p): p.read_bytes() for p in protected}, before)
        self.assertFalse((f.run / "phase/upgrade.json").exists())
        proof = obligations.observe_test_invalidation_continuation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"])
        self.assertEqual(proof["carry_sha256"], carry["sha256"])
        f.repair.complete_remediation(f.run, "SLICE-001", f.dispatch["dispatch_id"], "succeeded", "evidence/test-seal.json", 1)
        f.repair.complete_remediation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"], "succeeded", "evidence/caller-original-operation.json", 1)
        self.assertEqual(len(f.repair._load_control(f.run, "SLICE-001")["invalidations"]), 9)
        self.assertEqual(obligations.observe_test_invalidation_continuation(
            f.run, "SLICE-001", f.env_dispatch["dispatch_id"], admitted=proof), proof)
        # A forged review and carry cannot change accepted completed-helper evidence.
        path = f.run / carry["path"]
        saved = read(path)
        bad = copy.deepcopy(saved)
        bad["completion"]["basis_upgrade"]["review_sha256"] = "0" * 64
        bad["sha256"] = digest({k: v for k, v in bad.items() if k != "sha256"})
        write(path, bad)
        with self.assertRaises(engine.ExecutionError):
            obligations.observe_test_invalidation_continuation(f.run, "SLICE-001", f.env_dispatch["dispatch_id"])
        write(path, saved)

    def test_no_parent_cannot_publish_an_unneeded_carry(self):
        class NoParent(_CallerOnlyFixture):
            def classify(self, kind, component):
                return (None, None, None) if kind == "ENVIRONMENT_DEFECT" else super().classify(kind, component)
        f = NoParent()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.revise()
        assignment = f.replacement()
        f.finish(assignment)
        with self.assertRaisesRegex(engine.ExecutionError, "pending repair parents"):
            obligations.publish_test_verification(f.run, "SLICE-001", "WAVE-002", "TASK-002", f.review(assignment), f.session)
        self.assertFalse((f.run / "execution/SLICE-001/test-obligations").exists())



class CompletedHelperReviewTests(unittest.TestCase):
    """Synthetic immutable bases exercise the unchanged helper-delta boundary."""

    def test_rejects_nonhelper_unsettled_and_forged_history(self):
        import tempfile
        import workflow_impact as impact
        from workflow_state import WorkflowError, digest
        with tempfile.TemporaryDirectory(prefix="test-caller-helper-") as temporary:
            run = Path(temporary).resolve()
            key = str(Path(obligations.__file__).resolve())
            old = {"execution_id": "SLICE-001", "plan_digest": "a" * 64,
                   "identities": {key: "b" * 64}}
            new = {**old, "identities": {key: "c" * 64}}
            old_sha, new_sha = map(impact.canonical_digest, (old, new))
            for sha, value in ((old_sha, old), (new_sha, new)):
                write(run / "bases/SLICE-001" / (sha + ".json"), value)
            assignment = {"assignment_digest": "d" * 64, "basis_sha256": old_sha}
            review = {"schema": obligations.COMPLETED_HELPER_REVIEW,
                      "execution_id": "SLICE-001", "assignment_digest": "d" * 64,
                      "from_basis_sha256": old_sha, "to_basis_sha256": new_sha,
                      "files": {key: {"before": "b" * 64, "after": "c" * 64}}}
            proof = {"schema": "workflow/test-completed-helper-proof-v1",
                     "review": review, "review_sha256": digest(review)}
            args = (run, "SLICE-001", assignment, review)
            self.assertEqual(obligations._completed_helper_basis(*args, historical=True, admitted=proof), proof)
            for admitted in (None, {}, {**proof, "review_sha256": "0" * 64}):
                with self.subTest(admitted=admitted), self.assertRaises(engine.ExecutionError):
                    obligations._completed_helper_basis(*args, historical=True, admitted=admitted)
            bad_bases = [dict(new, plan_digest="e" * 64), dict(new, identities={}),
                         dict(new, identities={**new["identities"], "/foreign/product/AGENTS.md": "f" * 64}), old]
            for target in bad_bases:
                sha = impact.canonical_digest(target)
                write(run / "bases/SLICE-001" / (sha + ".json"), target)
                delta = {name: {"before": old["identities"].get(name), "after": target["identities"].get(name)}
                         for name in old["identities"].keys() | target["identities"].keys()
                         if old["identities"].get(name) != target["identities"].get(name)}
                bad = {**review, "to_basis_sha256": sha, "files": delta}
                with self.subTest(target=target), self.assertRaises((engine.ExecutionError, WorkflowError)) as denied:
                    obligations._completed_helper_basis(run, "SLICE-001", assignment, bad,
                                                        historical=True, admitted={"schema": proof["schema"], "review": bad,
                                                                                    "review_sha256": digest(bad)})
                self.assertEqual(denied.exception.code, "SOURCE_REVISION_INVALID" if target == old else "SUPPORT_REVISION_INVALID")
            coordinator = {"status": "integrated", "active_wave": None, "plan_digest": "a" * 64,
                           "selected_project_root": str(run)}
            pointer = {"schema": "workflow/execution-basis-pointer-v2", "path": "bases/SLICE-001/" + new_sha + ".json",
                       "sha256": new_sha}
            write(impact._basis_path(run, "SLICE-001"), pointer)
            with mock.patch.object(engine, "_load_coordinator", return_value=coordinator), \
                    mock.patch.object(impact, "verify_execution", return_value=new):
                self.assertEqual(obligations._completed_helper_basis(*args, historical=False, admitted=None), proof)
                coordinator["active_wave"] = "WAVE-003"
                with self.assertRaises(engine.ExecutionError):
                    obligations._completed_helper_basis(*args, historical=False, admitted=None)
                coordinator["active_wave"] = None
                write(impact._basis_path(run, "SLICE-001"), {**pointer, "sha256": old_sha})
                with self.assertRaises(engine.ExecutionError):
                    obligations._completed_helper_basis(*args, historical=False, admitted=None)
            # Same-name basis overwrite cannot be hidden by a changed review.
            write(run / "bases/SLICE-001" / (new_sha + ".json"), {**new, "foreign": True})
            with self.assertRaises(engine.ExecutionError):
                obligations._completed_helper_basis(*args, historical=True, admitted=proof)


if __name__ == '__main__':
    unittest.main()
