#!/usr/bin/env python3
"""Materialize the release catalog; --check compares exact bytes without writes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check packaged catalog bytes")
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[2]
    source = project / "docs/contracts/agent-templates.json"
    output = project / "src/ai_support/data/agent-templates.json"
    expected = source.read_bytes()
    catalog = json.loads(expected)
    if not isinstance(catalog, dict) or not isinstance(catalog.get("profiles"), list):
        raise ValueError("Invalid source catalog")
    if args.check:
        if not output.is_file() or output.read_bytes() != expected:
            print("Packaged catalog is stale; run tools/specialist-contracts/generate.py")
            return 1
    else:
        output.write_bytes(expected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
