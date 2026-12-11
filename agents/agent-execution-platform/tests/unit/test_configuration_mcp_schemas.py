"""Constructed MCP observations; original authentication belongs to native tests."""

import dataclasses
import hashlib
import threading

import pytest
from tests.unit.test_configuration_references import arguments, documents, mcp_documents

from ai_support import configuration_mcp_schemas as owner
from ai_support.configuration_references import _check_configuration_references
from ai_support.contracts import canonical_json

PREFIX = r"^configuration_mcp_schemas_[a-z_]+$"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def candidate(raw=None, *, shared=False, empty=False, mode="hosted"):
    raw = canonical_json({"type": "object"}) if raw is None else raw
    references = _check_configuration_references(
        **arguments(*(documents() if empty else mcp_documents(mode)))
    )
    artifacts, edges = {}, []
    for row in references.mcp_artifact_references:
        source, identity, name, artifact, digest, kind, digest_kind = row
        if name in {"configuration_schema", "input_schema", "output_schema"}:
            artifact = "shared-schema" if shared else name
            artifacts[artifact] = raw
            digest, kind, digest_kind = sha(raw), "schema", "blob"
        edges.append((source, identity, name, artifact, digest, kind, digest_kind))
    return dict(
        artifacts=artifacts,
        references=dataclasses.replace(references, mcp_artifact_references=tuple(edges)),
        cancel_event=threading.Event(),
    )


@pytest.mark.parametrize("shared", [False, True])
def test_exact_content_and_consuming_edges_are_immutable(shared):
    args = candidate(shared=shared)
    result = owner._check_mcp_schemas(**args)
    assert {row.artifact_id: row.content_bytes for row in result.artifacts} == args["artifacts"]
    assert len(result.artifacts) == (1 if shared else 3)
    assert result.inspected_nodes == 2 * len(result.artifacts)
    assert result.integration_references == tuple(sorted(args["references"].mcp_references))
    assert {(r.source_kind, r.source_id, r.field) for r in result.references} == {
        row[:3]
        for row in args["references"].mcp_artifact_references
        if row[2] in {"configuration_schema", "input_schema", "output_schema"}
    }
    for record in (result, *result.artifacts, *result.references):
        assert record.qualified_for_runtime is False
        with pytest.raises((TypeError, ValueError)):
            dataclasses.replace(record, qualified_for_runtime=True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.inspected_nodes = 0
    assert "shared-schema" not in repr(result)
    assert '{"type":"object"}' not in repr(result.artifacts[0])


def test_empty_selection_requires_empty_map():
    args = candidate(empty=True)
    result = owner._check_mcp_schemas(**args)
    assert (
        result.artifacts,
        result.references,
        result.integration_references,
        result.inspected_nodes,
    ) == ((), (), (), 0)
    args["artifacts"]["extra"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_mcp_schemas(**args)


@pytest.mark.parametrize("name", ["model_metadata", "executable"])
def test_other_uses_may_share_schema_identity_without_content_claim(name):
    args = candidate(shared=True, mode="managed")
    raw = args["artifacts"]["shared-schema"]
    rows = [
        (*row[:3], "shared-schema", sha(raw), "schema", "blob") if row[2] == name else row
        for row in args["references"].mcp_artifact_references
    ]
    args["references"] = dataclasses.replace(
        args["references"], mcp_artifact_references=tuple(rows)
    )
    result = owner._check_mcp_schemas(**args)
    assert len(result.artifacts) == 1
    assert name not in {row.field for row in result.references}


@pytest.mark.parametrize("case", ["missing", "extra", "alias", "tampered"])
def test_exact_keys_and_signed_digests(case):
    args = candidate()
    if case == "missing":
        del args["artifacts"]["input_schema"]
    elif case == "alias":
        args["artifacts"]["alias"] = args["artifacts"].pop("input_schema")
    elif case == "extra":
        args["artifacts"]["metadata-only"] = b"{}"
    else:
        args["artifacts"]["input_schema"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_mcp_schemas(**args)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type": "object"}',
        b"[]",
        b"true",
        b'{"type":"object","type":"object"}',
        b'{"$ref":"https://example.invalid/schema"}',
        b'{"$ref":"#/$defs/absent"}',
        b'{"$id":"urn:example"}',
        b'{"$anchor":"x"}',
        b'{"$dynamicRef":"#x"}',
        b'{"$ref":"#"}',
        b'{"properties":{"self":{"$ref":"#"}}}',
        b'{"unknown":true}',
        b'{"$defs":{"unused":{"$ref":"#/$defs/missing"}}}',
    ],
)
def test_closed_schema_content(raw):
    with pytest.raises(ValueError, match=r"^configuration_mcp_schemas_content$"):
        owner._check_mcp_schemas(**candidate(raw))


def test_local_schema_references_and_nested_boolean_schemas():
    raw = canonical_json(
        {
            "$defs": {"value": {"type": "string"}},
            "properties": {"a": {"$ref": "#/$defs/value"}, "b": False},
        }
    )
    assert owner._check_mcp_schemas(**candidate(raw)).artifacts


@pytest.mark.parametrize(
    "case",
    [
        "foreign_owner",
        "unknown_source",
        "unknown_field",
        "duplicate",
        "missing_tool_output",
        "missing_metadata",
        "missing_server_schema",
        "bad_kind",
        "bad_digest_kind",
        "bad_digest",
        "conflicting_shared_id",
        "extra_executable_on_tool",
        "mutable_row",
        "oversized",
    ],
)
def test_malformed_or_inconsistent_artifact_graph(case):
    args = candidate(shared=True)
    rows = list(args["references"].mcp_artifact_references)
    index = next(i for i, row in enumerate(rows) if row[0] == "tool" and row[2] == "output_schema")
    row = list(rows[index])
    if case.startswith("missing_"):
        field = {
            "missing_tool_output": "output_schema",
            "missing_metadata": "model_metadata",
            "missing_server_schema": "configuration_schema",
        }[case]
        rows = [value for value in rows if value[2] != field]
    elif case == "duplicate":
        rows.append(rows[index])
    elif case == "oversized":
        rows = [rows[index]] * 1561
    elif case == "mutable_row":
        rows[index] = row
    else:
        field, value = {
            "foreign_owner": (1, "unselected"),
            "unknown_source": (0, "foreign"),
            "unknown_field": (2, "foreign"),
            "bad_kind": (5, "policy"),
            "bad_digest_kind": (6, "oci_manifest"),
            "bad_digest": (4, "A" * 64),
            "conflicting_shared_id": (4, "f" * 64),
            "extra_executable_on_tool": (2, "executable"),
        }[case]
        row[field] = value
        rows[index] = tuple(row)
    args["references"] = dataclasses.replace(
        args["references"], mcp_artifact_references=tuple(rows)
    )
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_mcp_schemas(**args)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate",
        "missing_server",
        "missing_binding",
        "two_servers",
        "unknown",
        "mutable",
        "oversized",
        "empty",
    ],
)
def test_membership_is_complete_and_bounded(case):
    args = candidate()
    rows = list(args["references"].mcp_references)
    if case == "duplicate":
        rows.append(rows[0])
    elif case == "missing_server":
        rows = [row for row in rows if row[1] != "server"]
    elif case == "missing_binding":
        rows = [row for row in rows if row[1] != "binding"]
    elif case == "two_servers":
        rows.append((rows[0][0], "server", "another-server"))
    elif case == "unknown":
        rows.append((rows[0][0], "foreign", "value"))
    elif case == "mutable":
        rows[0] = list(rows[0])
    elif case == "oversized":
        rows = [rows[0]] * 3091
    else:
        rows = []
    args["references"] = dataclasses.replace(args["references"], mcp_references=tuple(rows))
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_mcp_schemas(**args)


