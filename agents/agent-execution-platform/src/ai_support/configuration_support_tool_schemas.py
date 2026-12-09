"""Authenticated selected tool-schema bytes, without retrieval or runtime authority."""

from __future__ import annotations

import hashlib
import re
import threading
from dataclasses import dataclass, field

from jsonschema import SchemaError
from referencing.exceptions import Unresolvable

from ai_support import _protected_key
from ai_support.configuration_model_artifacts import _schema_object
from ai_support.configuration_support_role_bindings import (
    _SupportRoleBinding,
    _SupportRoleBindings,
    _SupportToolArtifactReference,
)
from ai_support.contracts import canonical_json, strict_json

_PREFIX = "configuration_support_tool_schemas_"
_BLOB_BYTES = 1024 * 1024
_TOTAL_BYTES = 16 * _BLOB_BYTES
_ARTIFACTS = 200
_REFERENCES = 1500
_NODES = 100_000


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolSchema:
    artifact_id: str
    content_bytes: bytes
    sha256: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolSchemas:
    artifacts: tuple[_SupportToolSchema, ...]
    references: tuple[_SupportToolArtifactReference, ...]
    inspected_nodes: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _identity(value: object) -> str:
    if type(value) is not str or not 0 < len(value) <= 512 or "\x00" in value:
        raise ValueError(_PREFIX + "identity")
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_PREFIX + "identity") from None
    return value


def _snapshot_support_tool_schemas(
    value: object, cancel_event: threading.Event
) -> dict[str, bytes]:
    """Detach bounded concrete immutable bytes before any authenticating calls."""
    _protected_key.check_cancelled(cancel_event)
    if type(value) is not dict or len(value) > _ARTIFACTS:
        raise ValueError(_PREFIX + "bytes")
    result: dict[str, bytes] = {}
    total = 0
    try:
        for count, (identity, content) in enumerate(value.items(), 1):
            _protected_key.check_cancelled(cancel_event)
            _identity(identity)
            if (
                count > _ARTIFACTS
                or type(content) is not bytes
                or not 0 < len(content) <= _BLOB_BYTES
            ):
                raise ValueError(_PREFIX + "bytes")
            total += len(content)
            if total > _TOTAL_BYTES:
                raise ValueError(_PREFIX + "bytes")
            result[identity] = content
    except RuntimeError:
        # Concurrent dictionary size changes are invalid input. Cancellation keeps
        # its existing error even when it coincides with a container mutation.
        _protected_key.check_cancelled(cancel_event)
        raise ValueError(_PREFIX + "bytes") from None
    _protected_key.check_cancelled(cancel_event)
    return result


def _selected_references(
    bindings: _SupportRoleBindings, cancel_event: threading.Event
) -> tuple[dict[str, str], tuple[_SupportToolArtifactReference, ...]]:
    if type(bindings) is not _SupportRoleBindings:
        raise ValueError(_PREFIX + "bindings")
    if type(bindings.bindings) is not tuple or len(bindings.bindings) > 30:
        raise ValueError(_PREFIX + "bindings")
    selected_tools = set()
    for binding in bindings.bindings:
        _protected_key.check_cancelled(cancel_event)
        if (
            type(binding) is not _SupportRoleBinding
            or type(binding.resolved_tool_ids) is not tuple
            or len(binding.resolved_tool_ids) > 500
        ):
            raise ValueError(_PREFIX + "bindings")
        for tool_id in binding.resolved_tool_ids:
            _protected_key.check_cancelled(cancel_event)
            selected_tools.add(_identity(tool_id))
    if len(selected_tools) > 500:
        raise ValueError(_PREFIX + "bindings")
    rows = bindings.tool_artifact_references
    if type(rows) is not tuple or len(rows) > _REFERENCES:
        raise ValueError(_PREFIX + "references")
    digests: dict[str, str] = {}
    edges: dict[tuple[str, str], _SupportToolArtifactReference] = {}
    tools: dict[str, set[str]] = {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not _SupportToolArtifactReference:
            raise ValueError(_PREFIX + "references")
        tool_id = _identity(row.tool_id)
        if type(row.field) is not str or row.field not in {
            "input_schema",
            "output_schema",
            "model_metadata",
        }:
            raise ValueError(_PREFIX + "references")
        key = (tool_id, row.field)
        if key in edges:
            raise ValueError(_PREFIX + "references")
        edges[key] = row
        tools.setdefault(tool_id, set()).add(row.field)
        if row.field == "model_metadata":
            continue
        identity = _identity(row.artifact_id)
        if (
            type(row.digest) is not str
            or re.fullmatch(r"[a-f0-9]{64}", row.digest) is None
            or type(row.kind) is not str
            or row.kind != "schema"
            or type(row.digest_kind) is not str
            or row.digest_kind != "blob"
            or (identity in digests and digests[identity] != row.digest)
        ):
            raise ValueError(_PREFIX + "references")
        digests[identity] = row.digest
    for fields in tools.values():
        _protected_key.check_cancelled(cancel_event)
        if fields != {"input_schema", "output_schema", "model_metadata"}:
            raise ValueError(_PREFIX + "references")
    if len(digests) > _ARTIFACTS or set(tools) != selected_tools:
        raise ValueError(_PREFIX + "references")
    return digests, tuple(edges[key] for key in sorted(edges) if key[1] != "model_metadata")


def _check_support_tool_schemas(
    *,
    artifacts: dict[str, bytes],
    bindings: _SupportRoleBindings,
    cancel_event: threading.Event,
) -> _SupportToolSchemas:
    _protected_key.check_cancelled(cancel_event)
    # Also bound direct private callers; the public facade already detached input.
    artifacts = _snapshot_support_tool_schemas(artifacts, cancel_event)
    digests, references = _selected_references(bindings, cancel_event)
    if artifacts.keys() != digests.keys():
        raise ValueError(_PREFIX + "selection")
    nodes = 0
    observations = []
    for identity in sorted(artifacts):
        _protected_key.check_cancelled(cancel_event)
        content = artifacts[identity]
        digest = hashlib.sha256(content).hexdigest()
        _protected_key.check_cancelled(cancel_event)
        if digest != digests[identity]:
            raise ValueError(_PREFIX + "digest")
        try:
            value = strict_json(content)
            _protected_key.check_cancelled(cancel_event)
            pending = [value]
            while pending:
                _protected_key.check_cancelled(cancel_event)
                item = pending.pop()
                nodes += 1
                if nodes > _NODES:
                    raise ValueError
                if type(item) is dict:
                    pending.extend(item.values())
                elif type(item) is list:
                    pending.extend(item)
            if canonical_json(value) != content:
                raise ValueError
            _protected_key.check_cancelled(cancel_event)
            _schema_object(value)
        except (
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            UnicodeError,
            SchemaError,
            Unresolvable,
        ):
            raise ValueError(_PREFIX + "content") from None
        _protected_key.check_cancelled(cancel_event)
        observations.append(_SupportToolSchema(identity, content, digest))
    _protected_key.check_cancelled(cancel_event)
    return _SupportToolSchemas(tuple(observations), references, nodes)
