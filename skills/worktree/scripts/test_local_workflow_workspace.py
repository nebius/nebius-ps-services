"""Real small Git/filesystem fixtures; no native or retained-project effects."""

import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_workflow import workspace as w


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="local-workspace-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        self.run = self.root / "run"
        self.write("app.py", "first\nsecond\nthird\nfourth\nfifth\n")
        self.write("README.md", "keep me\n")

    def write(self, name, value, root=None):
        path = (root or self.source) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
        return path

    def git(self, *args, root=None):
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=" + os.devnull,
                "-c",
                "commit.gpgsign=false",
                "-C",
                str(root or self.source),
                *args,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            env={
                **os.environ,
                "GIT_AUTHOR_NAME": "Fixture",
                "GIT_AUTHOR_EMAIL": "fixture@invalid",
                "GIT_COMMITTER_NAME": "Fixture",
                "GIT_COMMITTER_EMAIL": "fixture@invalid",
            },
        )
        if result.returncode:
            raise AssertionError(result.stderr.decode())
        return result.stdout.decode().strip()

    def init(self, branch="work", commit=True):
        self.git("init", "--quiet", "--initial-branch=" + branch)
        self.git("add", "-A")
        if commit:
            self.git("commit", "--quiet", "-m", "original")
            self.remote_head("main")

    def remote_head(self, branch):
        remote = self.root / "destination.git"
        if not remote.exists():
            self.git(
                "clone",
                "--bare",
                "--quiet",
                str(self.source),
                str(remote),
                root=self.root,
            )
            self.git("remote", "add", "origin", str(remote))
        head = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/heads/" + branch, head, root=remote)
        self.git("symbolic-ref", "HEAD", "refs/heads/" + branch, root=remote)

    def capture(self):
        self.c = w.capture(self.source, self.run)
        return self.c

    def proof(self):
        return {
            "quiescent": True,
            "observed_at": time.time(),
            "source_root": self.c["source_root"],
            "active_attempts": [],
            "unresolved_attempts": [],
        }

    def task(
        self,
        value="changed\nsecond\nthird\nfourth\nfifth\n",
        name="app.py",
        task_id="one",
    ):
        task = w.create_task(self.c, task_id, 1)
        self.write(name, value, task)
        result = w.finish_task(self.c, task, task_id, [name])
        self.assertEqual(w.integrate_task(self.c, result)["status"], "integrated")
        return result

    def prepare(self, **kw):
        return w.prepare_delivery(self.c, self.run, writer_state=self.proof(), **kw)

    def apply(self, prepared):
        return w.apply_delivery(self.c, prepared, writer_state=self.proof())

    def test_dirty_capture_preserves_working_index_and_head(self):
        self.init()
        self.write("app.py", "staged\n")
        self.git("add", "-A")
        self.write("app.py", "unstaged\n")
        self.write("new.txt", "untracked\n")
        before_index = (self.source / ".git/index").read_bytes()
        before_head = self.git("rev-parse", "HEAD")
        self.capture()
        self.assertEqual(
            (Path(self.c["integration_path"]) / "app.py").read_text(), "unstaged\n"
        )
        self.assertEqual(
            (Path(self.c["integration_path"]) / "new.txt").read_text(), "untracked\n"
        )
        self.assertEqual((self.source / ".git/index").read_bytes(), before_index)
        self.assertEqual(self.git("rev-parse", "HEAD"), before_head)
        self.assertEqual(
            (Path(self.c["workspace_root"]) / "original-index").read_bytes(),
            before_index,
        )

    def test_excludes_credentials_symlinks_special_and_generated(self):
        self.write(".env", "password=" + "q" * 32)
        self.write("node_modules/large.js", "generated")
        self.write("leak.txt", "password=" + "q" * 32)
        self.write("real.py", "secret: SecretLocation | None\n")
        (self.source / "escape").symlink_to(self.root)
        os.mkfifo(self.source / "pipe")
        self.capture()
        self.assertIn("real.py", self.c["manifest"])
        for name in (".env", "node_modules", "leak.txt", "escape", "pipe"):
            self.assertIn(name, self.c["required_inputs_missing"])
            self.assertFalse((Path(self.c["integration_path"]) / name).exists())

    def test_git_ignored_inputs_not_copied(self):
        self.write(".gitignore", "ignored/\n")
        self.init()
        self.write("ignored/input.txt", "local only")
        self.capture()
        self.assertNotIn("ignored/input.txt", self.c["manifest"])
        self.assertIn("ignored", self.c["required_inputs_missing"])

    def test_non_git_delta_and_replay(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        result = self.apply(prepared)
        self.assertEqual(result["status"], "delivered")
        self.assertEqual(self.apply(prepared), result)
        self.assertFalse((self.source / ".git").exists())
        self.assertEqual((self.source / "README.md").read_text(), "keep me\n")

    def test_dirty_delivery_preserves_staged_and_unrelated_changes(self):
        self.init()
        self.write("README.md", "staged user text\n")
        self.git("add", "-A")
        self.write("README.md", "unstaged user text\n")
        staged = self.git("ls-files", "--stage")
        head = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        self.assertEqual(self.apply(self.prepare())["mode"], "patch")
        self.assertEqual(self.git("ls-files", "--stage"), staged)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(
            (self.source / "README.md").read_text(), "unstaged user text\n"
        )

    def test_unborn_and_detached_inputs_preserve_head(self):
        for detached in (False, True):
            with self.subTest(detached=detached):
                self.run = self.root / ("run-detached" if detached else "run-unborn")
                if not detached:
                    self.init(branch="feature", commit=False)
                else:
                    self.git("commit", "--quiet", "-m", "base")
                    self.git("checkout", "--detach", "--quiet")
                self.capture()
                before = w._git_state(self.source)
                self.task()
                self.apply(self.prepare())
                after = w._git_state(self.source)
                self.assertEqual(before["head"], after["head"])
                self.assertEqual(before["index"], after["index"])

    def test_task_scope_blocks_tracked_and_untracked_changes(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("outside.txt", "not claimed", task)
        with self.assertRaisesRegex(w.WorkspaceError, "unclaimed"):
            w.finish_task(self.c, task, "one", ["app.py"])

    def test_task_nochange_is_idempotent(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        result = w.finish_task(self.c, task, "one", ["app.py"])
        self.assertEqual(result["status"], "nochange")
        self.assertEqual(w.finish_task(self.c, task, "one", ["app.py"]), result)

    def test_parallel_task_merges_preserve_history_and_conflict(self):
        self.capture()
        a = w.create_task(self.c, "a", 1)
        b = w.create_task(self.c, "b", 1)
        self.write("app.py", "task a\n", a)
        self.write("app.py", "task b\n", b)
        ar = w.finish_task(self.c, a, "a", ["app.py"])
        br = w.finish_task(self.c, b, "b", ["app.py"])
        self.assertEqual(w.integrate_task(self.c, ar)["status"], "integrated")
        result = w.integrate_task(self.c, br)
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(result["conflict_paths"], ["app.py"])
        self.assertEqual(
            (self.source / "app.py").read_text(),
            "first\nsecond\nthird\nfourth\nfifth\n",
        )
        self.assertTrue(
            (Path(self.c["integration_path"]) / "app.py")
            .read_text()
            .startswith("<<<<<<<")
        )

    def test_clean_git_preserves_ancestry(self):
        self.init()
        old = self.git("rev-parse", "HEAD")
        self.capture()
        task_result = self.task()
        prepared = self.prepare()
        result = self.apply(prepared)
        self.assertEqual(result["mode"], "merge")
        self.git("merge-base", "--is-ancestor", old, "HEAD")
        self.git("merge-base", "--is-ancestor", task_result["commit"], "HEAD")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_current_branch_and_advance_are_reconciled(self):
        self.init()
        self.capture()
        self.task()
        self.git("checkout", "--quiet", "-b", "new-destination")
        self.write("README.md", "new current branch\n")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "advance")
        current = self.git("rev-parse", "HEAD")
        result = self.apply(self.prepare())
        self.assertEqual(result["mode"], "merge")
        self.assertEqual(self.git("branch", "--show-current"), "new-destination")
        self.git("merge-base", "--is-ancestor", current, "HEAD")
        self.assertEqual(
            (self.source / "README.md").read_text(), "new current branch\n"
        )

    def test_default_branch_is_local_owned_feature_only(self):
        self.init(branch="main")
        old = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        result = self.apply(self.prepare())
        self.assertEqual(result["status"], "feature_candidate")
        self.assertEqual(self.git("rev-parse", "HEAD"), old)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_safe_same_file_three_way_merge(self):
        self.capture()
        self.task()
        self.write("app.py", "first\nsecond\nthird\nfourth\nhuman\n")
        prepared = self.prepare()
        self.assertEqual(prepared["status"], "prepared")
        self.apply(prepared)
        self.assertEqual(
            (self.source / "app.py").read_text(),
            "changed\nsecond\nthird\nfourth\nhuman\n",
        )

    def test_conflict_resolution_requires_new_preparation(self):
        self.capture()
        self.task("task\n")
        self.write("app.py", "human\n")
        conflict = self.prepare()
        self.assertEqual(conflict["status"], "conflict")
        with self.assertRaisesRegex(w.WorkspaceError, "unresolved"):
            self.apply(conflict)
        self.write("app.py", "human and task\n", Path(conflict["candidate_path"]))
        resolved = self.prepare(resolution=conflict)
        self.assertNotEqual(conflict["id"], resolved["id"])
        self.apply(resolved)
        self.assertEqual((self.source / "app.py").read_text(), "human and task\n")

    def test_stale_candidate_and_untouched_relevant_input_block(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        self.write("README.md", "changed since validation")
        with self.assertRaisesRegex(w.WorkspaceError, "inputs changed"):
            self.apply(prepared)
        self.assertTrue((self.source / "app.py").read_text().startswith("first"))
        prepared = self.prepare()
        self.write(
            "app.py", "changed validated candidate", Path(prepared["candidate_path"])
        )
        with self.assertRaisesRegex(w.WorkspaceError, "candidate changed"):
            self.apply(prepared)

    def test_branch_switch_after_preparation_blocks(self):
        self.init()
        self.capture()
        self.task()
        prepared = self.prepare()
        self.git("checkout", "--quiet", "-b", "unexpected")
        with self.assertRaisesRegex(w.WorkspaceError, "inputs changed"):
            self.apply(prepared)

    def test_unknown_and_stale_writers_block(self):
        self.capture()
        self.task()
        with self.assertRaisesRegex(w.WorkspaceError, "writer observation"):
            w.prepare_delivery(self.c, self.run)
        proof = self.proof()
        proof["observed_at"] -= 120
        with self.assertRaisesRegex(w.WorkspaceError, "stale"):
            w.prepare_delivery(self.c, self.run, writer_state=proof)

    def test_crash_replay_and_newer_edit_preservation(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        original = w._publish_file

        def crash(*args):
            original(*args)
            raise RuntimeError("simulated process death after first rename")

        with patch.object(w, "_publish_file", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "simulated"):
                self.apply(prepared)
        journal = json.loads((Path(prepared["directory"]) / "journal.json").read_text())
        self.assertEqual(journal["completed"], [])
        self.assertEqual(self.apply(prepared)["status"], "delivered")
        self.write("app.py", "newer human edit")
        with self.assertRaises(w.WorkspaceError):
            self.apply(prepared)
        self.assertEqual((self.source / "app.py").read_text(), "newer human edit")

    def test_race_before_publication_and_after_write_is_not_accepted(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        original = w._publish_file

        def race(*args):
            self.write("app.py", "newer input")
            original(*args)

        with patch.object(w, "_publish_file", side_effect=race):
            with self.assertRaisesRegex(w.WorkspaceError, "preimage changed"):
                self.apply(prepared)
        self.assertEqual((self.source / "app.py").read_text(), "newer input")

    def test_clean_scoped_git_retains_sibling_history(self):
        self.write("component/code.py", "before\n")
        self.init()
        root = self.source
        old = self.git("rev-parse", "HEAD")
        self.source = root / "component"
        self.capture()
        result = self.task("after\n", name="code.py")
        prepared = self.prepare()
        self.assertEqual(prepared["mode"], "merge")
        self.apply(prepared)
        self.git("merge-base", "--is-ancestor", old, "HEAD", root=root)
        self.git("merge-base", "--is-ancestor", result["commit"], "HEAD", root=root)
        self.assertEqual((root / "README.md").read_text(), "keep me\n")
        self.assertEqual((self.source / "code.py").read_text(), "after\n")

    def test_finished_unaccepted_retry_keeps_candidate_and_current_peer(self):
        self.capture()
        previous = w.create_task(self.c, "task", 1)
        self.write("app.py", "failed check candidate\n", previous)
        rejected = w.finish_task(self.c, previous, "task", ["app.py"])
        self.task("peer change\n", name="README.md", task_id="peer")
        retry = w.create_task(self.c, "task", 2, prior_result=rejected)
        self.assertEqual((retry / "app.py").read_text(), "failed check candidate\n")
        self.assertEqual((retry / "README.md").read_text(), "peer change\n")
        self.assertEqual((previous / "README.md").read_text(), "keep me\n")
        self.assertEqual((previous / "app.py").read_text(), "failed check candidate\n")
        self.write("app.py", "repaired candidate\n", retry)
        result = w.finish_task(self.c, retry, "task", ["app.py"])
        self.assertEqual(w.integrate_task(self.c, result)["status"], "integrated")
        self.apply(self.prepare())
        self.assertEqual((self.source / "app.py").read_text(), "repaired candidate\n")

    def test_unknown_task_writer_cannot_be_closed(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        with self.assertRaisesRegex(w.WorkspaceError, "must be observed"):
            w.close_task(self.c, task, "one")
        self.assertEqual(
            w.close_task(self.c, task, "one", observed_quiescent=True)["status"],
            "closed",
        )
        self.assertTrue(task.is_dir())
        self.assertEqual(self.prepare()["status"], "prepared")

    def test_task_integration_replay_does_not_duplicate_commits(self):
        self.capture()
        result = self.task()
        before = self.git("rev-parse", "HEAD", root=Path(self.c["integration_path"]))
        repeated = w.integrate_task(self.c, result)
        self.assertEqual(repeated["commit"], before)

    def test_owned_integration_conflict_can_be_resolved(self):
        self.capture()
        a = w.create_task(self.c, "a", 1)
        b = w.create_task(self.c, "b", 1)
        self.write("app.py", "task a\n", a)
        self.write("app.py", "task b\n", b)
        ar = w.finish_task(self.c, a, "a", ["app.py"])
        br = w.finish_task(self.c, b, "b", ["app.py"])
        w.integrate_task(self.c, ar)
        self.assertEqual(w.integrate_task(self.c, br)["status"], "conflict")
        self.write("app.py", "both tasks\n", Path(self.c["integration_path"]))
        resolved = w.complete_integration(self.c, br)
        self.assertEqual(resolved["status"], "integrated")
        self.assertEqual(
            self.git("status", "--porcelain", root=Path(self.c["integration_path"])), ""
        )
        self.apply(self.prepare())
        self.assertEqual((self.source / "app.py").read_text(), "both tasks\n")

    def test_clean_merge_crash_after_effect_replays_without_new_merge(self):
        self.init()
        self.capture()
        self.task()
        prepared = self.prepare()
        original = w._git

        def crash(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            if Path(path) == self.source and args[0] == "merge":
                raise RuntimeError("crash after merge")
            return result

        with patch.object(w, "_git", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "after merge"):
                self.apply(prepared)
        commit = self.git("rev-parse", "HEAD")
        self.assertEqual(self.apply(prepared)["commit"], commit)
        self.assertEqual(self.git("rev-parse", "HEAD"), commit)

    def test_changes_after_effect_are_reported_not_accepted(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        original = w._publish_file

        def race(*args):
            original(*args)
            self.write("README.md", "concurrent relevant input\n")

        with patch.object(w, "_publish_file", side_effect=race):
            with self.assertRaisesRegex(w.WorkspaceError, "after delivery"):
                self.apply(prepared)
        self.assertEqual(
            (self.source / "README.md").read_text(), "concurrent relevant input\n"
        )
        self.assertTrue((Path(prepared["directory"]) / "journal.json").is_file())

    def test_deletion_executable_and_private_modes(self):
        self.source.joinpath("app.py").chmod(0o600)
        self.capture()
        task = w.create_task(self.c, "one", 1)
        (task / "README.md").unlink()
        self.write("app.py", "changed private\n", task)
        self.write("run.sh", "#!/bin/sh\nexit 0\n", task).chmod(0o755)
        result = w.finish_task(self.c, task, "one", ["README.md", "app.py", "run.sh"])
        w.integrate_task(self.c, result)
        self.apply(self.prepare())
        self.assertFalse((self.source / "README.md").exists())
        self.assertEqual((self.source / "app.py").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.source / "run.sh").stat().st_mode & 0o777, 0o755)

    def test_changed_index_after_checks_blocks_without_filesystem_effect(self):
        self.init()
        self.write("README.md", "dirty\n")
        self.capture()
        self.task()
        prepared = self.prepare()
        self.git("add", "README.md")
        before = (self.source / ".git/index").read_bytes()
        with self.assertRaisesRegex(w.WorkspaceError, "inputs changed"):
            self.apply(prepared)
        self.assertEqual((self.source / ".git/index").read_bytes(), before)
        self.assertTrue((self.source / "app.py").read_text().startswith("first"))

    def test_symlink_substitution_cannot_escape_on_delivery(self):
        self.write("sub/code.py", "original\n")
        self.capture()
        self.task("updated\n", name="sub/code.py")
        prepared = self.prepare()
        outside = self.root / "outside"
        outside.mkdir()
        self.write("code.py", "outside\n", outside)
        (self.source / "sub/code.py").unlink()
        (self.source / "sub").rmdir()
        (self.source / "sub").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(w.WorkspaceError):
            self.apply(prepared)
        self.assertEqual((outside / "code.py").read_text(), "outside\n")

    def test_clean_merge_preserves_private_file_mode(self):
        (self.source / "app.py").chmod(0o600)
        self.init()
        self.capture()
        self.task()
        self.apply(self.prepare())
        self.assertEqual((self.source / "app.py").stat().st_mode & 0o777, 0o600)

    def test_clean_merge_keeps_excluded_tracked_input_without_importing_it(self):
        self.write(".env", "private fixture input\n")
        self.init()
        self.capture()
        self.assertNotIn(".env", self.c["manifest"])
        self.task()
        self.apply(self.prepare())
        self.assertEqual((self.source / ".env").read_text(), "private fixture input\n")
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_generated_check_cache_is_not_a_relevant_input(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        candidate = Path(prepared["candidate_path"])
        before = w.fingerprint(candidate)
        self.write(".pytest_cache/state", "ephemeral", candidate)
        self.assertEqual(w.fingerprint(candidate), before)
        self.assertEqual(self.apply(prepared)["status"], "delivered")
        self.assertFalse((self.source / ".pytest_cache").exists())

    def test_source_mutating_during_capture_never_publishes_capture_receipt(self):
        original = w._commit

        def race(*args, **kwargs):
            result = original(*args, **kwargs)
            self.write("README.md", "concurrent source input\n")
            return result

        with patch.object(w, "_commit", side_effect=race):
            with self.assertRaisesRegex(w.WorkspaceError, "during capture"):
                self.capture()
        self.assertFalse((self.run / "workspace/capture.json").exists())
        self.assertEqual(
            (self.source / "README.md").read_text(), "concurrent source input\n"
        )

    def test_sha256_repository_history_is_preserved(self):
        self.git("init", "--quiet", "--initial-branch=work", "--object-format=sha256")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "original")
        self.remote_head("main")
        old = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        self.apply(self.prepare())
        self.assertEqual(len(self.git("rev-parse", "HEAD")), 64)
        self.git("merge-base", "--is-ancestor", old, "HEAD")

    def test_private_snapshot_task_and_mode_only_delta_preserve_permissions(self):
        (self.source / "app.py").chmod(0o600)
        self.capture()
        integration = Path(self.c["integration_path"])
        self.assertEqual((integration / "app.py").stat().st_mode & 0o777, 0o600)
        task = w.create_task(self.c, "one", 1)
        self.assertEqual((task / "app.py").stat().st_mode & 0o777, 0o600)
        (task / "app.py").chmod(0o640)
        result = w.finish_task(self.c, task, "one", ["app.py"])
        self.assertEqual(result["changed_paths"], ["app.py"])
        w.integrate_task(self.c, result)
        self.assertEqual((integration / "app.py").stat().st_mode & 0o777, 0o640)
        self.apply(self.prepare())
        self.assertEqual((self.source / "app.py").stat().st_mode & 0o777, 0o640)

    def test_committed_integration_scope_or_secret_bypass_is_rejected(self):
        self.capture()
        self.task()
        integration = Path(self.c["integration_path"])
        self.write("unclaimed.txt", "outside accepted task", integration)
        self.git("add", "-A", root=integration)
        self.git("commit", "--quiet", "-m", "unclaimed", root=integration)
        with self.assertRaisesRegex(w.WorkspaceError, "outside finished task scopes"):
            self.prepare()
        self.write("app.py", "password=" + "q" * 32, integration)
        self.git("add", "-A", root=integration)
        self.git("commit", "--quiet", "-m", "sensitive", root=integration)
        with self.assertRaisesRegex(w.WorkspaceError, "sensitive inputs"):
            self.prepare()

    def test_finished_candidate_change_cannot_reuse_result(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "first candidate\n", task)
        w.finish_task(self.c, task, "one", ["app.py"])
        self.write("app.py", "later candidate\n", task)
        with self.assertRaisesRegex(
            w.WorkspaceError, "Finished task candidate changed"
        ):
            w.finish_task(self.c, task, "one", ["app.py"])

    def test_remote_default_overrides_missing_or_stale_cached_head(self):
        self.init(branch="develop")
        self.remote_head("develop")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        old = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        prepared = self.prepare()
        self.assertEqual(
            prepared["branch_policy"], {"known": True, "defaults": ["develop"]}
        )
        self.assertEqual(self.apply(prepared)["status"], "feature_candidate")
        self.assertEqual(self.git("rev-parse", "HEAD"), old)

    def test_unknown_default_branch_never_mutates_named_branch(self):
        self.init(branch="develop")
        self.git("remote", "set-url", "origin", str(self.root / "missing.git"))
        old = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        self.assertEqual(self.apply(self.prepare())["status"], "feature_candidate")
        self.assertEqual(self.git("rev-parse", "HEAD"), old)

    def test_remote_default_change_after_validation_blocks_merge(self):
        self.init()
        self.capture()
        self.task()
        prepared = self.prepare()
        self.remote_head("work")
        with self.assertRaisesRegex(
            w.WorkspaceError, "Default branch authority changed"
        ):
            self.apply(prepared)
        self.assertTrue((self.source / "app.py").read_text().startswith("first"))

    def test_cancellation_between_paths_retains_partial_journal_and_newer_input(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("a.txt", "first effect", task)
        self.write("b.txt", "second effect", task)
        result = w.finish_task(self.c, task, "one", ["a.txt", "b.txt"])
        w.integrate_task(self.c, result)
        prepared = self.prepare()
        with self.assertRaisesRegex(w.WorkspaceError, "cancelled"):
            w.apply_delivery(
                self.c,
                prepared,
                writer_state=self.proof(),
                authority_check=lambda: not (self.source / "a.txt").exists(),
            )
        self.assertEqual((self.source / "a.txt").read_text(), "first effect")
        self.assertFalse((self.source / "b.txt").exists())
        journal = json.loads((Path(prepared["directory"]) / "journal.json").read_text())
        self.assertEqual(journal["status"], "applying")
        self.write("a.txt", "newer human input")
        with self.assertRaisesRegex(w.WorkspaceError, "newer input"):
            self.apply(prepared)
        self.assertEqual((self.source / "a.txt").read_text(), "newer human input")

    def test_cancellation_after_merge_keeps_effect_without_delivery_credit(self):
        self.init()
        original_head = self.git("rev-parse", "HEAD")
        self.capture()
        self.task()
        prepared = self.prepare()
        with self.assertRaisesRegex(w.WorkspaceError, "cancelled"):
            w.apply_delivery(
                self.c,
                prepared,
                writer_state=self.proof(),
                authority_check=lambda: self.git("rev-parse", "HEAD") == original_head,
            )
        self.assertNotEqual(self.git("rev-parse", "HEAD"), original_head)
        journal = json.loads((Path(prepared["directory"]) / "journal.json").read_text())
        self.assertEqual(journal["status"], "applying")
        self.assertEqual(self.apply(prepared)["status"], "delivered")

    def test_capture_never_invokes_source_clean_filters(self):
        self.write(".gitattributes", "*.py filter=fixture\n")
        self.init()
        self.git("config", "filter.fixture.clean", "false")
        self.git("config", "filter.fixture.required", "true")
        self.write("app.py", "raw edited working input\n")
        with self.assertRaises(AssertionError):
            self.git("hash-object", "--path=app.py", "app.py")
        index = (self.source / ".git/index").read_bytes()
        self.capture()
        self.assertEqual(self.c["git"]["clean"], None)
        self.assertEqual(
            (Path(self.c["integration_path"]) / "app.py").read_text(),
            "raw edited working input\n",
        )
        self.assertEqual((self.source / ".git/index").read_bytes(), index)
        self.task()
        with self.assertRaisesRegex(w.WorkspaceError, "Configured Git filters"):
            self.prepare()

    def test_nochange_delivery_does_not_create_history_or_modify_index(self):
        self.init()
        head = self.git("rev-parse", "HEAD")
        index = (self.source / ".git/index").read_bytes()
        self.capture()
        task = w.create_task(self.c, "one", 1)
        result = w.finish_task(self.c, task, "one", ["app.py"])
        w.integrate_task(self.c, result)
        prepared = self.prepare()
        self.assertEqual(prepared["mode"], "nochange")
        self.assertEqual(self.apply(prepared)["status"], "delivered")
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual((self.source / ".git/index").read_bytes(), index)

    def test_review_task_packet_has_exact_changes_without_history_or_source_git(self):
        self.write("config.toml", "enabled = true\n")
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "changed\n", task).chmod(0o755)
        (task / "README.md").unlink()
        self.write("new.txt", "added\n", task)
        result = w.finish_task(self.c, task, "one", ["app.py", "README.md", "new.txt"])
        git = w._git

        def bounded_git(path, *args, **kwargs):
            self.assertNotEqual(Path(path).resolve(), self.source)
            self.assertFalse({"log", "rev-list", "merge-base"}.intersection(args))
            return git(path, *args, **kwargs)

        with (
            patch.object(w, "_git", side_effect=bounded_git),
            patch.object(
                w,
                "_tree",
                side_effect=AssertionError("Review read the entire Git tree"),
            ),
        ):
            packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["changed_paths"], result["changed_paths"])
        rows = {row["path"]: row for row in packet["files"]}
        self.assertEqual(
            rows["app.py"]["before"]["text"], "first\nsecond\nthird\nfourth\nfifth\n"
        )
        self.assertEqual(rows["app.py"]["after"]["text"], "changed\n")
        self.assertEqual(rows["app.py"]["after"]["mode"], 0o755)
        self.assertEqual(rows["README.md"]["before"]["text"], "keep me\n")
        self.assertIsNone(rows["README.md"]["after"])
        self.assertIsNone(rows["new.txt"]["before"])
        self.assertEqual(rows["new.txt"]["after"]["text"], "added\n")
        self.assertEqual(packet["unchanged_inputs"]["count"], 1)
        self.assertTrue(packet["unchanged_inputs"]["matches_baseline"])
        self.assertEqual(
            packet["candidate_fingerprint"], result["candidate_fingerprint"]
        )

    def test_review_retry_uses_recorded_new_base_and_retains_prior_delta(self):
        self.capture()
        original = w.create_task(self.c, "one", 1)
        self.write("app.py", "retained unsuccessful candidate\n", original)
        prior = w.finish_task(self.c, original, "one", ["app.py"])
        self.task("accepted peer\n", "peer.txt", "peer")
        current_base = self.git(
            "rev-parse", "HEAD", root=Path(self.c["integration_path"])
        )
        retry = w.create_task(self.c, "one", 2, prior_result=prior)
        w.finish_task(self.c, retry, "one", ["app.py"])
        packet = w.review_context(self.c, retry, task_id="one")
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["baseline_commit"], current_base)
        self.assertNotEqual(current_base, prior["base_commit"])
        self.assertEqual(packet["changed_paths"], ["app.py"])
        self.assertEqual(
            packet["files"][0]["after"]["text"], "retained unsuccessful candidate\n"
        )
        self.assertEqual(
            (original / "app.py").read_text(), "retained unsuccessful candidate\n"
        )

    def test_review_integration_uses_retained_premerge_candidate(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "incoming choice\n", task)
        incoming = w.finish_task(self.c, task, "one", ["app.py"])
        self.task("accepted peer choice\n", "app.py", "peer")
        conflict = w.integrate_task(self.c, incoming)
        self.assertEqual(conflict["status"], "conflict")
        integration = Path(self.c["integration_path"])
        before_head = self.git("rev-parse", "HEAD", root=integration)
        self.write("app.py", "explicit resolved choice\n", integration)
        packet = w.review_context(self.c, integration, task_result=incoming)
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["kind"], "integration")
        self.assertEqual(packet["baseline_commit"], before_head)
        self.assertEqual(packet["files"][0]["before"]["text"], "accepted peer choice\n")
        self.assertEqual(
            packet["files"][0]["after"]["text"], "explicit resolved choice\n"
        )
        self.assertEqual(self.git("rev-parse", "HEAD", root=integration), before_head)

    def test_review_delivery_uses_current_destination_instead_of_capture(self):
        self.capture()
        self.task()
        current = "first\nsecond\nthird\nfourth\nhuman concurrent change\n"
        self.write("app.py", current)
        self.write("README.md", "human untouched review input\n")
        prepared = self.prepare()
        packet = w.review_context(
            self.c, Path(prepared["candidate_path"]), prepared=prepared
        )
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["kind"], "delivery")
        self.assertEqual(packet["files"][0]["before"]["text"], current)
        self.assertEqual(
            packet["files"][0]["after"]["text"], current.replace("first\n", "changed\n")
        )
        self.assertEqual(
            packet["baseline_fingerprint"], w._digest(prepared["source_manifest"])
        )
        self.assertNotEqual(
            packet["baseline_fingerprint"], w._digest(self.c["manifest"])
        )
        self.assertEqual(
            packet["unchanged_inputs"]["fingerprint"],
            w._digest({"README.md": prepared["source_manifest"]["README.md"]}),
        )

    def test_review_nochange_reports_unchanged_inputs_without_text(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        w.finish_task(self.c, task, "one", ["app.py"])
        packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["changed_paths"], [])
        self.assertEqual(packet["files"], [])
        self.assertEqual(packet["unchanged_inputs"]["count"], 2)

    def test_review_entire_encoded_packet_bound_blocks_without_partial_text(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "review payload " * 200, task)
        w.finish_task(self.c, task, "one", ["app.py"])
        for bound in (512, 3500):
            with self.subTest(bound=bound):
                packet = w.review_context(self.c, task, task_id="one", max_bytes=bound)
                self.assertEqual(packet["status"], "blocked")
                self.assertEqual(packet["reason"], "review_bound_exceeded")
                self.assertNotIn("files", packet)
                self.assertLessEqual(len(json.dumps(packet).encode()), bound)
                self.assertNotIn("review payload", json.dumps(packet))

    def test_review_deleted_baseline_is_screened_before_rendering(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        (task / "README.md").unlink()
        w.finish_task(self.c, task, "one", ["README.md"])
        classifier = w.contains_sensitive

        def stricter_current_classifier(value, **kwargs):
            # A changed scanner can reject an old snapshot. Before-side text is
            # screened independently even though it no longer exists in candidate.
            return value == "keep me\n" or classifier(value, **kwargs)

        with patch.object(
            w, "contains_sensitive", side_effect=stricter_current_classifier
        ):
            packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(packet["reason"], "review_sensitive_content")
        self.assertNotIn("files", packet)
        self.assertNotIn("keep me", json.dumps(packet))

    def test_review_binary_change_is_explicitly_blocked(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        (task / "image.bin").write_bytes(b"\x00\x01binary fixture\xff")
        w.finish_task(self.c, task, "one", ["image.bin"])
        packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "blocked")
        self.assertEqual(packet["reason"], "review_binary_content")
        self.assertNotIn("files", packet)
        self.assertNotIn("binary fixture", json.dumps(packet))

    def test_review_unsafe_change_never_returns_content(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "changed\n", task)
        w.finish_task(self.c, task, "one", ["app.py"])
        marker = "synthetic-private-material"
        self.write(".env", marker, task)
        packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "blocked")
        self.assertNotIn("files", packet)
        self.assertNotIn(marker, json.dumps(packet))

    def test_review_python_annotation_is_not_a_credential(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        declaration = "secret: SecretLocation | None\n"
        self.write("app.py", declaration, task)
        w.finish_task(self.c, task, "one", ["app.py"])
        packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "ready", packet)
        self.assertEqual(packet["files"][0]["after"]["text"], declaration)

    def test_review_candidate_race_returns_no_packet(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "changed\n", task)
        w.finish_task(self.c, task, "one", ["app.py"])
        render = w._review_text

        def mutate_untouched_input(name, data):
            self.write("README.md", "concurrent human change\n", task)
            return render(name, data)

        with patch.object(w, "_review_text", side_effect=mutate_untouched_input):
            packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "blocked")
        self.assertNotIn("files", packet)

    def test_review_forged_baseline_manifest_cannot_replace_original_blob(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "changed\n", task)
        w.finish_task(self.c, task, "one", ["app.py"])
        record_path = Path(self.c["workspace_root"]) / "task-records/one-1.json"
        record = json.loads(record_path.read_text())
        record["base_manifest"]["app.py"]["sha256"] = "0" * 64
        record_path.write_text(json.dumps(record))
        packet = w.review_context(self.c, task, task_id="one")
        self.assertEqual(packet["status"], "blocked")
        self.assertNotIn("files", packet)

    def test_review_stale_delivery_destination_is_not_silently_rebased(self):
        self.capture()
        self.task()
        prepared = self.prepare()
        self.write("README.md", "later relevant input\n")
        packet = w.review_context(
            self.c, Path(prepared["candidate_path"]), prepared=prepared
        )
        self.assertEqual(packet["status"], "blocked")
        self.assertNotIn("files", packet)

    def test_destination_git_siblings_share_actual_worktree_lane(self):
        self.write("a/one.py", "one\n")
        self.write("b/two.py", "two\n")
        self.init()
        first = w.capture(self.source / "a", self.root / "first-run")
        second = w.capture(self.source / "b", self.root / "second-run")
        locks = self.root / "destination-locks"
        self.assertEqual(
            w.destination_scope(first)["key"], w.destination_scope(second)["key"]
        )
        self.assertEqual(w.destination_scope(first)["root"], str(self.source))
        index = (self.source / ".git/index").read_bytes()
        with w.destination_lock(first, lock_root=locks):
            with self.assertRaises(w.DestinationBusy):
                with w.destination_lock(second, lock_root=locks):
                    self.fail("Sibling project entered a held Git destination")
        with w.destination_lock(second, lock_root=locks):
            pass
        self.assertEqual((self.source / ".git/index").read_bytes(), index)

    def test_destination_nongit_ancestors_exclude_but_siblings_coexist(self):
        self.write("a/one.py", "one\n")
        self.write("b/two.py", "two\n")
        parent = self.capture()
        first = w.capture(self.source / "a", self.root / "first-run")
        second = w.capture(self.source / "b", self.root / "second-run")
        locks = self.root / "destination-locks"
        with w.destination_lock(first, lock_root=locks):
            with w.destination_lock(second, lock_root=locks):
                with self.assertRaises(w.DestinationBusy):
                    with w.destination_lock(parent, lock_root=locks):
                        self.fail("Parent entered child destinations")
        with w.destination_lock(parent, lock_root=locks):
            with self.assertRaises(w.DestinationBusy):
                with w.destination_lock(first, lock_root=locks):
                    self.fail("Child entered parent destination")

    def test_destination_distinct_git_worktrees_do_not_share_exclusive_lane(self):
        self.init()
        other = self.root / "other-worktree"
        self.git("worktree", "add", "--detach", str(other), "HEAD")
        first = self.capture()
        second = w.capture(other, self.root / "second-run")
        locks = self.root / "destination-locks"
        self.assertNotEqual(
            w.destination_scope(first)["key"], w.destination_scope(second)["key"]
        )
        with w.destination_lock(first, lock_root=locks):
            with w.destination_lock(second, lock_root=locks):
                pass

    def test_destination_race_has_exactly_one_holder_and_releases(self):
        self.capture()
        locks = self.root / "destination-locks"
        barrier, release, outcomes = (
            threading.Barrier(2),
            threading.Event(),
            queue.Queue(),
        )

        def compete():
            barrier.wait(timeout=5)
            try:
                with w.destination_lock(self.c, lock_root=locks):
                    outcomes.put("entered")
                    release.wait(timeout=5)
            except w.DestinationBusy:
                outcomes.put("busy")
            except Exception as error:
                outcomes.put(type(error).__name__)

        workers = [threading.Thread(target=compete) for _ in range(2)]
        for worker in workers:
            worker.start()
        try:
            observed = sorted(outcomes.get(timeout=5) for _ in workers)
            self.assertEqual(observed, ["busy", "entered"])
        finally:
            release.set()
            for worker in workers:
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive())
        with w.destination_lock(self.c, lock_root=locks):
            pass

    def test_destination_exception_and_admission_fault_release_all_locks(self):
        self.capture()
        locks = self.root / "destination-locks"
        with self.assertRaisesRegex(RuntimeError, "injected"):
            with w.destination_lock(self.c, lock_root=locks):
                raise RuntimeError("injected check failure")
        scope = w.destination_scope(self.c)
        with patch.object(
            w,
            "destination_scope",
            side_effect=[scope, w.WorkspaceError("injected identity cut")],
        ):
            with self.assertRaises(w.WorkspaceError):
                with w.destination_lock(self.c, lock_root=locks):
                    self.fail("Faulted identity entered")
        with w.destination_lock(self.c, lock_root=locks):
            pass

    def test_destination_rejects_symlink_alias_and_insecure_lock(self):
        self.capture()
        locks = self.root / "destination-locks"
        locks.mkdir(mode=0o700)
        alias = self.root / "lock-alias"
        alias.symlink_to(locks, target_is_directory=True)
        with self.assertRaises(w.WorkspaceError):
            with w.destination_lock(self.c, lock_root=alias):
                self.fail("Symlink lock authority entered")
        leaf = locks / (w.destination_scope(self.c)["key"] + ".lock")
        leaf.write_text("")
        leaf.chmod(0o644)
        with self.assertRaises(w.WorkspaceError):
            with w.destination_lock(self.c, lock_root=locks):
                self.fail("Insecure lock authority entered")

    def test_destination_rejects_new_git_boundary_since_capture(self):
        self.capture()
        self.init()
        with self.assertRaises(w.WorkspaceError):
            w.destination_scope(self.c)


if __name__ == "__main__":
    unittest.main()
