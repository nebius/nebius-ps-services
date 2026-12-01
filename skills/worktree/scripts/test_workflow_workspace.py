"""Both workflow owners start from committed input without copying human dirt."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_workflow_automatic as fixtures
import workflow_objectives as objectives
from workflow_workspace import load, guard_paths


class WorkspaceTests(unittest.TestCase):
    git = staticmethod(fixtures.AutomaticTests.git)

    def check_start(self, owner, linked):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            repo, home = root / "repo", root / "home"
            repo.mkdir()
            self.git(repo, "init", "-b", "main")
            self.git(repo, "config", "user.name", "Fixture")
            self.git(repo, "config", "user.email", "fixture@example.invalid")
            (repo / "README.md").write_text("committed\n")
            self.git(repo, "add", "-A")
            self.git(repo, "commit", "-m", "input")
            self.git(repo, "remote", "add", "origin", str(root / "origin.git"))
            self.git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
            human = repo
            if linked:
                human = root / "linked"
                self.git(repo, "worktree", "add", "-b", "human/feature", str(human))
            (human / "README.md").write_text("private human draft\n")
            (human / "untracked.txt").write_text("private draft\n")
            before = (self.git(human, "rev-parse", "HEAD"), self.git(human, "write-tree"), self.git(human, "status", "--porcelain"))
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(home), "CODEX_THREAD_ID": "startup-fixture"}), redirect_stdout(io.StringIO()):
                accepted = objectives.accept(human, home, owner, "startup-fixture", {
                    "outcome": "Update readme", "scope": ["README.md"], "constraints": [],
                    "acceptance_criteria": ["README updated"], "clarifications": [],
                    "provenance": {"kind": "direct_request", "source_sha256": "a" * 64}})
                run, outer = Path(accepted["run_dir"]), Path(accepted["project_root"])
                self.assertNotEqual(outer, human)
                self.assertEqual((outer / "README.md").read_text(), "committed\n")
                self.assertFalse((outer / "untracked.txt").exists())
                self.assertEqual(load(run)["human_checkout"], str(human))
                guard_paths(run, outer)
                self.assertEqual(before, (self.git(human, "rev-parse", "HEAD"), self.git(human, "write-tree"), self.git(human, "status", "--porcelain")))

    def test_default_starts_are_isolated_for_both_owners(self):
        for owner in ("implement", "agentic-sdlc"):
            with self.subTest(owner=owner):
                self.check_start(owner, False)

    def test_existing_linked_checkouts_are_isolated_for_both_owners(self):
        for owner in ("implement", "agentic-sdlc"):
            with self.subTest(owner=owner):
                self.check_start(owner, True)


if __name__ == "__main__":
    unittest.main()
