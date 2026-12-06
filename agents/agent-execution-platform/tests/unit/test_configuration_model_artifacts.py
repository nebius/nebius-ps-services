"""Actual content boundaries; pure observations do not establish authentication."""

import copy
import dataclasses
import hashlib
import inspect
import threading
from collections import UserDict

import pytest
from tests.unit.test_configuration_references import arguments, documents, reseal

from ai_support import configuration_artifacts as facade
from ai_support import configuration_model_artifacts as owner
from ai_support.configuration_references import _check_configuration_references
from ai_support.contracts import canonical_json, strict_json

UNIT_RUNTIME_LOCK = b"explicit ordinary-wheel unit resource\n"


def sha(value):
    return hashlib.sha256(value).hexdigest()


def install_contents(registry, manifest, schema_snapshot=None):
    """Add explicit synthetic content without changing existing artifact identities."""
    snapshot = schema_snapshot or facade._schemas()
    sdk_schema = snapshot[0]["$defs"]["SDKRuntimePolicy"]["properties"]
    sdk = {
        name: copy.deepcopy(value["const"])
        for name, value in sdk_schema.items()
        if "const" in value
    }
    sdk.update(
        max_turns=3,
        dependency_closure_sha256=sha(UNIT_RUNTIME_LOCK),
        capability_closure_sha256="c" * 64,
    )
    parameters = {
        "type": "object",
        "$defs": {"name": {"type": "string"}},
        "properties": {"name": {"$ref": "#/$defs/name"}},
        "additionalProperties": False,
    }
    tools = [
        {
            "type": "function",
            "name": "inspect",
            "description": "Synthetic passive declaration",
            "parameters": parameters,
            "strict": True,
        }
    ]
    tool_bytes = canonical_json(tools)
    policy_schema = snapshot[0]["$defs"]["ModelExecutionPolicy"]["properties"]
    policy = {
        name: copy.deepcopy(value["const"])
        for name, value in policy_schema.items()
        if "const" in value
    }
    policy.update(
        policy_id="synthetic-policy",
        runtime_digest="a" * 64,
        client_tool_manifest_artifact_id="model-tools",
        client_tool_manifest_sha256=sha(tool_bytes),
        sdk_policy=sdk,
    )
    runner = next(
        row for row in manifest["artifacts"] if row["catalog_id"] == "image:aep-agent-runner"
    )
    runner["digest"] = "a" * 64
    for evidence in runner["evidence"]:
        evidence["subject_digest"] = runner["digest"]
    values = {
        "model-schema": canonical_json(
            {
                "$schema": owner._DIALECT,
                "type": "object",
                "properties": {"value": {"type": "string"}},
            }
        ),
        "model-policy": canonical_json(policy),
        "model-tools": tool_bytes,
    }
    template = next(row for row in manifest["artifacts"] if row["kind"] == "policy")
    schema_template = next(row for row in manifest["artifacts"] if row["kind"] == "schema")
    for index, (identity, raw) in enumerate(values.items(), 90):
        row = copy.deepcopy(schema_template if identity == "model-schema" else template)
        row.update(
            artifact_id=identity,
            version=f"0.0.{index}",
            digest=sha(raw),
            digest_kind="blob",
            transport="https",
            repository="https://example.invalid/synthetic-content",
        )
        for evidence in row["evidence"]:
            evidence["subject_digest"] = row["digest"]
        manifest["artifacts"].append(row)
    for wire in registry["model_wire_contracts"]:
        for role, identity in (
            ("request_schema", "model-schema"),
            ("event_schema", "model-schema"),
            ("execution_policy", "model-policy"),
        ):
            wire[role + "_artifact_id"], wire[role + "_sha256"] = identity, sha(values[identity])
    return values


@pytest.fixture
def content():
    profile, registry, manifest = documents()
    blobs = install_contents(registry, manifest)
    reseal(profile, registry, manifest["artifacts"][-4])
    return profile, registry, manifest, blobs


