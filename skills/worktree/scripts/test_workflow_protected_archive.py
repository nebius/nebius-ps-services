"""Codec-only real Git recovery, independent of the original checkout/database."""

import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock
import zlib

import workflow_protected_archive as codec


class ProtectedArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="protected-archive-test-")
        self.root = Path(self.temporary.name).resolve()
        self.addCleanup(self.temporary.cleanup)
        self.repo = self.root / "original"
        self.repo.mkdir(mode=0o700)
        self.run = self.root / "run"
        self.run.mkdir(mode=0o700)
        self.identifier = "a" * 64
        self.recovery_sequence = 0
        self.intents = {}
        self.git("init", "-q")
        self.git("config", "user.name", "Archive Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        (self.repo / "tracked").write_bytes(b"original\n")
        self.git("add", "tracked")
        self.git("commit", "-qm", "initial history")
        self.head = self.git("rev-parse", "HEAD").decode().strip()

    def git(self, *args, cwd=None, data=None, check=True):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
        result = subprocess.run(["git", *args], cwd=cwd or self.repo, env=env, input=data,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if check and result.returncode:
            self.fail("synthetic Git fixture setup failed")
        return result.stdout if check else result

    def capture(self):
        key = ("capture", self.identifier)
        if key not in self.intents:
            self.intents[key] = codec.prepare_attempt(
                run_root=self.run, kind="capture", archive_id=self.identifier,
                source={"worktree": str(self.repo), "expected_head": self.head})
        return codec.capture(self.repo, run_root=self.run, archive_id=self.identifier,
                             expected_head=self.head, expected_intent=self.intents[key])

    def recover(self, proof, recovery_id=None):
        self.recovery_sequence += 1
        recovery_id = recovery_id or f"{self.recovery_sequence:064x}"
        key = ("recovery", recovery_id)
        if key not in self.intents:
            self.intents[key] = codec.prepare_attempt(
                run_root=self.run, kind="recovery", archive_id=self.identifier,
                recovery_id=recovery_id, expected_capture_proof=proof)
        result = codec.recover(run_root=self.run, archive_id=self.identifier,
                               recovery_id=recovery_id, expected_proof=proof, expected_intent=self.intents[key])
        path = self.run / codec.STORE / "quarantines" / result["recovery_id"] / "checkout"
        return result, path

    def archive(self):
        return self.run / codec.STORE / self.identifier

    def next_capture(self):
        self.identifier = f"{int(self.identifier, 16) + 1:064x}"

    def test_dirty_ignored_binary_modes_links_empty_directories_and_history_without_source(self):
        old_oid = self.git("rev-parse", "HEAD:tracked").strip()
        (self.repo / "tracked").write_bytes(b"second commit\n")
        self.git("commit", "-qam", "second history")
        self.head = self.git("rev-parse", "HEAD").decode().strip()
        (self.repo / "tracked").write_bytes(b"staged\0binary\xff\n")
        self.git("add", "tracked")
        (self.repo / "tracked").write_bytes(b"unstaged\0binary\xfe\n")
        (self.repo / ".gitignore").write_text("dependency/\n")
        private_name = "synthetic-sensitive-name"
        private_content = b"synthetic-sensitive-bytes\0\xfe"
        dependency = self.repo / "dependency"
        dependency.mkdir(mode=0o750)
        (dependency / private_name).write_bytes(private_content)
        (dependency / private_name).chmod(0o640)
        (self.repo / "empty").mkdir(mode=0o711)
        (self.repo / "executable").write_text("#!/bin/sh\nexit 17\n")
        (self.repo / "executable").chmod(0o751)
        os.symlink("/never/follow/synthetic-sensitive-target", self.repo / "link")
        (self.repo / "name\nwith-tab\t").write_text("odd names")
        index = (self.repo / ".git/index").read_bytes()
        logical = codec._walk(self.repo)[0]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            proof = self.capture()
            shutil.rmtree(self.repo)
            result, recovered = self.recover(proof)
        self.assertFalse(self.repo.exists())
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertNotIn(private_name, json.dumps(proof) + json.dumps(result))
        self.assertNotIn(private_content.decode(errors="replace"), json.dumps(proof))
        self.assertEqual(codec._walk(recovered)[0], logical)
        self.assertEqual((recovered / ".git/index").read_bytes(), index)
        self.assertEqual((recovered.parent / "staged.patch").read_bytes(),
                         (self.archive() / "staged.patch").read_bytes())
        self.assertEqual(self.git("rev-list", "--count", "HEAD", cwd=recovered), b"2\n")
        self.assertEqual(self.git("cat-file", "blob", old_oid.decode(), cwd=recovered), b"original\n")
        self.assertEqual(os.readlink(recovered / "link"), "/never/follow/synthetic-sensitive-target")
        self.assertEqual((recovered / "dependency" / private_name).read_bytes(), private_content)
        self.assertFalse((recovered / ".git/objects/info/alternates").exists())
        self.assertEqual(proof["authority"], result["authority"])
        self.assertEqual(result["authority"], "diagnostic-only")
        self.assertFalse(result["recovered_code_executed"])
        for path in self.archive().iterdir():
            self.assertTrue(path.is_file())
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
        self.assertEqual(stat.S_IMODE(self.archive().stat().st_mode), 0o700)

    def test_linked_worktree_and_common_git_database_can_both_disappear(self):
        common = self.repo
        worktree = self.root / "linked"
        self.git("worktree", "add", "-qb", "diagnostic-candidate", str(worktree))
        self.git("worktree", "lock", "--reason", "fixture-owner", str(worktree))
        self.repo = worktree
        (worktree / "tracked").write_text("retained work\n")
        proof = self.capture()
        shutil.rmtree(worktree)
        shutil.rmtree(common)
        _, recovered = self.recover(proof)
        self.assertEqual((recovered / "tracked").read_text(), "retained work\n")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=recovered).decode().strip(), self.head)

    def test_source_under_run_root_and_local_patch_settings_are_preserved(self):
        self.repo.rename(self.run / "source")
        self.repo = self.run / "source"
        self.git("config", "diff.context", "0")
        (self.repo / ".git/info/attributes").write_text("tracked binary\n")
        (self.repo / "tracked").write_bytes(b"local diff configuration\n")
        self.git("add", "tracked")
        proof = self.capture()
        saved_patch = (self.archive() / "staged.patch").read_bytes()
        self.assertIn(b"GIT binary patch", saved_patch)
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual((recovered.parent / "staged.patch").read_bytes(), saved_patch)

    def test_resolve_undo_blobs_survive_database_loss(self):
        oids = [self.git("hash-object", "-w", "--stdin", data=value).strip()
                for value in (b"base\n", b"left\n", b"right\n")]
        rows = b"".join(b"100644 " + oid + b" " + str(stage).encode() + b"\tconflict\n"
                        for stage, oid in enumerate(oids, 1))
        self.git("update-index", "--index-info", data=rows)
        (self.repo / "conflict").write_text("resolved\n")
        self.git("add", "conflict")
        undo = self.git("ls-files", "--resolve-undo", "-z")
        self.assertTrue(undo)
        index = (self.repo / ".git/index").read_bytes()
        proof = self.capture()
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual(self.git("ls-files", "--resolve-undo", "-z", cwd=recovered), undo)
        self.assertEqual((recovered / ".git/index").read_bytes(), index)
        for oid, data in zip(oids, (b"base\n", b"left\n", b"right\n")):
            self.assertEqual(self.git("cat-file", "blob", oid.decode(), cwd=recovered), data)

    def test_raw_index_cache_tree_objects_survive_database_loss(self):
        (self.repo / "tracked").write_text("staged cache-tree content\n")
        self.git("add", "tracked")
        staged_tree = self.git("write-tree").decode().strip()
        self.assertNotEqual(staged_tree, self.git("rev-parse", "HEAD^{tree}").decode().strip())
        index = (self.repo / ".git/index").read_bytes()
        proof = self.capture()
        manifest = json.loads((self.archive() / "manifest.json").read_bytes())
        self.assertIn(staged_tree, {row["oid"] for row in manifest["objects"]})
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual((recovered / ".git/index").read_bytes(), index)
        self.assertEqual(self.git("cat-file", "-t", staged_tree, cwd=recovered), b"tree\n")

    def test_cache_tree_normal_index_versions_and_skipped_checksum(self):
        captures = []
        for version in (2, 3, 4):
            self.git("update-index", "--no-skip-worktree", "tracked")
            (self.repo / "tracked").write_text(f"version {version} staged tree\n")
            self.git("add", "tracked")
            if version == 3:
                self.git("update-index", "--skip-worktree", "tracked")
            self.git("update-index", "--index-version=" + str(version))
            self.git("write-tree")
            if version == 4:
                self.git("-c", "index.skipHash=true", "update-index", "--force-write-index")
            index = (self.repo / ".git/index").read_bytes()
            self.assertEqual(int.from_bytes(index[4:8], "big"), version)
            if version == 4:
                self.assertEqual(index[-20:], bytes(20))
            self.identifier = f"{version:064x}"
            captures.append((self.identifier, self.capture(), index))
        shutil.rmtree(self.repo)
        for identifier, proof, index in captures:
            self.identifier = identifier
            _, recovered = self.recover(proof)
            self.assertEqual((recovered / ".git/index").read_bytes(), index)

    def test_invalidated_cache_tree_parent_preserves_valid_child_roots(self):
        for name in ("a", "b"):
            (self.repo / name).mkdir()
            (self.repo / name / "file").write_text(name + " staged\n")
        self.git("add", "a", "b")
        staged = self.git("write-tree").decode().strip()
        child = self.git("rev-parse", staged + ":a").decode().strip()
        (self.repo / "b/file").write_text("invalidated parent\n")
        self.git("add", "b/file")
        proof = self.capture()
        manifest = json.loads((self.archive() / "manifest.json").read_bytes())
        self.assertIn(child, manifest["tree_ids"])
        self.assertNotIn(staged, manifest["tree_ids"])
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual(self.git("cat-file", "-t", child, cwd=recovered), b"tree\n")

    def test_raw_sparse_index_is_explicitly_rejected_without_changing_it(self):
        for name in ("keep", "omit"):
            (self.repo / name).mkdir()
            (self.repo / name / "file").write_text(name)
        self.git("add", "keep", "omit")
        self.git("commit", "-qm", "sparse fixture")
        self.head = self.git("rev-parse", "HEAD").decode().strip()
        self.git("sparse-checkout", "init", "--cone", "--sparse-index")
        self.git("sparse-checkout", "set", "keep")
        index = (self.repo / ".git/index").read_bytes()
        self.assertIn(b"sdir", index)
        with self.assertRaisesRegex(codec.ArchiveError, "raw sparse index"):
            self.capture()
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)
        self.assertFalse((self.archive() / "capture.json").exists())

    def test_sha256_history_and_index(self):
        shutil.rmtree(self.repo)
        self.repo.mkdir(mode=0o700)
        self.git("init", "-q", "--object-format=sha256")
        self.git("config", "user.name", "Archive Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.repo / "tracked").write_text("sha256 content")
        self.git("add", "tracked")
        self.git("-c", "commit.gpgSign=false", "commit", "-qm", "sha256 history")
        self.head = self.git("rev-parse", "HEAD").decode().strip()
        proof = self.capture()
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=recovered).decode().strip(), self.head)

    def test_staged_deletion_recreation_intent_to_add_and_index_flags(self):
        self.git("rm", "-q", "tracked")
        (self.repo / "tracked").write_bytes(b"untracked recreation\n")
        (self.repo / "intent").write_bytes(b"intent bytes\n")
        self.git("add", "-N", "intent")
        (self.repo / "hidden").write_bytes(b"indexed\n")
        self.git("add", "hidden")
        self.git("update-index", "--assume-unchanged", "hidden")
        (self.repo / "hidden").write_bytes(b"hidden working change\n")
        index = (self.repo / ".git/index").read_bytes()
        flags = self.git("ls-files", "-v", "-z")
        proof = self.capture()
        shutil.rmtree(self.repo)
        _, recovered = self.recover(proof)
        self.assertEqual((recovered / ".git/index").read_bytes(), index)
        self.assertEqual(self.git("ls-files", "-v", "-z", cwd=recovered), flags)
        self.assertEqual((recovered / "tracked").read_bytes(), b"untracked recreation\n")
        self.assertEqual((recovered / "hidden").read_bytes(), b"hidden working change\n")

    def test_corrupt_source_blob_cannot_hide_behind_its_object_filename(self):
        oid = self.git("rev-parse", "HEAD:tracked").decode().strip()
        path = self.repo / ".git/objects" / oid[:2] / oid[2:]
        path.chmod(0o600)
        path.write_bytes(zlib.compress(b"blob 9\0forged!!\n"))
        with self.assertRaisesRegex(codec.ArchiveError, "integrity"):
            self.capture()
        self.assertFalse((self.archive() / "capture.json").exists())
        self.assertEqual((self.repo / "tracked").read_bytes(), b"original\n")

    def test_corrupt_or_missing_every_payload_and_manifest_rejects(self):
        proof = self.capture()
        for name in (*codec.PAYLOADS, "manifest.json", "capture.json"):
            path = self.archive() / name
            saved = path.read_bytes()
            for missing in (False, True):
                with self.subTest(payload=name, missing=missing):
                    if missing:
                        path.unlink()
                    else:
                        path.write_bytes(saved + b"corruption")
                    with self.assertRaises(codec.ArchiveError):
                        self.recover(proof)
                    path.write_bytes(saved)
                    path.chmod(0o600)

    def test_independently_held_proof_and_run_binding_are_required(self):
        proof = self.capture()
        altered = copy.deepcopy(proof)
        altered["manifest_sha256"] = "0" * 64
        with self.assertRaises(codec.ArchiveError):
            self.recover(altered)
        other = self.root / "other-run"
        shutil.copytree(self.run, other)
        with self.assertRaises(codec.ArchiveError):
            codec.verify_capture(run_root=other, archive_id=self.identifier, expected_proof=proof)
        self.assertEqual((self.repo / "tracked").read_bytes(), b"original\n")

    @contextlib.contextmanager
    def changed_device_number(self):
        """Same files and contents, a new numeric device observation everywhere."""
        original_stat, original_fstat = os.stat, os.fstat

        def changed(result):
            values = {key: getattr(result, key) for key in dir(result) if key.startswith("st_")}
            values["st_dev"] += 1
            return SimpleNamespace(**values)

        with mock.patch.object(os, "stat", side_effect=lambda *a, **k: changed(original_stat(*a, **k))), \
                mock.patch.object(os, "fstat", side_effect=lambda *a, **k: changed(original_fstat(*a, **k))):
            yield

    def test_device_number_change_preserves_proofs_and_allows_fresh_recovery(self):
        proof = self.capture()
        recovered, _ = self.recover(proof)
        before = {str(p.relative_to(self.run)): p.read_bytes()
                  for p in self.run.rglob("*") if p.is_file()}
        with self.changed_device_number():
            self.assertEqual(codec.verify_capture(run_root=self.run, archive_id=self.identifier,
                                                 expected_proof=proof), proof)
            self.assertEqual(codec.observe_attempt(
                run_root=self.run, expected_intent=self.intents[("capture", self.identifier)])["proof"], proof)
            self.assertEqual(self.capture(), proof)
            self.assertEqual(codec.verify_recovery(
                run_root=self.run, archive_id=self.identifier, recovery_id=recovered["recovery_id"],
                expected_capture_proof=proof, expected_recovery_proof=recovered), recovered)
            fresh, _ = self.recover(proof)
            self.assertEqual(codec.verify_recovery(
                run_root=self.run, archive_id=self.identifier, recovery_id=fresh["recovery_id"],
                expected_capture_proof=proof, expected_recovery_proof=fresh), fresh)
        self.assertEqual(before, {name: (self.run / name).read_bytes() for name in before})

    def test_device_number_change_does_not_accept_corruption_or_replaced_lock(self):
        proof = self.capture()
        payload = self.archive() / "tree.bin"
        saved = payload.read_bytes()
        with self.changed_device_number():
            payload.write_bytes(saved + b"corruption")
            with self.assertRaises(codec.ArchiveError):
                codec.verify_capture(run_root=self.run, archive_id=self.identifier, expected_proof=proof)
            payload.write_bytes(saved)
            lock = self.archive() / "activity.lock"
            lock.rename(self.root / "retained-original-lock")
            lock.write_bytes(b"")
            lock.chmod(0o600)
            with self.assertRaisesRegex(codec.ArchiveError, "replaced"):
                codec.verify_capture(run_root=self.run, archive_id=self.identifier, expected_proof=proof)

    def test_capture_preparation_and_publication_can_span_device_observations(self):
        source = {"worktree": str(self.repo), "expected_head": self.head}
        self.intents[("capture", self.identifier)] = codec.prepare_attempt(
            run_root=self.run, kind="capture", archive_id=self.identifier, source=source)
        with self.changed_device_number():
            proof = self.capture()
            self.assertEqual(self.capture(), proof)
        self.assertEqual(self.capture(), proof)
        # A terminal publication cut retains the data; reconciliation may
        # derive its original identity after another device-number observation.
        self.next_capture()
        write = codec._write

        def cut(fd, name, data):
            if name == "capture.json":
                raise OSError("publication cut")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=cut):
            with self.assertRaises(codec.ArchiveError):
                self.capture()
        with self.changed_device_number(), \
                mock.patch.object(codec, "_capture_new", side_effect=AssertionError("data replay")):
            proof = self.capture()
        self.assertEqual(self.capture(), proof)

    def test_capture_and_recovery_never_overwrite_prior_output(self):
        proof = self.capture()
        snapshot = {path.name: path.read_bytes() for path in self.archive().iterdir()}
        self.assertEqual(self.capture(), proof)
        result1, _ = self.recover(proof)
        result2, _ = self.recover(proof)
        self.assertNotEqual(result1["recovery_id"], result2["recovery_id"])
        self.assertEqual(snapshot, {path.name: path.read_bytes() for path in self.archive().iterdir()})

    def test_nested_git_special_file_and_hardlink_reject_without_source_effects(self):
        original = (self.repo / "tracked").read_bytes()
        index = (self.repo / ".git/index").read_bytes()
        nested = self.repo / "nested"
        nested.mkdir()
        (nested / ".git").write_text("not followed")
        with self.assertRaises(codec.ArchiveError):
            self.capture()
        (nested / ".git").unlink()
        self.next_capture()
        os.link(self.repo / "tracked", self.repo / "hardlink")
        with self.assertRaises(codec.ArchiveError):
            self.capture()
        (self.repo / "hardlink").unlink()
        self.next_capture()
        os.mkfifo(self.repo / "fifo")
        with self.assertRaises(codec.ArchiveError):
            self.capture()
        (self.repo / "fifo").unlink()
        self.assertEqual((self.repo / "tracked").read_bytes(), original)
        self.assertEqual((self.repo / ".git/index").read_bytes(), index)
        self.assertFalse((self.archive() / "capture.json").exists())

    def test_split_unmerged_and_gitlink_indexes_remain_unsupported(self):
        original = (self.repo / ".git/index").read_bytes()
        self.git("update-index", "--split-index")
        with self.assertRaisesRegex(codec.ArchiveError, "split index"):
            self.capture()
        self.git("update-index", "--no-split-index")
        self.next_capture()
        oid = self.git("rev-parse", "HEAD:tracked").strip()
        self.git("update-index", "--index-info", data=b"100644 " + oid + b" 1\tconflict\n")
        with self.assertRaisesRegex(codec.ArchiveError, "unmerged"):
            self.capture()
        (self.repo / ".git/index").write_bytes(original)
        self.next_capture()
        self.git("update-index", "--add", "--cacheinfo", "160000", self.head, "module")
        with self.assertRaisesRegex(codec.ArchiveError, "unsupported index"):
            self.capture()
        self.assertFalse((self.archive() / "capture.json").exists())

    def test_symlink_ancestors_archive_traversal_and_unsafe_permissions_reject(self):
        link = self.root / "linked-run"
        link.symlink_to(self.run, target_is_directory=True)
        with self.assertRaises(codec.ArchiveError):
            codec.prepare_attempt(run_root=link, kind="capture", archive_id=self.identifier,
                                  source={"worktree": str(self.repo), "expected_head": self.head})
        for identifier in ("../escape", "a/b", "a" * 63, "A" * 64):
            with self.subTest(identifier=identifier), self.assertRaises(codec.ArchiveError):
                codec.prepare_attempt(run_root=self.run, kind="capture", archive_id=identifier,
                                      source={"worktree": str(self.repo), "expected_head": self.head})
        self.run.chmod(0o755)
        with self.assertRaises(codec.ArchiveError):
            self.capture()
        self.run.chmod(0o700)
        with mock.patch.object(codec.os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaises(codec.ArchiveError):
                self.capture()
        self.assertFalse((self.root / "escape").exists())

    def test_payload_hardlink_and_permissions_are_rejected(self):
        proof = self.capture()
        payload = self.archive() / "tree.bin"
        alias = self.root / "payload-link"
        os.link(payload, alias)
        with self.assertRaises(codec.ArchiveError):
            self.recover(proof)
        alias.unlink()
        payload.chmod(0o644)
        with self.assertRaises(codec.ArchiveError):
            self.recover(proof)

    def test_combined_object_and_tree_limits_and_storage_fail_before_publication(self):
        original = (self.repo / "tracked").read_bytes()
        # Three objects plus two filesystem entries: neither class alone exceeds 4.
        with mock.patch.object(codec, "MAX_ENTRIES", 4):
            with self.assertRaisesRegex(codec.ArchiveError, "combined"):
                self.capture()
        self.next_capture()
        with mock.patch.object(codec, "MAX_BYTES", 32):
            with self.assertRaises(codec.ArchiveError):
                self.capture()
        self.next_capture()
        full = os.statvfs(self.run)
        fake = type("FullDisk", (), {"f_bavail": 0, "f_frsize": full.f_frsize})()
        with mock.patch.object(codec.os, "fstatvfs", return_value=fake):
            with self.assertRaisesRegex(codec.ArchiveError, "storage"):
                self.capture()
        self.assertEqual((self.repo / "tracked").read_bytes(), original)
        self.assertFalse((self.archive() / "capture.json").exists())

    def test_source_drift_prevents_capture_proof(self):
        real_walk = codec._walk
        calls = 0

        def changed(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                (self.repo / "tracked").write_bytes(b"concurrent writer\n")
            return real_walk(*args, **kwargs)

        with mock.patch.object(codec, "_walk", side_effect=changed):
            with self.assertRaisesRegex(codec.ArchiveError, "drifted"):
                self.capture()
        self.assertEqual((self.repo / "tracked").read_bytes(), b"concurrent writer\n")
        self.assertFalse((self.archive() / "capture.json").exists())

    def test_interrupted_capture_retains_input_and_partial_private_output(self):
        write = codec._write

        def interruption(fd, name, data):
            if name == "manifest.json":
                raise OSError("synthetic private error must not leak")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=interruption):
            with self.assertRaises(codec.ArchiveError) as error:
                self.capture()
        self.assertNotIn("synthetic private", str(error.exception))
        self.assertFalse((self.archive() / "capture.json").exists())
        self.assertEqual((self.repo / "tracked").read_bytes(), b"original\n")
        self.assertTrue((self.archive() / "history.pack").exists())
        with self.assertRaises(codec.ArchiveError):
            self.recover({})

    def test_interrupted_recovery_publishes_no_success_and_preserves_archive(self):
        proof = self.capture()
        original = {p.name: p.read_bytes() for p in self.archive().iterdir()}
        write = codec._write
        recovery_id = "d" * 64

        def interruption(fd, name, data):
            if name == "recovery.json":
                raise OSError("synthetic interruption")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=interruption):
            with self.assertRaises(codec.ArchiveError):
                self.recover(proof, recovery_id)
        quarantine = self.run / codec.STORE / "quarantines" / recovery_id
        self.assertTrue((quarantine / "checkout/.git/HEAD").exists())
        self.assertFalse((quarantine / "recovery.json").exists())
        intent = json.loads((quarantine / "intent.json").read_bytes())
        self.assertEqual(intent["recovery_id"], recovery_id)
        self.assertEqual(intent["capture_proof"], proof)
        self.assertEqual(original, {p.name: p.read_bytes() for p in self.archive().iterdir()})
        self.assertEqual((self.repo / "tracked").read_bytes(), b"original\n")

    def test_recovery_intent_is_private_bound_and_fsynced_before_checkout_or_git(self):
        proof = self.capture()
        recovery_id = "e" * 64
        quarantine = self.run / codec.STORE / "quarantines" / recovery_id
        mkdir = codec._mkdir
        fsync = codec.os.fsync
        synced_inodes = []

        def observed_sync(fd):
            synced_inodes.append(os.fstat(fd).st_ino)
            fsync(fd)

        def before_checkout(fd, name, **kwargs):
            if name == "checkout":
                intent_path = quarantine / "intent.json"
                observed = intent_path.stat()
                self.assertEqual(stat.S_IMODE(observed.st_mode), 0o600)
                self.assertEqual(observed.st_uid, os.getuid())
                self.assertEqual(observed.st_nlink, 1)
                self.assertIn(observed.st_ino, synced_inodes)
                self.assertIn(quarantine.stat().st_ino, synced_inodes)
                intent = json.loads(intent_path.read_bytes())
                self.assertEqual(intent, self.intents[("recovery", recovery_id)])
                self.assertEqual(intent["capture_proof"], proof)
                self.assertEqual(intent["recovery_id"], recovery_id)
                raise OSError("synthetic interruption before recovery effects")
            return mkdir(fd, name, **kwargs)

        with mock.patch.object(codec.os, "fsync", side_effect=observed_sync):
            with mock.patch.object(codec, "_mkdir", side_effect=before_checkout):
                with mock.patch.object(codec, "_git") as git:
                    with self.assertRaises(codec.ArchiveError):
                        self.recover(proof, recovery_id)
                    git.assert_not_called()
        self.assertFalse((quarantine / "checkout").exists())
        self.assertFalse((quarantine / "recovery.json").exists())
        self.assertEqual(stat.S_IMODE(quarantine.stat().st_mode), 0o700)

    def test_existing_recovery_id_conflicts_even_after_preintent_interruption(self):
        proof = self.capture()
        recovery_id = "f" * 64
        quarantine = self.run / codec.STORE / "quarantines" / recovery_id
        write = codec._write

        def before_intent(fd, name, data):
            if name == "intent.json":
                raise OSError("synthetic interruption before intent")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=before_intent):
            with mock.patch.object(codec, "_git") as git:
                with self.assertRaises(codec.ArchiveError):
                    self.recover(proof, recovery_id)
                git.assert_not_called()
        self.assertTrue(quarantine.is_dir())
        self.assertEqual({p.name for p in quarantine.iterdir()}, {"activity.lock"})
        with mock.patch.object(codec, "_git") as git:
            with self.assertRaisesRegex(codec.ArchiveError, "already exists"):
                self.recover(proof, recovery_id)
            git.assert_not_called()
        self.assertEqual({p.name for p in quarantine.iterdir()}, {"activity.lock"})

    def test_recovery_id_is_required_and_terminal_proof_binds_immutable_intent(self):
        proof = self.capture()
        with self.assertRaises(codec.ArchiveError):
            codec.recover(run_root=self.run, archive_id=self.identifier, expected_proof=proof)
        for recovery_id in ("../escape", "", "A" * 64, "a" * 63, None):
            with self.subTest(identifier=recovery_id), self.assertRaises(codec.ArchiveError):
                codec.prepare_attempt(run_root=self.run, kind="recovery", archive_id=self.identifier,
                                      recovery_id=recovery_id, expected_capture_proof=proof)
        recovery_id = "9" * 64
        result, recovered = self.recover(proof, recovery_id)
        quarantine = recovered.parent
        saved_intent = (quarantine / "intent.json").read_bytes()
        saved_result = (quarantine / "recovery.json").read_bytes()
        self.assertEqual(result["recovery_id"], recovery_id)
        self.assertNotIn("quarantine_id", result)
        self.assertEqual(result["intent_sha256"], hashlib.sha256(saved_intent).hexdigest())
        self.assertEqual(json.loads(saved_result), result)
        self.assertEqual(self.recover(proof, recovery_id)[0], result)
        self.assertEqual((quarantine / "intent.json").read_bytes(), saved_intent)
        self.assertEqual((quarantine / "recovery.json").read_bytes(), saved_result)

    def test_public_verification_is_read_only_and_independent_of_original_database(self):
        proof = self.capture()
        result, recovered = self.recover(proof, "7" * 64)
        shutil.rmtree(self.repo)

        def snapshot():
            observed = {}
            for path in [self.run, *self.run.rglob("*")]:
                st = path.lstat()
                content = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
                observed[str(path.relative_to(self.run))] = (
                    st.st_ino, st.st_mode, st.st_mtime_ns, st.st_ctime_ns, content)
            return observed

        before = snapshot()
        git = codec._git
        status_seen = False

        def extra_read_only_git(repo, *args, **kwargs):
            nonlocal status_seen
            if not status_seen:
                status_seen = True
                # This ordinary observation would refresh stat data in the raw
                # copied index without the codec's explicit optional-lock guard.
                git(repo, "status", "--porcelain")
            return git(repo, *args, **kwargs)

        self.assertEqual(codec.verify_capture(run_root=self.run, archive_id=self.identifier,
                                             expected_proof=proof), proof)
        with mock.patch.object(codec, "_git", side_effect=extra_read_only_git):
            self.assertEqual(codec.verify_recovery(
                run_root=self.run, archive_id=self.identifier, recovery_id=result["recovery_id"],
                expected_capture_proof=proof, expected_recovery_proof=result), result)
        self.assertTrue(status_seen)
        self.assertEqual(snapshot(), before)
        self.assertEqual((recovered / ".git/index").read_bytes(), (self.archive() / "index.bin").read_bytes())

    def test_public_verification_rejects_changed_intent_git_index_and_bytes(self):
        proof = self.capture()
        result, recovered = self.recover(proof, "8" * 64)
        for path in (recovered.parent / "intent.json", recovered.parent / "recovery.json",
                     recovered / ".git/index", recovered / ".git/config", recovered / "tracked"):
            saved = path.read_bytes()
            with self.subTest(path=path.name):
                path.write_bytes(saved + b"changed")
                with self.assertRaises(codec.ArchiveError):
                    codec.verify_recovery(
                        run_root=self.run, archive_id=self.identifier, recovery_id=result["recovery_id"],
                        expected_capture_proof=proof, expected_recovery_proof=result)
                path.write_bytes(saved)
        # Content restoration is sufficient for diagnostic verification; inode
        # fingerprints are only compared within each read-only observation.
        self.assertEqual(codec.verify_recovery(
            run_root=self.run, archive_id=self.identifier, recovery_id=result["recovery_id"],
            expected_capture_proof=proof, expected_recovery_proof=result), result)

    def test_completed_capture_readers_reject_missing_or_corrupt_started_record(self):
        proof = self.capture()
        result, _ = self.recover(proof, "2" * 64)
        started = self.archive() / "started.json"
        original = started.read_bytes()
        for changed in (None, b"corrupted", codec._json({
                "schema": codec.STARTED_SCHEMA, "intent_sha256": "0" * 64, "kind": "capture"})):
            with self.subTest(missing=changed is None):
                if changed is None:
                    started.unlink()
                else:
                    started.write_bytes(changed)
                try:
                    with self.assertRaises(codec.ArchiveError):
                        codec.verify_capture(run_root=self.run, archive_id=self.identifier, expected_proof=proof)
                    with self.assertRaises(codec.ArchiveError):
                        codec.verify_recovery(run_root=self.run, archive_id=self.identifier,
                                              recovery_id=result["recovery_id"], expected_capture_proof=proof,
                                              expected_recovery_proof=result)
                    if changed is None:
                        self.assertFalse(started.exists(), "read-only verification recreated start record")
                    else:
                        self.assertEqual(started.read_bytes(), changed)
                finally:
                    started.write_bytes(original)
                    started.chmod(0o600)
        self.assertEqual(codec.verify_capture(run_root=self.run, archive_id=self.identifier,
                                             expected_proof=proof), proof)

    def test_completed_recovery_readers_reject_missing_or_corrupt_started_record(self):
        proof = self.capture()
        result, recovered = self.recover(proof, "3" * 64)
        started = recovered.parent / "started.json"
        original = started.read_bytes()
        for changed in (None, b"corrupted", codec._json({
                "schema": codec.STARTED_SCHEMA, "intent_sha256": "0" * 64, "kind": "recovery"})):
            with self.subTest(missing=changed is None):
                if changed is None:
                    started.unlink()
                else:
                    started.write_bytes(changed)
                try:
                    with self.assertRaises(codec.ArchiveError):
                        codec.verify_recovery(run_root=self.run, archive_id=self.identifier,
                                              recovery_id=result["recovery_id"], expected_capture_proof=proof,
                                              expected_recovery_proof=result)
                    if changed is None:
                        self.assertFalse(started.exists(), "read-only verification recreated start record")
                    else:
                        self.assertEqual(started.read_bytes(), changed)
                finally:
                    started.write_bytes(original)
                    started.chmod(0o600)
        self.assertEqual(codec.verify_recovery(run_root=self.run, archive_id=self.identifier,
                                              recovery_id=result["recovery_id"], expected_capture_proof=proof,
                                              expected_recovery_proof=result), result)

    def test_preparation_and_observation_are_metadata_only_with_opaque_accounting(self):
        source = {"worktree": str(self.repo), "expected_head": self.head}
        with mock.patch.object(codec, "_git") as git:
            intent = codec.prepare_attempt(run_root=self.run, kind="capture", archive_id=self.identifier, source=source)
            observation = codec.observe_attempt(run_root=self.run, expected_intent=intent)
            git.assert_not_called()
        self.assertEqual(observation["state"], "prepared")
        self.assertIsNone(observation["proof"])
        self.assertTrue(observation["quiescence"]["exclusive_observed"])
        self.assertEqual(observation["quiescence"]["lock_identity"], intent["lock_identity"])
        self.assertEqual(observation["retained_counts"]["entries"], 3)
        self.assertRegex(observation["retained_sha256"], "^[0-9a-f]{64}$")
        self.assertNotIn(str(self.repo), json.dumps(observation))
        self.assertEqual({p.name for p in self.archive().iterdir()}, {"activity.lock", "intent.json"})
        with self.assertRaisesRegex(codec.ArchiveError, "already exists"):
            codec.prepare_attempt(run_root=self.run, kind="capture", archive_id=self.identifier, source=source)

    def test_exact_activity_lock_missing_replacement_and_busy_deny(self):
        proof = self.capture()
        intent = self.intents[("capture", self.identifier)]
        lock = self.archive() / "activity.lock"
        saved = self.root / "original-activity-lock"
        lock.rename(saved)
        with self.assertRaises(codec.ArchiveError) as missing:
            codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertNotIsInstance(missing.exception, codec.ArchiveBusy)
        lock.write_bytes(b"")
        lock.chmod(0o600)
        with self.assertRaisesRegex(codec.ArchiveError, "replaced") as replaced:
            codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertNotIsInstance(replaced.exception, codec.ArchiveBusy)
        lock.unlink()
        saved.rename(lock)
        with codec._attempt(self.run, intent):
            with self.assertRaisesRegex(codec.ArchiveBusy, "active owner"):
                codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertEqual(codec.verify_capture(run_root=self.run, archive_id=self.identifier,
                                             expected_proof=proof), proof)

    def test_capture_publication_cut_resumes_without_replaying_data(self):
        write = codec._write

        def interrupted(fd, name, data):
            if name == "capture.json":
                raise OSError("synthetic missing publication")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=interrupted):
            with self.assertRaises(codec.ArchiveError):
                self.capture()
        intent = self.intents[("capture", self.identifier)]
        before = {p.name: p.read_bytes() for p in self.archive().iterdir()}
        observed = codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertEqual(observed["state"], "complete")
        self.assertFalse((self.archive() / "capture.json").exists())
        with mock.patch.object(codec, "_capture_new", side_effect=AssertionError("data replay")):
            proof = self.capture()
        self.assertEqual(proof, observed["proof"])
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.archive().iterdir() if p.name != "capture.json"})
        (self.archive() / "capture.json").unlink()
        with self.assertRaises(codec.ArchiveError):
            codec.verify_capture(run_root=self.run, archive_id=self.identifier, expected_proof=proof)

    def test_recovery_publication_cut_resumes_without_original_or_data_replay(self):
        proof = self.capture()
        write = codec._write
        recovery_id = "6" * 64

        def interrupted(fd, name, data):
            if name == "recovery.json":
                raise OSError("synthetic missing publication")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=interrupted):
            with self.assertRaises(codec.ArchiveError):
                self.recover(proof, recovery_id)
        shutil.rmtree(self.repo)
        intent = self.intents[("recovery", recovery_id)]
        observed = codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertEqual(observed["state"], "complete")
        with mock.patch.object(codec, "_recover_new", side_effect=AssertionError("data replay")):
            result, recovered = self.recover(proof, recovery_id)
        self.assertEqual(result, observed["proof"])
        self.assertEqual(codec.verify_recovery(run_root=self.run, archive_id=self.identifier,
                                              recovery_id=recovery_id, expected_capture_proof=proof,
                                              expected_recovery_proof=result), result)
        (recovered.parent / "materialized.json").unlink()
        with self.assertRaises(codec.ArchiveError):
            codec.verify_recovery(run_root=self.run, archive_id=self.identifier, recovery_id=recovery_id,
                                  expected_capture_proof=proof, expected_recovery_proof=result)

    def test_partial_attempt_stays_immutable_and_fresh_attempt_has_distinct_identity(self):
        write = codec._write

        def interrupted(fd, name, data):
            if name == "manifest.json":
                raise OSError("synthetic incomplete data")
            return write(fd, name, data)

        with mock.patch.object(codec, "_write", side_effect=interrupted):
            with self.assertRaises(codec.ArchiveError):
                self.capture()
        intent = self.intents[("capture", self.identifier)]
        observed = codec.observe_attempt(run_root=self.run, expected_intent=intent)
        self.assertEqual(observed["state"], "partial")
        self.assertGreater(observed["retained_counts"]["stored_bytes"], 0)
        with mock.patch.object(codec, "_capture_new", side_effect=AssertionError("partial data replay")):
            with self.assertRaises(codec.PartialAttempt):
                self.capture()
        self.assertEqual(codec.observe_attempt(run_root=self.run, expected_intent=intent), observed)
        self.next_capture()
        new_proof = self.capture()
        self.assertNotEqual(new_proof["intent_sha256"], observed["intent_sha256"])

    def test_actual_orphan_git_writer_retains_inherited_lock_until_it_exits(self):
        self.orphan_writer_case(cleanup_unproven=False)

    def test_unproven_cleanup_cannot_unlock_an_inherited_actual_git_writer(self):
        self.orphan_writer_case(cleanup_unproven=True)

    def orphan_writer_case(self, *, cleanup_unproven):
        proof = self.capture()
        recovery_id = "5" * 64
        intent = codec.prepare_attempt(run_root=self.run, kind="recovery", archive_id=self.identifier,
                                       recovery_id=recovery_id, expected_capture_proof=proof)
        intent_path = self.root / "orphan-intent.json"
        intent_path.write_bytes(codec._json(intent))
        intent_path.chmod(0o600)
        pack = (self.archive() / "history.pack").read_bytes()
        input_read, input_write = os.pipe()
        ready_read, ready_write = os.pipe()
        helper = r'''
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import workflow_protected_archive as c
run, intent = Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_bytes())
pipe, ready = int(sys.argv[4]), int(sys.argv[5])
unproven = sys.argv[6] == 'unproven'
writer_started = False
real = c.subprocess.Popen
real_close = c.OwnedProcessGroup.close
real_absent = c.OwnedProcessGroup.verify_absent
def close(self, **kwargs):
    if writer_started and unproven:
        raise RuntimeError('synthetic unproven cleanup')
    return real_close(self, **kwargs)
def absent(self, **kwargs):
    if writer_started and unproven:
        raise RuntimeError('synthetic unproven cleanup')
    return real_absent(self, **kwargs)
c.OwnedProcessGroup.close = close
c.OwnedProcessGroup.verify_absent = absent
def launch(argv, *args, **kwargs):
    global writer_started
    child = real(argv, *args, **kwargs)
    if argv[0] == 'git' and 'index-pack' in argv:
        writer_started = True
        os.write(ready, str(child.pid).encode() + b'\n')
        if unproven:
            raise OSError('synthetic lost child handle')
    return child
c.subprocess.Popen = launch
with c._attempt(run, intent) as (fd, target):
    c._start(fd, intent)
    child = c._mkdir(fd, 'checkout'); os.close(child)
    checkout = target / 'checkout'
    c._git(checkout, 'init', '--quiet', '--template=', '.')
    with os.fdopen(pipe, 'rb') as incoming:
        c._git(checkout, 'index-pack', '--stdin', input_file=incoming)
'''
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", helper, str(Path(codec.__file__).parent), str(self.run), str(intent_path),
             str(input_read), str(ready_write), "unproven" if cleanup_unproven else "killed"],
            pass_fds=(input_read, ready_write),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(input_read)
        os.close(ready_write)
        writer_pid = None
        try:
            os.write(input_write, pack[:max(12, len(pack) // 2)])
            with selectors.DefaultSelector() as selector:
                selector.register(ready_read, selectors.EVENT_READ)
                self.assertTrue(selector.select(15), "real Git writer did not start")
                writer_pid = int(os.read(ready_read, 64).strip())
            target = self.run / codec.STORE / "quarantines" / recovery_id
            deadline = time.monotonic() + 5
            while not list((target / "checkout/.git/objects/pack").iterdir()) and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(list((target / "checkout/.git/objects/pack").iterdir()), "Git has not started writing")
            if not cleanup_unproven:
                process.send_signal(signal.SIGKILL)
            process.wait(timeout=5)
            self.assertIsNotNone(writer_pid)
            with self.assertRaisesRegex(codec.ArchiveBusy, "active owner"):
                codec.observe_attempt(run_root=self.run, expected_intent=intent)
            with self.assertRaisesRegex(codec.ArchiveBusy, "active owner"):
                codec.recover(run_root=self.run, archive_id=self.identifier, recovery_id=recovery_id,
                              expected_proof=proof, expected_intent=intent)
            os.write(input_write, pack[max(12, len(pack) // 2):])
            os.close(input_write)
            input_write = None
            deadline = time.monotonic() + 10
            while True:
                try:
                    observed = codec.observe_attempt(run_root=self.run, expected_intent=intent)
                    break
                except codec.ArchiveError as error:
                    if "active owner" not in str(error) or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
            self.assertEqual(observed["state"], "partial")
            self.assertTrue(observed["quiescence"]["exclusive_observed"])
        finally:
            if input_write is not None:
                os.close(input_write)
            os.close(ready_read)
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            if writer_pid is not None:
                # Closing the owned input causes EOF; observe terminal disappearance.
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    try:
                        os.kill(writer_pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("owned orphan Git process did not terminate")

    def test_recovery_never_executes_source_hooks_or_filters(self):
        marker = self.root / "executed"
        executable = self.root / "hook"
        executable.write_text("#!/bin/sh\nprintf executed > '" + str(marker) + "'\nexit 1\n")
        executable.chmod(0o700)
        self.git("config", "core.fsmonitor", str(executable))
        self.git("config", "diff.external", str(executable))
        self.git("config", "filter.fixture.smudge", str(executable))
        (self.repo / ".gitattributes").write_text("tracked filter=fixture\n")
        (self.repo / ".git/hooks/post-checkout").write_bytes(executable.read_bytes())
        (self.repo / ".git/hooks/post-checkout").chmod(0o700)
        proof = self.capture()
        shutil.rmtree(self.repo)
        self.recover(proof)
        self.assertFalse(marker.exists())

    def test_malicious_manifest_traversal_fails_even_with_matching_integrity_hashes(self):
        proof = self.capture()
        manifest_path = self.archive() / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["entries"][1]["path"] = "Li4vZXNjYXBl"  # ../escape
        encoded = codec._json(manifest)
        manifest_path.write_bytes(encoded)
        proof["manifest_sha256"] = hashlib.sha256(encoded).hexdigest()
        proof["logical_sha256"] = codec._digest(manifest["entries"])
        (self.archive() / "capture.json").write_bytes(codec._json(proof))
        with self.assertRaises(codec.ArchiveError):
            self.recover(proof)
        self.assertFalse((self.run / codec.STORE / "quarantines/escape").exists())


if __name__ == "__main__":
    unittest.main()
