"""Real Git regressions for complete, bounded content screening."""

from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import workflow_execution as engine
from workflow_security import GitSensitiveTextStream, SensitiveTextStream, contains_sensitive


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

    def test_postimage_reference_requires_exact_line_and_object(self):
        source = b"result = consume(\n    token=synthetic_fixture_reference,\n)\n"
        oid = "a" * 40
        patch = ("diff --git a/test.py b/test.py\nindex " + "0" * 40 + ".." + oid
                 + " 100644\n--- /dev/null\n+++ b/test.py\n@@ -0,0 +1,3 @@\n"
                 + "".join("+" + line + "\n" for line in source.decode().splitlines())).encode()
        for width in (1, 7, 65536):
            seen = []
            def load(value):
                seen.append(value)
                return source
            screen = GitSensitiveTextStream(load)
            for offset in range(0, len(patch), width):
                screen.feed(patch[offset:offset + width])
            self.assertFalse(screen.finish())
            self.assertEqual(seen, [oid])
        screen = GitSensitiveTextStream(lambda _: source.replace(b"synthetic_fixture_reference", b"different_reference"))
        screen.feed(patch)
        self.assertTrue(screen.finish())
        screen = GitSensitiveTextStream(lambda _: None)
        screen.feed(patch)
        self.assertTrue(screen.finish())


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

    def test_multiline_keyword_references_pass_staged_and_commit_screening(self):
        source = ("def check(current_location, synthetic_fixture_reference):\n"
                  "    return consume(\n"
                  "        secret=current_location, token=synthetic_fixture_reference,\n"
                  "    )\n")
        (self.repo / "test_credentials.py").write_text(source)
        self.git("add", "-A")
        engine._verify_staged_integration(self.repo, ".")
        self.git("commit", "-qm", "dynamic call references")
        engine._verify_integration_commit(self.repo, self.base, self.git("rev-parse", "HEAD").strip(), ".")
        self.assertFalse(engine._git_contains_sensitive(self.repo,
                         ["show", "--format=", "--no-ext-diff", "--unified=0", "HEAD"]))

    def test_literals_bare_assignments_and_unchanged_string_context_stay_rejected(self):
        # Complete postimage syntax prevents a hunk inside an unchanged string
        # from being mistaken for an executable call with a Name argument.
        (self.repo / "test_credentials.py").write_text('text = """\npublic\n"""\n')
        self.git("add", "-A")
        self.git("commit", "-qm", "unchanged string delimiters")
        name = "synthetic_fixture_reference"
        sources = [
            'text = """\nconsume(token=' + name + ')\n"""\n',
            'token = ' + name + '\n',
            'consume(token="' + "z" * 24 + '")\n',
            'consume(token=' + name + ', password="' + "z" * 24 + '")\n',
            'text = """\n++ b/test_credentials.py\nconsume(token=' + name + ')\n"""\n',
            'consume(token=' + name + ',\n',
        ]
        for index, source in enumerate(sources):
            with self.subTest(case=index):
                (self.repo / "test_credentials.py").write_text(source)
                self.git("add", "-A")
                with self.assertRaises(engine.ExecutionError) as raised:
                    engine._verify_staged_integration(self.repo, ".")
                self.assertEqual(raised.exception.code, "SECURITY_BLOCKER")


if __name__ == "__main__":
    unittest.main()
