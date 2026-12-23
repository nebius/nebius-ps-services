"""Bounded ASA declarations, never authenticated configuration or Run authority."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from ai_support.configuration_admission import _timestamp
from ai_support.configuration_native_resources import _payload, _scalars, _validate
from ai_support.contracts import ContractRegistry, canonical_json

MAX_SELECTIONS = 100


@dataclass(frozen=True, slots=True, repr=False)
class AsaExecutionSelection:
    """Inert immutable declared bytes; parsing authenticates no producer."""

    selection_bytes: bytes
    selection_digest: str
    tenant_id: str
    application_project_id: str
    deployment_id: str
    environment_id: str


def _require(value):
    if not value:
        raise ValueError("asa_selection_rejected")


def _selection_scalars(value):
    # The complete schema has already checked each numeric position. Explicit
    # model temperatures retain their finite fractional domain; integer fields
    # remain strict, safe-range integers through that schema and _scalars.
    pending = [value]
    while pending:
        item = pending.pop()
        if type(item) is dict:
            pending.extend(item.keys())
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)
        elif type(item) is float:
            _require(math.isfinite(item))
        else:
            _scalars(item)


def _bindings(value):
    rows = value["model_bindings"]
    slots = {row["slot_id"]: row for row in rows}
    _require(len(slots) == len(rows))
    for role in ("root", "reviewer", "verifier"):
        _require(sum(row["role"] == role for row in rows) == 1)
    root = next(row for row in rows if row["role"] == "root")
    _require(root["agent_definition_id"] == value["agent_definition_id"])
    _require(root["agent_revision"] == value["agent_revision"])
    for row in rows:
        if row["role"] == "root":
            _require(row["parent_slot_id"] is None)
        else:
            _require(row["parent_slot_id"] in slots)
        visited = set()
        current = row["slot_id"]
        while current is not None:
            _require(current not in visited and current in slots)
            visited.add(current)
            current = slots[current]["parent_slot_id"]


def _parse(raw_payload, *, expected_environment_id, schema):
    try:
        _require(type(expected_environment_id) is str)
        _scalars(expected_environment_id)
        profile = _payload(raw_payload, schema)
        rows = profile["spec"].get("asa_execution_selections", [])
        _require(type(rows) is list and len(rows) <= MAX_SELECTIONS)
        seen, result = set(), []
        for row in rows:
            _validate("AsaExecutionSelection", row, schema)
            _selection_scalars(row)
            _timestamp(row["expires_at"])
            _require(row["deployment_id"] == profile["metadata"]["name"])
            _require(row["environment_id"] == expected_environment_id)
            scope = row["tenant_id"], row["application_project_id"]
            _require(scope not in seen)
            seen.add(scope)
            _bindings(row)
            raw = canonical_json(row)
            result.append(
                AsaExecutionSelection(
                    raw,
                    hashlib.sha256(raw).hexdigest(),
                    *scope,
                    row["deployment_id"],
                    row["environment_id"],
                )
            )
        return tuple(result)
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError, OverflowError):
        raise ValueError("asa_selection_rejected") from None


def parse_asa_execution_selections(*, raw_payload: bytes, expected_environment_id: str):
    """Validate all entries of one complete canonical profile; return inert data."""
    return _parse(
        raw_payload,
        expected_environment_id=expected_environment_id,
        schema=ContractRegistry().schema,
    )
