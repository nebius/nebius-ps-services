"""Bounded read-only boundary checks; success is not privacy certification.

``check(request)`` returns only a schema identifier, a boolean and redacted
code/location findings. It never returns filenames, input values or exceptions.
Inputs must remain quiescent throughout inspection. No publication is performed.
"""

from __future__ import annotations

import lzma
import tarfile
import zipfile
import zlib

from ._common import Budget, Denied, bounded_request, require
from ._comparison import inspect_environment, inspect_mirror
from ._git import inspect_git
from ._inventory import inspect_inventory
from ._scan import Scanner

_FIELDS = {
    "scan": (
        {"root", "mode"},
        {"limits", "private_identifiers", "application_allowlist", "mirror_files", "rights_review"},
    ),
    "git": ({"root", "refs"}, {"limits", "private_identifiers", "rights_review"}),
    "mirror": ({"root", "files"}, {"limits"}),
    "environment": ({"binding"}, set()),
    "inventory": ({"catalog", "component_ids", "acceptance_ids"}, set()),
}


def denied_report(error):
    return {
        "schema": "aep/boundary-report-v1",
        "ok": False,
        "findings": [{"code": error.code, "location": error.location}],
    }


def check(request):
    """Inspect one strict aep/boundary-request-v1 request without input mutation."""
    try:
        bounded_request(request)
        require(isinstance(request, dict) and request.get("schema") == "aep/boundary-request-v1")
        operation = request.get("operation")
        require(isinstance(operation, str) and operation in _FIELDS)
        required, optional = _FIELDS[operation]
        required = required | {"schema", "operation"}
        require(required <= set(request) <= required | optional)
        if "root" in request:
            require(
                isinstance(request["root"], str)
                and request["root"]
                and "\x00" not in request["root"]
            )
        budget = Budget.create(request.get("limits"))
    except Denied as error:
        return denied_report(error)
    except (TypeError, ValueError, RecursionError):
        return denied_report(Denied("REQUEST"))
    try:
        if operation == "scan":
            Scanner(request, budget).run(request["root"])
        elif operation == "git":
            inspect_git(request, budget)
        elif operation == "mirror":
            inspect_mirror(request, budget)
        elif operation == "environment":
            inspect_environment(request["binding"])
        else:
            inspect_inventory(request)
    except Denied as error:
        return denied_report(error)
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        EOFError,
        RuntimeError,
        tarfile.TarError,
        zipfile.BadZipFile,
        zlib.error,
        lzma.LZMAError,
    ):
        code = {"environment": "ENVIRONMENT", "inventory": "INVENTORY"}.get(
            operation, "UNINSPECTABLE"
        )
        return denied_report(Denied(code, operation))
    return {"schema": "aep/boundary-report-v1", "ok": True, "findings": []}


__all__ = ["check"]
