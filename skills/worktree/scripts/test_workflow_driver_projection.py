"""Real Git conflicts remain aggregate failures while clean drivers can proceed."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import workflow_composition as composition
import workflow_completed_test_revision as owner
from workflow_state import WorkflowError
from test_workflow_completed_test_revision import git


class DriverProjectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="workflow-driver-projection-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Fixture")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        self.driver, self.incoming = "tests/driver.py", "tests/incoming.py"
        (self.repo / "tests").mkdir()
        source = "GENERATOR = False\n" + "# stable context\n" * 20 + "UNIX = False\n"
        (self.repo / self.driver).write_text(source)
        (self.repo / self.incoming).write_text("PIN = 'original'\n")
        (self.repo / "CHANGELOG.md").write_text("# Changes\nbase\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        base = git(self.repo, "rev-parse", "HEAD")
        (self.repo / self.driver).write_text(source.replace("UNIX = False", "UNIX = True"))
        (self.repo / "CHANGELOG.md").write_text("# Changes\nouter delivery\n")
        git(self.repo, "commit", "-qam", "outer")
        self.outer = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "--detach", base)
        (self.repo / self.driver).write_text(source.replace("GENERATOR = False", "GENERATOR = True"))
        (self.repo / "CHANGELOG.md").write_text("# Changes\ncandidate delivery\n")
        git(self.repo, "commit", "-qam", "candidate")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.run, self.execution, self.dispatch = self.root / "run", "SLICE-020", "a" * 64
        self.directory = owner._directory(self.run, self.execution, self.dispatch)
        self.binding = {"revision_id": self.dispatch, "classification_id": "b" * 64,
                        "outer_head": self.outer, "candidate_head": self.head, "basis_sha256": "c" * 64}
        self.paths = [self.driver, self.incoming]

    def project(self, binding=None):
        return owner._pin_projection(self.run, self.execution, self.directory, "projection-before",
                                     binding or self.binding, self.repo, self.paths)

    def test_clean_driver_union_preserves_unresolved_document_conflict(self):
        original = composition.derive_merge(self.repo, self.outer, self.head)
        self.assertEqual(original["merge_exit_code"], 1)
        self.assertIsNone(original["tree"])
        old = owner._save(self.directory / "projection-before.json", {
            "schema": owner.PIN_PREFIX + "projection-v1", **original})
        old_bytes = (self.directory / "projection-before.json").read_bytes()
        before = self.project()
        self.assertEqual(self.project(), before)
        self.assertEqual(before["result"]["merge_exit_code"], 1)
        self.assertEqual(before["result"]["unresolved_paths"], ["CHANGELOG.md"])
        self.assertEqual((self.directory / "projection-before.json").read_bytes(), old_bytes)
        self.assertEqual(old["merge_exit_code"], 1)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        union = owner._pin_blob(self.repo, before["tree"], self.driver)[1]
        self.assertIn(b"GENERATOR = True", union)
        self.assertIn(b"UNIX = True", union)
        (self.repo / self.driver).write_bytes(union)
        (self.repo / self.incoming).write_text("PIN = '" + hashlib.sha256(union).hexdigest() + "'\n")
        git(self.repo, "commit", "-qam", "exact driver union and pin")
        head = git(self.repo, "rev-parse", "HEAD")
        prepared = {"sha256": "d" * 64, "aggregate": {"head": self.outer}, "projection": before,
                    "test_files": dict.fromkeys(self.paths), "declaration": {"incoming_drivers": {self.incoming: {}},
                    "dependencies": {self.driver: {}}}, "expected_files": {
                        name: owner._pin_identity(owner._pin_blob(self.repo, head, name)[0]) for name in self.paths}}
        after = owner._pin_projection(self.run, self.execution, self.directory, "projection-after",
            {"revision_id": self.dispatch, "prepare_sha256": prepared["sha256"],
             "outer_head": self.outer, "candidate_head": head}, self.repo, self.paths)
        owner._verify_pin_projection(self.repo, prepared, after, head)
        self.assertEqual(composition.derive_merge(self.repo, self.outer, head)["merge_exit_code"], 1)
        self.assertEqual(after["result"]["unresolved_paths"], ["CHANGELOG.md"])
        changed = self.project({**self.binding, "basis_sha256": "e" * 64})
        self.assertNotEqual(before["intent"]["sha256"], changed["intent"]["sha256"])
        owner._pin_projection_records(self.directory, before, "projection-before")

    def test_conflict_in_selected_driver_remains_denied(self):
        git(self.repo, "checkout", "-q", "--detach", self.outer)
        path = self.repo / self.driver
        path.write_text(path.read_text().replace("GENERATOR = False", "GENERATOR = 2"))
        git(self.repo, "commit", "-qam", "incompatible driver change")
        outer = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "--detach", self.head)
        with self.assertRaisesRegex(WorkflowError, "selected pin paths have a merge conflict"):
            self.project({**self.binding, "outer_head": outer})
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_incomplete_conflict_observation_cannot_claim_clean_paths(self):
        import workflow_execution as engine
        result = subprocess.CompletedProcess([], 1, self.head + "\0\0", "")
        with mock.patch.object(engine, "_run", return_value=result), self.assertRaises(WorkflowError):
            composition.derive_driver_projection(self.repo, self.outer, self.head)


if __name__ == "__main__":
    unittest.main()
