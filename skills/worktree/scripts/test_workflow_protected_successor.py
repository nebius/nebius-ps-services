"""Real Git successor transactions; native worker termination is a named fixture."""

import hashlib
import os
from pathlib import Path
import subprocess
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_protected_archive as codec
import workflow_revision_retirement as owner
import workflow_reconcile as reconcile
import workflow_capacity as capacity
from workflow_state import WorkflowError, read, write
from test_workflow_design_revision import RevisionFixture
from test_workflow_protected_retention import ProtectedRetentionTests
from test_workflow_revision_retirement import RetirementTests
from test_workflow_test_revision import ConcurrentTestRevisionFixture
from test_workflow_test_retirement import TestRetirementConcurrencyTests
from test_workflow_automatic import AutomaticTests
import test_workflow_execution as fixtures


class SuccessorTests(RevisionFixture):
    classify = RetirementTests.classify
    prepare_revision = RetirementTests.prepare_revision
    review = RetirementTests.review
    seal = RetirementTests.seal
    shared_capacity = RetirementTests.shared_capacity
    replacement = RetirementTests.replacement
    dispatch_replacement = RetirementTests.dispatch_replacement
    archive = RetirementTests.archive
    dependency = ProtectedRetentionTests.dependency

    def retain(self):
        # The generic fixture's plan mkdir predates the private run owner.
        # Establish the real codec precondition before taking any baseline.
        self.run_dir.chmod(0o700)
        self.shared_capacity()
        self.sensitive = self.dependency()
        self.replacement(dispatch=False)
        owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001")
        self.worker = Path(self.assignment["worktree"])
        self.successor = self.archive() / owner.SUCCESSOR
        self.retained = (self.archive() / "retained.json").read_bytes()
        self.history = {path: path.read_bytes() for path in self.run_dir.rglob("*.json")
                        if not path.is_relative_to(self.run_dir / "worktrees")}

    def retire(self):
        return owner.retire_sensitive_revision_worker(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")

    def reservation(self):
        path = self.run_dir.parents[2] / "workflow-capacity/reservations.json"
        return read(path)["runs"][str(self.run_dir)]

    def immutable(self):
        self.assertEqual((self.archive() / "retained.json").read_bytes(), self.retained)
        for path, raw in self.history.items():
            self.assertEqual(path.read_bytes(), raw, path.name)
        self.assertFalse(any((self.archive() / name).exists()
                             for name in ("snapshot.json", "archived.json", "retired.json")))

    def complete(self):
        row = self.retire()
        self.assertEqual(row["disposition"], "protected-archived-diagnostic")
        self.assertEqual(row["authority"], "diagnostic-only")
        self.assertNotIn("path", row)
        self.assertNotIn("branch", row)
        self.assertFalse(self.worker.exists())
        self.assertFalse(engine.local_branch_exists(self.project, self.assignment["branch"]))
        self.assertNotIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        self.immutable()
        return row

    def test_complete_independent_copies_and_readers_preserve_history(self):
        staged = b"staged\x00binary\xff\n"
        self.candidate.write_bytes(staged)
        fixtures.git(self.candidate.parent, "add", "a.py")
        self.candidate.write_bytes(b"unstaged\x00bytes\xfe\n")
        self.candidate.chmod(0o755)
        (Path(self.assignment["worktree"]) / "empty").mkdir()
        (Path(self.assignment["worktree"]) / "link").symlink_to("absent-target")
        self.retain()
        row = self.complete()
        capture = read(self.successor / "capture.json")["proof"]
        for phase in ("pre-recovery", "post-recovery"):
            recovered = read(self.successor / (phase + ".json"))["proof"]
            checkout = self.run_dir / codec.STORE / "quarantines" / recovered["recovery_id"] / "checkout"
            self.assertEqual((checkout / "src/a.py").read_bytes(), b"unstaged\x00bytes\xfe\n")
            self.assertEqual((checkout / "src/a.py").stat().st_mode & 0o777, 0o755)
            self.assertTrue((checkout / "empty").is_dir())
            self.assertEqual(os.readlink(checkout / "link"), "absent-target")
            self.assertEqual(subprocess.check_output(["git", "show", ":src/a.py"], cwd=checkout), staged)
            self.assertEqual(codec.verify_recovery(run_root=self.run_dir, archive_id=capture["archive_id"],
                recovery_id=recovered["recovery_id"], expected_capture_proof=capture,
                expected_recovery_proof=recovered), recovered)
        before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.successor.rglob("*.json")}
        with mock.patch.object(codec, "prepare_attempt", side_effect=AssertionError("read-only path prepared data")), \
                mock.patch.object(codec, "capture", side_effect=AssertionError("read-only path captured")), \
                mock.patch.object(codec, "recover", side_effect=AssertionError("read-only path recovered")):
            owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
            self.assertEqual(reconcile.worker_inventory(self.run_dir), [row])
            self.assertEqual(reconcile.worker_inventory(self.run_dir, execution_id="FEAT-001"), [row])
            self.assertTrue(owner.verify_protected_cleanup(self.run_dir, "FEAT-001", [row]))
            _, _, _, _, sealed = owner._sealed_context(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
            self.assertTrue(owner.isolation_checkout(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001", sealed["sha256"]))
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.successor.rglob("*.json")}, before)
        self.assertEqual(self.retire(), row)
        self.immutable()

    def test_owner_publication_cuts_resume_without_reset_or_duplicate_attempt(self):
        self.retain()
        publish = owner._successor_publish
        # One real transaction is stopped after each successive publication.
        for target in ("intent.json", "request.json", "prepared.json", "complete.json", "capture.json",
                       "pre-recovery.json", "preservation.json", "removed.json", "post-recovery.json", "release-ready.json"):
            hit = []
            def cut(path, value):
                existed = path.exists()
                publish(path, value)
                if path.name == target and not existed and not hit:
                    hit.append(path)
                    raise RuntimeError("fixture publication cut")
            with mock.patch.object(owner, "_successor_publish", side_effect=cut):
                with self.assertRaisesRegex(RuntimeError, "publication cut"):
                    self.retire()
            self.assertTrue(hit)
            self.immutable()
            if target != "release-ready.json":
                self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        self.complete()
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 3)

    def test_capture_publication_before_owner_receipt_is_rederived(self):
        self.retain()
        capture = codec.capture
        def cut(*args, **kwargs):
            capture(*args, **kwargs)
            raise RuntimeError("fixture codec publication cut")
        with mock.patch.object(codec, "capture", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        self.assertTrue(self.worker.exists())
        self.assertFalse((self.successor / "capture.json").exists())
        self.complete()
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 3)

    def test_post_removal_codec_publication_before_owner_receipt_resumes(self):
        self.retain()
        recover = codec.recover
        def cut(**kwargs):
            value = recover(**kwargs)
            if (self.successor / "removed.json").exists():
                raise RuntimeError("fixture post-removal publication cut")
            return value
        with mock.patch.object(codec, "recover", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        self.assertFalse(self.worker.exists())
        self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        self.complete()
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 3)

    def test_prepare_orphan_retained_counted_and_never_adopted(self):
        self.retain()
        prepare = codec.prepare_attempt
        def cut(**kwargs):
            prepare(**kwargs)
            raise RuntimeError("fixture prepare publication cut")
        with mock.patch.object(codec, "prepare_attempt", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        first = self.successor / "attempts/0001"
        request = read(first / "request.json")
        orphan = owner._successor_attempt_path(self.run_dir, request)
        original = {p: p.read_bytes() for p in orphan.rglob("*") if p.is_file()}
        self.complete()
        self.assertTrue((first / "orphan.json").exists())
        self.assertFalse((first / "prepared.json").exists())
        self.assertEqual({p: p.read_bytes() for p in orphan.rglob("*") if p.is_file()}, original)
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 4)

    def test_exact_remove_and_ref_cuts_resume(self):
        self.retain()
        git = engine.git
        for expected in ("retire exactly owned protected worker", "retire exact protected worker branch"):
            def cut(cwd, arguments, action, **kwargs):
                result = git(cwd, arguments, action, **kwargs)
                if action == expected:
                    raise RuntimeError("fixture exact Git effect cut")
                return result
            with mock.patch.object(engine, "git", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
                self.retire()
            self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        self.complete()

    def test_release_effect_cut_replays_idempotently(self):
        self.retain()
        import workflow_projects as projects
        release = projects.release_resources
        def cut(*args, **kwargs):
            release(*args, **kwargs)
            raise RuntimeError("fixture physical release cut")
        with mock.patch.object(projects, "release_resources", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        before = self.reservation()
        self.assertNotIn("FEAT-001/WAVE-001/TASK-001", before["worktrees"])
        self.complete()
        self.assertEqual(self.reservation(), before)

    def test_foreign_lock_and_original_drift_deny_before_effects(self):
        self.retain()
        reason = engine.worktrees(self.project)[self.worker.resolve()]["locked"]
        fixtures.git(self.project, "worktree", "unlock", str(self.worker))
        fixtures.git(self.project, "worktree", "lock", "--reason", "another-owner", str(self.worker))
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        self.assertFalse(self.successor.exists())
        fixtures.git(self.project, "worktree", "unlock", str(self.worker))
        fixtures.git(self.project, "worktree", "lock", "--reason", reason, str(self.worker))
        self.candidate.write_bytes(b"unadmitted change\n")
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        self.assertTrue(self.worker.exists())
        self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])

    def test_renewed_writer_and_runtime_lease_deny(self):
        self.retain()
        path = engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        saved = read(path)
        write(path, {**saved, "status": "running"})
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        write(path, saved)
        with mock.patch("workflow_resources.active_leases", return_value=[{
                "assignment_digest": self.assignment["assignment_digest"]}]), self.assertRaises((engine.ExecutionError, WorkflowError)):
            self.retire()
        self.assertFalse(self.successor.exists())
        self.immutable()

    def test_completed_corruption_never_becomes_fresh_attempt(self):
        self.retain()
        self.complete()
        capture = read(self.successor / "capture.json")["proof"]
        payload = self.run_dir / codec.STORE / capture["archive_id"] / "index.bin"
        payload.write_bytes(b"corrupt")
        before = len(list((self.successor / "attempts").glob("*")))
        for operation in (self.retire, lambda: owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True),
                          lambda: reconcile.worker_inventory(self.run_dir),
                          lambda: owner.protected_disposition(self.run_dir, self.assignment)):
            with self.assertRaises((engine.ExecutionError, WorkflowError)):
                operation()
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), before)

    def test_other_retention_reasons_and_current_schema_never_gain_successor(self):
        self.retain()
        path = self.archive() / "retained.json"
        original = read(path)
        for replacement in ({**original, "reason": "archive_bytes"},
                            {**original, "schema": "workflow/current-contract-candidate-retained-v1",
                             "reason": "current_contract_history"}):
            write(path, replacement)
            with self.assertRaises(engine.ExecutionError):
                self.retire()
            self.assertFalse(self.successor.exists())
            self.assertTrue(self.worker.exists())
        write(path, original)
        self.immutable()

    def test_completed_recovery_receipt_missing_never_becomes_partial(self):
        self.retain()
        self.complete()
        recovery = read(self.successor / "post-recovery.json")["proof"]
        terminal = self.run_dir / codec.STORE / "quarantines" / recovery["recovery_id"] / "recovery.json"
        terminal.unlink()
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        self.assertFalse(terminal.exists())
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 3)

    def test_completed_started_records_remain_mandatory_for_all_readers(self):
        self.retain()
        row = self.complete()
        capture = read(self.successor / "capture.json")["proof"]
        recovery = read(self.successor / "post-recovery.json")["proof"]
        for path, missing in ((self.run_dir / codec.STORE / capture["archive_id"] / "started.json", True),
                              (self.run_dir / codec.STORE / "quarantines" / recovery["recovery_id"] / "started.json", False)):
            raw = path.read_bytes()
            if missing:
                path.unlink()
            else:
                path.write_bytes(b"{}")
            for operation in (self.retire, lambda: reconcile.worker_inventory(self.run_dir),
                              lambda: owner.verify_protected_cleanup(self.run_dir, "FEAT-001", [row]),
                              lambda: owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)):
                with self.assertRaises(engine.ExecutionError):
                    operation()
            path.write_bytes(raw)
            path.chmod(0o600)
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 3)

    def test_replacement_checkout_and_branch_never_removed(self):
        self.retain()
        self.complete()
        self.worker.mkdir()
        (self.worker / "foreign").write_bytes(b"preserve this replacement")
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        self.assertEqual((self.worker / "foreign").read_bytes(), b"preserve this replacement")
        (self.worker / "foreign").unlink()
        self.worker.rmdir()
        fixtures.git(self.project, "branch", self.assignment["branch"], self.tdd)
        with self.assertRaises(engine.ExecutionError):
            self.retire()
        self.assertTrue(engine.local_branch_exists(self.project, self.assignment["branch"]))

    def test_missing_original_retained_receipt_is_not_empty_inventory(self):
        self.retain()
        self.complete()
        (self.archive() / "retained.json").unlink()
        with self.assertRaises(engine.ExecutionError):
            reconcile.worker_inventory(self.run_dir)

    def test_sensitive_bytes_and_names_are_absent_from_successor_records(self):
        self.retain()
        secret = self.sensitive.read_bytes().strip()
        self.complete()
        for path in self.successor.rglob("*.json"):
            raw = path.read_bytes()
            self.assertNotIn(secret, raw)
            self.assertNotIn(b"dependency-cache", raw)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_storage_and_remaining_phase_admission_do_not_grant_repair_budget(self):
        self.retain()
        budget = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.run_dir.rglob("*.json")
                  if "repair" in str(p) or "failure" in str(p)}
        with mock.patch.object(owner.shutil, "disk_usage", return_value=type("Disk", (), {"free": 1})()), \
                self.assertRaisesRegex(engine.ExecutionError, "disk headroom"):
            self.retire()
        self.assertTrue(self.worker.exists())
        self.assertFalse((self.successor / "attempts").exists())
        self.assertEqual({p: hashlib.sha256(p.read_bytes()).hexdigest() for p in budget}, budget)
        self.complete()

    def test_prepared_orphans_exhaust_capture_slots_without_spending_later_phases(self):
        self.retain()
        prepare = codec.prepare_attempt
        def cut(**kwargs):
            prepare(**kwargs)
            raise RuntimeError("fixture orphan preparation")
        for _ in range(6):
            with mock.patch.object(codec, "prepare_attempt", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
                self.retire()
        with self.assertRaisesRegex(engine.ExecutionError, "reserved slots"):
            self.retire()
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 6)
        self.assertTrue(self.worker.exists())
        self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        self.immutable()

    def test_partial_capture_is_retained_then_continued_with_fresh_id(self):
        self.retain()
        publish = codec._write
        def cut(fd, name, data):
            publish(fd, name, data)
            if name == "index.bin":
                raise RuntimeError("fixture partial capture")
        with mock.patch.object(codec, "_write", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        with self.assertRaisesRegex(engine.ExecutionError, "partial attempt retained"):
            self.retire()
        first = self.successor / "attempts/0001"
        incomplete = (first / "incomplete.json").read_bytes()
        prepared = read(first / "prepared.json")
        original = codec.observe_attempt(run_root=self.run_dir, expected_intent=prepared)
        self.complete()
        self.assertEqual((first / "incomplete.json").read_bytes(), incomplete)
        self.assertEqual(codec.observe_attempt(run_root=self.run_dir, expected_intent=prepared), original)
        self.assertEqual(len(list((self.successor / "attempts").glob("*"))), 4)

    def test_shared_reconciler_preserves_pending_charge_and_rejects_corruption(self):
        self.retain()
        publish = owner._successor_publish
        def cut(path, value):
            publish(path, value)
            if path.name == "removed.json":
                raise RuntimeError("fixture removed cut")
        with mock.patch.object(owner, "_successor_publish", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        wave = read(engine.wave_path(self.run_dir, "FEAT-001", "WAVE-001"))
        capacity.reconcile_retired_wave(self.run_dir, "FEAT-001", wave)
        self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        assignment_path = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        original_assignment = read(assignment_path)
        assignment_path.unlink()
        reservation = self.reservation()
        with self.assertRaisesRegex(WorkflowError, "original assignment"):
            capacity.reconcile_retired_wave(self.run_dir, "FEAT-001", wave)
        self.assertEqual(self.reservation(), reservation)
        write(assignment_path, original_assignment)
        capture = read(self.successor / "capture.json")["proof"]
        payload = self.run_dir / codec.STORE / capture["archive_id"] / "history.pack"
        original = payload.read_bytes()
        payload.write_bytes(b"changed")
        reservation = self.reservation()
        with self.assertRaises(engine.ExecutionError):
            capacity.reconcile_retired_wave(self.run_dir, "FEAT-001", wave)
        self.assertEqual(self.reservation(), reservation)
        payload.write_bytes(original)
        self.complete()
        capacity.reconcile_retired_wave(self.run_dir, "FEAT-001", wave)
        self.assertNotIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])

    def test_ordinary_verify_only_never_republishes_missing_receipt(self):
        import base64
        self.replacement()
        snapshot = read(self.archive() / "snapshot.json")
        worker = Path(self.assignment["worktree"])
        fixtures.git(self.project, "worktree", "add", "-b", self.assignment["branch"],
                     str(worker), snapshot["candidate"]["head"])
        for name, entry in snapshot["candidate"]["files"].items():
            path = worker / name
            if entry["type"] == "directory":
                path.mkdir(parents=True, exist_ok=True)
                path.chmod(entry["mode"])
            elif entry["type"] == "symlink":
                path.symlink_to(entry["target"])
            elif entry["type"] == "file":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(base64.b64decode(entry["content"]))
                path.chmod(entry["mode"])
        index = Path(fixtures.git(worker, "rev-parse", "--git-path", "index"))
        if not index.is_absolute():
            index = worker / index
        index.write_bytes(base64.b64decode(snapshot["candidate"]["index"]))
        self.assertEqual(owner._snapshot(worker), snapshot["candidate"])
        archived = self.archive() / "archived.json"
        archived.unlink()
        before = {p: p.read_bytes() for p in self.archive().rglob("*") if p.is_file()}
        with self.assertRaises(engine.ExecutionError):
            owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001", verify_only=True)
        self.assertFalse(archived.exists())
        self.assertEqual({p: p.read_bytes() for p in self.archive().rglob("*") if p.is_file()}, before)
        self.assertTrue(worker.exists())


