#!/usr/bin/env python3
"""Check offline/relocated HTML in Chromium; visual and interaction review remains manual."""

import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

from browser_support import local_page, require_clean
from resolve_options import safe_output


def check(source, screenshots=None, expected=()):
    source = Path(source).resolve(strict=True)
    if screenshots:
        screenshots = safe_output(Path(screenshots))
        screenshots.mkdir(parents=True, exist_ok=False)
    observations = []
    with tempfile.TemporaryDirectory(prefix="html-relocation-") as temporary:
        moved = Path(temporary) / "renamed.html"
        shutil.copyfile(source, moved)
        for label, path, javascript, width in (
            ("desktop", source, True, 1280),
            ("narrow", source, True, 320),
            ("relocated", moved, True, 1280),
            ("no-javascript", moved, False, 1280),
        ):
            with local_page(
                path, javascript=javascript, viewport={"width": width, "height": 900}
            ) as (page, problems, version):
                # Observe a bounded post-load window; arbitrary delayed activity requires manual review.
                page.wait_for_timeout(300)
                missing_images = page.locator("img").evaluate_all(
                    "els => els.filter(e => !e.complete || e.naturalWidth === 0).length"
                )
                overflow = page.evaluate(
                    "document.documentElement.scrollWidth > innerWidth + 1"
                )
                body = page.locator("body").inner_text()
                if not body.strip() or (
                    not javascript and any(text not in body for text in expected)
                ):
                    raise ValueError("essential no-JavaScript content is absent")
                if missing_images or overflow:
                    raise ValueError(
                        "HTML has missing images or document-level overflow"
                    )
                if screenshots:
                    page.screenshot(
                        path=str(screenshots / (label + ".png")), full_page=True
                    )
                require_clean(problems)
                observations.append(
                    {
                        "case": label,
                        "browser": "Chromium " + version,
                        "network_attempts": 0,
                        "page_errors": 0,
                    }
                )
    return {
        "state": "CHECKED",
        "observations": observations,
        "visual_qa": "NOT_RUN",
        "interactions": "NOT_RUN",
        "print": "NOT_RUN",
        "limitation": "bounded load observation; not a security sandbox or full acceptance certificate",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--screenshots", type=Path, help="Fresh task directory")
    parser.add_argument(
        "--expect-text", action="append", default=[], help="Essential no-JS text"
    )
    args = parser.parse_args()
    try:
        print(
            json.dumps(check(args.source, args.screenshots, args.expect_text), indent=2)
        )
    except (OSError, ValueError, ImportError) as exc:
        print(
            f"HTML check unavailable/failed: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
