"""Authenticated selected tool-schema bytes, without retrieval or runtime authority."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from ai_support import _protected_key
from ai_support.configuration_role_dependencies import _RoleDependencyChecks, _ToolArtifactReference
from ai_support.configuration_schema_content import (
    _check_schema_contents,
    _SchemaArtifact,
    _snapshot_schema_bytes,
)
from ai_support.configuration_support_role_bindings import _SupportRoleBinding, _SupportRoleBindings

_PREFIX = "configuration_support_tool_schemas_"
_checks = _RoleDependencyChecks(_PREFIX)


@dataclass(frozen=True, slots=True, repr=False)
class _SupportToolSchemas:
    artifacts: tuple[_SchemaArtifact, ...]
    references: tuple[_ToolArtifactReference, ...]
    inspected_nodes: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _selected_references(
    bindings: _SupportRoleBindings, cancel_event: threading.Event
) -> tuple[dict[str, str], tuple[_ToolArtifactReference, ...]]:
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
            selected_tools.add(_checks.identity(tool_id))
    if len(selected_tools) > 500:
        raise ValueError(_PREFIX + "bindings")
    return _checks.tool_schema_references(
        tuple(sorted(selected_tools)), bindings.tool_artifact_references, cancel_event
    )


def _check_support_tool_schemas(
    *, artifacts: dict[str, bytes], bindings: _SupportRoleBindings, cancel_event: threading.Event
) -> _SupportToolSchemas:
    _protected_key.check_cancelled(cancel_event)
    artifacts = _snapshot_schema_bytes(artifacts, cancel_event, prefix=_PREFIX)
    digests, references = _selected_references(bindings, cancel_event)
    content = _check_schema_contents(
        artifacts=artifacts, digests=digests, cancel_event=cancel_event, prefix=_PREFIX
    )
    return _SupportToolSchemas(content.artifacts, references, content.inspected_nodes)
