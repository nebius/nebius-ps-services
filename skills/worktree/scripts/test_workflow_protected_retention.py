"""Real Git protected diagnostics; native termination remains an explicit fixture."""

import json
import hashlib
import os
from pathlib import Path
import subprocess
import unittest
from unittest import mock
import zlib

import workflow_execution as engine
import workflow_revision_retirement as owner
import workflow_protected_retention as protected
import workflow_capacity as capacity
from workflow_state import read, write
from test_workflow_design_revision import RevisionFixture
import test_workflow_revision_retirement as archives
import test_workflow_execution as fixtures
from test_workflow_fixture import complete_wave


class ProtectedRetentionTests(RevisionFixture):
    classify = archives.RetirementTests.classify
    prepare_revision = archives.RetirementTests.prepare_revision
    review = archives.RetirementTests.review
    seal = archives.RetirementTests.seal
    shared_capacity = archives.RetirementTests.shared_capacity
    replacement = archives.RetirementTests.replacement
    dispatch_replacement = archives.RetirementTests.dispatch_replacement
    archive = archives.RetirementTests.archive

    def dependency(self):
        worker = Path(self.assignment["worktree"])
        (worker / ".gitignore").write_text("dependency-cache/\n")
        target = worker / "dependency-cache/README.md"
        target.parent.mkdir()
        # Deliberately synthetic detector fixture, not a real endpoint or secret.
        target.write_text("https://fixture." + "internal/public-example\n")
        return target

    def test_sensitive_ignored_bytes_remain_and_capacity_is_charged(self):
        self.shared_capacity()
        target = self.dependency()
        original = target.read_bytes()
        before_assignment = read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"))
        self.replacement()
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(read(engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")), before_assignment)
        receipt = read(self.archive() / "retained.json")
        self.assertEqual(receipt["reason"], "sensitive_content")
        self.assertNotIn(original.decode().strip(), json.dumps(receipt))
        self.assertNotIn("README.md", json.dumps(receipt))
        self.assertFalse((self.archive() / "snapshot.json").exists())
        self.assertFalse((self.archive() / "retired.json").exists())
        reservation = read(self.run_dir.parents[2] / "workflow-capacity/reservations.json")["runs"][str(self.run_dir)]
        self.assertEqual(reservation["worktrees"], ["FEAT-001/WAVE-001/TASK-001", "FEAT-001/WAVE-002/TASK-002"])
        self.assertEqual(reservation["workers"], ["FEAT-001/WAVE-002/TASK-002"])
        from workflow_reconcile import resource_inventory
        rows = [row for row in resource_inventory(self.run_dir) if row.get("disposition") == "protected-retained"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["assignment_digest"], self.assignment["assignment_digest"])

    def test_oversized_archive_uses_bounded_streaming_without_copy(self):
        self.replacement(dispatch=False)
        with mock.patch.object(owner, "MAX_BYTES", 1):
            self.assertEqual(len(self.dispatch_replacement()), 1)
        self.assertEqual(read(self.archive() / "retained.json")["reason"], "archive_bytes")
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertFalse((self.archive() / "snapshot.json").exists())

    def test_retained_replay_checks_bytes_index_identity_and_termination(self):
        self.dependency()
        self.replacement()
        receipt = (self.archive() / "retained.json").read_bytes()
        owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
        self.assertEqual((self.archive() / "retained.json").read_bytes(), receipt)
        self.candidate.write_bytes(b"unexpected changed candidate\n")
        with self.assertRaisesRegex(engine.ExecutionError, "fingerprint changed"):
            owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
        self.assertEqual((self.archive() / "retained.json").read_bytes(), receipt)

    def test_stale_writer_and_receipt_tampering_do_not_admit_retention(self):
        self.dependency()
        self.replacement()
        retention_path = self.run_dir / "execution/FEAT-001/retentions/WAVE-001.json"
        retention = read(retention_path)
        write(retention_path, {**retention, "assignments": [*retention["assignments"], {"task_id": "TASK-999"}]})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "membership changed"):
                owner.observe_sealed_termination(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        finally:
            write(retention_path, retention)
        task_path = engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        task = read(task_path)
        write(task_path, {**task, "status": "running"})
        with self.assertRaisesRegex(engine.ExecutionError, "stopped assignment"):
            owner.protected_disposition(self.run_dir, self.assignment)
        write(task_path, task)
        path = self.archive() / "retained.json"
        value = read(path)
        write(path, {**value, "binding": {**value["binding"], "termination_sha256": "0" * 64}})
        with self.assertRaisesRegex(engine.ExecutionError, "evidence changed"):
            owner.protected_disposition(self.run_dir, self.assignment)
        self.assertTrue(self.candidate.exists())

    def test_unsafe_bytes_after_sensitive_hit_do_not_get_qualified(self):
        self.dependency()
        self.replacement(dispatch=False)
        unsafe = Path(self.assignment["worktree"]) / "unsafe"
        os.link(self.candidate, unsafe)
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "single-link"):
                self.dispatch_replacement()
            self.assertFalse((self.archive() / "retained.json").exists())
        finally:
            unsafe.unlink()
        with mock.patch.object(protected, "MAX_BYTES", 1), self.assertRaises(engine.ExecutionError):
            self.dispatch_replacement()
        self.assertFalse((self.archive() / "retained.json").exists())

    def test_publication_interruption_replays_without_release_or_rewrite(self):
        self.dependency()
        self.replacement(dispatch=False)
        original = protected.write
        def interrupted(path, value, **kwargs):
            original(path, value, **kwargs)
            raise RuntimeError("fixture interruption after retained publication")
        with mock.patch.object(protected, "write", side_effect=interrupted), self.assertRaises(RuntimeError):
            self.dispatch_replacement()
        receipt = (self.archive() / "retained.json").read_bytes()
        self.assertEqual(len(self.dispatch_replacement()), 1)
        self.assertEqual((self.archive() / "retained.json").read_bytes(), receipt)
        self.assertTrue(self.candidate.exists())

    def test_retained_capacity_exhaustion_is_not_transient_waiting(self):
        self.dependency()
        self.replacement(dispatch=False)
        limits = capacity.policy(self.run_dir)
        # Patch the observer, retaining the admitted policy digest in reservations.
        original = capacity._occupied_worktrees
        def occupied(*args):
            return original(*args) | {("FEAT-999", "WAVE-001", f"TASK-{n:03}")
                                      for n in range(limits["worker_worktree_limit"])}
        with mock.patch.object(capacity, "_occupied_worktrees", side_effect=occupied):
            with self.assertRaisesRegex(engine.ExecutionError, "worktree budget"):
                self.dispatch_replacement()
            self.assertTrue(capacity.retained_capacity_blocks_next_wave(self.run_dir, "FEAT-001"))
        self.assertTrue(self.candidate.exists())
        self.assertTrue((self.archive() / "retained.json").exists())
        from workflow_continuation import status
        write(self.run_dir / "feature-queue.json", {"features": [{"id": "FEAT-001"}]})
        with mock.patch.object(capacity, "_occupied_worktrees", side_effect=occupied):
            self.assertEqual(status(self.run_dir)["status"], "INCOMPLETE_RESOURCE_RETAINED")

    def test_index_and_owner_lock_drift_are_rejected_without_working_file_changes(self):
        self.dependency()
        self.replacement()
        worker = Path(self.assignment["worktree"])
        reason = engine.worktrees(worker)[worker]["locked"]
        fixtures.git(worker, "worktree", "unlock", str(worker))
        with self.assertRaisesRegex(engine.ExecutionError, "worktree lock"):
            owner.protected_disposition(self.run_dir, self.assignment)
        fixtures.git(worker, "worktree", "lock", "--reason", reason, str(worker))
        owner.protected_disposition(self.run_dir, self.assignment)
        oid = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], cwd=worker,
                                      input=b"changed staging only\n").decode().strip()
        fixtures.git(worker, "update-index", "--add", "--cacheinfo", "100644", oid, "src/a.py")
        with self.assertRaisesRegex(engine.ExecutionError, "fingerprint changed"):
            owner.protected_disposition(self.run_dir, self.assignment)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)

    def test_corrupted_index_blob_bytes_cannot_hide_behind_valid_object_name(self):
        worker = Path(self.assignment["worktree"])
        original = b"unique staged object content\n"
        oid = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], cwd=worker,
                                      input=original).decode().strip()
        fixtures.git(worker, "update-index", "--add", "--cacheinfo", "100644", oid, "staged-only")
        protected.fingerprint(worker)
        path = engine.git_common_dir(worker) / "objects" / oid[:2] / oid[2:]
        saved = path.read_bytes()
        saved_mode = path.stat().st_mode & 0o777
        changed = b"forged staged object bytes!!\n"
        self.assertEqual(len(changed), len(original))
        path.chmod(0o600)
        try:
            path.write_bytes(zlib.compress(b"blob " + str(len(changed)).encode() + b"\0" + changed))
            with self.assertRaisesRegex(engine.ExecutionError, "object content changed"):
                protected.fingerprint(worker)
        finally:
            path.write_bytes(saved)
            path.chmod(saved_mode)

    def test_concurrent_change_prevents_retained_receipt_publication(self):
        self.dependency()
        self.replacement(dispatch=False)
        original = protected.fingerprint
        count = 0
        def changing(worktree):
            nonlocal count
            value = original(worktree)
            count += 1
            if count == 1:
                self.candidate.write_bytes(b"concurrent candidate drift\n")
            return value
        with mock.patch.object(protected, "fingerprint", side_effect=changing), self.assertRaisesRegex(
                engine.ExecutionError, "drifted before publication"):
            self.dispatch_replacement()
        self.assertFalse((self.archive() / "retained.json").exists())
        self.assertTrue(self.candidate.exists())

    def test_replay_keeps_assignment_scoped_lease_barrier(self):
        self.dependency()
        self.replacement()
        with mock.patch("workflow_resources.active_leases", return_value=[{
                "assignment_digest": self.assignment["assignment_digest"]}]), self.assertRaisesRegex(
                engine.ExecutionError, "runtime leases"):
            owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
        self.assertTrue(self.candidate.exists())

    def test_registered_index_and_resolve_undo_survive_git_gc(self):
        worker = Path(self.assignment["worktree"])
        identities = []
        for content in (b"unique conflict base\n", b"unique conflict left\n", b"unique conflict right\n"):
            identities.append(subprocess.check_output(["git", "hash-object", "-w", "--stdin"],
                                                      cwd=worker, input=content).decode().strip())
        rows = "".join(f"100644 {oid} {stage}\tconflict.txt\n" for stage, oid in enumerate(identities, 1))
        subprocess.run(["git", "update-index", "--index-info"], cwd=worker, input=rows.encode(),
                       check=True, capture_output=True)
        (worker / "conflict.txt").write_text("unique resolved staging\n")
        fixtures.git(worker, "add", "conflict.txt")
        before = protected.fingerprint(worker)
        fixtures.git(self.project, "gc", "--prune=now")
        self.assertEqual(protected.fingerprint(worker), before)
        for oid in identities:
            self.assertEqual(fixtures.git(worker, "cat-file", "-t", oid), "blob")

    def test_replacement_promotion_revalidation_and_next_feature_keep_diagnostics(self):
        target = self.dependency()
        assignment = self.replacement()[0]
        self.fixture.start_assignment(assignment, "WAVE-002")
        replacement = Path(assignment["worktree"]) / "src/a.py"
        replacement.parent.mkdir(exist_ok=True)
        replacement.write_text("VALUE = 'fresh replacement'\n")
        fixtures.finish_task(self.run_dir, "FEAT-001", "WAVE-002", "TASK-002",
                             "deterministic fixture checks", "fixture review",
                             "feat: fresh replacement", summary="Synthetic fixture, not live evidence")
        engine.integrate_wave(self.run_dir, "FEAT-001", "WAVE-002")
        complete_wave(self.run_dir, "FEAT-001", "WAVE-002", "combined checks", session=self.session)
        integrated = engine._load_coordinator(self.run_dir, "FEAT-001")
        self.assertEqual(integrated["status"], "integrated")
        self.assertEqual(len(integrated["cleanup_retained"]), 1)
        self.repair._verify_protected_cleanup(self.run_dir, integrated)
        engine.seal_feature(self.run_dir, "FEAT-001", "fixture checks", "feat: seal replacement")
        promoted = engine.promote_feature(self.run_dir, "FEAT-001", "fixture checks")
        self.assertEqual(promoted["status"], "done")
        self.assertEqual(len(promoted["cleanup_retained"]), 1)
        self.assertEqual(promoted["cleanup_retained"][0]["disposition"], "protected-retained")
        self.assertEqual(self.repair._current_promoted_head(self.run_dir, promoted), promoted["promoted_head"])
        with self.assertRaises(self.repair.RepairControlError):
            self.repair._current_promoted_head(self.run_dir, {**promoted, "cleanup_retained": []})
        capacity.reserve_integration(self.run_dir, self.project, "FEAT-002")
        self.assertTrue(target.exists())
        self.assertTrue(engine.local_branch_exists(self.project, self.assignment["branch"]))
        with self.assertRaisesRegex(engine.ExecutionError, "does not match"):
            owner.verify_protected_cleanup(self.run_dir, "FEAT-001", [])
        # Deterministic successor ownership; native session creation is separate.
        run_path = self.run_dir / "run.json"
        run = read(run_path)
        successor = "deterministic-successor"
        write(run_path, {**run, "coordinator_session_sha256": hashlib.sha256(successor.encode()).hexdigest()})
        try:
            with self.assertRaisesRegex(engine.ExecutionError, "bound native coordinator"):
                owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
            with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": successor}):
                owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
                capacity.reserve_integration(self.run_dir, self.project, "FEAT-002")
                _, _, admitted = owner.observe_sealed_termination(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                self.assertNotEqual(admitted["observer_session_hash"], hashlib.sha256(successor.encode()).hexdigest())
                evidence = next(path for path in (self.run_dir / "execution/FEAT-001/terminations").glob("*.json")
                                if read(path) == admitted)
                write(evidence, {**admitted, "observer_session_hash": hashlib.sha256(successor.encode()).hexdigest()})
                try:
                    with self.assertRaisesRegex(engine.ExecutionError, "exact stopped assignment"):
                        owner.observe_sealed_termination(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
                finally:
                    write(evidence, admitted)
        finally:
            write(run_path, run)


if __name__ == "__main__":
    unittest.main()