def change(content, identity, value, *, raw=False):
    profile, registry, manifest, blobs = content
    blobs[identity] = value if raw else canonical_json(value)
    digest = sha(blobs[identity])
    for row in manifest["artifacts"]:
        if row["artifact_id"] == identity:
            row["digest"] = digest
    for wire in registry["model_wire_contracts"]:
        for role in ("request_schema", "event_schema", "execution_policy"):
            if wire[role + "_artifact_id"] == identity:
                wire[role + "_sha256"] = digest
    if identity == "model-tools":
        policy = strict_json(blobs["model-policy"])
        policy["client_tool_manifest_sha256"] = digest
        change(content, "model-policy", policy)
    carrier = next(row for row in manifest["artifacts"] if row["artifact_id"] == "registry-v2")
    reseal(profile, registry, carrier)


def check(content):
    profile, registry, manifest, blobs = content
    args = arguments(profile, registry, manifest)
    references = _check_configuration_references(**args)
    return owner._check_model_artifacts(
        artifacts=owner._snapshot_model_artifacts(blobs),
        raw_manifest=args["raw_manifest"],
        raw_registry=args["raw_registry"],
        references=references,
        schema_snapshot=args["schema_snapshot"],
        runtime_lock_bytes=UNIT_RUNTIME_LOCK,
    )


def test_required_argument_has_no_compatibility_default():
    parameter = inspect.signature(facade.verify_configuration_references).parameters[
        "artifact_bytes_by_id"
    ]
    assert parameter.default is inspect.Parameter.empty


def test_exact_shared_content_and_all_edges_are_private_immutable(content):
    before = copy.deepcopy(content)
    result = check(content)
    assert len(result.artifacts) == 3
    assert len(result.wire_references) == 4 * len(content[1]["model_wire_contracts"])
    assert result.artifacts == tuple(
        (name, raw, sha(raw)) for name, raw in sorted(content[3].items())
    )
    assert result.wire_references == tuple(sorted(result.wire_references))
    assert not result.qualified_for_runtime
    assert result.scope == "authenticated-selected-model-artifact-content"
    assert "Synthetic" not in repr(result) and "model-tools" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.scope = "runtime"
    content[3].clear()
    assert len(result.artifacts) == 3
    assert before[:3] == content[:3]


@pytest.mark.parametrize("protocol", ["responses", "embeddings", "messages", "typed_scoring"])
def test_every_declared_wire_protocol_is_preserved(content, protocol):
    profile, registry, _, _ = content
    for model in profile["spec"]["model_profiles"]:
        model["protocol"] = protocol
    for wire in registry["model_wire_contracts"]:
        wire["protocol"] = protocol
    change(content, "model-schema", {})
    assert check(content).artifacts


class DictSubclass(dict):
    def items(self):
        pytest.fail("custom mapping executed")


class BytesSubclass(bytes):
    pass


@pytest.mark.parametrize(
    "value",
    [
        None,
        UserDict(),
        DictSubclass(),
        {"x": bytearray(b"{}")},
        {"x": BytesSubclass(b"{}")},
        {"": b"{}"},
        {"x" * 513: b"{}"},
        {"\ud800": b"{}"},
        {"x\0": b"{}"},
        {1: b"{}"},
        {"x": b""},
        {"x": b"x" * (1048576 + 1)},
        {str(i): b"{}" for i in range(121)},
        {str(i): b"x" * 1048576 for i in range(17)},
    ],
)
def test_collection_bounds_precede_copy_parse_and_signature(value, monkeypatch):
    monkeypatch.setattr(owner, "strict_json", lambda *_a, **_k: pytest.fail("parsed"))
    monkeypatch.setattr(facade, "_assemble_configuration", lambda **_k: pytest.fail("crypto"))
    with pytest.raises(ValueError, match="^configuration_model_artifacts_bytes$"):
        owner._snapshot_model_artifacts(value)


