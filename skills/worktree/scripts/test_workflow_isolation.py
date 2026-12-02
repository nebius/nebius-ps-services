"""Real Git qualification of isolated authoring and current-destination delivery."""
from pathlib import Path
import unittest
from unittest import mock

from test_workflow_automatic import AutomaticTests
import workflow_automatic as automatic
import workflow_delivery_target as destination
import workflow_projects as projects
from workflow_state import WorkflowError, read


class CurrentDeliveryTests(unittest.TestCase):
    setUp = AutomaticTests.setUp
    git = staticmethod(AutomaticTests.git)
    freeze_basis = AutomaticTests.freeze_basis
    prepare = AutomaticTests.prepare
    record_gates = AutomaticTests.record_gates
    validate_final = AutomaticTests.validate_final

    def test_deleted_starting_branch_delivers_to_replacement_and_allows_publication(self):
        import worktree_manager as manager
        old = self.git(self.repo, "branch", "--show-current")
        self.git(self.repo, "checkout", "-b", "human/replacement", "main")
        self.git(self.repo, "branch", "-D", old)
        (self.repo / "human.txt").write_text("preserve\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-m", "human work")
        candidate = self.prepare()
        self.assertEqual(manager.publication_guard(cwd=self.repo, action="push")["action"], "publication-guard")
        self.validate_final()
        result = automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(result["delivered_head"], candidate["candidate_head"])
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "human/replacement")
        self.assertEqual((self.repo / "human.txt").read_text(), "preserve\n")

    def test_movement_during_validation_retains_receipt_and_rebuilds(self):
        import workflow_validation as validation
        self.prepare()
        original = validation._run_check
        def move(*args, **kwargs):
            result = original(*args, **kwargs)
            (self.repo / "later.txt").write_text("later\n")
            self.git(self.repo, "add", "-A")
            self.git(self.repo, "commit", "-m", "concurrent human commit")
            return result
        with mock.patch.object(validation, "_run_check", side_effect=move):
            with self.assertRaisesRegex(WorkflowError, "destination moved"):
                automatic.validate_aggregation(self.run, "automatic-test")
        prior = list((self.run / "aggregation/operations").glob("*.json"))
        self.assertEqual(read(prior[0])["outcome"], "destination-moved")
        retained = prior[0].read_bytes()
        self.prepare()
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(prior[0].read_bytes(), retained)
        self.assertEqual((self.repo / "later.txt").read_text(), "later\n")

    def test_dirty_final_handoff_preserves_index_and_files(self):
        self.prepare()
        self.validate_final()
        (self.repo / "untracked.txt").write_text("human\n")
        before = (self.git(self.repo, "rev-parse", "HEAD"), self.git(self.repo, "write-tree"),
                  self.git(self.repo, "status", "--porcelain"))
        with self.assertRaises((WorkflowError, RuntimeError)):
            automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(before, (self.git(self.repo, "rev-parse", "HEAD"), self.git(self.repo, "write-tree"),
                                 self.git(self.repo, "status", "--porcelain")))
        self.assertTrue(self.outer.exists())

    def test_competing_finalizers_serialize_with_the_ordinary_commit_owner(self):
        import threading
        from contextlib import contextmanager
        import worktree_interop as interop
        self.prepare()
        self.validate_final()
        before = self.git(self.repo, "rev-parse", "HEAD")
        requested = threading.Event()
        entered = threading.Event()
        original = interop.commit_repository_lock
        @contextmanager
        def observed(primary):
            requested.set()
            with original(primary):
                entered.set()
                yield
        results, errors = [], []
        def finish():
            try:
                results.append(automatic.finish_aggregation(self.run, "automatic-test"))
            except Exception as error:
                errors.append(error)
        with original(self.repo), mock.patch.object(interop, "commit_repository_lock", observed):
            threads = [threading.Thread(target=finish) for _ in range(2)]
            for thread in threads:
                thread.start()
            self.assertTrue(requested.wait(30))
            self.assertFalse(entered.wait(.1))
            self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        for thread in threads:
            thread.join(60)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual([result["status"] for result in results], ["COMPLETE", "COMPLETE"])

    def test_destination_rename_preserves_workflow_edit(self):
        self.git(self.repo, "mv", "README.md", "renamed.md")
        self.git(self.repo, "commit", "-m", "rename destination")
        candidate = self.prepare()
        checkout = Path(candidate["candidate_worktree"])
        self.assertEqual((checkout / "renamed.md").read_text(), "implemented\n")
        self.assertFalse((checkout / "README.md").exists())
        self.assertIsNotNone(automatic._candidate(self.run)[0]["reconciliation_sha256"])

    def test_crash_after_promotion_then_human_switch_recovers_without_switching_back(self):
        self.prepare()
        self.validate_final()
        update = projects.update
        def crash(*args, **kwargs):
            if kwargs.get("state") == "delivered":
                raise RuntimeError("injected crash after promotion")
            return update(*args, **kwargs)
        with mock.patch.object(projects, "update", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "injected crash"):
                automatic.finish_aggregation(self.run, "automatic-test")
        self.git(self.repo, "checkout", "-b", "human/next", "main")
        (self.repo / "keep.txt").write_text("dirty human work\n")
        result = automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "human/next")
        self.assertEqual((self.repo / "keep.txt").read_text(), "dirty human work\n")

    def test_crash_before_manifest_then_descendant_commit_recovers(self):
        import worktree_manager as manager
        self.prepare()
        self.validate_final()
        write_manifest = manager.write_manifest
        def crash(primary, manifest):
            if manifest.status == "integrated":
                raise RuntimeError("interrupted before integrated manifest")
            return write_manifest(primary, manifest)
        with mock.patch.object(manager, "write_manifest", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "interrupted before integrated manifest"):
                automatic.finish_aggregation(self.run, "automatic-test")
        (self.repo / "human-later.txt").write_text("preserve descendant\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-m", "human descendant")
        tip = self.git(self.repo, "rev-parse", "HEAD")
        result = automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), tip)
        self.assertEqual((self.repo / "human-later.txt").read_text(), "preserve descendant\n")

    def test_prepare_after_promoted_descendant_finalizes_original_destination(self):
        import worktree_manager as manager
        candidate = self.prepare()
        self.validate_final()
        original = destination.load(self.repo, projects.get(self.run)["outer"]["name"])
        write_manifest = manager.write_manifest
        def crash(primary, manifest):
            if manifest.status == "integrated":
                raise RuntimeError("interrupted before integrated manifest")
            return write_manifest(primary, manifest)
        with mock.patch.object(manager, "write_manifest", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "interrupted before integrated manifest"):
                automatic.finish_aggregation(self.run, "automatic-test")
        (self.repo / "later.txt").write_text("human descendant\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-m", "human descendant")
        branch = self.git(self.repo, "branch", "--show-current")
        tip = self.git(self.repo, "rev-parse", "HEAD")
        self.git(self.repo, "checkout", "-b", "human/next", "main")
        result = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "DELIVERED")
        receipt = read(self.run / "aggregation/delivery.json")
        self.assertEqual(receipt["head"], candidate["candidate_head"])
        self.assertEqual(receipt["target"]["destination"]["binding"], original["intent_sha256"])
        self.assertEqual(self.git(self.repo, "rev-parse", branch), tip)
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "human/next")

    def test_default_generations_preserve_default_and_clean_retired_targets(self):
        self.git(self.root / "origin.git", "symbolic-ref", "HEAD", "refs/heads/main")
        self.git(self.repo, "checkout", "main")
        self.prepare()
        prior = destination.load(self.repo, projects.get(self.run)["outer"]["name"])
        (self.repo / "local-default.txt").write_text("human default commit\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-m", "human default moves")
        human = self.git(self.repo, "rev-parse", "HEAD")
        self.prepare()
        current = destination.load(self.repo, projects.get(self.run)["outer"]["name"])
        self.assertGreater(current["intent"]["generation"], prior["intent"]["generation"])
        self.assertEqual(destination.checkout(self.repo, Path(prior["intent"]["checkout"]))["status"], "owned")
        self.validate_final()
        result = automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), human)
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
        self.assertFalse(Path(prior["intent"]["checkout"]).exists())
        self.assertNotEqual(Path(result["project_root"]), self.repo)

    def test_stale_local_default_hint_never_promotes_the_actual_remote_default(self):
        self.git(self.repo, "checkout", "-b", "new-default", "main")
        self.git(self.repo, "push", "origin", "new-default")
        self.git(self.root / "origin.git", "symbolic-ref", "HEAD", "refs/heads/new-default")
        self.assertEqual(self.git(self.repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"), "origin/main")
        before = self.git(self.repo, "rev-parse", "HEAD")
        self.prepare()
        target = destination.load(self.repo, projects.get(self.run)["outer"]["name"])
        self.assertEqual(target["intent"]["kind"], "owned-default")
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(self.repo, "branch", "--show-current"), "new-default")

    def test_resolved_paths_reject_human_and_symlink_outputs(self):
        from workflow_workspace import guard_paths
        guard_paths(self.run, self.outer)
        with self.assertRaises(WorkflowError):
            guard_paths(self.run, self.repo)
        link = self.outer / "escape"
        link.symlink_to(self.repo, target_is_directory=True)
        with self.assertRaises(WorkflowError):
            guard_paths(self.run, self.outer, [link / "file"])

    def test_binary_and_spec_conflicts_resolve_only_in_candidate(self):
        import workflow_interop
        for checkout, marker in ((self.outer, b"workflow"), (self.repo, b"destination")):
            (checkout / "asset.bin").write_bytes(b"\0" + marker)
            (checkout / "contract.md").write_text(marker.decode() + " requirement\n")
            self.git(checkout, "add", "-A")
            self.git(checkout, "commit", "-m", marker.decode() + " changes")
        self.child = self.git(self.outer, "rev-parse", "HEAD")
        workflow_interop.record_promotion(self.run, self.outer, self.child)
        self.freeze_basis()
        before = self.git(self.repo, "rev-parse", "HEAD")
        conflict = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(conflict["status"], "conflict")
        candidate = Path(conflict["recovery_worktree"])
        self.assertIn("asset.bin", self.git(candidate, "diff", "--name-only", "--diff-filter=U"))
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        (candidate / "asset.bin").write_bytes(b"\0destination+workflow")
        (candidate / "contract.md").write_text("destination requirement\nworkflow requirement\n")
        self.git(candidate, "add", "-A")
        resolved = automatic.prepare_aggregation(self.run, "automatic-test")
        self.assertEqual(resolved["status"], "validation-required")
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual((self.repo / "asset.bin").read_bytes(), b"\0destination+workflow")
        self.assertEqual((self.repo / "contract.md").read_text(), "destination requirement\nworkflow requirement\n")

    def test_already_present_delta_keeps_destination_tree(self):
        (self.repo / "README.md").write_text("implemented\n")
        self.git(self.repo, "add", "-A")
        self.git(self.repo, "commit", "-m", "independently delivered change")
        tree = self.git(self.repo, "rev-parse", "HEAD^{tree}")
        self.prepare()
        identity = automatic._candidate(self.run)[0]
        proof = read(self.run / "aggregation/reconciliation" / (identity["reconciliation_sha256"] + ".json"))
        self.assertTrue(proof["already_present"])
        self.validate_final()
        automatic.finish_aggregation(self.run, "automatic-test")
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD^{tree}"), tree)

    def test_runtime_pin_survives_other_bundle_and_rejects_tampering(self):
        from workflow_runtime import binding, verify
        first = binding(self.run)
        original = (self.run / "runtime/current.json").read_bytes()
        target = Path(first["catalog"]) / "implement/SKILL.md"
        target.chmod(0o600)
        target.write_text("tampered\n")
        with self.assertRaisesRegex(WorkflowError, "dependency changed"):
            verify(Path(first["catalog"]).parent, first["version"])
        self.assertEqual((self.run / "runtime/current.json").read_bytes(), original)


class SdlcCurrentDeliveryTests(CurrentDeliveryTests):
    workflow_owner = "agentic-sdlc"


def load_tests(loader, tests, pattern):
    return unittest.TestSuite([loader.loadTestsFromTestCase(CurrentDeliveryTests), loader.loadTestsFromTestCase(SdlcCurrentDeliveryTests)])


if __name__ == "__main__":
    unittest.main()
