"""Canonical wire contracts; validation never coerces input values."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import rfc8785
from jsonschema import Draft202012Validator, FormatChecker, ValidationError

DATA = Path(__file__).parent / "data"


def canonical_json(value: Any) -> bytes:
    try:
        return rfc8785.dumps(value)
    except (ValueError, TypeError, UnicodeError) as exc:
        raise ValueError("Unsupported canonical JSON") from exc


def strict_json(content: bytes, *, max_bytes: int = 1024 * 1024, max_nodes: int = 100000) -> Any:
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("Invalid JSON limit")
    if type(max_nodes) is not int or max_nodes < 1:
        raise ValueError("Invalid JSON structure limit")
    if len(content) > max_bytes:
        raise ValueError("JSON exceeds limit")

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON member")
            result[key] = value
        return result

    def constant(_):
        raise ValueError("Nonfinite JSON")

    value = json.loads(
        content.decode("utf-8", errors="strict"), object_pairs_hook=pairs, parse_constant=constant
    )
    pending = [(value, 0)]
    count = 0
    while pending:
        item, depth = pending.pop()
        count += 1
        if depth > 32 or count > max_nodes:
            raise ValueError("JSON structure exceeds limit")
        if isinstance(item, dict):
            pending.extend((v, depth + 1) for v in item.values())
        elif isinstance(item, list):
            pending.extend((v, depth + 1) for v in item)
    canonical_json(value)
    return value


class ContractRegistry:
    def __init__(self, contracts_dir: str | Path = DATA):
        root = Path(contracts_dir)
        path = root / "schemas" / "domain.schema.json"
        self.schema = json.loads(path.read_text())
        self._validators: dict[str, Draft202012Validator] = {}

    def validate(self, definition_name: str, value: Any) -> Any:
        if definition_name not in self.schema["$defs"]:
            raise ValueError("Unknown contract")
        canonical_json(value)
        if definition_name not in self._validators:
            self._validators[definition_name] = Draft202012Validator(
                {**self.schema, "$ref": "#/$defs/" + definition_name},
                format_checker=FormatChecker(),
            )
        try:
            self._validators[definition_name].validate(value)
        except ValidationError as exc:
            raise ValueError("Contract rejected") from exc
        if definition_name == "RunCreate":
            selections = value.get("repositories", [])
            identifiers = [item["repository_id"] for item in selections]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("Duplicate repository selection")
        if definition_name in {"RepositoryManifest", "RepositoryManifestEntry"}:
            entries = value["entries"] if definition_name == "RepositoryManifest" else [value]
            identifiers = [entry["selection"]["repository_id"] for entry in entries]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("Duplicate manifest repository")
            for entry in entries:
                selection = entry["selection"]
                if entry["base_commit"] != selection["expected_base_commit"] or (
                    selection["mode"] == "propose_changes"
                    and entry["target_commit"] != selection["expected_target_commit"]
                ):
                    raise ValueError("Repository expectation mismatch")
        return value
