#!/usr/bin/env python3
"""Inspect Office/PDF structure and optionally render PDF pages for visual QA."""

import argparse
import json
from pathlib import Path
import sys

from artifact_checks import inspect_office
from resolve_options import safe_output


def check_page_count(actual, expected):
    """Fail an exact-count request instead of merely reporting a mismatch."""
    if expected is None:
        return
    if type(expected) is not int or expected < 1:
        raise ValueError("expected page count must be a positive integer")
    if actual != expected:
        raise ValueError(f"page count mismatch: expected {expected}, observed {actual}")


def inspect_pdf(path, render_dir=None, expected_pages=None):
    import pypdfium2 as pdfium

    try:
        return _inspect_pdf(pdfium, path, render_dir, expected_pages)
    except pdfium.PdfiumError as exc:
        raise ValueError(
            "PDF open/page/render failed; check corruption, encryption or renderer"
        ) from exc


def _inspect_pdf(pdfium, path, render_dir, expected_pages=None):
    with pdfium.PdfDocument(path) as pdf:
        count = len(pdf)
        if count == 0:
            raise ValueError("PDF has no pages")
        check_page_count(count, expected_pages)
        if render_dir:
            render_dir = safe_output(Path(render_dir))
            render_dir.mkdir(parents=True, exist_ok=False)
        chars = 0
        for index in range(count):
            page = pdf[index]
            try:
                textpage = page.get_textpage()
                chars += textpage.count_chars()
                textpage.close()
                if render_dir:
                    bitmap = page.render(scale=1.5)
                    try:
                        bitmap.to_pil().save(render_dir / f"page-{index + 1:03}.png")
                    finally:
                        bitmap.close()
            finally:
                page.close()
    return {
        "format": "pdf",
        "pages": count,
        "text_characters": chars,
        "rendered_pages": count if render_dir else 0,
        "visual_qa": "NOT_RUN",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument(
        "--render-dir", type=Path, help="New directory for PDF page PNGs"
    )
    parser.add_argument(
        "--expected-pages",
        type=int,
        help="Require this exact PDF page/PPTX slide count",
    )
    args = parser.parse_args()
    try:
        suffix = args.artifact.suffix.lower()
        if suffix == ".pdf":
            result = inspect_pdf(args.artifact, args.render_dir, args.expected_pages)
        elif suffix in {".docx", ".pptx"}:
            if args.render_dir:
                raise ValueError("export Office to PDF before rendering")
            if suffix == ".docx" and args.expected_pages is not None:
                raise ValueError("export DOCX to PDF before verifying page count")
            result = inspect_office(args.artifact)
            if suffix == ".pptx":
                check_page_count(result["slides"], args.expected_pages)
            result["visual_qa"] = "NOT_RUN"
        else:
            raise ValueError("expected PDF, DOCX or PPTX")
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, ImportError) as exc:
        print(
            f"Inspection unavailable/failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
