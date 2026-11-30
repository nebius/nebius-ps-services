#!/usr/bin/env python3
"""Export task-authored HTML/DOCX/PPTX to a fresh PDF, without tool installation."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from artifact_checks import inspect_office, staged_output
from browser_support import local_page, require_clean
from preflight import office_path


def export(source, output, *, browser=None, office=None):
    source = Path(source).resolve(strict=True)
    output = Path(output)
    kind = source.suffix.lower()
    if kind not in {".html", ".docx", ".pptx"} or output.suffix.lower() != ".pdf":
        raise ValueError("expected HTML/DOCX/PPTX input and PDF output")
    if kind != ".html":
        inspect_office(source)
        office = office or office_path()
        if not office:
            raise ValueError(
                "LibreOffice unavailable; Office PDF export/render QA cannot run"
            )
    with staged_output(output) as staged:
        if kind == ".html":
            with local_page(source, executable=browser) as (page, problems, version):
                page.emulate_media(media="print")
                page.pdf(
                    path=str(staged),
                    print_background=True,
                    prefer_css_page_size=True,
                    tagged=True,
                    outline=True,
                )
                require_clean(problems)
            renderer = "Chromium " + version
        else:
            with tempfile.TemporaryDirectory(prefix="office-render-") as temporary:
                root = Path(temporary)
                profile = (root / "profile").as_uri()
                command = [
                    office,
                    "-env:UserInstallation=" + profile,
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(root),
                    str(source),
                ]
                result = subprocess.run(
                    command, capture_output=True, timeout=120, check=False
                )
                produced = root / (source.stem + ".pdf")
                if result.returncode or not produced.is_file():
                    raise ValueError(
                        "LibreOffice conversion failed; inspect the source and local renderer"
                    )
                shutil.copyfile(produced, staged)
            renderer = "LibreOffice"
        if not staged.read_bytes()[:5] == b"%PDF-":
            raise ValueError("renderer output is not PDF")
    return {
        "state": "EXPORTED",
        "renderer": renderer,
        "output": str(output),
        "visual_qa": "NOT_RUN",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--browser-executable")
    parser.add_argument("--office-executable")
    args = parser.parse_args()
    try:
        result = export(
            args.source,
            args.output,
            browser=args.browser_executable,
            office=args.office_executable,
        )
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, ImportError, subprocess.TimeoutExpired) as exc:
        print(
            f"Export unavailable/failed: {type(exc).__name__}: {exc}", file=sys.stderr
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
