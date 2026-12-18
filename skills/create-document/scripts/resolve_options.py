#!/usr/bin/env python3
"""Normalize preferences or validate host selections without writing files."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from feedback_options import SELECTORS, STYLE, apply_profile, selectors

FORMATS = {"pdf", "html", "docx", "pptx", "md"}
STYLES = {"doc", "report", "presentation", "resume", "portfolio", STYLE}
VISUALS = ("diagrams", "images", "tables", "charts", "toc", "notes")
KEYS = {
    "style",
    "format",
    "theme",
    "theme_source",
    "color",
    "input",
    "output",
    "title",
    "audience",
    "length",
    "num_of_pages",
    "language",
    "template",
    "citations",
    "page_size",
    "orientation",
    "aspect_ratio",
    "cover_page",
    "no_cover_page",
    *SELECTORS,
    *VISUALS,
    *("no_" + key for key in VISUALS),
}


def split_list(value, field):
    if value is None:
        return []
    items = value.split(",") if isinstance(value, str) else value
    if not isinstance(items, list) or not all(isinstance(x, str) for x in items):
        raise ValueError(f"{field} must be a string or list of strings")
    items = [x.strip() for x in items]
    if any(not x for x in items):
        raise ValueError(f"{field} contains an empty value")
    return list(dict.fromkeys(items))


def choice(options, key, values, default):
    value = options.get(key)
    if value is None:
        return default
    if not isinstance(value, str) or value not in values:
        raise ValueError(f"invalid {key}; expected one of {', '.join(sorted(values))}")
    return value


def expand_path(value):
    """Turn unavailable named homes into the helper's ordinary input error."""
    try:
        return Path(value).expanduser()
    except RuntimeError as exc:
        raise ValueError("cannot resolve user home in path") from exc


def safe_output(path):
    """Reject existing destinations and symlink traversal before any write."""
    path = Path(os.path.abspath(expand_path(path)))
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("output path traverses a symlink")
    if path.exists():
        raise ValueError(
            "output already exists; stage an authorized revision separately"
        )
    return path


def normalize(options):
    """Validate supplied preferences without inventing rendering decisions."""
    if not isinstance(options, dict) or set(options) - KEYS:
        raise ValueError(
            "request must be an object containing only documented option keys"
        )
    formats = split_list(options.get("format"), "format")
    if not set(formats) <= FORMATS:
        raise ValueError("unsupported format; expected pdf, html, docx, pptx or md")
    style = choice(options, "style", STYLES, None)
    result = {"format": formats, "style": style}
    result.update(selectors(options, style, split_list))
    for key in (*VISUALS, "cover_page"):
        yes, no = options.get(key), options.get("no_" + key)
        if any(x is not None and not isinstance(x, bool) for x in (yes, no)):
            raise ValueError(f"{key} switches must be booleans")
        if yes and no:
            raise ValueError(f"opposing {key} switches")
        if key == "cover_page":
            result[key] = True if yes else False if no else None
            continue
        result[key] = "emphasize" if yes else "exclude" if no else "auto"
    result.update(
        page_size=choice(options, "page_size", {"A4", "Letter"}, None),
        orientation=choice(options, "orientation", {"portrait", "landscape"}, None),
        aspect_ratio=choice(options, "aspect_ratio", {"16:9", "4:3"}, None),
        citations=choice(
            options, "citations", {"auto", "inline", "endnotes", "none"}, "auto"
        ),
    )
    for key in (
        "title",
        "theme",
        "audience",
        "language",
        "template",
        "output",
        "length",
    ):
        value = options.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{key} must be a nonempty string")
        result[key] = value.strip() if value else None
    length = result["length"] or "auto"
    if length not in {"auto", "brief", "standard", "detailed"}:
        raise ValueError(
            "length must be auto/brief/standard/detailed; use num_of_pages for counts"
        )
    result["length"] = length
    count = options.get("num_of_pages")
    if count is not None and (type(count) is not int or count < 1):
        raise ValueError("num_of_pages must be a positive integer or null")
    if count == 1 and result["cover_page"]:
        raise ValueError("a separate cover and body need at least two pages")
    result["num_of_pages"] = count
    result["color"] = split_list(options.get("color"), "color")
    if any(
        not re.fullmatch(r"(?:#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?|[a-zA-Z]+)", x)
        for x in result["color"]
    ):
        raise ValueError("colors must be named colors or #RGB/#RRGGBB")
    for key in ("input", "theme_source"):
        value = options.get(key)
        if value is None:
            value = []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or any(
            not isinstance(x, str) or not x.strip() for x in value
        ):
            raise ValueError(f"{key} must contain nonempty strings")
        result[key] = value
    for url in result["theme_source"]:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("theme_source requires an HTTP(S) URL without credentials")
    template = result["template"]
    if template:
        suffix = Path(template).suffix.lower().lstrip(".")
        if suffix not in FORMATS:
            raise ValueError("unsupported template format")
    validate_combinations(result)
    return result


