"""Verified delivery, cleanup boundaries and one-use release in real disposable Git repositories."""

import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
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


class MilestoneJournalTests(unittest.TestCase):
    def test_large_inventory_preserves_owner_bounds_and_replay(self):
        import tempfile

        module = tx._implement.milestone
        with tempfile.TemporaryDirectory() as directory:
            task = Path(directory).resolve() / "task.json"
            tx._atomic_json(task, {"scope": "example"})
            data = {"task": tx._digest_bytes(task.read_bytes()),
                    "paths": [f"src/example/project/component/{n:05d}/module.py" for n in range(3200)]}
            record = dict(schema=module.SCHEMA, delivery=data, status=module.MOVING,
                          milestone_sha256=module.digest(tx, data))
            module.save(tx, task, record)
            journal = task.with_suffix(".milestone.json")
            self.assertGreater(journal.stat().st_size, tx.MAX_JSON_BYTES)
            with self.assertRaises(tx.TransactionError):
                tx._load_json(journal, "ordinary record")
            self.assertEqual(module.load(tx, task), record)
            previous = task.with_suffix(".previous.json")
            tx._atomic_json(previous, record)
            self.assertEqual(module.read_journal(tx, previous), record)
            with self.assertRaises(tx.TransactionError):
                module.save(tx, task, {"large": "x" * module.MAX_MILESTONE_BYTES})
            self.assertEqual(module.load(tx, task), record)
            journal.write_bytes(b" " * (module.MAX_MILESTONE_BYTES + 1))
            with self.assertRaises(tx.TransactionError):
                module.load(tx, task)