def test_collection_exact_boundaries_and_detachment():
    for value in (
        {str(i): b"{}" for i in range(120)},
        {str(i): b"x" * 1048576 for i in range(16)},
        {"x" * 512: b"{}"},
    ):
        result = owner._snapshot_model_artifacts(value)
        assert result == value and result is not value


def test_actual_facade_collection_refusal_precedes_both_verifiers(monkeypatch):
    kwargs = {
        name: b"{}"
        for name in inspect.signature(facade.verify_configuration_references).parameters
        if name != "cancel_event"
    }
    kwargs["artifact_bytes_by_id"] = UserDict()
    monkeypatch.setattr(facade, "_assemble_configuration", lambda **_k: pytest.fail("crypto"))
    with pytest.raises(ValueError, match="^configuration_model_artifacts_bytes$"):
        facade.verify_configuration_references(**kwargs, cancel_event=threading.Event())


def test_two_policy_ids_share_one_manifest_with_all_edges_preserved(content):
    _, registry, manifest, blobs = content
    second = copy.deepcopy(
        next(row for row in manifest["artifacts"] if row["artifact_id"] == "model-policy")
    )
    second.update(artifact_id="another-policy", version="0.0.93")
    manifest["artifacts"].append(second)
    blobs["another-policy"] = blobs["model-policy"]
    registry["model_wire_contracts"][-1]["execution_policy_artifact_id"] = "another-policy"
    change(content, "model-schema", {})
    result = check(content)
    assert len(result.artifacts) == 4
    assert len([edge for edge in result.wire_references if edge[1] == "client_tool_manifest"]) == 2


@pytest.mark.parametrize(
    "case",
    [
        "missing_schema",
        "missing_policy",
        "missing_nested",
        "extra",
        "equal_hash_different_id",
        "wrong_bytes",
        "wrong_kind",
        "wrong_digest_kind",
        "runtime",
        "shared_runtime",
        "shared_hash",
        "role_reuse",
        "manifest_carrier",
        "manifest_policy",
        "manifest_catalog",
        "manifest_transport",
    ],
)
def test_all_consuming_edges_and_exact_set(content, case):
    _, registry, manifest, blobs = content
    policy = strict_json(blobs["model-policy"])
    if case.startswith("missing_"):
        del blobs[
            {
                "missing_schema": "model-schema",
                "missing_policy": "model-policy",
                "missing_nested": "model-tools",
            }[case]
        ]
    elif case == "extra":
        blobs["not-selected"] = b"{}"
    elif case == "equal_hash_different_id":
        blobs["alias"] = blobs.pop("model-tools")
    elif case == "wrong_bytes":
        blobs["model-schema"] = b"{}"
    elif case in {"wrong_kind", "wrong_digest_kind", "manifest_catalog", "manifest_transport"}:
        row = next(r for r in manifest["artifacts"] if r["artifact_id"] == "model-tools")
        field, value = {
            "wrong_kind": ("kind", "schema"),
            "wrong_digest_kind": ("digest_kind", "oci_manifest"),
            "manifest_catalog": ("catalog_id", "schema:aep-schema"),
            "manifest_transport": ("transport", "oci"),
        }[case]
        row[field] = value
    elif case in {"runtime", "shared_runtime"}:
        registry["model_wire_contracts"][-1 if case == "shared_runtime" else 0][
            "runtime_digest"
        ] = "b" * 64
        change(content, "model-policy", policy)
    elif case == "shared_hash":
        registry["model_wire_contracts"][-1]["request_schema_sha256"] = "c" * 64
        change(content, "model-policy", policy)
    elif case == "role_reuse":
        policy["client_tool_manifest_artifact_id"] = "model-schema"
        policy["client_tool_manifest_sha256"] = sha(blobs["model-schema"])
        change(content, "model-policy", policy)
    else:
        policy["client_tool_manifest_artifact_id"] = (
            "registry-v2" if case == "manifest_carrier" else "model-policy"
        )
        change(content, "model-policy", policy)
    with pytest.raises(
        ValueError, match="^configuration_(model_artifacts_content|references_artifact)$"
    ):
        check(content)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"type":"object", "title":"x"}',
        b'{"x":1,"x":1}',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":1e999}',
        b'{"x":"\\ud800"}',
        b'{"x":"\xff"}',
        b"{}\n",
        b'{"x":1.0}',
        b"null",
        b"true",
        b"[]",
    ],
)
def test_json_grammar_canonical_bytes_and_schema_object(content, raw):
    change(content, "model-schema", raw, raw=True)
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$") as error:
        check(content)
    assert error.value.__cause__ is None
    assert str(error.value) == "configuration_model_artifacts_content"


