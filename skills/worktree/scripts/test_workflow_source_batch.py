"""Real Git object parity and bounded-process source snapshot regressions."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import workflow_task_acceptance as acceptance
from workflow_state import WorkflowError


class SourceBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="source-batch-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        for i in range(140):
            (self.root / f"file-{i:03}.bin").write_bytes(bytes(range(128)) + str(i).encode())
        (self.root / "empty").write_bytes(b"")
        (self.root / "space and\nnewline").write_bytes(b"binary\x00\xff\n")
        (self.root / "executable").write_bytes(b"#!/bin/sh\nexit 0\n")
        (self.root / "executable").chmod(0o755)
        (self.root / "link").symlink_to("file-000.bin")
        self.git("add", "-A")
        self.git("commit", "-qm", "fixture")
        self.head = self.git("rev-parse", "HEAD").decode().strip()
        self.tree = self.git("rev-parse", "HEAD^{tree}").decode().strip()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              capture_output=True).stdout

    def expected(self):
        result = []
        for row in self.git("ls-tree", "-rz", "--full-tree", self.tree).split(b"\0"):
            if not row:
                continue
            metadata, name = row.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            self.assertEqual(kind, "blob")
            result.append((os.fsdecode(name), mode, self.git("cat-file", "blob", oid)))
        return result

    def test_complete_bytes_modes_and_bounded_process_count(self):
        expected = self.expected()
        with mock.patch.object(acceptance.subprocess, "run", wraps=subprocess.run) as calls:
            actual = list(acceptance.source_entries(self.root, self.tree))
        self.assertEqual(actual, expected)
        blob_calls = [c for c in calls.call_args_list if "cat-file" in c.args[0]]
        self.assertLessEqual(len(blob_calls), 2)
        self.assertTrue(all("--batch" in c.args[0] for c in blob_calls))

    def test_batch_count_and_byte_bounds_keep_large_objects(self):
        (self.root / "large.bin").write_bytes(b"x" * 201)
        self.git("add", "large.bin")
        self.tree = self.git("write-tree").decode().strip()
        sizes = {}
        for row in self.git("ls-tree", "-rlz", self.tree).split(b"\0"):
            if row:
                _, _, oid, size = row.split(b"\t", 1)[0].split()
                sizes[oid] = int(size)
        with mock.patch.object(acceptance, "SOURCE_BATCH_OBJECTS", 2), mock.patch.object(
                acceptance, "SOURCE_BATCH_BYTES", 200), mock.patch.object(
                acceptance.subprocess, "run", wraps=subprocess.run) as calls:
            actual = list(acceptance.source_entries(self.root, self.tree))
        self.assertEqual(actual, self.expected())
        for call in calls.call_args_list:
            if "cat-file" in call.args[0]:
                objects = call.kwargs["input"].splitlines()
                self.assertLessEqual(len(objects), 2)
                payload = sum(sizes[oid] for oid in objects)
                self.assertTrue(payload <= 200 or (len(objects) == 1 and sizes[objects[0]] > 200))

    def test_malformed_truncated_extra_or_reordered_output_denies(self):
        original = subprocess.run
        for defect in ("truncated", "extra", "identity", "type", "size"):
            with self.subTest(defect=defect):
                def corrupt(argv, **kwargs):
                    result = original(argv, **kwargs)
                    if "--batch" in argv:
                        output = result.stdout
                        if defect == "truncated":
                            output = output[:-1]
                        elif defect == "extra":
                            output += b"unexpected"
                        elif defect == "identity":
                            output = b"0" * 40 + output[40:]
                        elif defect == "type":
                            output = output.replace(b" blob ", b" tree ", 1)
                        else:
                            header, body = output.split(b"\n", 1)
                            output = header.rsplit(b" ", 1)[0] + b" 999999999\n" + body
                        result.stdout = output
                    return result
                with mock.patch.object(acceptance.subprocess, "run", side_effect=corrupt):
                    with self.assertRaises(WorkflowError):
                        list(acceptance.source_entries(self.root, self.tree))

    def test_failed_or_timed_out_batch_denies(self):
        original = subprocess.run
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                def fail(argv, **kwargs):
                    if "--batch" in argv:
                        if timeout:
                            raise subprocess.TimeoutExpired(argv, 30)
                        return subprocess.CompletedProcess(argv, 1, b"", b"unavailable")
                    return original(argv, **kwargs)
                with mock.patch.object(acceptance.subprocess, "run", side_effect=fail):
                    with self.assertRaises(WorkflowError):
                        list(acceptance.source_entries(self.root, self.tree))

    def test_timed_out_child_is_reaped_before_denial(self):
        original = subprocess.run
        marker = self.root / "reader-pid"

        def stalled_reader(argv, **kwargs):
            if "--batch" in argv:
                return original([sys.executable, "-c",
                                 "import os,pathlib,time; pathlib.Path(os.sys.argv[1]).write_text(str(os.getpid())); time.sleep(60)",
                                 str(marker)], capture_output=True, timeout=1)
            return original(argv, **kwargs)

        with mock.patch.object(acceptance.subprocess, "run", side_effect=stalled_reader):
            with self.assertRaises(WorkflowError):
                list(acceptance.source_entries(self.root, self.tree))
        pid = int(marker.read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_snapshot_preserves_user_index_and_complete_source(self):
        (self.root / "file-000.bin").write_bytes(b"staged")
        self.git("add", "file-000.bin")
        (self.root / "file-000.bin").write_bytes(b"actual worktree")
        (self.root / "untracked").write_bytes(b"included")
        index = (self.root / ".git/index").read_bytes()
        tree = acceptance.snapshot_tree(self.root, self.head)
        self.assertEqual((self.root / ".git/index").read_bytes(), index)
        self.assertEqual(self.git("show", tree + ":file-000.bin"), b"actual worktree")
        self.assertEqual(self.git("show", tree + ":untracked"), b"included")
        self.assertEqual(len(list(acceptance.source_entries(self.root, tree))), 145)

    def test_snapshot_still_rejects_git_filter_transformation(self):
        (self.root / ".gitattributes").write_text("filtered.txt text eol=lf\n")
        (self.root / "filtered.txt").write_bytes(b"line\r\n")
        with self.assertRaisesRegex(WorkflowError, "Git filters transformed"):
            acceptance.snapshot_tree(self.root, self.head)


if __name__ == "__main__":
    unittest.main()
