"""Deterministic structural units from captured document bytes, without resource I/O."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import PurePosixPath

import yaml

from aep_design_validation import snapshot
from aep_design_validation.snapshot import InvalidInput, reject_constant, unique_object

MAX_YAML_NODES = 100_000
MAX_YAML_DEPTH = 64


class _UniqueSafeLoader(yaml.SafeLoader):
    """Keep mapping identity exact instead of coercing or flattening keys."""

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise InvalidInput("Expected a YAML mapping")
        result = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise InvalidInput("YAML merge keys are not structural document values")
            key = self.construct_object(key_node, deep=deep)
            if type(key) is not str:
                raise InvalidInput("YAML mapping keys must be strings")
            if key in result:
                raise InvalidInput("Duplicate YAML mapping key")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def _unit(locator: str, kind: str, data: bytes) -> dict:
    return {"locator": locator, "kind": kind, "sha256": hashlib.sha256(data).hexdigest()}


def _canonical(value) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _structured_units(value, *, yaml_document=False) -> list[dict]:
    units = []
    pending = [("", value, frozenset())]
    visited = 0
    while pending:
        locator, current, ancestors = pending.pop()
        visited += 1
        if yaml_document and (visited > MAX_YAML_NODES or len(ancestors) > MAX_YAML_DEPTH):
            raise InvalidInput("YAML expanded structural inventory exceeds its finite budget")
        if type(current) in (dict, list):
            if id(current) in ancestors:
                raise InvalidInput("Cyclic YAML document")
            descendants = ancestors | {id(current)}
            if type(current) is dict:
                if any(type(key) is not str for key in current):
                    raise InvalidInput("Document mapping keys must be strings")
                for key in current:
                    key.encode("utf-8", errors="strict")
                children = [
                    (key.replace("~", "~0").replace("/", "~1"), current[key])
                    for key in sorted(current)
                ]
                kind = "object"
            else:
                children = [(str(index), item) for index, item in enumerate(current)]
                kind = "array"
            if not children:
                units.append(_unit(locator, kind, _canonical(current)))
            pending.extend(
                (locator + "/" + token, child, descendants) for token, child in reversed(children)
            )
        elif current is None or type(current) in (str, bool, int, float):
            units.append(_unit(locator, "scalar", _canonical(current)))
        else:
            raise InvalidInput("Document contains a value outside the JSON data model")
    return units


def _csv_units(text: str) -> list[dict]:
    rows = csv.reader(io.StringIO(text, newline=""), strict=True)
    header = next(rows, None)
    if not header or any(not value for value in header) or len(header) != len(set(header)):
        raise InvalidInput("CSV requires unique nonempty headers")
    units = [_unit("/header", "header", _canonical(header))]
    for index, row in enumerate(rows):
        if len(row) != len(header):
            raise InvalidInput("CSV row length differs from its header")
        units.append(_unit(f"/rows/{index}", "row", _canonical(row)))
    return units


def document_units(name: str, data: bytes) -> list[dict]:
    """Return every structural leaf/block, retaining exact locations and value hashes.

    Mapping keys are traversed in sorted order; arrays and CSV rows retain their
    original order. YAML accepts one JSON-compatible safe document, rejecting
    merge keys, cycles and typed values that canonical JSON cannot represent.
    Markdown block boundaries and anchors belong exclusively to ``snapshot``.
    """
    if type(name) is not str or type(data) is not bytes:
        raise InvalidInput("Document name and data must be concrete str and bytes")
    if not data:
        return [_unit("$file", "empty", data)]
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in {".json", ".yaml", ".yml", ".csv", ".md", ".markdown"}:
        return [_unit("$file", "opaque", data)]
    try:
        text = data.decode("utf-8", errors="strict")
        if suffix == ".json":
            value = json.loads(
                text, object_pairs_hook=unique_object, parse_constant=reject_constant
            )
            return _structured_units(value)
        if suffix in {".yaml", ".yml"}:
            if not text.strip():
                return _structured_units(None)
            loader = _UniqueSafeLoader(text)
            try:
                value = loader.get_single_data()
            finally:
                loader.dispose()
            return _structured_units(value, yaml_document=True)
        if suffix == ".csv":
            return _csv_units(text)
        blocks = snapshot.markdown_blocks(text)
        if not blocks:
            return [_unit("$file", "empty", data)]
        return [
            _unit(
                f"#{block['anchor']}/block-{block['ordinal']}",
                block["kind"],
                block["text"].encode("utf-8"),
            )
            for block in blocks
        ]
    except InvalidInput:
        raise
    except (ValueError, TypeError, RecursionError, yaml.YAMLError, csv.Error) as error:
        raise InvalidInput("Invalid structural document: " + name) from error
