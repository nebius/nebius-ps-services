"""Real Git destination qualification; inner execution remains synthetic."""
from pathlib import Path
import copy
import importlib.util
import json
import subprocess
import sys
import unittest
from unittest import mock

import workflow_automatic as automatic
import workflow_objectives as objectives
import workflow_delivery_target as destination
import workflow_projects as projects
import worktree_manager as manager
from workflow_state import WorkflowError, digest, read, write
from test_workflow_automatic import AutomaticTests


class DeliveryTargetTests(AutomaticTests):
    def setUp(self):
        accept = objectives.accept
        def accept_after_feature_commit(project, *args, **kwargs):
            (project / "already-merged.txt").write_text("original feature\n")
            self.git(project, "add", "-A")
            self.git(project, "commit", "-m", "human feature before managed run")
            return accept(project, *args, **kwargs)
        with mock.patch.object(objectives, "accept", side_effect=accept_after_feature_commit):
            super().setUp()
        self.remote = self.root / "origin.git"
        self.git(self.repo, "push", "origin", "--all")
        self.git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.policy = destination.configure(self.run, "automatic-test", {"mode": "current-checkout", "remote": "origin"})
        self.original = copy.deepcopy(read(self.run / "run.json"))
        self.original_outer = copy.deepcopy(projects.get(self.run)["outer"])
        self.git(self.repo, "checkout", "main")

    def advance_default(self, *, conflict=False):
        seed = self.root / "seed"
        if not seed.exists():
            self.git(self.root, "clone", str(self.remote), str(seed))
            self.git(seed, "config", "user.email", "test@example.com")
            self.git(seed, "config", "user.name", "Fixture")
        path = seed / ("README.md" if conflict else "upstream.txt")
        path.write_text((path.read_text() if path.exists() else "") + "upstream\n")
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-m", "advance default")
        self.git(seed, "push", "origin", "main")
        return self.git(seed, "rev-parse", "HEAD")

    def target(self):
        return destination.load(self.repo, self.original_outer["name"])

    def test_switched_dirty_checkout_preserved_through_full_delivery(self):
        default = self.advance_default()
        self.git(self.repo, "checkout", "main")
        (self.repo / "staged.txt").write_text("user staged\n")
        self.git(self.repo, "add", "-A")
        (self.repo / "untracked.txt").write_text("user untracked\n")
        before = (self.git(self.repo, "rev-parse", "HEAD"), self.git(self.repo, "write-tree"),
                  self.git(self.repo, "status", "--porcelain"))
        candidate = self.prepare()
        target = self.target()
        self.assertEqual(target["intent"]["remote"]["default_head"], default)
        self.assertEqual(manager._merge_parents(self.repo, candidate["candidate_head"]), (default, self.child))
        self.validate_final()
        result = automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "COMPLETE")
        path = Path(target["intent"]["checkout"])
        self.assertEqual(result["project_root"], str(path))
        self.assertTrue((path / "upstream.txt").exists())
        self.assertEqual(before, (self.git(self.repo, "rev-parse", "HEAD"), self.git(self.repo, "write-tree"),
                                  self.git(self.repo, "status", "--porcelain")))
        self.assertEqual(read(self.run / "run.json"), self.original)
        self.assertEqual(projects.get(self.run)["outer"], self.original_outer)
        self.assertEqual(destination.checkout(self.repo, path)["status"], "released")
        self.assertEqual(manager.publication_guard(cwd=path, action="create-pr")["status"], "allowed")
        self.assertEqual(manager.inspect_managed_anchor(cwd=path)["status"], "unmanaged")
        self.assertEqual(automatic.finish_aggregation(self.run, "automatic-test"), result)

    def test_deleted_original_ref_does_not_recreate_it(self):
        old = self.original_outer["source_branch"]
        self.git(self.repo, "checkout", "main")
        self.git(self.repo, "branch", "-D", old)
        self.prepare()
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertIsNone(manager._branch_head(self.repo, old))

    def test_pending_destination_denies_publication_without_blocking_human(self):
        self.prepare()
        target = Path(self.target()["intent"]["checkout"])
        self.assertEqual(destination.checkout(self.repo, target)["status"], "owned")
        with self.assertRaises(manager.WorktreeError):
            manager.publication_guard(cwd=target, action="create-pr")
        self.assertEqual(manager.publication_guard(cwd=self.repo, action="create-pr")["status"], "allowed")

    def test_remote_advance_requires_new_candidate_and_validation(self):
        first = self.prepare()
        self.validate_final()
        head = self.advance_default()
        with self.assertRaises(RuntimeError):
            automatic.finish_aggregation(self.run, "automatic-test")
        second = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertNotEqual(first["candidate_head"], second["candidate_head"])
        self.assertEqual(manager._merge_parents(self.repo, second["candidate_head"]), (head, self.child))
        self.assertEqual(projects.get(self.run)["drift_rebuilds"], 1)
        with self.assertRaises((WorkflowError, FileNotFoundError)):
            automatic.finish_aggregation(self.run, "automatic-test")
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")

    def test_failed_validation_cannot_be_hidden_by_default_advance(self):
        self.plan["final_checks"][0]["argv"] = ["{python}", "-I", "-c", "raise SystemExit(1)"]
        self.prepare()
        with self.assertRaises(WorkflowError):
            automatic.validate_aggregation(self.run, "automatic-test")
        before = self.target()
        self.advance_default()
        with self.assertRaises(WorkflowError):
            automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(self.target(), before)

    def test_foreign_destination_collision_has_no_creation_intent(self):
        name = self.original_outer["name"]
        self.git(self.repo, "branch", "delivery/" + name + "-delivery-1")
        self.freeze_basis()
        with self.assertRaises(WorkflowError):
            automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertIsNone(self.target())

    def test_creation_cut_replays_exact_resources(self):
        self.freeze_basis()
        original = destination._publish
        def crash(primary, name, intent, status):
            if status == "ready":
                raise RuntimeError("cut after Git creation")
            return original(primary, name, intent, status)
        with mock.patch.object(destination, "_publish", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "cut"):
                automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(self.target()["status"], "planned")
        result = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "validation-required")
        self.assertEqual(self.target()["intent"]["generation"], 1)

    def test_creation_cut_after_branch_before_checkout_replays_exact_ref(self):
        self.freeze_basis()
        original = manager._git
        def crash(repo, *args, **kwargs):
            if args[:4] == ("worktree", "add", "--no-track", "-b"):
                original(repo, "branch", args[4], args[-1])
                raise RuntimeError("cut after delivery ref")
            return original(repo, *args, **kwargs)
        with mock.patch.object(manager, "_git", side_effect=crash), self.assertRaisesRegex(RuntimeError, "cut after delivery ref"):
            automatic.prepare_aggregation(self.run, "automatic-test")
        target = self.target()
        self.assertEqual(target["status"], "planned")
        result = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "validation-required")
        self.assertEqual(self.target()["intent_sha256"], target["intent_sha256"])

    def interrupted_creation_then_move(self, *, branch_created, human_switch):
        self.freeze_basis()
        original = manager._git
        def crash(repo, *args, **kwargs):
            if args[:4] == ("worktree", "add", "--no-track", "-b"):
                if branch_created:
                    original(repo, "branch", args[4], args[-1])
                raise RuntimeError("interrupted delivery creation")
            return original(repo, *args, **kwargs)
        with mock.patch.object(manager, "_git", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "interrupted delivery creation"):
                automatic.prepare_aggregation(self.run, "automatic-test")
        old = self.target()
        self.assertEqual(old["status"], "planned")
        self.assertFalse(Path(old["intent"]["checkout"]).exists())
        if human_switch:
            self.git(self.repo, "checkout", "-b", "human/next")
        else:
            self.advance_default()
        automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(self.target()["intent"]["generation"], 2)
        self.validate_final()
        self.assertEqual(automatic.finish_aggregation(self.run, "automatic-test")["status"], "COMPLETE")
        self.assertFalse(Path(old["intent"]["checkout"]).exists())
        self.assertIsNone(manager._branch_head(self.repo, old["intent"]["branch"]))
        self.assertFalse(any(row.path == old["intent"]["checkout"] for row in manager.list_worktrees(self.repo)))

    def test_creation_cut_before_resources_then_default_move_completes_cleanup(self):
        self.interrupted_creation_then_move(branch_created=False, human_switch=False)

    def test_creation_cut_after_branch_then_human_switch_completes_cleanup(self):
        self.interrupted_creation_then_move(branch_created=True, human_switch=True)

    def test_retired_generation_cleanup_rejects_dangling_link_and_registration(self):
        from types import SimpleNamespace
        path = self.root / "retired-delivery"
        item = {"kind": "owned-default", "checkout": str(path), "branch": "delivery/retired",
                "base": self.git(self.repo, "rev-parse", "HEAD")}
        proof = self.run / "aggregation/destination-cleanup" / (digest(item) + ".json")
        write(proof, {"generation_sha256": digest(item), "head": item["base"], "status": "removed"})
        for kind in ("dangling-link", "registered"):
            with self.subTest(kind=kind):
                if kind == "dangling-link":
                    path.symlink_to(self.root / "missing-target")
                rows = [SimpleNamespace(path=str(path), branch=item["branch"])] if kind == "registered" else []
                with mock.patch.object(destination, "generations", return_value=[{}, item]), \
                        mock.patch.object(manager, "_branch_head", return_value=None), \
                        mock.patch.object(manager, "list_worktrees", return_value=rows):
                    with self.assertRaises(WorkflowError):
                        destination.cleanup_generations(self.run, projects.get(self.run), verify_only=True)
                if kind == "dangling-link":
                    self.assertTrue(path.is_symlink())
                    path.unlink()

    def test_conflict_is_retained_only_in_candidate(self):
        self.advance_default(conflict=True)
        self.freeze_basis()
        before = self.git(self.repo, "rev-parse", "HEAD")
        result = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(self.target()["status"], "ready")
        self.assertFalse((self.run / "aggregation/delivery.json").exists())

    def test_tampered_release_cannot_bypass_delivery_proof(self):
        self.prepare()
        value = self.target()
        write(destination._path(self.repo, self.original_outer["name"]), {**value, "status": "released"})
        with self.assertRaises((WorkflowError, FileNotFoundError)):
            destination.checkout(self.repo, Path(value["intent"]["checkout"]))

    def test_promotion_cut_reconciles_after_remote_advance(self):
        self.prepare()
        self.validate_final()
        original = manager.write_manifest
        def crash(primary, manifest):
            if manifest.status == "integrated":
                raise RuntimeError("cut after promotion")
            return original(primary, manifest)
        with mock.patch.object(manager, "write_manifest", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "cut"):
                automatic.finish_aggregation(self.run, "automatic-test")
        self.advance_default()
        self.assertEqual(automatic.finish_aggregation(self.run, "automatic-test")["status"], "COMPLETE")

    def test_squash_equivalent_default_and_retired_old_branch(self):
        self.advance_default()
        seed = self.root / "seed"
        (seed / "already-merged.txt").write_text("original feature\n")
        self.git(seed, "add", "-A")
        self.git(seed, "commit", "-m", "squashed human feature")
        self.git(seed, "push", "origin", "main")
        default = self.git(seed, "rev-parse", "HEAD")
        self.assertFalse(manager._is_ancestor(self.repo, self.original_outer["base_sha"],
                                             self.git(self.repo, "rev-parse", "main")))
        self.git(self.repo, "checkout", "main")
        self.git(self.repo, "branch", "-D", self.original_outer["source_branch"])
        candidate = self.prepare()
        self.assertEqual(manager._merge_parents(self.repo, candidate["candidate_head"]), (default, self.child))
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")

    def commit_owner(self, path, *, synthetic_inner=False):
        file = Path(__file__).resolve().parents[2] / "commit/scripts/commit_transaction.py"
        spec = importlib.util.spec_from_file_location("delivery_commit_test", file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        if synthetic_inner:
            # AutomaticTests deliberately synthesizes inner execution proofs.
            # Keep that explicit fixture in-process for the positive adapter
            # check; a real subprocess must reject its absent inner receipts.
            original = subprocess.run
            def call(argv, **kwargs):
                if argv[-1] == "delivery-checkout":
                    self.assertEqual(kwargs["cwd"], path)
                    result = manager._delivery_checkout(self.repo, path)
                    return subprocess.CompletedProcess(argv, 0, json.dumps(result), "")
                return original(argv, **kwargs)
            with mock.patch.object(module.subprocess, "run", side_effect=call):
                return module._managed_worktree_name(self.repo, path)
        return module._managed_worktree_name(self.repo, path)

    def test_commit_guard_requires_authentic_release_and_preserves_staged_work(self):
        self.prepare()
        path = Path(self.target()["intent"]["checkout"])
        self.assertEqual(self.commit_owner(path), self.original_outer["name"])
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        (path / "later.txt").write_text("ordinary user work\n")
        self.git(path, "add", "-A")
        tree = self.git(path, "write-tree")
        with self.assertRaisesRegex(RuntimeError, "ownership could not be verified"):
            self.commit_owner(path)
        self.assertIsNone(self.commit_owner(path, synthetic_inner=True))
        self.assertEqual(tree, self.git(path, "write-tree"))

    def test_tampered_checkout_field_cannot_bypass_commit_guard(self):
        self.prepare()
        value = self.target()
        path = Path(value["intent"]["checkout"])
        value["intent"]["checkout"] = str(self.repo)
        write(destination._path(self.repo, self.original_outer["name"]), value)
        with self.assertRaisesRegex(RuntimeError, "ownership could not be verified"):
            self.commit_owner(path)

    def replace_destination_with_foreign_repository(self):
        value = self.target()
        path = Path(value["intent"]["checkout"])
        branch = value["intent"]["branch"]
        self.git(self.repo, "worktree", "remove", str(path))
        self.git(self.root, "clone", "--no-hardlinks", str(self.repo), str(path))
        self.git(path, "checkout", branch)
        return path

    def test_foreign_same_head_checkout_rejected_before_promotion(self):
        self.prepare()
        self.validate_final()
        path = self.replace_destination_with_foreign_repository()
        before = self.git(path, "rev-parse", "HEAD")
        with self.assertRaisesRegex(RuntimeError, "checkout/ref changed"):
            automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(before, self.git(path, "rev-parse", "HEAD"))

    def test_foreign_same_head_checkout_rejected_after_release(self):
        self.prepare()
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        path = self.replace_destination_with_foreign_repository()
        with self.assertRaisesRegex(RuntimeError, "checkout/ref changed"):
            destination.checkout(self.repo, path)

    def test_nonstandard_remote_default_is_resolved(self):
        self.git(self.remote, "branch", "trunk", "main")
        self.git(self.remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.git(self.repo, "checkout", "-b", "trunk", "main")
        human_head = self.git(self.repo, "rev-parse", "HEAD")
        self.prepare()
        self.assertEqual(self.target()["intent"]["kind"], "owned-default")
        self.assertEqual(self.target()["intent"]["remote"]["default_branch"], "trunk")
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "--short", "HEAD"), "trunk")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), human_head)

    def test_remote_default_change_preserves_former_default_as_human_destination(self):
        self.git(self.remote, "branch", "trunk", "main")
        self.git(self.remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"), "origin/main")
        self.prepare()
        intent = self.target()["intent"]
        self.assertEqual((intent["kind"], intent["branch"]), ("human", "main"))
        self.assertIsNone(intent["remote"])
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "--short", "HEAD"), "main")
        self.assertEqual((self.repo / "README.md").read_text(), "implemented\n")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"), "origin/main")


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(DeliveryTargetTests(name) for name in DeliveryTargetTests.__dict__ if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
