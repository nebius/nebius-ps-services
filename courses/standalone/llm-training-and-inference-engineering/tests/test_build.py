"""Exercise the documented build and read-only check on an isolated textbook."""

import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from markdown_it import MarkdownIt


class StandaloneBuildTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "course"
        package = Path(__file__).resolve().parents[1]
        self.root.mkdir()
        for name in ("tools", "reference"):
            shutil.copytree(package / name, self.root / name)
        for name in (
            "index.html", "COURSE.md", "MISSION.md", "SYLLABUS.md",
            "RESOURCES.md", "GLOSSARY.md", "NEXT-STEPS.md",
        ):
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

    def test_objectives_must_match_before_replacing_the_textbook(self):
        course = self.root / "COURSE.md"
        syllabus = self.root / "SYLLABUS.md"
        draft = course.read_text()
        outline = syllabus.read_text()
        original = draft.split("### Objective\n\n", 1)[1].split("\n\n### ", 1)[0]
        for replacement in ("An outdated objective.", "", original + "\n\nAn outdated second objective."):
            with self.subTest(replacement=replacement):
                syllabus.write_text(outline.replace(original, replacement, 1))
                for args in (("--check",), ()):
                    result = self.run_builder(*args)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("SYLLABUS.md", result.stderr)
                    self.assertRegex(result.stderr, r"\b1\b")
                    self.assertEqual(self.page.read_bytes(), self.previous)

        revised = "Trace a **token** from the *prompt* to the model."
        course.write_text(draft.replace(original, revised, 1))
        syllabus.write_text(outline.replace(original, revised.replace("from the", "from\nthe"), 1))
        result = self.run_builder()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Trace a <strong>token</strong> from the <em>prompt</em>", self.page.read_text())
        self.assertEqual(self.run_builder("--check").returncode, 0)

    def test_matching_objectives_need_visible_bold_text(self):
        course = self.root / "COURSE.md"
        syllabus = self.root / "SYLLABUS.md"
        draft = course.read_text()
        outline = syllabus.read_text()
        original = draft.split("### Objective\n\n", 1)[1].split("\n\n### ", 1)[0]
        for revised in ("Trace a token.", "Trace a *token*.", "Trace a `**token**`.", "Trace **&#32;**."):
            with self.subTest(revised=revised):
                course.write_text(draft.replace(original, revised, 1))
                syllabus.write_text(outline.replace(original, revised, 1))
                for args in ((), ("--check",)):
                    result = self.run_builder(*args)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("Lesson 1 Objective needs a bold term", result.stderr)
                    self.assertEqual(self.page.read_bytes(), self.previous)

    def test_objective_is_one_paragraph(self):
        course = self.root / "COURSE.md"
        original = course.read_text()
        for extra in ("Another objective paragraph.", "- A list item."):
            with self.subTest(extra=extra):
                course.write_text(original.replace("### Types of models", extra + "\n\n### Types of models", 1))
                result = self.run_builder()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("one paragraph", result.stderr)
                self.assertEqual(self.page.read_bytes(), self.previous)

    def test_each_topic_requires_its_own_teaching_quiz_answer_and_tips(self):
        course = self.root / "COURSE.md"
        original = course.read_text()
        for old, new in (
            ("### Types of models", "### How it works"),
            ("### Fixed weights during inference", "### Types of models"),
            ("#### Quiz", "#### Tips"),
            ("#### Quiz", "### Quiz"),
            ("#### Tips", ""),
            ("**Answer.** ", ""),
            ("**Answer.** ", "**Answer.** Extra.\n\n**Answer.** "),
            ("### Types of models", "### Types of models\n\n#### Quiz"),
        ):
            with self.subTest(old=old, new=new):
                self.assertIn(old, original)
                course.write_text(original.replace(old, new, 1))
                for args in ((), ("--check",)):
                    result = self.run_builder(*args)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(self.page.read_bytes(), self.previous)

    def test_invisible_topic_text_is_rejected_before_replacement(self):
        course = self.root / "COURSE.md"
        original = course.read_text()
        for start, end in (
            ("### Types of models\n\n", "\n\n#### Quiz"),
            ("#### Quiz\n\n", "\n\n**Answer.** "),
            ("**Answer.** ", "\n\n#### Tips"),
            ("#### Tips\n\n", "\n\n### Fixed weights during inference"),
        ):
            with self.subTest(start=start):
                before = original.index(start) + len(start)
                after = original.index(end, before)
                course.write_text(original[:before] + "&#32;" + original[after:])
                result = self.run_builder()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("visible", result.stderr)
                self.assertEqual(self.page.read_bytes(), self.previous)

    def test_each_rendered_quiz_answer_and_tip_matches_source(self):
        source = (self.root / "COURSE.md").read_text()
        page = self.page.read_text()
        markdown = MarkdownIt("commonmark", {"html": False})
        # Render the source independently so literal headings and answer markers
        # inside fenced examples cannot split a lesson or its feedback.
        lesson_texts = re.split(r"^<h2>\d+\. .*</h2>\n", markdown.render(source), flags=re.MULTILINE)[1:]
        self.assertEqual(len(lesson_texts), 30)
        rendered = page.split('<section class="lesson" ')[1:]
        for number, (lesson, actual) in enumerate(zip(lesson_texts, rendered, strict=True), 1):
            topics = re.split(r"^<h3>(.+)</h3>\n", lesson, flags=re.MULTILINE)[3:]
            self.assertTrue(topics)
            sections = actual.split('<section class="topic" ')[1:]
            for title, body, section in zip(topics[::2], topics[1::2], sections, strict=True):
                with self.subTest(lesson=number, topic=title):
                    self.assertIn(f"<h3>{title}</h3>", section)
                    prose, feedback = body.split("<h4>Quiz</h4>\n")
                    self.assertTrue(prose.strip())
                    quiz, tips = feedback.split("<h4>Tips</h4>\n")
                    question, answer = quiz.split("<p><strong>Answer.</strong> ")
                    self.assertIn("?", question)
                    self.assertTrue(answer.strip() and tips.strip())
                    self.assertIn(
                        '<div class="quiz"><h4>Quiz</h4>' + question
                        + '<details><summary>Read the answer</summary><p>' + answer
                        + '</details></div><div class="tips"><h4>Tips</h4>' + tips,
                        section,
                    )

    def test_reading_paths_survive_renaming_the_offline_file(self):
        page = self.page.read_text()
        for name in ("COURSE.md", "NEXT-STEPS.md"):
            source = (self.root / name).read_text()
            links = re.findall(r"\]\(index\.html#([\w-]+)\)", source)
            self.assertTrue(links)
            for target in links:
                self.assertIn(f'href="#{target}"', page)
                self.assertIn(f'id="{target}"', page)
        self.assertNotIn('href="index.html#', page)

    def test_unresolved_reading_dependencies_leave_page_intact(self):
        lesson = self.root / "COURSE.md"
        original = lesson.read_text()
        for addition, message in (
            ("![Example](sign.png)", "inline diagrams"),
            ("[Timetable](timetable.html)", "HTTPS reference"),
            ("[Skip ahead](#absent-section)", "Missing textbook destination"),
        ):
            with self.subTest(addition=addition):
                lesson.write_text(original.replace("#### Quiz", addition + "\n\n#### Quiz", 1))
                result = self.run_builder()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertEqual(self.page.read_bytes(), self.previous)

    def test_additional_diagrams_follow_the_registered_lesson_and_order(self):
        metadata = self.root / "reference/course.json"
        original = json.loads(metadata.read_text())
        figures = original["diagrams"]
        index = next(i for i, figure in enumerate(figures) if figure["path"].endswith("/workload-shapes.svg"))
        with self.subTest("reordered figures"):
            reordered = figures.copy()
            reordered[index - 1], reordered[index] = reordered[index], reordered[index - 1]
            metadata.write_text(json.dumps({**original, "diagrams": reordered}))
            result = self.run_builder()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("misplaced diagram", result.stderr)
            self.assertEqual(self.page.read_bytes(), self.previous)
        with self.subTest("unregistered figure"):
            metadata.write_text(json.dumps({**original, "diagrams": figures[:index] + figures[index + 1:]}))
            result = self.run_builder()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("inline diagrams", result.stderr)
            self.assertEqual(self.page.read_bytes(), self.previous)

    def test_figure_must_remain_in_its_topic(self):
        course = self.root / "COURSE.md"
        original = course.read_text()
        marker = next(line for line in original.splitlines() if line.startswith("!["))
        # Move the first figure to the preceding topic without changing figure order.
        moved = original.replace(marker, "", 1).replace("#### Quiz", marker + "\n\n#### Quiz", 1)
        course.write_text(moved)
        for args in ((), ("--check",)):
            result = self.run_builder(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("misplaced diagram", result.stderr)
            self.assertEqual(self.page.read_bytes(), self.previous)

    def test_lesson_without_a_diagram_can_use_prose_alone(self):
        metadata = self.root / "reference/course.json"
        course = self.root / "COURSE.md"
        config = json.loads(metadata.read_text())
        diagram = config["diagrams"].pop(0)
        marker = f"![{diagram['caption']}]({diagram['path']})"
        course.write_text(course.read_text().replace(marker, "", 1))
        metadata.write_text(json.dumps(config))
        result = self.run_builder()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(f"<figcaption>{diagram['caption']}</figcaption>", self.page.read_text())

    def test_structural_markers_in_fenced_examples_are_literal(self):
        course = self.root / "COURSE.md"
        source = course.read_text()
        for example in ("## 99. Example", "### Example\n\n#### Quiz", "**Answer.** Example"):
            with self.subTest(example=example):
                block = f"~~~markdown\n\n{example}\n~~~"
                course.write_text(source.replace("**Answer.** ", block + "\n\n**Answer.** ", 1))
                result = self.run_builder()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'{example}\n</code>', self.page.read_text())

    def test_normal_edit_requires_rebuild(self):
        for source, addition in (
            ("COURSE.md", "A revised lesson example."),
            ("MISSION.md", "A revised course introduction."),
        ):
            with self.subTest(source=source):
                previous = self.page.read_bytes()
                with (self.root / source).open("a", encoding="utf-8") as draft:
                    draft.write(f"\n\n{addition}\n")
                stale = self.run_builder("--check")
                self.assertNotEqual(stale.returncode, 0)
                self.assertIn("Stale or missing", stale.stderr)
                self.assertEqual(self.page.read_bytes(), previous)
                built = self.run_builder()
                self.assertEqual(built.returncode, 0, built.stderr)
                self.assertIn(addition, self.page.read_text(encoding="utf-8"))
                checked = self.run_builder("--check")
                self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_figure_markers_in_code_are_literal(self):
        lesson = self.root / "COURSE.md"
        original = lesson.read_text()
        diagram = json.loads((self.root / "reference/course.json").read_text())["diagrams"][0]
        marker = f"![{diagram['caption']}]({diagram['path']})"
        fenced = f"~~~markdown\n{marker}\n~~~"

        lesson.write_text(original.replace(marker, fenced, 1))
        result = self.run_builder()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("misplaced diagram", result.stderr)
        self.assertEqual(self.page.read_bytes(), self.previous)

        explanation = f"Write `{marker}` to include the figure."
        lesson.write_text(original.replace(marker, f"{explanation}\n\n{fenced}\n\n{marker}", 1))
        result = self.run_builder()
        self.assertEqual(result.returncode, 0, result.stderr)
        page = self.page.read_text()
        self.assertIn(f"<code>{marker}</code>", page)
        self.assertIn(f'<code class="language-markdown">{marker}\n</code>', page)
        self.assertEqual(page.count(f"<figcaption>{diagram['caption']}</figcaption>"), 1)
