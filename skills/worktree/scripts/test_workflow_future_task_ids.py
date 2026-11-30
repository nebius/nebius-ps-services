"""Stable identities across real sealed TEST revisions; native exits are fixtures."""

import copy
from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_impact as impact
import workflow_revision as revision
import workflow_task_acceptance as acceptance
from workflow_state import read, write
from test_workflow_design_revision import RevisionFixture, fixture_replan_future
import test_workflow_test_helpers as helper_fixtures
import test_workflow_test_revision as test_revision_fixtures
from test_workflow_task_acceptance import criterion


class FutureTaskIdentityTests(RevisionFixture):
    prepare_revision = test_revision_fixtures.TestRevisionTests.prepare_revision
    review = test_revision_fixtures.TestRevisionTests.review
    seal = test_revision_fixtures.TestRevisionTests.seal

    def configure_plan(self):
        super().configure_plan()
        self.original_core = self.fixture.plan.read_text()
        self.docs = ("### TASK-002" + self.original_core.split("### TASK-001", 1)[1]).replace(
            "- Depends on: none", "- Depends on: TASK-001").replace(
            "src/a.py", "docs/feature.md").replace("code:a; runtime:design-test", "docs:feature")
        self.fixture.plan.write_text(self.original_core + self.docs)
        self.core_policy = {"requires": [], "criteria": [criterion(
            "core-original", code="from pathlib import Path; assert Path('src/a.py').is_file()") ]}
        self.docs_policy = {"requires": ["core-original"], "criteria": [criterion(
            "docs-original", code="from pathlib import Path; assert Path('docs/feature.md').is_file()") ]}
        write(acceptance.policy_path(self.fixture.plan), {"schema": acceptance.SCHEMA,
            "tasks": {"TASK-001": self.core_policy, "TASK-002": self.docs_policy}})

    def classify(self, coordinator):
        self.event, self.classification, self.dispatch = helper_fixtures.test_dispatch(
            self.run_dir, "FEAT-001", self.assignment, self.result, self.session)

    def corrected_plan(self, *, reviewed_helpers=False):
        if reviewed_helpers:
            self.sealed_helper_identities, review_path = helper_fixtures.TestHelperRevisionTests.helper_review(self)
            with mock.patch.object(impact, "_identity_files", return_value=self.sealed_helper_identities):
                prepared = revision.prepare_test_revision(self.run_dir, "FEAT-001",
                    self.classification["classification_id"], self.dispatch["dispatch_id"],
                    [self.termination], ["tests/contract.txt"], self.session, helper_review=review_path)
                self.review(prepared)
                sealed = self.seal()
        else:
            prepared = self.prepare_revision()
            self.review(prepared)
            sealed = self.seal()
        path = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
        core = "### TASK-003" + self.original_core.split("### TASK-001", 1)[1]
        docs = self.docs.replace("TASK-002", "TASK-004").replace("TASK-001", "TASK-003")
        path.write_text(self.original_core.replace("Plan v1", "Plan v2") + core + docs)
        path.with_suffix(".md.lock").write_text("locked\n")
        policy = {"schema": acceptance.SCHEMA, "tasks": {
            "TASK-001": copy.deepcopy(self.core_policy), "TASK-003": copy.deepcopy(self.core_policy),
            "TASK-004": copy.deepcopy(self.docs_policy)}}
        policy["tasks"]["TASK-003"]["criteria"][0]["id"] = "core-replacement"
        policy["tasks"]["TASK-004"]["criteria"][0]["id"] = "docs-replacement"
        policy["tasks"]["TASK-004"]["requires"] = ["core-replacement"]
        write(acceptance.policy_path(path), policy)
        return path, sealed, policy

    def test_sealed_revision_replaces_unallocated_consumer_without_reusing_identity(self):
        path, sealed, policy = self.corrected_plan(reviewed_helpers=True)
        original_paths = [self.fixture.plan, acceptance.policy_path(self.fixture.plan),
            self.run_dir / "bases/FEAT-001" / (self.old_basis + ".json"),
            self.result, self.termination,
            engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
            engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
            engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001")]
        originals = {p: p.read_bytes() for p in original_paths}
        self.assertEqual(read(engine.wave_path(self.run_dir, "FEAT-001", "WAVE-002"))["status"], "planned")
        identities = dict(self.sealed_helper_identities)
        identities[str(Path(engine.__file__))] = "f" * 64
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        # A reviewed source upgrade after seal is consumed by the ordinary
        # distinct-plan basis owner, not a fabricated failure or settlement.
        with mock.patch.object(impact, "_identity_files", return_value=identities):
            coordinator = fixture_replan_future(self.run_dir, "FEAT-001", path, 1)
            self.assertEqual(coordinator["task_waves"], {
                "TASK-001": "WAVE-001", "TASK-003": "WAVE-002", "TASK-004": "WAVE-003"})
            fresh, = engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")
            self.assertEqual(fresh["task_id"], "TASK-003")
            self.assertEqual(fresh["base_head"], sealed["head"])
            self.assertNotEqual(fresh["basis_sha256"], self.old_basis)
            self.assertEqual(acceptance.assignment_policy(fresh), policy["tasks"]["TASK-003"])
            new_basis = read(self.run_dir / "bases/FEAT-001" / (fresh["basis_sha256"] + ".json"))
            self.assertEqual(new_basis["identities"], identities)
            self.assertEqual(new_basis["task_acceptance_policy"]["tasks"]["TASK-004"]["requires"], ["core-replacement"])
            self.assertEqual(policy["tasks"]["TASK-003"]["criteria"][0]["check"],
                             self.core_policy["criteria"][0]["check"])
            with self.assertRaises(engine.ExecutionError):
                engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-003")
        self.assertEqual({p: p.read_bytes() for p in originals}, originals)

    def test_gap_does_not_authorize_history_policy_or_resource_changes(self):
        path, _, policy = self.corrected_plan()
        original_text = path.read_text()
        coordinator_path = engine.coordinator_path(self.run_dir, "FEAT-001")
        before = coordinator_path.read_bytes()
        for text, message in ((original_text.replace("- Goal: implement the first independent behavior",
                                                     "- Goal: reinterpret started work", 1), "task definition"),
                              (original_text.split("### TASK-001", 1)[0]
                               + original_text[original_text.index("### TASK-003"):], "active history")):
            path.write_text(text)
            write(acceptance.policy_path(path), {"schema": acceptance.SCHEMA, "tasks": {
                task.task_id: policy["tasks"][task.task_id] for task in engine.parse_locked_plan(text)}})
            with self.assertRaisesRegex(engine.ExecutionError, message):
                fixture_replan_future(self.run_dir, "FEAT-001", path, 1)
            self.assertEqual(coordinator_path.read_bytes(), before)
        path.write_text(original_text)
        changed = copy.deepcopy(policy)
        changed["tasks"]["TASK-001"]["criteria"][0]["reason"] = "reinterpret historical policy"
        write(acceptance.policy_path(path), changed)
        with self.assertRaisesRegex(engine.ExecutionError, "reinterpret"):
            fixture_replan_future(self.run_dir, "FEAT-001", path, 1)
        write(acceptance.policy_path(path), policy)
        residue = self.run_dir / "execution/FEAT-001/assignments/WAVE-002/retained.json"
        write(residue, {"synthetic_resource": "must remain protected"})
        with self.assertRaisesRegex(engine.ExecutionError, "future wave already owns resources"):
            fixture_replan_future(self.run_dir, "FEAT-001", path, 1)
        self.assertEqual(coordinator_path.read_bytes(), before)
        self.assertTrue(residue.exists())


if __name__ == "__main__":
    unittest.main()
