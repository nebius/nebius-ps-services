"""Local structure/export regressions. Dependencies and Office rendering are explicit skips."""

import importlib.util
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from artifact_checks import inspect_office, staged_output


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def test_staging_preserves_output_after_failure(self):
        path = self.root / "output.pdf"
        with self.assertRaises(ValueError), staged_output(path) as staged:
            staged.write_bytes(b"partial")
            raise ValueError("renderer failed")
        self.assertFalse(path.exists())
        with staged_output(path) as staged:
            staged.write_bytes(b"complete")
        self.assertEqual(path.read_bytes(), b"complete")
        with self.assertRaises(ValueError), staged_output(path):
            pass

    def test_concurrent_destination_preserved(self):
        path = self.root / "output.pdf"
        with self.assertRaises(ValueError), staged_output(path) as staged:
            staged.write_bytes(b"candidate")
            path.write_bytes(b"other writer")
        self.assertEqual(path.read_bytes(), b"other writer")

    def test_publication_failure_never_deletes_a_concurrent_replacement(self):
        path = self.root / "output.pdf"
        interrupted = False

        def replace_during_copy(source, target):
            nonlocal interrupted
            interrupted = True
            path.unlink()
            path.write_bytes(b"other writer")
            raise OSError("publication interrupted")

        # An atomic publisher never exposes a copying window. If a publisher
        # does copy into the destination, its failure must preserve this writer.
        with patch("shutil.copyfileobj", side_effect=replace_during_copy):
            try:
                with staged_output(path) as staged:
                    staged.write_bytes(b"candidate")
            except OSError:
                if not interrupted:
                    raise
        self.assertTrue(path.exists(), "publication deleted the replacement")
        self.assertEqual(
            path.read_bytes(), b"other writer" if interrupted else b"candidate"
        )

    def test_macro_and_external_assets_rejected(self):
        for name, data in (
            ("word/vbaProject.bin", b"not executable"),
            (
                "word/_rels/document.xml.rels",
                b'<Relationships><Relationship TargetMode="External" Type="image" Target="https://example.com/a.png"/></Relationships>',
            ),
        ):
            path = self.root / "bad.docx"
            with zipfile.ZipFile(path, "w") as package:
                package.writestr("[Content_Types].xml", "<Types/>")
                package.writestr("word/document.xml", "<document/>")
                package.writestr(name, data)
            with self.subTest(name=name), self.assertRaises(ValueError):
                inspect_office(path)

    @unittest.skipUnless(importlib.util.find_spec("pptx"), "python-pptx unavailable")
    def test_real_native_chart_is_inspectable(self):
        from pptx import Presentation
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE
        from pptx.util import Inches

        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        data = CategoryChartData()
        data.categories = ["First", "Second"]
        data.add_series("Synthetic fixture", (3, 5))
        slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            Inches(1),
            Inches(1),
            Inches(6),
            Inches(4),
            data,
        )
        path = self.root / "chart.pptx"
        deck.save(path)
        self.assertEqual(inspect_office(path)["charts"], 1)

    def test_embedded_macro_workbook_rejected(self):
        workbook = BytesIO()
        with zipfile.ZipFile(workbook, "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("xl/workbook.xml", "<workbook/>")
            package.writestr("xl/vbaProject.bin", b"not executable")
        path = self.root / "bad.pptx"
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("ppt/presentation.xml", "<presentation/>")
            package.writestr("ppt/embeddings/chart.xlsx", workbook.getvalue())
        with self.assertRaises(ValueError):
            inspect_office(path)

    def test_utf16_entity_rejected(self):
        path = self.root / "entity.docx"
        data = '<!DOCTYPE r [<!ENTITY sample "expanded">]><r>&sample;</r>'.encode(
            "utf-16"
        )
        with zipfile.ZipFile(path, "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("word/document.xml", data)
        with self.assertRaises(ValueError):
            inspect_office(path)

    def test_corrupt_package_is_actionable(self):
        path = self.root / "broken.docx"
        path.write_bytes(b"not a zip")
        with self.assertRaises(ValueError):
            inspect_office(path)

    @unittest.skipUnless(importlib.util.find_spec("pypdfium2"), "PDFium unavailable")
    def test_post_open_pdf_failure_is_actionable(self):
        import pypdfium2
        from inspect_artifact import inspect_pdf

        pdf = MagicMock()
        pdf.__enter__.return_value = pdf
        pdf.__len__.return_value = 1
        pdf.__getitem__.side_effect = pypdfium2.PdfiumError("synthetic page failure")
        with patch.object(pypdfium2, "PdfDocument", return_value=pdf):
            with self.assertRaises(ValueError):
                inspect_pdf(self.root / "fixture.pdf")

    @unittest.skipUnless(
        importlib.util.find_spec("docx") and importlib.util.find_spec("pptx"),
        "Office libraries unavailable",
    )
    def test_starters_preserve_concurrent_file(self):
        import docx
        import pptx

        asset = Path(__file__).resolve().parents[1] / "assets/office_starters.py"
        spec = importlib.util.spec_from_file_location("office_starters_race", asset)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for library, factory, author, extension in (
            (docx, "Document", module.document, "docx"),
            (pptx, "Presentation", module.presentation, "pptx"),
        ):
            path = self.root / ("concurrent." + extension)
            original = getattr(library, factory)()

            def concurrent_writer():
                path.write_bytes(b"other writer")
                return original

            with patch.object(library, factory, side_effect=concurrent_writer):
                with self.assertRaises(FileExistsError):
                    settings = (
                        dict(style="doc", page_size="A4", orientation="portrait")
                        if extension == "docx"
                        else dict(aspect_ratio="16:9")
                    )
                    author(path, "Fixture", [], **settings)
            self.assertEqual(path.read_bytes(), b"other writer")


if __name__ == "__main__":
    unittest.main()
