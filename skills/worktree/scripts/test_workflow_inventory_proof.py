"""Real retained-byte proofs; synthetic native identities remain fixture facts."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_reconcile as reconcile
import workflow_revision_retirement as retirement
from workflow_state import WorkflowError, read


class ReadSetObservationTests(unittest.TestCase):
    """Only private read-set mechanics; these observations grant no authority."""
    def test_live_tree_index_blob_membership_and_bounds_are_observed(self):
        import workflow_protected_retention as owner
        from test_workflow_execution import git
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        repo, worker = root / "repo", root / "worker"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "config", "user.name", "Read set fixture")
        git(repo, "config", "user.email", "fixture@example.com")
        (repo / "value.txt").write_text("original indexed bytes\n")
        git(repo, "add", "value.txt")
        git(repo, "commit", "-qm", "fixture")
        git(repo, "worktree", "add", "-qb", "read-set", str(worker))
        git(repo, "worktree", "lock", "--reason", "fixture retention", str(worker))
        def observe():
            return owner._inventory_binding(worker)
        first = observe()
        self.assertEqual(observe(), first)
        original = worker / "value.txt"
        original.write_text("changed but same directory membership\n")
        self.assertNotEqual(observe(), first)
        before = observe()
        original.chmod(0o755)
        self.assertNotEqual(observe(), before)
        before = observe()
        link = worker / "link"
        link.symlink_to("missing-one")
        self.assertNotEqual(observe(), before)
        before = observe()
        link.unlink()
        link.symlink_to("missing-two")
        self.assertNotEqual(observe(), before)
        before = observe()
        git(worker, "add", "value.txt")
        self.assertNotEqual(observe(), before)
        oid = git(worker, "rev-parse", ":value.txt")
        blob = repo / ".git/objects" / oid[:2] / oid[2:]
        raw = blob.read_bytes()
        mode = blob.stat().st_mode & 0o777
        try:
            blob.chmod(0o600)  # Corrupt only this fixture's otherwise read-only object.
            blob.write_bytes(b"corrupt indexed object\n")
            with self.assertRaises(engine.ExecutionError):
                observe()
        finally:
            blob.write_bytes(raw)
            blob.chmod(mode)
        with mock.patch.object(owner, "MAX_BYTES", 1), self.assertRaises(engine.ExecutionError):
            observe()
        with mock.patch.object(owner, "MAX_ENTRIES", 1), self.assertRaises(engine.ExecutionError):
            observe()
        with mock.patch.object(owner.os, "getuid", return_value=os.getuid() + 1), self.assertRaises(engine.ExecutionError):
            observe()


class InventoryProofTests(unittest.TestCase):
    def retained(self, *, successor):
        from test_workflow_protected_successor import SuccessorTests
        fixture = SuccessorTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.retain()
        if successor:
            fixture.complete()
        return fixture

    def test_live_candidate_write_after_full_proof_cannot_publish(self):
        fixture = self.retained(successor=False)
        with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"):
            proof = reconcile._WorkerInventoryProof(fixture.run_dir, "FEAT-001")
            fixture.candidate.write_bytes(fixture.candidate.read_bytes() + b"changed after full proof\n")
            # The old canonical full owner must still reject the changed bytes.
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                retirement.protected_disposition(fixture.run_dir, fixture.assignment)
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                proof.consume()

    def test_recovery_descendant_write_after_full_proof_cannot_publish(self):
        import workflow_protected_archive as codec
        fixture = self.retained(successor=True)
        with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"):
            counts = {"capture": 0, "fsck": 0}
            capture, git = codec._verified_capture, codec._git
            def counted_capture(*args, **kwargs):
                counts["capture"] += 1
                return capture(*args, **kwargs)
            def counted_git(repo, *args, **kwargs):
                if args and args[0] == "fsck":
                    counts["fsck"] += 1
                return git(repo, *args, **kwargs)
            with mock.patch.object(codec, "_verified_capture", side_effect=counted_capture), \
                    mock.patch.object(codec, "_git", side_effect=counted_git):
                proof = reconcile._WorkerInventoryProof(fixture.run_dir, "FEAT-001")
                self.assertEqual(counts, {"capture": 7, "fsck": 2})
            recovery = read(fixture.successor / "post-recovery.json")["proof"]
            checkout = fixture.run_dir / codec.STORE / "quarantines" / recovery["recovery_id"] / "checkout"
            candidate = Path(checkout) / "src/a.py"
            candidate.write_bytes(candidate.read_bytes() + b"changed after full proof\n")
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                retirement.protected_disposition(fixture.run_dir, fixture.assignment)
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                proof.consume()

    def test_mutation_inside_full_proof_invalidates_its_after_observation(self):
        fixture = self.retained(successor=False)
        inventory = reconcile.worker_inventory
        def changed(*args, **kwargs):
            rows = inventory(*args, **kwargs)
            fixture.candidate.write_bytes(fixture.candidate.read_bytes() + b"changed within proof\n")
            return rows
        with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"), \
                mock.patch.object(reconcile, "worker_inventory", side_effect=changed), \
                self.assertRaises((engine.ExecutionError, WorkflowError)):
            reconcile._WorkerInventoryProof(fixture.run_dir, "FEAT-001")

    def test_current_contract_full_proof_and_candidate_freshness(self):
        from test_workflow_current_retention import CurrentRetentionTests
        builder = CurrentRetentionTests()
        self.addCleanup(builder.doCleanups)
        fixture = builder.fixture(stopped=True)
        assignment, _, rows = builder.qualify(fixture)
        with engine._execution_transition_lock(fixture.run, fixture.execution):
            proof = reconcile._WorkerInventoryProof(fixture.run, fixture.execution)
            self.assertEqual(proof.consume(), rows)
            with self.assertRaisesRegex(WorkflowError, "already consumed"):
                proof.consume()
            fresh = reconcile._WorkerInventoryProof(fixture.run, fixture.execution)
            candidate = Path(assignment["worktree"]) / "slice-001.py"
            candidate.write_text("VALUE = 9\n")
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                fresh.consume()

    def test_pre_intent_orphan_remains_historical_without_fabricated_custody(self):
        import workflow_protected_archive as codec
        fixture = self.retained(successor=False)
        write_record = codec._write
        def cut(descriptor, name, value):
            if name == "intent.json":
                raise RuntimeError("fixture crash before intent publication")
            return write_record(descriptor, name, value)
        with mock.patch.object(codec, "_write", side_effect=cut), self.assertRaisesRegex(RuntimeError, "before intent"):
            fixture.retire()
        first = fixture.successor / "attempts/0001"
        request = read(first / "request.json")
        orphan = retirement._successor_attempt_path(fixture.run_dir, request)
        self.assertFalse((orphan / "intent.json").exists())
        fixture.complete()
        self.assertTrue((first / "orphan.json").exists())
        with engine._execution_transition_lock(fixture.run_dir, "FEAT-001"):
            proof = reconcile._WorkerInventoryProof(fixture.run_dir, "FEAT-001")
            self.assertEqual(proof.consume(), reconcile.worker_inventory(fixture.run_dir, execution_id="FEAT-001"))
            fresh = reconcile._WorkerInventoryProof(fixture.run_dir, "FEAT-001")
            (orphan / "new-evidence").write_text("new unexpected orphan content\n")
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                fresh.consume()
        self.assertFalse((orphan / "intent.json").exists())
        self.assertFalse((first / "prepared.json").exists())


if __name__ == "__main__":
    unittest.main()
