"""Structural checks for topic navigation, teaching and feedback."""

import json
import re
import unittest

from test_course_assets import (
    ANSWER,
    CONCEPT,
    EXPLANATION,
    GUIDE,
    LAB_LINKS,
    QUESTION,
    ROOT,
    TIPS,
    TITLE,
    figure_fixture,
    fixture,
    lesson_fixture,
)
from test_presentation_contract import errors as page_errors


def errors(lesson: str) -> list[str]:
    return page_errors(fixture().replace(lesson_fixture(), lesson))


def block(lesson, cls):
    return re.search(rf'<div class="{cls}">.*?</div>', lesson, re.S).group()


class LessonContract(unittest.TestCase):
    def reject(self, page, *changes):
        for old, new in changes:
            with self.subTest(old=old[:48], new=new[:48]):
                self.assertIn(old, page)
                self.assertTrue(page_errors(page.replace(old, new, 1)))

    def test_single_multiple_and_shared_lab(self):
        for options in (
            {},
            {"topics": 2},
            {"topics": 2, "lessons": 2},
            {"figures": 0},
            {"figures": 2},
            {"labs": False, "figures": 0},
        ):
            with self.subTest(options=options):
                self.assertEqual(page_errors(fixture(**options)), [])

    def test_three_topics_with_two_related_labs(self):
        def second_guide(html):
            return html.replace("lab-01", "lab-02").replace(
                GUIDE, "Lab 02: Check the baseline"
            )

        page = fixture(topics=2)
        link = f'<li><a href="#lab-01">{GUIDE}</a></li>'
        guide = re.search(r'<article class="lab".*?</article>', page, re.S).group()
        page = page.replace(link, link + second_guide(link), 1)
        page = page.replace(guide, guide + second_guide(guide))
        last = re.findall(r'<section class="topic".*?</section>', page, re.S)[-1]
        added = (
            second_guide(last)
            .replace("lesson-01-topic-2", "lesson-01-extra")
            .replace("Controlled comparisons", "Checking a baseline")
        )
        extra = '<li><a href="#lesson-01-extra">Checking a baseline</a></li>'
        page = page.replace(last, last + added).replace(
            "Controlled comparisons</a></li>", "Controlled comparisons</a></li>" + extra
        )
        self.assertEqual(page_errors(page), [])
        self.reject(page, (second_guide(link), ""), (extra, ""), (added, ""))

    def test_nested_explanation_and_literal_markers_are_valid(self):
        content = (
            "<section><div>"
            + EXPLANATION
            + '</div><pre tabindex="0"><code>#### Quiz\n**Answer.** demo</code></pre></section>'
        )
        self.assertEqual(errors(lesson_fixture().replace(EXPLANATION, content)), [])

    def test_reject_retired_structure_and_labels(self):
        legacy = (
            '<section class="lesson" id="lesson-01"><h2>1. Process inputs and results</h2>'
            '<div class="lesson-outcome"><h3>Objective</h3><p>Trace the result.</p></div>'
            '<div class="how-it-works"><h3>How it works</h3>'
            + EXPLANATION
            + figure_fixture()
            + "</div>"
            '<div class="practice-links"><h3>Practice</h3>' + LAB_LINKS + "</div>"
            '<div class="mental-model"><h3>Mental model</h3>'
            + TIPS
            + "</div></section>"
        )
        self.assertTrue(errors(legacy))
        for label in (
            "How it works",
            "Mental model",
            "Practice",
            "Quiz",
            "Tips",
            "Objective",
            "References",
            "   ",
        ):
            self.assertTrue(page_errors(fixture().replace(CONCEPT, label)), label)

    def test_lesson_boundaries(self):
        base = lesson_fixture()
        outcome = block(base, "lesson-outcome")
        topic = base[
            base.index('<section class="topic"') : base.rindex("</section>")
        ].strip()
        for part in (outcome, topic, "<h2>1. Process inputs and results</h2>"):
            self.reject(fixture(), (part, ""), (part, part + part))
        self.reject(
            fixture(),
            (base, base.replace(outcome, "").replace(topic, topic + outcome)),
            (base, base.rstrip()[:-10] + "<p>Trailing text.</p></section>"),
            ('class="lesson"', 'class="chapter"'),
            (
                "<h2>1. Process inputs and results</h2>",
                "<h2>2. Process inputs and results</h2>",
            ),
            ("<h3>Objective</h3>", "<div><h3>Objective</h3></div>"),
            ("<strong>input</strong>", "input"),
            ("<strong>input</strong>", "<strong> </strong>"),
            ("<h3>Objective", "<p>Preamble.</p><h3>Objective"),
            (
                "<h3>Inputs and results",
                "<h3>Inputs and results</h3><h3>Inputs and results",
            ),
            ("<h3>Inputs and results", "Unowned text<h3>Inputs and results"),
            (EXPLANATION, EXPLANATION + base),
        )

    def test_supporting_sections_cannot_be_local(self):
        for local in (
            '<div class="lesson-next-steps"><h3>Where to Go Next</h3></div>',
            '<div class="lesson-next-steps"><h4>Further study</h4><p>Explore.</p></div>',
            "<section><h4><em>Where to Go Next</em></h4><p>Explore.</p></section>",
        ):
            self.reject(fixture(), (EXPLANATION, EXPLANATION + local))

    def test_topic_links_are_complete_ordered_and_lesson_local(self):
        page = fixture(topics=2, lessons=2)
        first = '<li><a href="#lesson-01-topic-1">Inputs and results</a></li>'
        last = '<li><a href="#lesson-01-topic-2">Controlled comparisons</a></li>'
        self.reject(
            page,
            (first, ""),
            (first, first * 2),
            (first + last, last + first),
            (first, first.replace("01", "02")),
            (first, first.replace(CONCEPT, "Other subject")),
            ('class="topic-links"', 'class="other"'),
            ('id="lesson-01-topic-1"', 'id="lesson-01-topic-2"'),
            ("<h3>Inputs and results</h3>", "<h3>Different concept</h3>"),
            ('href="#lesson-01"', 'href="#lesson-02"'),
            ("Process inputs and results</a>", "Unrelated topic</a>"),
        )

    def test_toc_uses_displayed_lesson_numbers_once_across_groups(self):
        page = fixture(lessons=2)
        second = f'<li><a href="#lesson-02">{TITLE}</a></li>'
        grouped = page.replace(second, '</ol><ol start="2">' + second)
        self.assertEqual(page_errors(grouped), [])
        self.reject(
            page,
            ("<ol>", '<ol start="8">'),
            ("<ol>", "<ol reversed>"),
            ("<ol>", '<ol type="a">'),
            (second, second.replace("<li>", '<li value="42">')),
            (second, second.replace(TITLE, "2. " + TITLE)),
            (second, second.replace("<li>", '<li value="invalid">')),
        )
        self.reject(grouped, ('<ol start="2">', "<ol>"))
        # A list without ordinal markers needs the number in each label.
        manual = re.sub(
            r"<ol>.*?</ol>",
            f'<ul><li><a href="#lesson-01">1. {TITLE}</a></li></ul>',
            fixture(),
            count=1,
            flags=re.S,
        )
        self.assertEqual(page_errors(manual), [])
        self.reject(manual, (f"1. {TITLE}</a>", f"{TITLE}</a>"))

    def test_topic_feedback_order_and_ownership(self):
        page = fixture(topics=2)
        quiz, tips = block(page, "quiz"), block(page, "tips")
        for part in (quiz, tips):
            self.reject(page, (part, ""), (part, part * 2))
        self.reject(
            page,
            (quiz, tips + quiz),
            (quiz, "<div>" + quiz + "</div>"),
            (tips, tips + "<p>Trailing teaching</p>"),
            ("<h4>Quiz</h4>", "<h4>Question</h4>"),
            ("<h4>Tips</h4>", "<h3>Tips</h3>"),
            (EXPLANATION, EXPLANATION + quiz),
            (EXPLANATION, EXPLANATION + "<h4>Tips</h4>"),
            (TIPS, "<div>" + quiz + "</div>"),
        )

    def test_ownership_and_labels_cannot_be_spoofed(self):
        page = fixture(topics=2)
        guide = f'<a href="#lab-01">{GUIDE}</a>'
        self.reject(
            page,
            ("Process inputs and results</a>", "9. Process inputs and results</a>"),
            (TIPS, TIPS + guide),
            (LAB_LINKS, LAB_LINKS.replace("</ul>", f"<li>{guide}</li></ul>")),
            ("</article>", '<div class="tips"></div></article>'),
            ("<p>A concrete activity step.</p>", "<p> </p>"),
            ('class="lab"', 'class="lab" hidden'),
            (EXPLANATION, "<style>p { color: black }</style>"),
            ("<summary>Read the answer", '<summary tabindex="-1">Read the answer'),
            (EXPLANATION, EXPLANATION + '<span class="topic-labs"></span>'),
            ('<figure id="figure-workflow-1">', "<figure>"),
        )
        grouped = page.replace("<details>", '<details name="shared">')
        self.assertTrue(page_errors(grouped))
        self.assertTrue(page_errors(page.replace("Controlled comparisons", CONCEPT)))
        self.assertTrue(page_errors(page.replace("lesson-01-topic-2", "  ")))
        self.assertTrue(
            any(
                "Lesson 1, topic 2" in error
                for error in page_errors(
                    page.replace(
                        "Which input would you hold constant to compare two sorting methods?",
                        "",
                    )
                )
            )
        )
        # The other topic still has a correct link to the shared guide.
        self.reject(page, (LAB_LINKS, f"<p>{guide}</p>"))

    def test_feedback_needs_separate_visible_text(self):
        for part in (EXPLANATION, QUESTION, ANSWER, TIPS):
            self.reject(
                fixture(topics=2),
                (part, ""),
                (part, "<p><strong> </strong></p>"),
                (part, "<p hidden>Invisible</p>"),
                (part, "<h4>Only a heading</h4>"),
                (part, '<p><a href="#lab-01">Lab link only</a></p>'),
            )
        self.reject(
            fixture(), (EXPLANATION, figure_fixture(2)), (QUESTION, QUESTION + QUESTION)
        )

    def test_hidden_ancestors_and_decorative_text(self):
        page = fixture()
        self.reject(
            page,
            ("<main ", "<main hidden "),
            ('class="skip-link"', 'class="skip-link" hidden'),
            ("<nav ", "<nav inert "),
            ("<aside>", '<aside aria-hidden="true">'),
            (
                '<section id="practical-work"',
                '<section style="display: none" id="practical-work"',
            ),
            (TIPS, '<p><span aria-hidden="true">Hidden advice</span></p>'),
        )
        decoration = '<span aria-hidden="true">★</span>'
        decorated = page.replace(TIPS, f"<p>{decoration} Save the inputs.</p>").replace(
            "Read the answer</summary>", decoration + "Read the answer</summary>"
        )
        self.assertEqual(page_errors(decorated), [])

    def test_independent_closed_disclosure_per_question(self):
        page = fixture()
        disclosure = re.search(
            r"<details>\s*<summary>Read the answer.*?</details>", page, re.S
        ).group()
        self.reject(
            page,
            (disclosure, ANSWER),
            (disclosure, disclosure * 2),
            (disclosure, disclosure.replace("<details>", '<details open="false">')),
            (disclosure, disclosure.replace("<details>", "<details hidden>")),
            (disclosure, disclosure.replace("Read the answer", "")),
            (disclosure, disclosure.replace("<summary>", "<p>Extra.</p><summary>")),
            (disclosure, ANSWER + disclosure),
            (disclosure, disclosure + ANSWER),
            (
                disclosure,
                disclosure.replace(ANSWER, "<details>" + ANSWER + "</details>"),
            ),
        )

    def test_lab_links_point_to_actual_named_guides_before_quiz(self):
        page = fixture()
        quiz = block(page, "quiz")
        self.reject(
            page,
            (LAB_LINKS, ""),
            (LAB_LINKS, LAB_LINKS * 2),
            (LAB_LINKS, LAB_LINKS.replace("lab-01", "lesson-01")),
            (LAB_LINKS, LAB_LINKS.replace(GUIDE, "Lab 02: Wrong title")),
            (LAB_LINKS, LAB_LINKS.replace('class="topic-labs"', 'class="unrelated"')),
            ('<article class="lab"', '<article class="other"'),
            ("<h3>" + GUIDE + "</h3>", "<h3>Lab 01: New title</h3>"),
            ("<h4>Check your results</h4>", ""),
            (
                '<section id="practical-work"><h2>Practical work</h2>',
                '<section id="practical-work"><h2>Other</h2>',
            ),
        )
        moved = page.replace(LAB_LINKS, "")
        self.reject(
            moved, (quiz, quiz + LAB_LINKS), (EXPLANATION, LAB_LINKS + EXPLANATION)
        )

    def test_no_empty_practical_section_or_navigation(self):
        page = fixture(labs=False)
        self.assertEqual(page_errors(page.replace(TITLE, "Practical work")), [])
        other = '<ol type="a"><li><a href="#orientation">Introduction</a></li></ol>'
        self.assertEqual(page_errors(page.replace("</nav>", other + "</nav>")), [])
        section = '<section id="practical-work"><h2>Practical work</h2></section>'
        self.reject(
            page,
            ('<section id="next-steps">', section + '<section id="next-steps">'),
            ("</nav>", "<h2>Practical work</h2><ul></ul></nav>"),
        )
        self.reject(
            fixture(),
            ('<section id="next-steps">', section + '<section id="next-steps">'),
        )

    def test_svg_metadata_and_definitions_do_not_draw_a_diagram(self):
        page = fixture()
        drawing = re.search(r"</desc>(.*?)</svg>", figure_fixture(), re.S)[1]
        self.reject(
            page,
            (drawing, ""),
            (drawing, '<defs><rect width="20" height="20"/></defs>'),
            (drawing, "<text>   </text>"),
        )
        self.assertEqual(
            page_errors(page.replace(drawing, "<text>Input → result</text>")), []
        )

    def test_figures_are_optional_but_must_be_complete_and_local(self):
        page = fixture()
        fig = figure_fixture()
        self.assertEqual(page_errors(page.replace(fig, "")), [])
        self.reject(
            page,
            (fig, "<figure><figcaption>Caption only</figcaption></figure>"),
            (fig, "<figure><figcaption>Missing image</figcaption></figure>" + fig),
        )
        for part in ("<h3>Objective</h3>", QUESTION, ANSWER, TIPS):
            self.reject(page.replace(fig, ""), (part, part + fig))

    def test_starter_topic_ownership_and_feedback(self):
        root = ROOT / "assets/course-workspace-template"
        data = json.loads((root / "reference/course.json").read_text())
        text = (root / "COURSE.md").read_text()
        syllabus = (root / "SYLLABUS.md").read_text()
        lesson = data["lessons"][0]
        self.assertIn(f"## 1. {lesson['title']}", text)
        objective = text.split("### Objective\n\n")[1].split("\n\n")[0]
        self.assertRegex(objective, r"\*\*\S[^*]*\*\*")
        self.assertIn(f"## 1. {lesson['title']}\n\n{objective}\n", syllabus)
        headings = re.findall(r"^### (.+)$", text, re.M)
        self.assertEqual(
            headings,
            ["Objective", *(t["title"] for t in lesson["topics"]), "References"],
        )
        for topic in lesson["topics"]:
            body = text.split("### " + topic["title"] + "\n")[1].split("\n### ")[0]
            self.assertEqual(re.findall(r"^#### (.+)$", body, re.M), ["Quiz", "Tips"])
            self.assertEqual(body.count("**Answer.** "), 1)
            teaching, feedback = body.split("#### Quiz")
            quiz, tips = feedback.split("#### Tips")
            question, answer = quiz.split("**Answer.** ")
            self.assertTrue(
                all(part.strip() for part in (teaching, question, answer, tips))
            )
            for lab_id in topic["labs"]:
                lab = next(lab for lab in data["labs"] if lab["id"] == lab_id)
                guide = root / lab["guide"]
                label = f"Lab 01: {lab['title']}"
                self.assertEqual(guide.read_text().splitlines()[0], f"# {label}")
                self.assertTrue(
                    teaching.rstrip().endswith(f"[{label}]({lab['guide']})")
                )
            for fig in data["diagrams"]:
                self.assertTrue((root / fig["path"]).is_file())
                self.assertNotIn("section", fig)
                if fig["topic"] == topic["title"]:
                    self.assertEqual(fig["lesson"], lesson["id"])
                    self.assertIn(
                        f"![{fig['caption']}]({fig['path']})",
                        teaching,
                    )
        self.assertTrue(data["diagrams"])
        self.assertTrue(lesson["topics"][0]["labs"])
        self.assertTrue(all(d["topic"] in headings[1:-1] for d in data["diagrams"]))


if __name__ == "__main__":
    unittest.main()
