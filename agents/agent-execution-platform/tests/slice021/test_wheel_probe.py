"""Fixture-owner controls; no artifact qualification is inferred from these tests."""

import tempfile
import unittest
from pathlib import Path

__test__ = False


class ArchiveOwnerTests(unittest.TestCase):
    def setUp(self):
        import wheel_probe

        self.probe = wheel_probe
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.current = self.root / "scripts/smoke-wheel.py"
        self.current.parent.mkdir()
        self.current.write_bytes((wheel_probe.PROJECT / "scripts/smoke-wheel.py").read_bytes())
        previous = self.root / "tests/slice021/previous-smoke.txt"
        previous.parent.mkdir(parents=True)
        previous.write_bytes(Path(__file__).with_name("previous-smoke.txt").read_bytes())

    def test_appended_consumer_checks_preserve_archive_owner(self):
        owner = self.probe.unchanged_archive_owner(self.root)
        self.assertIn("from ai_support.agents.service import", owner["VERIFY"])

    def test_original_consumer_assertion_cannot_be_weakened(self):
        source = self.current.read_text()
        changed = source.replace("assert locations,", "assert True,")
        self.assertNotEqual(source, changed)
        self.current.write_text(changed)
        with self.assertRaisesRegex(AssertionError, "Original installed-consumer checks changed"):
            self.probe.unchanged_archive_owner(self.root)

    def test_archive_owner_cannot_be_changed(self):
        source = self.current.read_text()
        changed = source.replace('raise RuntimeError("Expected one source archive root")', "pass")
        self.assertNotEqual(source, changed)
        self.current.write_text(changed)
        with self.assertRaises(AssertionError):
            self.probe.unchanged_archive_owner(self.root)
