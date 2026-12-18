"""Authenticated selected MCP schema documents, never server or execution authority."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_references import ConfigurationReferences
from ai_support.configuration_schema_content import (
    _check_schema_contents,
    _identity,
    _SchemaArtifact,
    _snapshot_schema_bytes,
)

_PREFIX = "configuration_mcp_schemas_"


@dataclass(frozen=True, slots=True, repr=False)
class _McpSchemaReference:
    source_kind: str
    source_id: str
    field: str
    artifact_id: str
    digest: str
    kind: str
    digest_kind: str
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _McpSchemas:
    artifacts: tuple[_SchemaArtifact, ...]
    references: tuple[_McpSchemaReference, ...]
    integration_references: tuple[tuple[str, str, str], ...]
    inspected_nodes: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _selected_owners(rows, cancel_event):
    if type(rows) is not tuple or len(rows) > 3090:
        raise ValueError(_PREFIX + "membership")
    profiles = {}
    seen = set()
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not tuple or len(row) != 3:
            raise ValueError(_PREFIX + "membership")
        profile_id, relation, identity = (_identity(value, _PREFIX) for value in row)
        if relation not in {"binding", "server", "authentication", "tool"} or row in seen:
            raise ValueError(_PREFIX + "membership")
        seen.add(row)
        profiles.setdefault(profile_id, {}).setdefault(relation, set()).add(identity)
        if len(profiles) > 30:
            raise ValueError(_PREFIX + "membership")
    servers, tools = set(), set()
    for relations in profiles.values():
        _protected_key.check_cancelled(cancel_event)
        if any(
            len(relations.get(name, ())) != 1 for name in ("binding", "server", "authentication")
        ):
            raise ValueError(_PREFIX + "membership")
        selected_tools = relations.get("tool", set())
        if len(selected_tools) > 100:
            raise ValueError(_PREFIX + "membership")
        servers.update(relations["server"])
        tools.update(selected_tools)
    if len(servers) > 30 or len(tools) > 500:
        raise ValueError(_PREFIX + "membership")
    return {("server", value) for value in servers} | {("tool", value) for value in tools}


def _selected_references(references, cancel_event):
    if type(references) is not ConfigurationReferences:
        raise ValueError(_PREFIX + "references")
    selected = _selected_owners(references.mcp_references, cancel_event)
    rows = references.mcp_artifact_references
    if type(rows) is not tuple or len(rows) > 1560:
        raise ValueError(_PREFIX + "references")
    owners, declarations, edges, digests = {}, {}, {}, {}
    for row in rows:
        _protected_key.check_cancelled(cancel_event)
        if type(row) is not tuple or len(row) != 7:
            raise ValueError(_PREFIX + "references")
        source, identity, name, artifact, digest, kind, digest_kind = (
            _identity(value, _PREFIX) for value in row
        )
        owner = (source, identity)
        allowed = (
            {"configuration_schema", "executable"}
            if source == "server"
            else {"input_schema", "output_schema", "model_metadata"}
            if source == "tool"
            else set()
        )
        key = (source, identity, name)
        declaration = (digest, kind, digest_kind)
        if (
            owner not in selected
            or name not in allowed
            or key in edges
            or re.fullmatch(r"[a-f0-9]{64}", digest) is None
            or digest_kind not in {"blob", "oci_manifest"}
            or (artifact in declarations and declarations[artifact] != declaration)
        ):
            raise ValueError(_PREFIX + "references")
        owners.setdefault(owner, set()).add(name)
        declarations[artifact] = declaration
        edges[key] = row
        if name in {"configuration_schema", "input_schema", "output_schema"}:
            if kind != "schema" or digest_kind != "blob":
                raise ValueError(_PREFIX + "references")
            digests[artifact] = digest
    if set(owners) != selected:
        raise ValueError(_PREFIX + "references")
    for (source, _), fields in owners.items():
        _protected_key.check_cancelled(cancel_event)
        if source == "server":
            valid = fields in ({"configuration_schema"}, {"configuration_schema", "executable"})
        else:
            valid = fields == {"input_schema", "output_schema", "model_metadata"}
        if not valid:
            raise ValueError(_PREFIX + "references")
    schema_edges = tuple(
        _McpSchemaReference(*edges[key])
        for key in sorted(edges)
        if key[2] in {"configuration_schema", "input_schema", "output_schema"}
    )
    if len(schema_edges) > 1030 or len(digests) > 200:
        raise ValueError(_PREFIX + "references")
    return digests, schema_edges


def _check_mcp_schemas(
    *,
    artifacts: dict[str, bytes],
    references: ConfigurationReferences,
    cancel_event: threading.Event,
) -> _McpSchemas:
    artifacts = _snapshot_schema_bytes(artifacts, cancel_event, prefix=_PREFIX)
    digests, edges = _selected_references(references, cancel_event)
    content = _check_schema_contents(
        artifacts=artifacts, digests=digests, cancel_event=cancel_event, prefix=_PREFIX
    )
    _protected_key.check_cancelled(cancel_event)
    return _McpSchemas(
        content.artifacts, edges, tuple(sorted(references.mcp_references)), content.inspected_nodes
    )