class ReconciledOriginTests(unittest.TestCase):
    """A task predating first delivery may already have reconciled a replaced baseline."""

    setUp = fixture.ImplementLocalTests.setUp
    tearDown = fixture.ImplementLocalTests.tearDown
    begin = fixture.ImplementLocalTests.begin
    call = fixture.ImplementLocalTests.call
    register = fixture.ImplementLocalTests.register
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    execute = fixture.ImplementLocalTests.execute
    allocate = fixture.ImplementLocalTests.allocate

    def reconcile(self):
        initial = self.handoff_head
        git(self.root, "commit", "--allow-empty", "-qm", "Original branch")
        self.receipt = self.issue_receipt(self.session, turn="original")
        self.begin()
        self.prior = self.base / "prior"
        git(self.root, "worktree", "add", "-qb", "feature/prior", str(self.prior))
        (self.prior / "task/code.txt").write_text("accepted\n")
        self.register(self.prior)
        prior = self.execute(self.call("prepare", slice_id="slice-one"))["commit"]
        git(self.root, "switch", "-qc", "feature/new", initial)
        git(self.root, "commit", "--allow-empty", "-qm", "Updated branch")
        self.head = git(self.root, "rev-parse", "HEAD")
        self.receipt = self.issue_receipt(self.session, turn="reconcile")
        self.call(
            "resume", intent_sha256=self.receipt, expected_owner_sha256=self.call("status")["owner_sha256"],
            expected_origin_ref="refs/heads/feature/new", expected_origin_head=self.head, quiescence_verified=True,
        )
        parent = self.task
        self.task = self.allocate()["task"]
        self.lane = self.base / "reconciliation"
        git(self.root, "worktree", "add", "-qb", "feature/reconciliation", str(self.lane))
        self.register(self.lane, slice_id="followup-one", merge_parent=prior)
        self.call("merge", slice_id="followup-one")
        self.tip = self.execute(self.call("prepare", slice_id="followup-one"), "followup-one")["commit"]
        self.call("close")
        self.task = parent
        self.baseline = self.base / "baseline"
        git(self.root, "worktree", "add", "-qb", "feature/baseline", str(self.baseline), self.tip)
        self.options = dict(expected_owner_sha256=self.call("status")["owner_sha256"], quiescence_verified=True)

    def bind(self):
        return self.call(
            "baseline", worktree=self.baseline, expected_ref="refs/heads/feature/baseline",
            expected_head=git(self.baseline, "rev-parse", "HEAD"), intent_sha256=self.receipt, **self.options,
        )

    def test_first_delivery_requires_the_recorded_reconciliation(self):
        self.reconcile()
        self.assertEqual(self.bind()["status"], "bound")
        self.assertEqual(self.bind()["status"], "bound")
        self.call(
            "deliver", expected_origin_ref="refs/heads/feature/new", expected_origin_head=self.head,
            accepted_commit=self.tip, reviewed_tree=git(self.lane, "rev-parse", "HEAD^{tree}"),
            verification_sha256="d" * 64, worktree=[self.prior, self.lane, self.baseline],
            intent_sha256=self.receipt, **self.options,
        )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)

    def test_same_head_on_unrecorded_branch_is_insufficient(self):
        self.reconcile()
        git(self.root, "switch", "-qc", "feature/unrecorded")
        self.receipt = self.issue_receipt(self.session, turn="unrecorded")
        with self.assertRaises(tx.TransactionError):
            self.bind()
        self.assertFalse(Path(self.task).with_suffix(".baseline.json").exists())

    def test_reconciliation_must_reach_baseline(self):
        self.reconcile()
        self.baseline = self.base / "different"
        git(self.root, "worktree", "add", "-qb", "feature/different", str(self.baseline), self.head)
        with self.assertRaises(tx.TransactionError):
            self.call(
                "baseline", worktree=self.baseline, expected_ref="refs/heads/feature/different",
                expected_head=self.head, intent_sha256=self.receipt, **self.options,
            )

    def test_bound_destination_cannot_move_back_to_the_original_branch(self):
        self.reconcile()
        self.bind()
        git(self.root, "switch", "-q", "feature/human")
        self.receipt = self.issue_receipt(self.session, turn="moved")
        before = git(self.root, "rev-parse", "HEAD")
        with self.assertRaisesRegex(tx.TransactionError, "baseline destination changed"):
            self.call(
                "deliver", expected_origin_ref="refs/heads/feature/human", expected_origin_head=before,
                accepted_commit=self.tip, reviewed_tree=git(self.lane, "rev-parse", "HEAD^{tree}"),
                verification_sha256="d" * 64, worktree=[self.prior, self.lane, self.baseline],
                intent_sha256=self.receipt, **self.options,
            )
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), before)


class NumericLaneTests(unittest.TestCase):
    """Issue a real registration under the earlier numeric directory format."""

    def setUp(self):
        self.case = MilestoneTests()
        self.impl = tx._implement
        self.directory = self.impl._directory

        def numeric(path):
            if path.name == "lane":
                info = path.stat()
                return [info.st_dev, info.st_ino]
            return self.directory(path)

        with mock.patch.object(self.impl, "_directory", numeric):
            self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.worker = self.case.worker
        self.numeric = numeric(self.worker)
        self.observed = {"volume_uuid": "c" * 32, "inode": self.numeric[1], "birth_us": 123456}

    def observed_directory(self, path):
        return self.observed if path == self.worker else self.directory(path)

    def test_numeric_registration_requires_original_grant_and_pins_current_identity(self):
        with mock.patch.object(self.impl, "_directory", self.observed_directory), mock.patch.object(
            self.impl, "_matches_directory", wraps=self.impl._matches_directory
        ) as verify:
            self.assertEqual(self.case.deliver()["commit"], self.case.tip)
            verify.assert_any_call(self.worker, self.numeric, Path(self.case.task), self.case.root / ".git")
            record = self.impl.milestone.load(tx, Path(self.case.task))
            lane = next(t for t in record["delivery"]["trees"] if t["path"] == str(self.worker))
            self.assertEqual(lane["directory"], self.observed)
            self.observed["birth_us"] += 1
            with self.assertRaises(tx.TransactionError):
                self.impl.milestone.recheck_lane(tx, lane, tx._identity(self.case.root))

    def test_changed_inode_blocks_delivery(self):
        self.observed["inode"] += 1
        with (
            mock.patch.object(self.impl, "_directory", self.observed_directory),
            self.assertRaisesRegex(tx.TransactionError, "lane must be registered"),
        ):
            self.case.deliver()
        self.assertEqual(git(self.case.root, "rev-parse", "HEAD"), self.case.handoff_head)


