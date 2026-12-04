"""Current SQLite reports retain partial outcomes without inventing completion."""
from pathlib import Path
import tempfile
import unittest
from test_implement_observation import RunnerFixture
from implement_statistics import archive, reports, require_complete, StatisticsError
import implement_observation as observation


class ReportingEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="implement-reporting-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.fixture = RunnerFixture(self.root)

    def test_partial_report_is_sanitized_and_immutable_in_archive(self):
        fixture = self.fixture
        self.assertEqual(reports(fixture.run)["current.json"]["state"], "active")
        destination = self.root / "retained"
        value = archive(fixture.home, destination)
        first = destination / value["reports"][0]
        initial = first.read_bytes()
        self.assertNotIn(str(self.root).encode(), initial)
        self.assertNotIn(b"Synthetic fixture", initial)
        with self.assertRaises(StatisticsError):
            require_complete(fixture.run)
        fixture.finish()
        archive(fixture.home, destination)
        self.assertEqual(first.read_bytes(), initial)
        self.assertEqual(require_complete(fixture.run)["status"], "PASS")

    def test_retention_rejects_symlink_and_changed_state(self):
        destination = self.root / "retained"
        outside = self.root / "outside"
        outside.mkdir()
        destination.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            archive(self.fixture.home, destination)
        self.assertEqual(list(outside.iterdir()), [])
        observation.write(self.fixture.run / "run.json", {"schema": "other"})
        with self.assertRaises(StatisticsError):
            archive(self.fixture.home, self.root / "safe")


if __name__ == "__main__":
    unittest.main()
