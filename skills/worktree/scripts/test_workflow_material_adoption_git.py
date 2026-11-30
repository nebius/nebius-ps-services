"""Real Git preservation fixtures; no native/RUN authority is exercised."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import workflow_material_adoption_git as adoption
from workflow_state import WorkflowError


class MaterialAdoptionGitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.repo = self.root / "aggregate"
        self.checkout = self.root / "candidate"
        self.repo.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid",
                        GIT_OPTIONAL_LOCKS="0")
        self.git(self.repo, ["init", "-b", "main"])
        (self.repo / "tests").mkdir()
        (self.repo / "docs").mkdir()
        (self.repo / "tests/authored-00.txt").write_text("original\n")
        (self.repo / "docs/design.md").write_text("before\n")
        self.git(self.repo, ["add", "-A"])
        self.git(self.repo, ["commit", "-m", "fixture base"])
        self.git(self.repo, ["worktree", "add", "-b", "candidate", str(self.checkout), "HEAD"])
        (self.repo / "docs/design.md").write_text("after\n")
        self.git(self.repo, ["add", "-A"])
        self.git(self.repo, ["commit", "-m", "canonical fixture update"])
        self.incoming = self.git(self.repo, ["rev-parse", "HEAD"]).decode().strip()
        self.paths = [f"tests/authored-{i:02d}.txt" for i in range(59)]
        for number, name in enumerate(self.paths):
            (self.checkout / name).write_bytes(f"retained authoring {number}\n".encode())
        self.claims = [{"kind": "prefix", "path": "tests"}]
        self.command = lambda args: self.git(self.checkout, args)

    def git(self, cwd, arguments):
        completed = subprocess.run(
            ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=cwd, env=self.env, capture_output=True, check=True, timeout=20)
        return completed.stdout

    def snapshot(self):
        return adoption.snapshot(self.checkout, self.paths, self.claims, self.command)

    def prepare(self):
        return adoption.prepare_merge(self.checkout, self.incoming, self.paths, self.claims, self.command)

    def test_real_merge_preserves_59_raw_files_and_index_classifications(self):
        prepared = self.prepare()
        before = prepared["before"]
        result = adoption.apply_merge(self.checkout, prepared, self.paths, self.claims, self.command)
        self.assertEqual(result["files"], before["files"])
        self.assertEqual(len(result["files"]), 59)
        self.assertEqual(result["files"][self.paths[0]]["classification"], "unstaged")
        self.assertTrue(all(result["files"][name]["classification"] == "untracked" for name in self.paths[1:]))
        self.assertEqual((self.checkout / "docs/design.md").read_text(), "after\n")
        self.assertNotEqual(result["before_index_sha256"], result["after_index_sha256"])
        self.assertEqual(self.command(["diff", "--cached", "--name-only"]), b"")
        self.assertEqual(set(result["files"]), set(self.paths))

    def test_staged_authoring_rejected_without_head_or_file_effect(self):
        self.command(["add", self.paths[0]])
        head = self.command(["rev-parse", "HEAD"])
        authored = (self.checkout / self.paths[0]).read_bytes()
        with self.assertRaisesRegex(WorkflowError, "staged authoring"):
            self.prepare()
        self.assertEqual(head, self.command(["rev-parse", "HEAD"]))
        self.assertEqual(authored, (self.checkout / self.paths[0]).read_bytes())
        self.assertNotEqual(self.command(["diff", "--cached", "--name-only"]), b"")

    def test_staged_plus_unstaged_is_not_normalized(self):
        self.command(["add", self.paths[0]])
        (self.checkout / self.paths[0]).write_text("additional unstaged authoring\n")
        index = self.command(["ls-files", "--stage", "-z"])
        with self.assertRaises(WorkflowError):
            self.prepare()
        self.assertEqual(index, self.command(["ls-files", "--stage", "-z"]))

    def test_hidden_assume_unchanged_flag_is_not_hidden_by_empty_cached_diff(self):
        self.command(["update-index", "--assume-unchanged", "docs/design.md"])
        self.assertEqual(self.command(["diff", "--cached", "--name-only"]), b"")
        with self.assertRaisesRegex(WorkflowError, "flags"):
            self.prepare()

    def test_skip_worktree_and_intent_to_add_rejected(self):
        self.command(["update-index", "--skip-worktree", "docs/design.md"])
        with self.assertRaises(WorkflowError):
            self.snapshot()
        self.command(["update-index", "--no-skip-worktree", "docs/design.md"])
        self.command(["add", "--intent-to-add", self.paths[1]])
        with self.assertRaises(WorkflowError):
            self.snapshot()

    def test_extra_or_missing_path_and_ignored_authoring_rejected(self):
        extra = self.checkout / "tests/extra.txt"
        extra.write_text("not reviewed\n")
        with self.assertRaisesRegex(WorkflowError, "membership"):
            self.prepare()
        extra.unlink()
        missing = self.checkout / self.paths[-1]
        original = missing.read_bytes()
        missing.unlink()
        with self.assertRaises(WorkflowError):
            self.prepare()
        missing.write_bytes(original)
        exclude = self.repo / ".git/info/exclude"
        with exclude.open("a") as stream:
            stream.write("\n" + self.paths[-1] + "\n")
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_hardlink_and_symlink_authoring_rejected(self):
        target = self.checkout / self.paths[-1]
        data = target.read_bytes()
        outside = self.root / "outside"
        outside.write_bytes(data)
        target.unlink()
        os.link(outside, target)
        with self.assertRaises(WorkflowError):
            self.prepare()
        target.unlink()
        target.symlink_to(outside)
        with self.assertRaises(WorkflowError):
            self.prepare()

    def test_incoming_overlap_rejects_before_merge(self):
        (self.repo / self.paths[0]).write_text("incoming overlaps author\n")
        self.git(self.repo, ["add", "-A"])
        self.git(self.repo, ["commit", "-m", "overlap fixture"])
        self.incoming = self.git(self.repo, ["rev-parse", "HEAD"]).decode().strip()
        before = self.command(["rev-parse", "HEAD"])
        with self.assertRaisesRegex(WorkflowError, "overlaps"):
            self.prepare()
        self.assertEqual(before, self.command(["rev-parse", "HEAD"]))

    def test_authored_drift_after_prepare_fails_before_merge(self):
        prepared = self.prepare()
        (self.checkout / self.paths[1]).write_text("changed after review\n")
        head = self.command(["rev-parse", "HEAD"])
        with self.assertRaisesRegex(WorkflowError, "CAS"):
            adoption.apply_merge(self.checkout, prepared, self.paths, self.claims, self.command)
        self.assertEqual(head, self.command(["rev-parse", "HEAD"]))

    def test_checksum_and_unsupported_extension_rejected(self):
        index = Path(self.command(["rev-parse", "--path-format=absolute", "--git-path", "index"]).decode().strip())
        raw = index.read_bytes()
        with self.assertRaises(WorkflowError):
            adoption.parse_index(raw[:-1] + bytes([raw[-1] ^ 1]))
        extra = raw[:-20] + b"UNTR\0\0\0\0"
        with self.assertRaisesRegex(WorkflowError, "unsupported index extension"):
            adoption.parse_index(extra + hashlib.sha1(extra).digest())


if __name__ == "__main__":
    unittest.main()
