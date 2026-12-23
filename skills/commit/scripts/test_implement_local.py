"""Real-Git preservation and authority tests for private Implement commits."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import commit_transaction as tx

spec = importlib.util.spec_from_file_location("implement_test_intent", Path(__file__).parents[1] / "assets/hooks/commit_intent.py")
intent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(intent)


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, stderr=subprocess.PIPE).decode().strip()


class DeclaredInterruption(BaseException):
    """Fixture-only process-stop boundary that bypasses ordinary error cleanup."""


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
        self.handoff_head = git(self.root, "rev-parse", "HEAD")
        self.session = "fixture-root"
        self.receipt = self.issue_receipt(self.session)
        self.task = None

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def issue_receipt(self, session, *, turn=None):
        intent.evaluate({"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                         "session_id": session, "turn_id": turn or session, "agent_type": "root",
                         "prompt": "Implement the accepted isolated local-commit recovery plan."})
        path = tx.expected_authorization_path(self.root, session).with_name("intent.json")
        return tx._digest_bytes(tx._stable_json(json.loads(path.read_text())))

    def call(self, action, **options):
        if action == "resume":
            options.setdefault("expected_origin_ref", "refs/heads/feature/human")
            options.setdefault("expected_origin_head", self.handoff_head)
        argv = ["implement-" + action, "--origin-root", str(self.root), "--session-id", self.session]
        if action not in {"begin", "discover"}:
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

    def test_discovery_absent_store_has_no_creation_effect(self):
        private = tx._transaction_root(tx._common_dir(self.root)) / "implement"
        self.assertFalse(private.exists())
        self.assertEqual(self.call("discover", project_scope="task")["status"], "none")
        self.assertFalse(private.exists())

    def test_discovery_uses_current_owner_and_preserves_records(self):
        self.begin()
        task = Path(self.task)
        owner = task.with_suffix(".owner.json")
        before = {p: p.read_bytes() for p in (task, owner)}
        observed = self.call("discover", project_scope="task")
        self.assertEqual(observed["status"], "found")
        self.assertEqual(observed["tasks"][0]["owner_session_sha256"], tx._digest_text(self.session))
        self.session = "receiving-session"
        self.assertEqual(self.call("discover", project_scope="task")["tasks"], [])
        foreign = self.call("discover", project_scope="task", include_foreign=True)
        self.assertEqual(foreign["tasks"], observed["tasks"])
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.receipt = self.issue_receipt(self.session)
        self.call("resume", intent_sha256=self.receipt,
                  expected_owner_sha256=foreign["tasks"][0]["owner_sha256"], quiescence_verified=True)
        current = self.call("discover", project_scope="task")
        self.assertEqual(current["status"], "found")
        self.assertEqual(current["tasks"][0]["task"], str(task))
        self.assertEqual(self.call("status")["owner_session_sha256"], tx._digest_text(self.session))
        self.session = "fixture-root"
        self.assertEqual(self.call("discover", project_scope="task")["status"], "none")

    def test_discovery_does_not_infer_project_from_prefix_or_root(self):
        self.begin()
        self.assertEqual(self.call("discover", project_scope="task-neighbor")["status"], "none")
        for scope in ("task/nested", "."):
            result = self.call("discover", project_scope=scope)
            self.assertEqual(result["status"], "ambiguous")
            self.assertEqual(result["tasks"][0]["scope_match"], "requires_checkpoint")
        for scope in ("../task", "/task", "task/*"):
            with self.assertRaises(tx.TransactionError):
                self.call("discover", project_scope=scope)

    def test_discovery_distinguishes_multiple_tasks_from_child_allocations(self):
        self.begin()
        self.allocate()
        self.assertEqual(len(self.call("discover", project_scope="task")["tasks"]), 1)
        self.receipt = self.issue_receipt(self.session, turn="different-task")
        self.begin()
        observed = self.call("discover", project_scope="task")
        self.assertEqual(observed["status"], "ambiguous")
        self.assertEqual(len(observed["tasks"]), 2)

    def test_discovery_omits_closed_tasks_and_rejects_unsafe_or_unbounded_inputs(self):
        self.begin()
        self.call("close")
        self.assertEqual(self.call("discover", project_scope="task")["status"], "none")
        with mock.patch.object(tx._implement, "MAX_DISCOVERY_ENTRIES", 0):
            with self.assertRaisesRegex(tx.TransactionError, "finite record bound"):
                self.call("discover", project_scope="task")
        owner = Path(self.task).with_suffix(".owner.json")
        real = self.base / "saved-owner.json"
        owner.rename(real)
        owner.symlink_to(real)
        with self.assertRaises(tx.TransactionError):
            self.call("discover", project_scope="task", include_foreign=True)

    def test_discovery_rejects_redirected_session_directory(self):
        self.begin()
        directory = Path(self.task).parent
        real = self.base / "saved-session"
        directory.rename(real)
        directory.symlink_to(real, target_is_directory=True)
        with self.assertRaises((tx.TransactionError, ValueError)):
            self.call("discover", project_scope="task", include_foreign=True)

    def register(self, root=None, paths=None, slice_id="slice-one", human=False, merge_parent=None,
                 expected_registration_sha256=None):
        root = root or self.root
        manifest = self.base / (slice_id + ".paths.json")
        manifest.write_text(json.dumps({"paths": sorted(paths or ["task/code.txt"])}))
        manifest.chmod(0o600)
        return self.call("register", worktree=root, paths=manifest,
                         expected_head=git(root, "rev-parse", "HEAD"), slice_id=slice_id,
                         human_capture=human, merge_parent=merge_parent,
                         expected_registration_sha256=expected_registration_sha256)


    def execute(self, prepared, slice_id="slice-one"):
        return self.call("execute", slice_id=slice_id, token=prepared["token"],
                         reviewed_tree=prepared["candidate_tree"], message="Apply accepted slice")

    def allocate(self, *, plan="c" * 64, slices=None, scopes=None, **overrides):
        options = dict(intent_sha256=self.receipt, plan_sha256=plan,
                       expected_task_sha256=tx._digest_bytes(tx._stable_json(json.loads(Path(self.task).read_text()))),
                       expected_owner_sha256=tx._digest_bytes(tx._stable_json(json.loads(Path(self.task).with_suffix(".owner.json").read_text()))),
                       project_scope=scopes or ["task"], allow_slice=slices or ["followup-one"])
        options.update(overrides)
        return self.call("allocate", **options)

    def test_finite_followup_after_closed_same_turn_supplement(self):
        self.begin()
        parent = self.task
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/slice", str(worker))
        (worker / "task/code.txt").write_text("first\n")
        self.register(root=worker)
        self.execute(self.call("prepare", slice_id="slice-one"))
        owner = self.call("status")["owner_sha256"]
        self.receipt = self.issue_receipt(self.session, turn="continued-work")
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=owner,
                  quiescence_verified=True)
        supplement = self.call("begin", intent_sha256=self.receipt, plan_sha256="b" * 64,
                               project_scope="task", allow_slice="supplement")
        self.task = supplement["task"]
        self.call("close")
        preserved = {path: Path(path).read_bytes() for path in (
            parent, supplement["task"], str(Path(supplement["task"]).with_suffix(".owner.json")))}
        self.task = parent
        heads = (git(self.root, "rev-parse", "HEAD"), git(worker, "rev-parse", "HEAD"))
        with self.assertRaisesRegex(tx.TransactionError, "already allocated"):
            self.allocate(slices=["slice-one"])
        allocation = self.allocate()
        self.assertEqual(heads, (git(self.root, "rev-parse", "HEAD"), git(worker, "rev-parse", "HEAD")))
        self.assertEqual(self.allocate(), allocation)
        for path, value in preserved.items():
            self.assertEqual(Path(path).read_bytes(), value)
        self.task = allocation["task"]
        (worker / "task/code.txt").write_text("followup\n")
        self.register(root=worker, slice_id="followup-one")
        prepared = self.call("prepare", slice_id="followup-one")
        result = self.execute(prepared, slice_id="followup-one")
        self.assertEqual(result["status"], "committed")
        self.assertEqual(self.execute(prepared, slice_id="followup-one"), result)
        self.assertEqual(git(worker, "rev-list", "--count", "HEAD"), "3")
        self.task = parent
        with self.assertRaisesRegex(tx.TransactionError, "allocation.*closure"):
            self.call("close")
        self.task = allocation["task"]
        self.call("close")
        self.task = parent
        self.assertEqual(self.allocate()["status"], "closed")
        self.call("close")

    def test_allocations_are_finite_contained_and_immutable(self):
        self.begin()
        parent = Path(self.task).read_bytes()
        first = self.allocate()
        second = self.allocate(plan="d" * 64, slices=["followup-two"], scopes=["task/code.txt"])
        self.assertNotEqual(first["task"], second["task"])
        self.assertEqual(Path(self.task).read_bytes(), parent)
        with self.assertRaisesRegex(tx.TransactionError, "cannot change"):
            self.allocate(slices=["changed"])
        for slice_id in ("slice-one", "followup-one"):
            with self.assertRaisesRegex(tx.TransactionError, "already allocated"):
                self.allocate(plan="e" * 64, slices=[slice_id])
        with self.assertRaisesRegex(tx.TransactionError, "scope exceeds"):
            self.allocate(plan="e" * 64, scopes=["task-other"])
        with self.assertRaisesRegex(tx.TransactionError, "finite, sorted and unique"):
            self.allocate(plan="e" * 64, slices=[f"large-{i:04d}" for i in range(4094)])
        with self.assertRaisesRegex(tx.TransactionError, "distinct accepted plan"):
            self.allocate(plan="a" * 64)
        self.task = first["task"]
        with self.assertRaisesRegex(tx.TransactionError, "nested"):
            self.allocate(plan="f" * 64)
        with self.assertRaisesRegex(tx.TransactionError, "human checkout"):
            self.register(slice_id="followup-one", human=True)

    def test_allocation_requires_current_parent_compare_and_set(self):
        self.begin()
        owner = self.call("status")["owner_sha256"]
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=owner,
                  quiescence_verified=True)
        with self.assertRaisesRegex(tx.TransactionError, "owner changed"):
            self.allocate(expected_owner_sha256=owner)
        with self.assertRaisesRegex(tx.TransactionError, "parent task changed"):
            self.allocate(expected_task_sha256="e" * 64)
        with self.assertRaisesRegex(tx.TransactionError, "root receipt"):
            self.allocate(intent_sha256="e" * 64)
        self.receipt = self.issue_receipt(self.session, turn="new-turn")
        with self.assertRaisesRegex(tx.TransactionError, "resume the parent"):
            self.allocate()

    def test_closed_parent_and_missing_published_owner_do_not_reopen(self):
        self.begin()
        parent = self.task
        child = self.allocate()["task"]
        self.task = child
        self.call("close")
        Path(child).with_suffix(".owner.json").unlink()  # Declared corruption, not product recovery.
        self.task = parent
        with self.assertRaisesRegex(tx.TransactionError, "owner record is unavailable"):
            self.allocate()
        self.assertFalse(Path(child).with_suffix(".owner.json").exists())

    def test_closed_parent_refuses_new_allocation(self):
        self.begin()
        self.call("close")
        with self.assertRaisesRegex(tx.TransactionError, "closed"):
            self.allocate()

    def test_interrupted_allocation_only_exact_replay_publishes(self):
        self.begin()
        owner = self.call("status")["owner_sha256"]
        real_atomic = tx._atomic_json

        def stop_before_owner(path, value):
            if path.name == "task.owner.json":
                raise OSError("declared interruption before owner persistence")
            return real_atomic(path, value)

        with mock.patch.object(tx, "_atomic_json", side_effect=stop_before_owner):
            with self.assertRaises(OSError):
                self.allocate()
        target = tx._implement._allocation_path(Path(self.task), "c" * 64)
        self.assertFalse(target.exists())
        with self.assertRaisesRegex(tx.TransactionError, "unfinished allocation"):
            self.call("close")
        with self.assertRaisesRegex(tx.TransactionError, "prior owner and jobs"):
            self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=owner,
                      quiescence_verified=False)
        with self.assertRaisesRegex(tx.TransactionError, "pending allocation cannot change"):
            self.allocate(slices=["changed"])
        result = self.allocate()
        self.assertEqual(result["task"], str(target))
        self.assertTrue(target.with_suffix(".owner.json").is_file())
        self.assertFalse(target.parent.with_name(".pending-" + "c" * 64).exists())
        self.assertEqual(self.allocate(), result)

    def test_allocation_replay_finishes_uncertain_directory_durability(self):
        self.begin()
        target = tx._implement._allocation_path(Path(self.task), "c" * 64)
        sync = tx._fsync_directory

        def fail_after_publish(path):
            if path == target.parent.parent and target.exists():
                raise OSError("declared interruption after atomic publication")
            return sync(path)

        with mock.patch.object(tx, "_fsync_directory", side_effect=fail_after_publish):
            with self.assertRaises(OSError):
                self.allocate()
        original = target.read_bytes(), target.with_suffix(".owner.json").read_bytes()
        with mock.patch.object(tx, "_fsync_directory", wraps=sync) as observed:
            self.allocate()
        self.assertIn(mock.call(target.parent.parent), observed.call_args_list)
        self.assertEqual(original, (target.read_bytes(), target.with_suffix(".owner.json").read_bytes()))

    def _assert_parent_resume_finishes_durable_pending_allocation(self, next_session):
        self.begin()
        parent = self.task
        parent_bytes = Path(parent).read_bytes()
        old_parent_owner = self.call("status")["owner_sha256"]
        atomic = tx._atomic_json

        def interrupt_owner(path, value):
            if path.name == "task.owner.json":
                raise OSError("declared interruption before allocation owner persistence")
            return atomic(path, value)

        with mock.patch.object(tx, "_atomic_json", side_effect=interrupt_owner):
            with self.assertRaises(OSError):
                self.allocate()
        target = tx._implement._allocation_path(Path(parent), "c" * 64)
        pending = target.parent.with_name(".pending-" + "c" * 64)
        original_allocation = (pending / "task.json").read_bytes()
        if next_session != self.session:
            (self.root / "other/code.txt").write_text("human work during session loss\n")
            git(self.root, "add", "-A")
            git(self.root, "commit", "-qm", "Independent human work")
        self.session = next_session
        self.receipt = self.issue_receipt(self.session, turn="resume-after-interruption")
        resumed = self.call("resume", intent_sha256=self.receipt,
                            expected_owner_sha256=old_parent_owner, quiescence_verified=True)
        self.assertEqual(resumed["status"], "active")
        self.assertNotEqual(resumed["owner_sha256"], old_parent_owner)
        self.assertEqual(Path(parent).read_bytes(), parent_bytes)
        self.assertEqual(target.read_bytes(), original_allocation)
        self.assertFalse(pending.exists())
        initial_owner = json.loads(target.with_suffix(".owner.json").read_text())
        self.assertEqual(initial_owner["parent_owner_sha256"], old_parent_owner)
        self.assertEqual(initial_owner["predecessor_sha256"], None)
        self.assertEqual(self.call("status")["allocations"][0]["task"], str(target))
        self.task = str(target)
        with self.assertRaisesRegex(tx.TransactionError, "resume the task|current parent owner"):
            self.call("close")
        self.call("resume", intent_sha256=self.receipt,
                  expected_owner_sha256=self.call("status")["owner_sha256"],
                  quiescence_verified=True)
        worker = self.base / "resumed-worker"
        git(self.root, "worktree", "add", "-qb", "feature/resumed", str(worker))
        human_head = git(self.root, "rev-parse", "HEAD")
        prior_commits = int(git(worker, "rev-list", "--count", "HEAD"))
        (worker / "task/code.txt").write_text("resumed isolated allocation\n")
        self.register(root=worker, slice_id="followup-one")
        prepared = self.call("prepare", slice_id="followup-one")
        self.assertEqual(self.execute(prepared, slice_id="followup-one")["status"], "committed")
        self.assertEqual(self.execute(prepared, slice_id="followup-one")["status"], "committed")
        self.assertEqual(git(worker, "rev-list", "--count", "HEAD"), str(prior_commits + 1))
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), human_head)
        self.assertEqual((self.root / "task/code.txt").read_text(), "base\n")
        self.assertEqual(target.read_bytes(), original_allocation)
        self.call("close")
        self.task = parent
        self.call("close")

    def test_new_session_resumes_durable_pending_allocation(self):
        self._assert_parent_resume_finishes_durable_pending_allocation("new-root")

    def test_new_receipt_same_session_resumes_durable_pending_allocation(self):
        self._assert_parent_resume_finishes_durable_pending_allocation(self.session)

    def _interrupt_allocation(self, phase):
        owner = self.call("status")["owner_sha256"]
        target = tx._implement._allocation_path(Path(self.task), "c" * 64)
        pending = target.parent.with_name(".pending-" + "c" * 64)
        atomic, replace, rename = tx._atomic_json, os.replace, os.rename

        def write(path, value):
            if phase == "empty" and path == pending / "task.json":
                raise DeclaredInterruption()
            return atomic(path, value)

        def persist(source, destination):
            name = "task.json" if phase == "task-scratch" else "task.owner.json"
            if phase in {"task-scratch", "owner-scratch"} and destination == pending / name:
                raise DeclaredInterruption()
            return replace(source, destination)

        def publish(source, destination):
            if phase == "complete" and source == pending:
                raise DeclaredInterruption()
            return rename(source, destination)

        with mock.patch.object(tx, "_atomic_json", side_effect=write):
            with mock.patch.object(os, "replace", side_effect=persist), mock.patch.object(os, "rename", side_effect=publish):
                with self.assertRaises(DeclaredInterruption):
                    self.allocate()
        return owner, target, pending

    @staticmethod
    def _private_snapshot(directory):
        return {str(path.relative_to(directory)): (path.lstat().st_mode,
                os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None)
                for path in directory.rglob("*")}

    def test_resume_reconciles_unpublished_boundaries_without_inventing_grants(self):
        for phase in ("empty", "task-scratch", "owner-scratch", "complete"):
            with self.subTest(phase=phase):
                self.receipt = self.issue_receipt(self.session, turn="setup-" + phase)
                self.begin()
                parent = self.task
                old_owner, target, pending = self._interrupt_allocation(phase)
                if phase == "task-scratch":
                    next(pending.iterdir()).write_bytes(b'{"partial":')
                before = self._private_snapshot(pending)
                parent_owner_bytes = Path(parent).with_suffix(".owner.json").read_bytes()
                self.session = "recover-" + phase
                self.receipt = self.issue_receipt(self.session)
                for extra in ({"quiescence_verified": False}, {"expected_owner_sha256": "f" * 64},
                              {"intent_sha256": "f" * 64}):
                    options = {"intent_sha256": self.receipt, "expected_owner_sha256": old_owner,
                               "quiescence_verified": True, **extra}
                    with self.assertRaises(tx.TransactionError):
                        self.call("resume", **options)
                    self.assertEqual(self._private_snapshot(pending), before)
                    self.assertEqual(Path(parent).with_suffix(".owner.json").read_bytes(), parent_owner_bytes)
                self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=old_owner,
                          quiescence_verified=True)
                self.assertFalse(pending.exists())
                if phase in {"empty", "task-scratch"}:
                    self.assertFalse(target.parent.exists())
                    self.assertEqual(self.call("status")["allocations"], [])
                else:
                    self.assertEqual(target.read_bytes(), before["task.json"][1])
                    self.task = str(target)
                    with self.assertRaisesRegex(tx.TransactionError, "resume the task"):
                        self.call("close")
                    self.call("resume", intent_sha256=self.receipt,
                              expected_owner_sha256=self.call("status")["owner_sha256"], quiescence_verified=True)
                    self.call("close")
                    self.task = parent
                self.call("close")

    def test_same_owner_replay_discards_only_validated_atomic_scratch(self):
        for phase in ("task-scratch", "owner-scratch"):
            with self.subTest(phase=phase):
                self.receipt = self.issue_receipt(self.session, turn="retry-" + phase)
                self.begin()
                _, target, pending = self._interrupt_allocation(phase)
                result = self.allocate()
                self.assertEqual(result["task"], str(target))
                self.assertFalse(pending.exists())
                self.assertEqual(self.allocate(), result)

    def test_resume_rejects_malformed_staging_before_any_effect(self):
        for damage in ("unknown-file", "scratch-symlink", "scratch-mode", "owner-without-task",
                       "changed-session", "changed-receipt", "changed-parent-owner", "duplicate-unit",
                       "noninitial-owner", "malformed-task", "published-missing-owner"):
            with self.subTest(damage=damage):
                self.receipt = self.issue_receipt(self.session, turn="damage-" + damage)
                self.begin()
                sibling = self.allocate(plan="d" * 64, slices=["sibling-unit"])["task"]
                old_owner, target, pending = self._interrupt_allocation("owner-scratch")
                scratch = next(path for path in pending.iterdir() if path.name.endswith(".tmp"))
                task_file = pending / "task.json"
                if damage == "unknown-file":
                    extra = pending / "unowned.txt"
                    extra.write_text("preserve\n")
                    extra.chmod(0o600)
                elif damage == "scratch-symlink":
                    scratch.unlink()
                    scratch.symlink_to(task_file)
                elif damage == "scratch-mode":
                    scratch.chmod(0o644)
                elif damage == "owner-without-task":
                    task_file.unlink()
                elif damage == "noninitial-owner":
                    owner = json.loads(scratch.read_text())
                    owner["state"] = "CLOSED"
                    scratch.unlink()
                    tx._atomic_json(pending / "task.owner.json", owner)
                elif damage == "malformed-task":
                    task_file.write_text("{")
                elif damage == "published-missing-owner":
                    Path(sibling).with_suffix(".owner.json").unlink()
                else:
                    task = json.loads(task_file.read_text())
                    key = {"changed-session": "origin_session_sha256", "changed-receipt": "receipt_sha256",
                           "changed-parent-owner": "parent_owner_sha256", "duplicate-unit": "allowed_slices"}[damage]
                    task[key] = ["sibling-unit"] if damage == "duplicate-unit" else "f" * 64
                    tx._atomic_json(task_file, task)
                before = self._private_snapshot(Path(self.task).parent)
                self.session = "review-" + damage
                self.receipt = self.issue_receipt(self.session)
                with self.assertRaises(tx.TransactionError):
                    self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=old_owner,
                              quiescence_verified=True)
                self.assertEqual(self._private_snapshot(Path(self.task).parent), before)
                self.assertFalse(target.exists())

    def test_resume_interruption_around_publication_and_transfer_replays(self):
        for phase in ("before-publication", "after-publication", "after-transfer"):
            with self.subTest(phase=phase):
                self.receipt = self.issue_receipt(self.session, turn="transfer-" + phase)
                self.begin()
                parent = self.task
                owner_path = Path(parent).with_suffix(".owner.json")
                old_owner, target, pending = self._interrupt_allocation("owner-scratch")
                original = (pending / "task.json").read_bytes()
                self.session = "transfer-" + phase
                self.receipt = self.issue_receipt(self.session)
                atomic, rename = tx._atomic_json, os.rename

                def transfer(path, value):
                    if path == owner_path and phase == "after-publication":
                        raise DeclaredInterruption()
                    result = atomic(path, value)
                    if path == owner_path and phase == "after-transfer":
                        raise DeclaredInterruption()
                    return result

                def publish(source, destination):
                    if phase == "before-publication" and source == pending:
                        raise DeclaredInterruption()
                    return rename(source, destination)

                with mock.patch.object(tx, "_atomic_json", side_effect=transfer), mock.patch.object(os, "rename", side_effect=publish):
                    with self.assertRaises(DeclaredInterruption):
                        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=old_owner,
                                  quiescence_verified=True)
                if phase == "after-transfer":
                    with self.assertRaisesRegex(tx.TransactionError, "owner changed"):
                        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=old_owner,
                                  quiescence_verified=True)
                else:
                    self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=old_owner,
                              quiescence_verified=True)
                self.assertEqual(target.read_bytes(), original)
                self.assertFalse(pending.exists())
                self.assertEqual(len(self.call("status")["allocations"]), 1)
                self.task = str(target)
                with self.assertRaisesRegex(tx.TransactionError, "resume the task"):
                    self.call("close")
                self.call("resume", intent_sha256=self.receipt,
                          expected_owner_sha256=self.call("status")["owner_sha256"], quiescence_verified=True)
                self.call("close")
                self.task = parent
                self.call("close")

    def test_allocation_uses_existing_json_record_size_bound(self):
        self.begin()
        with self.assertRaisesRegex(tx.TransactionError, "private record size bound"):
            self.allocate(slices=[f"unit-{i:04d}-" + "x" * 80 for i in range(2000)])
        self.assertFalse(Path(self.task).with_suffix(".allocations").exists())

    def test_parent_resume_waits_for_current_allocation_writer(self):
        self.begin()
        owner = self.call("status")["owner_sha256"]
        target = tx._implement._allocation_path(Path(self.task), "c" * 64)
        pending = target.parent.with_name(".pending-" + "c" * 64)
        entered, release = threading.Event(), threading.Event()
        atomic = tx._atomic_json

        def held(path, value):
            if path == pending / "task.json":
                entered.set()
                self.assertTrue(release.wait(5))
            return atomic(path, value)

        with ThreadPoolExecutor(max_workers=2) as workers:
            with mock.patch.object(tx, "_atomic_json", side_effect=held):
                allocating = workers.submit(self.allocate)
                self.assertTrue(entered.wait(5))
                resuming = workers.submit(self.call, "resume", intent_sha256=self.receipt,
                                          expected_owner_sha256=owner, quiescence_verified=True)
                try:
                    with self.assertRaises(TimeoutError):
                        resuming.result(timeout=0.1)
                    self.assertTrue(pending.is_dir())
                    self.assertEqual(list(pending.iterdir()), [])
                finally:
                    release.set()
                self.assertEqual(allocating.result(timeout=5)["task"], str(target))
                self.assertNotEqual(resuming.result(timeout=5)["owner_sha256"], owner)
        self.assertTrue(target.is_file())
        self.task = str(target)
        with self.assertRaisesRegex(tx.TransactionError, "current parent owner"):
            self.call("close")

    def test_parent_transfer_fences_old_child_until_explicit_child_resume(self):
        self.begin()
        parent = self.task
        child = self.allocate()["task"]
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/followup", str(worker))
        self.task = child
        (worker / "task/code.txt").write_text("followup\n")
        self.register(root=worker, slice_id="followup-one")
        prepared = self.call("prepare", slice_id="followup-one")
        child_owner = self.call("status")["owner_sha256"]
        child_bytes = Path(child).read_bytes()
        self.task = parent
        parent_owner = self.call("status")["owner_sha256"]
        original_session = self.session
        self.session = "new-root"
        self.receipt = self.issue_receipt(self.session)
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=parent_owner,
                  quiescence_verified=True)
        self.task = child
        self.session = original_session
        with self.assertRaisesRegex(tx.TransactionError, "current parent owner"):
            self.execute(prepared, slice_id="followup-one")
        self.session = "new-root"
        with self.assertRaisesRegex(tx.TransactionError, "resume the task"):
            self.execute(prepared, slice_id="followup-one")
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=child_owner,
                  quiescence_verified=True)
        self.assertEqual(Path(child).read_bytes(), child_bytes)
        self.assertEqual(self.execute(prepared, slice_id="followup-one")["status"], "committed")

    def test_parent_close_serializes_with_allocation_publication(self):
        self.begin()
        entered, release = threading.Event(), threading.Event()
        publish = tx._implement._publish_allocation

        def held(*args):
            entered.set()
            self.assertTrue(release.wait(5))
            return publish(*args)

        with ThreadPoolExecutor(max_workers=2) as workers:
            with mock.patch.object(tx._implement, "_publish_allocation", side_effect=held):
                first = workers.submit(self.allocate)
                self.assertTrue(entered.wait(5))
                closing = workers.submit(self.call, "close")
                try:
                    with self.assertRaises(TimeoutError):
                        closing.result(timeout=0.1)
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=5)["status"], "active")
                with self.assertRaisesRegex(tx.TransactionError, "allocation.*closure"):
                    closing.result(timeout=5)
        self.assertEqual(self.call("status")["status"], "active")

    def test_same_session_parent_owner_revision_still_fences_child(self):
        self.begin()
        parent = self.task
        child = self.allocate()["task"]
        parent_owner = self.call("status")["owner_sha256"]
        self.task = child
        child_owner = self.call("status")["owner_sha256"]
        original = Path(child).read_bytes()
        self.task = parent
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=parent_owner,
                  quiescence_verified=True)
        self.task = child
        with self.assertRaisesRegex(tx.TransactionError, "current parent owner"):
            self.call("close")
        self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=child_owner,
                  quiescence_verified=True)
        self.assertEqual(Path(child).read_bytes(), original)
        self.assertEqual(self.call("close")["status"], "closed")

    def test_child_resume_cannot_precede_parent_transfer(self):
        self.begin()
        child = self.allocate()["task"]
        self.task = child
        owner = self.call("status")["owner_sha256"]
        self.session = "new-root"
        self.receipt = self.issue_receipt(self.session)
        with self.assertRaisesRegex(tx.TransactionError, "resume the parent"):
            self.call("resume", intent_sha256=self.receipt, expected_owner_sha256=owner,
                      quiescence_verified=True)

    def test_allocation_preserves_authority_after_human_head_advances(self):
        self.begin()
        parent = self.task
        worker = self.base / "worker"
        git(self.root, "worktree", "add", "-qb", "feature/isolated", str(worker))
        original_head = git(self.root, "rev-parse", "HEAD")
        original_task = Path(self.task).read_bytes()
        receipt_path = tx.expected_authorization_path(self.root, self.session).with_name("intent.json")
        original_receipt = receipt_path.read_bytes()
        (self.root / "other/code.txt").write_text("independent human change\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "Human work")
        first_head = git(self.root, "rev-parse", "HEAD")
        child = self.allocate()
        record = json.loads(Path(child["task"]).read_text())
        self.assertEqual(record["receipt_base_head"], original_head)
        self.assertEqual(record["origin"]["head"], first_head)
        child_bytes = Path(child["task"]).read_bytes()
        (self.root / "other/code.txt").write_text("further independent change\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "More human work")
        self.assertEqual(self.allocate(), child)
        self.assertEqual(Path(child["task"]).read_bytes(), child_bytes)
        self.assertEqual(Path(self.task).read_bytes(), original_task)
        self.assertEqual(receipt_path.read_bytes(), original_receipt)
        human_head = git(self.root, "rev-parse", "HEAD")
        self.task = child["task"]
        (worker / "task/code.txt").write_text("isolated implementation\n")
        self.register(root=worker, slice_id="followup-one")
        self.execute(self.call("prepare", slice_id="followup-one"), slice_id="followup-one")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), human_head)
        self.assertEqual((self.root / "other/code.txt").read_text(), "further independent change\n")
        self.task = parent
        with self.assertRaisesRegex(tx.TransactionError, "root receipt"):
            self.call("begin", intent_sha256=self.receipt, plan_sha256="e" * 64,
                      project_scope="task", allow_slice="unrelated")
        with self.assertRaisesRegex(tx.TransactionError, "root receipt"):
            self.call("resume", intent_sha256=self.receipt,
                      expected_owner_sha256=self.call("status")["owner_sha256"],
                      quiescence_verified=True)

    def test_allocation_refuses_changed_human_ref_and_divergent_history(self):
        self.begin()
        git(self.root, "switch", "-qc", "feature/different")
        with self.assertRaisesRegex(tx.TransactionError, "root receipt"):
            self.allocate()
        git(self.root, "switch", "-q", "feature/human")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")
        head = git(self.root, "rev-parse", "HEAD")
        divergent = git(self.root, "commit-tree", tree, "-m", "Unrelated fixture history")
        git(self.root, "update-ref", "refs/heads/feature/human", divergent, head)
        with self.assertRaisesRegex(tx.TransactionError, "receipt history"):
            self.allocate()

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
        self.assertEqual((candidate / "other/code.txt").read_text(), "original\n")
        (candidate / "other/code.txt").write_text("must not be included\n")
        git(candidate, "add", "-A")
        with self.assertRaisesRegex(tx.TransactionError, "remainder changed"):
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