class LinkedTaskCheckoutTests(unittest.TestCase):
    def test_checkpoint_and_delivery_bind_the_original_independent_worktree(self):
        case = MilestoneTests()
        fixture.ImplementLocalTests.setUp(case)
        self.addCleanup(case.tearDown)
        original = case.root
        original_head = git(original, "rev-parse", "HEAD")
        (original / "other/code.txt").write_text("unrelated staged work\n")
        git(original, "add", "other/code.txt")
        original_index = git(original, "write-tree")

        case.root = case.base / "independent"
        git(original, "worktree", "add", "-qb", "feature/independent", str(case.root))
        case.prepare_milestone()
        shared = case.root / "shared.txt"
        shared.write_text("authorized shared edit\n")

        def inspect(path, *, switching=False):
            return tx.checkout_ownership(SimpleNamespace(repo_root=str(path), switching=switching))

        self.assertEqual(inspect(case.root)["status"], "available")
        self.assertEqual(inspect(case.root, switching=True)["owner"], "Implement delivery checkout")
        self.assertEqual(inspect(original)["status"], "available")
        self.assertEqual(inspect(case.baseline)["owner"], "Implement baseline")
        self.assertEqual(inspect(case.worker)["owner"], "Implement execution checkout")

        summary = case.base / "ordinary-checkpoint.md"
        summary.write_text("Continue the selected project in its recorded worktree.")
        summary.chmod(0o600)
        checkpoint.save(case.home, case.root / "task", "independent-task", summary,
                        "absent", "verified", "codex", case.session)
        self.assertEqual(checkpoint.discover(case.home, original / "task")[0]["task_id"],
                         "independent-task")
        self.assertEqual(case.call("discover", project_scope="task")["status"], "found")
        self.assertEqual(case.call("discover", origin_root=original, project_scope="task")["status"],
                         "none")
        owner = case.call("status")["owner_sha256"]
        case.call("resume", intent_sha256=case.receipt, expected_owner_sha256=owner,
                  expected_origin_ref=git(case.root, "symbolic-ref", "HEAD"),
                  expected_origin_head=case.handoff_head, quiescence_verified=True)
        case.options["expected_owner_sha256"] = case.call("status")["owner_sha256"]
        case.delivery_key = case.deliver()["milestone_sha256"]
        self.assertEqual((case.root / "task/code.txt").read_text(), "tested\n")
        self.assertEqual(shared.read_text(), "authorized shared edit\n")
        self.assertEqual(git(case.root, "status", "--porcelain", "--", "shared.txt"), "?? shared.txt")
        self.assertEqual(git(original, "rev-parse", "HEAD"), original_head)
        self.assertEqual(git(original, "write-tree"), original_index)
        self.assertFalse((original / "shared.txt").exists())
        case.retire()
        git(case.root, "worktree", "add", "-qb", "feature/baseline", str(case.baseline))
        self.assertEqual(inspect(case.baseline)["status"], "available")