@pytest.mark.parametrize(
    "schema",
    [
        {"$ref": "https://example.invalid/x"},
        {"$ref": "file:///tmp/x"},
        {"$ref": "other.json#/$defs/x"},
        {"$id": "https://example.invalid/x"},
        {"$defs": {"x": {"$id": "x"}}},
        {"$anchor": "x"},
        {"$dynamicAnchor": "x"},
        {"$dynamicRef": "#x"},
        {"$recursiveRef": "#"},
        {"$schema": "json-schema-2020-12"},
        {"$schema": "http://json-schema.org/draft-07/schema#"},
        {"properties": {"x": {"$schema": owner._DIALECT}}},
        {"definitions": {}},
        {"dependencies": {}},
        {"unknown": {}},
        {"items": [{}]},
        {"type": "not-a-type"},
        {"minLength": -1},
        {"properties": []},
        {"allOf": {}},
        {"$defs": {"unused": {"$ref": "#/$defs/missing"}}},
        {"$ref": "#/const", "const": {}},
        {"$ref": "#/default", "default": {}},
        {"$ref": "#/properties", "properties": {}},
        {"$ref": "#/required/0", "required": ["x"]},
        {"$ref": "#named"},
        {"$ref": "#/%ZZ"},
        {"$ref": "#/~2"},
        {"$ref": "#"},
        {"properties": {"x": {"$ref": "#"}}},
        {"$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"$ref": "#/$defs/a"}}},
        {"$defs": {"a": {"properties": {"x": {"$ref": "#/$defs/a"}}}}},
    ],
)
def test_offline_schema_profile_checks_unused_branches_and_combined_cycles(content, schema):
    change(content, "model-schema", schema)
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


@pytest.mark.parametrize(
    "schema",
    [
        {},
        {"$schema": owner._DIALECT},
        {"const": {"$id": "data", "$ref": "https://example.invalid/data"}},
        {"enum": [{"$id": "data"}], "default": {"$ref": "#"}, "examples": [{"$anchor": "data"}]},
        {"$defs": {"a/b~c": {"type": "string"}}, "properties": {"x": {"$ref": "#/$defs/a~1b~0c"}}},
        {"$defs": {"x": True}, "properties": {"x": {"$ref": "#/%24defs/x"}}},
        {
            "allOf": [{"$ref": "#/$defs/x"}, {"$ref": "#/$defs/x"}],
            "$defs": {"x": {"type": "object"}},
        },
        {"prefixItems": [True, {"type": "string"}], "items": False},
        {"contentSchema": {"type": "string"}, "contentMediaType": "application/json"},
        {"if": {"type": "string"}, "then": {"minLength": 1}, "else": False},
        {"dependentSchemas": {"x": {"required": ["y"]}}, "dependentRequired": {"x": ["y"]}},
        {
            "patternProperties": {"^x": {"type": "number"}},
            "propertyNames": {"minLength": 1},
            "unevaluatedProperties": False,
        },
    ],
)
def test_supported_schema_positions_local_dag_and_annotations(content, schema):
    change(content, "model-schema", schema)
    assert check(content).artifacts


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "false_strict",
        "extra",
        "missing",
        "duplicate",
        "name_empty",
        "name_long",
        "description_long",
        "type",
        "strict",
        "parameters",
        "remote_parameters",
        "too_many",
    ],
)
def test_closed_client_tool_manifest(content, case):
    tools = strict_json(content[3]["model-tools"])
    tool = tools[0]
    if case == "empty":
        tools = []
    elif case == "false_strict":
        tool["strict"] = False
    elif case == "extra":
        tool["extra"] = None
    elif case == "missing":
        del tool["description"]
    elif case == "duplicate":
        tools.append(copy.deepcopy(tool))
    elif case == "name_empty":
        tool["name"] = ""
    elif case == "name_long":
        tool["name"] = "x" * 65
    elif case == "description_long":
        tool["description"] = "x" * 4097
    elif case == "type":
        tool["type"] = "hosted"
    elif case == "strict":
        tool["strict"] = 1
    elif case == "parameters":
        tool["parameters"] = True
    elif case == "remote_parameters":
        tool["parameters"] = {"$ref": "https://example.invalid/private"}
    else:
        tools = [{**tool, "name": f"tool{i}"} for i in range(129)]
    change(content, "model-tools", tools)
    if case in {"empty", "false_strict"}:
        assert check(content).artifacts
    else:
        with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
            check(content)


