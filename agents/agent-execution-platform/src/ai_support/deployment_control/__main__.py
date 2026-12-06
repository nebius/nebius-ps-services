"""Protected local operator entry point; no runtime listener or identity API."""

import argparse
import json
import sys

from ai_support.contracts import strict_json

from .inputs import MAX_CERTIFICATE_BYTES, MAX_COMMAND_BYTES, protected_read
from .registry import operate


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Register or revoke a private lifecycle certificate identity."
    )
    parser.add_argument("action", choices=("register", "revoke"))
    parser.add_argument(
        "--binding-file",
        required=True,
        help="Protected application DomainDatabaseBinding JSON file",
    )
    parser.add_argument(
        "--database-file", required=True, help="Protected migration connection string file"
    )
    parser.add_argument("--command-file", required=True, help="Protected closed command JSON file")
    parser.add_argument(
        "--certificate-file", help="Protected single client leaf PEM (register only)"
    )
    args = parser.parse_args(argv)
    try:
        if (args.action == "register") != bool(args.certificate_file):
            raise ValueError("Invalid certificate argument")
        binding = strict_json(protected_read(args.binding_file, 16384), max_bytes=16384)
        url = protected_read(args.database_file, 16384).decode("utf-8")
        raw = protected_read(args.command_file, MAX_COMMAND_BYTES)
        certificate = (
            protected_read(args.certificate_file, MAX_CERTIFICATE_BYTES)
            if args.certificate_file
            else None
        )
        receipt = operate(binding, url, args.action, raw, certificate)
        print(json.dumps(receipt, sort_keys=True, separators=(",", ":")))
        return 0
    except (ValueError, TypeError, UnicodeError):
        print("Lifecycle command rejected.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