class MilestoneTests(unittest.TestCase):
    tearDown = fixture.ImplementLocalTests.tearDown
    begin = fixture.ImplementLocalTests.begin
    call = fixture.ImplementLocalTests.call
    register = fixture.ImplementLocalTests.register
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    execute = fixture.ImplementLocalTests.execute

    def setUp(self):
        fixture.ImplementLocalTests.setUp(self)
        self.prepare_milestone()

    def prepare_milestone(self):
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
            expected_origin_ref=git(self.root, "symbolic-ref", "HEAD"),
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
            self.delivery.get("drafts_sha256"),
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

    def test_drafts_survive_retirement_and_verify_before_one_use_claim(self):
        import subprocess
        import sys
        import time
        start = time.monotonic()
        drafts = checkpoint.draft_support()
        project = self.root / "task"
        identity = checkpoint.git_identity(project)
        directory = checkpoint.bucket(self.home, identity, True)
        plan = {key: "reviewed " + key for key in drafts.FIELDS}
        plan.update(disposition="blocked", inputs=["code.txt"])
        sources = []
        for lane, data in ((self.baseline, b"draft one"), (self.worker, b"draft two")):
            draft = lane / "task/proposal"
            draft.write_bytes(data)
            sources.append(dict(root=str(lane), plan="proposal", path="proposal",
                                head=self.tip, index="", sha256=drafts.sha(data)))
        request = dict(task=drafts.sha(Path(self.task).read_bytes()), candidate=self.tip,
                       plans={"proposal": plan}, sources=sources, reviewed_nonsecret=True)
        key = drafts.prepare(directory, identity, project, request)
        self.assertEqual(key, drafts.prepare(directory, identity, project, request))
        archive = drafts.packet_path(directory, key)
        original = archive.read_bytes()
        for lane in (self.worker, self.baseline):
            (lane / "task/proposal").unlink()
        self.delivery.update(drafts_sha256=key, drafts_scope="task")
        archive.write_bytes(b"changed")
        with self.assertRaises(tx.TransactionError):
            self.deliver()
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.handoff_head)
        archive.write_bytes(original)
        self.delivery_key = self.deliver()["milestone_sha256"]
        self.key = self.delivery_key
        archive.write_bytes(b"changed")
        with self.assertRaises(tx.TransactionError):
            self.retire()
        self.assertTrue(self.worker.exists())
        archive.write_bytes(original)
        self.retire()
        self.assertFalse(self.worker.exists() or self.baseline.exists())
        release = self.handoff()
        with self.assertRaises(tx.TransactionError):
            self.call("release", **release, **self.options, completed=True)
        archive.write_bytes(b"changed")
        with self.assertRaises(tx.TransactionError):
            self.call("release", **release, **self.options)
        archive.write_bytes(original)
        self.call("release", **release, **self.options)
        paused = time.monotonic()
        self.session = "fresh-receiver"
        intent = self.issue_receipt(self.session)
        archive.write_bytes(b"changed")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=intent, takeover=True)
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")
        archive.write_bytes(original)
        out = self.base / "recovered"
        result = json.loads(subprocess.check_output(
            [sys.executable, "-B", drafts.__file__, "--project-root", project, "--agent-home",
             self.home, "--verify", key, "--restore", out]))
        self.assertEqual(result["plans"], {"proposal": "blocked"})
        self.assertEqual([(out / str(i)).read_bytes() for i in range(2)], [b"draft one", b"draft two"])
        self.assertEqual(json.loads((out / "review.json").read_bytes())["plans"], request["plans"])
        self.assertEqual(self.restart(intent_sha256=intent, takeover=True)["base"], self.tip)
        print({"review_to_pause_s": paused - start, "recovery_to_next_action_s": time.monotonic() - paused})
        record = tx._implement.milestone.load(tx, Path(self.task))
        previous = record["delivery"]
        with self.assertRaises(tx.TransactionError):
            tx._implement.milestone.verified_drafts(tx, json.loads(Path(self.task).read_bytes()), {}, previous)
        request.update(previous=key, sources=[])
        plan.update(disposition="superseded", decision="replaced by accepted code.txt")
        replacement = drafts.prepare(directory, identity, project, request)
        current = {**previous, "drafts": {"sha256": replacement, "scope": "task"}}
        self.assertFalse(tx._implement.milestone.verified_drafts(
            tx, json.loads(Path(self.task).read_bytes()), current, previous))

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
