"""Private selected-model content checks, without retrieval or runtime authority."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from urllib.parse import unquote

from jsonschema import Draft202012Validator, SchemaError, ValidationError
from referencing import Registry
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from ai_support.configuration_references import ConfigurationReferences
from ai_support.contracts import canonical_json, strict_json

_BLOB_LIMIT = 1024 * 1024
_TOTAL_LIMIT = 16 * _BLOB_LIMIT
_NODE_LIMIT = 100000
_DIALECT = "https://json-schema.org/draft/2020-12/schema"
_SCHEMA_MAPS = frozenset({"$defs", "properties", "patternProperties", "dependentSchemas"})
_SCHEMA_LISTS = frozenset({"allOf", "anyOf", "oneOf", "prefixItems"})
_SCHEMA_SINGLE = frozenset(
    {
        "not",
        "if",
        "then",
        "else",
        "items",
        "contains",
        "additionalProperties",
        "propertyNames",
        "unevaluatedItems",
        "unevaluatedProperties",
        "contentSchema",
    }
)
_KEYWORDS = (
    _SCHEMA_MAPS
    | _SCHEMA_LISTS
    | _SCHEMA_SINGLE
    | frozenset(
        {
            "$schema",
            "$ref",
            "$comment",
            "type",
            "enum",
            "const",
            "multipleOf",
            "maximum",
            "exclusiveMaximum",
            "minimum",
            "exclusiveMinimum",
            "maxLength",
            "minLength",
            "pattern",
            "maxItems",
            "minItems",
            "uniqueItems",
            "maxContains",
            "minContains",
            "maxProperties",
            "minProperties",
            "required",
            "dependentRequired",
            "format",
            "title",
            "description",
            "default",
            "deprecated",
            "readOnly",
            "writeOnly",
            "examples",
            "contentEncoding",
            "contentMediaType",
        }
    )
)


@dataclass(frozen=True, slots=True, repr=False)
class ConfigurationModelArtifacts:
    """Bounded immutable bytes and all consuming edges, never an execution grant."""

    artifacts: tuple[tuple[str, bytes, str], ...]
    wire_references: tuple[tuple[str, str, str, str], ...]
    runtime_lock_bytes: bytes
    runtime_lock_sha256: str
    runner_artifact: tuple[str, str] | None
    scope: str = "authenticated-selected-model-artifact-content"
    qualified_for_runtime: bool = False


def _snapshot_model_artifacts(value: object) -> dict[str, bytes]:
    """Inspect the complete concrete collection before copying or parsing content."""
    if type(value) is not dict or len(value) > 120:
        raise ValueError("configuration_model_artifacts_bytes")

    def inspect_items(capture):
        total = 0
        for count, (identity, content) in enumerate(value.items(), 1):
            if (
                count > 120
                or type(identity) is not str
                or not 0 < len(identity) <= 512
                or "\x00" in identity
                or type(content) is not bytes
                or not 0 < len(content) <= _BLOB_LIMIT
            ):
                raise ValueError
            identity.encode("utf-8", errors="strict")
            total += len(content)
            if total > _TOTAL_LIMIT:
                raise ValueError
            if capture is not None:
                capture[identity] = content

    try:
        inspect_items(None)
        # Bound attachment as well: a concurrent caller cannot replace checked
        # values or grow the mutable input between inspection and the snapshot.
        result: dict[str, bytes] = {}
        inspect_items(result)
    except (ValueError, UnicodeError, RuntimeError):
        raise ValueError("configuration_model_artifacts_bytes") from None
    return result


def _schema_object(root: object) -> None:
    """Validate the closed offline profile and the full containment/reference DAG."""
    if type(root) is not dict:
        raise ValueError
    nodes: dict[tuple[str, ...], object] = {}
    edges: dict[tuple[str, ...], list[tuple[str, ...]]] = {}
    pending: list[tuple[tuple[str, ...], dict | bool]] = [((), root)]
    references = []
    while pending:
        path, schema = pending.pop()
        if type(schema) not in (dict, bool):
            raise ValueError
        nodes[path] = schema
        edges[path] = []
        if type(schema) is bool:
            continue
        if schema.keys() - _KEYWORDS:
            raise ValueError
        if "$schema" in schema and (path or schema["$schema"] != _DIALECT):
            raise ValueError
        if "$ref" in schema:
            ref = schema["$ref"]
            if type(ref) is not str or not ref.startswith("#"):
                raise ValueError
            if re.search(r"%(?![0-9a-fA-F]{2})", ref):
                raise ValueError
            pointer = unquote(ref[1:], errors="strict")
            if pointer and not pointer.startswith("/"):
                raise ValueError
            tokens = pointer[1:].split("/") if pointer else []
            if any(re.search(r"~(?:[^01]|$)", token) for token in tokens):
                raise ValueError
            target = tuple(token.replace("~1", "/").replace("~0", "~") for token in tokens)
            references.append((path, target, ref))
        child_path: tuple[str, ...]
        for keyword in _SCHEMA_MAPS & schema.keys():
            mapping = schema[keyword]
            if type(mapping) is not dict:
                raise ValueError
            for key, child in mapping.items():
                child_path = (*path, keyword, key)
                pending.append((child_path, child))
                edges[path].append(child_path)
        for keyword in _SCHEMA_LISTS & schema.keys():
            children = schema[keyword]
            if type(children) is not list:
                raise ValueError
            for index, child in enumerate(children):
                child_path = (*path, keyword, str(index))
                pending.append((child_path, child))
                edges[path].append(child_path)
        for keyword in _SCHEMA_SINGLE & schema.keys():
            child_path = (*path, keyword)
            pending.append((child_path, schema[keyword]))
            edges[path].append(child_path)

    # The synthetic resource is private and fixed. Schema IDs, anchors, dynamic
    # resolution and retrieval callbacks are deliberately absent from this profile.
    base = "urn:aep:selected-model-schema"
    registry = Registry().with_resource(base, DRAFT202012.create_resource(root))
    resolver = registry.resolver(base)
    for path, target, ref in references:
        if target not in nodes or resolver.lookup(ref).contents is not nodes[target]:
            raise ValueError
        edges[path].append(target)
    state: dict[tuple[str, ...], int] = {}
    for start in nodes:
        stack = [(start, False)]
        while stack:
            path, exiting = stack.pop()
            if exiting:
                state[path] = 2
                continue
            if state.get(path) == 1:
                raise ValueError
            if state.get(path) == 2:
                continue
            state[path] = 1
            stack.append((path, True))
            stack.extend((child, False) for child in edges[path])
    Draft202012Validator.check_schema(root)


def _check_model_artifacts(
    *,
    artifacts: dict[str, bytes],
    raw_manifest: bytes,
    raw_registry: bytes,
    references: ConfigurationReferences,
    schema_snapshot,
    runtime_lock_bytes: bytes,
) -> ConfigurationModelArtifacts:
    """Consume only the facade's private snapshot and authenticated declarations."""
    try:
        return _checked_model_artifacts(
            artifacts, raw_manifest, raw_registry, references, schema_snapshot, runtime_lock_bytes
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        UnicodeError,
        SchemaError,
        ValidationError,
        Unresolvable,
    ):
        raise ValueError("configuration_model_artifacts_content") from None


