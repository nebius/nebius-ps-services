"""One-off real migration retirement, followed by engine-free publication."""

import hashlib
import os
import unittest
from unittest import mock

import test_workflow_publication_migration as migrated
import workflow_publication as publication
from workflow_state import WorkflowError, read, write
from project_specs_lib import ownership
from project_specs_lib.contracts import ProjectSpecError, canonical_document
from test_project_specs_transaction import REQUIREMENTS, DESIGN
from test_publication_independence import isolated_publish


class RetirementTests(unittest.TestCase):
    def setUp(self):
        self.fixture = migrated.MigratedPublicationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.project, self.run = self.fixture.project, self.fixture.run
        self.binding = self.fixture.registry
        self.migration = self.fixture.receipt_path
        self.originals = {p: p.read_bytes() for p in (
            self.binding, self.migration, self.migration.parent / "cutover.json",
            self.run / "run.json", self.run / "continuation/current.json",
        )}
        self.arguments = {
            "expected_binding_sha256": hashlib.sha256(self.originals[self.binding]).hexdigest(),
            "expected_migration_receipt_sha256": hashlib.sha256(self.originals[self.migration]).hexdigest(),
        }

    def retire(self, **changes):
        return publication.retire_migrated_binding(self.project, **{**self.arguments, **changes})

    def test_retire_preserves_originals_and_publishes_without_engine(self):
        self.fixture.replacement()
        result = self.retire()
        self.assertEqual(result["status"], "retired")
        self.assertEqual({p: p.read_bytes() for p in self.originals}, self.originals)
        self.assertEqual(self.retire(), result)
        with self.assertRaisesRegex(WorkflowError, "ordinary paired publication owner"):
            with publication.publication_guard(self.project, objective_sha256=None, basis_sha256=None):
                self.fail("retired engine publication revived")
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "future-ordinary-lead"}):
            code, output = isolated_publish(
                self.fixture.fixture.root, self.project,
                canonical_document("requirements", REQUIREMENTS), canonical_document("design", DESIGN),
                expected_git_head=self.fixture.fixture.commit,
                expected_requirements_sha256="absent", expected_design_sha256="absent",
                operation_id="retired-independent",
            )
        self.assertEqual(code, 0, output)
        self.assertEqual(output["engine_modules"], [])
        self.assertNotIn("workflow_identity", output["receipt"])

    def test_stale_binding_migration_and_active_run_cannot_retire(self):
        for field in self.arguments:
            with self.subTest(field=field), self.assertRaises(WorkflowError):
                self.retire(**{field: "0" * 64})
        run = read(self.run / "run.json")
        run.pop("migration")
        write(self.run / "run.json", {**run, "status": "running", "fence": None})
        with self.assertRaises(WorkflowError):
            self.retire()
        self.assertFalse(ownership.paths(self.project)[1].exists())

    def test_worker_exclusion_and_retirement_cas_survive_without_history(self):
        worker = "original-worker"
        write(self.run / "execution/SLICE-001/tasks/WAVE-001/TASK-001.json", {
            "worker_session_hash": hashlib.sha256(worker.encode()).hexdigest(),
            "worker_session_hash_history": [],
        })
        self.retire()
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": worker}), self.assertRaises(ProjectSpecError):
            ownership.snapshot(self.project)
        expected = ownership.snapshot(self.project)
        disposition = ownership.paths(self.project)[1]
        write(disposition, {**read(disposition), "migration_receipt_sha256": "a" * 64})
        with self.assertRaises(ProjectSpecError):
            ownership.check(self.project, expected)
        write(self.binding, {**read(self.binding), "execution_id": "SLICE-999"})
        with self.assertRaises(ProjectSpecError):
            ownership.snapshot(self.project)

    def test_active_replacement_refuses_retirement(self):
        self.fixture.replacement(state="active")
        with self.assertRaises(WorkflowError):
            self.retire()
        self.assertFalse(ownership.paths(self.project)[1].exists())

    def test_foreign_project_cannot_reuse_retirement(self):
        self.retire()
        foreign = self.project / "foreign"
        foreign.mkdir()
        binding, disposition = ownership.paths(foreign)
        write(binding, read(self.binding))
        write(disposition, read(ownership.paths(self.project)[1]))
        with self.assertRaises(ProjectSpecError):
            ownership.snapshot(foreign)

    def test_proof_changes_before_disposition_publication_are_rejected(self):
        original = publication._migration_snapshot
        calls = 0
        def changing(*args):
            nonlocal calls
            proof = original(*args)
            calls += 1
            if calls == 1:
                write(self.migration, {**read(self.migration), "changed": True})
            return proof
        with mock.patch.object(publication, "_migration_snapshot", side_effect=changing), self.assertRaises(WorkflowError):
            self.retire()
        self.assertFalse(ownership.paths(self.project)[1].exists())


if __name__ == "__main__":
    unittest.main()
