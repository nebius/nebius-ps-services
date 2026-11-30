#!/usr/bin/env python3
"""Report local authoring/render capabilities; never install dependencies."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil


def office_path():
    found = shutil.which("soffice") or shutil.which("libreoffice")
    mac = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return found or (str(mac) if mac.is_file() else None)


def browser_path():
    found = (
        shutil.which("chromium")
        or shutil.which("chromium-browser")
        or shutil.which("google-chrome")
    )
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return found or (str(mac) if mac.is_file() else None)


def capabilities(formats, pdf_source=None):
    if pdf_source is None:
        pdf_source = next(
            (kind for kind in ("docx", "pptx") if kind in formats), "html"
        )
    needs = set()
    office = bool({"docx", "pptx"} & set(formats)) or (
        "pdf" in formats and pdf_source != "html"
    )
    if "docx" in formats or ("pdf" in formats and pdf_source == "docx"):
        needs.add("docx")
    if "pptx" in formats or ("pdf" in formats and pdf_source == "pptx"):
        needs.add("pptx")
    if "html" in formats or ("pdf" in formats and pdf_source == "html"):
        needs.add("playwright")
    # HTML acceptance includes printing and inspecting the temporary PDF.
    if office or {"pdf", "html"} & set(formats):
        needs.update(("pypdfium2", "PIL"))
    missing = [name for name in sorted(needs) if importlib.util.find_spec(name) is None]
    if office and not office_path():
        missing.append("LibreOffice (Office render QA)")
    browser = browser_path()
    if "playwright" in needs and not browser and "playwright" not in missing:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            candidate = Path(pw.chromium.executable_path)
            browser = str(candidate) if candidate.is_file() else None
    if "playwright" in needs and not browser:
        missing.append("Chromium/Chrome (HTML render QA)")
    return {
        "state": "READY" if not missing else "UNAVAILABLE",
        "missing": missing,
        "browser": browser,
        "office": office_path(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", required=True, help="Comma-separated formats")
    parser.add_argument(
        "--pdf-source",
        choices=("html", "docx", "pptx"),
        help="Override the inferred native Office or HTML source (for a template-controlled PDF)",
    )
    args = parser.parse_args()
    formats = [x.strip() for x in args.format.split(",")]
    if not formats or not set(formats) <= {"pdf", "html", "docx", "pptx", "md"}:
        parser.error("unsupported format")
    result = capabilities(formats, args.pdf_source)
    print(json.dumps(result, indent=2))
    return 0 if result["state"] == "READY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
