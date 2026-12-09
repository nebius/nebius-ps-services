"""Constructed-record defenses; authentication is exercised by the assembly tests."""

import dataclasses
import hashlib
import threading

import pytest

from ai_support import configuration_schema_content as content_owner
from ai_support import configuration_support_tool_schemas as owner
from ai_support.configuration_role_dependencies import _ToolArtifactReference
from ai_support.configuration_support_role_bindings import _SupportRoleBinding, _SupportRoleBindings
from ai_support.contracts import canonical_json

PREFIX = r"^configuration_support_tool_schemas_[a-z_]+$"
MIB = 1024 * 1024


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def candidate(raw=None, *, shared=False, tools=("tool-a", "tool-b")):
    raw = (
        canonical_json({"type": "object", "properties": {"value": {"type": "string"}}})
        if raw is None
        else raw
    )
    artifacts = {"input": raw, "output": canonical_json({"type": "object"})} if tools else {}
    if shared and tools:
        artifacts = {"shared": raw}
    references = []
    for tool in tools:
        for field, identity in (("input_schema", "input"), ("output_schema", "output")):
            identity = "shared" if shared else identity
            references.append(
                _ToolArtifactReference(
                    tool, field, identity, sha(artifacts[identity]), "schema", "blob"
                )
            )
        references.append(
            _ToolArtifactReference(
                tool, "model_metadata", "metadata", "f" * 64, "image", "oci_manifest"
            )
        )
    role = _SupportRoleBinding("role", (), (), (), (), tools, "read-only", "read-only")
    bindings = _SupportRoleBindings((role,), ("managed-agent",), "a" * 64, tuple(references), ())
    return dict(artifacts=artifacts, bindings=bindings, cancel_event=threading.Event())


def test_exact_shared_edges_and_immutable_bytes():
    args = candidate(shared=True)
    result = owner._check_support_tool_schemas(**args)
    assert [(x.artifact_id, x.content_bytes, x.sha256) for x in result.artifacts] == [
        ("shared", args["artifacts"]["shared"], sha(args["artifacts"]["shared"]))
    ]
    assert [(x.tool_id, x.field) for x in result.references] == [
        (t, f) for t in ("tool-a", "tool-b") for f in ("input_schema", "output_schema")
    ]
    assert result.inspected_nodes == 5
    assert result.qualified_for_runtime is False
    assert "shared" not in repr(result) and "value" not in repr(result.artifacts[0])
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.artifacts = ()
    for record in (result, result.artifacts[0]):
        with pytest.raises((TypeError, ValueError)):
            dataclasses.replace(record, qualified_for_runtime=True)


def test_empty_tools_require_empty_payloads():
    args = candidate(tools=())
    result = owner._check_support_tool_schemas(**args)
    assert (result.artifacts, result.references, result.inspected_nodes) == ((), (), 0)
    args["artifacts"]["extra"] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_tool_schemas(**args)


@pytest.mark.parametrize("change", ["missing", "extra", "wrong-id", "tampered", "metadata"])
def test_exact_artifact_selection_and_digests(change):
    args = candidate()
    if change == "missing":
        del args["artifacts"]["input"]
    elif change == "wrong-id":
        args["artifacts"]["alias"] = args["artifacts"].pop("input")
    elif change == "tampered":
        args["artifacts"]["input"] = b"{}"
    else:
        args["artifacts"][change] = b"{}"
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_tool_schemas(**args)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type": "object"}',
        b'{"type":"object","type":"object"}',
        b'{"default":NaN}',
        b'{"default":Infinity}',
        b'{"description":"\\ud800"}',
        b"[]",
        b"true",
        b"false",
        b"null",
        b'"text"',
        b"\xff",
        b'{"$ref":"https://example.invalid/schema"}',
        b'{"$ref":"#/$defs/missing"}',
        b'{"$ref":"#"}',
        b'{"$id":"urn:test"}',
        b'{"$anchor":"a"}',
        b'{"$dynamicRef":"#a"}',
        b'{"unknown":true}',
        b'{"type":"unknown"}',
        b'{"$defs":{"unused":{"$ref":"#/$defs/missing"}}}',
        b'{"$defs":{"a":{"$ref":"#/$defs/b"},"b":{"$ref":"#/$defs/a"}}}',
        b'{"$ref":"#/%GG"}',
        b'{"$ref":"#/~2"}',
        b'{"$schema":"https://json-schema.org/draft-07/schema"}',
    ],
)
def test_rejects_signed_but_unsupported_content(raw):
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_tool_schemas(**candidate(raw))