def validate_combinations(result):
    """Check every constraint whose relevant preferences are known."""
    style, formats = result["style"], result["format"]
    if style is not None:
        if ("docx" in formats and style == "presentation") or (
            "pptx" in formats and style != "presentation"
        ):
            raise ValueError(
                "incompatible style/formats; DOCX needs a document style; "
                "PPTX needs presentation"
            )
        if style != "presentation" and result["notes"] == "emphasize":
            raise ValueError("speaker notes require presentation style")
        geometry = (
            ("page_size", "orientation")
            if style == "presentation"
            else ("aspect_ratio",)
        )
        if any(result[key] is not None for key in geometry):
            raise ValueError(
                "page options require a document style; "
                "aspect ratio requires presentation"
            )
        suffix = Path(result["template"] or "").suffix.lower()
        if (suffix == ".docx" and style == "presentation") or (
            suffix == ".pptx" and style != "presentation"
        ):
            raise ValueError("native template conflicts with style")
    if {"docx", "pptx"} <= set(formats):
        raise ValueError("DOCX and PPTX require separate requests")
    if result["num_of_pages"] is not None and formats == ["md"]:
        raise ValueError("page count requires PDF, HTML print, DOCX or PPTX output")


def resolve(options, cwd=None, *, selections=None, now=None):
    """Fill unspecified preferences from host choices, then validate outputs."""
    preferences = normalize(options)
    selections = {} if selections is None else selections
    if not isinstance(selections, dict):
        raise ValueError("selections must be an object")
    effective = dict(selections)
    # Only explicit user intent can enable a standalone cover.
    effective.pop("cover_page", None)
    effective.pop("no_cover_page", None)
    normalize(effective)
    effective["cover_page"] = bool(preferences["cover_page"])
    effective["no_cover_page"] = not effective["cover_page"]
    for key, value in options.items():
        if (
            value is not None
            and value != []
            and key not in (*VISUALS, "cover_page")
            and not key.startswith("no_")
        ):
            # 'auto' expresses no preference, not a forced host choice.
            if key not in {"length", "citations"} or preferences[key] != "auto":
                effective[key] = value
    for key in VISUALS:
        if preferences[key] != "auto":
            effective.pop(key, None)
            effective.pop("no_" + key, None)
            effective[key if preferences[key] == "emphasize" else "no_" + key] = True
    result = normalize(effective)
    cwd = Path(cwd or Path.cwd()).absolute()
    apply_profile(result, VISUALS, cwd, now)
    required = ["style", "format"]
    if result["style"] == "presentation":
        required.append("aspect_ratio")
    elif result["style"] is not None and set(result["format"]) - {"md"}:
        required.extend(("page_size", "orientation"))
    missing = [key for key in required if not result[key]]
    if missing:
        raise ValueError("agent must select before authoring: " + ", ".join(missing))
    formats = result["format"]
    template = result["template"]
    slug = (
        re.sub(r"[^\w-]+", "-", result["title"] or "document", flags=re.UNICODE).strip(
            "-_"
        )[:80]
        or "document"
    )
    raw_output = result["output"] or slug
    output = expand_path(raw_output)
    if not output.is_absolute():
        output = cwd / output
    if output.is_dir() or raw_output.endswith(("/", os.sep)):
        output = output / slug
    if output.suffix:
        if len(formats) != 1 or output.suffix != "." + formats[0]:
            raise ValueError("output extension must match the single requested format")
        outputs = {formats[0]: safe_output(output)}
    else:
        outputs = {
            fmt: safe_output(output.parent / (output.name + "." + fmt))
            for fmt in formats
        }
    sources = []
    for value in [*result["input"], *([template] if template else [])]:
        if urlsplit(value).scheme in {"http", "https"}:
            continue
        path = expand_path(value)
        sources.append((path if path.is_absolute() else cwd / path).resolve())
    if any(path.resolve() in sources for path in outputs.values()):
        raise ValueError("output collides with an input or template")
    result["outputs"] = {key: str(value) for key, value in outputs.items()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "request", type=Path, help="JSON options extracted by the host agent"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--normalize-only", action="store_true", help="Keep unspecified preferences"
    )
    mode.add_argument(
        "--selections", type=Path, help="JSON agent choices for unspecified preferences"
    )
    args = parser.parse_args()
    try:
        options = json.loads(args.request.read_text())
        selections = (
            json.loads(args.selections.read_text()) if args.selections else None
        )
        result = (
            normalize(options)
            if args.normalize_only
            else resolve(options, selections=selections)
        )
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as exc:
        print(f"Invalid request: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
