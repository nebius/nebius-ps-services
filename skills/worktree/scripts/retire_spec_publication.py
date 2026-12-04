#!/usr/bin/env python3
"""Explicitly retire one proven migrated specification-publication binding."""

import argparse
import json
from pathlib import Path

from workflow_publication import retire_migrated_binding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--expected-binding-sha256", required=True)
    parser.add_argument("--expected-migration-receipt-sha256", required=True)
    args = parser.parse_args()
    try:
        result = retire_migrated_binding(
            args.project, expected_binding_sha256=args.expected_binding_sha256,
            expected_migration_receipt_sha256=args.expected_migration_receipt_sha256,
        )
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "blocked", "code": getattr(error, "code", "OWNERSHIP_INVALID"),
                          "error": str(error)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
