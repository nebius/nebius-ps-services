#!/usr/bin/env python3
"""Exercise durable handoff mechanics in disposable Git repositories only."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).with_name("checkpoint.py")
SPEC = importlib.util.spec_from_file_location("checkpoint_under_test", MODULE)
checkpoint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checkpoint)


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repository"
        self.repo.mkdir()
        self.home = self.root / "private-home"
        self.home.mkdir(mode=0o700)
        self.git("init", "-q")
        (self.repo / "project").mkdir()
        (self.repo / "project/source.txt").write_text("original\n")
        self.git("add", "project/source.txt")
        self.git(
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        self.project = self.repo / "project"
        self.summary = self.root / "summary.md"
        self.summary.write_text("# Pending task\n\nDo not resume until requested.\n")
        self.summary.chmod(0o600)

    def git(self, *args):
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-C", str(self.repo), *args],
            text=True,
            stderr=subprocess.DEVNULL,
        )

    def save(self, task="task", expected="absent", state="verified"):
        return checkpoint.save(
            self.home,
            self.project,
            task,
            self.summary,
            expected,
            state,
            "codex",
            "observed-session-id",
        )

    def test_milestone_requires_source_and_verified_quiescence(self):
        args = (self.home, self.project, "task", self.summary, "absent")
        key = "b" * 64
        for state, session, digest in (("running", "lead", key), ("verified", None, key),
                                       ("verified", "lead", "not-a-digest")):
            with self.assertRaises(ValueError):
                checkpoint.save(*args, state, "codex", session, digest)
        saved = checkpoint.save(*args, "verified", "codex", "lead", key)
        record, = checkpoint.discover(self.home, self.project)
        self.assertEqual(record["milestone_sha256"], key)
        ordinary = checkpoint.save(*args[:-1], saved["sha256"], "verified", "codex", "lead")
        self.assertNotEqual(ordinary["sha256"], saved["sha256"])
        self.assertNotIn("milestone_sha256", checkpoint.discover(self.home, self.project)[0])

    def test_baseline_and_linked_worktree_discover_same_task(self):
        saved = self.save()
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "fixture-worker", str(linked))
        records = checkpoint.discover(self.home, linked / "project")
        self.assertEqual(records[0]["path"], saved["path"])
        self.assertEqual(records[0]["source_session_id"], "observed-session-id")
        self.assertEqual(os.stat(saved["path"]).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(Path(saved["path"]).parent).st_mode & 0o777, 0o700)

    def test_empty_discovery_has_no_writes(self):
        self.assertEqual(checkpoint.discover(self.home, self.project), [])
        self.assertEqual(list(self.home.iterdir()), [])

    def test_compare_and_set_and_identical_retry(self):
        first = self.save()
        data = Path(first["path"]).read_bytes()
        again = self.save(expected=first["sha256"])
        self.assertTrue(again["unchanged"])
        self.assertEqual(Path(first["path"]).read_bytes(), data)
        self.summary.write_text("# Changed next action\n")
        with self.assertRaises(ValueError):
            self.save(expected="absent")
        self.assertEqual(Path(first["path"]).read_bytes(), data)
        changed = self.save(expected=first["sha256"])
        self.assertNotEqual(changed["sha256"], first["sha256"])

    def test_unknown_is_stored_without_safe_exit_claim(self):
        self.save(state="unknown")
        record = checkpoint.discover(self.home, self.project)[0]
        self.assertEqual(record["quiescence"], "unknown")
        self.assertNotIn("safe_to_exit", record)

    def test_distinct_tasks_are_not_selected_by_recency(self):
        self.save("one")
        self.save("two")
        self.assertEqual(
            {x["task_id"] for x in checkpoint.discover(self.home, self.project)},
            {"one", "two"},
        )

    def test_scopes_do_not_cross(self):
        self.save()
        other = self.repo / "other"
        other.mkdir()
        self.assertEqual(checkpoint.discover(self.home, other), [])

    def test_git_files_and_index_are_untouched(self):
        (self.project / "source.txt").write_text("uncommitted\n")
        index = self.repo / ".git/index"
        before = (
            index.read_bytes(),
            self.git("rev-parse", "HEAD"),
            self.git("status", "--porcelain"),
        )
        self.save()
        after = (
            index.read_bytes(),
            self.git("rev-parse", "HEAD"),
            self.git("status", "--porcelain"),
        )
        self.assertEqual(before, after)
        self.assertEqual((self.project / "source.txt").read_text(), "uncommitted\n")

    def test_rejects_symlink_or_public_store(self):
        target = self.root / "target"
        target.mkdir(mode=0o700)
        (self.home / "implement-checkpoints").symlink_to(
            target, target_is_directory=True
        )
        with self.assertRaises(ValueError):
            self.save()
        (self.home / "implement-checkpoints").unlink()
        (self.home / "implement-checkpoints").mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            self.save()

    def test_rejects_linked_summary_and_special_files(self):
        linked = self.root / "linked.md"
        linked.symlink_to(self.summary)
        with self.assertRaises(OSError):
            checkpoint.safe_read(linked)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            checkpoint.safe_read(fifo)

    def test_rejects_repository_as_private_home(self):
        with self.assertRaises(ValueError):
            checkpoint.save(
                self.repo,
                self.project,
                "task",
                self.summary,
                "absent",
                "verified",
                "codex",
                None,
            )

    def test_lock_contention_preserves_prior_handoff(self):
        first = self.save()
        path = Path(first["path"])
        with checkpoint.locked(path.parent):
            with self.assertRaises(BlockingIOError):
                self.save(expected=first["sha256"])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), first["sha256"])

    def test_preserves_budget_marker_exactly(self):
        marker = '<!-- codex-remediation-budget:v1\n{"attempts": [1, 2]}\n-->'
        self.summary.write_text("# Handoff\n" + marker + "\n")
        result = self.save()
        self.assertIn(marker, Path(result["path"]).read_text())

    def test_invalid_or_oversized_records_fail_closed(self):
        with self.assertRaises(ValueError):
            self.save("../escape")
        self.summary.write_bytes(b"x" * (checkpoint.LIMIT + 1))
        with self.assertRaises(ValueError):
            self.save()
        identity = checkpoint.git_identity(self.project)
        with self.assertRaises(ValueError):
            checkpoint.decode(
                (checkpoint.PREFIX + json.dumps([]) + " -->\nbody").encode(), identity
            )

    def test_identical_retry_establishes_directory_durability(self):
        first = self.save()
        synced = []
        original = os.fsync

        def observe(fd):
            synced.append(os.fstat(fd).st_ino)
            return original(fd)

        with patch.object(checkpoint.os, "fsync", side_effect=observe):
            self.save(expected=first["sha256"])
        self.assertIn(Path(first["path"]).parent.stat().st_ino, synced)

    def test_postreplace_failure_reports_uncertain_publication(self):
        first = self.save()
        self.summary.write_text("# Updated handoff\n")
        replaced = False
        original_replace, original_sync = os.replace, os.fsync

        def replace(*args):
            nonlocal replaced
            result = original_replace(*args)
            replaced = True
            return result

        def sync(fd):
            if replaced:
                raise OSError("injected directory durability failure")
            return original_sync(fd)

        with (
            patch.object(checkpoint.os, "replace", side_effect=replace),
            patch.object(checkpoint.os, "fsync", side_effect=sync),
        ):
            with self.assertRaisesRegex(OSError, "publication uncertain"):
                self.save(expected=first["sha256"])
        self.assertIn("Updated handoff", Path(first["path"]).read_text())
        observed = hashlib.sha256(Path(first["path"]).read_bytes()).hexdigest()
        self.assertTrue(self.save(expected=observed)["unchanged"])

    def test_first_save_syncs_parent_entries_before_publication(self):
        synced = []
        original_replace, original_sync = os.replace, os.fsync

        def sync(fd):
            synced.append(os.fstat(fd).st_ino)
            return original_sync(fd)

        def replace(*args):
            self.assertIn(self.home.stat().st_ino, synced)
            self.assertIn((self.home / "implement-checkpoints").stat().st_ino, synced)
            return original_replace(*args)

        with (
            patch.object(checkpoint.os, "replace", side_effect=replace),
            patch.object(checkpoint.os, "fsync", side_effect=sync),
        ):
            self.save()


if __name__ == "__main__":
    unittest.main()