def _checked_model_artifacts(
    artifacts, raw_manifest, raw_registry, references, schema_snapshot, runtime_lock_bytes
):
    if type(runtime_lock_bytes) is not bytes or not 0 < len(runtime_lock_bytes) <= _BLOB_LIMIT:
        raise ValueError
    lock_digest = hashlib.sha256(runtime_lock_bytes).hexdigest()
    rows = strict_json(raw_manifest)["artifacts"]
    manifest = {row["artifact_id"]: row for row in rows}
    wires = {
        row["wire_contract_id"]: row for row in strict_json(raw_registry)["model_wire_contracts"]
    }
    selected = sorted({wire for _, wire in references.model_references})
    runner = None
    if selected:
        runners = [row for row in rows if row["catalog_id"] == "image:aep-agent-runner"]
        if len(runners) != 1:
            raise ValueError
        runner = runners[0]
        if (
            any(
                runner[key] != expected
                for key, expected in (
                    ("kind", "image"),
                    ("origin", "first_party"),
                    ("transport", "oci"),
                    ("digest_kind", "oci_manifest"),
                    ("platforms", ["linux/amd64"]),
                )
            )
            or type(runner["digest"]) is not str
            or re.fullmatch(r"[a-f0-9]{64}", runner["digest"]) is None
        ):
            raise ValueError
    parsed = {}
    digests = {}
    roles: dict[str, tuple[str, str]] = {}
    observations = []
    nodes = 0

    def bind(wire_id, role, artifact_id, expected):
        nonlocal nodes
        category = "schema" if role in {"request_schema", "event_schema"} else role
        if artifact_id in roles and roles[artifact_id] != (category, expected):
            raise ValueError
        row = manifest[artifact_id]
        if row["kind"] != ("schema" if category == "schema" else "policy"):
            raise ValueError
        if row["digest_kind"] != "blob" or row["digest"] != expected:
            raise ValueError
        if role == "client_tool_manifest" and (
            row["catalog_id"] != "policy:aep-policy"
            or row["transport"] != "https"
            or artifact_id
            in {references.registry_artifact_id, wires[wire_id]["execution_policy_artifact_id"]}
        ):
            raise ValueError
        if artifact_id not in parsed:
            content = artifacts[artifact_id]
            digest = hashlib.sha256(content).hexdigest()
            if digest != expected:
                raise ValueError
            value = strict_json(content)
            if canonical_json(value) != content:
                raise ValueError
            pending = [value]
            while pending:
                item = pending.pop()
                nodes += 1
                if nodes > _NODE_LIMIT:
                    raise ValueError
                if type(item) is dict:
                    pending.extend(item.values())
                elif type(item) is list:
                    pending.extend(item)
            parsed[artifact_id], digests[artifact_id] = value, digest
            if category == "schema":
                _schema_object(value)
            elif category == "execution_policy":
                Draft202012Validator(
                    {**schema_snapshot[0], "$ref": "#/$defs/ModelExecutionPolicy"}
                ).validate(value)
                sdk = value["sdk_policy"]
                if any(
                    type(item) is not int
                    for item in (
                        value["sdk_max_retries"],
                        sdk["max_turns"],
                        sdk["client_max_retries"],
                        sdk["sdk_paid_retries"],
                    )
                ):
                    raise ValueError
                if (
                    value["provider_store"] is not False
                    or value["provider_background"] is not False
                ):
                    raise ValueError
            else:
                _tool_manifest(value)
        roles[artifact_id] = (category, expected)
        observations.append((wire_id, role, artifact_id, expected))
        return parsed[artifact_id]

    for wire_id in selected:
        wire = wires[wire_id]
        if wire["schema_dialect"] != "json-schema-2020-12":
            raise ValueError
        if any(type(value) is not int for key, value in wire.items() if key.startswith("max_")):
            raise ValueError
        for role in ("request_schema", "event_schema", "execution_policy"):
            value = bind(wire_id, role, wire[role + "_artifact_id"], wire[role + "_sha256"])
        if (
            runner is None
            or value["runtime_digest"] != wire["runtime_digest"]
            or value["runtime_digest"] != runner["digest"]
            or value["sdk_policy"]["dependency_closure_sha256"] != lock_digest
        ):
            raise ValueError
        bind(
            wire_id,
            "client_tool_manifest",
            value["client_tool_manifest_artifact_id"],
            value["client_tool_manifest_sha256"],
        )
    if artifacts.keys() != parsed.keys():
        raise ValueError
    return ConfigurationModelArtifacts(
        artifacts=tuple(
            (identity, artifacts[identity], digests[identity]) for identity in sorted(parsed)
        ),
        wire_references=tuple(sorted(observations)),
        runtime_lock_bytes=runtime_lock_bytes,
        runtime_lock_sha256=lock_digest,
        runner_artifact=(runner["artifact_id"], runner["digest"]) if runner is not None else None,
    )


def _tool_manifest(value):
    if type(value) is not list or len(value) > 128:
        raise ValueError
    names = set()
    for tool in value:
        if type(tool) is not dict or tool.keys() != {
            "type",
            "name",
            "description",
            "parameters",
            "strict",
        }:
            raise ValueError
        name, description = tool["name"], tool["description"]
        if (
            tool["type"] != "function"
            or type(name) is not str
            or not 0 < len(name) <= 64
            or name in names
            or type(description) is not str
            or len(description) > 4096
            or type(tool["strict"]) is not bool
        ):
            raise ValueError
        names.add(name)
        _schema_object(tool["parameters"])
