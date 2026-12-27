"""Disposable Git repositories for explicit post-merge task cleanup."""

import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import delete_task_worktree as cleanup
import task_merge_proof as provider
from task_local_files import CACHE_TAG, blockers
from worktree_manager import WorktreeError


def git(cwd, *args):
    return subprocess.check_output(
        ["git", "-C", str(cwd), *args], text=True, stderr=subprocess.PIPE
    ).strip()


class CleanupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.primary = self.base / "repo"
        self.primary.mkdir()
        git(self.primary, "init", "-b", "main")
        git(self.primary, "config", "user.email", "fixture@example.com")
        git(self.primary, "config", "user.name", "Fixture")
        git(self.primary, "config", "commit.gpgsign", "false")
        (self.primary / "project").mkdir()
        (self.primary / "project/app.py").write_text("old\n")
        (self.primary / ".gitignore").write_text(
            ".venv/\n*.conf\n.env\nbuild/\n.pytest_cache/\n"
        )
        git(self.primary, "add", "-A")
        git(self.primary, "commit", "-m", "base")
        git(
            self.primary,
            "remote",
            "add",
            "origin",
            "https://github.com/example/fixture.git",
        )
        self.branch = "topic/one"
        self.root = cleanup.task_worktree_path(self.base / "repo-tasks", self.branch)
        git(self.primary, "worktree", "add", "-b", self.branch, str(self.root))
        self.cwd = self.root / "project"
        (self.cwd / "app.py").write_text("new\n")
        git(self.root, "commit", "-am", "task")
        self.head = git(self.root, "rev-parse", "HEAD")
        self.final = "1" * 40
        self.merge = "2" * 40
        self.default = "3" * 40
        repo = {"nameWithOwner": "example/fixture"}
        self.pr = {
            "number": 7,
            "state": "MERGED",
            "mergedAt": "2026-01-01",
            "headRefName": self.branch,
            "headRefOid": self.final,
            "baseRefName": "main",
            "baseRepository": repo,
            "headRepository": repo,
            "mergeCommit": {"oid": self.merge},
        }
        self.graph = {
            **repo,
            "defaultBranchRef": {"name": "main", "target": {"oid": self.default}},
            "ref": None,
            "pullRequests": {"totalCount": 1, "nodes": [self.pr]},
        }

        def gh(_cwd, *args):
            if args[0] == "graphql":
                return {"data": {"repository": self.graph}}
            for ancestor, tip in [(self.head, self.final), (self.merge, self.default)]:
                if args[0].endswith(f"/compare/{ancestor}...{tip}?per_page=1"):
                    return {
                        "status": "ahead",
                        "merge_base_commit": {"sha": ancestor},
                        "base_commit": {"sha": ancestor},
                    }
            raise WorktreeError("unexpected comparison")

        mock = patch.object(provider, "github", side_effect=gh)
        self.github = mock.start()
        self.addCleanup(mock.stop)

    def test_delete_and_replay_from_surviving_checkout(self):
        cache = self.cwd / ".pytest_cache"
        cache.mkdir()
        (cache / "CACHEDIR.TAG").write_bytes(CACHE_TAG)
        build = self.cwd / "build/lib"
        build.mkdir(parents=True)
        (build / "app.py").write_bytes((self.cwd / "app.py").read_bytes())
        dirty = self.primary / "human.txt"
        dirty.write_text("preserve")
        git(self.primary, "switch", "-c", "feature")
        default_checkout = self.base / "main checkout"
        git(self.primary, "worktree", "add", str(default_checkout), "main")
        seen = cleanup.inspect(self.cwd)
        result = cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertEqual(result["status"], "deleted")
        self.assertEqual(result["codex_cd"], f"/cd {self.primary}")
        self.assertEqual(result["default_checkouts"],
                         [{"path": str(default_checkout), "contains_merge": None}])
        self.assertEqual(result["surviving_directory"], str(self.primary / "project"))
        self.assertFalse(self.root.exists())
        self.assertIsNone(cleanup._branch_head(self.primary, self.branch))
        self.assertEqual(dirty.read_text(), "preserve")
        self.assertEqual(
            cleanup.apply(self.primary, self.cwd, seen["token"])["status"],
            "already deleted",
        )
        (self.primary / "project").rename(self.primary / "moved-project")
        replay = cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertEqual(replay["surviving_directory"], str(self.primary))
        self.assertEqual(replay["codex_cd"], f"/cd {self.primary}")
        git(self.primary, "branch", self.branch, self.head)
        with self.assertRaisesRegex(WorktreeError, "reused"):
            cleanup.apply(self.primary, self.cwd, seen["token"])

    def test_handoff_checks_local_default_branch_ancestry(self):
        proof = {"default": "main", "merge": self.head}
        self.assertEqual(cleanup.deletion_handoff(self.primary, proof)["default_checkouts"],
                         [{"path": str(self.primary), "contains_merge": False}])
        git(self.primary, "merge", "--ff-only", self.head)
        self.assertEqual(cleanup.deletion_handoff(self.primary, proof)["default_checkouts"],
                         [{"path": str(self.primary), "contains_merge": True}])

    def test_all_unknown_files_reported_and_nothing_removed(self):
        seen = cleanup.inspect(self.cwd)
        paths = [
            "project/.env",
            "project/build/lib/app.py",
            "project/.pytest_cache/device.conf",
            "project/notes",
            "project/.venv/not-installed.txt",
        ]
        for relative in paths:
            p = self.root / relative
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("retain")
        cache = self.cwd / ".pytest_cache/CACHEDIR.TAG"
        cache.write_bytes(CACHE_TAG)
        with self.assertRaises(cleanup.LocalFiles) as caught:
            cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertEqual(set(caught.exception.paths), set(paths))
        self.assertTrue(cache.exists())
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.head)
        self.assertFalse(cleanup.journal_path(self.primary, seen["token"]).exists())

    def test_nested_repository_and_hidden_index_edits(self):
        hidden = self.cwd / "build/nested"
        hidden.mkdir(parents=True)
        git(hidden, "init")
        git(self.root, "update-index", "--assume-unchanged", "project/app.py")
        (self.cwd / "app.py").write_text("precious")
        self.assertEqual(
            set(blockers(self.root)), {"project/build/nested/.git", "project/app.py"}
        )

    def test_venv_recognizes_installed_files_and_preserves_edits(self):
        venv = self.cwd / ".venv"
        pkg = venv / "lib/python3.13/site-packages"
        metadata = pkg / "sample-1.0.dist-info"
        metadata.mkdir(parents=True)
        (venv / "pyvenv.cfg").write_text(
            "home = /usr/bin\ninclude-system-site-packages = false\n"
        )
        (venv / "bin").mkdir()
        os.symlink(sys.executable, venv / "bin/python")
        os.symlink("lib", venv / "lib64")
        module = pkg / "sample.py"
        module.write_bytes(b"pass\n")
        digest = (
            base64.urlsafe_b64encode(hashlib.sha256(module.read_bytes()).digest())
            .rstrip(b"=")
            .decode()
        )
        (metadata / "RECORD").write_text(
            f"sample.py,sha256={digest},5\nsample-1.0.dist-info/RECORD,,\n"
        )
        self.assertEqual(blockers(self.root), [])
        module.write_bytes(b"edit\n")
        profile = venv / "client.conf"
        profile.touch()
        self.assertEqual(
            set(blockers(self.root)),
            {str(module.relative_to(self.root)), str(profile.relative_to(self.root))},
        )

    def test_owned_or_moved_target_remains_intact(self):
        with patch.object(
            cleanup, "publication_guard", side_effect=WorktreeError("owned")
        ):
            with self.assertRaisesRegex(WorktreeError, "owned"):
                cleanup.inspect(self.cwd)
        seen = cleanup.inspect(self.cwd)
        (self.cwd / "app.py").write_text("later\n")
        git(self.root, "commit", "-am", "later")
        with self.assertRaisesRegex(WorktreeError, "identity changed"):
            cleanup.apply(self.primary, self.cwd, seen["token"])
        renamed = self.base / "different"
        git(self.primary, "worktree", "move", str(self.root), str(renamed))
        with self.assertRaisesRegex(WorktreeError, "independent"):
            cleanup.capture(renamed)

    def test_staged_work_preserved(self):
        (self.cwd / "new").write_text("new")
        git(self.root, "add", "project/new")
        with self.assertRaises(cleanup.LocalFiles) as caught:
            cleanup.inspect(self.cwd)
        self.assertEqual(caught.exception.paths, ["project/new"])

    def test_unsafe_registrations_and_active_operation(self):
        with self.assertRaises(WorktreeError):
            cleanup.capture(self.primary)
        git(self.primary, "worktree", "lock", str(self.root))
        with self.assertRaises(WorktreeError):
            cleanup.capture(self.cwd)
        git(self.primary, "worktree", "unlock", str(self.root))
        private = Path(git(self.root, "rev-parse", "--absolute-git-dir"))
        (private / "index.lock").touch()
        with self.assertRaises(WorktreeError):
            cleanup.capture(self.cwd)
        (private / "index.lock").unlink()
        git(self.root, "checkout", "--detach")
        with self.assertRaises(WorktreeError):
            cleanup.capture(self.cwd)

    def test_proof_refusals(self):
        original = copy.deepcopy(self.graph)
        for kind in (
            "closed",
            "open",
            "wrong base",
            "fork",
            "default",
            "ambiguous",
            "moved",
            "unreachable",
            "new local",
        ):
            with self.subTest(kind=kind):
                self.graph = copy.deepcopy(original)
                pr = self.graph["pullRequests"]["nodes"][0]
                head = self.head
                if kind in {"closed", "open"}:
                    pr["state"] = kind.upper()
                elif kind == "wrong base":
                    pr["baseRefName"] = "other"
                elif kind == "fork":
                    pr["headRepository"] = {"nameWithOwner": "other/fixture"}
                elif kind == "default":
                    self.graph["defaultBranchRef"]["name"] = self.branch
                elif kind == "ambiguous":
                    self.graph["pullRequests"]["totalCount"] = 2
                elif kind == "moved":
                    self.graph["ref"] = {"target": {"oid": "dead"}}
                elif kind == "unreachable":
                    self.graph["defaultBranchRef"]["target"]["oid"] = "4" * 40
                else:
                    head = "5" * 40
                with self.assertRaises(WorktreeError):
                    provider.merged_pull_request(
                        self.root, "example/fixture", self.branch, head
                    )
                self.assertTrue(self.root.exists())

    def test_resume_after_worktree_removal(self):
        seen = cleanup.inspect(self.cwd)
        with patch.object(
            cleanup, "_remove_local_branch", side_effect=WorktreeError("interrupted")
        ):
            with self.assertRaisesRegex(WorktreeError, "interrupted"):
                cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertFalse(self.root.exists())
        self.assertEqual(cleanup._branch_head(self.primary, self.branch), self.head)
        with self.assertRaisesRegex(WorktreeError, "identity changed"):
            cleanup.apply(self.primary, self.primary, seen["token"])
        self.assertEqual(
            cleanup.apply(self.primary, self.cwd, seen["token"])["status"], "deleted"
        )

    def test_resume_between_ref_and_config_removal(self):
        key = f"branch.{self.branch}.remote"
        sibling = f"branch.{self.branch}.other.remote"
        git(self.primary, "config", sibling, "keep")
        git(self.primary, "config", key, "origin")
        seen = cleanup.inspect(self.cwd)

        def interrupted(primary, branch, *, expected_head):
            git(primary, "update-ref", "-d", f"refs/heads/{branch}", expected_head)
            raise WorktreeError("interrupted")

        with patch.object(cleanup, "_remove_local_branch", side_effect=interrupted):
            with self.assertRaisesRegex(WorktreeError, "interrupted"):
                cleanup.apply(self.primary, self.cwd, seen["token"])
        git(self.primary, "config", key, "another")
        with self.assertRaisesRegex(WorktreeError, "configuration changed"):
            cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertEqual(git(self.primary, "config", key), "another")
        git(self.primary, "config", key, "origin")
        self.assertEqual(cleanup.apply(self.primary, self.cwd, seen["token"])["status"], "deleted")
        self.assertEqual(cleanup.branch_config(self.primary, self.branch), "")
        self.assertEqual(git(self.primary, "config", sibling), "keep")

    def test_changed_ref_after_partial_removal(self):
        seen = cleanup.inspect(self.cwd)
        with patch.object(
            cleanup, "_remove_local_branch", side_effect=WorktreeError("interrupted")
        ):
            with self.assertRaises(WorktreeError):
                cleanup.apply(self.primary, self.cwd, seen["token"])
        git(self.primary, "branch", "-f", self.branch, "main")
        with self.assertRaisesRegex(WorktreeError, "local branch changed"):
            cleanup.apply(self.primary, self.cwd, seen["token"])
        self.assertEqual(
            cleanup._branch_head(self.primary, self.branch),
            git(self.primary, "rev-parse", "main"),
        )

    def test_cli_squash_with_review_advance_and_later_default_commit(self):
        git(self.primary, "switch", "-c", "review", self.head)
        (self.primary / "project/app.py").write_text("review fix\n")
        git(self.primary, "commit", "-am", "review fix")
        final = git(self.primary, "rev-parse", "HEAD")
        git(self.primary, "switch", "main")
        git(self.primary, "merge", "--squash", "review")
        git(self.primary, "commit", "-m", "squash")
        merge = git(self.primary, "rev-parse", "HEAD")
        git(self.primary, "commit", "--allow-empty", "-m", "later")
        self.graph["defaultBranchRef"]["target"]["oid"] = git(
            self.primary, "rev-parse", "HEAD"
        )
        self.pr.update(headRefOid=final, mergeCommit={"oid": merge})
        gh = self.base / "gh"
        gh.write_text(
            "#!"
            + sys.executable
            + "\n"
            + """import json, os, subprocess, sys
args = sys.argv[1:]
assert args[:3] == ['api', '--hostname', 'github.com']
if args[3] == 'graphql':
    print(os.environ['FIXTURE_GRAPH'])
else:
    assert args[3].startswith('repos/example/fixture/compare/')
    a, b = args[3].split('/')[-1].split('?')[0].split('...')
    base = subprocess.check_output(['git', 'merge-base', a, b], text=True).strip()
    print(json.dumps({'status': 'ahead' if base == a else 'diverged',
                      'merge_base_commit': {'sha': base}, 'base_commit': {'sha': a}}))
"""
        )
        gh.chmod(0o700)
        env = {
            **os.environ,
            "PATH": str(self.base) + os.pathsep + os.environ["PATH"],
            "FIXTURE_GRAPH": json.dumps({"data": {"repository": self.graph}}),
        }
        script = str(Path(cleanup.__file__).resolve())

        def run(cwd, *args):
            command = subprocess.run(
                [sys.executable, "-B", script, *args],
                env=env,
                cwd=cwd,
                capture_output=True,
                text=True,
            )
            self.assertEqual(command.returncode, 0, command.stdout + command.stderr)
            return json.loads(command.stdout)

        ready = run(self.cwd, "inspect")
        done = run(
            Path(ready["primary"]),
            "apply",
            "--token",
            ready["token"],
            "--invocation",
            ready["invocation"],
        )
        self.assertEqual(done["head"], self.head)
        self.assertEqual(done["merge"], merge)
        self.assertEqual(git(self.primary, "rev-parse", "review"), final)
        self.assertEqual(
            git(self.primary, "rev-parse", "main"),
            self.graph["defaultBranchRef"]["target"]["oid"],
        )
        self.assertFalse(self.root.exists())
        self.assertIsNone(cleanup._branch_head(self.primary, self.branch))

    def test_worktree_registration_files_and_refs_preserved(self):
        ready = cleanup.inspect(self.cwd)
        git(self.primary, "config", "extensions.worktreeConfig", "true")
        git(self.root, "config", "--worktree", "example.local", "fixture")
        git(self.root, "update-ref", "refs/worktree/checkpoint", self.head)
        gitdir = Path(ready["gitdir"])
        (gitdir / "saved.patch").write_text("work in progress")
        (self.cwd / ".env").touch()
        with self.assertRaises(cleanup.LocalFiles) as caught:
            cleanup.apply(self.primary, self.cwd, ready["token"])
        self.assertEqual(caught.exception.paths, ["project/.env"])
        self.assertEqual(
            set(caught.exception.git_files),
            {str(gitdir / "saved.patch"), str(gitdir / "config.worktree")},
        )
        self.assertEqual(caught.exception.git_refs, ["refs/worktree/checkpoint"])
        self.assertEqual(
            git(self.root, "rev-parse", "refs/worktree/checkpoint"), self.head
        )
        self.assertEqual(
            git(self.root, "config", "--worktree", "example.local"), "fixture"
        )
        self.assertTrue((gitdir / "saved.patch").is_file())
        self.assertFalse(cleanup.journal_path(self.primary, ready["token"]).exists())

    def test_reftable_registration_and_private_refs(self):
        primary = self.base / "table"
        clone = subprocess.run(
            ["git", "clone", "--ref-format=reftable", str(self.primary), str(primary)],
            capture_output=True,
            text=True,
        )
        if clone.returncode and "unknown option" in clone.stderr:
            self.skipTest("Installed Git lacks reftable support")
        self.assertEqual(clone.returncode, 0, clone.stderr)
        git(
            primary,
            "remote",
            "set-url",
            "origin",
            "https://github.com/example/fixture.git",
        )
        branch = "table-task"
        root = cleanup.task_worktree_path(self.base / "table-tasks", branch)
        git(primary, "worktree", "add", "-b", branch, str(root))
        target = cleanup.capture(root)
        cleanup.check_files(target)
        git(root, "update-ref", "SAVED_HEAD", "HEAD")
        git(root, "update-ref", "refs/worktree/checkpoint", "HEAD")
        git(primary, "update-ref", "refs/worktree/primary-only", "HEAD")
        with self.assertRaises(cleanup.LocalFiles) as caught:
            cleanup.check_files(target)
        self.assertEqual(
            set(caught.exception.git_refs), {"SAVED_HEAD", "refs/worktree/checkpoint"}
        )
        self.assertEqual(caught.exception.git_files, [])

    def test_private_cli_rejects_primary(self):
        script = Path(cleanup.__file__).resolve()
        result = subprocess.run(
            [sys.executable, "-B", str(script), "inspect"],
            cwd=self.primary,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["status"], "blocked")


if __name__ == "__main__":
    unittest.main()
