"""Verified delivery, cleanup boundaries and one-use release in real disposable Git repositories."""

import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest import mock
import uuid

import test_implement_local as fixture

tx, git = fixture.tx, fixture.git
spec = importlib.util.spec_from_file_location(
    "handoff", Path(__file__).parents[2] / "implement/scripts/checkpoint.py"
)
checkpoint = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checkpoint)
queue_spec = importlib.util.spec_from_file_location(
    "queue_fixtures", Path(__file__).parents[2] / "implement/scripts/test_ready_queue.py"
)
queue_fixtures = importlib.util.module_from_spec(queue_spec)
queue_spec.loader.exec_module(queue_fixtures)


class MilestoneTests(unittest.TestCase):
    tearDown = fixture.ImplementLocalTests.tearDown
    begin = fixture.ImplementLocalTests.begin
    call = fixture.ImplementLocalTests.call
    register = fixture.ImplementLocalTests.register
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    execute = fixture.ImplementLocalTests.execute

    def setUp(self):
        fixture.ImplementLocalTests.setUp(self)
        self.integration_base = self.handoff_head
        git(self.root, "update-ref", "refs/remotes/origin/main", self.integration_base)
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        git(self.root, "commit", "--allow-empty", "-qm", "Existing feature history")
        self.handoff_head = git(self.root, "rev-parse", "HEAD")
        self.receipt = self.issue_receipt(self.session, turn="after-feature-commit")
        self.begin()
        self.baseline = self.base / "baseline"
        git(self.root, "worktree", "add", "-qb", "feature/baseline", str(self.baseline))
        self.call(
            "baseline",
            worktree=self.baseline,
            expected_head=self.handoff_head,
            expected_ref="refs/heads/feature/baseline",
            expected_owner_sha256=self.call("status")["owner_sha256"],
            intent_sha256=self.receipt,
            quiescence_verified=True,
        )
        self.worker = self.base / "lane"
        git(self.root, "worktree", "add", "-qb", "feature/lane", str(self.worker))
        (self.worker / "task/code.txt").write_text("tested\n")
        (self.worker / "task/remove.txt").unlink()
        self.register(self.worker, ["task/code.txt", "task/remove.txt"])
        self.tip = self.execute(self.call("prepare", slice_id="slice-one"))["commit"]
        git(self.baseline, "merge", "--ff-only", self.tip)
        self.owner = self.call("status")["owner_sha256"]
        self.options = dict(expected_owner_sha256=self.owner, quiescence_verified=True, intent_sha256=self.receipt)
        self.delivery = dict(
            expected_origin_ref="refs/heads/feature/human",
            expected_origin_head=self.handoff_head,
            accepted_commit=self.tip,
            reviewed_tree=git(self.worker, "rev-parse", "HEAD^{tree}"),
            verification_sha256="d" * 64,
            worktree=[self.worker, self.baseline],
        )

    def deliver(self, **changes):
        return self.call("deliver", **{**self.options, **self.delivery, **changes})

    def handoff(self):
        summary = self.base / "summary"
        summary.write_text("One completed, one pending. Keep original plan and budgets.")
        summary.chmod(0o600)
        self.saved = checkpoint.save(
            self.home,
            self.root / "task",
            "task-a",
            summary,
            "absent",
            "verified",
            "codex",
            self.session,
            self.delivery_key,
        )
        return dict(checkpoint_id="task-a", project_scope="task", checkpoint_sha256=self.saved["sha256"])

    def retire(self):
        for lane in (self.worker, self.baseline):
            for _ in range(2):
                self.call("retire", **self.options, milestone_sha256=self.delivery_key, worktree=lane)

    def test_same_tip_never_identifies_the_baseline_or_foreign_lanes(self):
        unrelated = self.base / "unrelated"
        git(self.root, "worktree", "add", "-qb", "feature/unrelated", str(unrelated), self.tip)
        for lanes in ([self.worker], [self.worker, unrelated], [self.worker, unrelated, self.baseline]):
            with self.assertRaises(tx.TransactionError):
                self.deliver(worktree=lanes)
        self.delivery_key = self.deliver()["milestone_sha256"]
        with self.assertRaises(tx.TransactionError):
            self.call("retire", **self.options, milestone_sha256=self.delivery_key, worktree=unrelated)
        (self.worker / "keep.txt").write_text("new content")
        with self.assertRaises(tx.TransactionError):
            self.retire()
        self.assertTrue(unrelated.is_dir())
        self.assertTrue(self.worker.is_dir())

    def pause(self):
        result = self.deliver()
        self.assertEqual(result["status"], "DELIVERED_CLEANUP_PENDING")
        self.assertEqual(self.deliver()["commit"], self.tip)
        self.delivery_key = result["milestone_sha256"]
        self.release = self.handoff()
        with self.assertRaises(tx.TransactionError):
            self.call("release", **self.release, **self.options)
        self.retire()
        record = self.call("release", **self.release, **self.options)
        self.assertEqual(record["status"], "DELIVERED_PAUSED")
        self.key = record["milestone_sha256"]
        self.assertEqual(self.call("release", **self.release, **self.options), record)

    def restart(self, **changes):
        return self.call("restart", **{**self.options, "milestone_sha256": self.key, **changes})

    def test_delivery_and_fresh_session_after_squash(self):
        (self.root / "other/code.txt").write_text("stage\n")
        git(self.root, "add", "other/code.txt")
        (self.root / "other/code.txt").write_text("later\n")
        self.pause()
        self.assertEqual(git(self.root, "show", ":other/code.txt"), "stage")
        self.assertEqual((self.root / "other/code.txt").read_text(), "later\n")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)
        with self.assertRaises(tx.TransactionError):
            self.call("close")
        git(self.root, "commit", "-qam", "Human changes")
        git(self.root, "switch", "-qc", "integrated", self.integration_base)
        git(self.root, "merge", "--squash", "feature/human")
        git(self.root, "commit", "-qm", "Squash")
        git(self.root, "switch", "-qc", "feature/next")
        self.session = "receiver"
        intent = self.issue_receipt(self.session)
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=intent)
        result = self.restart(intent_sha256=intent, takeover=True)
        self.assertEqual(result["base"], git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(self.call("status")["owner_session_sha256"], tx._digest_text(self.session))
        self.session = "competing-receiver"
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=self.issue_receipt(self.session), takeover=True)

    def test_same_session_reuse_and_fencing(self):
        self.pause()
        with self.assertRaises(tx.TransactionError):
            self.call("resume", **self.options)
        with self.assertRaises(tx.TransactionError):
            self.restart(milestone_sha256="b" * 64)
        result = self.restart(intent_sha256=self.issue_receipt(self.session, turn="next"))
        self.assertEqual(result["base"], self.tip)
        self.assertEqual(self.call("status")["status"], "active")
        self.assertEqual(len(self.call("status")["slices"]), 1)

    def test_changed_and_restored_paths_do_not_pass_by_ancestry(self):
        self.pause()
        (self.root / "task/remove.txt").write_text("reappeared")
        git(self.root, "add", "task/remove.txt")
        git(self.root, "commit", "-qm", "Revert deletion")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=self.issue_receipt(self.session, turn="rollback"))
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")

    def test_preintegrated_deletion_still_requires_committed_absence(self):
        git(self.root, "merge", "--ff-only", self.tip)
        self.delivery["expected_origin_head"] = self.tip
        self.pause()
        (self.root / "task/remove.txt").write_text("restored\n")
        git(self.root, "add", "task/remove.txt")
        git(self.root, "commit", "-qm", "Restore preintegrated deletion")
        with self.assertRaisesRegex(tx.TransactionError, "delivered content changed"):
            self.restart(intent_sha256=self.issue_receipt(self.session, turn="restore"))
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")
        self.assertEqual((self.root / "task/remove.txt").read_text(), "restored\n")

    def test_restart_refuses_hidden_edits_without_consuming_release(self):
        self.pause()
        git(self.root, "update-index", "--assume-unchanged", "task/code.txt")
        code = self.root / "task/code.txt"
        code.write_text("human edit\n")
        intent = self.issue_receipt(self.session, turn="hidden")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=intent)
        self.assertEqual(code.read_text(), "human edit\n")
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")
        git(self.root, "update-index", "--no-assume-unchanged", "task/code.txt")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=intent)
        code.write_text("tested\n")
        self.assertEqual(self.restart(intent_sha256=intent)["status"], "RESUMED")

    def test_no_overwrite_and_untrusted_targets(self):
        for change in (
            {"expected_owner_sha256": "b" * 64},
            {"quiescence_verified": False},
            {"reviewed_tree": self.tip},
            {"expected_origin_ref": "refs/heads/other"},
            {"accepted_commit": self.handoff_head},
            {"worktree": [self.root]},
        ):
            with self.subTest(change=change), self.assertRaises(tx.TransactionError):
                self.deliver(**change)
        (self.root / "task/code.txt").write_text("human\n")
        with self.assertRaises(tx.TransactionError):
            self.deliver()
        self.assertEqual((self.root / "task/code.txt").read_text(), "human\n")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.handoff_head)

    def interrupt_preflight(self):
        original = tx._atomic_json

        def cut(path, value):
            original(path, value)
            if value.get("status") == "DELIVERING":
                raise fixture.DeclaredInterruption()

        with (
            mock.patch.object(tx, "_atomic_json", side_effect=cut),
            self.assertRaises(fixture.DeclaredInterruption),
        ):
            self.deliver()

    def test_retry_refuses_clean_lane_with_unfinished_merge(self):
        self.interrupt_preflight()
        other = git(self.worker, "commit-tree", self.delivery["reviewed_tree"], "-p", self.tip, "-m", "New work")
        git(self.worker, "merge", "--no-commit", "--no-ff", other)
        self.assertEqual(git(self.worker, "status", "--porcelain"), "")
        with self.assertRaisesRegex(tx.TransactionError, "MERGE_HEAD"):
            self.deliver()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.handoff_head)
        self.assertEqual(git(self.worker, "rev-parse", "MERGE_HEAD"), other)
        git(self.worker, "merge", "--abort")
        self.assertEqual(self.deliver()["status"], "DELIVERED_CLEANUP_PENDING")

    def test_recheck_interrupted_preflight_without_overwriting_edits(self):
        self.interrupt_preflight()
        (self.root / "other/code.txt").write_text("human edit")
        with self.assertRaises(tx.TransactionError):
            self.deliver()
        self.assertEqual(self.deliver(reconcile_unapplied=True)["status"], "DELIVERY_BLOCKED")
        self.assertEqual(self.deliver()["status"], "DELIVERED_CLEANUP_PENDING")
        self.assertEqual((self.root / "other/code.txt").read_text(), "human edit")

    def test_interrupted_queue_claim_can_use_new_turn_receipt(self):
        self.pause()
        self.session = "next-session"
        intent = self.issue_receipt(self.session)
        store = tx._implement.milestone.queue_store(tx, self.root, self.session)
        gen = store.start("absent", "absent")["generation"]
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=intent, takeover=True)
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")
        store.invalidate(gen)
        original = tx._atomic_json

        def cut(path, value):
            original(path, value)
            if value.get("status") == "RESUMING":
                raise fixture.DeclaredInterruption()

        with (
            mock.patch.object(tx, "_atomic_json", side_effect=cut),
            self.assertRaises(fixture.DeclaredInterruption),
        ):
            self.restart(intent_sha256=intent, takeover=True)
        result = self.restart(intent_sha256=self.issue_receipt(self.session, turn="new-turn"), takeover=True)
        self.assertEqual(result["base"], self.tip)

    def retire_during_change(self, phase, change):
        key = self.deliver()["milestone_sha256"]
        original = tx._atomic_json

        def after_write(path, value):
            original(path, value)
            if value.get("retirement", {}).get("refs/heads/feature/lane") == phase:
                change()

        with mock.patch.object(tx, "_atomic_json", side_effect=after_write):
            self.call("retire", **self.options, milestone_sha256=key, worktree=self.worker)

    def test_retirement_preserves_ignored_file_after_intent(self):
        keep = self.worker / "local.cache"
        with (self.root / ".git/info/exclude").open("a") as rules:
            rules.write("\n/local.cache\n")
        with self.assertRaisesRegex(tx.TransactionError, "content changed"):
            self.retire_during_change("removing", lambda: keep.write_bytes(b"keep me"))
        self.assertEqual(keep.read_bytes(), b"keep me")
        self.assertEqual(git(self.worker, "rev-parse", "HEAD"), self.tip)
        self.assertEqual(self.call("status")["milestone"]["retired"], 0)

    def test_retirement_preserves_moved_branch_after_intent(self):
        ref = "refs/heads/feature/lane"
        with self.assertRaisesRegex(tx.TransactionError, "branch changed"):
            self.retire_during_change("deleting", lambda: git(self.root, "update-ref", ref, self.handoff_head, self.tip))
        self.assertFalse(self.worker.exists())
        self.assertEqual(git(self.root, "rev-parse", ref), self.handoff_head)
        self.assertEqual(self.call("status")["milestone"]["retired"], 0)

    def test_retirement_interrupted_after_native_removal(self):
        self.delivery_key = self.deliver()["milestone_sha256"]
        original = tx._run_git

        def cut(root, args, **options):
            completed = original(root, args, **options)
            if "worktree" in args and "remove" in args:
                raise fixture.DeclaredInterruption()
            return completed

        with mock.patch.object(tx, "_run_git", side_effect=cut), self.assertRaises(fixture.DeclaredInterruption):
            self.retire()
        self.assertFalse(os.path.lexists(self.worker))
        self.retire()
        self.assertFalse(self.baseline.exists())

    def test_interruption_after_advance_replays_only_verification(self):
        original = tx._atomic_json

        def cut(path, value):
            if value.get("status") == "DELIVERED_CLEANUP_PENDING":
                raise fixture.DeclaredInterruption()
            original(path, value)

        with (
            mock.patch.object(tx, "_atomic_json", side_effect=cut),
            self.assertRaises(fixture.DeclaredInterruption),
        ):
            self.deliver()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)
        self.assertEqual(self.deliver()["status"], "DELIVERED_CLEANUP_PENDING")
        self.assertEqual(git(self.root, "rev-list", "--count", f"{self.handoff_head}..HEAD"), "1")

    def test_complete_only_after_verified_retirement(self):
        self.pause()
        final = self.call("release", **self.release, **self.options, completed=True)
        self.assertEqual(final["status"], "COMPLETED")
        self.assertEqual(self.call("status")["milestone"]["status"], "COMPLETED")
        self.assertEqual(self.call("status")["status"], "closed")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=self.issue_receipt(self.session, turn="late"))

    def test_second_delivery_keeps_family_and_cumulative_evidence(self):
        allocation = fixture.ImplementLocalTests.allocate(self)
        self.pause()
        intent = self.issue_receipt(self.session, turn="fresh")
        self.restart(intent_sha256=intent)
        with self.assertRaises(tx.TransactionError):
            self.call(
                "register",
                slice_id="slice-one",
                worktree=self.root,
                expected_head=self.tip,
                paths=self.base / "slice-one.paths.json",
            )
        self.assertEqual(self.call("status")["allocations"][0]["state"], "ACTIVE")
        parent = self.task
        self.task = allocation["task"]
        self.call(
            "resume",
            expected_owner_sha256=self.call("status")["owner_sha256"],
            expected_origin_head=self.tip,
            intent_sha256=intent,
            quiescence_verified=True,
        )
        self.task = parent
        self.options.update(expected_owner_sha256=self.call("status")["owner_sha256"], intent_sha256=intent)
        self.baseline = self.base / "fresh"
        self.worker = self.base / "next-worker"
        git(self.root, "worktree", "add", "-qb", "feature/fresh", str(self.baseline))
        self.call(
            "baseline",
            **self.options,
            worktree=self.baseline,
            expected_head=self.tip,
            expected_ref="refs/heads/feature/fresh",
        )
        git(self.root, "worktree", "add", "-qb", "feature/next", str(self.worker))
        (self.worker / "task/more.txt").write_text("new\n")
        self.register(self.worker, ["task/more.txt"], slice_id="slice-two")
        new = self.execute(self.call("prepare", slice_id="slice-two"), "slice-two")["commit"]
        git(self.baseline, "merge", "--ff-only", new)
        result = self.deliver(
            expected_origin_head=self.tip,
            accepted_commit=new,
            reviewed_tree=git(self.worker, "rev-parse", "HEAD^{tree}"),
            worktree=[self.worker, self.baseline],
        )
        self.assertNotEqual(result["milestone_sha256"], self.key)
        self.assertEqual(result["commit"], new)
        record = tx._implement.milestone.load(tx, Path(self.task))
        self.assertEqual(record["delivery"]["paths"], ["task/code.txt", "task/more.txt", "task/remove.txt"])
        self.assertEqual(record["delivery"]["settled"], ["slice-one", "slice-two"])

    def test_destination_default_and_hidden_changes_refuse(self):
        git(self.root, "update-ref", "refs/remotes/origin/feature/human", self.handoff_head)
        git(self.root, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature/human")
        with self.assertRaises(tx.TransactionError):
            self.deliver()
        git(self.root, "symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        git(self.baseline, "update-index", "--assume-unchanged", "task/code.txt")
        (self.baseline / "task/code.txt").write_text("unique change\n")
        with self.assertRaises(tx.TransactionError):
            self.deliver()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.handoff_head)

    def test_divergent_human_history_requires_reviewed_isolated_merge(self):
        (self.root / "other/code.txt").write_text("human committed\n")
        git(self.root, "commit", "-qam", "Independent human commit")
        human = git(self.root, "rev-parse", "HEAD")
        with self.assertRaises(tx.TransactionError):
            self.deliver(expected_origin_head=human)
        merged = self.base / "combined"
        git(self.root, "worktree", "add", "-qb", "feature/combined", str(merged))
        self.register(merged, ["task/code.txt", "task/remove.txt"], slice_id="slice-two", merge_parent=self.tip)
        self.call("merge", slice_id="slice-two")
        result = self.execute(self.call("prepare", slice_id="slice-two"), "slice-two")
        git(self.baseline, "merge", "--ff-only", result["commit"])
        delivered = self.deliver(
            expected_origin_head=human,
            accepted_commit=result["commit"],
            reviewed_tree=git(merged, "rev-parse", "HEAD^{tree}"),
            worktree=[self.worker, merged, self.baseline],
        )
        self.assertEqual(delivered["status"], "DELIVERED_CLEANUP_PENDING")
        self.assertEqual(git(self.root, "show", "-s", "--format=%P", "HEAD"), f"{human} {self.tip}")
        self.assertEqual((self.root / "other/code.txt").read_text(), "human committed\n")

    def test_deliver_after_normal_slice_cleanup(self):
        git(self.root, "worktree", "remove", str(self.worker))
        git(self.baseline, "branch", "-d", "feature/lane")
        result = self.deliver(worktree=[self.baseline])
        self.assertEqual(result["worktrees"], 1)
        self.assertEqual(result["retired"], 0)
        self.call("retire", **self.options, milestone_sha256=result["milestone_sha256"], worktree=self.baseline)
        self.assertEqual(self.call("status")["milestone"]["retired"], 1)
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)

    def test_git_release_carries_pending_queue_through_takeover(self):
        store = tx._implement.milestone.queue_store(tx, self.root, self.session)
        generation = store.start("absent", "absent")["generation"]

        def apply(operation, **payload):
            revision = store.queue_status()["revision"]
            path = store.path / f"implement-queue-request-{uuid.uuid4().hex}.json"
            path.write_text(
                json.dumps({"request_id": uuid.uuid4().hex, "operation": operation, "payload": payload})
            )
            path.chmod(0o600)
            store.queue_apply(generation, revision, str(path))

        def reconcile():
            apply(
                "reconcile",
                observation_id=uuid.uuid4().hex,
                observed_at=store.clock(),
                complete=True,
                base_id=queue_fixtures.BASE,
                resources_ready=True,
                workers=[],
            )

        apply("put", **queue_fixtures.put_payload([queue_fixtures.task_spec(f"pending-{n}") for n in range(4)]))
        self.delivery_key = self.deliver()["milestone_sha256"]
        self.retire()
        handoff = self.handoff()
        with self.assertRaises(tx.TransactionError):
            self.call("release", **handoff, **self.options)
        reconcile()
        apply("seal", handoff_ref="milestone/" + self.delivery_key)
        store.invalidate(generation)
        prior = store.queue_status()
        with self.assertRaisesRegex(tx.TransactionError, "pending work or planner decisions"):
            self.call("release", **handoff, **self.options, completed=True)
        self.assertEqual(self.call("status")["status"], "active")
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_CLEANUP_PENDING")
        self.key = self.call("release", **handoff, **self.options)["milestone_sha256"]
        with self.assertRaises(tx.TransactionError):
            self.call("release", **handoff, **self.options, completed=True)
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")
        self.session = "next-receiver"
        self.restart(intent_sha256=self.issue_receipt(self.session), takeover=True)
        self.assertEqual(store.queue_status(), prior)
        store = tx._implement.milestone.queue_store(tx, self.root, self.session)
        self.assertEqual(store.queue_status()["revision"], prior["revision"] + 1)
        generation = store.start("absent", "absent")["generation"]
        reconcile()
        self.assertEqual(store.queue_status()["counts"]["ready_coding"], 4)
        store.invalidate(generation)