def test_maximum_artifact_edges_do_not_use_support_limit():
    args = candidate(empty=True)
    raw = b"{}"
    args["artifacts"] = {"shared": raw}
    members, edges = [], []
    for number in range(30):
        profile, server = f"profile-{number}", f"server-{number}"
        members.extend(
            (profile, name, value)
            for name, value in (
                ("binding", "binding"),
                ("server", server),
                ("authentication", "auth"),
            )
        )
        edges.extend(
            ("server", server, name, "shared", sha(raw), "schema", "blob")
            for name in ("configuration_schema", "executable")
        )
        for tool_number in range(17 if number < 20 else 16):
            tool = f"tool-{number}-{tool_number}"
            members.append((profile, "tool", tool))
            edges.extend(
                ("tool", tool, name, "shared", sha(raw), "schema", "blob")
                for name in ("input_schema", "output_schema", "model_metadata")
            )
    args["references"] = dataclasses.replace(
        args["references"], mcp_references=tuple(members), mcp_artifact_references=tuple(edges)
    )
    assert len(edges) == 1560
    result = owner._check_mcp_schemas(**args)
    assert len(result.references) == 1030 and len(result.artifacts) == result.inspected_nodes == 1


@pytest.mark.parametrize("case", ["profiles", "per_profile", "unique_tools"])
def test_independent_membership_limits(case):
    count = {"profiles": 31, "per_profile": 1, "unique_tools": 6}[case]
    rows = []
    for number in range(count):
        profile = f"profile-{number}"
        rows.extend(
            (profile, name, value)
            for name, value in (
                ("binding", "binding"),
                ("server", "server"),
                ("authentication", "auth"),
            )
        )
        tools = (
            101
            if case == "per_profile"
            else (100 if number < 5 else 1)
            if case == "unique_tools"
            else 1
        )
        rows.extend((profile, "tool", f"tool-{number}-{i}") for i in range(tools))
    assert len(rows) <= 3090
    with pytest.raises(ValueError, match="^configuration_mcp_schemas_membership$"):
        owner._selected_owners(tuple(rows), threading.Event())


def test_shared_integrations_preserve_membership_without_duplicate_source_edges():
    args = candidate(shared=True)
    rows = args["references"].mcp_references
    args["references"] = dataclasses.replace(
        args["references"],
        mcp_references=rows + tuple(("second-profile", row[1], row[2]) for row in rows),
    )
    result = owner._check_mcp_schemas(**args)
    assert len(result.integration_references) == 2 * len(rows)
    assert len(result.references) == sum(
        row[2] in {"configuration_schema", "input_schema", "output_schema"}
        for row in args["references"].mcp_artifact_references
    )


def test_cancellation_is_not_a_content_failure():
    args = candidate()
    args["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_mcp_schemas(**args)