@pytest.mark.parametrize(
    "schema",
    [
        {},
        {"additionalProperties": False},
        {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object"},
        {"$defs": {"part": {"type": "string"}}, "properties": {"p": {"$ref": "#/$defs/part"}}},
        {"$defs": {"a/b~c": True}, "properties": {"p": {"$ref": "#/$defs/a~1b~0c"}}},
        {"format": "unknown-format", "default": {"$ref": "https://example.invalid/data"}},
    ],
)
def test_offline_schema_profile(schema):
    owner._check_support_tool_schemas(**candidate(canonical_json(schema)))


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        (),
        {"x": bytearray(b"{}")},
        {"x": memoryview(b"{}")},
        {"x": b""},
        {"": b"{}"},
        {"x\x00": b"{}"},
        {"\ud800": b"{}"},
        {"x" * 513: b"{}"},
    ],
)
def test_snapshot_rejects_unsafe_values(value):
    with pytest.raises(ValueError, match=PREFIX):
        owner._snapshot_schema_bytes(value, threading.Event(), prefix=owner._PREFIX)


def test_snapshot_rejects_subclasses_without_calling_them():
    class HostileDict(dict):
        def items(self):
            pytest.fail("called custom container")

    class HostileBytes(bytes):
        def __len__(self):
            pytest.fail("called custom bytes")

    for value in (HostileDict(), {"x": HostileBytes(b"{}")}):
        with pytest.raises(ValueError, match=PREFIX):
            owner._snapshot_schema_bytes(value, threading.Event(), prefix=owner._PREFIX)


@pytest.mark.parametrize(
    "count,size,accepted",
    [
        (200, 1, True),
        (201, 1, False),
        (1, MIB, True),
        (1, MIB + 1, False),
        (16, MIB, True),
        (17, MIB, False),
    ],
)
def test_snapshot_exact_limits(count, size, accepted):
    raw = b"x" * size
    value = {str(i): raw for i in range(count)}
    if accepted:
        snapshot = owner._snapshot_schema_bytes(value, threading.Event(), prefix=owner._PREFIX)
        assert snapshot == value and snapshot is not value
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._snapshot_schema_bytes(value, threading.Event(), prefix=owner._PREFIX)


@pytest.mark.parametrize("depth,accepted", [(32, True), (33, False)])
def test_json_depth_before_schema_processing(depth, accepted):
    value = 0
    for _ in range(depth - 1):
        value = [value]
    args = candidate(canonical_json({"default": value}), shared=True)
    if accepted:
        owner._check_support_tool_schemas(**args)
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_tool_schemas(**args)


@pytest.mark.parametrize("extra,accepted", [(0, True), (1, False)])
def test_aggregate_node_budget_charges_shared_ids_once(extra, accepted):
    args = candidate(canonical_json({"enum": list(range(49_998))}), shared=False)
    raw = canonical_json({"enum": list(range(49_998 + extra))})
    args["artifacts"]["output"] = raw
    rows = tuple(
        dataclasses.replace(row, digest=sha(raw)) if row.field == "output_schema" else row
        for row in args["bindings"].tool_artifact_references
    )
    args["bindings"] = dataclasses.replace(args["bindings"], tool_artifact_references=rows)
    if accepted:
        assert owner._check_support_tool_schemas(**args).inspected_nodes == 100_000
    else:
        with pytest.raises(ValueError, match=PREFIX):
            owner._check_support_tool_schemas(**args)


@pytest.mark.parametrize(
    "change",
    [
        "missing-edge",
        "duplicate-edge",
        "foreign-tool",
        "kind",
        "digest-kind",
        "conflict",
        "bad-digest",
    ],
)
def test_exact_reference_observations(change):
    args = candidate(shared=True)
    rows = list(args["bindings"].tool_artifact_references)
    if change == "missing-edge":
        rows.pop(0)
    elif change == "duplicate-edge":
        rows.append(rows[0])
    else:
        replacement = {
            "foreign-tool": {"tool_id": "foreign"},
            "kind": {"kind": "policy"},
            "digest-kind": {"digest_kind": "oci_manifest"},
            "conflict": {"digest": "f" * 64},
            "bad-digest": {"digest": "BAD"},
        }[change]
        rows[0] = dataclasses.replace(rows[0], **replacement)
    args["bindings"] = dataclasses.replace(args["bindings"], tool_artifact_references=tuple(rows))
    with pytest.raises(ValueError, match=PREFIX):
        owner._check_support_tool_schemas(**args)


def test_cancellation_before_and_during_schema_check(monkeypatch):
    args = candidate()
    args["cancel_event"].set()
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_tool_schemas(**args)
    args["cancel_event"].clear()
    original = content_owner._schema_object

    def cancel(value):
        original(value)
        args["cancel_event"].set()

    monkeypatch.setattr(content_owner, "_schema_object", cancel)
    with pytest.raises(RuntimeError, match="^verification_cancelled$"):
        owner._check_support_tool_schemas(**args)
