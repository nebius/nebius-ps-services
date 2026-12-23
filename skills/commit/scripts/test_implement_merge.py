"""Real-Git project preservation tests for the canonical Implement merge owner."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import commit_transaction as tx
import test_implement_local as local_tests

DeclaredInterruption = local_tests.DeclaredInterruption
git = local_tests.git


class MergeModuleLoadingTests(unittest.TestCase):
    def test_file_loaded_transaction_resolves_its_own_merge_module(self):
        code = """
import importlib.util
from pathlib import Path
import sys
import types
path = Path(sys.argv[1])
if sys.argv[2] == 'ambient':
    unrelated = types.ModuleType('implement_merge')
    unrelated.__file__ = '/unrelated/implement_merge.py'
    sys.modules['implement_merge'] = unrelated
spec = importlib.util.spec_from_file_location('release_commit_owner', path)
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)
assert Path(owner._implement.implement_merge.__file__) == path.with_name('implement_merge.py')
"""
        with tempfile.TemporaryDirectory() as directory:
            for mode in ('absent', 'ambient'):
                with self.subTest(mode=mode):
                    result = subprocess.run(
                        [sys.executable, '-I', '-B', '-c', code,
                         str(Path(tx.__file__).resolve()), mode],
                        cwd=directory, capture_output=True, text=True, timeout=20,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)


class ScopedMergeTests(unittest.TestCase):
    setUp = local_tests.ImplementLocalTests.setUp
    tearDown = local_tests.ImplementLocalTests.tearDown
    issue_receipt = local_tests.ImplementLocalTests.issue_receipt
    call = local_tests.ImplementLocalTests.call
    begin = local_tests.ImplementLocalTests.begin
    register = local_tests.ImplementLocalTests.register
    execute = local_tests.ImplementLocalTests.execute
    allocate = local_tests.ImplementLocalTests.allocate

    def branches(self, *, conflict=False, incoming_edit=None, candidate_edit=None, paths=None,
                 begin_task=True, slice_id="slice-one"):
        if begin_task:
            self.begin()
        incoming = self.base / "incoming"
        candidate = self.base / "candidate"
        git(self.root, "worktree", "add", "-qb", "feature/incoming", str(incoming))
        git(self.root, "worktree", "add", "-qb", "feature/candidate", str(candidate))
        (incoming / "task/code.txt").write_text("incoming\n")
        (incoming / "other/code.txt").write_text("incoming unrelated\n")
        (incoming / "other/new.txt").write_text("incoming only\n")
        if incoming_edit:
            incoming_edit(incoming)
        git(incoming, "add", "-A")
        git(incoming, "commit", "-qm", "mixed incoming history")
        parent = git(incoming, "rev-parse", "HEAD")
        (candidate / "other/code.txt").write_text("destination unrelated\n")
        (candidate / "other/run").write_text("destination executable\n")
        (candidate / "other/run").chmod(0o755)
        (candidate / "other/link").symlink_to("code.txt")
        if conflict:
            (candidate / "task/code.txt").write_text("destination\n")
        if candidate_edit:
            candidate_edit(candidate)
        git(candidate, "add", "-A")
        git(candidate, "commit", "-qm", "destination history")
        self.initial = git(candidate, "rev-parse", "HEAD")
        self.parent = parent
        registered = self.register(root=candidate, merge_parent=parent, paths=paths, slice_id=slice_id)
        self.slice = Path(registered["slice"])
        self.candidate = candidate
        self.human_index = (self.root / ".git/index").read_bytes()
        return candidate

    def outside(self):
        root = self.candidate / "other"
        return {
            str(path.relative_to(root)): (
                path.readlink() if path.is_symlink() else path.read_bytes(),
                path.lstat().st_mode, path.lstat().st_ino, path.lstat().st_mtime_ns,
            )
            for path in root.iterdir()
        }

    def test_mixed_history_preserves_outside_project_and_exact_parents(self):
        candidate = self.branches()
        before = self.outside()
        merged = self.call("merge", slice_id="slice-one")
        self.assertEqual(self.outside(), before)
        self.assertEqual(merged["status"], "merged-uncommitted")
        self.assertEqual((candidate / "task/code.txt").read_text(), "incoming\n")
        result = self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(result["status"], "committed")
        self.assertEqual(self.outside(), before)
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [self.initial, self.parent])
        self.assertEqual(git(candidate, "status", "--porcelain"), "")
        self.assertEqual((self.root / "task/code.txt").read_text(), "base\n")
        self.assertEqual((self.root / ".git/index").read_bytes(), self.human_index)

    def test_preparatory_merge_then_finite_repair_same_worktree(self):
        self.begin()
        parent_task = self.task
        initial_child = self.allocate(slices=["history-one"])["task"]
        self.task = initial_child
        candidate = self.branches(begin_task=False, slice_id="history-one")
        initial_slice = self.slice
        outside = self.outside()
        human_head = git(self.root, "rev-parse", "HEAD")
        reservation = tx._implement._reservation_path(tx, candidate)
        repair_path = candidate / "task/remove.txt"
        preimage = (repair_path.read_bytes(), repair_path.stat().st_mode)

        def files():
            return {
                str(path.relative_to(candidate)): (
                    path.readlink() if path.is_symlink() else path.read_bytes(),
                    path.lstat().st_mode,
                )
                for path in candidate.rglob("*")
                if path.name != ".git" and (path.is_file() or path.is_symlink())
            }

        self.assertEqual(self.call("merge", slice_id="history-one")["status"], "merged-uncommitted")
        journal_path = tx._implement.implement_merge._journal(initial_slice)
        journal_bytes = journal_path.read_bytes()
        journal = json.loads(journal_bytes)
        merged_files = files()
        repair_path.write_bytes(b"required acceptance repair\n")
        repair_path.chmod(0o755)
        postimage = (repair_path.read_bytes(), repair_path.stat().st_mode)
        final_files = files()
        registration = initial_slice.read_bytes()
        index = tx._implement._index_sha(tx, candidate)
        reserved = reservation.read_bytes()

        with self.assertRaisesRegex(tx.TransactionError, "unselected merge remainder changed"):
            self.call("prepare", slice_id="history-one")
        with self.assertRaisesRegex(tx.TransactionError, "Git operation in progress.*MERGE_HEAD"):
            self.register(
                root=candidate, slice_id="history-one", merge_parent=self.parent,
                paths=["task/code.txt", "task/remove.txt"],
                expected_registration_sha256=tx._implement._registration_sha(tx, json.loads(registration)),
            )
        self.assertEqual(git(candidate, "rev-parse", "HEAD"), self.initial)
        self.assertEqual(tx._implement._index_sha(tx, candidate), index)
        self.assertEqual(initial_slice.read_bytes(), registration)
        self.assertEqual(journal_path.read_bytes(), journal_bytes)
        self.assertEqual(reservation.read_bytes(), reserved)
        self.assertEqual(files(), final_files)

        repair_path.write_bytes(preimage[0])
        repair_path.chmod(preimage[1])
        self.assertEqual(files(), merged_files)
        self.assertEqual(tx._implement._remainder(tx, candidate, ["task/code.txt"]), journal["remainder"])

        hook_log = self.base / "pre-commit.jsonl"
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text(
            "#!/usr/bin/env python3\n"
            "import json, subprocess\n"
            "def git(*args):\n"
            "    return subprocess.check_output(['git', *args], text=True).strip()\n"
            f"with open({str(hook_log)!r}, 'a') as log:\n"
            "    log.write(json.dumps({'head': git('rev-parse', 'HEAD'), "
            "'tree': git('write-tree')}) + '\\n')\n"
        )
        hook.chmod(0o755)
        prepared = self.call("prepare", slice_id="history-one")
        history = self.call("execute", slice_id="history-one", token=prepared["token"],
                            reviewed_tree=prepared["candidate_tree"],
                            message="Prepare scoped merge history before acceptance repair")
        self.assertEqual(history["status"], "committed")
        history_head = git(candidate, "rev-parse", "HEAD")
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [self.initial, self.parent])
        self.assertEqual(git(candidate, "rev-parse", "HEAD^{tree}"), prepared["candidate_tree"])
        self.assertEqual(files(), merged_files)
        self.assertEqual(self.outside(), outside)
        self.assertFalse(reservation.exists())
        terminal_registration = initial_slice.read_bytes()
        self.assertEqual(json.loads(terminal_registration)["state"], "COMMITTED")

        self.task = parent_task
        with self.assertRaisesRegex(tx.TransactionError, "allocation.*closure"):
            self.call("close")
        repair_child = self.allocate(plan="d" * 64, slices=["repair-one"])["task"]
        self.assertNotEqual(repair_child, initial_child)
        self.task = repair_child
        repair_slice = Path(self.register(root=candidate, paths=["task/remove.txt"],
                                          slice_id="repair-one")["slice"])
        repair_record = json.loads(repair_slice.read_text())
        self.assertEqual(repair_record["identity"]["head"], history_head)
        self.assertEqual(repair_record["paths"], ["task/remove.txt"])
        self.assertEqual(repair_record["merge_parents"], [])
        new_reservation = reservation.read_bytes()
        self.assertNotEqual(new_reservation, reserved)
        self.task = initial_child
        self.assertEqual(self.call("prepare", slice_id="history-one"), history)
        self.assertEqual(self.execute(prepared, slice_id="history-one"), history)
        self.assertEqual(reservation.read_bytes(), new_reservation)
        self.assertEqual(initial_slice.read_bytes(), terminal_registration)
        self.assertEqual(journal_path.read_bytes(), journal_bytes)

        self.task = repair_child
        repair_path.write_bytes(postimage[0])
        repair_path.chmod(postimage[1])
        self.assertEqual(files(), final_files)
        repair_prepared = self.call("prepare", slice_id="repair-one")
        result = self.execute(repair_prepared, slice_id="repair-one")
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [history_head])
        self.assertEqual(git(candidate, "rev-parse", "HEAD^{tree}"), repair_prepared["candidate_tree"])
        self.assertEqual(files(), final_files)
        self.assertEqual(self.outside(), outside)
        self.assertEqual(git(candidate, "status", "--porcelain"), "")
        self.assertFalse(reservation.exists())
        self.assertEqual(initial_slice.read_bytes(), terminal_registration)
        self.assertEqual(json.loads(repair_slice.read_text())["state"], "COMMITTED")
        self.assertEqual([json.loads(line) for line in hook_log.read_text().splitlines()], [
            {"head": self.initial, "tree": prepared["candidate_tree"]},
            {"head": history_head, "tree": repair_prepared["candidate_tree"]},
        ])
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), human_head)
        self.assertEqual((self.root / ".git/index").read_bytes(), self.human_index)
        self.assertEqual((self.root / "task/remove.txt").read_bytes(), preimage[0])

        self.task = parent_task
        with self.assertRaisesRegex(tx.TransactionError, "allocation.*closure"):
            self.call("close")
        for child in (initial_child, repair_child):
            self.task = child
            self.assertEqual(self.call("close")["status"], "closed")
            self.task = parent_task
            if child == initial_child:
                with self.assertRaisesRegex(tx.TransactionError, "allocation.*closure"):
                    self.call("close")
        self.assertEqual(self.call("close")["status"], "closed")

    def test_stale_ordinary_registration_then_distinct_current_base_integration(self):
        self.begin()
        parent_task = self.task
        history_child = self.allocate(slices=["stale-history"])["task"]
        self.task = history_child
        stale = self.base / "stale"
        current = self.base / "current"
        git(self.root, "worktree", "add", "-qb", "feature/stale", str(stale))
        original_head = git(stale, "rev-parse", "HEAD")
        old_slice = Path(self.register(root=stale, slice_id="stale-history")["slice"])
        original_record = json.loads(old_slice.read_text())
        self.assertEqual(original_record["merge_parents"], [])
        original_registration = tx._implement._registration_sha(tx, original_record)
        old_reservation = tx._implement._reservation_path(tx, stale)
        reserved = old_reservation.read_bytes()
        (stale / "task/code.txt").write_text("accepted contribution\n")

        git(self.root, "worktree", "add", "-qb", "feature/current", str(current))
        (current / "task/prerequisite.txt").write_text("current prerequisite\n")
        (current / "other/code.txt").write_text("current outside-project content\n")
        git(current, "add", "-A")
        git(current, "commit", "-qm", "current prerequisites")
        current_head = git(current, "rev-parse", "HEAD")
        (self.root / "other/code.txt").write_text("human staged intent\n")
        git(self.root, "add", "-A")
        human_index = (self.root / ".git/index").read_bytes()
        old_index = tx._implement._index_sha(tx, stale)
        old_remainder = tx._implement._remainder(tx, stale, ["task/code.txt"])
        registration_bytes = old_slice.read_bytes()

        for correction in (None, original_registration):
            with self.subTest(correction=correction is not None):
                with self.assertRaisesRegex(tx.TransactionError, "registration.*(change|preserve)|preserve the registration"):
                    self.register(root=stale, slice_id="stale-history", merge_parent=current_head,
                                  expected_registration_sha256=correction)
                self.assertEqual(old_slice.read_bytes(), registration_bytes)
                self.assertEqual(old_reservation.read_bytes(), reserved)
                self.assertEqual(tx._implement._index_sha(tx, stale), old_index)
                self.assertEqual(tx._implement._remainder(tx, stale, ["task/code.txt"]), old_remainder)
                self.assertEqual(git(stale, "rev-parse", "HEAD"), original_head)
                self.assertEqual(git(stale, "status", "--porcelain"), "M task/code.txt")

        hook_log = self.base / "ordinary-hooks.jsonl"
        fail_hook = self.base / "fail-hook"
        fail_hook.touch()
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text(
            "#!/usr/bin/env python3\n"
            "import json, pathlib, subprocess, sys\n"
            "def git(*args):\n"
            "    return subprocess.check_output(['git', *args], text=True).strip()\n"
            f"failed = pathlib.Path({str(fail_hook)!r}).exists()\n"
            f"with open({str(hook_log)!r}, 'a') as log:\n"
            "    log.write(json.dumps({'head': git('rev-parse', 'HEAD'), "
            "'tree': git('write-tree'), 'failed': failed}) + '\\n')\n"
            "sys.exit(1 if failed else 0)\n"
        )
        hook.chmod(0o755)
        prepared = self.call("prepare", slice_id="stale-history")
        with self.assertRaisesRegex(tx.TransactionError, "normal-hook.*without a commit"):
            self.execute(prepared, slice_id="stale-history")
        self.assertEqual(git(stale, "rev-parse", "HEAD"), original_head)
        self.assertEqual(old_reservation.read_bytes(), reserved)
        failed_record = old_slice.read_bytes()
        failed_index = tx._implement._index_sha(tx, stale)
        (stale / "other/code.txt").write_text("unknown remainder drift\n")
        with self.assertRaisesRegex(tx.TransactionError, "unselected remainder changed"):
            self.call("prepare", slice_id="stale-history")
        self.assertEqual(old_slice.read_bytes(), failed_record)
        self.assertEqual(tx._implement._index_sha(tx, stale), failed_index)
        self.assertEqual(git(stale, "rev-parse", "HEAD"), original_head)
        (stale / "other/code.txt").write_text("original\n")
        self.assertEqual(tx._implement._remainder(tx, stale, ["task/code.txt"]), old_remainder)
        fail_hook.unlink()

        prepared = self.call("prepare", slice_id="stale-history")
        history = self.call("execute", slice_id="stale-history", token=prepared["token"],
                            reviewed_tree=prepared["candidate_tree"],
                            message="Preserve registered contribution; acceptance pending")
        history_head = git(stale, "rev-parse", "HEAD")
        self.assertEqual(history["status"], "committed")
        self.assertEqual(git(stale, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [original_head])
        self.assertFalse((stale / "task/prerequisite.txt").exists())
        self.assertFalse(old_reservation.exists())
        terminal = old_slice.read_bytes()
        self.assertEqual(tx._implement._registration_sha(tx, json.loads(terminal)), original_registration)
        self.assertEqual(git(current, "rev-parse", "HEAD"), current_head)

        self.task = parent_task
        integration_child = self.allocate(plan="d" * 64, slices=["current-integration"])["task"]
        self.assertNotEqual(integration_child, history_child)
        self.task = integration_child
        candidate = self.base / "current-candidate"
        git(self.root, "worktree", "add", "-qb", "feature/current-candidate", str(candidate), current_head)
        integration_slice = Path(self.register(root=candidate, slice_id="current-integration",
                                              merge_parent=history_head)["slice"])
        new_record = json.loads(integration_slice.read_text())
        self.assertEqual(new_record["identity"]["head"], current_head)
        self.assertEqual(new_record["merge_parents"], [history_head])
        new_reservation = tx._implement._reservation_path(tx, candidate)
        new_reserved = new_reservation.read_bytes()
        self.task = history_child
        self.assertEqual(self.call("prepare", slice_id="stale-history"), history)
        self.assertEqual(self.execute(prepared, slice_id="stale-history"), history)
        self.assertEqual(old_slice.read_bytes(), terminal)
        self.assertEqual(new_reservation.read_bytes(), new_reserved)
        self.assertEqual(git(stale, "rev-parse", "HEAD"), history_head)

        self.task = integration_child
        self.assertEqual(self.call("merge", slice_id="current-integration")["status"], "merged-uncommitted")
        self.assertEqual((candidate / "task/code.txt").read_text(), "accepted contribution\n")
        self.assertEqual((candidate / "task/prerequisite.txt").read_text(), "current prerequisite\n")
        self.assertEqual((candidate / "other/code.txt").read_text(), "current outside-project content\n")
        combined = self.call("prepare", slice_id="current-integration")
        result = self.execute(combined, slice_id="current-integration")
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [current_head, history_head])
        self.assertEqual(git(candidate, "rev-parse", "HEAD^{tree}"), combined["candidate_tree"])
        self.assertEqual(git(candidate, "diff", current_head, "HEAD", "--", "other"), "")
        self.assertEqual(git(candidate, "status", "--porcelain"), "")
        self.assertFalse(new_reservation.exists())
        self.assertEqual(old_slice.read_bytes(), terminal)
        self.assertEqual((self.root / ".git/index").read_bytes(), human_index)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), original_head)
        self.assertEqual([json.loads(line) for line in hook_log.read_text().splitlines()], [
            {"head": original_head, "tree": prepared["candidate_tree"], "failed": True},
            {"head": original_head, "tree": prepared["candidate_tree"], "failed": False},
            {"head": current_head, "tree": combined["candidate_tree"], "failed": False},
        ])
        for child in (history_child, integration_child):
            self.task = child
            self.assertEqual(self.call("close")["status"], "closed")
        self.task = parent_task
        self.assertEqual(self.call("close")["status"], "closed")

    def test_project_conflict_keeps_native_stages_and_preserved_remainder(self):
        candidate = self.branches(conflict=True)
        before = self.outside()
        self.assertEqual(self.call("merge", slice_id="slice-one")["status"], "conflicts")
        self.assertEqual(self.outside(), before)
        self.assertEqual(len(git(candidate, "ls-files", "--unmerged").splitlines()), 3)
        with self.assertRaises(tx.TransactionError):
            self.call("prepare", slice_id="slice-one")
        (candidate / "task/code.txt").write_text("reviewed reconciliation\n")
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(self.outside(), before)
        self.assertEqual(git(candidate, "rev-list", "--parents", "-n", "1", "HEAD").split()[1:],
                         [self.initial, self.parent])

    def test_unselected_project_change_fails_before_candidate_effects(self):
        candidate = self.branches(incoming_edit=lambda root: (root / "task/remove.txt").write_text("changed\n"))
        before = (self.outside(), (candidate / "task/code.txt").read_bytes(),
                  tx._implement._index_sha(tx, candidate))
        with self.assertRaisesRegex(tx.TransactionError, "outside the exact reviewed scope"):
            self.call("merge", slice_id="slice-one")
        self.assertEqual(before, (self.outside(), (candidate / "task/code.txt").read_bytes(),
                                 tx._implement._index_sha(tx, candidate)))
        self.assertFalse(tx._git_state_path(candidate, "MERGE_HEAD").exists())
        self.assertEqual(git(candidate, "rev-parse", "HEAD"), self.initial)

    def test_outside_deletion_and_project_deletion_are_distinct(self):
        def incoming_edit(root):
            (root / "other/code.txt").unlink()
            (root / "task/remove.txt").unlink()
        candidate = self.branches(incoming_edit=incoming_edit, paths=["task/code.txt", "task/remove.txt"])
        before = self.outside()
        self.call("merge", slice_id="slice-one")
        self.assertEqual(self.outside(), before)
        self.assertFalse((candidate / "task/remove.txt").exists())
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(self.outside(), before)

    def test_dirty_candidate_is_not_adopted(self):
        candidate = self.branches()
        (candidate / "task/code.txt").write_text("concurrent work\n")
        index = tx._implement._index_sha(tx, candidate)
        with self.assertRaisesRegex(tx.TransactionError, "clean owned candidate"):
            self.call("merge", slice_id="slice-one")
        self.assertEqual((candidate / "task/code.txt").read_text(), "concurrent work\n")
        self.assertEqual(tx._implement._index_sha(tx, candidate), index)
        self.assertFalse(tx._git_state_path(candidate, "MERGE_HEAD").exists())

    def interrupt_after(self, predicate):
        original = tx._run_git
        fired = False
        def execute(root, arguments, **kwargs):
            nonlocal fired
            result = original(root, arguments, **kwargs)
            if not fired and root == self.candidate and kwargs.get("env") is None and predicate(arguments):
                fired = True
                raise DeclaredInterruption()
            return result
        with mock.patch.object(tx, "_run_git", side_effect=execute):
            with self.assertRaises(DeclaredInterruption):
                self.call("merge", slice_id="slice-one")
        self.assertTrue(fired)

    def test_initialization_interruption_fences_prepare_and_replays(self):
        candidate = self.branches()
        before = self.outside()
        self.interrupt_after(lambda args: args[0] == "merge")
        with self.assertRaisesRegex(tx.TransactionError, "incomplete"):
            self.call("prepare", slice_id="slice-one")
        self.assertEqual((candidate / "task/code.txt").read_text(), "base\n")
        self.call("merge", slice_id="slice-one")
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(self.outside(), before)

    def test_tree_application_interruption_reconciles_without_rewriting_files(self):
        candidate = self.branches()
        before = self.outside()
        self.interrupt_after(lambda args: args[:3] == ("read-tree", "-m", "-u"))
        target = candidate / "task/code.txt"
        identity = (target.stat().st_ino, target.stat().st_mtime_ns)
        with self.assertRaisesRegex(tx.TransactionError, "incomplete"):
            self.call("prepare", slice_id="slice-one")
        self.call("merge", slice_id="slice-one")
        self.assertEqual((target.stat().st_ino, target.stat().st_mtime_ns), identity)
        self.assertEqual(self.outside(), before)

    def test_conflict_publication_interruption_reconciles_original_stages(self):
        candidate = self.branches(conflict=True)
        self.interrupt_after(lambda args: args[0] == "update-index")
        index = tx._implement._index_sha(tx, candidate)
        self.assertEqual(self.call("merge", slice_id="slice-one")["status"], "conflicts")
        self.assertEqual(tx._implement._index_sha(tx, candidate), index)
        (candidate / "task/code.txt").write_text("resolved\n")
        self.execute(self.call("prepare", slice_id="slice-one"))

    def test_changed_partial_application_is_preserved_and_refused(self):
        candidate = self.branches()
        self.interrupt_after(lambda args: args[:3] == ("read-tree", "-m", "-u"))
        (candidate / "task/code.txt").write_text("new concurrent work\n")
        with self.assertRaisesRegex(tx.TransactionError, "uncertain or changed"):
            self.call("merge", slice_id="slice-one")
        self.assertEqual((candidate / "task/code.txt").read_text(), "new concurrent work\n")

    def test_changed_outside_remainder_is_never_absorbed(self):
        candidate = self.branches()
        self.call("merge", slice_id="slice-one")
        (candidate / "other/code.txt").write_text("concurrent outside edit\n")
        with self.assertRaisesRegex(tx.TransactionError, "remainder changed"):
            self.call("prepare", slice_id="slice-one")
        self.assertEqual((candidate / "other/code.txt").read_text(), "concurrent outside edit\n")

    def test_plan_tree_cannot_expand_application_scope(self):
        candidate = self.branches()
        self.interrupt_after(lambda args: args[0] == "merge")
        journal = self.slice.with_suffix(".merge") / "plan.json"
        plan = json.loads(journal.read_text())
        plan["tree"] = git(candidate, "rev-parse", self.parent + "^{tree}")
        journal.write_text(json.dumps(plan))
        before = self.outside()
        with self.assertRaisesRegex(tx.TransactionError, "scoped projection"):
            self.call("merge", slice_id="slice-one")
        self.assertEqual(self.outside(), before)
        self.assertEqual((candidate / "task/code.txt").read_text(), "base\n")

    def test_untracked_ignored_file_is_not_overwritten(self):
        def incoming_edit(root):
            (root / "task/new.txt").write_text("incoming\n")
        def candidate_edit(root):
            (root / ".gitignore").write_text("task/new.txt\n")
        candidate = self.branches(incoming_edit=incoming_edit, candidate_edit=candidate_edit,
                                  paths=["task/code.txt", "task/new.txt"])
        (candidate / "task/new.txt").write_text("private ignored work\n")
        with self.assertRaises(tx.TransactionError):
            self.call("merge", slice_id="slice-one")
        self.assertEqual((candidate / "task/new.txt").read_text(), "private ignored work\n")
        self.assertEqual(git(candidate, "rev-parse", "HEAD"), self.initial)
        self.assertFalse(tx._git_state_path(candidate, "MERGE_HEAD").exists())

    def test_ignored_collision_arriving_after_initialization_is_preserved(self):
        def incoming_edit(root):
            (root / "task/new.txt").write_text("incoming\n")
        def candidate_edit(root):
            (root / ".gitignore").write_text("task/new.txt\n")
        candidate = self.branches(incoming_edit=incoming_edit, candidate_edit=candidate_edit,
                                  paths=["task/code.txt", "task/new.txt"])
        self.interrupt_after(lambda args: args[0] == "merge")
        (candidate / "task/new.txt").write_text("arrived during interruption\n")
        with self.assertRaisesRegex(tx.TransactionError, "ignored files collide"):
            self.call("merge", slice_id="slice-one")
        self.assertEqual((candidate / "task/new.txt").read_text(), "arrived during interruption\n")
        self.assertEqual((candidate / "task/code.txt").read_text(), "base\n")

    def test_unrelated_ignored_file_remains_untouched(self):
        candidate = self.branches(candidate_edit=lambda root: (root / ".gitignore").write_text("private-local\n"))
        target = candidate / "private-local"
        target.write_text("unrelated local data\n")
        identity = (target.stat().st_ino, target.stat().st_mtime_ns)
        self.call("merge", slice_id="slice-one")
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(target.read_text(), "unrelated local data\n")
        self.assertEqual((target.stat().st_ino, target.stat().st_mtime_ns), identity)

    def stop_after_journal(self, phase):
        original = tx._atomic_json
        def publish(path, value):
            original(path, value)
            if path == self.slice.with_suffix(".merge") / "plan.json" and value.get("phase") == phase:
                raise DeclaredInterruption()
        with mock.patch.object(tx, "_atomic_json", side_effect=publish):
            with self.assertRaises(DeclaredInterruption):
                self.call("merge", slice_id="slice-one")

    def journal_replay(self, phase):
        self.branches()
        before = self.outside()
        self.stop_after_journal(phase)
        if phase != "complete":
            with self.assertRaisesRegex(tx.TransactionError, "incomplete"):
                self.call("prepare", slice_id="slice-one")
        self.call("merge", slice_id="slice-one")
        self.execute(self.call("prepare", slice_id="slice-one"))
        self.assertEqual(self.outside(), before)

    def test_planned_journal_replays(self):
        self.journal_replay("planned")

    def test_initialized_journal_replays(self):
        self.journal_replay("initialized")

    def test_applied_journal_replays(self):
        self.journal_replay("tree-applied")

    def test_complete_journal_replays(self):
        self.journal_replay("complete")

    def test_planned_merge_freezes_registration_manifest(self):
        candidate = self.branches()
        self.stop_after_journal("planned")
        record = json.loads(self.slice.read_text())
        original = self.slice.read_bytes()
        with self.assertRaisesRegex(tx.TransactionError, "merge planning freezes"):
            self.register(root=candidate, merge_parent=self.parent, paths=["task/code.txt", "task/remove.txt"],
                          expected_registration_sha256=tx._implement._registration_sha(tx, record))
        self.assertEqual(self.slice.read_bytes(), original)
        self.call("merge", slice_id="slice-one")


if __name__ == "__main__":
    unittest.main()
