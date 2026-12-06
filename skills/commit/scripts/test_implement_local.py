"""Real-Git preservation and authority tests for private Implement commits."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import commit_transaction as tx

spec = importlib.util.spec_from_file_location("implement_test_intent", Path(__file__).parents[1] / "assets/hooks/commit_intent.py")
intent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(intent)


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE).decode().strip()


class ImplementLocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home)})
        self.env.start()
        self.root = self.base / "human"
        self.root.mkdir()
        git(self.root, "init", "-q")
        git(self.root, "config", "user.name", "Fixture")
        git(self.root, "config", "user.email", "fixture@example.com")
        (self.root / "task").mkdir()
        (self.root / "other").mkdir()
        (self.root / "task/code.txt").write_text("base\n")
        (self.root / "task/remove.txt").write_text("remove\n")
        (self.root / "other/code.txt").write_text("original\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "baseline")
        git(self.root, "switch", "-qc", "feature/human")
        self.session = "fixture-root"
        self.receipt = self.issue_receipt(self.session)
        self.task = None

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def issue_receipt(self, session):
        intent.evaluate({"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                         "session_id": session, "turn_id": session, "agent_type": "root",
                         "prompt": "Implement the accepted isolated local-commit recovery plan."})
        path = tx.expected_authorization_path(self.root, session).with_name("intent.json")
        return tx._digest_bytes(tx._stable_json(json.loads(path.read_text())))

    def call(self, action, **options):
        argv = ["implement-" + action, "--origin-root", str(self.root), "--session-id", self.session]
        if action != "begin":
            argv.extend(["--task", self.task])
        for name, value in options.items():
            flag = "--" + name.replace("_", "-")
            if value is True:
                argv.append(flag)
            elif value is not False and value is not None:
                for item in value if isinstance(value, list) else [value]:
                    argv.extend([flag, str(item)])
        args = tx._parser().parse_args(argv)
        return tx._implement.dispatch(tx, args)

    def begin(self, human=False):
        result = self.call("begin", intent_sha256=self.receipt, plan_sha256="a" * 64,
                           project_scope="task", allow_human_capture=human,
                           allow_slice=["slice-one", "slice-two"])
        self.task = result["task"]
        return result

    def register(self, root=None, paths=None, slice_id="slice-one", human=False, merge_parent=None):
        root = root or self.root
        manifest = self.base / (slice_id + ".paths.json")
        manifest.write_text(json.dumps({"paths": sorted(paths or ["task/code.txt"])}))
        manifest.chmod(0o600)
        return self.call("register", worktree=root, paths=manifest,
                         expected_head=git(root, "rev-parse", "HEAD"), slice_id=slice_id,
                         human_capture=human, merge_parent=merge_parent)

    def execute(self, prepared, slice_id="slice-one"):
        return self.call("execute", slice_id=slice_id, token=prepared["token"],
                         reviewed_tree=prepared["candidate_tree"], message="Apply accepted slice")

    def test_human_scoped_commit_preserves_partial_stage_and_untracked(self):
        self.begin(human=True)
        (self.root / "other/code.txt").write_text("staged\n")
        git(self.root, "add", "other/code.txt")
        (self.root / "other/code.txt").write_text("unstaged\n")
        (self.root / "other/untracked.txt").write_text("unique\n")
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        before_index = git(self.root, "show", ":other/code.txt")
        prepared = self.call("prepare", slice_id="slice-one")
        self.assertEqual(before_index, git(self.root, "show", ":other/code.txt"))
        result = self.execute(prepared)
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(self.root, "show", "HEAD:other/code.txt"), "original")
        self.assertEqual(git(self.root, "show", ":other/code.txt"), "staged")
        self.assertEqual((self.root / "other/code.txt").read_text(), "unstaged\n")
        self.assertEqual((self.root / "other/untracked.txt").read_text(), "unique\n")
        self.assertEqual(self.execute(prepared), result)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")

    def test_native_worktree_receipt_and_origin_are_preserved(self):
        self.begin()
        receipt_path = tx.expected_authorization_path(self.root, self.session).with_name("intent.json")
        original = receipt_path.read_bytes()
        origin_index = (self.root / ".git/index").read_bytes()
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/slice", str(worker))
        (worker / "task/code.txt").write_text("worker\n")
        self.register(root=worker)
        result = self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(result["status"], "committed")
        self.assertEqual(receipt_path.read_bytes(), original)
        self.assertEqual((self.root / ".git/index").read_bytes(), origin_index)
        self.assertEqual((self.root / "task/code.txt").read_text(), "base\n")

    def test_add_delete_and_rename_are_exact_manifest_changes(self):
        self.begin(human=True)
        (self.root / "task/new.txt").write_text("new\n")
        (self.root / "task/code.txt").rename(self.root / "task/renamed.txt")
        (self.root / "task/remove.txt").unlink()
        paths = ["task/code.txt", "task/new.txt", "task/remove.txt", "task/renamed.txt"]
        self.register(paths=paths, human=True)
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(git(self.root, "ls-tree", "-r", "--name-only", "HEAD", "task"),
                         "task/new.txt\ntask/renamed.txt")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_human_execution_requires_explicit_capture(self):
        self.begin()
        with self.assertRaisesRegex(tx.TransactionError, "human checkout"):
            self.register()

    def test_unselected_same_size_change_invalidates_claim(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        (self.root / "other/code.txt").write_text("modified\n")
        with self.assertRaisesRegex(tx.TransactionError, "remainder changed"):
            self.execute(prepared)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "1")

    def test_failed_hook_retains_index_and_one_commit_allowance(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        with self.assertRaisesRegex(tx.TransactionError, "without a commit"):
            self.execute(prepared)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "1")
        hook.unlink()
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")

    def test_slice_not_declared_by_plan_is_rejected(self):
        self.begin(human=True)
        with self.assertRaisesRegex(tx.TransactionError, "finite accepted plan"):
            self.register(slice_id="undeclared", human=True)

    def test_staged_deletion_and_failed_hook_retry(self):
        self.begin(human=True)
        (self.root / "task/remove.txt").unlink()
        git(self.root, "add", "-A")
        self.register(paths=["task/remove.txt"], human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        with self.assertRaisesRegex(tx.TransactionError, "without a commit"):
            self.execute(prepared)
        hook.unlink()
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertFalse((self.root / "task/remove.txt").exists())
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_noop_retry_releases_interrupted_reservation(self):
        self.begin(human=True)
        self.register(human=True)
        with mock.patch.object(tx._implement, "_release", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.call("prepare", slice_id="slice-one")
        self.assertEqual(self.call("prepare", slice_id="slice-one")["status"], "noop")
        tx._implement.assert_unreserved(tx, self.root)
        self.call("close")
        self.assertEqual(self.call("status")["status"], "closed")
        self.assertEqual(self.call("close")["status"], "closed")

    def test_close_releases_interrupted_committed_reservation(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        with mock.patch.object(tx._implement, "_release", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.execute(prepared)
        self.call("close")
        tx._implement.assert_unreserved(tx, self.root)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")

    def test_sync_cannot_mutate_a_reserved_ref(self):
        self.begin(human=True)
        self.register(human=True)
        args = tx._parser().parse_args(["sync", "--repo-root", str(self.root),
                                      "--session-id", self.session, "--requested-action", "create-pr",
                                      "--intent-sha256", self.receipt])
        head = git(self.root, "rev-parse", "HEAD")
        index = (self.root / ".git/index").read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "Implement slice owns this ref"):
            tx.sync(args)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual((self.root / ".git/index").read_bytes(), index)

    def test_same_ref_cannot_be_registered_by_another_task(self):
        self.begin(human=True)
        self.register(human=True)
        self.session = "other-root"
        self.receipt = self.issue_receipt(self.session)
        self.begin(human=True)
        with self.assertRaisesRegex(tx.TransactionError, "owns this ref"):
            self.register(human=True)

    def test_prepared_slice_does_not_adopt_a_foreign_matching_commit(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        git(self.root, "add", "task/code.txt")
        git(self.root, "commit", "-qm", "foreign writer")
        with self.assertRaisesRegex(tx.TransactionError, "before any owned execution"):
            self.execute(prepared)

    def test_malformed_claim_fails_with_typed_error(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        registration = self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        path = Path(registration["slice"])
        record = json.loads(path.read_text())
        record["claim"] = {}
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(tx.TransactionError, "claim schema"):
            self.execute(prepared)

    def test_path_tampering_invalidates_prepared_registration(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        registration = self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        path = Path(registration["slice"])
        record = json.loads(path.read_text())
        record["paths"].append("task/remove.txt")
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(tx.TransactionError, "registration binding"):
            self.execute(prepared)

    def test_staged_only_delta_is_not_reported_as_noop(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("staged\n")
        git(self.root, "add", "task/code.txt")
        (self.root / "task/code.txt").write_text("base\n")
        self.register(human=True)
        with self.assertRaisesRegex(tx.TransactionError, "staged changes remain"):
            self.call("prepare", slice_id="slice-one")
        self.assertEqual(git(self.root, "show", ":task/code.txt"), "staged")

    def test_successful_hook_cannot_change_an_unrelated_file_silently(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nprintf 'modified\\n' > other/code.txt\n")
        hook.chmod(0o700)
        with self.assertRaisesRegex(tx.TransactionError, "preserved remainder differs"):
            self.execute(prepared)
        with self.assertRaisesRegex(tx.TransactionError, "not executable"):
            self.execute(prepared)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")

    def test_interrupted_after_commit_is_reconciled_once(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        real_atomic = tx._atomic_json

        def crash_after_commit(path, value):
            if value.get("schema") == tx._implement.SLICE and value.get("state") == "COMMITTED":
                raise OSError("simulated persistence interruption")
            return real_atomic(path, value)

        with mock.patch.object(tx, "_atomic_json", side_effect=crash_after_commit):
            with self.assertRaises(OSError):
                self.execute(prepared)
        result = self.execute(prepared)
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")

    def test_closed_task_cannot_allocate_another_slice(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.call("close")
        with self.assertRaisesRegex(tx.TransactionError, "closed"):
            self.register(slice_id="slice-two", human=True)

    def test_terminal_retry_preserves_a_later_slice_reservation(self):
        self.begin(human=True)
        (self.root / "task/code.txt").write_text("accepted\n")
        self.register(human=True)
        prepared = self.call("prepare", slice_id="slice-one")
        result = self.execute(prepared)
        self.register(slice_id="slice-two", human=True)
        path = tx._implement._reservation_path(tx, self.root)
        before = path.read_bytes()
        self.assertEqual(self.execute(prepared), result)
        self.assertEqual(self.call("prepare", slice_id="slice-one"), result)
        self.assertEqual(path.read_bytes(), before)

    def test_new_session_requires_receipt_and_owner_compare_and_set(self):
        self.begin(human=True)
        owner = self.call("status")["owner_sha256"]
        original_task = Path(self.task).read_bytes()
        self.session = "resuming-root"
        with self.assertRaisesRegex(tx.TransactionError, "resume the task"):
            self.register(human=True)
        receipt = self.issue_receipt(self.session)
        with self.assertRaisesRegex(tx.TransactionError, "owner changed"):
            self.call("resume", intent_sha256=receipt, expected_owner_sha256="b" * 64,
                      quiescence_verified=True)
        self.call("resume", intent_sha256=receipt, expected_owner_sha256=owner,
                  quiescence_verified=True)
        self.assertEqual(Path(self.task).read_bytes(), original_task)
        self.register(human=True)

    def test_conflicting_merge_is_resolved_and_committed_by_the_owner(self):
        self.begin()
        incoming = self.base / "incoming"
        candidate = self.base / "candidate"
        git(self.root, "worktree", "add", "-qb", "feature/incoming", str(incoming))
        git(self.root, "worktree", "add", "-qb", "feature/candidate", str(candidate))
        (incoming / "task/code.txt").write_text("incoming\n")
        git(incoming, "add", "-A")
        git(incoming, "commit", "-qm", "incoming history")
        parent = git(incoming, "rev-parse", "HEAD")
        (candidate / "task/code.txt").write_text("candidate\n")
        git(candidate, "add", "-A")
        git(candidate, "commit", "-qm", "candidate history")
        initial = git(candidate, "rev-parse", "HEAD")
        self.register(root=candidate, merge_parent=parent)
        self.assertEqual(self.call("merge", slice_id="slice-one")["status"], "conflicts")
        (candidate / "task/code.txt").write_text("reconciled\n")
        result = self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:], [initial, parent])
        self.assertEqual(git(candidate, "status", "--porcelain"), "")
        self.assertEqual((self.root / "task/code.txt").read_text(), "base\n")

    def test_merge_cannot_sneak_in_an_unselected_project_change(self):
        self.begin()
        incoming = self.base / "incoming"
        candidate = self.base / "candidate"
        git(self.root, "worktree", "add", "-qb", "feature/incoming", str(incoming))
        git(self.root, "worktree", "add", "-qb", "feature/candidate", str(candidate))
        (incoming / "task/code.txt").write_text("incoming\n")
        (incoming / "other/code.txt").write_text("must not be included\n")
        git(incoming, "add", "-A")
        git(incoming, "commit", "-qm", "mixed incoming history")
        parent = git(incoming, "rev-parse", "HEAD")
        self.register(root=candidate, merge_parent=parent)
        self.call("merge", slice_id="slice-one")
        with self.assertRaisesRegex(tx.TransactionError, "outside the exact reviewed scope"):
            self.call("prepare", slice_id="slice-one")
        self.assertEqual((self.root / "other/code.txt").read_text(), "original\n")

    def test_whole_repository_owner_observes_slice_reservation(self):
        self.begin(human=True)
        self.register(human=True)
        args = tx._parser().parse_args(["prepare", "--repo-root", str(self.root),
                                      "--session-id", self.session, "--authorization", "unused",
                                      "--claim", "unused"])
        with self.assertRaisesRegex(tx.TransactionError, "Implement slice owns this ref"):
            tx.prepare(args)

    def test_pathspec_directory_and_symlink_ancestor_are_rejected(self):
        self.begin(human=True)
        for path in ["task", "task/*", "task/../other/code.txt"]:
            with self.subTest(path=path), self.assertRaises(tx.TransactionError):
                self.register(paths=[path], human=True)
        (self.root / "task/linked").symlink_to(self.root / "other", target_is_directory=True)
        with self.assertRaisesRegex(tx.TransactionError, "symlink ancestor"):
            self.register(paths=["task/linked/code.txt"], human=True)


if __name__ == "__main__":
    unittest.main()
