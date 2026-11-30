"""Real-Git post-seal observations; native and helper deltas are explicit fixtures."""

import copy
from workflow_phase import root as phase_root

from pathlib import Path
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_quiescent_source as quiescent
import workflow_source_revision as source
from test_workflow_source_amendment import AmendmentFixture
from test_workflow_source_revision import SourceFixture
from workflow_publication import _basis
from workflow_state import WorkflowError, digest, read, write

ERRORS = (WorkflowError, engine.ExecutionError, OSError)


class QuiescentFixture(SourceFixture):
    def setUp(self):
        super().setUp()
        self.prepared = self.prepare()
        self.author(self.prepared)
        self.sealed = self.seal()
        self.directory = engine.execution_dir(self.run, "SLICE-001") / "source-revisions" / self.prepared["revision_id"]

    def observe(self, **kwargs):
        return source.quiescent_source_context(self.run, "SLICE-001", self.session, **kwargs)

    def records(self):
        paths = [self.run / "objective.json", phase_root(self.run, "SLICE-001") / "current-state.json",
                 self.repair._control_path(self.run, "SLICE-001"), self.directory / "prepare.json",
                 self.directory / "sealed.json", self.directory / "carry.json",
                 engine.execution_dir(self.run, "SLICE-001") / "coordinator.json",
                 self.run / "objective-impact/execution/SLICE-001.json"]
        return {str(path): path.read_bytes() for path in paths}

    def review(self, before, after):
        path = self.run / "context/quiescent-helper-review.json"
        delta = {key: {"before": before.get(key), "after": after.get(key)}
                 for key in set(before) | set(after) if before.get(key) != after.get(key)}
        write(path, {"schema": quiescent.REVIEW, "execution_id": "SLICE-001",
                     "revision_id": self.prepared["revision_id"], "prepare_sha256": self.prepared["sha256"],
                     "sealed_sha256": self.sealed["sha256"], "files": delta,
                     "code_review": "passed", "security_review": "passed",
                     "checks": [{"command": "Explicit synthetic helper fixture", "outcome": "passed"}]})
        return path


