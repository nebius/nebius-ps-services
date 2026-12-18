"""Render the local seeds and exercise browser controls with public synthetic content."""

import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

from artifact_checks import inspect_office
from browser_support import local_page, require_clean
from check_html import check
from export_pdf import export
from inspect_artifact import check_page_count, inspect_pdf
from preflight import capabilities, office_path

SKILL = Path(__file__).resolve().parents[1]
requires_browser = unittest.skipUnless(
    capabilities(["html", "pdf"])["state"] == "READY",
    "render dependencies/local or Playwright-managed Chromium unavailable",
)


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        retained = os.environ.get("CREATE_DOCUMENT_QA_DIR")
        cls.temporary = None if retained else tempfile.TemporaryDirectory()
        cls.root = Path(retained or cls.temporary.name).resolve()
        if retained:
            cls.root.mkdir(parents=True, exist_ok=False)

    @classmethod
    def tearDownClass(cls):
        if cls.temporary:
            cls.temporary.cleanup()

    def html(self, name, template):
        target = self.root / (name + ".html")
        text = (SKILL / "assets" / template).read_text()
        text = text.replace("Document title", "Release review")
        text = text.replace(
            "Document profile · Replace with relevant scope",
            "Synthetic evaluation fixture",
        )
        text = text.replace(
            "Replace this authoring seed with the complete purpose and main message.",
            "Two candidate releases completed the synthetic evaluation.",
        )
        text = text.replace(
            "Write the complete explanation here before fitting the layout. Remove sample sections and controls that do not serve the brief.",
            "Candidate A completed three checks. Candidate B completed five checks. These values are synthetic and do not describe a real product.",
        )
        text = text.replace(
            "Include verified references when applicable.",
            "Source: the public synthetic evaluation brief bundled with this skill.",
        )
        text = text.replace("Presentation title", "Release review")
        text = text.replace(
            "Replace this seed with the audience's main message.",
            "The synthetic evaluation compares two candidate releases.",
        )
        text = text.replace(
            "Write the evidence and explanation in semantic HTML.",
            "Candidate A completed three checks; Candidate B completed five. Values are synthetic.",
        )
        text = text.replace(
            "Close with a supported conclusion and relevant references.",
            "Candidate B completed two more checks. Source: the bundled synthetic fixture.",
        )
        target.write_text(text)
        return target

    @requires_browser
    def test_document_html_and_pdf(self):
        source = self.html("document", "document.html")
        result = check(
            source, self.root / "document-screens", ["Candidate A", "Candidate B"]
        )
        self.assertEqual(len(result["observations"]), 4)
        pdf = self.root / "document.pdf"
        export(source, pdf)
        summary = inspect_pdf(pdf, self.root / "document-pages")
        self.assertEqual(summary["pages"], 1)
        self.assertGreater(summary["text_characters"], 100)

    @requires_browser
    def test_resume_and_portfolio_exact_pages(self):
        import pypdfium2 as pdfium

        for style, count in (("resume", 1), ("portfolio", 2)):
            with self.subTest(style=style):
                text = (SKILL / "assets" / (style + ".html")).read_text()
                text = text.replace("Candidate name", "Morgan Example")
                text = text.replace(
                    "Professional portfolio", "Morgan Example — Selected Work"
                )
                text = text.replace(
                    "Role — Organization", "Software Engineer — Example Lab"
                )
                text = text.replace(
                    "Supplied dates · Location if relevant", "2022–2025 · Remote"
                )
                text = text.replace(
                    "Describe an individual action, its scope and a supported outcome.",
                    "Built a synthetic validation tool that detected three known fixture faults.",
                )
                if style == "portfolio":
                    # The authored choice for this fixture, not a universal project/page rule.
                    text = text.replace(
                        "</style>",
                        "@media print { #project-two { break-before:page; } }</style>",
                    )
                    text = text.replace(
                        "State supported outcomes, their evidence and remaining limits.",
                        "Detected three fixture faults in local tests; deployment impact is unmeasured.",
                    )
                source = self.root / (style + ".html")
                source.write_text(text)
                check(
                    source,
                    self.root / (style + "-screens"),
                    [
                        "Morgan Example",
                        "Experience" if style == "resume" else "Project two",
                    ],
                )
                pdf = self.root / (style + ".pdf")
                export(source, pdf)
                summary = inspect_pdf(
                    pdf, self.root / (style + "-pages"), expected_pages=count
                )
                self.assertEqual(summary["pages"], count)
                with pdfium.PdfDocument(pdf) as document:
                    pages = []
                    for page in document:
                        textpage = page.get_textpage()
                        pages.append(textpage.get_text_range())
                        textpage.close()
                        page.close()
                self.assertTrue(all(len(page.strip()) > 100 for page in pages))
                extracted = "\n".join(pages)
                if style == "resume":
                    sequence = [
                        "Morgan Example",
                        "Experience",
                        "Software Engineer",
                        "Selected Projects",
                        "Education",
                        "Skills",
                    ]
                    indices = [extracted.index(item) for item in sequence]
                    self.assertEqual(indices, sorted(indices))
                else:
                    self.assertIn("deployment impact is unmeasured", pages[0])
                    self.assertIn("anticipated benefits", pages[1])
                with self.assertRaisesRegex(ValueError, "page count mismatch"):
                    inspect_pdf(pdf, expected_pages=count + 1)
                with local_page(source, javascript=False) as (page, problems, _):
                    page.pdf(
                        path=str(self.root / (style + "-no-js.pdf")),
                        prefer_css_page_size=True,
                    )
                    require_clean(problems)
                inspect_pdf(self.root / (style + "-no-js.pdf"), expected_pages=count)

    def test_exact_count_validation(self):
        check_page_count(3, 3)
        check_page_count(3, None)
        for expected in (0, -1, True, "3", 1.5):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                check_page_count(3, expected)
        with self.assertRaisesRegex(ValueError, "expected 2, observed 3"):
            check_page_count(3, 2)

    @requires_browser
    def test_presentation_navigation_print_and_editable_controls(self):
        source = self.html("presentation", "presentation.html")
        check(
            source,
            self.root / "presentation-screens",
            ["Candidate A", "Candidate B", "Conclusion"],
        )
        with local_page(source) as (page, problems, _):
            self.assertTrue(
                page.get_by_role("button", name="Previous", exact=True).is_disabled()
            )
            page.get_by_role("button", name="Next", exact=True).click()
            self.assertEqual(
                page.locator(".slide.active").get_attribute("id"), "evidence"
            )
            page.go_back()
            self.assertEqual(
                page.locator(".slide.active").get_attribute("id"), "overview"
            )
            page.go_forward()
            self.assertEqual(
                page.locator(".slide.active").get_attribute("id"), "evidence"
            )
            page.keyboard.press("End")
            self.assertTrue(
                page.get_by_role("button", name="Next", exact=True).is_disabled()
            )
            page.get_by_role("button", name="Read all", exact=True).click()
            self.assertEqual(page.locator(".slide:visible").count(), 3)
            page.get_by_role("button", name="Read all", exact=True).click()
            page.keyboard.press("Home")
            page.evaluate("""() => {
              const editor = document.createElement('div'); editor.setAttribute('contenteditable', '');
              const child = document.createElement('span'); child.id = 'editor';
              child.tabIndex = 0; child.textContent = 'Editable fixture';
              editor.append(child); document.querySelector('.slide.active').append(editor);
            }""")
            page.locator("#editor").focus()
            page.keyboard.press("End")
            self.assertEqual(
                page.locator(".slide.active").get_attribute("id"), "overview"
            )
            require_clean(problems)
        pdf = self.root / "presentation.pdf"
        export(source, pdf)
        self.assertEqual(inspect_pdf(pdf, self.root / "presentation-pages")["pages"], 3)
        with local_page(source, javascript=False) as (page, problems, _):
            page.pdf(path=str(self.root / "no-js.pdf"), prefer_css_page_size=True)
            require_clean(problems)
        self.assertEqual(inspect_pdf(self.root / "no-js.pdf")["pages"], 3)

    @requires_browser
    def test_external_requests_rejected(self):
        source = self.root / "external.html"
        source.write_text(
            '<html><body>Fixture<script>fetch("https://example.com/data").catch(()=>{});</script></body></html>'
        )
        with self.assertRaises(ValueError):
            check(source)

    @requires_browser
    def test_missing_browser_has_actionable_error(self):
        source = self.html("missing-browser", "document.html")
        with self.assertRaises(ValueError):
            export(
                source,
                self.root / "missing-browser.pdf",
                browser=str(self.root / "missing"),
            )
        self.assertFalse((self.root / "missing-browser.pdf").exists())

    @unittest.skipUnless(
        importlib.util.find_spec("docx") and importlib.util.find_spec("pptx"),
        "Office libraries unavailable",
    )
    def test_native_office_and_markdown(self):
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE
        from pptx.util import Inches

        spec = importlib.util.spec_from_file_location(
            "office_starters", SKILL / "assets/office_starters.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sections = [
            (
                "Findings",
                [
                    "Candidate A completed three checks.",
                    "Candidate B completed five checks.",
                ],
            ),
            ("Sources", ["Synthetic fixture; no real customer or product data."]),
        ]
        for style in ("doc", "resume", "report", "portfolio"):
            covered = module.document(
                self.root / f"{style}-cover.docx",
                "Release review",
                sections,
                style=style,
                page_size="A4",
                orientation="portrait",
                cover_page=True,
                subtitle="Annual results",
            )
            first, body = covered.sections
            self.assertGreater(first.top_margin, body.top_margin)
            self.assertEqual(body.top_margin, body.bottom_margin)
        slides = module.presentation(
            self.root / "cover.pptx",
            "Release review",
            sections,
            aspect_ratio="16:9",
            cover_page=True,
            subtitle="Annual results",
        ).slides
        self.assertEqual(len(slides), 3)
        self.assertEqual(slides[0].shapes.title.text, "Release review")
        docx = self.root / "native.docx"
        settings = dict(style="report", page_size="A4", orientation="portrait")
        doc = module.document(docx, "Release review", sections, **settings)
        self.assertGreater(inspect_office(docx)["text_characters"], 100)
        self.assertEqual(doc.paragraphs[0].text, "Release review")
        pptx = self.root / "native.pptx"
        deck = module.presentation(
            pptx, "Release review", sections, aspect_ratio="16:9"
        )
        opening = deck.slides[0].shapes[0].text
        self.assertIn("Release review", opening)
        self.assertIn("Findings", opening)
        matching = module.presentation(
            self.root / "same-title.pptx", "Findings", sections, aspect_ratio="4:3"
        )
        self.assertEqual(matching.slides[0].shapes[0].text, "Findings")
        chart = CategoryChartData()
        chart.categories = ["A", "B"]
        chart.add_series("Synthetic completed checks", (3, 5))
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            Inches(1),
            Inches(1),
            Inches(10),
            Inches(5),
            chart,
        )
        # Replace only this test's freshly authored artifact before verification.
        deck.save(pptx)
        summary = inspect_office(pptx)
        self.assertEqual((summary["slides"], summary["charts"]), (3, 1))
        with self.assertRaises(FileExistsError):
            module.document(docx, "Do not replace", sections, **settings)
        from docx.shared import Mm

        for style in ("resume", "portfolio"):
            target = self.root / (style + ".docx")
            document = module.document(
                target,
                "Morgan Example",
                sections,
                style=style,
                page_size="Letter",
                orientation="landscape",
            )
            self.assertEqual(document.sections[0].page_width, Mm(279.4))
            self.assertEqual(document.sections[0].page_height, Mm(215.9))
            self.assertGreater(inspect_office(target)["text_characters"], 100)
            self.assertEqual(len(document.tables), 0)
        markdown = self.root / "native.md"
        markdown.write_text(
            "# Release review\n\n"
            + "\n\n".join("## " + h + "\n\n" + "\n\n".join(p) for h, p in sections)
            + "\n"
        )
        self.assertIn("five checks", markdown.read_text())

    @unittest.skipUnless(
        office_path()
        and importlib.util.find_spec("docx")
        and importlib.util.find_spec("pypdfium2"),
        "LibreOffice or Office/PDF dependencies unavailable; Office render QA not run",
    )
    def test_office_pdf_render(self):
        from docx import Document

        source = self.root / "office-render.docx"
        doc = Document()
        doc.add_paragraph("Synthetic Office render fixture")
        doc.save(source)
        export(source, self.root / "office-render.pdf")
        self.assertEqual(inspect_pdf(self.root / "office-render.pdf")["pages"], 1)

    @requires_browser
    def test_printed_cover_separates_body(self):
        import pypdfium2

        for name in ("document", "resume", "portfolio"):
            with self.subTest(seed=name):
                source = self.root / f"{name}-covered.html"
                seed = (SKILL / "assets" / f"{name}.html").read_text()
                source.write_text(
                    seed.replace("<header>", '<header class="cover">', 1).replace(
                        "</header>", "</header><p>Body begins</p>", 1
                    )
                )
                pdf = source.with_suffix(".pdf")
                export(source, pdf)
                with pypdfium2.PdfDocument(pdf) as pages:
                    self.assertNotIn(
                        "Body begins", pages[0].get_textpage().get_text_bounded()
                    )
                    self.assertIn(
                        "Body begins", pages[1].get_textpage().get_text_bounded()
                    )

    @requires_browser
    def test_cover_navigation(self):
        source = self.root / "covered.html"
        seed = (SKILL / "assets/presentation.html").read_text()
        source.write_text(
            seed.replace("<h1>Presentation title</h1>", "<h2>Overview</h2>").replace(
                '<section class="slide" id="overview">',
                '<section class="slide cover" id="cover"><h1>Annual review</h1></section>'
                '<section class="slide" id="overview">',
            )
        )
        with local_page(source) as (page, problems, _):
            self.assertEqual(page.locator("#position").inner_text(), "Cover")
            page.click("#next")
            self.assertEqual(page.locator("#position").inner_text(), "1 / 3")
            require_clean(problems)
        pdf = source.with_suffix(".pdf")
        export(source, pdf)
        inspect_pdf(pdf, expected_pages=4)


if __name__ == "__main__":
    unittest.main()
