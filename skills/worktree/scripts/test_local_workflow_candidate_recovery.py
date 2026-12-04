"""Stopped-candidate recovery with real private Git trees and explicit fault cuts."""

import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from local_workflow import workspace as w
import test_local_workflow_workspace as fixtures


class CandidateRecoveryTests(unittest.TestCase):
    setUp = fixtures.WorkspaceTests.setUp
    write = fixtures.WorkspaceTests.write
    capture = fixtures.WorkspaceTests.capture

    def candidate(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "retained change\n", task).chmod(0o600)
        result = w.finish_task(self.c, task, "one", ["app.py"])
        return task, result

    def salvage(self, task, claims=None, **kwargs):
        return w.salvage_candidate(
            self.c,
            task,
            "one",
            claims or ["app.py"],
            observed_quiescent=True,
            **kwargs,
        )

    def test_finished_seed_preserves_exact_bytes_modes_and_original_result(self):
        task, result = self.candidate()
        record = Path(self.c["workspace_root"]) / "task-records/one-1.json"
        original = record.read_bytes()
        seed = self.salvage(task, expected_fingerprint=result["candidate_fingerprint"])
        self.assertFalse(seed["validation_credit"])
        self.assertEqual(seed["source_attempt"], 1)
        new = w.seed_candidate(self.c, "one", 2, seed, ["app.py"])
        self.assertEqual(w.fingerprint(new), result["candidate_fingerprint"])
        self.assertEqual((new / "app.py").stat().st_mode & 0o777, 0o600)
        self.assertEqual(record.read_bytes(), original)
        finished = w.finish_task(self.c, new, "one", ["app.py"])
        self.assertEqual(finished["attempt"], 2)
        self.assertEqual(
            finished["candidate_fingerprint"], result["candidate_fingerprint"]
        )
        with self.assertRaises(w.WorkspaceError):
            w.seed_candidate(self.c, "one", 2, seed, ["app.py"])

    def test_closed_rejected_candidate_requires_new_scope_and_keeps_failure(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        (task / "app.py").unlink()
        self.write("new/fix.py", "new input\n", task).chmod(0o750)
        with self.assertRaises(w.WorkspaceError):
            w.finish_task(self.c, task, "one", ["app.py"])
        closed = w.close_task(self.c, task, "one", observed_quiescent=True)
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)
        seed = self.salvage(task, ["app.py", "new/**"])
        new = w.seed_candidate(self.c, "one", 2, seed, ["app.py", "new/**"])
        self.assertFalse((new / "app.py").exists())
        self.assertEqual((new / "new/fix.py").stat().st_mode & 0o777, 0o750)
        self.assertEqual(
            w._read_json(Path(self.c["workspace_root"]) / "task-records/one-1.json"),
            closed,
        )

    def test_active_or_unobserved_writer_is_not_salvageable(self):
        self.capture()
        task = w.create_task(self.c, "one", 1)
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)
        w.close_task(self.c, task, "one", observed_quiescent=True)
        with self.assertRaises(w.WorkspaceError):
            w.salvage_candidate(self.c, task, "one", ["app.py"])

    def test_symlink_and_hardlink_candidates_are_rejected(self):
        task, _ = self.candidate()
        (task / "alias").symlink_to(task / "app.py")
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task, ["app.py", "alias"])
        (task / "alias").unlink()
        os.link(task / "app.py", task / "alias")
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task, ["app.py", "alias"])

    def test_ignored_unclaimed_changes_are_not_hidden(self):
        self.write(".gitignore", "ignored.txt\n")
        task, _ = self.candidate()
        self.write("ignored.txt", "unclaimed\n", task)
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)

    def test_source_mode_drift_is_rejected(self):
        task, _ = self.candidate()
        (task / "app.py").chmod(0o644)
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)

    def test_seed_tamper_and_narrower_claims_are_rejected(self):
        task, _ = self.candidate()
        seed = self.salvage(task)
        with self.assertRaises(w.WorkspaceError):
            w.validate_salvage(self.c, seed, ["README.md"])
        (Path(seed["candidate_path"]) / "app.py").chmod(0o644)
        with self.assertRaises(w.WorkspaceError):
            w.validate_salvage(self.c, seed, ["app.py"])

    def test_source_drift_after_salvage_is_rejected(self):
        task, _ = self.candidate()
        seed = self.salvage(task)
        self.write("README.md", "late writer\n", task)
        with self.assertRaises(w.WorkspaceError):
            w.seed_candidate(self.c, "one", 2, seed, ["app.py"])
        self.assertFalse(
            (Path(self.c["workspace_root"]) / "task-records/one-2.json").exists()
        )

    def test_recovery_artifact_directories_remain_private(self):
        task, _ = self.candidate()
        parent = Path(self.c["workspace_root"]) / "salvage"
        parent.mkdir(mode=0o755)
        parent.chmod(0o755)
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)
        parent.chmod(0o700)
        seed = self.salvage(task)
        artifact_parent = Path(seed["artifact_path"]).parent
        artifact_parent.chmod(0o755)
        with self.assertRaises(w.WorkspaceError):
            w.validate_salvage(self.c, seed, ["app.py"])
        artifact_parent.chmod(0o700)
        Path(seed["candidate_path"]).chmod(0o755)
        with self.assertRaises(w.WorkspaceError):
            w.validate_salvage(self.c, seed, ["app.py"])

    def test_original_base_forgery_is_rejected(self):
        task, _ = self.candidate()
        path = Path(self.c["workspace_root"]) / "task-records/one-1.json"
        record = json.loads(path.read_text())
        record["base_manifest"]["README.md"]["sha256"] = "0" * 64
        path.write_text(json.dumps(record))
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)

    def test_original_capture_mode_forgery_is_rejected(self):
        task, _ = self.candidate()
        path = Path(self.c["workspace_root"]) / "task-records/one-1.json"
        record = json.loads(path.read_text())
        # Change a non-executable permission under both ordinary and private umasks.
        original_mode = record["base_manifest"]["README.md"]["mode"]
        record["base_manifest"]["README.md"]["mode"] = original_mode ^ 0o040
        self.assertNotEqual(record["base_manifest"]["README.md"]["mode"], original_mode)
        path.write_text(json.dumps(record))
        with self.assertRaises(w.WorkspaceError):
            self.salvage(task)

    def test_complete_directory_to_file_delta_is_preserved(self):
        self.write("replaced/nested/old.py", "old\n")
        self.capture()
        task = w.create_task(self.c, "one", 1)
        (task / "replaced/nested/old.py").unlink()
        (task / "replaced/nested").rmdir()
        (task / "replaced").rmdir()
        self.write("replaced", "replacement\n", task)
        w.finish_task(self.c, task, "one", ["replaced/**"])
        seed = self.salvage(task, ["replaced/**"])
        new = w.seed_candidate(self.c, "one", 2, seed, ["replaced/**"])
        self.assertEqual((new / "replaced").read_text(), "replacement\n")

    def test_salvage_publication_failure_keeps_original_and_no_complete_artifact(self):
        task, _ = self.candidate()
        path = Path(self.c["workspace_root"]) / "task-records/one-1.json"
        original = path.read_bytes()
        with patch.object(
            w, "_immutable_json", side_effect=OSError("injected publication cut")
        ):
            with self.assertRaises(OSError):
                self.salvage(task)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(
            list((path.parent.parent / "salvage").glob("*/salvage.json")), []
        )
        seed = self.salvage(task)
        self.assertTrue(Path(seed["artifact_path"]).is_file())

    def test_copy_race_is_rejected_before_publication(self):
        task, _ = self.candidate()
        writer = w._write_tree

        def mutate(*args):
            writer(*args)
            self.write("README.md", "race\n", task)

        with patch.object(w, "_write_tree", side_effect=mutate):
            with self.assertRaises(w.WorkspaceError):
                self.salvage(task)
        self.assertEqual(
            list((Path(self.c["workspace_root"]) / "salvage").glob("*/salvage.json")),
            [],
        )

    def test_seed_fault_leaves_creating_intent_and_refuses_blind_replay(self):
        task, _ = self.candidate()
        seed = self.salvage(task)
        writer = w._write_json

        def cut(path, value):
            if value.get("status") == "active":
                raise OSError("injected activation cut")
            return writer(path, value)

        with patch.object(w, "_write_json", side_effect=cut):
            with self.assertRaises(OSError):
                w.seed_candidate(self.c, "one", 2, seed, ["app.py"])
        path = Path(self.c["workspace_root"]) / "task-records/one-2.json"
        self.assertEqual(json.loads(path.read_text())["status"], "creating")
        with self.assertRaises(w.WorkspaceError):
            w.seed_candidate(self.c, "one", 2, seed, ["app.py"])

    def test_inherited_integrated_changes_are_bound_but_not_new_claims(self):
        self.capture()
        first = w.create_task(self.c, "earlier", 1)
        self.write("README.md", "prior accepted change\n", first)
        previous = w.finish_task(self.c, first, "earlier", ["README.md"])
        w.integrate_task(self.c, previous)
        task = w.create_task(self.c, "one", 1)
        self.write("app.py", "new task change\n", task)
        w.finish_task(self.c, task, "one", ["app.py"])
        seed = self.salvage(task)
        self.assertEqual(seed["changed_paths"], ["app.py"])
        self.assertEqual(seed["inherited_base_delta"], ["README.md"])
        self.assertEqual(seed["capture_delta"], ["README.md", "app.py"])
        new = w.seed_candidate(self.c, "one", 2, seed, ["app.py"])
        self.assertEqual((new / "README.md").read_text(), "prior accepted change\n")


if __name__ == "__main__":
    unittest.main()