class QuiescentSourceTests(QuiescentFixture):
    def test_observation_and_history_preserve_all_state_and_historical_basis(self):
        before = self.records()
        proof = self.observe()
        self.assertEqual(proof["fingerprints"]["basis"], "sha256:" + self.basis)
        self.assertEqual(proof["plan_path"], str(self.fixture.plan.relative_to(self.run)))
        self.assertEqual(proof["authority"], self.prepared["authority"])
        self.assertEqual(self.observe(admitted=proof), proof)
        self.assertEqual(source.verify_quiescent_source_context(self.run, "SLICE-001", proof), proof)
        self.assertEqual(self.records(), before)
        self.assertEqual(_basis(self.run, "SLICE-001"), self.basis)

    def test_reviewed_helper_observation_is_not_adoption_and_history_ignores_present_helpers(self):
        proof = self.observe()
        before = self.records()
        key = str(Path(quiescent.__file__).resolve())
        target = {**proof["identities"], key: "f" * 64}
        review = self.review(proof["identities"], target)
        with mock.patch.object(impact, "_identity_files", return_value=target):
            with self.assertRaises(ERRORS):
                self.observe()
            changed = self.observe(helper_review=review)
            self.assertEqual(changed["identities"], target)
            self.assertEqual(self.observe(helper_review=review, admitted=changed), changed)
        self.assertEqual(source.verify_quiescent_source_context(self.run, "SLICE-001", changed), changed)
        self.assertEqual(self.records(), before)
        with self.assertRaises(ERRORS):
            self.observe(helper_review=review, admitted=changed)
        foreign = {**proof["identities"], str(self.integration / "AGENTS.md"): "f" * 64}
        with mock.patch.object(impact, "_identity_files", return_value=foreign), self.assertRaises(ERRORS):
            self.observe(helper_review=self.review(proof["identities"], foreign))

    def test_retained_candidate_drift_denies_current_without_rewriting_historical_proof(self):
        proof = self.observe()
        path = Path(self.assignment["worktree"]) / "pair.py"
        before = path.read_bytes()
        path.write_bytes(before + b"\n# retained candidate changed\n")
        try:
            with self.assertRaises(ERRORS):
                self.observe(admitted=proof)
            self.assertEqual(source.verify_quiescent_source_context(self.run, "SLICE-001", proof), proof)
        finally:
            path.write_bytes(before)

    def test_foreign_owner_dirty_integration_and_active_or_future_work_are_denied(self):
        with self.assertRaises(ERRORS):
            source.quiescent_source_context(self.run, "SLICE-001", "foreign")
        path = self.integration / "docs/design.md"
        before = path.read_bytes()
        path.write_bytes(before + b"\n")
        with self.assertRaises(ERRORS):
            self.observe()
        path.write_bytes(before)
        path = engine.execution_dir(self.run, "SLICE-001") / "coordinator.json"
        original = read(path)
        for changes in ({"active_wave": "WAVE-001"}, {"status": "source_revision_pending"},
                        {"wave_ids": [*original["wave_ids"], "WAVE-002"]}):
            write(path, {**original, **changes})
            with self.assertRaises(ERRORS):
                self.observe()
        write(path, original)
        operation = engine.execution_dir(self.run, "SLICE-001") / "validation/operations/quiescent-test.json"
        write(operation, {"status": "running", "target": {"wave_id": "WAVE-001"}})
        with self.assertRaises(ERRORS):
            self.observe()
        operation.unlink()
        lease = self.run.parents[2] / "workflow-resources/quiescent-test.json"
        write(lease, {"schema": "workflow/runtime-lease-v1", "run_dir": str(self.run), "status": "active"})
        with self.assertRaises(ERRORS):
            self.observe()
        lease.unlink()

    def test_missing_or_tampered_immutable_evidence_and_proof_bounds_deny(self):
        proof = self.observe()
        for path in [self.directory / name for name in ("prepare.json", "sealed.json", "commit.json", "carry.json")]:
            before = path.read_bytes()
            path.unlink()
            with self.assertRaises(ERRORS):
                source.verify_quiescent_source_context(self.run, "SLICE-001", proof)
            path.write_bytes(before)
            path.chmod(0o600)
        for key, value in (("history", []), ("plan_path", "../foreign"), ("objective_sha256", "0" * 64),
                           ("oversized", "x" * (4 * 1024 * 1024))):
            bad = {**proof, key: value}
            if key == "history":
                bad["retained_sha256"] = digest(value)
            with self.assertRaises(ERRORS):
                source.verify_quiescent_source_context(self.run, "SLICE-001", bad)
        bad = copy.deepcopy(proof)
        bad["history"][0]["tasks"] = []
        bad["retained_sha256"] = digest(bad["history"])
        with self.assertRaises(ERRORS):
            source.verify_quiescent_source_context(self.run, "SLICE-001", bad)
        bad = copy.deepcopy(proof)
        bad["history"][0]["tasks"][0].pop("candidate_sha256")
        bad["retained_sha256"] = digest(bad["history"])
        with self.assertRaises(ERRORS):
            source.verify_quiescent_source_context(self.run, "SLICE-001", bad)

    def test_fresh_normal_replan_invalidates_live_context_but_preserves_history(self):
        from test_workflow_source_revision import SourceRevisionTests
        proof = self.observe()
        assignment = SourceRevisionTests.replacement(self)
        self.assertNotEqual(assignment["basis_sha256"], self.basis)
        with self.assertRaises(ERRORS):
            self.observe(admitted=proof)
        self.assertEqual(source.verify_quiescent_source_context(self.run, "SLICE-001", proof), proof)


class AmendedQuiescentSourceTests(AmendmentFixture):
    def test_amended_seal_history_stays_read_only_and_requires_original_amendment(self):
        context = self.observe()
        # External classifier authority/validation are explicit seams only here;
        # the classifier suite exercises actual counted admission independently.
        with self.authority(context), self.validation():
            receipt = self.amend()
            self.apply_amendment(receipt)
            self.seal()
            proof = source.quiescent_source_context(self.run, "SLICE-001", self.session)
            self.assertEqual(source.verify_quiescent_source_context(self.run, "SLICE-001", proof), proof)
            path = self.directory / "amendment.json"
            before = path.read_bytes()
            path.unlink()
            with self.assertRaises(ERRORS):
                source.verify_quiescent_source_context(self.run, "SLICE-001", proof)
            path.write_bytes(before)
            path.chmod(0o600)
