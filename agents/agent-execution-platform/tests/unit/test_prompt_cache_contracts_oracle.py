"""Independent W-01-C16/PC-01 shape and generated-server-type oracles.

This draft is unadmitted. Run only after the coordinator owns/seals initial TDD.
Synthetic fixtures prove shape and local pure-code behavior, not authority,
provider access, native-adapter qualification, policy publication or accounting.
The immutable corpus has independently declared expected outcomes; no product
or design predicate produces an expectation.
"""

from __future__ import annotations

import builtins
import importlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import types
import typing
from copy import deepcopy
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[2]
CORPUS_PATH = PROJECT / "tests/fixtures/prompt_cache_contracts.json"
CORPUS = json.loads(CORPUS_PATH.read_text())
SHAPE_CASES = CORPUS["shape_cases"]
DEFINITIONS = (
    "CacheWriteUsage",
    "ModelUsage",
    "PromptCacheCapabilities",
    "PromptCacheChoice",
    "PromptCacheOption",
    "PromptCacheOptionsView",
    "PromptCachePolicy",
    "ResolvedPromptCache",
    "ServiceModelBinding",
    "ServiceModelCacheAdmission",
)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _mutable_ids(value):
    if isinstance(value, dict):
        return {id(value)} | set().union(*(_mutable_ids(v) for v in value.values()))
    if isinstance(value, list):
        return {id(value)} | set().union(*(_mutable_ids(v) for v in value))
    return set()


def _forbidden(*_args, **_kwargs):
    raise AssertionError("A pure cache predicate attempted an external effect")


def _invoke(monkeypatch, name, value):
    from ai_support import prompt_cache_contracts as owner

    before = deepcopy(value)
    with monkeypatch.context() as fence:
        fence.setattr(builtins, "open", _forbidden)
        fence.setattr(io, "open", _forbidden)
        fence.setattr(os, "open", _forbidden)
        fence.setattr(socket, "socket", _forbidden)
        fence.setattr(subprocess, "Popen", _forbidden)
        try:
            return owner.validate_cache_contract(name, value)
        finally:
            assert _json(value) == _json(before), "input changed on acceptance or denial"


def test_corpus_has_exact_ten_roots_and_independent_expected_outcomes():
    assert CORPUS["schema"] == "aep/prompt-cache-contract-corpus-v1"
    assert CORPUS["definitions"] == list(DEFINITIONS)
    assert len(SHAPE_CASES) == 174
    assert len({case["id"] for case in SHAPE_CASES}) == 174
    assert sum(case["accepted"] for case in SHAPE_CASES) == 29
    for name in DEFINITIONS:
        assert any(case["definition"] == name and case["accepted"] for case in SHAPE_CASES)
        assert any(case["definition"] == name and not case["accepted"] for case in SHAPE_CASES)
    assert all(type(case["accepted"]) is bool for case in SHAPE_CASES)


@pytest.mark.parametrize("case", SHAPE_CASES, ids=lambda case: case["id"])
def test_shape_oracle_and_immutable_inputs(case, monkeypatch):
    value = deepcopy(case["value"])
    if not case["accepted"]:
        with pytest.raises(ValueError):
            _invoke(monkeypatch, case["definition"], value)
        return
    result = _invoke(monkeypatch, case["definition"], value)
    assert type(result) is dict
    assert _json(result) == _json(value), "schema validation coerced or rewrote JSON"
    assert not (_mutable_ids(result) & _mutable_ids(value)), "returned aliases to input"
    result["_oracle_mutation"] = True
    assert "_oracle_mutation" not in value


@pytest.mark.parametrize(
    "name",
    ["", "ModelProfile", "../PromptCacheChoice", None, {}],
    ids=["empty-name", "unadmitted-model-profile", "path-like-name", "null-name", "object-name"],
)
def test_unrecognized_contract_names_fail_closed(name, monkeypatch):
    with pytest.raises(ValueError):
        _invoke(monkeypatch, name, {})


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), -float("inf"), b"bytes", {"set"}],
    ids=["nan", "positive-infinity", "negative-infinity", "bytes", "set"],
)
def test_non_json_values_fail(value):
    from ai_support import prompt_cache_contracts as owner

    # JSON serialization is deliberately not used for these non-JSON controls.
    record = {"billing_class": "30m", "tokens": value}
    with pytest.raises(ValueError):
        owner.validate_cache_contract("CacheWriteUsage", record)
    assert record["tokens"] is value


def _union(parts):
    return ("union", tuple(sorted(parts, key=repr)))


