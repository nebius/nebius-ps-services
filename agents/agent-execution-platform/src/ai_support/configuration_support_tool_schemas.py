"""Authenticated selected tool-schema bytes, without retrieval or runtime authority."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_schema_content import (
    _ARTIFACTS,
    _check_schema_contents,
    _identity,
    _SchemaArtifact,
    _snapshot_schema_bytes,
)
from ai_support.configuration_support_role_bindings import (
    _SupportRoleBinding,
    _SupportRoleBindings,
    _SupportToolArtifactReference,
)

_PREFIX = "configuration_support_tool_schemas_"
_REFERENCES = 1500


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolSchemas:
    artifacts: tuple[_SchemaArtifact, ...]
    references: tuple[_SupportToolArtifactReference, ...]
    inspected_nodes: int
    qualified_for_runtime: bool = field(default=False, init=False)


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
            selected_tools.add(_identity(tool_id, _PREFIX))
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
        tool_id = _identity(row.tool_id, _PREFIX)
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
        identity = _identity(row.artifact_id, _PREFIX)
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
    artifacts = _snapshot_schema_bytes(artifacts, cancel_event, prefix=_PREFIX)
    digests, references = _selected_references(bindings, cancel_event)
    content = _check_schema_contents(
        artifacts=artifacts, digests=digests, cancel_event=cancel_event, prefix=_PREFIX
    )
    return _SupportToolSchemas(content.artifacts, references, content.inspected_nodes)
