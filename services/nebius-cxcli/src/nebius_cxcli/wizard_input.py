"""Literal string lists and safe validation errors for shared wizard input."""

from __future__ import annotations

from typing import Any

import yaml


def validate_text(raw: str) -> None:
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in raw):
        raise ValueError("Control characters are not accepted. Type a value; use q/qq to navigate.")


def _validate_collection_text(value: object) -> None:
    pending = [value]
    seen = set()
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            # Escaped text whitespace is valid structured data, including multiline values.
            validate_text(item.translate(str.maketrans("", "", "\n\r\t")))
        elif isinstance(item, (dict, list)) and id(item) not in seen:
            seen.add(id(item))
            pending.extend(item)
            if isinstance(item, dict):
                pending.extend(item.values())


def parse_collection(raw: str, *, kind: str | None, string_sequence: bool) -> object:
    validate_text(raw)
    if string_sequence and not raw.lstrip().startswith(("[", "{")):
        values = [item.strip() for item in raw.split(",")]
        if not values or any(not item for item in values):
            raise ValueError("Expected a comma-separated list of strings.")
        return values
    try:
        parsed = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ValueError(
            "Invalid YAML/JSON value. Check brackets, quotes and collection syntax."
        ) from exc
    _validate_collection_text(parsed)
    if kind == "sequence":
        if isinstance(parsed, list):
            if string_sequence:
                if not all(isinstance(item, str) for item in parsed):
                    raise ValueError("Expected a comma-separated list of strings.")
                for item in parsed:
                    validate_text(item)
            return parsed
        if string_sequence:
            raise ValueError("Expected a comma-separated list of strings.")
        raise ValueError("Expected a YAML/JSON list value.")
    if kind == "mapping" and not isinstance(parsed, dict):
        raise ValueError("Expected a YAML/JSON mapping value.")
    return parsed


def discard_unfinished_wizard_entries(component: Any, in_progress: dict[str, str]) -> None:
    """Remove a node group or subnet the user quit while still filling in.

    Such an entry has only some of its fields. Saved as it is, the next wizard run
    would refuse its name as "already exists" and could never complete it.
    """
    inputs = component.get("inputs") if isinstance(component, dict) else None
    if not isinstance(inputs, dict):
        return
    for collection, key in list(in_progress.items()):
        entries = inputs.get(collection)
        if isinstance(entries, dict):
            entries.pop(key, None)
        if collection == "node_groups" and isinstance(inputs.get("gpu_clusters"), dict):
            inputs["gpu_clusters"].pop(key, None)
            if not inputs["gpu_clusters"]:
                inputs.pop("gpu_clusters", None)
    in_progress.clear()
