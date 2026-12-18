"""Preference preservation, final option validation and destination protection."""

from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from resolve_options import normalize, resolve


class OptionsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        # A host's concrete choices, deliberately not production defaults.
        self.document = dict(
            style="doc", format="pdf", page_size="Letter", orientation="portrait"
        )
        self.presentation = dict(
            style="presentation", format="pptx", aspect_ratio="4:3"
        )

    def test_cover_switches(self):
        self.assertIsNone(normalize({})["cover_page"])
        single = resolve(
            {"no_cover_page": True},
            self.root,
            selections=dict(self.document, cover_page=True, num_of_pages=1),
        )
        self.assertFalse(single["cover_page"])
        self.assertEqual(single["num_of_pages"], 1)
        for style in (
            "doc",
            "report",
            "portfolio",
            "resume",
            "presentation",
            "performance-feedback-report",
        ):
            host = self.presentation if style == "presentation" else self.document
            for flags, expected in (
                ({}, False),
                ({"no_cover_page": True}, False),
                ({"cover_page": True}, True),
            ):
                result = resolve(
                    dict(style=style, **flags),
                    self.root,
                    selections=dict(host, cover_page=not expected),
                )
                self.assertIs(result["cover_page"], expected)
        for flags in (
            dict(cover_page=True, no_cover_page=True),
            dict(cover_page=1),
            dict(no_cover_page="yes"),
            dict(cover_page=True, num_of_pages=1),
        ):
            with self.assertRaises(ValueError):
                normalize(flags)

    def options(self, **values):
        return resolve(values, self.root, selections=self.document)

    def test_omitted_preferences_are_unspecified(self):
        result = normalize({})
        for key in (
            "style",
            "theme",
            "audience",
            "language",
            "page_size",
            "orientation",
            "aspect_ratio",
            "num_of_pages",
        ):
            self.assertIsNone(result[key])
        for key in (
            "images",
            "diagrams",
            "tables",
            "charts",
            "toc",
            "notes",
            "length",
            "citations",
        ):
            self.assertEqual(result[key], "auto")
        self.assertEqual(result["format"], [])
        self.assertEqual(result["color"], [])
        self.assertNotIn("outputs", result)

    def test_host_must_select_render_settings(self):
        for options in (
            {},
            {"format": "html"},
            {"format": "pptx"},
            {"style": "resume", "format": "pdf"},
        ):
            with (
                self.subTest(options=options),
                self.assertRaisesRegex(ValueError, "agent must select"),
            ):
                resolve(options, self.root)
        result = resolve({"style": "resume", "format": "md"}, self.root)
        self.assertIsNone(result["page_size"])

    def test_explicit_preferences_win(self):
        result = resolve(
            dict(
                style="resume",
                format="html,pdf",
                page_size="A4",
                no_images=True,
                title="auto",
            ),
            self.root,
            selections={
                **self.document,
                "style": "report",
                "images": True,
                "notes": False,
            },
        )
        self.assertEqual(
            (result["style"], result["format"], result["page_size"]),
            ("resume", ["html", "pdf"], "A4"),
        )
        self.assertEqual(
            (result["images"], result["notes"], result["title"]),
            ("exclude", "auto", "auto"),
        )
        result = resolve(
            {"length": "auto", "citations": "auto", "format": None},
            self.root,
            selections={**self.document, "length": "brief", "citations": "endnotes"},
        )
        self.assertEqual((result["length"], result["citations"]), ("brief", "endnotes"))
        result = resolve(
            {"length": " auto "},
            self.root,
            selections={**self.document, "length": "detailed"},
        )
        self.assertEqual(result["length"], "detailed")

    def test_no_format_based_style_default(self):
        for fmt in ("html", "pptx", "pdf,html", "docx,pdf"):
            self.assertIsNone(normalize({"format": fmt})["style"])
        self.assertEqual(
            self.options(format="docx,html", style="portfolio")["style"], "portfolio"
        )

    def test_style_format_matrix(self):
        for style in ("doc", "report", "resume", "portfolio"):
            for fmt in ("pdf", "html", "docx", "md", "docx,html,pdf,md"):
                with self.subTest(style=style, fmt=fmt):
                    self.assertEqual(
                        self.options(style=style, format=fmt)["style"], style
                    )
            with self.assertRaises(ValueError):
                self.options(style=style, format="pptx")
        result = resolve(
            {"format": "pptx,pdf,html,md"}, self.root, selections=self.presentation
        )
        self.assertEqual(result["style"], "presentation")

    def test_multi_format_output(self):
        result = self.options(
            format=" pdf, html,pdf ", style="report", title="Quarterly findings"
        )
        self.assertEqual(result["format"], ["pdf", "html"])
        self.assertEqual(
            Path(result["outputs"]["html"]).name, "Quarterly-findings.html"
        )

    def test_visual_modes(self):
        for key in ("diagrams", "images", "tables", "charts", "toc", "notes"):
            with self.subTest(key=key):
                self.assertEqual(normalize({key: True})[key], "emphasize")
                self.assertEqual(normalize({"no_" + key: True})[key], "exclude")
                with self.assertRaises(ValueError):
                    normalize({key: True, "no_" + key: True})
        result = self.options(no_images=True, diagrams=True, charts=True)
        self.assertEqual(
            (result["images"], result["diagrams"], result["charts"]),
            ("exclude", "emphasize", "emphasize"),
        )

    def test_counts(self):
        self.assertIsNone(normalize({"num_of_pages": None})["num_of_pages"])
        for count in (1, 2, 10):
            self.assertEqual(self.options(num_of_pages=count)["num_of_pages"], count)
            self.assertEqual(
                self.options(format="html", num_of_pages=count)["num_of_pages"], count
            )
        for count in (0, -1, 1.5, True, False, "2", "", [], {}):
            with (
                self.subTest(count=count),
                self.assertRaisesRegex(ValueError, "positive integer"),
            ):
                normalize({"num_of_pages": count})
        with self.assertRaisesRegex(ValueError, "page count requires"):
            normalize({"format": "md", "num_of_pages": 2})
        self.assertEqual(
            self.options(format="pdf,md", num_of_pages=2)["num_of_pages"], 2
        )
        result = resolve(
            {"num_of_pages": 4, "notes": True}, self.root, selections=self.presentation
        )
        self.assertEqual((result["num_of_pages"], result["notes"]), (4, "emphasize"))

    def test_length_is_qualitative_only(self):
        for length in ("auto", "brief", "standard", "detailed"):
            self.assertEqual(normalize({"length": length})["length"], length)
        for length in ("2 pages", "4 slides", "0 pages"):
            with (
                self.subTest(length=length),
                self.assertRaisesRegex(ValueError, "use num_of_pages"),
            ):
                normalize({"length": length})

    def test_invalid_combinations(self):
        cases = [
            dict(format="docx,pptx"),
            dict(style="presentation", format="docx"),
            dict(format="epub"),
            dict(style="resume", notes=True),
            dict(style="portfolio", aspect_ratio="4:3"),
            dict(style="presentation", orientation="landscape"),
            dict(format="pdf", output="a.html"),
            dict(format="pdf,html", output="a.pdf"),
            dict(unknown=True),
            dict(diagrams="true"),
            dict(theme_source="javascript:alert(1)"),
            dict(template="deck.pptx"),
            dict(color="blue,,green"),
        ]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError):
                self.options(**case)
        with self.assertRaises(ValueError):
            resolve(
                {"num_of_pages": -1},
                self.root,
                selections={**self.document, "num_of_pages": 2},
            )

    def test_theme_and_lists(self):
        result = self.options(
            theme="technical, restrained",
            color="blue, #abcdef",
            input=["first.md", "second.md"],
            theme_source=["https://example.com/"],
        )
        self.assertEqual(result["color"], ["blue", "#abcdef"])
        self.assertEqual(len(result["input"]), 2)

    def test_invalid_source_values_are_not_unspecified(self):
        for key in ("input", "theme_source"):
            for value in ("", 0, False, {}):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    normalize({key: value})
            self.assertEqual(normalize({key: None})[key], [])
            self.assertEqual(normalize({key: []})[key], [])

    def test_unknown_home_paths_have_actionable_cli_errors(self):
        helper = Path(__file__).with_name("resolve_options.py")
        request = self.root / "request.json"
        missing = "~create_document_missing_user_8f61a9"
        for key, value in (
            ("output", missing + "/result.pdf"),
            ("input", [missing + "/source.md"]),
            ("template", missing + "/template.docx"),
        ):
            request.write_text(json.dumps({**self.document, key: value}))
            result = subprocess.run(
                [sys.executable, "-B", str(helper), str(request)],
                cwd=self.root,
                capture_output=True,
                text=True,
                check=False,
            )
            with self.subTest(key=key):
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                self.assertIn("home", result.stderr)
                self.assertFalse((self.root / "document.pdf").exists())

    def test_existing_output_and_symlink(self):
        (self.root / "document.pdf").write_bytes(b"keep")
        with self.assertRaises(ValueError):
            self.options()
        self.assertEqual((self.root / "document.pdf").read_bytes(), b"keep")
        (self.root / "link").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.options(output="link/new.pdf")
        (self.root / "dangling.pdf").symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            self.options(output="dangling.pdf")

    def test_input_collision_even_when_missing(self):
        with self.assertRaises(ValueError):
            self.options(input=["document.pdf"])

    def test_directory_output(self):
        result = self.options(output="new-directory/", title="Brief", format="html,pdf")
        self.assertEqual(
            Path(result["outputs"]["html"]), self.root / "new-directory/Brief.html"
        )

    def test_office_preflight_does_not_require_html_renderer(self):
        from preflight import capabilities

        with patch("preflight.importlib.util.find_spec", return_value=None):
            result = capabilities(["docx", "pdf"])
        self.assertIn("docx", result["missing"])
        self.assertNotIn("playwright", result["missing"])

    def test_html_preflight_includes_print_inspection(self):
        from preflight import capabilities

        with patch("preflight.importlib.util.find_spec", return_value=None):
            result = capabilities(["html"])
        self.assertIn("pypdfium2", result["missing"])
        self.assertIn("PIL", result["missing"])


if __name__ == "__main__":
    unittest.main()
