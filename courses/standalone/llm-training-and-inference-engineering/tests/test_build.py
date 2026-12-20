"""Exercise the documented build and read-only check on an isolated textbook."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class StandaloneBuildTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "course"
        package = Path(__file__).resolve().parents[1]
        self.root.mkdir()
        for name in ("tools", "reference"):
            shutil.copytree(package / name, self.root / name)
        for name in ("index.html", "COURSE.md", "SYLLABUS.md", "RESOURCES.md", "GLOSSARY.md", "NEXT-STEPS.md"):
            shutil.copyfile(package / name, self.root / name)
        self.page = self.root / "index.html"
        self.previous = self.page.read_bytes()

    def run_builder(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "tools/build_course_html.py"), *args],
            capture_output=True, text=True, cwd=self.root,
        )

    def test_syllabus_drift_is_reported_by_read_only_check(self):
        syllabus = self.root / "SYLLABUS.md"
        original = syllabus.read_text()
        for replacement in (
            "### 2. Old title: ",
            "## Unlisted subject\n\n### 2. ",
            "### Unlisted lesson\n\n### 2. ",
        ):
            with self.subTest(replacement=replacement):
                syllabus.write_text(original.replace("### 2. ", replacement, 1))
                result = self.run_builder("--check")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("SYLLABUS.md", result.stderr)
                self.assertEqual(self.page.read_bytes(), self.previous)

    def test_unresolved_reading_dependencies_leave_page_intact(self):
        lesson = self.root / "COURSE.md"
        original = lesson.read_text()
        for addition, message in (
            ("![Example](sign.png)", "inline diagrams"),
            ("[Timetable](timetable.html)", "HTTPS reference"),
            ("[Skip ahead](#absent-section)", "Missing textbook destination"),
        ):
            with self.subTest(addition=addition):
                lesson.write_text(original.replace("### Practice", addition + "\n\n### Practice", 1))
                result = self.run_builder()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.page.read_bytes(), self.previous)

    def test_normal_edit_requires_rebuild(self):
        lesson = self.root / "COURSE.md"
        lesson.write_text(lesson.read_text().replace("### Practice", "A timetable example.\n\n### Practice", 1))
        self.assertIn("Stale or missing", self.run_builder("--check").stderr)
        self.assertEqual(self.page.read_bytes(), self.previous)
        built = self.run_builder()
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertIn(b"A timetable example.", self.page.read_bytes())
        checked = self.run_builder("--check")
        self.assertEqual(checked.returncode, 0, checked.stderr)