def _schema_type(node):
    if "$ref" in node:
        assert node["$ref"].startswith("#/$defs/")
        return ("reference", node["$ref"].split("/")[-1])
    if "enum" in node:
        return ("literal", tuple(sorted(repr(v) for v in node["enum"])))
    if "const" in node:
        return ("literal", (repr(node["const"]),))
    for keyword in ("anyOf", "oneOf"):
        if keyword in node:
            return _union([_schema_type(item) for item in node[keyword]])
    kind = node.get("type")
    if kind == "array":
        return ("list", _schema_type(node["items"]))
    if kind == "object":
        return (
            "object",
            tuple(sorted(node.get("required", []))),
            tuple(sorted((key, _schema_type(value)) for key, value in node["properties"].items())),
        )
    assert kind in {"string", "integer", "number", "boolean", "null"}, node
    return ("primitive", kind)


def _python_type(hint):
    origin = typing.get_origin(hint)
    if origin in {typing.Required, typing.NotRequired}:
        return _python_type(typing.get_args(hint)[0])
    if hint is typing.Any:
        pytest.fail("Generated cache types must not hide shape gaps behind Any")
    if typing.is_typeddict(hint):
        if hint.__name__ in DEFINITIONS:
            return ("reference", hint.__name__)
        fields = typing.get_type_hints(hint, include_extras=True)
        return (
            "object",
            tuple(sorted(hint.__required_keys__)),
            tuple(sorted((key, _python_type(value)) for key, value in fields.items())),
        )
    if origin is typing.Literal:
        return ("literal", tuple(sorted(repr(v) for v in typing.get_args(hint))))
    if origin in {typing.Union, types.UnionType}:
        return _union([_python_type(value) for value in typing.get_args(hint)])
    if origin is list:
        return ("list", _python_type(typing.get_args(hint)[0]))
    primitives = {
        str: "string",
        int: "integer",
        float: "number",
        bool: "boolean",
        type(None): "null",
    }
    assert hint in primitives, f"Unexpected generated field annotation: {hint!r}"
    return ("primitive", primitives[hint])


@pytest.mark.parametrize("name", DEFINITIONS, ids=DEFINITIONS)
def test_generated_server_types_preserve_canonical_structure(name):
    generated = importlib.import_module("ai_support.prompt_cache_types")
    definitions = json.loads((PROJECT / "docs/contracts/schemas/domain.schema.json").read_text())[
        "$defs"
    ]
    expected = definitions[name]
    actual = getattr(generated, name)
    assert typing.is_typeddict(actual)
    fields = typing.get_type_hints(actual, include_extras=True)
    assert set(fields) == set(expected["properties"])
    assert actual.__required_keys__ == frozenset(expected["required"])
    assert actual.__optional_keys__ == frozenset(set(fields) - set(expected["required"]))
    for field, node in expected["properties"].items():
        assert _python_type(fields[field]) == _schema_type(node), f"{name}.{field}"


def _generator_run(project):
    command = [
        sys.executable,
        "-B",
        str(project / "tools/prompt-cache-contracts/generate.py"),
        "--check",
    ]
    return subprocess.run(command, cwd=project, check=False, capture_output=True, text=True)


def test_generated_server_artifact_check_is_read_only():
    paths = [
        PROJECT / "docs/contracts/schemas/domain.schema.json",
        PROJECT / "src/ai_support/data/schemas/domain.schema.json",
        PROJECT / "src/ai_support/prompt_cache_types.py",
    ]
    before = {path: path.read_bytes() for path in paths}
    result = _generator_run(PROJECT)
    assert result.returncode == 0, "Declared server type generator --check failed"
    assert {path: path.read_bytes() for path in paths} == before


def test_generated_server_artifact_check_rejects_stale_bytes(tmp_path):
    # The generator is standalone stdlib code; only an isolated fixture copy changes.
    paths = (
        "tools/prompt-cache-contracts/generate.py",
        "docs/contracts/schemas/domain.schema.json",
        "src/ai_support/prompt_cache_types.py",
    )
    for relative in paths:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT / relative, target)
    target = tmp_path / "src/ai_support/prompt_cache_types.py"
    original = target.read_bytes()
    assert _generator_run(tmp_path).returncode == 0
    assert target.read_bytes() == original
    target.write_bytes(original + b"\n# independent stale-artifact control\n")
    stale = target.read_bytes()
    assert _generator_run(tmp_path).returncode != 0
    assert target.read_bytes() == stale, "--check rewrote the stale artifact"
