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
        status = self.call("status")
        self.assertEqual(status["destination"]["ref"], "refs/heads/feature/human")
        self.assertEqual(self.bind()["status"], "bound")
        destination = self.call("status")["destination"]
        self.assertEqual(destination, dict(worktree=str(self.root), ref="refs/heads/feature/new", head=self.head))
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
    def begin(self, human=False):
        result = self.call("begin", intent_sha256=self.receipt, plan_sha256="a" * 64,
                           objective_contract_sha256=self.acceptance_helper.fixture_scope()[2],
                           project_scope="task", allow_human_capture=human, allow_slice=["slice-one", "slice-two"])
        self.task = result["task"]
        return result
    call = fixture.ImplementLocalTests.call
    register = fixture.ImplementLocalTests.register
    issue_receipt = fixture.ImplementLocalTests.issue_receipt
    execute = fixture.ImplementLocalTests.execute

    def setUp(self):
        fixture.ImplementLocalTests.setUp(self)
        self.prepare_milestone()

    def prepare_milestone(self):
        path = Path(__file__).parents[2] / "implement/scripts/test_objective_acceptance.py"
        spec = importlib.util.spec_from_file_location("receipt_fixture", path)
        self.acceptance_helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.acceptance_helper)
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

    def handoff(self, message="One completed, one pending. Keep original plan and budgets."):
        summary = self.base / "summary"
        summary.write_text(message)
        summary.chmod(0o600)
        self.saved = checkpoint.save(
            self.home,
            self.root / "task",
            "task-a",
            summary,
            "absent",
            "verified",
            getattr(self, "handoff_host", "codex"),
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
        status = self.call("status")
        self.assertEqual(status["owner_session_sha256"], tx._digest_text(self.session))
        self.assertEqual(status["milestone"]["branch"], "refs/heads/feature/human")
        self.assertEqual(status["destination"]["ref"], "refs/heads/feature/next")
        self.assertEqual(status["destination"]["head"], result["base"])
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

    def test_relocate_released_task_to_sibling(self):
        self.pause()
        source = self.root
        branch = git(source, "branch", "--show-current")
        target = self.base / "delivery sibling"
        git(source, "worktree", "add", "-qb", "transfer", str(target), self.tip)
        settings = {**self.options, "milestone_sha256": self.key, "worktree": target}
        git(target, "commit", "--allow-empty", "-qm", "wrong target")
        with self.assertRaisesRegex(tx.TransactionError, "released commit"):
            self.call("relocate", **settings)
        git(target, "switch", "-qc", "matching-transfer", self.tip)
        git(source, "worktree", "lock", str(target))
        with self.assertRaisesRegex(tx.TransactionError, "locked"):
            self.call("relocate", **settings)
        git(source, "worktree", "unlock", str(target))
        managed = source.parent / (source.name + "-worktrees") / "reserved"
        git(source, "worktree", "add", "-qb", "reserved", str(managed), self.tip)
        with self.assertRaisesRegex(tx.TransactionError, "managed namespace"):
            self.call("relocate", **{**settings, "worktree": managed})
        (source / "scratch note").write_text("preserve")
        with self.assertRaisesRegex(tx.TransactionError, "preserve and verify"):
            self.call("relocate", **settings)
        (target / "scratch note").write_text("preserve")
        for root in (source, target):
            (root / "other/code.txt").write_text("staged")
            git(root, "add", "other/code.txt")
            (root / "other/code.txt").write_text("unstaged")
            (root / "empty").touch()
        git(source, "add", "-N", "empty")
        git(target, "add", "empty")
        with self.assertRaisesRegex(tx.TransactionError, "preserve and verify"):
            self.call("relocate", **settings)
        git(target, "reset", "--", "empty")
        git(target, "add", "-N", "empty")
        self.call("relocate", **settings)
        self.assertEqual(git(source, "branch", "--show-current"), "matching-transfer")
        self.assertEqual(git(target, "branch", "--show-current"), branch)
        self.assertIsNone(tx._implement.retained_checkout(tx, source, switching=True))
        self.assertEqual(tx._implement.retained_checkout(tx, target, switching=True), "Implement delivery checkout")
        with self.assertRaises(tx.TransactionError):
            self.restart()
        self.root = target
        self.assertEqual(self.call("status")["destination"]["worktree"], str(target))
        self.options["intent_sha256"] = self.issue_receipt(self.session, turn="resume-at-sibling")
        self.assertEqual(self.restart()["status"], "RESUMED")
        self.assertEqual(self.call("status")["destination"]["worktree"], str(target))

    def setup_branch_recovery(self, *, takeover=False, relocate=False):
        self.pause()
        if relocate:
            sibling = self.base / "relocated feature"
            git(self.root, "worktree", "add", "-qb", "transfer", str(sibling), self.tip)
            self.call("relocate", **self.options, milestone_sha256=self.key, worktree=sibling)
            with self.assertRaises(tx.TransactionError):
                self.restart()
            self.root = sibling
        self.restart(intent_sha256=self.issue_receipt(self.session, turn="resume-before-drift"))
        if takeover:
            previous_owner = self.call("status")["owner_sha256"]
            self.session = "authorized-successor"
            self.call("resume", expected_owner_sha256=previous_owner,
                      intent_sha256=self.issue_receipt(self.session, turn="takeover"),
                      expected_origin_ref="refs/heads/feature/human",
                      expected_origin_head=self.tip, quiescence_verified=True)
        git(self.root, "switch", "-qc", "feature/drift")
        (self.root / "other/code.txt").write_text("independent branch commit\n")
        git(self.root, "commit", "-qam", "Independent history")
        backup = self.base / "preservation sibling"
        git(self.root, "worktree", "add", "--detach", str(backup), "HEAD")
        for tree in (self.root, backup):
            (tree / "other/code.txt").write_text("preserve stage\n")
            git(tree, "add", "other/code.txt")
            (tree / "other/code.txt").write_text("preserve working bytes\n")
            (tree / "local note").write_text("untracked\n")
        summary = self.base / "recovery-summary"
        summary.write_text("Verified manual checkpoint; all writers quiescent.")
        summary.chmod(0o600)
        manual = checkpoint.save(self.home, self.root / "task", "manual-recovery", summary,
                                 "absent", "verified", "codex", self.session)
        options = {**self.options, "expected_owner_sha256": self.call("status")["owner_sha256"],
                   "intent_sha256": self.issue_receipt(self.session, turn="restore-recorded-branch"),
                   "milestone_sha256": self.key, "checkpoint_id": "manual-recovery",
                   "checkpoint_sha256": manual["sha256"], "project_scope": "task",
                   "worktree": backup, "expected_origin_ref": "refs/heads/feature/drift",
                   "expected_origin_head": git(self.root, "rev-parse", "HEAD"),
                   "expected_recorded_head": self.tip}
        return backup, options

    def test_restore_recorded_branch_after_relocation(self):
        _, options = self.setup_branch_recovery(relocate=True)
        self.assertEqual(self.call("restore-branch", **options)["status"], "restored")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)

    def test_restore_recorded_branch(self):
        backup, options = self.setup_branch_recovery()
        (backup / "local note").write_text("different")
        with self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **options)
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/drift")
        (backup / "local note").write_text("untracked\n")
        with self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **{**options, "checkpoint_sha256": "0" * 64})
        with self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **{**options, "expected_recorded_head": options["expected_origin_head"]})
        before = self.call("status")
        result = self.call("restore-branch", **options)
        self.assertEqual(result["status"], "restored")
        self.assertEqual(git(self.root, "symbolic-ref", "HEAD"), "refs/heads/feature/human")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)
        self.assertEqual(git(self.root, "rev-parse", "feature/drift"), options["expected_origin_head"])
        self.assertEqual(git(backup, "show", ":other/code.txt"), "preserve stage")
        self.assertEqual((backup / "other/code.txt").read_text(), "preserve working bytes\n")
        self.assertEqual((self.root / "local note").read_text(), "untracked\n")
        self.assertEqual(self.call("status")["milestone"], before["milestone"])
        self.assertEqual(self.call("status")["owner_sha256"], before["owner_sha256"])

    def test_branch_recovery_after_supported_owner_transfer(self):
        _, options = self.setup_branch_recovery(takeover=True)
        before = self.call("status")
        with self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **{**options, "intent_sha256": self.receipt})
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/drift")
        self.assertEqual(self.call("restore-branch", **options)["status"], "restored")
        after = self.call("status")
        self.assertEqual(after["owner_session_sha256"], tx._digest_text(self.session))
        self.assertEqual(after["milestone"], before["milestone"])
        self.assertEqual(after["owner_sha256"], before["owner_sha256"])

    def test_interrupted_branch_recovery_preserves_later_edits(self):
        backup, options = self.setup_branch_recovery()
        module = tx._implement.milestone
        real_git = module.git
        def cut(owner, root, *args, **kwargs):
            if args[0] == "switch":
                raise OSError("fixture interrupted before branch switch")
            return real_git(owner, root, *args, **kwargs)
        with mock.patch.object(module, "git", cut), self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **options)
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/drift")
        note = self.root / "local note"
        note.write_text("new independent edit")
        with self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **options)
        self.assertEqual(note.read_text(), "new independent edit")
        note.write_bytes((backup / "local note").read_bytes())
        def after_switch(owner, root, *args, **kwargs):
            result = real_git(owner, root, *args, **kwargs)
            if args[0] == "switch":
                raise OSError("fixture interrupted after native switch")
            return result
        with mock.patch.object(module, "git", after_switch), self.assertRaises(tx.TransactionError):
            self.call("restore-branch", **options)
        self.assertEqual(git(self.root, "branch", "--show-current"), "feature/human")
        options["intent_sha256"] = self.issue_receipt(self.session, turn="verify-restoration")
        self.assertEqual(self.call("restore-branch", **options)["status"], "restored")
        self.assertEqual(self.call("restore-branch", **options)["status"], "restored")

    def test_branch_recovery_checks_occupied_and_ignored_paths_before_writes(self):
        _, options = self.setup_branch_recovery()
        elsewhere = self.base / "recorded-checkout"
        git(self.root, "worktree", "add", str(elsewhere), "feature/human")
        with self.assertRaisesRegex(tx.TransactionError, "checked out elsewhere"):
            self.call("restore-branch", **options)
        (elsewhere / "keep.local").write_text("incoming")
        git(elsewhere, "add", "keep.local")
        git(elsewhere, "commit", "-qm", "Advanced recorded branch")
        options["expected_recorded_head"] = git(elsewhere, "rev-parse", "HEAD")
        git(self.root, "worktree", "remove", str(elsewhere))
        (self.root / ".git/info/exclude").write_text("keep.local\n")
        (self.root / "keep.local").write_text("ignored independent file")
        with self.assertRaisesRegex(tx.TransactionError, "ignored data"):
            self.call("restore-branch", **options)
        self.assertEqual((self.root / "other/code.txt").read_text(), "preserve working bytes\n")
        self.assertEqual((self.root / "keep.local").read_text(), "ignored independent file")
        self.assertNotIn("branch_recovery", self.call("status"))
        git(self.root, "worktree", "add", str(elsewhere), "feature/human")
        (elsewhere / ".gitignore").write_text("local note\n")
        git(elsewhere, "add", ".gitignore")
        git(elsewhere, "commit", "-qm", "Changed target ignore rules")
        options["expected_recorded_head"] = git(elsewhere, "rev-parse", "HEAD")
        git(self.root, "worktree", "remove", str(elsewhere))
        with self.assertRaisesRegex(tx.TransactionError, "ignore or attribute rules"):
            self.call("restore-branch", **options)
        self.assertNotIn("branch_recovery", self.call("status"))

    def test_relocation_recovers_after_source_detaches(self):
        self.pause()
        source = self.root
        target = self.base / "recovery"
        git(source, "worktree", "add", "-qb", "transfer", str(target), self.tip)
        settings = {**self.options, "milestone_sha256": self.key, "worktree": target}
        milestone = tx._implement.milestone
        git_operation = milestone.git

        def interrupted(owner, checkout, *args, **kwargs):
            if checkout == target and args[0] == "switch":
                raise OSError("fixture interruption")
            return git_operation(owner, checkout, *args, **kwargs)

        with mock.patch.object(milestone, "git", interrupted), self.assertRaises(tx.TransactionError):
            self.call("relocate", **settings)
        self.assertEqual(git(source, "branch", "--show-current"), "")
        self.assertEqual(tx._implement.retained_checkout(tx, target, switching=True), "Implement delivery checkout")
        self.assertEqual(tx._implement.retained_checkout(tx, source, switching=True), "Implement delivery checkout")
        self.root = target
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="recover-interruption")
        git(source, "update-index", "--assume-unchanged", "other/code.txt")
        with self.assertRaisesRegex(tx.TransactionError, "assume-unchanged"):
            self.call("relocate", **settings)
        self.assertEqual(git(target, "branch", "--show-current"), "transfer")
        git(source, "update-index", "--no-assume-unchanged", "other/code.txt")
        self.call("relocate", **settings)
        self.assertEqual(git(target, "branch", "--show-current"), "feature/human")
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="confirm-relocated")
        self.assertEqual(self.call("relocate", **settings)["destination"], str(target))
        self.assertEqual(self.call("status")["milestone"]["status"], "DELIVERED_PAUSED")

    def setup_manual_move(self):
        source = self.root
        target = self.base / "sibling"
        git(source, "worktree", "add", "-qb", "transfer", str(target))
        lane = self.base / "unfinished"
        git(source, "worktree", "add", "-qb", "unfinished", str(lane))
        # Preserve a real unmerged index and all its stages.
        (lane / "task/code.txt").write_text("lane edit\n")
        git(lane, "commit", "-qam", "lane")
        (source / "task/code.txt").write_text("other side\n")
        git(source, "switch", "-qc", "other-side")
        git(source, "commit", "-qam", "side")
        git(source, "switch", "-q", "feature/human")
        side = git(source, "rev-parse", "other-side")
        self.register(lane, ["task/code.txt"], slice_id="slice-two", merge_parent=side)
        self.assertEqual(self.call("merge", slice_id="slice-two")["status"], "conflicts")
        stages = git(lane, "ls-files", "-u")
        self.assertTrue(stages)
        store = tx._implement.milestone.queue_store(tx, source, self.session)
        generation = store.start("absent", "absent")["generation"]
        request = store.path / f"implement-queue-request-{uuid.uuid4().hex}.json"
        request.write_text(json.dumps({"request_id": uuid.uuid4().hex, "operation": "put",
                           "payload": queue_fixtures.put_payload([queue_fixtures.task_spec("pending")])}))
        request.chmod(0o600)
        store.queue_apply(generation, store.queue_status()["revision"], str(request))
        store.invalidate(generation)
        summary = self.base / "manual-checkpoint"
        summary.write_text("All workers stopped; keep both merge sides.")
        summary.chmod(0o600)
        saved = checkpoint.save(self.home, source / "task", "move", summary,
                                "absent", "verified", "codex", self.session)
        settings = dict(**self.options, checkpoint_id="move", checkpoint_sha256=saved["sha256"],
                        project_scope="task", expected_origin_ref="refs/heads/feature/human",
                        expected_origin_head=self.handoff_head, worktree=target)
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="move-checkpoint")
        return source, target, lane, side, stages, store, settings

    def test_manual_relocation_keeps_open_merge_and_queue_paused(self):
        source, target, lane, side, stages, store, settings = self.setup_manual_move()
        original = self.call("status")
        result = self.call("relocate", **settings)
        self.assertEqual(result["status"], "relocated_paused")
        self.assertEqual(git(lane, "ls-files", "-u"), stages)
        self.assertEqual(git(lane, "rev-parse", "MERGE_HEAD"), side)
        with self.assertRaises(tx.TransactionError):
            self.call("status")
        self.root = target
        current = self.call("status")
        self.assertEqual(current["owner_sha256"], original["owner_sha256"])
        self.assertEqual(current["destination"]["worktree"], str(target))
        self.assertEqual(git(target, "symbolic-ref", "HEAD"), "refs/heads/feature/human")
        receiver = tx._implement.milestone.queue_store(tx, target, self.session)
        with receiver.directory() as fd:
            self.assertFalse(receiver.current(fd)[2])
            queue, _ = receiver._milestone_read(fd)
            self.assertIn("pending", queue["tasks"])
        with self.assertRaises(ValueError):
            store.start("absent", "absent")
        # In a later explicit continuation the same owner can act from the sibling.
        self.call("resume", expected_owner_sha256=current["owner_sha256"],
                  intent_sha256=self.issue_receipt(self.session, turn="resume-in-sibling"),
                  quiescence_verified=True)
        (lane / "task/code.txt").write_text("resolved by fixture\n")
        git(lane, "add", "task/code.txt")
        self.assertIn("candidate_tree", self.call("prepare", slice_id="slice-two"))
        generation = receiver.start("absent", "absent")["generation"]
        revision = receiver.queue_status()["revision"]
        queued = receiver.path / f"implement-queue-request-{uuid.uuid4().hex}.json"
        queued.write_text(json.dumps({"request_id": uuid.uuid4().hex, "operation": "put",
                          "payload": queue_fixtures.put_payload([queue_fixtures.task_spec("next")])}))
        queued.chmod(0o600)
        receiver.queue_apply(generation, revision, str(queued))
        self.assertEqual(receiver.queue_status()["revision"], revision + 1)

    def test_paused_move_after_takeover_preserves_existing_allocation(self):
        self.pause()
        self.restart(intent_sha256=self.issue_receipt(self.session, turn="restart"))
        self.session = "successor"
        self.receipt = self.issue_receipt(self.session, turn="takeover")
        self.call("resume", expected_owner_sha256=self.call("status")["owner_sha256"],
                  expected_origin_head=self.tip, intent_sha256=self.receipt, quiescence_verified=True)
        child = fixture.ImplementLocalTests.allocate(self)["task"]
        parent = self.task
        lane = self.base / "unfinished-allocation"
        git(self.root, "worktree", "add", "-qb", "next-slice", str(lane))
        self.task = child
        (lane / "task/code.txt").write_text("pending allocated work\n")
        self.register(lane, ["task/code.txt"], slice_id="followup-one")
        child_owner = self.call("status")["owner_sha256"]
        self.task = parent
        # A fresh authorization of the same parent leaves existing child
        # grants intact until each one is independently resumed.
        self.call("resume", expected_owner_sha256=self.call("status")["owner_sha256"],
                  expected_origin_head=self.tip, intent_sha256=self.issue_receipt(self.session, turn="new-intent"),
                  quiescence_verified=True)
        self.task = child
        with self.assertRaisesRegex(tx.TransactionError, "resume the allocation"):
            self.call("prepare", slice_id="followup-one")
        self.task = parent
        target = self.base / "receiver"
        git(self.root, "worktree", "add", "-qb", "transfer", str(target))
        note = self.base / "verified"
        note.write_text("Paused with one open allocated lane.")
        note.chmod(0o600)
        saved = checkpoint.save(self.home, self.root / "task", "relocation", note,
                                "absent", "verified", "codex", self.session)
        before = self.call("status")
        options = dict(expected_owner_sha256=before["owner_sha256"], quiescence_verified=True,
                       intent_sha256=self.issue_receipt(self.session, turn="relocate"),
                       checkpoint_id="relocation", checkpoint_sha256=saved["sha256"], project_scope="task",
                       expected_origin_ref="refs/heads/feature/human", expected_origin_head=self.tip,
                       milestone_sha256=self.key, worktree=target)
        self.assertEqual(self.call("relocate", **options)["status"], "relocated_paused")
        self.root = target
        self.assertEqual(before["milestone"], self.call("status")["milestone"])
        self.task = child
        self.assertEqual(self.call("status")["owner_sha256"], child_owner)
        with self.assertRaisesRegex(tx.TransactionError, "resume the allocation"):
            self.call("prepare", slice_id="followup-one")
        fresh = self.issue_receipt(self.session, turn="continue-sibling")
        self.task = parent
        self.call("resume", expected_owner_sha256=before["owner_sha256"],
                  expected_origin_head=self.tip, intent_sha256=fresh, quiescence_verified=True)
        self.task = child
        self.call("resume", expected_owner_sha256=child_owner, expected_origin_head=self.tip,
                  intent_sha256=fresh, quiescence_verified=True)
        self.assertIn("candidate_tree", self.call("prepare", slice_id="followup-one"))

    def test_recover_completed_manual_move_uses_original_proof_and_owner(self):
        source, target, _, _, _, store, settings = self.setup_manual_move()
        generation = store.status()["generation"]
        self.call("relocate", **settings)
        self.root = target
        receiver = tx._implement.milestone.queue_store(tx, target, self.session)
        proof = receiver.path / "implement-heartbeat-relocated-stop.json"
        # Fixture represents a completed move made before stop evidence was retained.
        evidence = proof.read_bytes()
        proof.unlink()
        queue = receiver.path / "implement-ready-queue.json"
        before = queue.read_bytes()
        arguments = {"expected_owner_sha256": settings["expected_owner_sha256"]}
        with mock.patch.object(self, "session", "other-owner"), self.assertRaises(tx.TransactionError):
            self.call("recover-paused-queue", **arguments)
        with self.assertRaises(tx.TransactionError):
            self.call("recover-paused-queue", expected_owner_sha256="0" * 64)
        self.assertFalse(proof.exists())
        for damaged, replacement in ((queue, before + b" "), (store.relocation_fence, b"{}")):
            original = damaged.read_bytes()
            damaged.write_bytes(replacement)
            with self.assertRaises(tx.TransactionError):
                self.call("recover-paused-queue", **arguments)
            self.assertFalse(proof.exists())
            damaged.write_bytes(original)
        # A native lifecycle interruption can revoke an otherwise unstarted target.
        receiver.invalidate()
        self.assertEqual(self.call("recover-paused-queue", **arguments)["status"], "stopped_queue_verified")
        self.call("recover-paused-queue", **arguments)
        self.assertEqual(proof.read_bytes(), evidence)
        self.assertEqual(receiver.status()["recovery_generation"], generation)
        self.assertEqual(receiver.status()["generation"], "absent")
        self.assertEqual(queue.read_bytes(), before)
        with self.assertRaises(ValueError):
            store.status()
        proof.unlink()
        (store.path / "implement-heartbeat.json").unlink()
        with self.assertRaises(tx.TransactionError):
            self.call("recover-paused-queue", **arguments)
        self.assertFalse(proof.exists())
        self.assertEqual(queue.read_bytes(), before)

    def test_manual_relocation_fences_bound_family_until_queue_receipt(self):
        _, target, _, _, _, _, settings = self.setup_manual_move()
        real_unlink = os.unlink
        def power_loss(name, *args, **kwargs):
            if name == "implement-paused-relocation.json":
                raise OSError("interrupted before receiving queue was released")
            return real_unlink(name, *args, **kwargs)
        with mock.patch.object(os, "unlink", power_loss), self.assertRaises(tx.TransactionError):
            self.call("relocate", **settings)
        self.root = target
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="recover-bound")
        with self.assertRaisesRegex(tx.TransactionError, "prepared relocation"):
            self.call("resume", intent_sha256=settings["intent_sha256"],
                      expected_owner_sha256=settings["expected_owner_sha256"], quiescence_verified=True)
        self.assertEqual(self.call("relocate", **settings)["status"], "relocated_paused")

    def test_manual_relocation_fences_interrupted_move_and_recovers(self):
        source, target, lane, _, stages, store, settings = self.setup_manual_move()
        module = tx._implement.milestone
        with self.assertRaises(tx.TransactionError):
            self.call("relocate", **{**settings, "expected_origin_head": self.tip})
        real_git = module.git
        def interrupt(owner, checkout, *command, **options):
            if checkout == target and command[0] == "switch":
                raise OSError("interrupted during branch handoff")
            return real_git(owner, checkout, *command, **options)
        with mock.patch.object(module, "git", interrupt), self.assertRaises(tx.TransactionError):
            self.call("relocate", **settings)
        self.assertEqual(git(source, "branch", "--show-current"), "")
        with self.assertRaisesRegex(tx.TransactionError, "prepared relocation"):
            self.call("prepare", slice_id="slice-two")
        with self.assertRaises(ValueError):
            store.start("absent", "absent")
        self.root = target
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="finish-paused-transfer")
        local = lane / "task/code.txt"
        before = local.read_bytes()
        local.write_text("later edit")
        with self.assertRaisesRegex(tx.TransactionError, "registered work changed"):
            self.call("relocate", **settings)
        local.write_bytes(before)
        self.assertEqual(self.call("relocate", **settings)["status"], "relocated_paused")
        settings["intent_sha256"] = self.issue_receipt(self.session, turn="verify-target")
        self.assertEqual(self.call("relocate", **settings)["status"], "relocated_paused")
        self.assertEqual(git(lane, "ls-files", "-u"), stages)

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
        delivered = self.call("status")["destination"]
        git(self.root, "switch", "-c", "feature/receiver")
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
        interrupted = self.call("status")
        self.assertEqual(interrupted["milestone"]["status"], "RESUMING")
        self.assertEqual(interrupted["destination"], delivered)
        result = self.restart(intent_sha256=self.issue_receipt(self.session, turn="new-turn"), takeover=True)
        self.assertEqual(result["base"], self.tip)
        self.assertEqual(self.call("status")["destination"],
                         {"worktree": str(self.root), "ref": "refs/heads/feature/receiver", "head": self.tip})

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
        self.prepare_acceptance()
        self.pause()
        final = self.call("release", **self.release, **self.options, completed=True)
        self.assertEqual(final["status"], "COMPLETED")
        self.assertEqual(self.call("status")["milestone"]["status"], "COMPLETED")
        self.assertEqual(self.call("status")["status"], "closed")
        with self.assertRaises(tx.TransactionError):
            self.restart(intent_sha256=self.issue_receipt(self.session, turn="late"))

    def test_final_delivery_on_first_release(self):
        self.prepare_acceptance()
        self.delivery_key = self.deliver()["milestone_sha256"]
        self.retire()
        release = self.handoff("Accepted scope complete. Verified delivery on the original feature branch.")
        self.call("release", **release, **self.options, completed=True)
        status = self.call("status")
        self.assertEqual(status["status"], "closed")
        self.assertEqual(status["milestone"]["status"], "COMPLETED")
        self.assertEqual(status["destination"]["ref"], git(self.root, "symbolic-ref", "HEAD"))
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.tip)
        self.assertEqual((self.root / "task/code.txt").read_text(), "tested\n")
        self.assertFalse((self.root / "task/remove.txt").exists())

    def prepare_acceptance(self, **options):
        receipt = self.acceptance_helper.receipt_fixture(self.worker / "task", self.home, self.tip, "a" * 64,
                                                         self.base, **options)
        self.delivery["verification_sha256"] = receipt["sha256"]

    def test_final_release_rejects_substituted_scope(self):
        self.prepare_acceptance(authority="different/request")
        self.pause()
        with self.assertRaisesRegex(tx.TransactionError, "granted objective"):
            self.call("release", **self.release, **self.options, completed=True)

    def test_final_release_rejects_new_unreviewed_project_file(self):
        self.prepare_acceptance()
        self.pause()
        (self.root / "task/new").write_text("changed contract\n")
        git(self.root, "add", "task/new")
        git(self.root, "commit", "-qm", "New project behavior")
        with self.assertRaisesRegex(tx.TransactionError, "project changed"):
            self.call("release", **self.release, **self.options, completed=True)

    def test_paused_release_without_objective_evidence_cannot_be_completed(self):
        self.pause()
        with self.assertRaisesRegex(tx.TransactionError, "acceptance receipt"):
            self.call("release", **self.release, **self.options, completed=True)

    def test_claude_release_without_queue_validates_the_same_candidate(self):
        self.handoff_host = "claude"
        with mock.patch.dict(os.environ, {"SKILLS_AGENT": "claude", "CLAUDE_CONFIG_DIR": str(self.home),
                                          "SKILLS_SESSION_ID": self.session}):
            os.environ.pop("CODEX_THREAD_ID", None)
            self.prepare_acceptance()
            self.pause()
            self.assertEqual(self.call("release", **self.release, **self.options, completed=True)["status"], "COMPLETED")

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
        self.check_pending_queue_after_release(relocate=False)

    def test_git_release_relocates_same_session_with_pending_queue(self):
        self.check_pending_queue_after_release(relocate=True)

    def check_pending_queue_after_release(self, *, relocate):
        self.prepare_acceptance()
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
        if relocate:
            target = self.base / "queue receiver"
            git(self.root, "worktree", "add", "-qb", "transfer", str(target), self.tip)
            self.call("relocate", **self.options, milestone_sha256=self.key, worktree=target)
            self.root = target
        else:
            self.session = "next-receiver"
        self.restart(intent_sha256=self.issue_receipt(self.session), takeover=not relocate)
        self.assertEqual(store.queue_status(), prior)
        store = tx._implement.milestone.queue_store(tx, self.root, self.session)
        self.assertEqual(store.queue_status()["revision"], prior["revision"] + 1)
        generation = store.start("absent", "absent")["generation"]
        reconcile()
        self.assertEqual(store.queue_status()["counts"]["ready_coding"], 4)
        store.invalidate(generation)
