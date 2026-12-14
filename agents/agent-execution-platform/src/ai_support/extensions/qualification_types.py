"""Closed private instruction qualification observations; never runtime authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from ai_support.contracts import canonical_json

QUALIFICATION_SCOPE = "instruction-only-content-qualification"
QUALIFICATION_RESPONSE_BYTES = 16384
QUALIFICATION_REPORT_BYTES = 2097152
_DIGEST = re.compile(r"[a-f0-9]{64}")
_PATH = re.compile(r"[A-Za-z0-9_./-]{1,512}")


@dataclass(frozen=True, slots=True, repr=False)
class QualificationObservation:
    summary: dict | None = None
    code: str | None = None
    local_quiescent: bool = False


def check_qualification_summary(value, manifest_digest, carrier_digest) -> bool:
    """Check closed shape, exact identities and complete projection consistency.

    This validates an observation, not its provenance. Admission and settlement
    additionally bind the original claim and independently inspected carrier.
    """
    if type(value) is not dict or set(value) != {
        "manifest_digest",
        "carrier_digest",
        "inventory_digest",
        "order_digest",
        "file_count",
        "skill_count",
        "scope",
        "qualified_for_runtime",
        "profile",
        "files",
        "skill_order",
    }:
        return False
    if not (
        value["manifest_digest"] == manifest_digest
        and value["carrier_digest"] == carrier_digest
        and all(
            type(value[key]) is str and _DIGEST.fullmatch(value[key]) is not None
            for key in ("manifest_digest", "carrier_digest", "inventory_digest", "order_digest")
        )
        and all(
            type(value[key]) is int and 1 <= value[key] <= 500
            for key in ("file_count", "skill_count")
        )
        and value["scope"] == QUALIFICATION_SCOPE
        and value["qualified_for_runtime"] is False
        and value["profile"] == "instruction-only-v1"
        and type(value["files"]) is list
        and len(value["files"]) == value["file_count"]
        and type(value["skill_order"]) is list
        and len(value["skill_order"]) == value["skill_count"]
    ):
        return False
    paths, identities, total = [], set(), 0
    for row in value["files"]:
        if type(row) is not dict or set(row) != {"path", "skill_id", "sha256", "size"}:
            return False
        if not (
            type(row["path"]) is str
            and _PATH.fullmatch(row["path"]) is not None
            and row["path"].endswith((".md", ".txt"))
            and len(row["path"].split("/")) <= 16
            and all(part not in {"", ".", ".."} for part in row["path"].split("/"))
            and type(row["skill_id"]) is str
            and 1 <= len(row["skill_id"]) <= 512
            and type(row["sha256"]) is str
            and _DIGEST.fullmatch(row["sha256"]) is not None
            and type(row["size"]) is int
            and 0 <= row["size"] <= 1024**2
        ):
            return False
        paths.append(row["path"])
        identities.add(row["skill_id"])
        total += row["size"]
    order = value["skill_order"]
    if not (
        paths == sorted(paths)
        and len(set(path.casefold() for path in paths)) == len(paths)
        and total <= 16 * 1024**2
        and all(type(identity) is str and 1 <= len(identity) <= 512 for identity in order)
        and len(set(order)) == len(order)
        and set(order) == identities
    ):
        return False
    try:
        return (
            hashlib.sha256(canonical_json(value["files"])).hexdigest() == value["inventory_digest"]
            and hashlib.sha256(canonical_json(order)).hexdigest() == value["order_digest"]
            and len(canonical_json(value)) <= QUALIFICATION_REPORT_BYTES
        )
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return False
