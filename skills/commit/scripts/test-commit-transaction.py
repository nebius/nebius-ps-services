#!/usr/bin/env python3
"""Focused tests for explicit whole-repository commit transactions."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


COMMIT_ROOT = Path(__file__).resolve().parents[1]
HELPER = COMMIT_ROOT / "scripts" / "commit_transaction.py"
INTENT = COMMIT_ROOT / "assets" / "hooks" / "commit_intent.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


intent = load_module("commit_intent", INTENT)
transaction = load_module("commit_transaction", HELPER)
WORKTREE_SCRIPTS = COMMIT_ROOT.parent / "worktree" / "scripts"
sys.path.insert(0, str(WORKTREE_SCRIPTS))
import worktree_interop  # noqa: E402
import worktree_state  # noqa: E402


def git(root: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", *arguments],
        cwd=root,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return completed.stdout.strip()


class TransactionFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        self.codex_home = self.base / "codex"
        self.root = self.base / "repo"
        self.root.mkdir()
        git(self.root, "init", "-q")
        git(self.root, "config", "user.email", "test@example.com")
        git(self.root, "config", "user.name", "Test User")
        (self.root / "project-a").mkdir()
        (self.root / "project-b").mkdir()
        (self.root / "project-a" / "tracked.txt").write_text(
            "baseline\n", encoding="utf-8"
        )
        (self.root / "project-b" / "tracked.txt").write_text(
            "baseline\n", encoding="utf-8"
        )
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "baseline")
        git(self.root, "switch", "-qc", "feature/test")
        self.request_assertions = {}
        self.task_contexts = {}
        self.turn_counter = 0
        self.previous_home = os.environ.get("CODEX_HOME")
        os.environ["CODEX_HOME"] = str(self.codex_home)

    def tearDown(self) -> None:
        if self.previous_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = self.previous_home
        self.temporary.cleanup()

    def test_preview_preserves_racy_index_timestamp_for_same_size_edits(self):
        path = self.root / "project-a/tracked.txt"
        cached = path.stat()
        index = transaction._index_path(self.root)
        # Freeze the stat-cache race without relying on wall-clock sleeps.
        git(self.root, "config", "core.trustctime", "false")
        git(self.root, "config", "core.checkStat", "minimal")
        os.utime(index, ns=(cached.st_atime_ns, cached.st_mtime_ns))
        path.write_text("modified\n")
        os.utime(path, ns=(cached.st_atime_ns, cached.st_mtime_ns))
        copyfile = transaction.shutil.copyfile
        def delayed_copy(source, destination, *args, **kwargs):
            result = copyfile(source, destination, *args, **kwargs)
            later = cached.st_mtime_ns + 10_000_000_000
            os.utime(destination, ns=(later, later))
            return result
        with mock.patch.object(transaction.shutil, "copyfile", side_effect=delayed_copy):
            preview, _ = transaction._preview_tree(self.root, self.base / "preview")
        git(self.root, "add", "-A")
        self.assertEqual(preview, git(self.root, "write-tree"))
        self.assertNotEqual(preview, git(self.root, "rev-parse", "HEAD^{tree}"))

    def authorize(
        self,
        prompt: str = "$commit Test complete repository change",
        *,
        session_id: str = "session-1",
        turn_id: str | None = None,
    ) -> Path:
        self.turn_counter += 1
        turn_id = turn_id or f"turn-{self.turn_counter}"
        result = intent.evaluate(
            {
                "hook_event_name": "UserPromptSubmit",
                "cwd": str(self.root),
                "session_id": session_id,
                "turn_id": turn_id,
                "prompt": prompt,
                "agent_type": "root",
            }
        )
        context = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Commit intent receipt only", context)
        path = transaction.expected_authorization_path(self.root, session_id)
        receipt = json.loads(path.with_name("intent.json").read_text())
        self.request_assertions[session_id] = (
            "--requested-action", "commit",
            "--intent-sha256", transaction._digest_bytes(transaction._stable_json(receipt)),
        )
        return path

    def run_helper(
        self, *arguments: str, expected: int = 0, classify: bool = True
    ) -> dict[str, object]:
        if arguments[0] == "prepare" and classify and "--requested-action" not in arguments:
            session = arguments[arguments.index("--session-id") + 1]
            arguments = (*arguments, *self.request_assertions.get(session, ()))
        environment = os.environ.copy()
        environment["CODEX_HOME"] = str(self.codex_home)
        completed = subprocess.run(
            ["python3", str(HELPER), *arguments],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            timeout=30,
        )
        self.assertEqual(
            completed.returncode, expected, completed.stderr or completed.stdout
        )
        return json.loads(completed.stdout)

    def configure_origin(self):
        git(self.root, "remote", "add", "origin", "https://example.com/team/repo.git")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(
            self.root,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/main",
        )

    def begin(self, action="commit", session="session-1", **options):
        args = [
            "begin",
            "--repo-root",
            str(self.root),
            "--session-id",
            session,
            "--requested-action",
            action,
            "--intent-sha256",
            self.request_assertions[session][-1],
        ]
        for name, value in options.items():
            flag = "--" + name.replace("_", "-")
            if value is True:
                args.append(flag)
            elif isinstance(value, list):
                for item in value:
                    args.extend((flag, item))
            else:
                args.extend((flag, value))
        result = self.run_helper(*args)
        self.task_contexts[session] = result
        return result

    def finish(self, action="create-pr", outcome="completed"):
        if action == "create-pr" and outcome == "completed":
            # Lifecycle-only fixtures simulate verified publication. Real transport
            # and missing-publication completion are covered in test_pr_publication.py.
            task = Path(self.task_contexts["session-1"]["task"])
            state_path = task.with_suffix(".state.json")
            state = json.loads(state_path.read_text())
            for target in state["targets"].values():
                target["publication"]["published_head"] = target["head"]
                target["publication"]["remote_head"] = target["head"]
            state_path.write_text(json.dumps(state))
            self.run_helper(*self.task_args("complete-checkout"), "--mode", "finalize")
        return self.run_helper(
            "finish",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            action,
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            "--outcome",
            outcome,
        )

    def sync_base(self):
        args = (
            "sync",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "create-pr",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
        )
        result = self.run_helper(*args)
        return self.run_helper(*args, "--reviewed-tree", result["tree"])

    def prepare(self) -> dict[str, object]:
        authorization = self.authorize()
        self.begin()
        claim = transaction.expected_claim_path(self.root)
        return self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            str(claim),
        )

    def pr_prepare(self, *, fresh=False, expected=0):
        if fresh:
            git(
                self.root,
                "remote",
                "add",
                "origin",
                "https://example.com/team/repo.git",
            )
            git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
            git(
                self.root,
                "symbolic-ref",
                "refs/remotes/origin/HEAD",
                "refs/remotes/origin/main",
            )
            self.authorize("$create-pr; repair checks and commit/push until complete")
            self.begin("create-pr", pr_base="main")
        context = self.task_contexts["session-1"]
        authorization = context["authorization"]
        return self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            context["claims"].get(git(self.root, "symbolic-ref", "HEAD"), next(iter(context["claims"].values()))),
            "--requested-action",
            "create-pr",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            expected=expected,
        )

    def pr_execute(self, prepared, *, expected=0):
        return self.run_helper(
            "execute", "--repo-root", str(self.root), "--session-id", "session-1",
            "--claim", prepared["claim"], "--token", prepared["token"],
            "--reviewed-tree", prepared["candidate_tree"], "--message", "Repair checks",
            expected=expected,
        )

    def task_args(self, verb, action="create-pr"):
        return (
            verb,
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            action,
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
        )


class CommitTransactionTest(TransactionFixture):
    def test_preview_detects_racy_same_size_edit_and_preserves_real_index(self):
        git(self.root, "config", "core.trustctime", "false")
        git(self.root, "config", "core.checkStat", "minimal")
        path = self.root / "racy.txt"
        path.write_text("before\n", encoding="utf-8")
        stamp = int(time.time()) - 5
        os.utime(path, (stamp, stamp))
        git(self.root, "add", "-A")
        original_tree = git(self.root, "write-tree")
        index = transaction._index_path(self.root)
        os.utime(index, (stamp, stamp))
        index_bytes, index_mtime = index.read_bytes(), index.stat().st_mtime_ns
        path.write_text("after!\n", encoding="utf-8")
        os.utime(path, (stamp, stamp))
        private = self.base / "preview"
        original_run = transaction._run_git
        initial_modes = []

        def inspect_private_index(root, arguments, **kwargs):
            environment = kwargs.get("env", {})
            if arguments == ("add", "-A") and "GIT_INDEX_FILE" in environment:
                initial_modes.append(
                    Path(environment["GIT_INDEX_FILE"]).stat().st_mode & 0o777
                )
            return original_run(root, arguments, **kwargs)

        with mock.patch.object(transaction, "_run_git", side_effect=inspect_private_index):
            tree, _ = transaction._preview_tree(self.root, private)
        self.assertEqual(initial_modes, [0o600])
        self.assertEqual(private.stat().st_mode & 0o777, 0o700)
        self.assertEqual(index.read_bytes(), index_bytes)
        self.assertEqual(index.stat().st_mtime_ns, index_mtime)
        self.assertEqual(list(private.iterdir()), [])
        git(self.root, "add", "-A")
        self.assertNotEqual(tree, original_tree)
        self.assertEqual(tree, git(self.root, "write-tree"))

    def test_terminal_old_task_evidence_survives_fresh_task(self):
        self.configure_origin()
        for outcome in ("completed", "cancelled"):
            with self.subTest(outcome=outcome):
                self.authorize("create a PR")
                self.begin("create-pr", pr_base="main")
                (self.root / f"old-{outcome}.txt").write_text("old work\n")
                prepared = self.pr_prepare()
                if outcome == "completed":
                    self.pr_execute(prepared)
                self.finish(outcome=outcome)
                task = Path(self.task_contexts["session-1"]["task"])
                claim_path = Path(prepared["claim"])
                claim = json.loads(claim_path.read_text())
                self.assertEqual(
                    claim["state"], "COMMITTED" if outcome == "completed" else "STALE"
                )
                # Historical task payloads are opaque to a fresh transaction.
                # Retain the former strict schemas without teaching the new
                # owner how to resume or convert them.
                grant = json.loads(task.read_text())
                grant["schema"] = "commit-transaction.task.v1"
                del grant["completion"]
                transaction._atomic_json(task, grant)
                digest = transaction._digest_bytes(transaction._stable_json(grant))
                for suffix, schema in (
                    (".state.json", "commit-transaction.task-state.v1"),
                    (".closed.json", "commit-transaction.task-closure.v1"),
                ):
                    path = task.with_suffix(suffix)
                    value = json.loads(path.read_text())
                    value.update(schema=schema, grant_sha256=digest)
                    del value["completion"]
                    for target in value.get("targets", {}).values():
                        del target["materialized"]
                        del target["merged_result"]
                    transaction._atomic_json(path, value)
                claim["owner_evidence_sha256"] = digest
                transaction._atomic_json(claim_path, claim)
                old_claim = claim_path.read_bytes()
                evidence = {
                    path: path.read_bytes()
                    for path in (
                        task,
                        task.with_suffix(".state.json"),
                        task.with_suffix(".closed.json"),
                    )
                }
                self.authorize("create another PR")
                self.begin("create-pr", pr_base="main")
                (self.root / f"new-{outcome}.txt").write_text("new work\n")
                self.pr_execute(self.pr_prepare())
                self.finish()
                archived = (
                    claim_path.parent.parent
                    / "history"
                    / claim_path.stem
                    / f"{transaction._digest_bytes(old_claim)}.json"
                )
                self.assertEqual(archived.read_bytes(), old_claim)
                for path, before in evidence.items():
                    self.assertEqual(path.read_bytes(), before)

    def test_pr_clean_start_fast_forward_first_repair_and_zero_commit_finish(self):
        self.configure_origin()
        self.authorize("create a PR")
        self.begin("create-pr", pr_base="main")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")
        next_head = git(
            self.root, "commit-tree", tree, "-p", "HEAD", "-m", "base advance"
        )
        git(self.root, "update-ref", "refs/remotes/origin/main", next_head)
        self.sync_base()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), next_head)
        (self.root / "repair.txt").write_text("repair\n")
        self.pr_execute(self.pr_prepare())
        self.finish()
        self.authorize("another clean PR task")
        self.begin("create-pr", pr_base="main")
        self.assertEqual(self.finish()["status"], "completed")

    def test_unfinished_old_claim_blocks_fresh_prepare(self):
        (self.root / "old-work.txt").write_text("unfinished work\n")
        prepared = self.pr_prepare(fresh=True)
        task = Path(self.task_contexts["session-1"]["task"])
        grant = json.loads(task.read_text())
        grant["schema"] = "commit-transaction.task.v1"
        del grant["completion"]
        transaction._atomic_json(task, grant)
        before = task.read_bytes()
        claim = Path(prepared["claim"]).read_bytes()
        self.authorize("create another PR")
        self.begin("create-pr", pr_base="main")
        result = self.pr_prepare(expected=2)
        self.assertIn("another task owns the active claim", result["reason"])
        self.assertEqual(task.read_bytes(), before)
        self.assertEqual(Path(prepared["claim"]).read_bytes(), claim)
        self.assertFalse(task.with_suffix(".closed.json").exists())

    def test_pr_multiple_targets_return_to_earlier_branch(self):
        self.configure_origin()
        git(self.root, "branch", "feature/second")
        self.authorize("PRs for both branches")
        self.begin(
            "create-pr", pr_base="main", target=["feature/test", "feature/second"]
        )
        for index, branch in enumerate(
            ("feature/test", "feature/second", "feature/test")
        ):
            git(self.root, "switch", branch)
            (self.root / f"repair-{index}.txt").write_text("repair\n")
            self.pr_execute(self.pr_prepare())
        self.assertEqual(self.finish()["status"], "completed")

    def test_cancel_unused_claim_allows_new_task_even_after_origin_drift(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        git(
            self.root, "remote", "set-url", "origin", "https://example.com/new/repo.git"
        )
        self.assertEqual(self.finish(outcome="cancelled")["status"], "cancelled")
        self.pr_execute(first, expected=2)
        self.authorize("new PR task")
        self.begin("create-pr", pr_base="main")
        self.pr_execute(self.pr_prepare())

    def test_pending_sync_before_git_is_retried_from_exact_checkpoint(self):
        self.configure_origin()
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        tree = git(self.root, "rev-parse", "HEAD^{tree}")
        next_head = git(self.root, "commit-tree", tree, "-p", "HEAD", "-m", "base")
        git(self.root, "update-ref", "refs/remotes/origin/main", next_head)
        args = transaction._parser().parse_args(self.task_args("sync"))
        original = transaction._run_git

        def crash(root, arguments, **kwargs):
            if arguments[0] == "merge":
                raise RuntimeError("interrupted before Git")
            return original(root, arguments, **kwargs)

        with mock.patch.object(transaction, "_run_git", side_effect=crash):
            with self.assertRaises(RuntimeError):
                transaction.sync(args)
        self.sync_base()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), next_head)

    def test_root_prepare_preserves_unclaimed_delegated_authorization(self):
        self.seed_multi_project_diff()
        authorization = self.authorize()
        self.begin()
        delegated = {
            "schema": transaction.AUTH_SCHEMA,
            "owner": "implement",
            "state": "AUTHORIZED",
        }
        transaction._atomic_json(authorization, delegated)
        before = authorization.read_bytes()
        denied = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            str(transaction.expected_claim_path(self.root)),
            expected=2,
        )
        self.assertIn("delegated", denied["reason"])
        self.assertEqual(authorization.read_bytes(), before)

    def test_default_start_named_remote_targets_and_declared_dependency(self):
        self.configure_origin()
        original = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "-c", "main")
        git(self.root, "update-ref", "refs/remotes/origin/remote-topic", original)
        self.authorize("PRs for a new branch and a remote branch")
        self.begin(
            "create-pr",
            pr_base="main",
            target=["feature/new", "remote-topic"],
            dependency=["remote-topic:feature/new"],
        )
        self.run_helper(*self.task_args("checkout-target"), "--branch", "feature/new")
        (self.root / "new.txt").write_text("new\n")
        self.pr_execute(self.pr_prepare())
        self.run_helper(*self.task_args("checkout-target"), "--branch", "remote-topic")
        result = self.run_helper(*self.task_args("sync"), "--dependency", "feature/new")
        self.run_helper(
            *self.task_args("sync"),
            "--dependency",
            "feature/new",
            "--reviewed-tree",
            result["tree"],
        )
        self.assertEqual(self.finish()["status"], "completed")

    def test_explicit_new_target_from_default_preserves_feature_history(self):
        self.configure_origin()
        base = git(self.root, "rev-parse", "HEAD")
        (self.root / "feature-only.txt").write_text("local history\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "unmerged local feature")
        original = git(self.root, "rev-parse", "HEAD")
        self.authorize("Create a new release branch from current origin main")
        options = dict(pr_base="main", target=["release/test"],
                       new_target_from_base="release/test", checkout_policy="preserve")
        first = self.begin("create-pr", **options)
        self.assertEqual(self.begin("create-pr", **options)["task"], first["task"])
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), original)
        self.run_helper(*self.task_args("checkout-target"), "--branch", "release/test")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), base)
        self.assertEqual(git(self.root, "rev-parse", "feature/test"), original)
        self.assertFalse((self.root / "feature-only.txt").exists())
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_explicit_new_target_rejects_dirty_existing_and_nondefault_base(self):
        self.configure_origin()
        self.authorize("Create a new release branch from current origin main")
        args = ["begin", "--repo-root", str(self.root), "--session-id", "session-1",
                "--requested-action", "create-pr", "--intent-sha256",
                self.request_assertions["session-1"][-1], "--pr-base", "main",
                "--target", "release/test", "--new-target-from-base", "release/test"]
        (self.root / "untracked.txt").write_text("preserve\n")
        self.assertIn("clean checkout", self.run_helper(*args, expected=2)["reason"])
        self.assertEqual((self.root / "untracked.txt").read_text(), "preserve\n")
        (self.root / "untracked.txt").unlink()
        git(self.root, "branch", "release/test")
        self.assertIn("already exists", self.run_helper(*args, expected=2)["reason"])
        git(self.root, "branch", "-d", "release/test")
        git(self.root, "update-ref", "refs/remotes/origin/develop", "HEAD")
        args[args.index("--pr-base") + 1] = "develop"
        self.assertIn("from default", self.run_helper(*args, expected=2)["reason"])
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")

    def test_standalone_commit_push_retries_but_cannot_create_second_commit(self):
        self.configure_origin()
        self.seed_multi_project_diff()
        self.authorize("commit and push")
        self.begin("commit-push")
        self.request_assertions["session-1"] = (
            "--requested-action",
            "commit-push",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
        )

        def prepare_push(expected=0):
            return self.run_helper(
                "prepare",
                "--repo-root",
                str(self.root),
                "--session-id",
                "session-1",
                "--authorization",
                str(transaction.expected_authorization_path(self.root, "session-1")),
                "--claim",
                str(transaction.expected_claim_path(self.root)),
                expected=expected,
            )

        first = prepare_push()
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.pr_execute(first, expected=2)
        hook.unlink()
        self.pr_execute(prepare_push())
        (self.root / "second.txt").write_text("second\n")
        self.assertEqual(prepare_push(expected=2)["code"], "task_consumed")

    def test_cancel_actual_commit_can_be_reviewed_without_reopening_task(self):
        self.seed_multi_project_diff()
        prepared = self.pr_prepare(fresh=True)
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nprintf 'hook\\n' > hook.txt\ngit add hook.txt\n")
        hook.chmod(0o755)
        self.pr_execute(prepared, expected=2)
        self.finish(outcome="cancelled")
        head, tree = (
            git(self.root, "rev-parse", "HEAD"),
            git(self.root, "rev-parse", "HEAD^{tree}"),
        )
        result = self.run_helper(
            "review",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            prepared["claim"],
            "--token",
            prepared["token"],
            "--reviewed-commit",
            head,
            "--reviewed-tree",
            tree,
        )
        self.assertEqual(result["status"], "committed")
        self.assertEqual(self.pr_prepare(expected=2)["code"], "task_closed")
        hook.unlink()
        self.authorize("new PR")
        self.begin("create-pr", pr_base="main")
        (self.root / "next.txt").write_text("next\n")
        self.pr_execute(self.pr_prepare())

    def test_base_cannot_rewind_to_sibling_of_accepted_advance(self):
        self.configure_origin()
        base, tree = (
            git(self.root, "rev-parse", "HEAD"),
            git(self.root, "rev-parse", "HEAD^{tree}"),
        )
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        for index in range(2):
            head = git(
                self.root, "commit-tree", tree, "-p", base, "-m", f"base {index}"
            )
            git(self.root, "update-ref", "refs/remotes/origin/main", head)
            if index == 0:
                self.sync_base()
            else:
                result = self.run_helper(*self.task_args("sync"), expected=2)
                self.assertEqual(result["code"], "scope_changed")

    def test_order_validation_removes_exact_scratch_and_preserves_targets(self):
        self.configure_origin()
        git(self.root, "branch", "feature/second")
        self.authorize("create two PRs")
        self.begin(
            "create-pr",
            pr_base="main",
            target=["feature/test", "feature/second"],
            validation_branch="tmp/pr-check",
        )
        for branch, filename in (
            ("feature/test", "first.txt"),
            ("feature/second", "second.txt"),
        ):
            git(self.root, "switch", branch)
            (self.root / filename).write_text("data\n")
            self.pr_execute(self.pr_prepare())
        heads = {
            branch: git(self.root, "rev-parse", branch)
            for branch in ("feature/test", "feature/second")
        }
        args = (
            *self.task_args("validate-order"),
            "--branch",
            "feature/test",
            "--branch",
            "feature/second",
        )
        result = self.run_helper(*args)
        self.assertEqual(result["status"], "validated")
        self.assertEqual(self.run_helper(*args), result)
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/second")
        self.assertNotIn("tmp/pr-check", git(self.root, "branch", "--list"))
        for branch, head in heads.items():
            self.assertEqual(git(self.root, "rev-parse", branch), head)
        self.finish()

    def test_order_conflict_cleans_scratch_and_restores_checkout(self):
        self.configure_origin()
        git(self.root, "branch", "feature/second")
        self.authorize("create two PRs")
        self.begin(
            "create-pr",
            pr_base="main",
            target=["feature/test", "feature/second"],
            validation_branch="tmp/pr-check",
        )
        for branch in ("feature/test", "feature/second"):
            git(self.root, "switch", branch)
            (self.root / "project-a/tracked.txt").write_text(branch + "\n")
            self.pr_execute(self.pr_prepare())
        result = self.run_helper(
            *self.task_args("validate-order"),
            "--branch",
            "feature/test",
            "--branch",
            "feature/second",
        )
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.assertNotIn("tmp/pr-check", git(self.root, "branch", "--list"))

    def test_git_child_keeps_repository_lock_after_helper_death(self):
        self.seed_multi_project_diff()
        prepared = self.prepare()
        ready, release, acquired = (
            self.base / name for name in ("ready", "release", "acquired")
        )
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text(
            f"#!/bin/sh\ntouch '{ready}'\nwhile [ ! -f '{release}' ]; do sleep 0.1; done\n"
        )
        hook.chmod(0o755)
        command = [
            sys.executable,
            str(HELPER),
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            prepared["claim"],
            "--token",
            prepared["token"],
            "--reviewed-tree",
            prepared["candidate_tree"],
            "--message",
            "child survives",
        ]
        worker = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        contender = None
        try:
            deadline = time.monotonic() + 10
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(ready.exists())
            worker.kill()
            worker.wait(timeout=5)
            code = (
                "import importlib.util, pathlib; "
                "s=importlib.util.spec_from_file_location('transaction', "
                + repr(str(HELPER))
                + "); "
                "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); "
                "root=pathlib.Path(" + repr(str(self.root)) + "); "
                "lock=m._repository_lock(m._common_dir(root)); lock.__enter__(); "
                "pathlib.Path("
                + repr(str(acquired))
                + ").touch(); lock.__exit__(None,None,None)"
            )
            contender = subprocess.Popen(
                [sys.executable, "-c", code],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            time.sleep(0.25)
            self.assertFalse(acquired.exists())
            release.touch()
            contender.communicate(timeout=10)
            self.assertEqual(contender.returncode, 0)
            self.assertTrue(acquired.exists())
            worker.communicate(timeout=10)
            result = self.run_helper(
                "execute",
                "--repo-root",
                str(self.root),
                "--session-id",
                "session-1",
                "--claim",
                prepared["claim"],
                "--token",
                prepared["token"],
                "--reviewed-tree",
                prepared["candidate_tree"],
                "--message",
                "no duplicate",
            )
            self.assertEqual(result["status"], "committed")
            self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "2")
        finally:
            release.touch()
            if worker.poll() is None:
                worker.kill()
            worker.communicate(timeout=10)
            if contender is not None:
                if contender.poll() is None:
                    contender.kill()
                contender.communicate(timeout=10)

    def scratch_task(self, *, conflict=False):
        self.configure_origin()
        git(self.root, "branch", "feature/second")
        self.authorize("create two PRs")
        self.begin(
            "create-pr",
            pr_base="main",
            target=["feature/test", "feature/second"],
            validation_branch="tmp/pr-check",
        )
        for index, branch in enumerate(("feature/test", "feature/second")):
            git(self.root, "switch", branch)
            filename = "project-a/tracked.txt" if conflict else f"new-{index}.txt"
            (self.root / filename).write_text(branch + "\n")
            self.pr_execute(self.pr_prepare())
        return transaction._parser().parse_args(
            (
                *self.task_args("validate-order"),
                "--branch",
                "feature/test",
                "--branch",
                "feature/second",
            )
        )

    def test_scratch_conflict_resume_preserves_intervening_user_work(self):
        args = self.scratch_task(conflict=True)
        original = transaction._atomic_json

        def crash(path, value):
            original(path, value)
            if value.get("phase") == "cleanup" and value.get("outcome") == "conflict":
                raise RuntimeError("interrupted cleanup")

        with mock.patch.object(transaction, "_atomic_json", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "interrupted cleanup"):
                transaction.validate_order(args)
        conflict = self.root / "project-a/tracked.txt"
        conflict.write_text("USER WORK\n")
        before = git(self.root, "rev-parse", "HEAD")
        with self.assertRaisesRegex(
            transaction.TransactionError, "preserve intervening work"
        ):
            transaction.validate_order(args)
        self.assertEqual(conflict.read_text(), "USER WORK\n")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), before)
        self.assertTrue((self.root / ".git/MERGE_HEAD").exists())

    def test_scratch_completion_detects_recreated_ref_and_malformed_journal(self):
        args = self.scratch_task()
        transaction.validate_order(args)
        git(self.root, "update-ref", "refs/heads/tmp/pr-check", "HEAD")
        with self.assertRaisesRegex(transaction.TransactionError, "recreated"):
            transaction.validate_order(args)
        git(
            self.root,
            "update-ref",
            "-d",
            "refs/heads/tmp/pr-check",
            git(self.root, "rev-parse", "HEAD"),
        )
        path = transaction._task_path(
            self.root, "session-1", self.request_assertions["session-1"][-1]
        )
        record = path.with_name(path.stem + ".validation.json")
        value = json.loads(record.read_text())
        value["index"] = "broken"
        transaction._atomic_json(record, value)
        with self.assertRaisesRegex(transaction.TransactionError, "shape is invalid"):
            transaction.validate_order(args)
        self.assertNotIn("tmp/pr-check", git(self.root, "branch", "--list"))

    def test_legacy_root_claim_and_task_scope_expansion_cannot_authorize_effects(self):
        self.seed_multi_project_diff()
        prepared = self.prepare()
        claim_path = Path(prepared["claim"])
        claim = json.loads(claim_path.read_text())
        claim["schema"] = transaction.CLAIM_SCHEMA
        transaction._atomic_json(claim_path, claim)
        self.pr_execute(prepared, expected=2)
        self.assertEqual(git(self.root, "rev-list", "--count", "HEAD"), "1")
        with self.assertRaises(transaction.TransactionError):
            transaction.begin(
                transaction._parser().parse_args(
                    (*self.task_args("begin", "commit"), "--target", "other")
                )
            )
        grant_path = transaction._task_path(
            self.root, "session-1", self.request_assertions["session-1"][-1]
        )
        grant = json.loads(grant_path.read_text())
        grant["dependencies"] = {"refs/heads/feature/test": 123}
        with self.assertRaisesRegex(transaction.TransactionError, "dependency shape"):
            transaction._validate_grant_scope(grant, self.root)

    def test_sync_conflict_requires_review_of_exact_resolution(self):
        self.configure_origin()
        base = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "-c", "base-update")
        (self.root / "project-a/tracked.txt").write_text("base change\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base change")
        upstream = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "feature/test")
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        (self.root / "project-a/tracked.txt").write_text("feature change\n")
        self.pr_execute(self.pr_prepare())
        git(self.root, "update-ref", "refs/remotes/origin/main", upstream, base)
        failed = self.run_helper(*self.task_args("sync"), expected=2)
        self.assertEqual(failed["code"], "review_required")
        (self.root / "project-a/tracked.txt").write_text("base and feature\n")
        real_index = transaction._index_path(self.root).read_bytes()
        preview = self.run_helper(*self.task_args("sync"), "--continue")
        self.assertEqual(preview["status"], "candidate-review-required")
        self.assertEqual(transaction._index_path(self.root).read_bytes(), real_index)
        candidate = preview["candidate_tree"]
        result = self.run_helper(
            *self.task_args("sync"), "--continue", "--reviewed-tree", candidate
        )
        self.assertEqual(result["status"], "synchronized")
        self.assertEqual(git(self.root, "rev-parse", "HEAD^2"), upstream)
        self.finish()

    def test_sync_respects_new_worktree_reservation_while_pending(self):
        self.configure_origin()
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        args = transaction._parser().parse_args(self.task_args("sync"))
        transaction.sync(args)
        reviewed = git(self.root, "rev-parse", "HEAD^{tree}")
        args.reviewed_tree = reviewed
        with mock.patch.object(
            transaction, "_active_worktree_claims", return_value=["owned"]
        ):
            with self.assertRaisesRegex(transaction.TransactionError, "Worktree owns"):
                transaction.sync(args)
        state = self.root.parent / f"{self.root.name}-worktrees" / ".worktree-skill"
        state.mkdir(parents=True)
        (state / "broken.json").write_text('{"schema": 4}\n')
        with self.assertRaises(transaction.TransactionError):
            transaction.sync(args)

    def test_sync_preserves_ignored_local_files(self):
        self.configure_origin()
        (self.root / ".git/info/exclude").write_text("local.tmp\n")
        git(self.root, "switch", "-c", "base-update")
        (self.root / "local.tmp").write_text("upstream\n")
        git(self.root, "add", "-f", "local.tmp")
        git(self.root, "commit", "-qm", "track formerly ignored path")
        git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(self.root, "switch", "feature/test")
        (self.root / "local.tmp").write_text("VALUABLE LOCAL DATA\n")
        before = git(self.root, "rev-parse", "HEAD")
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        self.run_helper(*self.task_args("sync"), expected=2)
        self.assertEqual((self.root / "local.tmp").read_text(), "VALUABLE LOCAL DATA\n")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), before)

    def test_scratch_preserves_ignored_local_files(self):
        self.configure_origin()
        (self.root / ".git/info/exclude").write_text("local.tmp\n")
        git(self.root, "branch", "feature/second")
        self.authorize("create two PRs")
        self.begin(
            "create-pr",
            pr_base="main",
            target=["feature/test", "feature/second"],
            validation_branch="tmp/pr-check",
        )
        git(self.root, "switch", "feature/second")
        (self.root / "local.tmp").write_text("branch data\n")
        git(self.root, "add", "-f", "local.tmp")
        self.pr_execute(self.pr_prepare())
        git(self.root, "switch", "feature/test")
        (self.root / "local.tmp").write_text("VALUABLE LOCAL DATA\n")
        self.run_helper(
            *self.task_args("validate-order"),
            "--branch",
            "feature/test",
            "--branch",
            "feature/second",
            expected=2,
        )
        self.assertEqual((self.root / "local.tmp").read_text(), "VALUABLE LOCAL DATA\n")

    def test_failed_attempt_can_be_retired_before_recorded_sync(self):
        self.configure_origin()
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        (self.root / "project-a/tracked.txt").write_text("candidate\n")
        prepared = self.pr_prepare()
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.pr_execute(prepared, expected=2)
        hook.unlink()
        git(self.root, "restore", "--source=HEAD", "--staged", "--worktree", ".")
        base = git(self.root, "commit-tree", git(self.root, "rev-parse", "HEAD^{tree}"), "-p", "HEAD", "-m", "base advance")
        git(self.root, "update-ref", "refs/remotes/origin/main", base)
        self.sync_base()
        (self.root / "project-a/tracked.txt").write_text("new candidate\n")
        self.pr_execute(self.pr_prepare())

    def test_sync_in_manual_linked_worktree_respects_primary_reservation(self):
        self.configure_origin()
        primary = self.root
        head = git(primary, "rev-parse", "HEAD")
        git(primary, "switch", "-c", "primary-branch")
        linked = self.base / "manual-linked"
        git(primary, "worktree", "add", str(linked), "feature/test")
        state = primary.parent / f"{primary.name}-worktrees" / ".worktree-skill" / "integration-preparations"
        state.mkdir(parents=True)
        (state / "project-managed.json").write_text(json.dumps({
            "schema": 1, "kind": "integration-commit-preparation", "name": "project-managed",
            "branch": "feature/managed", "worktree": str(self.base / "managed"),
            "source_branch": "feature/test", "source_ref": "refs/heads/feature/test",
            "source_head": head, "child_head": head, "commit_order": ["source"],
            "commits": [], "token": "a" * 32}) + "\n")
        advance = git(primary, "commit-tree", git(primary, "rev-parse", "HEAD^{tree}"), "-p", head, "-m", "base advance")
        git(primary, "update-ref", "refs/remotes/origin/main", advance)
        self.root = linked
        self.authorize("create PR")
        self.begin("create-pr", pr_base="main")
        denied = self.run_helper(*self.task_args("sync"), expected=2)
        self.assertIn("Worktree owns", denied["reason"])
        self.assertEqual(git(linked, "rev-parse", "HEAD"), head)
        self.assertFalse((linked / ".git/MERGE_HEAD").exists())

    def test_pr_two_commits_and_close_without_new_user_turn(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        result = self.pr_execute(first)
        self.assertEqual(self.pr_execute(first), result)
        (self.root / "repair.txt").write_text("second repair\n")
        second = self.pr_prepare()
        self.pr_execute(second)
        self.assertEqual(git(self.root, "rev-parse", "HEAD^"), result["commit"])
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.finish()
        (self.root / "repair.txt").write_text("third repair\n")
        self.assertIn("closed", self.pr_prepare(expected=2)["reason"])

    def test_pr_failed_hook_can_retry_same_base(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o700)
        self.pr_execute(first, expected=2)
        hook.unlink()
        (self.root / "correction.txt").write_text("corrected\n")
        retry = self.pr_prepare()
        self.assertEqual(self.pr_execute(retry)["status"], "committed")

    def test_pr_origin_drift_blocks_execute_and_continuation(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        before = git(self.root, "write-tree")
        git(self.root, "remote", "set-url", "--push", "origin", "https://example.com/other/repo.git")
        self.pr_execute(first, expected=2)
        self.pr_prepare(expected=2)
        self.assertEqual(git(self.root, "write-tree"), before)

    def test_pr_rejects_untracked_history_and_unreviewed_commit(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        self.pr_execute(first)
        (self.root / "outside.txt").write_text("outside transaction\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "outside")
        (self.root / "repair.txt").write_text("repair\n")
        self.pr_prepare(expected=2)

    def test_pr_allows_forward_base_merge_then_followup(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        self.pr_execute(first)
        tree = git(self.root, "rev-parse", "refs/remotes/origin/main^{tree}")
        base = git(
            self.root,
            "commit-tree",
            tree,
            "-p",
            "refs/remotes/origin/main",
            "-m",
            "Base update",
        )
        git(self.root, "update-ref", "refs/remotes/origin/main", base)
        self.sync_base()
        (self.root / "repair.txt").write_text("repair after merge\n")
        self.pr_execute(self.pr_prepare())

    def test_pr_review_required_cannot_be_skipped(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho hook > hook.txt\ngit add hook.txt\n")
        hook.chmod(0o700)
        result = self.pr_execute(first, expected=2)
        self.assertIn("review", result["reason"])
        authorization = transaction.expected_authorization_path(self.root, "session-1")
        before = authorization.read_bytes()
        self.pr_prepare(expected=2)
        self.assertEqual(before, authorization.read_bytes())
        claim = json.loads(Path(first["claim"]).read_text())
        self.run_helper(
            "review", "--repo-root", str(self.root), "--session-id", "session-1",
            "--claim", first["claim"], "--token", first["token"],
            "--reviewed-commit", claim["commit_head"], "--reviewed-tree", claim["commit_tree"],
        )
        hook.unlink()
        (self.root / "repair.txt").write_text("reviewed followup\n")
        self.pr_execute(self.pr_prepare())

    def test_pr_preparation_authorization_crash_is_recoverable(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        self.pr_execute(first)
        (self.root / "repair.txt").write_text("repair\n")
        auth = transaction.expected_authorization_path(self.root, "session-1")
        args = transaction._parser().parse_args(
            [
                "prepare",
                "--repo-root",
                str(self.root),
                "--session-id",
                "session-1",
                "--authorization",
                str(auth),
                "--claim",
                first["claim"],
                "--requested-action",
                "create-pr",
                "--intent-sha256",
                self.request_assertions["session-1"][-1],
            ]
        )
        atomic = transaction._atomic_json

        def crash(path, value):
            atomic(path, value)
            if path == auth and value["state"] == "AUTHORIZED":
                raise RuntimeError("simulated crash")

        with mock.patch.object(transaction, "_atomic_json", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "simulated crash"):
                transaction.prepare(args)
        self.pr_execute(self.pr_prepare())

    def test_pr_exact_commit_crash_recovery_allows_next_commit(self):
        self.seed_multi_project_diff()
        self.pr_prepare(fresh=True)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "interrupted")
        recovered = self.pr_prepare()
        self.assertEqual(recovered["status"], "committed")
        (self.root / "repair.txt").write_text("next repair\n")
        self.pr_execute(self.pr_prepare())

    def test_pr_completion_preserves_fresh_ordinary_commit(self):
        self.seed_multi_project_diff()
        first = self.pr_prepare(fresh=True)
        self.pr_execute(first)
        self.finish()
        (self.root / "local.txt").write_text("ordinary commit\n")
        prepared = self.prepare()
        self.pr_execute(prepared)

    def test_pr_scope_and_predecessor_drift_fail_before_staging(self):
        for mutation in (
            "session",
            "branch",
            "base",
            "default",
            "claim-owner",
            "rewritten-base",
        ):
            with self.subTest(mutation=mutation):
                # Each case starts from its own fully owned first commit.
                if mutation != "session":
                    self.tearDown()
                    self.setUp()
                self.seed_multi_project_diff()
                first = self.pr_prepare(fresh=True)
                self.pr_execute(first)
                (self.root / "repair.txt").write_text("repair\n")
                before = git(self.root, "write-tree")
                if mutation == "session":
                    auth = transaction.expected_authorization_path(
                        self.root, "other-session"
                    )
                    self.run_helper(
                        "prepare",
                        "--repo-root",
                        str(self.root),
                        "--session-id",
                        "other-session",
                        "--authorization",
                        str(auth),
                        "--claim",
                        first["claim"],
                        "--requested-action",
                        "create-pr",
                        "--intent-sha256",
                        self.request_assertions["session-1"][-1],
                        expected=2,
                    )
                else:
                    if mutation == "branch":
                        git(self.root, "switch", "-qc", "feature/other")
                    elif mutation == "base":
                        grant = json.loads(Path(first["claim"]).read_text())[
                            "owner_evidence_path"
                        ]
                        value = json.loads(Path(grant).read_text())
                        value["base_ref"] = "refs/remotes/origin/other"
                        Path(grant).write_text(json.dumps(value))
                    elif mutation == "default":
                        git(
                            self.root,
                            "symbolic-ref",
                            "refs/remotes/origin/HEAD",
                            "refs/remotes/origin/other",
                        )
                    elif mutation == "claim-owner":
                        value = json.loads(Path(first["claim"]).read_text())
                        value.update(
                            authorization_owner="direct",
                            owner_evidence_path=None,
                            owner_evidence_sha256=None,
                        )
                        Path(first["claim"]).write_text(json.dumps(value))
                    else:
                        tree = git(self.root, "rev-parse", "HEAD^{tree}")
                        replacement = git(
                            self.root, "commit-tree", tree, "-m", "unrelated root"
                        )
                        git(
                            self.root,
                            "update-ref",
                            "refs/remotes/origin/main",
                            replacement,
                        )
                    self.pr_prepare(expected=2)
                self.assertEqual(git(self.root, "write-tree"), before)

    def seed_multi_project_diff(self) -> None:
        (self.root / "project-a" / "tracked.txt").write_text(
            "staged\n", encoding="utf-8"
        )
        git(self.root, "add", "project-a/tracked.txt")
        (self.root / "project-b" / "tracked.txt").write_text(
            "unstaged\n", encoding="utf-8"
        )
        (self.root / "project-b" / "new.txt").write_text(
            "untracked\n", encoding="utf-8"
        )

    def test_root_turn_receipts_are_nonauthorizing_and_exclude_generated_origins(self) -> None:
        base = {
            "hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
            "session_id": "session-1", "turn_id": "turn-1", "agent_type": "root",
        }
        for prompt in (
            "$commit-push", "commit and push using $commit-push",
            "please commit and push", "Could you commit everything and push this branch?",
            "Please use /skills:commit-push now", "run `$commit`",
            "Do not commit or push", "Can you discuss `$commit`?",
            "Fix the $commit-push skill; the agent told me to send $commit-push",
            "Example: run $commit", "$commit --help", "run $commit-push --help",
        ):
            with self.subTest(prompt=prompt):
                result = intent.evaluate({**base, "prompt": prompt})
                self.assertIn("Commit intent receipt only", result["hookSpecificOutput"]["additionalContext"])
                path = transaction.expected_authorization_path(self.root, "session-1")
                receipt = json.loads(path.with_name("intent.json").read_text())
                self.assertNotIn(prompt, json.dumps(receipt))
                self.assertFalse(path.exists())
                self.assertFalse(transaction.expected_claim_path(self.root).exists())
                self.assertEqual(git(self.root, "status", "--porcelain"), "")
        for excluded in (
            {"is_subagent": True}, {"stop_hook_active": True},
            {"prompt_source": "stop"}, {"prompt_source": "continuation"},
            {"prompt_source": "compaction"}, {"prompt_source": "subagent"},
            {"prompt_source": "system"}, {"prompt_source": "user", "source": "subagent"},
            {"agent_type": "worker"}, {"hook_event_name": "PreToolUse"},
        ):
            with self.subTest(excluded=excluded):
                self.assertEqual(intent.evaluate({**base, "prompt": "please commit", **excluded}), {})
        result = intent.evaluate({**base, "prompt": "hello", "cwd": str(self.base)})
        self.assert_capture_unavailable(result, "REPOSITORY_UNAVAILABLE")

    def test_retired_workflow_intake_never_grants_root_commit_authority(self) -> None:
        self.configure_origin()
        git(self.root, "switch", "-C", "main")
        head = git(self.root, "rev-parse", "HEAD")
        result = intent.evaluate({
            "hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
            "session_id": "session-1", "turn_id": "turn-1", "agent_type": "root",
            "prompt": "$sdlc-start Build the fixture through local commit and UAT.",
        })
        context = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("standalone root commit", context)
        self.assertIn("Retained historical workflow claims do not authorize", context)
        self.assertIn("archived SDLC skills are unavailable and must not be resumed", context)
        self.assertNotIn("sdlc-commit", context)
        path = transaction.expected_authorization_path(self.root, "session-1")
        self.assertTrue(path.with_name("intent.json").is_file())
        self.assertFalse(path.exists())
        self.assertFalse(transaction.expected_claim_path(self.root).exists())
        self.assertEqual(git(self.root, "branch", "--show-current"), "main")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def assert_capture_unavailable(self, result, reason):
        self.assertIs(result.get("continue"), True)
        output = result["hookSpecificOutput"]
        self.assertEqual(output["hookEventName"], "UserPromptSubmit")
        self.assertIn(f"Commit intent receipt unavailable ({reason})", output["additionalContext"])
        self.assertNotIn("--intent-sha256", output["additionalContext"])
        self.assertNotIn("Canonical authorization path:", output["additionalContext"])

    def test_root_capture_failures_report_reason_without_replacing_old_receipt(self):
        authorization = self.authorize()
        receipt = authorization.with_name("intent.json")
        before = receipt.read_bytes()
        payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                   "session_id": "session-1", "turn_id": "new-turn", "prompt": "please commit"}
        for key in ("session_id", "turn_id", "prompt"):
            for value in (None, "", "  ", [], True):
                with self.subTest(key=key, value=value):
                    result = intent.evaluate({**payload, key: value})
                    self.assert_capture_unavailable(result, "PROMPT_UNAVAILABLE" if key == "prompt"
                                                    else "NATIVE_IDENTITY_UNAVAILABLE")
                    self.assertEqual(receipt.read_bytes(), before)
                    self.assertFalse(authorization.exists())
                    self.assertFalse(transaction.expected_claim_path(self.root).exists())
                    self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_capture_git_failure_withholds_details_and_preserves_active_claim(self):
        self.seed_multi_project_diff()
        self.prepare()
        paths = (transaction.expected_authorization_path(self.root, "session-1"),
                 transaction.expected_claim_path(self.root))
        before = {path: path.read_bytes() for path in (*paths, paths[0].with_name("intent.json"))}
        status = git(self.root, "status", "--porcelain")
        payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                   "session_id": "session-1", "turn_id": "new-turn", "prompt": "private-prompt-marker"}
        with mock.patch.object(intent, "_identity", side_effect=intent.IntentError("private-error-marker")):
            result = intent.evaluate(payload)
        self.assert_capture_unavailable(result, "REPOSITORY_UNAVAILABLE")
        self.assertNotIn("private-", json.dumps(result))
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(git(self.root, "status", "--porcelain"), status)

    def test_capture_write_failure_withholds_details_and_preserves_old_receipt(self):
        authorization = self.authorize()
        receipt = authorization.with_name("intent.json")
        before = receipt.read_bytes()
        payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                   "session_id": "session-1", "turn_id": "new-turn", "prompt": "private-prompt-marker"}
        with mock.patch.object(intent, "_write", side_effect=intent.IntentError("private-error-marker")):
            result = intent.evaluate(payload)
        self.assert_capture_unavailable(result, "RECEIPT_WRITE_FAILED")
        self.assertNotIn("private-", json.dumps(result))
        self.assertEqual(receipt.read_bytes(), before)
        self.assertFalse(authorization.exists())
        self.assertFalse(transaction.expected_claim_path(self.root).exists())
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_capture_sync_failure_emits_no_context_even_after_receipt_replacement(self):
        authorization = self.authorize()
        receipt = authorization.with_name("intent.json")
        payload = {"hook_event_name": "UserPromptSubmit", "cwd": str(self.root),
                   "session_id": "session-1", "turn_id": "new-turn", "prompt": "private-prompt-marker"}
        with mock.patch.object(intent, "_fsync_directory", side_effect=OSError("private-error-marker")):
            result = intent.evaluate(payload)
        self.assert_capture_unavailable(result, "RECEIPT_WRITE_FAILED")
        self.assertNotIn("private-", json.dumps(result))
        self.assertEqual(json.loads(receipt.read_text())["turn_sha256"], intent._digest("new-turn"))
        self.assertFalse(authorization.exists())
        self.assertFalse(transaction.expected_claim_path(self.root).exists())
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_direct_begin_requires_matching_assertion_and_rejects_receipt_replay(self):
        self.seed_multi_project_diff()
        self.authorize()
        args = (
            "begin",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "commit",
        )
        before = git(self.root, "write-tree")
        self.run_helper(*args, "--intent-sha256", "f" * 64, expected=2)
        self.assertEqual(git(self.root, "write-tree"), before)
        self.begin()
        prepared = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(transaction.expected_authorization_path(self.root, "session-1")),
            "--claim",
            str(transaction.expected_claim_path(self.root)),
        )
        self.pr_execute(prepared)
        self.finish("commit")
        self.run_helper(
            *args,
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            expected=2,
        )

    def test_receipt_identity_and_default_branch_publication_are_enforced(self):
        self.seed_multi_project_diff()
        authorization = self.authorize("please commit and push")
        receipt_path = authorization.with_name("intent.json")
        receipt = json.loads(receipt_path.read_text())
        args = (
            "begin",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "commit-push",
        )
        before = git(self.root, "write-tree")
        for field in ("session_sha256", "repo_root", "base_head", "schema"):
            with self.subTest(field=field):
                changed = {**receipt, field: "f" * 64}
                receipt_path.write_bytes(transaction._stable_json(changed))
                self.run_helper(
                    *args,
                    "--intent-sha256",
                    transaction._digest_bytes(transaction._stable_json(changed)),
                    expected=2,
                )
                self.assertFalse(authorization.exists())
        receipt_path.write_bytes(transaction._stable_json(receipt))
        digest = transaction._digest_bytes(transaction._stable_json(receipt))
        blocked = self.run_helper(
            *args, "--intent-sha256", digest, "--allow-default-branch", expected=2
        )
        self.assertIn("forbid default-branch", blocked["reason"])
        receipt_path.chmod(0o644)
        self.run_helper(*args, "--intent-sha256", digest, expected=2)
        self.assertEqual(git(self.root, "write-tree"), before)

    def test_new_semantic_turn_after_consumption_and_unrelated_turn_preserves_claim(
        self,
    ) -> None:
        self.configure_origin()
        self.seed_multi_project_diff()
        prepared = self.prepare()
        authorization = transaction.expected_authorization_path(self.root, "session-1")
        consumed = authorization.read_bytes()
        self.authorize("What changed?")  # Receipt only; no helper action requested.
        self.assertEqual(authorization.read_bytes(), consumed)
        result = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "First change",
        )
        self.assertEqual(result["status"], "committed")
        (self.root / "next.txt").write_text("next change\n")
        self.authorize("please commit and push")
        args = (
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            str(transaction.expected_claim_path(self.root)),
        )
        old_digest = self.request_assertions["session-1"][-1]
        self.authorize("Could you commit everything and push this branch?")
        self.run_helper(
            *args,
            "--requested-action",
            "commit-push",
            "--intent-sha256",
            old_digest,
            expected=2,
        )
        self.begin("commit-push")
        fresh = self.run_helper(
            *args,
            "--requested-action",
            "commit-push",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
        )
        self.assertEqual(fresh["status"], "prepared")

    def test_default_branch_requires_explicit_prompt_binding(self):
        self.seed_multi_project_diff()
        git(
            self.root,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/feature/test",
        )
        self.authorize()
        args = (
            "begin",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "commit",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
        )
        blocked = self.run_helper(*args, expected=2)
        self.assertIn("default branch", blocked["reason"])
        self.run_helper(*args, "--allow-default-branch")
        prepared = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(transaction.expected_authorization_path(self.root, "session-1")),
            "--claim",
            str(transaction.expected_claim_path(self.root)),
            "--allow-default-branch",
        )
        self.assertEqual(prepared["status"], "prepared")

    def test_prepare_uses_temp_index_and_preserves_real_staging(self) -> None:
        self.seed_multi_project_diff()
        before = git(self.root, "write-tree")
        prepared = self.prepare()
        self.assertEqual(prepared["status"], "prepared")
        self.assertEqual(git(self.root, "write-tree"), before)
        self.assertNotEqual(prepared["candidate_tree"], before)
        self.assertTrue((self.root / "project-b" / "new.txt").is_file())

    def test_repository_shaping_git_environment_blocks_before_index_mutation(
        self,
    ) -> None:
        self.seed_multi_project_diff()
        authorization = self.authorize()
        self.begin()
        claim = transaction.expected_claim_path(self.root)
        real_index = git(self.root, "write-tree")
        alternate_index = self.base / "alternate-index"
        previous_index = os.environ.get("GIT_INDEX_FILE")
        os.environ["GIT_INDEX_FILE"] = str(alternate_index)
        try:
            receipt = authorization.with_name("intent.json").read_bytes()
            self.assert_capture_unavailable(
                intent.evaluate(
                    {
                        "hook_event_name": "UserPromptSubmit",
                        "cwd": str(self.root),
                        "session_id": "session-1",
                        "turn_id": "turn-env",
                        "agent_type": "root",
                        "prompt": "run $commit",
                    }
                ),
                "REPOSITORY_UNAVAILABLE",
            )
            self.assertEqual(
                authorization.with_name("intent.json").read_bytes(), receipt
            )
            blocked = self.run_helper(
                "prepare",
                "--repo-root",
                str(self.root),
                "--session-id",
                "session-1",
                "--authorization",
                str(authorization),
                "--claim",
                str(claim),
                expected=2,
            )
        finally:
            if previous_index is None:
                os.environ.pop("GIT_INDEX_FILE", None)
            else:
                os.environ["GIT_INDEX_FILE"] = previous_index
        self.assertIn("repository-shaping Git environment", str(blocked["reason"]))
        self.assertEqual(git(self.root, "write-tree"), real_index)
        self.assertFalse(alternate_index.exists())

    def test_repository_shaping_git_environment_rejects_config_and_attributes(
        self,
    ) -> None:
        for name, value in (
            ("GIT_COMMON_DIR", ""),
            ("GIT_CONFIG_GLOBAL", "attacker-controlled"),
            ("GIT_CONFIG_KEY_0", "attacker-controlled"),
            ("GIT_ATTR_SOURCE", "attacker-controlled"),
            ("GIT_OBJECT_DIRECTORY", "attacker-controlled"),
        ):
            previous = os.environ.get(name)
            os.environ[name] = value
            try:
                with self.subTest(name=name):
                    with self.assertRaises(intent.IntentError):
                        intent._git_environment()
                    with self.assertRaises(transaction.TransactionError):
                        transaction._git_environment()
            finally:
                if previous is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = previous

    def test_execute_commits_all_projects_as_one_exact_direct_child(self) -> None:
        self.seed_multi_project_diff()
        base_head = git(self.root, "rev-parse", "HEAD")
        prepared = self.prepare()
        result = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Commit complete repository change",
        )
        self.assertEqual(result["status"], "committed")
        self.assertEqual(git(self.root, "rev-parse", "HEAD^"), base_head)
        self.assertEqual(
            git(self.root, "rev-parse", "HEAD^{tree}"), prepared["candidate_tree"]
        )
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        replayed = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Commit complete repository change",
        )
        self.assertEqual(replayed["commit"], result["commit"])
        self.assertEqual(
            git(self.root, "rev-list", "--count", f"{base_head}..HEAD"), "1"
        )

    def test_drift_stales_claim_before_real_index_mutation(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        real_index = git(self.root, "write-tree")
        (self.root / "project-b" / "new.txt").write_text("drift\n", encoding="utf-8")
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Should not commit",
            expected=2,
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["code"], "candidate_changed")
        self.assertEqual(git(self.root, "write-tree"), real_index)

        refreshed = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(transaction.expected_authorization_path(self.root, "session-1")),
            "--claim",
            str(prepared["claim"]),
        )
        self.assertEqual(refreshed["status"], "prepared")
        self.assertNotEqual(refreshed["candidate_tree"], prepared["candidate_tree"])

    def test_unsafe_private_claim_mode_blocks_before_index_mutation(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        real_index = git(self.root, "write-tree")
        Path(str(prepared["claim"])).chmod(0o644)
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Must not use unsafe state",
            expected=2,
        )
        self.assertIn("claim path is unsafe", str(blocked["reason"]))
        self.assertEqual(git(self.root, "write-tree"), real_index)

    def test_authorization_tamper_blocks_before_index_mutation(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        real_index = git(self.root, "write-tree")
        claim = json.loads(Path(prepared["claim"]).read_text())
        authorization_path = transaction._attempt_authorization_path(claim)
        authorization = json.loads(authorization_path.read_text(encoding="utf-8"))
        authorization["prompt_sha256"] = "f" * 64
        authorization_path.write_text(
            json.dumps(authorization, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        authorization_path.chmod(0o600)
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Must not use modified authorization",
            expected=2,
        )
        self.assertIn("authorization digest", str(blocked["reason"]))
        self.assertEqual(git(self.root, "write-tree"), real_index)

    def test_hook_modified_commit_tree_requires_review(self) -> None:
        self.seed_multi_project_diff()
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text(
            "#!/bin/sh\nprintf 'hooked\\n' > project-a/hook.txt\ngit add project-a/hook.txt\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)
        prepared = self.prepare()
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Hook changes tree",
            expected=2,
        )
        self.assertEqual(blocked["status"], "blocked")
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "REVIEW_REQUIRED")
        reviewed_commit = git(self.root, "rev-parse", "HEAD")
        reviewed_tree = git(self.root, "rev-parse", "HEAD^{tree}")
        self.assertEqual(claim["commit_head"], reviewed_commit)
        self.assertEqual(claim["commit_tree"], reviewed_tree)
        rejected = self.run_helper(
            "review",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-commit",
            reviewed_commit,
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            expected=2,
        )
        self.assertIn("reviewed commit", str(rejected["reason"]))
        completed = self.run_helper(
            "review",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-commit",
            reviewed_commit,
            "--reviewed-tree",
            reviewed_tree,
        )
        self.assertEqual(completed["status"], "committed")
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "COMMITTED")

    def test_hook_modified_post_commit_rebinds_review_to_fresh_session(self) -> None:
        self.seed_multi_project_diff()
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text(
            "#!/bin/sh\nprintf 'hooked\\n' > project-a/hook.txt\ngit add project-a/hook.txt\n",
            encoding="utf-8",
        )
        hook.chmod(0o755)
        prepared = self.prepare()
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "hook changed tree before claim persistence")
        actual_commit = git(self.root, "rev-parse", "HEAD")
        actual_tree = git(self.root, "rev-parse", "HEAD^{tree}")
        self.assertNotEqual(actual_tree, prepared["candidate_tree"])

        authorization = self.authorize(
            "$commit Recover hook-modified transaction",
            session_id="session-2",
            turn_id="turn-2",
        )
        self.begin(session="session-2")
        rebound = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--authorization",
            str(authorization),
            "--claim",
            str(prepared["claim"]),
        )
        self.assertEqual(rebound["status"], "review-required")
        self.assertEqual(rebound["commit"], actual_commit)
        self.assertEqual(rebound["tree"], actual_tree)

        completed = self.run_helper(
            "review",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(rebound["token"]),
            "--reviewed-commit",
            actual_commit,
            "--reviewed-tree",
            actual_tree,
        )
        self.assertEqual(completed["status"], "committed")

    def test_failed_commit_hook_retries_under_original_task(self) -> None:
        self.seed_multi_project_diff()
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        prepared = self.prepare()
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Hook rejects commit",
            expected=2,
        )
        self.assertEqual(blocked["code"], "no_commit_failure")
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "STALE")

        (self.root / ".git/hooks/pre-commit").unlink()
        retry = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(transaction.expected_authorization_path(self.root, "session-1")),
            "--claim",
            prepared["claim"],
        )
        self.assertNotEqual(prepared["token"], retry["token"])
        self.pr_execute(retry)

    def test_exact_staged_kill_window_recovers_without_duplicate_commit(self) -> None:
        self.seed_multi_project_diff()
        base_head = git(self.root, "rev-parse", "HEAD")
        prepared = self.prepare()
        git(self.root, "add", "-A")
        self.assertEqual(git(self.root, "write-tree"), prepared["candidate_tree"])
        authorization = self.authorize(
            "$commit Recover exact staged transaction",
            session_id="session-2",
            turn_id="turn-2",
        )
        self.begin(session="session-2")
        rebound = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--authorization",
            str(authorization),
            "--claim",
            str(prepared["claim"]),
        )
        self.assertEqual(rebound["candidate_tree"], prepared["candidate_tree"])
        self.assertEqual(
            json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))[
                "state"
            ],
            "STAGED",
        )
        rejected = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Old token must not commit",
            expected=2,
        )
        self.assertIn("token does not match", str(rejected["reason"]))
        committed = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(rebound["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Recover exact staged transaction",
        )
        self.assertEqual(committed["status"], "committed")
        self.assertEqual(
            git(self.root, "rev-list", "--count", f"{base_head}..HEAD"), "1"
        )

    def test_post_commit_kill_window_reconciles_from_fresh_session(self) -> None:
        self.seed_multi_project_diff()
        base_head = git(self.root, "rev-parse", "HEAD")
        prepared = self.prepare()
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "commit completed before claim persistence")
        committed_head = git(self.root, "rev-parse", "HEAD")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

        authorization = self.authorize(
            "$commit Recover completed transaction",
            session_id="session-2",
            turn_id="turn-2",
        )
        self.begin(session="session-2")
        recovered = self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-2",
            "--authorization",
            str(authorization),
            "--claim",
            str(prepared["claim"]),
        )

        self.assertEqual(recovered["status"], "committed")
        self.assertEqual(recovered["commit"], committed_head)
        self.assertEqual(recovered["tree"], prepared["candidate_tree"])
        self.assertEqual(
            git(self.root, "rev-list", "--count", f"{base_head}..HEAD"), "1"
        )
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "COMMITTED")

    def test_unrelated_history_movement_stales_instead_of_trapping_review(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "outside transaction")
        git(self.root, "commit", "--allow-empty", "-qm", "second outside commit")
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Must not duplicate outside history",
            expected=2,
        )
        self.assertIn("request a fresh commit", str(blocked["reason"]))
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "STALE")

    def test_merge_commit_is_not_an_exact_direct_child(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        git(self.root, "restore", "--staged", "--worktree", ".")
        (self.root / "project-b" / "new.txt").unlink()
        git(self.root, "switch", "-qc", "side")
        (self.root / "side.txt").write_text("side\n", encoding="utf-8")
        git(self.root, "add", "side.txt")
        git(self.root, "commit", "-qm", "side parent")
        git(self.root, "switch", "-q", "feature/test")
        git(self.root, "merge", "--no-ff", "-qm", "merge side", "side")
        self.assertEqual(
            len(git(self.root, "rev-list", "--parents", "-n", "1", "HEAD").split()),
            3,
        )

        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Must reject merge history",
            expected=2,
        )
        self.assertIn("request a fresh commit", str(blocked["reason"]))
        claim = json.loads(Path(str(prepared["claim"])).read_text(encoding="utf-8"))
        self.assertEqual(claim["state"], "STALE")

    def test_active_worktree_preparation_blocks_direct_execute(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        state = (
            self.root.parent
            / f"{self.root.name}-worktrees"
            / ".worktree-skill"
            / "integration-preparations"
        )
        state.mkdir(parents=True)
        (state / "project-managed.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "kind": "integration-commit-preparation",
                    "name": "project-managed",
                    "branch": "feature/managed",
                    "worktree": str(self.root.parent / "managed"),
                    "source_branch": "feature/test",
                    "source_ref": "refs/heads/feature/test",
                    "source_head": git(self.root, "rev-parse", "HEAD"),
                    "child_head": git(self.root, "rev-parse", "HEAD"),
                    "commit_order": ["source"],
                    "commits": [],
                    "token": "a" * 32,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        blocked = self.run_helper(
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Do not compete with Worktree",
            expected=2,
        )
        self.assertIn("Worktree owns this source ref", str(blocked["reason"]))
        self.assertNotEqual(git(self.root, "status", "--porcelain"), "")

    def test_corrupt_worktree_coordination_records_fail_closed(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        real_index = git(self.root, "write-tree")
        state = self.root.parent / f"{self.root.name}-worktrees" / ".worktree-skill"
        for directory in ("integration-preparations", "reservations"):
            with self.subTest(directory=directory):
                record_root = state / directory
                record_root.mkdir(parents=True, exist_ok=True)
                record = record_root / "project-corrupt.json"
                record.write_text('{"schema": 1}\n', encoding="utf-8")
                blocked = self.run_helper(
                    "execute",
                    "--repo-root",
                    str(self.root),
                    "--session-id",
                    "session-1",
                    "--claim",
                    str(prepared["claim"]),
                    "--token",
                    str(prepared["token"]),
                    "--reviewed-tree",
                    str(prepared["candidate_tree"]),
                    "--message",
                    "Malformed Worktree state must block",
                    expected=2,
                )
                self.assertIn("Worktree", str(blocked["reason"]))
                self.assertEqual(git(self.root, "write-tree"), real_index)
                record.unlink()

    def test_missing_owner_state_cannot_release_managed_namespace(self) -> None:
        child = self.base / "repo-worktrees" / "unclaimed-delivery"
        child.parent.mkdir()
        git(self.root, "worktree", "add", "-qb", "feature/unclaimed", str(child))
        with self.assertRaisesRegex(transaction.TransactionError, "no verified owner release"):
            transaction._managed_worktree_name(self.root, child)

    def test_direct_authorization_cannot_commit_a_managed_worktree_child(self) -> None:
        child = self.base / "repo-worktrees" / "managed-child"
        child.parent.mkdir()
        git(self.root, "worktree", "add", "-qb", "feature/managed", str(child))
        (child / "project-a" / "tracked.txt").write_text("managed\n", encoding="utf-8")
        child_head = git(child, "rev-parse", "HEAD")
        worktree_state.write_manifest(
            self.root,
            worktree_state.Manifest(
                schema=worktree_state.SCHEMA,
                status="active",
                name="project-managed",
                branch="feature/managed",
                primary=str(self.root),
                worktree=str(child.resolve()),
                scope="project-a",
                base=child_head,
                task_slug="managed",
                source_branch="feature/test",
                source_ref="refs/heads/feature/test",
                expected_head=child_head,
            ),
        )
        result = intent.evaluate(
            {
                "hook_event_name": "UserPromptSubmit",
                "cwd": str(child),
                "session_id": "session-1",
                "turn_id": "turn-1",
                "prompt": "$commit Managed child must stay delegated",
                "agent_type": "root",
            }
        )
        self.assertIn("Commit intent receipt only", str(result))
        authorization = transaction.expected_authorization_path(child, "session-1")
        receipt = json.loads(authorization.with_name("intent.json").read_text())
        self.request_assertions["session-1"] = (
            "--requested-action",
            "commit",
            "--intent-sha256",
            transaction._digest_bytes(transaction._stable_json(receipt)),
        )
        claim = transaction.expected_claim_path(child)
        self.run_helper(
            "prepare",
            "--repo-root",
            str(child),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            str(claim),
            expected=2,
        )
        denied = self.run_helper(
            "begin",
            "--repo-root",
            str(child),
            "--session-id",
            "session-1",
            "--requested-action",
            "commit",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            expected=2,
        )
        self.assertIn("Worktree", denied["reason"])

    def test_corrupt_worktree_manifest_blocks_direct_prepare(self) -> None:
        self.seed_multi_project_diff()
        real_index = git(self.root, "write-tree")
        state = self.root.parent / f"{self.root.name}-worktrees" / ".worktree-skill"
        state.mkdir(parents=True)
        (state / "project-corrupt.json").write_text('{"schema": 4}\n', encoding="utf-8")
        authorization = self.authorize()
        self.run_helper(
            "prepare",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--authorization",
            str(authorization),
            "--claim",
            str(transaction.expected_claim_path(self.root)),
            expected=2,
        )
        denied = self.run_helper(
            "begin",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "commit",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            expected=2,
        )
        self.assertIn("Worktree", denied["reason"])
        self.assertEqual(git(self.root, "write-tree"), real_index)

    def test_worktree_and_direct_execute_share_repository_lock(self) -> None:
        self.seed_multi_project_diff()
        prepared = self.prepare()
        environment = os.environ.copy()
        environment["CODEX_HOME"] = str(self.codex_home)
        command = [
            "python3",
            str(HELPER),
            "execute",
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--claim",
            str(prepared["claim"]),
            "--token",
            str(prepared["token"]),
            "--reviewed-tree",
            str(prepared["candidate_tree"]),
            "--message",
            "Serialize Worktree and direct commit",
        ]
        with worktree_interop.commit_repository_lock(self.root):
            process = subprocess.Popen(
                command,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=environment,
            )
            time.sleep(0.2)
            self.assertIsNone(process.poll())
        stdout, stderr = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 0, stderr or stdout)
        self.assertEqual(json.loads(stdout)["status"], "committed")

    def test_obsolete_implement_worker_evidence_is_rejected_unchanged(
        self,
    ) -> None:
        self.seed_multi_project_diff()
        assignment_sha256 = "a" * 64
        plane = self.codex_home / "implement" / "runs" / "task-1.json"
        plane.parent.mkdir(parents=True, mode=0o700)
        plane.write_text(
            json.dumps(
                {
                    "state": "running",
                    "base_commit": git(self.root, "rev-parse", "HEAD"),
                    "worker_session_sha256": transaction._digest_text("session-1"),
                    "assignment_sha256": assignment_sha256,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        plane.chmod(0o600)
        identity = transaction._identity(self.root)
        authorization = transaction.expected_authorization_path(self.root, "session-1")
        authorization.parent.mkdir(parents=True, mode=0o700)
        authorization.write_text(
            json.dumps(
                {
                    "schema": transaction.AUTH_SCHEMA,
                    "state": "AUTHORIZED",
                    "repo_root": identity["repo_root"],
                    "worktree": identity["worktree"],
                    "common_dir": identity["common_dir"],
                    "ref": identity["ref"],
                    "base_head": identity["head"],
                    "session_sha256": transaction._digest_text("session-1"),
                    "turn_sha256": assignment_sha256,
                    "prompt_sha256": assignment_sha256,
                    "owner": "implement",
                    "owner_evidence_path": str(plane),
                    "owner_evidence_sha256": assignment_sha256,
                    "allow_default_branch": False,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        authorization.chmod(0o600)
        claim = transaction.expected_claim_path(self.root)
        before = {path: path.read_bytes() for path in (plane, authorization)}
        original_head = git(self.root, "rev-parse", "HEAD")
        original_index = git(self.root, "write-tree")
        blocked = self.run_helper(
            "prepare", "--repo-root", str(self.root), "--session-id", "session-1",
            "--authorization", str(authorization), "--claim", str(claim), expected=2,
        )
        self.assertIn("owner is invalid", blocked["reason"])
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), original_head)
        self.assertEqual(git(self.root, "write-tree"), original_index)
        self.assertFalse(claim.exists())


class CheckoutCompletionTest(TransactionFixture):
    def completion_args(self, command, *extra):
        return [
            command,
            "--repo-root",
            str(self.root),
            "--session-id",
            "session-1",
            "--requested-action",
            "create-pr",
            "--intent-sha256",
            self.request_assertions["session-1"][-1],
            *extra,
        ]

    def remote_fixture(self, *, original="feature/test"):
        self.remote = self.base / "origin.git"
        git(self.root, "init", "--bare", str(self.remote))
        git(self.root, "remote", "add", "origin", str(self.remote))
        git(self.root, "branch", "trunk")
        git(self.root, "push", "origin", "trunk")
        git(
            self.root,
            "symbolic-ref",
            "refs/remotes/origin/HEAD",
            "refs/remotes/origin/trunk",
        )
        self.seed = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "-c", "remote-pr")
        (self.root / "change.txt").write_text("PR content\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "PR work")
        self.pr_head = git(self.root, "rev-parse", "HEAD")
        git(self.root, "push", "origin", "remote-pr")
        git(self.root, "switch", original)
        git(self.root, "branch", "-D", "remote-pr")
        self.authorize("Review and merge the selected PR")
        self.begin("create-pr", pr_base="trunk", target=["remote-pr"])

    def squash_remote(self):
        clone = self.base / "writer"
        git(self.root, "clone", "--branch", "trunk", str(self.remote), str(clone))
        git(clone, "config", "user.name", "Test")
        git(clone, "config", "user.email", "test@example.com")
        git(clone, "merge", "--squash", "origin/remote-pr")
        git(clone, "commit", "-qm", "Squashed result")
        self.result = git(clone, "rev-parse", "HEAD")
        git(clone, "push", "origin", "trunk")

    def test_remote_only_squash_completion(self):
        self.remote_fixture()
        self.squash_remote()
        self.run_helper(
            *self.completion_args(
                "complete-checkout",
                "--mode",
                "record-merge",
                "--merged-target",
                "remote-pr",
                "--result-sha",
                self.result,
            )
        )
        result = self.run_helper(
            *self.completion_args("complete-checkout", "--mode", "finalize")
        )
        self.assertEqual(result["checkout"], "refs/heads/feature/test")
        for branch in ("trunk", "feature/test"):
            self.assertEqual(git(self.root, "rev-parse", branch), self.result)
        self.assertNotIn(
            "refs/heads/remote-pr",
            git(self.root, "for-each-ref", "--format=%(refname)", "refs/heads"),
        )
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.assertEqual(self.finish()["status"], "completed")

    def complete(self, mode="finalize", expected=0):
        return self.run_helper(
            *self.completion_args("complete-checkout", "--mode", mode),
            expected=expected,
        )

    def checkout(self):
        return self.run_helper(
            *self.completion_args("checkout-target", "--branch", "remote-pr")
        )

    def record_merge(self):
        return self.run_helper(
            *self.completion_args(
                "complete-checkout",
                "--mode",
                "record-merge",
                "--merged-target",
                "remote-pr",
                "--result-sha",
                self.result,
            )
        )

    def test_zero_repair_review_and_closed_grant(self):
        self.remote_fixture()
        self.assertEqual(self.finish()["status"], "completed")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertIsNone(transaction._local_head(self.root, "refs/heads/remote-pr"))
        self.assertEqual(self.complete(expected=2)["code"], "task_closed")

    def test_pause_switch_back_resume_reuses_saved_scope(self):
        self.remote_fixture()
        self.checkout()
        self.complete("pause")
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)
        self.run_helper(*self.completion_args("begin"))
        self.checkout()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.pr_head)
        self.finish()
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")

    def test_create_from_default_keeps_new_feature_and_carries_dirty_work(self):
        self.configure_origin()
        git(self.root, "switch", "-c", "main")
        (self.root / "local.txt").write_text("preserve me\n")
        self.authorize("create a PR")
        self.begin("create-pr", pr_base="main", target=["new-feature"])
        self.run_helper(
            *self.completion_args("checkout-target", "--branch", "new-feature")
        )
        self.assertEqual((self.root / "local.txt").read_text(), "preserve me\n")
        self.assertEqual(self.complete(expected=2)["code"], "candidate_changed")
        self.pr_execute(self.pr_prepare())
        self.finish()
        self.assertEqual(git(self.root, "branch", "--show-current"), "new-feature")

    def test_original_default_alias_updates_once(self):
        self.remote_fixture(original="trunk")
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(list(result["updates"]), ["refs/heads/trunk"])
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.result)
        self.finish()

    def test_diverged_original_preserves_history(self):
        # Establish unique original history before intake.
        (self.root / "unique.txt").write_text("unique\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "unique original")
        unique = git(self.root, "rev-parse", "HEAD")
        # Base and PR branch must predate the unique original commit.
        git(self.root, "branch", "original-unique")
        git(self.root, "switch", "--detach", "HEAD~1")
        git(self.root, "switch", "-c", "base-start")
        self.remote_fixture(original="original-unique")
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(
            result["updates"]["refs/heads/original-unique"]["status"], "diverged"
        )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), unique)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.result)
        self.finish()

    def test_missing_default_stays_absent(self):
        self.remote_fixture()
        self.finish(outcome="cancelled")
        git(self.root, "branch", "-D", "trunk")
        self.authorize("merge remote PR")
        self.begin("create-pr", pr_base="trunk", target=["remote-pr"])
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "missing")
        self.assertIsNone(transaction._local_head(self.root, "refs/heads/trunk"))
        self.finish()

    def test_missing_original_and_concurrent_ref_movement_block(self):
        self.remote_fixture()
        self.checkout()
        git(self.root, "branch", "-D", "feature/test")
        self.assertEqual(self.complete(expected=2)["code"], "history_changed")
        self.assertEqual(git(self.root, "branch", "--show-current"), "remote-pr")
        git(self.root, "branch", "feature/test", self.pr_head)
        self.assertEqual(self.complete(expected=2)["code"], "history_changed")

    def test_dirty_staged_untracked_and_active_operation_block(self):
        self.remote_fixture()
        self.checkout()
        path = self.root / "project-a/tracked.txt"
        original = path.read_text()
        path.write_text("dirty\n")
        self.assertEqual(self.complete(expected=2)["code"], "candidate_changed")
        git(self.root, "add", "-A")
        self.assertEqual(self.complete(expected=2)["code"], "candidate_changed")
        # Test fixture cleanup, not a product recovery operation.
        git(self.root, "reset", "--hard", "HEAD")
        extra = self.root / "untracked.txt"
        extra.write_text("untracked\n")
        self.complete(expected=2)
        self.assertEqual(extra.read_text(), "untracked\n")
        extra.unlink()
        marker = self.root / ".git/CHERRY_PICK_HEAD"
        marker.write_text(self.seed + "\n")
        self.complete(expected=2)
        self.assertTrue(marker.exists())
        self.assertEqual(path.read_text(), original)

    def test_ignored_collision_on_checkout_preserves_file(self):
        self.remote_fixture()
        (self.root / ".git/info/exclude").write_text("change.txt\n")
        (self.root / "change.txt").write_text("ignored user content\n")
        self.run_helper(
            *self.completion_args("checkout-target", "--branch", "remote-pr"),
            expected=2,
        )
        self.assertEqual(
            (self.root / "change.txt").read_text(), "ignored user content\n"
        )
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")

    def registered_default(self):
        self.remote_fixture()
        foreign = self.base / "other checkout"
        git(self.root, "worktree", "add", str(foreign), "trunk")
        self.squash_remote()
        self.record_merge()
        return foreign

    def test_registered_default_advances_its_index_and_files(self):
        foreign = self.registered_default()
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "fast-forwarded")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.result)
        self.assertEqual(git(foreign, "write-tree"), git(foreign, "rev-parse", "HEAD^{tree}"))
        self.assertEqual((foreign / "change.txt").read_text(), "PR content\n")
        self.assertEqual(git(foreign, "status", "--porcelain"), "")
        self.assertEqual(git(self.root, "symbolic-ref", "--short", "HEAD"), "feature/test")
        self.assertEqual(self.finish()["status"], "completed")

    def test_default_disposition_distinguishes_equal_ahead_and_diverged(self):
        self.remote_fixture()
        self.squash_remote()
        git(self.root, "fetch", "--no-write-fetch-head", "origin", self.result)
        grant = {"default_ref": "refs/remotes/origin/trunk"}
        for before, remote, expected in (
            (self.seed, self.seed, "unchanged"), (self.result, self.seed, "local-ahead"),
            (self.pr_head, self.result, "diverged"),
        ):
            with self.subTest(expected=expected):
                git(self.root, "update-ref", "refs/heads/trunk", before)
                status, _ = transaction._completion_disposition(self.root, grant, "refs/heads/trunk", before, remote)
                self.assertEqual(status, expected)
                self.assertEqual(git(self.root, "rev-parse", "trunk"), before)

    def test_dirty_registered_default_keeps_its_files_and_commit(self):
        foreign = self.registered_default()
        (foreign / "keep.txt").write_text("local work")
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "dirty-checkout")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.seed)
        self.assertEqual((foreign / "keep.txt").read_text(), "local work")
        self.finish()

    def test_locked_registered_default_is_skipped(self):
        foreign = self.registered_default()
        git(self.root, "worktree", "lock", str(foreign))
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "locked-or-prunable")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.seed)

    def test_completed_foreign_update_detects_new_local_work(self):
        foreign = self.registered_default()
        self.complete()
        (foreign / "keep.txt").write_text("new user change")
        self.run_helper(*self.completion_args("finish", "--outcome", "completed"), expected=2)
        self.assertEqual((foreign / "keep.txt").read_text(), "new user change")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.result)

    def test_interrupted_foreign_merge_reconciles_exactly_once(self):
        foreign = self.registered_default()
        args = transaction._parser().parse_args(self.completion_args("complete-checkout", "--mode", "finalize"))
        run_git = transaction._run_git
        def interrupt(root, arguments, **kwargs):
            result = run_git(root, arguments, **kwargs)
            if root == foreign and arguments[:2] == ("merge", "--ff-only"):
                raise RuntimeError("after external fast-forward")
            return result
        with mock.patch.object(transaction, "_run_git", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "after external fast-forward"):
                transaction.complete_checkout(args)
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.result)
        completed = self.complete()
        self.assertEqual(len([e for e in completed["effects"] if e["kind"] == "worktree-fast-forward"]), 1)
        self.finish()

    def test_retry_in_primary_default_rechecks_merge_options(self):
        self.remote_fixture(original="trunk")
        self.squash_remote()
        self.record_merge()
        args = transaction._parser().parse_args(self.completion_args("complete-checkout", "--mode", "finalize"))
        run_git = transaction._run_git
        def interrupt(root, arguments, **kwargs):
            if arguments[:2] == ("merge", "--ff-only"):
                raise RuntimeError("stop before fast-forward")
            return run_git(root, arguments, **kwargs)
        with mock.patch.object(transaction, "_run_git", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "stop before fast-forward"):
                transaction.complete_checkout(args)
        git(self.root, "config", "branch.trunk.mergeOptions", "--squash")
        self.assertIn("unsafe-merge-options", self.complete(expected=2)["reason"])
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        git(self.root, "config", "--unset", "branch.trunk.mergeOptions")
        self.assertEqual(self.complete()["updates"]["refs/heads/trunk"]["status"], "fast-forwarded")

    def test_ignored_collision_in_registered_default_stays_local(self):
        foreign = self.registered_default()
        (self.root / ".git/info/exclude").write_text("change.txt\n")
        (foreign / "change.txt").write_text("ignored user file")
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "local-file-collision")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.seed)
        self.assertEqual((foreign / "change.txt").read_text(), "ignored user file")

    def test_detached_operation_preserves_default(self):
        foreign = self.registered_default()
        git(foreign, "switch", "--detach")
        gitdir = Path(git(foreign, "rev-parse", "--absolute-git-dir"))
        for marker, contents in (("rebase-merge/head-name", "refs/heads/trunk"), ("BISECT_START", "trunk")):
            with self.subTest(marker=marker):
                record = gitdir / marker
                record.parent.mkdir(exist_ok=True)
                record.write_text(contents + "\n")
                self.assertTrue(transaction._reserved_by_git_operation(self.root, "refs/heads/trunk"))
                self.assertFalse(transaction._reserved_by_git_operation(self.root, "refs/heads/feature/test"))
                record.unlink()
        (gitdir / "BISECT_START").write_text("trunk\n")
        self.assertEqual(self.complete()["updates"]["refs/heads/trunk"]["status"], "git-operation")
        self.assertEqual(git(foreign, "rev-parse", "trunk"), self.seed)

    def test_hidden_default_index_is_skipped(self):
        foreign = self.registered_default()
        git(foreign, "update-index", "--assume-unchanged", "project-a/tracked.txt")
        (foreign / "project-a/tracked.txt").write_text("hidden local work")
        result = self.complete()
        self.assertEqual(result["updates"]["refs/heads/trunk"]["status"], "hidden-index-entries")
        self.assertEqual(git(foreign, "rev-parse", "HEAD"), self.seed)

    def test_fetch_failure_switches_back_and_records_skips(self):
        self.remote_fixture()
        self.checkout()
        self.squash_remote()
        self.record_merge()
        self.remote.rename(self.base / "unavailable.git")
        result = self.complete()
        self.assertEqual(result["fetch"], "unavailable")
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.finish()

    def test_merged_target_cannot_reenter_repairs(self):
        self.remote_fixture()
        self.checkout()
        self.squash_remote()
        self.record_merge()
        self.assertEqual(self.pr_prepare(expected=2)["code"], "task_consumed")
        self.assertEqual(
            self.run_helper(*self.task_args("sync"), expected=2)["code"],
            "task_consumed",
        )
        self.assertEqual(
            self.run_helper(
                *self.completion_args("checkout-target", "--branch", "remote-pr"),
                expected=2,
            )["code"],
            "task_consumed",
        )

    def test_partial_batch_keeps_unfinished_original_head(self):
        self.remote_fixture()
        self.finish(outcome="cancelled")
        self.authorize("merge both selected PRs")
        self.begin("create-pr", pr_base="trunk", target=["remote-pr", "feature/test"])
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(
            result["updates"]["refs/heads/feature/test"]["status"], "unfinished-target"
        )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.result)

    def test_publication_policy_never_updates_local_branches(self):
        self.remote_fixture()
        self.finish(outcome="cancelled")
        self.authorize("publish release")
        self.begin(
            "create-pr",
            pr_base="trunk",
            target=["remote-pr"],
            checkout_policy="preserve",
        )
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(result["fetch"], "not-applicable")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)
        self.finish()

    def test_interrupt_before_and_after_each_effect_resumes_exactly(self):
        self.remote_fixture()
        self.squash_remote()
        self.record_merge()
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "finalize")
        )
        original_run = transaction._run_git
        for command in ("merge", "update-ref"):
            for when in ("before", "after"):
                seen = []

                def crash(root, arguments, **kwargs):
                    if arguments[0] == command and not seen:
                        seen.append(True)
                        if when == "after":
                            original_run(root, arguments, **kwargs)
                        raise RuntimeError("injected effect interruption")
                    return original_run(root, arguments, **kwargs)

                with mock.patch.object(transaction, "_run_git", side_effect=crash):
                    # The first applicable effect is interrupted; already-finished
                    # effects are not repeated on later replay.
                    try:
                        transaction.complete_checkout(args)
                    except RuntimeError:
                        pass
                if seen:
                    pending = json.loads(
                        Path(self.task_contexts["session-1"]["task"])
                        .with_suffix(".state.json")
                        .read_text()
                    )["completion"]["pending"]
                    self.assertIsNotNone(pending)
        result = self.complete()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.result)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.result)
        self.assertEqual(len(result["effects"]), 2)
        self.finish()

    def test_interrupted_target_creation_and_switch_replay(self):
        self.remote_fixture()
        args = transaction._parser().parse_args(
            self.completion_args("checkout-target", "--branch", "remote-pr")
        )
        original_run = transaction._run_git
        for command in ("update-ref", "switch"):
            for when in ("before", "after"):
                seen = []

                def crash(root, arguments, **kwargs):
                    if arguments[0] == command and not seen:
                        seen.append(True)
                        if when == "after":
                            original_run(root, arguments, **kwargs)
                        raise RuntimeError("interrupted effect")
                    return original_run(root, arguments, **kwargs)

                with mock.patch.object(transaction, "_run_git", side_effect=crash):
                    with self.assertRaises(RuntimeError):
                        transaction.checkout_target(args)
                self.assertTrue(seen)
        self.checkout()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.pr_head)
        self.finish()

    def test_finish_requires_completion_and_rejects_post_completion_drift(self):
        self.remote_fixture()
        self.run_helper(
            *self.completion_args("finish", "--outcome", "completed"), expected=2
        )
        self.complete()
        git(self.root, "update-ref", "refs/heads/trunk", self.pr_head)
        self.run_helper(
            *self.completion_args("finish", "--outcome", "completed"), expected=2
        )

    def test_unrelated_fetch_head_cannot_select_completion_tip(self):
        self.remote_fixture()
        self.squash_remote()
        self.record_merge()
        # Make the result object locally available, then an unrelated descendant.
        git(self.root, "fetch", "origin")
        wrong = git(
            self.root,
            "commit-tree",
            git(self.root, "rev-parse", f"{self.result}^{{tree}}"),
            "-p",
            self.result,
            "-m",
            "unrelated other branch",
        )
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "finalize")
        )
        original_run = transaction._run_git

        def concurrent_fetch(root, arguments, **kwargs):
            result = original_run(root, arguments, **kwargs)
            if arguments[0] == "fetch":
                (self.root / ".git/FETCH_HEAD").write_text(wrong + "\t\tother branch\n")
            return result

        with mock.patch.object(transaction, "_run_git", side_effect=concurrent_fetch):
            transaction.complete_checkout(args)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.result)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.result)
        self.finish()

    def test_result_not_contained_allows_only_switch_back(self):
        self.remote_fixture()
        self.checkout()
        self.result = self.pr_head  # Unmerged PR ancestry is not squash result proof.
        self.record_merge()
        result = self.complete()
        self.assertEqual(result["fetch"], "unavailable")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)
        self.finish()

    def test_original_is_squash_merged_target_preserves_unique_commits(self):
        self.remote_fixture()
        self.finish(outcome="cancelled")
        git(self.root, "switch", "trunk")
        git(self.root, "update-ref", "refs/heads/feature/test", self.pr_head, self.seed)
        git(self.root, "switch", "feature/test")
        git(self.root, "push", "origin", "feature/test")
        self.authorize("merge current PR")
        self.begin("create-pr", pr_base="trunk", target=["feature/test"])
        self.squash_remote()
        self.run_helper(
            *self.completion_args(
                "complete-checkout",
                "--mode",
                "record-merge",
                "--merged-target",
                "feature/test",
                "--result-sha",
                self.result,
            )
        )
        result = self.complete()
        self.assertEqual(
            result["updates"]["refs/heads/feature/test"]["status"], "diverged"
        )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.pr_head)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.result)
        self.finish()

    def test_nondefault_merge_does_not_refresh_default_or_original(self):
        self.remote_fixture()
        self.finish(outcome="cancelled")
        git(self.root, "push", "origin", "trunk:refs/heads/release")
        git(self.root, "fetch", "origin")
        self.authorize("review nondefault PR")
        self.begin("create-pr", pr_base="release", target=["remote-pr"])
        self.checkout()
        self.squash_remote()
        self.record_merge()
        result = self.complete()
        self.assertEqual(result["fetch"], "not-applicable")
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)

    def test_ref_race_is_rejected_without_overwriting_new_head(self):
        self.remote_fixture()
        self.squash_remote()
        self.record_merge()
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "finalize")
        )
        original_run = transaction._run_git
        seen = []

        def move_ref(root, arguments, **kwargs):
            if (
                arguments[:3] == ("update-ref", "--no-deref", "refs/heads/trunk")
                and not seen
            ):
                seen.append(True)
                git(
                    self.root, "update-ref", "refs/heads/trunk", self.pr_head, self.seed
                )
            return original_run(root, arguments, **kwargs)

        with mock.patch.object(transaction, "_run_git", side_effect=move_ref):
            with self.assertRaises(transaction.TransactionError):
                transaction.complete_checkout(args)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.pr_head)
        self.complete(expected=2)

    def test_registered_worktree_race_blocks_unchecked_ref_update(self):
        self.remote_fixture()
        self.squash_remote()
        self.record_merge()
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "finalize")
        )
        occupied = transaction._occupied_elsewhere
        calls = []

        def acquire(root, ref):
            if ref == "refs/heads/trunk":
                calls.append(ref)
                if len(calls) == 2:
                    git(
                        self.root,
                        "worktree",
                        "add",
                        str(self.base / "racing-worktree"),
                        "trunk",
                    )
            return occupied(root, ref)

        with mock.patch.object(transaction, "_occupied_elsewhere", side_effect=acquire):
            with self.assertRaises(transaction.TransactionError):
                transaction.complete_checkout(args)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)

    def test_old_task_schema_and_mutated_final_policy_are_rejected(self):
        self.remote_fixture()
        path = Path(self.task_contexts["session-1"]["task"])
        grant = json.loads(path.read_text())
        transaction._atomic_json(
            path, {**grant, "schema": "commit-transaction.task.v1"}
        )
        self.run_helper(*self.completion_args("begin"), expected=2)
        transaction._atomic_json(path, grant)
        self.checkout()
        self.complete()
        state_path = path.with_suffix(".state.json")
        state = json.loads(state_path.read_text())
        state["completion"]["checkout"] = "refs/heads/remote-pr"
        transaction._atomic_json(state_path, state)
        git(self.root, "switch", "remote-pr")
        self.run_helper(
            *self.completion_args("finish", "--outcome", "completed"), expected=2
        )

    def test_switch_back_journal_survives_before_and_after_effect(self):
        self.remote_fixture()
        self.checkout()
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "pause")
        )
        original_run = transaction._run_git
        for when in ("before", "after"):

            def crash(root, arguments, **kwargs):
                if arguments[0] == "switch":
                    if when == "after":
                        original_run(root, arguments, **kwargs)
                    raise RuntimeError("switch interruption")
                return original_run(root, arguments, **kwargs)

            with mock.patch.object(transaction, "_run_git", side_effect=crash):
                with self.assertRaises(RuntimeError):
                    transaction.complete_checkout(args)
        self.complete("pause")
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")
        self.run_helper(*self.completion_args("begin"))
        self.checkout()
        self.finish()

    def test_ignored_collision_blocks_fast_forward_without_losing_content(self):
        self.remote_fixture()
        self.squash_remote()
        self.record_merge()
        (self.root / ".git/info/exclude").write_text("change.txt\n")
        (self.root / "change.txt").write_text("ignored user content\n")
        self.complete(expected=2)
        self.assertEqual(
            (self.root / "change.txt").read_text(), "ignored user content\n"
        )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        self.assertEqual(git(self.root, "rev-parse", "trunk"), self.seed)

    def test_fetch_timeout_still_switches_back_and_keeps_grant_open(self):
        self.remote_fixture()
        self.checkout()
        self.squash_remote()
        self.record_merge()
        args = transaction._parser().parse_args(
            self.completion_args("complete-checkout", "--mode", "finalize")
        )
        original_run = transaction._run_git

        def timeout(root, arguments, **kwargs):
            if arguments[0] == "fetch":
                raise transaction.TransactionError("injected fetch timeout")
            return original_run(root, arguments, **kwargs)

        with mock.patch.object(transaction, "_run_git", side_effect=timeout):
            result = transaction.complete_checkout(args)
        self.assertEqual(result["fetch"], "unavailable")
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/test")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.seed)
        task = Path(self.task_contexts["session-1"]["task"])
        self.assertFalse(task.with_suffix(".closed.json").exists())
        self.run_helper(*self.completion_args("begin"))
        self.assertEqual(
            self.run_helper(
                *self.completion_args("checkout-target", "--branch", "remote-pr"),
                expected=2,
            )["code"],
            "effect_unknown",
        )


if __name__ == "__main__":
    unittest.main()
