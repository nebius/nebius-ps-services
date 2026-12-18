"""Boot, receiver and human-history continuity using disposable Git worktrees."""
import json
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

import test_implement_local as fixture

tx = fixture.tx
owner = tx._implement
git = fixture.git


class RestartTests(unittest.TestCase):
    setUp = fixture.ImplementLocalTests.setUp
    tearDown = fixture.ImplementLocalTests.tearDown
    begin = fixture.ImplementLocalTests.begin
    call = fixture.ImplementLocalTests.call
    register = fixture.ImplementLocalTests.register
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    allocate = fixture.ImplementLocalTests.allocate
    execute = fixture.ImplementLocalTests.execute

    def receive(self):
        self.session = "fresh-receiver"
        self.receipt = self.issue_receipt(self.session)

    def resume(self, digest, **options):
        return self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=digest,
                         quiescence_verified=True, **options)

    def advance(self):
        (self.root / "other/code.txt").write_text("human change\n")
        git(self.root, "commit", "-qam", "Advance human branch")

    def test_receiver_and_forward_commit_preserve_staging_and_prepared_child(self):
        self.begin()
        parent = self.task
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/execution", str(worker))
        self.task = self.allocate()["task"]
        child = self.task
        (worker / "task/code.txt").write_text("candidate\n")
        self.register(root=worker, slice_id="followup-one")
        prepared = self.call("prepare", slice_id="followup-one")
        child_owner = self.call("status")["owner_sha256"]
        self.task = parent
        self.receive()
        self.advance()
        (self.root / "task/code.txt").write_text("separate staging\n")
        git(self.root, "add", "task/code.txt")
        (self.root / "task/code.txt").write_text("independent edit\n")
        index = self.root / ".git/index"
        before = index.read_bytes(), git(self.root, "rev-parse", "HEAD")
        grants = [Path(p).read_bytes() for p in (parent, child)]
        record = self.call("discover", project_scope="task", include_foreign=True)["tasks"][0]
        self.resume(record["owner_sha256"])
        self.task = child
        self.resume(child_owner)
        self.assertEqual(grants, [Path(p).read_bytes() for p in (parent, child)])
        self.assertEqual(self.execute(prepared, "followup-one")["status"], "committed")
        self.assertEqual(before, (index.read_bytes(), git(self.root, "rev-parse", "HEAD")))
        self.assertEqual((self.root / "task/code.txt").read_text(), "independent edit\n")

    def test_new_receipt_does_not_excuse_wrong_branch_or_nonancestor(self):
        self.begin()
        digest = self.call("status")["owner_sha256"]
        git(self.root, "switch", "-qc", "feature/other")
        self.advance()
        other = git(self.root, "rev-parse", "HEAD")
        self.receive()
        with self.assertRaisesRegex(tx.TransactionError, "checkpoint"):
            self.resume(digest)
        git(self.root, "switch", "-q", "feature/human")
        self.receive()
        for head in (other, "a" * 40, "HEAD"):
            with self.subTest(head=head), self.assertRaisesRegex(tx.TransactionError, "checkpoint"):
                self.resume(digest, expected_origin_head=head)
        self.assertEqual(self.call("status")["owner_sha256"], digest)

    @unittest.skipUnless(sys.platform == "darwin", "native macOS volume observation")
    def test_uuid_bound_registration_rejects_foreign_volume_and_replacement(self):
        self.begin()
        original = json.loads(Path(self.task).read_bytes())["origin_directory"]
        self.assertRegex(original["volume_uuid"], "^[a-f0-9]{32}$")
        with mock.patch.object(owner, "_volume_uuid", return_value="a" * 32):
            with self.assertRaisesRegex(tx.TransactionError, "identity changed"):
                self.call("status")
        self.root.rename(self.base / "original")
        git(self.base, "clone", "-q", str(self.base / "original"), str(self.root))
        with self.assertRaisesRegex(tx.TransactionError, "identity changed"):
            self.call("status")

    @unittest.skipUnless(sys.platform == "darwin", "numeric macOS boot transition")
    def test_preboot_numeric_grants_and_registration_are_never_rewritten(self):
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/execution", str(worker))
        def numeric(path):
            info = path.stat()
            return [info.st_dev + 7, info.st_ino]

        with mock.patch.object(owner, "_directory", side_effect=numeric):
            self.begin()
            self.allocate()
            self.register(root=worker)
        task = Path(self.task)
        before = task.read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "identity changed"):
            self.call("status")
        with mock.patch.object(owner, "_boot_time", return_value=time.time() + 1):
            self.begin()
            self.allocate()
            self.advance()
            self.receive()
            observed = self.call("discover", project_scope="task", include_foreign=True)
            self.resume(observed["tasks"][0]["owner_sha256"])
            self.register(root=worker)
            (worker / "task/code.txt").write_text("after restart\n")
            prepared = self.call("prepare", slice_id="slice-one")
            self.assertEqual(self.execute(prepared)["status"], "committed")
            self.assertEqual(task.read_bytes(), before)
            with mock.patch.object(owner, "_data_volume", return_value=(0, "f" * 32)):
                with self.assertRaisesRegex(tx.TransactionError, "identity changed"):
                    self.call("status")
            with mock.patch.object(owner, "_boot_time", return_value=0):
                with self.assertRaisesRegex(tx.TransactionError, "identity changed"):
                    self.call("status")

    def test_transfer_rechecks_the_human_checkout_after_reconciliation(self):
        self.begin()
        digest = self.call("status")["owner_sha256"]
        self.receive()
        with mock.patch.object(owner, "_resume_allocations", side_effect=lambda *args: self.advance()):
            with self.assertRaisesRegex(tx.TransactionError, "changed during transfer"):
                self.resume(digest)
        self.assertEqual(self.call("status")["owner_sha256"], digest)

    @unittest.skipUnless(sys.platform == "darwin", "native macOS volume observation")
    def test_no_volume_or_boot_evidence_never_defaults_to_a_match(self):
        with self.assertRaisesRegex(ValueError, "UUID unavailable"):
            owner._volume_uuid(-1)
        owner._boot_time.cache_clear()
        with mock.patch.object(owner, "_darwin_lib") as lib:
            lib.return_value.sysctlbyname.return_value = -1
            with self.assertRaisesRegex(ValueError, "boot time unavailable"):
                owner._boot_time()
        self.assertGreater(owner._boot_time(), 0)
        self.begin()
        info = self.root.stat()
        evidence = Path(self.task), self.root / ".git"
        self.assertTrue(owner._matches_directory(self.root, [info.st_dev, info.st_ino], *evidence))
        self.assertFalse(owner._matches_directory(self.root, [info.st_dev, info.st_ino + 1], *evidence))
        self.assertFalse(owner._matches_directory(self.root, [0, info.st_ino], *evidence))
        with mock.patch.object(owner, "_volume_uuid", side_effect=lambda fd: self._replace_root()):
            with self.assertRaisesRegex(ValueError, "directory changed"):
                owner._directory(self.root)

    def _replace_root(self):
        self.root.rename(self.base / "original")
        self.root.mkdir()
        return "a" * 32

    def test_redirected_or_replaced_directory_and_malformed_pins_are_refused(self):
        self.begin()
        mark = owner._directory(self.root)
        evidence = Path(self.task), self.root / ".git"
        self.assertTrue(owner._matches_directory(self.root, mark, *evidence))
        for value in (None, [], [True, self.root.stat().st_ino], [1, -1], {"inode": 123}):
            self.assertFalse(owner._matches_directory(self.root, value, *evidence))
        redirected = self.base / "alias"
        redirected.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            owner._matches_directory(redirected, mark, *evidence)
        self._replace_root()
        self.assertFalse(owner._matches_directory(self.root, mark, *evidence))
