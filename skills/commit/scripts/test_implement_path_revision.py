"""Real-Git refusal and interruption controls for unprepared path additions."""
from pathlib import Path
import json
import unittest
from unittest import mock

import test_implement_local as fixture

tx = fixture.tx


class PathRevisionTests(unittest.TestCase):
    setUp = fixture.ImplementLocalTests.setUp
    tearDown = fixture.ImplementLocalTests.tearDown
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    call = fixture.ImplementLocalTests.call
    begin = fixture.ImplementLocalTests.begin
    execute = fixture.ImplementLocalTests.execute
    register = fixture.ImplementLocalTests.register

    def test_unprepared_path_extension_preserves_binding_and_git(self):
        self.begin(human=True)
        registered = self.register(human=True)
        path = Path(registered["slice"])
        before = json.loads(path.read_text())
        expected = tx._implement._registration_sha(tx, before)
        (self.root / "task/code.txt").write_text("new code\n")
        (self.root / "task/remove.txt").write_text("necessary alignment\n")
        (self.root / "other/code.txt").write_text("independent\n")
        fixture.git(self.root, "add", "other/code.txt")
        head = fixture.git(self.root, "rev-parse", "HEAD")
        index = tx._index_tree(self.root)
        result = self.register(human=True, paths=["task/code.txt", "task/remove.txt"],
                               expected_registration_sha256=expected)
        after = json.loads(path.read_text())
        self.assertEqual(result["status"], "registered")
        self.assertEqual(fixture.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(tx._index_tree(self.root), index)
        self.assertEqual({k: v for k, v in after.items() if k != "paths"},
                         {k: v for k, v in before.items() if k != "paths"})
        journal = path.with_suffix(".path-revisions") / (expected + ".json")
        self.assertEqual(json.loads(journal.read_text())["before"], before)
        self.assertEqual(json.loads(journal.read_text())["after"], after)
        self.assertEqual(self.register(human=True, paths=after["paths"],
                                       expected_registration_sha256=expected), result)
        prepared = self.call("prepare", slice_id="slice-one")
        self.execute(prepared)
        self.assertEqual(fixture.git(self.root, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"),
                         "task/code.txt\ntask/remove.txt")
        self.assertEqual(fixture.git(self.root, "diff", "--cached", "--name-only"), "other/code.txt")


    def original(self):
        self.begin(human=True)
        path = Path(self.register(human=True)["slice"])
        before = json.loads(path.read_text())
        return path, before, tx._implement._registration_sha(tx, before)

    def extend(self, expected, paths=None):
        return self.register(human=True, paths=paths or ["task/code.txt", "task/remove.txt"],
                             expected_registration_sha256=expected)

    def test_extension_requires_exact_digest_and_retains_all_old_paths(self):
        path, before, expected = self.original()
        reservation = tx._implement._reservation_path(tx, self.root)
        old_reservation = reservation.read_bytes()
        for digest, paths in (("0" * 64, None), (expected, ["task/remove.txt"]),
                              (expected, ["task/code.txt", "other/code.txt"])):
            with self.subTest(digest=digest, paths=paths), self.assertRaises(tx.TransactionError):
                self.extend(digest, paths)
            self.assertEqual(json.loads(path.read_text()), before)
            self.assertEqual(reservation.read_bytes(), old_reservation)
        with self.assertRaisesRegex(tx.TransactionError, "registration cannot change"):
            self.register(human=True, paths=["task/code.txt", "task/remove.txt"])

    def test_extension_refuses_prepared_and_committed_or_noop_records(self):
        path, _, expected = self.original()
        (self.root / "task/code.txt").write_text("changed\n")
        prepared = self.call("prepare", slice_id="slice-one")
        before = path.read_bytes()
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)
        self.assertEqual(path.read_bytes(), before)
        fixture.ImplementLocalTests.execute(self, prepared)
        before = path.read_bytes()
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)
        self.assertEqual(path.read_bytes(), before)

    def test_extension_refuses_changed_head_and_owner(self):
        path, _, expected = self.original()
        owner = self.session
        self.session = "foreign"
        try:
            with self.assertRaises(tx.TransactionError):
                self.extend(expected)
        finally:
            self.session = owner
        fixture.git(self.root, "commit", "--allow-empty", "-qm", "Independent head movement")
        before = path.read_bytes()
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)
        self.assertEqual(path.read_bytes(), before)

    def interrupt_after(self, boundary):
        path, before, expected = self.original()
        write = tx._atomic_json
        calls = []

        def interrupted(destination, value):
            write(destination, value)
            calls.append(destination)
            if len(calls) == boundary:
                raise fixture.DeclaredInterruption()

        with mock.patch.object(tx, "_atomic_json", side_effect=interrupted):
            with self.assertRaises(fixture.DeclaredInterruption):
                self.extend(expected)
        journal = path.with_suffix(".path-revisions") / (expected + ".json")
        self.assertEqual(json.loads(journal.read_text())["before"], before)
        if boundary < 3:
            with self.assertRaisesRegex(tx.TransactionError, "path revision is pending"):
                self.call("prepare", slice_id="slice-one")
            with self.assertRaises(tx.TransactionError):
                self.register(human=True)
        with self.assertRaises(tx.TransactionError):
            self.extend(expected, ["task/code.txt", "task/remove.txt", "task/different.txt"])
        self.extend(expected)
        after = json.loads(path.read_text())
        tx._implement._require_reservation(tx, self.root, path, after)
        self.assertEqual(after["paths"], ["task/code.txt", "task/remove.txt"])
        self.assertEqual(self.call("prepare", slice_id="slice-one")["status"], "noop")
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)

    def test_interruption_after_journal_fences_old_pair(self):
        self.interrupt_after(1)

    def test_interruption_after_reservation_recovers_exact_pair(self):
        self.interrupt_after(2)

    def test_interruption_after_registration_is_idempotent(self):
        self.interrupt_after(3)

    def test_reverse_or_foreign_reservation_cannot_be_recovered(self):
        path, before, expected = self.original()
        reservation = tx._implement._reservation_path(tx, self.root)
        old_reservation = reservation.read_bytes()
        self.extend(expected)
        after = path.read_bytes()
        # Declared private-state fault; the product must refuse, never normalize it.
        reservation.write_bytes(old_reservation)
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)
        self.assertEqual(path.read_bytes(), after)
        self.assertEqual(reservation.read_bytes(), old_reservation)
        foreign = json.loads(old_reservation)
        foreign["slice"] += "-foreign"
        reservation.write_text(json.dumps(foreign))
        with self.assertRaises(tx.TransactionError):
            self.extend(expected)
        self.assertEqual(json.loads(reservation.read_text()), foreign)

    def test_historical_replay_cannot_hide_a_newer_pending_revision(self):
        path, _, original_digest = self.original()
        self.extend(original_digest)
        second = tx._implement._registration_sha(tx, json.loads(path.read_text()))
        expanded = ["task/code.txt", "task/remove.txt", "task/new.txt"]
        write = tx._atomic_json

        def interrupted(destination, value):
            write(destination, value)
            raise fixture.DeclaredInterruption()

        with mock.patch.object(tx, "_atomic_json", side_effect=interrupted):
            with self.assertRaises(fixture.DeclaredInterruption):
                self.extend(second, expanded)
        before = path.read_bytes()
        reservation = tx._implement._reservation_path(tx, self.root)
        reservation_before = reservation.read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "path revision is pending"):
            self.extend(original_digest)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(reservation.read_bytes(), reservation_before)
        self.extend(second, expanded)
        self.assertEqual(json.loads(path.read_text())["paths"], sorted(expanded))


if __name__ == "__main__":
    unittest.main()