@pytest.mark.parametrize(
    "path,value",
    [
        (("sdk_max_retries",), False),
        (("sdk_max_retries",), 1),
        (("provider_store",), 0),
        (("provider_background",), True),
        (("provider_executed_tools",), "allow"),
        (("sdk_policy", "max_turns"), True),
        (("sdk_policy", "max_turns"), 129),
        (("sdk_policy", "client_max_retries"), False),
        (("sdk_policy", "sdk_paid_retries"), True),
        (("sdk_policy", "framework"), "alternate"),
    ],
)
def test_policy_uses_captured_schema_and_strict_fixed_values(content, path, value):
    policy = strict_json(content[3]["model-policy"])
    cursor = policy
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = value
    change(content, "model-policy", policy)
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


def test_distinct_artifacts_are_parsed_and_hashed_once(content, monkeypatch):
    calls = []
    original = owner.strict_json

    def counted(raw):
        calls.append(raw)
        return original(raw)

    monkeypatch.setattr(owner, "strict_json", counted)
    check(content)
    for raw in content[3].values():
        assert calls.count(raw) == 1


@pytest.mark.parametrize("depth,accepted", [(32, True), (33, False)])
def test_json_depth_boundary(content, depth, accepted):
    value = None
    for _ in range(depth - 1):
        value = [value]
    change(content, "model-schema", {"const": value})
    if accepted:
        assert check(content).artifacts
    else:
        with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
            check(content)


def test_aggregate_nodes_across_distinct_content_reject(content):
    change(content, "model-schema", {"const": [None] * 60000})
    tool = strict_json(content[3]["model-tools"])[0]
    tool["parameters"] = {"const": [None] * 50000}
    change(content, "model-tools", [tool])
    with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
        check(content)


@pytest.mark.parametrize("excess", [0, 1])
def test_aggregate_exact_node_boundary(content, excess):
    def count(value):
        if isinstance(value, dict):
            return 1 + sum(count(child) for child in value.values())
        if isinstance(value, list):
            return 1 + sum(count(child) for child in value)
        return 1

    other = sum(
        count(strict_json(raw)) for name, raw in content[3].items() if name != "model-schema"
    )
    change(content, "model-schema", {"const": [None] * (100000 - other - 2 + excess)})
    if excess:
        with pytest.raises(ValueError, match="^configuration_model_artifacts_content$"):
            check(content)
    else:
        assert check(content).artifacts
