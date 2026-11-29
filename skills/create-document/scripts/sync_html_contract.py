#!/usr/bin/env python3
"""Maintainer-only sync/check of the bundled Design HTML contract."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Check parity without writing"
    )
    args = parser.parse_args()
    skill = Path(__file__).resolve().parents[1]
    source = skill.parent / "design/references/portable-html-design.md"
    target = skill / "references/portable-html-contract.md"
    if not source.is_file():
        parser.error("maintainer check requires the source catalog; runtime does not")
    data = source.read_bytes()
    if args.check:
        if not target.is_file() or target.read_bytes() != data:
            print("FAIL: bundled HTML contract differs from its source")
            return 1
        print("STATIC_PASS: bundled HTML contract matches source")
        return 0
    target.write_bytes(data)
    print("Updated bundled HTML contract from canonical source")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
