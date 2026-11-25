"""Real Git regressions for complete, bounded content screening."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_security import SensitiveTextStream, contains_sensitive


class StreamingScreeningTests(unittest.TestCase):
    def test_chunk_boundaries_preserve_existing_screening_and_unicode(self):
        synthetic = "z" * 24
        for text in (
            "public café\r\nentry\u2028last line",
            "public café\ntoken = " + synthetic,
            "public\u2028token = " + synthetic + "\nend",
            "token = " + synthetic + "\r\nend",
        ):
            raw = text.encode()
            for width in (1, 7, 65536):
                screen = SensitiveTextStream()
                for offset in range(0, len(raw), width):
                    screen.feed(raw[offset:offset + width])
                self.assertEqual(screen.finish(), contains_sensitive(text))

    def test_oversized_or_malformed_line_never_passes(self):
        for raw in (b"x" * (SensitiveTextStream.LINE_LIMIT + 1), b"public\n\xff"):
            screen = SensitiveTextStream()
            for offset in range(0, len(raw), 65536):
                screen.feed(raw[offset:offset + 65536])
            self.assertLessEqual(len(screen.pending), screen.LINE_LIMIT)
            with self.assertRaises(ValueError):
                screen.finish()

    def test_streaming_rejects_nonzero_incomplete_or_unquiescent_git(self):
        from workflow_process import ProcessCleanupError

        valid = {"exit_code": 0, "stop_reason": "exited", "local_group_quiescent": True,
                 "stdout": {"complete": True, "data": None},
                 "stderr": {"complete": True, "data": b""}}
        cases = [
            ({**valid, "exit_code": 1}, engine.ExecutionError),
            ({**valid, "stop_reason": "cancelled"}, engine.ExecutionError),
            ({**valid, "stdout": {"complete": False, "data": None}}, engine.ExecutionError),
            ({**valid, "stderr": {"complete": True, "data": None}}, engine.ExecutionError),
            ({**valid, "local_group_quiescent": False}, ProcessCleanupError),
        ]
        for result, error in cases:
            with mock.patch("workflow_process.run_owned", return_value=result):
                with self.assertRaises(error):
                    engine._git_contains_sensitive(Path.cwd(), ["diff"])


class GitScreeningTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("commit", "--allow-empty", "-qm", "fixture base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True,
                              capture_output=True, text=True).stdout

    def stage_large(self, suffix=""):
        (self.repo / "catalog.txt").write_text("public contract entry\n" * 250000 + suffix)
        self.git("add", "-A")

    def test_large_staged_and_committed_diff_is_fully_screened(self):
        self.stage_large()
        engine._verify_staged_integration(self.repo, ".")
        self.git("commit", "-qm", "fixture catalog")
        engine._verify_integration_commit(self.repo, self.base, self.git("rev-parse", "HEAD").strip(), ".")

    def test_secret_after_old_capture_limit_is_rejected_without_disclosure(self):
        synthetic = "z" * 24
        self.stage_large("token = " + synthetic + "\n")
        with self.assertRaises(engine.ExecutionError) as raised:
            engine._verify_staged_integration(self.repo, ".")
        self.assertEqual(raised.exception.code, "SECURITY_BLOCKER")
        self.assertNotIn(synthetic, str(raised.exception))
        self.git("commit", "-qm", "synthetic screening fixture")
        with self.assertRaises(engine.ExecutionError) as raised:
            engine._verify_integration_commit(self.repo, self.base, self.git("rev-parse", "HEAD").strip(), ".")
        self.assertEqual(raised.exception.code, "SECURITY_BLOCKER")


if __name__ == "__main__":
    unittest.main()
