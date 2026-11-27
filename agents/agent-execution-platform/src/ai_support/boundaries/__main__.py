"""JSON-only CLI errors, including malformed or unsafe request paths."""

import json
import sys

from . import check, denied_report
from ._common import REQUEST_BYTES, Budget, Denied, json_object, opened, read_file


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if arguments in (["--help"], ["-h"]):
        print(
            "usage: python -m ai_support.boundaries --request REQUEST.json\n"
            "Read-only local boundary checks; success is not privacy certification.\n"
            "Operations: scan, git, mirror, environment, inventory.\n"
            "Inputs must be local and quiescent. No extraction or publication.\n"
            "Archives: ZIP (stored, deflate, bzip2); TAR (plain, gzip, bzip2, bounded XZ).\n"
            "TAR requires complete zero padding; bzip2 and XZ require a single stream.\n"
            "Unsupported formats, unsafe paths and exceeded limits fail closed.\n"
            "Requires POSIX descriptor-relative file access and local Git for history."
        )
        return 0
    if len(arguments) != 2 or arguments[0] != "--request":
        result = denied_report(Denied("REQUEST"))
    else:
        try:
            budget = Budget({"max_bytes": REQUEST_BYTES, "max_members": 1, "max_depth": 1})
            with opened(arguments[1], location="request") as (descriptor, info):
                content = read_file(descriptor, info, budget, "request")
            result = check(json_object(content))
        except Denied as error:
            result = denied_report(
                error if error.code == "BOUNDARY_UNSAFE_PATH" else Denied("REQUEST")
            )
        except (OSError, ValueError, TypeError, RecursionError):
            result = denied_report(Denied("REQUEST"))
    print(json.dumps(result, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