class SuccessorCapacityTests(ConcurrentTestRevisionFixture):
    replacement = TestRetirementConcurrencyTests.replacement
    dependency = ProtectedRetentionTests.dependency

    def retain(self):
        self.run_dir.chmod(0o700)
        self.peer(start=False)
        self.dependency()
        self.replacement()
        owner.retire_sealed_revision_workers(self.run_dir, "FEAT-001")
        self.worker = Path(self.assignment["worktree"])
        self.successor = (self.run_dir / "execution/FEAT-001/retired-workers"
                          / self.assignment["assignment_digest"] / owner.SUCCESSOR)
        self.assertFalse(read(self.run_dir / "run.json").get("shared_admission"))
        self.peer_before = {p: p.read_bytes() for p in (self.run_dir / "execution/FEAT-002").rglob("*.json")}

    def retire(self):
        return owner.retire_sensitive_revision_worker(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")

    def peer_occupancy(self):
        # The other execution observes global occupancy under its own policy.
        return capacity._occupied_worktrees(self.run_dir, self.project,
                                            capacity.policy(self.run_dir, execution_id="FEAT-002"))

    def select_distinct_assignment(self):
        """Named selection seam; real selected digest, Git, termination and archive.

        Support/baseline publication is covered by its owner tests. This fixture
        isolates consumers of engine.assignment_path from the original file.
        """
        original = engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        selected = self.run_dir / "context/fixture-selected-assignment.json"
        write(selected, self.assignment)
        previous = {**self.assignment, "created_at": "2000-01-01T00:00:00Z"}
        previous.pop("assignment_digest")
        previous["assignment_digest"] = engine.sha256_json(previous)
        engine._validate_assignment_record(previous)
        write(original, previous)
        select = engine.assignment_path
        def selection(run, execution, wave, task):
            if (run, execution, wave, task) == (self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"):
                return selected
            return select(run, execution, wave, task)
        patch = mock.patch.object(engine, "assignment_path", side_effect=selection)
        patch.start()
        self.addCleanup(patch.stop)
        self.assertNotEqual(previous["assignment_digest"], self.assignment["assignment_digest"])
        return original, patch

    def test_selected_assignment_keeps_nonshared_peer_charge_after_removal(self):
        self.retain()
        publish = owner._successor_publish
        def cut(path, value):
            publish(path, value)
            if path.name == "removed.json":
                raise RuntimeError("fixture removed cut")
        with mock.patch.object(owner, "_successor_publish", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        # Select at the read boundary after the real owner proved removal.
        # The fixture does not pretend to publish a support-revision lifecycle.
        original, selection = self.select_distinct_assignment()
        original_bytes = original.read_bytes()
        identity = ("FEAT-001", "WAVE-001", "TASK-001")
        self.assertFalse(self.worker.exists())
        self.assertIn(identity, self.peer_occupancy())
        original.unlink()
        with self.assertRaisesRegex(WorkflowError, "original assignment"):
            self.peer_occupancy()
        original.write_bytes(original_bytes)
        original.chmod(0o600)
        capture = read(self.successor / "capture.json")["proof"]
        payload = self.run_dir / codec.STORE / capture["archive_id"] / "history.pack"
        original_payload = payload.read_bytes()
        payload.write_bytes(b"changed")
        with self.assertRaises(engine.ExecutionError):
            self.peer_occupancy()
        payload.write_bytes(original_payload)
        self.assertEqual(original.read_bytes(), original_bytes)
        selection.stop()
        write(original, self.assignment)
        self.retire()
        original, _ = self.select_distinct_assignment()
        self.assertNotIn(identity, self.peer_occupancy())
        self.assertEqual(original.read_bytes(), original_bytes)
        self.assertEqual({p: p.read_bytes() for p in self.peer_before}, self.peer_before)

    def test_nonshared_peer_keeps_charge_through_every_removal_and_publication_cut(self):
        self.retain()
        identity = ("FEAT-001", "WAVE-001", "TASK-001")
        git = engine.git
        for action in ("retire exactly owned protected worker", "retire exact protected worker branch"):
            def cut(cwd, args, label, **kwargs):
                value = git(cwd, args, label, **kwargs)
                if label == action:
                    raise RuntimeError("fixture removal cut")
                return value
            with mock.patch.object(engine, "git", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
                self.retire()
            self.assertIn(identity, self.peer_occupancy())
        publish = owner._successor_publish
        for name in ("removed.json", "post-recovery.json", "release-ready.json", "complete.json"):
            def cut(path, value):
                fresh = not path.exists()
                publish(path, value)
                if path.name == name and fresh:
                    raise RuntimeError("fixture publication cut")
            with mock.patch.object(owner, "_successor_publish", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
                self.retire()
            self.assertEqual(identity in self.peer_occupancy(), name != "complete.json")
        self.retire()
        self.assertNotIn(identity, self.peer_occupancy())
        self.assertEqual({p: p.read_bytes() for p in self.peer_before}, self.peer_before)

    def test_nonshared_pending_archive_corruption_blocks_peer_inventory(self):
        self.retain()
        publish = owner._successor_publish
        def cut(path, value):
            publish(path, value)
            if path.name == "removed.json":
                raise RuntimeError("fixture removed cut")
        with mock.patch.object(owner, "_successor_publish", side_effect=cut), self.assertRaisesRegex(RuntimeError, "fixture"):
            self.retire()
        capture = read(self.successor / "capture.json")["proof"]
        (self.run_dir / codec.STORE / capture["archive_id"] / "history.pack").write_bytes(b"changed")
        with self.assertRaises(engine.ExecutionError):
            self.peer_occupancy()


class SuccessorHistoricalTests(unittest.TestCase):
    """Real automatic outer cleanup; inner execution is its named fixture seam.

    Full successor archive/ancestry proof is exercised by SuccessorTests. This
    lane isolates the surviving canonical release/repository proof consumers.
    """
    setUp = AutomaticTests.setUp
    git = staticmethod(AutomaticTests.git)
    freeze_basis = AutomaticTests.freeze_basis
    prepare = AutomaticTests.prepare
    record_gates = AutomaticTests.record_gates
    validate_final = AutomaticTests.validate_final

    def release_proof(self):
        return owner._successor_release_verified(self.run, "FEAT-001", self.coordinator,
            {"wave_id": "WAVE-001"}, {"task_id": "TASK-001"}, self.binding)

    def test_actual_outer_cleanup_releases_capacity_and_preserves_read_only_history(self):
        import workflow_automatic as automatic
        import workflow_interop as interop
        import workflow_projects as projects
        self.coordinator = {"git_root": str(self.outer), "selected_project_root": str(self.outer)}
        worker = self.run / "worktrees/FEAT-001/waves/WAVE-001/TASK-001"
        self.binding = {"worktree": str(worker), "branch": "codex/implement/fixture-retired-worker"}
        # Explicit absent-resource fixture; source/capture proofs are a separate
        # full real-Git lane, not fabricated in this cleanup-owner test.
        interop.record_resource(self.run, self.outer, kind="worker", path=worker,
                                branch=self.binding["branch"], state="planned")
        interop.record_resource(self.run, self.outer, kind="worker", path=worker,
                                branch=self.binding["branch"], state="absent")
        self.release_proof()
        reservation_path, reservations = projects._capacity(self.home)
        write(reservation_path, {**reservations, "runs": {}})
        with self.assertRaises(engine.ExecutionError):
            self.release_proof()
        write(reservation_path, reservations)
        self.prepare()
        self.validate_final()
        self.assertEqual(automatic.finish_aggregation(self.run, "automatic-test")["status"], "COMPLETE")
        self.assertNotIn(str(self.run), projects._capacity(self.home)[1]["runs"])
        self.assertFalse(self.outer.exists())

        def bytes_and_stats():
            return {p: (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns, p.stat().st_ctime_ns)
                    for p in self.root.rglob("*") if p.is_file() and not p.is_symlink()}
        before = bytes_and_stats()
        with mock.patch.object(interop, "_inspect_lease_identity", side_effect=AssertionError("live lease inspected")), \
                mock.patch.object(projects, "release", side_effect=AssertionError("release replayed")):
            self.release_proof()
            self.assertEqual(owner._retirement_repository(self.run, self.coordinator, historical=True), self.repo)
        self.assertEqual(bytes_and_stats(), before)
        with self.assertRaises(engine.ExecutionError):
            owner._retirement_repository(self.run, self.coordinator)

        interop_record = self.run / "execution/interop.json"
        saved_interop = interop_record.read_bytes()
        interop_record.unlink()
        with self.assertRaises(engine.ExecutionError):
            self.release_proof()
        interop_record.write_bytes(saved_interop)
        interop_record.chmod(0o600)

        delivery = self.run / "aggregation/delivery.json"
        saved = delivery.read_bytes()
        delivery.unlink()
        with self.assertRaises((WorkflowError, OSError)):
            self.release_proof()
        delivery.write_bytes(saved)
        delivery.chmod(0o600)
        bad = read(delivery)
        bad["validation_sha256"] = "f" * 64
        write(delivery, bad)
        with self.assertRaises(WorkflowError):
            self.release_proof()
        delivery.write_bytes(saved)
        self.outer.mkdir()
        with self.assertRaises(WorkflowError):
            self.release_proof()
        self.outer.rmdir()
        project = projects.get(self.run)
        registry = projects.registry(Path(read(self.run / "run.json")["git_common_dir"])) / (self.run.name + ".json")
        write(registry, {**project, "source_root": str(self.root / "replacement")})
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.release_proof()
        write(registry, project)
        self.release_proof()


def load_tests(loader, _standard_tests, _pattern):
    # Imported lifecycle fixture classes are support, not additional test lanes.
    return unittest.TestSuite(loader.loadTestsFromTestCase(case)
                              for case in (SuccessorTests, SuccessorCapacityTests, SuccessorHistoricalTests))


if __name__ == "__main__":
    unittest.main()
