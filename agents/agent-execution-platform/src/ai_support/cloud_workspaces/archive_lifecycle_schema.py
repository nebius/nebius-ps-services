"""Reverse only the checked source-defined Archive delta in a comparison copy."""

import copy
import hashlib

from ai_support.cloud_workspaces.archive_lifecycle_migration import (
    ARCHIVE_FUNCTION_BODIES,
    PREDECESSOR_FUNCTION_BODIES,
)


def _require(value):
    if not value:
        raise ValueError("workspace_archive_catalog")


def predecessor_projection(catalog):
    """No SQL, mutation of the observation, learned baseline, or extra-object filter."""
    result = copy.deepcopy(catalog)
    table = result["tables"]["aep.workspace_suspensions"]
    _require(table["columns"][-1] == ("target_state", "text", True, "", "", False, None, True))
    table["columns"].pop()
    constraints = {row[0]: row for row in table["constraints"]}
    check = constraints.pop("workspace_suspension_target_state", None)
    _require(
        check
        == (
            "workspace_suspension_target_state",
            "c",
            "CHECK ((target_state = ANY (ARRAY['suspended'::text, 'archived'::text])))",
            True,
            True,
            False,
            False,
            False,
            True,
            0,
            True,
            False,
        )
    )
    not_null = constraints.pop("workspace_suspensions_target_state_not_null", None)
    original = constraints.get("workspace_suspensions_record_not_null")
    _require(
        original is not None
        and not_null
        == (
            "workspace_suspensions_target_state_not_null",
            "n",
            "NOT NULL target_state",
            *original[3:],
        )
    )
    # The fixed M71 digest authenticates original and every untouched constraint.
    table["constraints"] = sorted(constraints.values())
    prior = dict(PREDECESSOR_FUNCTION_BODIES)
    replacements = {
        signature.removeprefix("aep.").removesuffix("()"): (
            hashlib.sha256(body.encode()).hexdigest(),
            hashlib.sha256(prior[signature].encode()).hexdigest(),
        )
        for signature, body in ARCHIVE_FUNCTION_BODIES
    }
    changed = set()
    functions = []
    for row in result["functions"]:
        if row[0] in replacements and row[1] == "":
            current, previous = replacements[row[0]]
            _require(row[2] == current and row[0] not in changed)
            changed.add(row[0])
            row = (*row[:2], previous, *row[3:])
        functions.append(row)
    _require(changed == set(replacements))
    result["functions"] = functions
    return result
