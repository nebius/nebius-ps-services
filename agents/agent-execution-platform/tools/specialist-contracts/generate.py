#!/usr/bin/env python3
"""Materialize agent catalog sources; --check compares exact bytes without writes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

SOURCES = {
    "agent-templates.json": ("profiles", "templates"),
    "capabilities.json": ("skills", "server_families", "tool_profiles"),
    "support-agent-skills/catalog.json": ("roles",),
}


def generate(project: Path, *, check: bool = False) -> int:
    # Read and validate every input before creating directories or replacing any output.
    expected = {}
    for name, fields in SOURCES.items():
        content = (project / "docs/contracts" / name).read_bytes()
        catalog = json.loads(content)
        if (
            not isinstance(catalog, dict)
            or type(catalog.get("schema_version")) is not int
            or catalog["schema_version"] < 1
            or any(
                not isinstance(catalog.get(field), list)
                or any(not isinstance(row, dict) for row in catalog[field])
                for field in fields
            )
        ):
            raise ValueError(f"Invalid source catalog: {name}")
        expected[name] = content
    stale = []
    for name, content in expected.items():
        output = project / "src/ai_support/data" / name
        if output.is_file() and output.read_bytes() == content:
            continue
        if check:
            stale.append(name)
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(content)
    if stale:
        print("Packaged catalogs are stale; run tools/specialist-contracts/generate.py")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check all packaged catalog bytes")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    return generate(project, check=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
