"""Real Git successor reads; native termination and repair authority are fixtures."""

import fcntl
from unittest import mock

import workflow_execution as engine
import workflow_protected_archive as codec
import workflow_revision_retirement as owner
from workflow_state import read, write
import test_workflow_design_revision as design_fixture
import test_workflow_protected_successor as successor_fixture


class SuccessorReadTests(design_fixture.RevisionFixture):
    classify = successor_fixture.SuccessorTests.classify
    prepare_revision = successor_fixture.SuccessorTests.prepare_revision
    review = successor_fixture.SuccessorTests.review
    seal = successor_fixture.SuccessorTests.seal
    shared_capacity = successor_fixture.SuccessorTests.shared_capacity
    replacement = successor_fixture.SuccessorTests.replacement
    dispatch_replacement = successor_fixture.SuccessorTests.dispatch_replacement
    archive = successor_fixture.SuccessorTests.archive
    dependency = successor_fixture.SuccessorTests.dependency
    retain = successor_fixture.SuccessorTests.retain
    retire = successor_fixture.SuccessorTests.retire
    reservation = successor_fixture.SuccessorTests.reservation
    immutable = successor_fixture.SuccessorTests.immutable
    complete = successor_fixture.SuccessorTests.complete

    def state_arguments(self):
        coordinator, wave, row, prepared, sealed = owner._sealed_context(
            self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        _, _, _, archive, binding = owner._candidate_context(
            self.run_dir, "FEAT-001", coordinator, wave, row, prepared, sealed)
        return self.run_dir, "FEAT-001", coordinator, wave, row, archive, binding

    def observed_read(self, arguments):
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
            value = owner._successor_state(*arguments, complete=True)
        return value, counts

    def assert_denied(self, arguments, code="RETIREMENT_REQUIRED"):
        with self.assertRaises(engine.ExecutionError) as raised:
            owner._successor_state(*arguments, complete=True)
        self.assertEqual(raised.exception.code, code)

    def test_codec_busy_mapping_requires_the_typed_error(self):
        message = "protected archive attempt still has an active owner"
        for error, code in ((codec.ArchiveBusy(message), "WORKFLOW_BUSY"),
                            (codec.ArchiveError(message), "PROTECTED_ARCHIVE_INCOMPLETE"),
                            (codec.PartialAttempt(message), "PROTECTED_ARCHIVE_PARTIAL")):
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(codec, "verify_capture", side_effect=error), \
                    self.assertRaises(engine.ExecutionError) as raised:
                owner._successor_codec("verify_capture")
            self.assertEqual(raised.exception.code, code)
            self.assertEqual(str(raised.exception), "protected successor codec proof is unavailable"
                             if isinstance(error, codec.ArchiveBusy) else message)

    def test_completed_read_verifies_each_proof_once_and_rejects_fresh_drift(self):
        self.retain()
        self.complete()
        arguments = self.state_arguments()
        paths = [*self.successor.rglob("*.json"),
                 *(self.run_dir / codec.STORE).rglob("*")]
        before = {path: (path.read_bytes(), path.stat().st_mode, path.stat().st_mtime_ns)
                  for path in paths if path.is_file() and not path.is_symlink()}
        with mock.patch.object(codec, "prepare_attempt", side_effect=AssertionError("read prepared")), \
                mock.patch.object(codec, "capture", side_effect=AssertionError("read captured")), \
                mock.patch.object(codec, "recover", side_effect=AssertionError("read recovered")):
            first, counts = self.observed_read(arguments)
            self.assertEqual(counts, {"capture": 7, "fsck": 2})
            second, counts = self.observed_read(arguments)
            self.assertEqual(second, first)
            self.assertEqual(counts, {"capture": 7, "fsck": 2})
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mode, path.stat().st_mtime_ns)
                                 for path in before})
        capture = first["capture"]["proof"]
        store = self.run_dir / codec.STORE
        payload = store / capture["archive_id"] / "history.pack"
        for path in (payload, self.successor / "post-recovery.json",
                     self.successor / "attempts/0003/complete.json"):
            with self.subTest(path=path.name):
                raw = path.read_bytes()
                if path.suffix == ".json":
                    value = read(path)
                    value["attempt"] = 1
                    write(path, value)
                else:
                    path.write_bytes(b"changed synthetic archive")
                try:
                    self.assert_denied(arguments, "RETIREMENT_REQUIRED" if path.suffix == ".json"
                                       else "PROTECTED_ARCHIVE_INCOMPLETE")
                finally:
                    path.write_bytes(raw)
                self.assertEqual(owner._successor_state(*arguments, complete=True), first)
        for phase in ("pre", "post"):
            recovery = first[phase]["proof"]
            root = store / "quarantines" / recovery["recovery_id"]
            candidate = root / "checkout/src/a.py"
            raw = candidate.read_bytes()
            candidate.write_bytes(b"changed recovered bytes\n")
            try:
                self.assert_denied(arguments, "PROTECTED_ARCHIVE_INCOMPLETE")
            finally:
                candidate.write_bytes(raw)
            lock = root / "activity.lock"
            with lock.open("rb") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assert_denied(arguments, "WORKFLOW_BUSY")
            self.assertEqual(owner._successor_state(*arguments, complete=True), first)
            saved = lock.with_name("saved-lock")
            lock.rename(saved)
            lock.write_bytes(b"")
            lock.chmod(0o600)
            try:
                self.assert_denied(arguments, "PROTECTED_ARCHIVE_INCOMPLETE")
            finally:
                lock.unlink()
                saved.rename(lock)
        # A read may not trust its early envelopes after other owner observations.
        release = owner._successor_release_verified
        raw = payload.read_bytes()

        def drift_during_read(*args):
            release(*args)
            payload.write_bytes(b"changed during owner observation")

        try:
            with mock.patch.object(owner, "_successor_release_verified", side_effect=drift_during_read):
                self.assert_denied(arguments, "PROTECTED_ARCHIVE_INCOMPLETE")
        finally:
            payload.write_bytes(raw)
        verify = codec.verify_recovery
        for selected in (self.successor / "post-recovery.json",
                         self.successor / "attempts/0003/complete.json",
                         self.successor / "attempts/0003/prepared.json"):
            raw = selected.read_bytes()

            def selected_drift(**kwargs):
                value = verify(**kwargs)
                if kwargs["recovery_id"] == first["post"]["proof"]["recovery_id"]:
                    changed = read(selected)
                    changed["attempt"] = 1
                    write(selected, changed)
                return value

            try:
                with mock.patch.object(codec, "verify_recovery", side_effect=selected_drift):
                    self.assert_denied(arguments)
            finally:
                selected.write_bytes(raw)
        self.assertEqual(owner._successor_state(*arguments, complete=True), first)
        self.immutable()

    def test_partial_and_orphan_histories_remain_fresh(self):
        self.retain()
        prepare = codec.prepare_attempt

        def orphan(**kwargs):
            prepare(**kwargs)
            raise RuntimeError("fixture orphan")

        with mock.patch.object(codec, "prepare_attempt", side_effect=orphan), \
                self.assertRaisesRegex(RuntimeError, "fixture orphan"):
            self.retire()
        publish = codec._write

        def partial(fd, name, data):
            publish(fd, name, data)
            if name == "index.bin":
                raise RuntimeError("fixture partial")

        with mock.patch.object(codec, "_write", side_effect=partial), \
                self.assertRaisesRegex(RuntimeError, "fixture partial"):
            self.retire()
        with self.assertRaisesRegex(engine.ExecutionError, "partial attempt retained"):
            self.retire()
        self.complete()
        arguments = self.state_arguments()
        value, counts = self.observed_read(arguments)
        self.assertEqual(counts, {"capture": 7, "fsck": 2})
        self.assertEqual(len(value["requests"]), 5)
        for name, field in (("0001/orphan.json", "data_admitted"),
                            ("0002/incomplete.json", "request_sha256")):
            path = self.successor / "attempts" / name
            raw = path.read_bytes()
            changed = read(path)
            changed[field] = "changed"
            write(path, changed)
            try:
                self.assert_denied(arguments)
            finally:
                path.write_bytes(raw)
        self.assertEqual(owner._successor_state(*arguments, complete=True), value)
        self.immutable()

    def test_unselected_complete_attempt_still_verifies_its_codec(self):
        self.retain()
        publish = owner._successor_publish

        def cut(path, value):
            publish(path, value)
            if path.name == "complete.json" and path.parent.name == "0001":
                raise RuntimeError("fixture attempt publication")

        with mock.patch.object(owner, "_successor_publish", side_effect=cut), \
                self.assertRaisesRegex(RuntimeError, "fixture attempt publication"):
            self.retire()
        self.assertFalse((self.successor / "capture.json").exists())
        arguments = self.state_arguments()
        with mock.patch.object(codec, "_verified_capture", wraps=codec._verified_capture) as verifier:
            value = owner._successor_state(*arguments, complete=False)
        self.assertIsNone(value["capture"])
        self.assertEqual(verifier.call_count, 1)
        proof = read(self.successor / "attempts/0001/complete.json")["proof"]
        payload = self.run_dir / codec.STORE / proof["archive_id"] / "history.pack"
        raw = payload.read_bytes()
        payload.write_bytes(b"changed unpublished capture")
        try:
            with self.assertRaises(engine.ExecutionError) as raised:
                owner._successor_state(*arguments, complete=False)
            self.assertEqual(raised.exception.code, "PROTECTED_ARCHIVE_INCOMPLETE")
        finally:
            payload.write_bytes(raw)
        self.complete()
        self.immutable()

    def test_removal_effect_cannot_reuse_an_earlier_verification(self):
        self.retain()
        publish = owner._successor_publish
        changed = []

        def corrupt_after_removal(path, value):
            publish(path, value)
            if path.name == "removed.json" and not changed:
                proof = read(self.successor / "pre-recovery.json")["proof"]
                candidate = (self.run_dir / codec.STORE / "quarantines" /
                             proof["recovery_id"] / "checkout/src/a.py")
                changed.append((candidate, candidate.read_bytes()))
                candidate.write_bytes(b"changed after source removal\n")

        with mock.patch.object(owner, "_successor_publish", side_effect=corrupt_after_removal), \
                self.assertRaises(engine.ExecutionError) as raised:
            self.retire()
        self.assertEqual(raised.exception.code, "PROTECTED_ARCHIVE_INCOMPLETE")
        self.assertTrue(changed)
        self.assertFalse(self.worker.exists())
        self.assertFalse((self.successor / "release-ready.json").exists())
        self.assertIn("FEAT-001/WAVE-001/TASK-001", self.reservation()["worktrees"])
        for candidate, raw in changed:
            candidate.write_bytes(raw)
        self.complete()
        self.immutable()
