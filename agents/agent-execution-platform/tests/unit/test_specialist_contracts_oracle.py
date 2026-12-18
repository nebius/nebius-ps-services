"""Frozen SLICE-021 foundation oracle; no provider or runtime authority proof."""

import builtins
import hashlib
import importlib
import importlib.resources
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import traceback
import urllib.request
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path

import pytest

from ai_support.contracts import ContractRegistry, strict_json

PROJECT = Path(__file__).resolve().parents[2]
FIXTURES = PROJECT / "tests/slice021"
CORPUS_BYTES = (FIXTURES / "corpus.json").read_bytes()
assert (
    hashlib.sha256(CORPUS_BYTES).hexdigest()
    == "44d26badca0bc48ac72de496c1385e0b6a76419eba942b76c843e7346b0dd2e0"
)
CORPUS = json.loads(CORPUS_BYTES)
CATALOG_BYTES = (FIXTURES / "catalog.json").read_bytes()
assert hashlib.sha256(CATALOG_BYTES).hexdigest() == CORPUS["catalog_sha256"]
CATALOG = json.loads(CATALOG_BYTES)
VECTORS = CORPUS["vectors"]
NATIVE_INDICES = {272, 274, 276, 281, 284, 285}
INDICES = [
    i
    for i, v in enumerate(VECTORS)
    if v["consumer"] in {"backend", "backend_and_frontend"} and i not in NATIVE_INDICES
]
assert len(INDICES) == 272 and len({VECTORS[i]["id"] for i in INDICES}) == 272
WIRE = {row["id"]: row for row in CORPUS["wire_cases"]}
# The same five positive TaskLaunch examples as the frontend oracle. Match
# the entire frozen fixture call before supplying its synthetic limit.
_DECISION_LAUNCH = "08e1d228074315cd40dc7b9103422a8557d500a2b443d65079ba092d56a689d1"
CURRENT_BUDGET_CALLS = {
    "S21-SCHEMA-26-VALID--single": _DECISION_LAUNCH,
    "S21-ALIAS-07-launch-match--decision-advisor": _DECISION_LAUNCH,
    "S21-ALIAS-07-launch-match--troubleshooter": "aa6f849326e3baee105a9c152cc0171ef2fe7f1dd5bc907a946d947246e4fa24",
    "S21-ALIAS-07-launch-match--judge": "fc8c0170e215a1e2fab6cabcb22f5b49deaf90909b831b029556a7e1ebe7116a",
    "S21-JOINS-01-binding-reference--launch_valid": _DECISION_LAUNCH,
}
# The historical corpus stays byte-exact. Only these two complete calls may
# receive the current required correlation field; this is synthetic shape data,
# not an admitted ASA command or execution authority.
CURRENT_SUPPORT_CALLS = {
    "S21-JOINS-04-support-link--support_with_case": "eb900a54101adf0a02d8b6eebbadb282c054dd34e322339fbc6108c8da6907a5",
    "S21-JOINS-04-support-link--general_with_case": "2c5557f237369e04ae683942ff6d78cc0dd68fa3335b9d9187cf36ca95eaf213",
}
ERROR_CODES = {
    "schema",
    "catalog",
    "identity",
    "scope",
    "inactive",
    "graph",
    "purpose",
    "override",
    "selection",
    "eligibility",
}
MARKER = "S21_SYNTHETIC_VALUE_MUST_NOT_APPEAR"


def fixture_value(identifier, call, pins, kind):
    expected = pins.get(identifier)
    actual = hashlib.sha256(json.dumps(call, separators=(",", ":")).encode()).hexdigest()
    if expected is None or actual != expected:
        raise ValueError(f"Unrecognized historical {kind} call")
    return deepcopy(call["value"])


def current_budget_value(identifier, call):
    value = fixture_value(identifier, call, CURRENT_BUDGET_CALLS, "budget")
    value["budget"]["max_model_calls"] = 1
    return value


def budget_composition_controls(identifier, call):
    original = deepcopy(call)
    validate = ContractRegistry().validate
    with pytest.raises(ValueError):
        validate("TaskLaunch", call["value"])
    with pytest.raises(ValueError, match="Unrecognized historical budget call"):
        current_budget_value("unrecognized-vector", call)
    changed = deepcopy(call)
    changed["value"]["budget"]["max_model_calls"] = 1
    with pytest.raises(ValueError, match="Unrecognized historical budget call"):
        current_budget_value(identifier, changed)
    value = current_budget_value(identifier, call)
    for bound in (0, True, 10001):
        invalid = deepcopy(value)
        invalid["budget"]["max_model_calls"] = bound
        with pytest.raises(ValueError):
            validate("TaskLaunch", invalid)
    assert call == original
    return value


def current_support_value(identifier, call):
    value = fixture_value(identifier, call, CURRENT_SUPPORT_CALLS, "support")
    value["support_case"]["admission_command_id"] = "s21-synthetic-investigate-command"
    return value


def support_composition_controls(identifier, call):
    before = deepcopy(call)
    with pytest.raises(ValueError, match="Unrecognized historical support call"):
        current_support_value("unrecognized-vector", call)
    other = next(key for key in CURRENT_SUPPORT_CALLS if key != identifier)
    with pytest.raises(ValueError, match="Unrecognized historical support call"):
        current_support_value(other, call)
    for field, value in (
        ("admission_command_id", "caller-supplied-command"),
        ("case_generation", True),
        ("case_id", "another-case"),
        ("unexpected", "not-permitted"),
    ):
        changed = deepcopy(call)
        changed["value"]["support_case"][field] = value
        with pytest.raises(ValueError, match="Unrecognized historical support call"):
            current_support_value(identifier, changed)
    assert call == before


def binding_fixture():
    spec = importlib.util.spec_from_file_location(
        "s21_independent_binding_fixture", FIXTURES / "binding.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def product():
    # Missing implementation is a runtime RED after collection, never a
    # collection skip or a substituted reference implementation.
    module = importlib.import_module("ai_support.agents.specialist_contracts")
    assert Path(module.__file__).resolve() == PROJECT / "src/ai_support/agents/specialist_contracts.py"
    return module


def plain(value):
    if isinstance(value, Mapping):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def context_value(context):
    return {
        **{
            name: getattr(context, name)
            for name in ("tenant_id", "application_project_id", "cloud_workspace_id")
        },
        "slots": [
            {
                name: plain(getattr(slot, name))
                for name in (
                    "slot_id",
                    "role",
                    "parent_slot_id",
                    "definition",
                    "attachment",
                    "override_allowed",
                )
            }
            for slot in context.slots
        ],
        "purpose_defaults": plain(context.purpose_defaults),
        "eligible_selections": plain(context.eligible_selections),
    }


def error_contract(error, owner, expected=None):
    assert isinstance(error, owner.SpecialistContractError)
    assert isinstance(error, ValueError)
    assert isinstance(error.code, str) and error.code in ERROR_CODES
    if expected:
        assert error.code in expected
    assert isinstance(str(error), str) and 0 < len(str(error)) <= 512
    code = error.code
    with pytest.raises((AttributeError, TypeError)):
        error.code = "changed"
    assert error.code == code
    visible = "".join(traceback.format_exception(error))
    assert MARKER not in visible


def execute_binding(index, owner, variant=None):
    fixture = binding_fixture()
    case = fixture.scenario(index, CORPUS, CATALOG)
    if variant is not None:
        helper = next(row for row in case["slots"] if row["slot_id"] == "helper-1")
        requested_helper = next(row for row in case["requested"] if row["slot_id"] == "helper-1")
        if variant == "explicit-null-members":
            requested_helper["selection"] = deepcopy(case["models"]["explicit"])
            helper["definition"]["settings"]["model_selection"] = deepcopy(case["models"]["rich"])
            case["expected"]["helper-1"] = ("explicit", deepcopy(case["models"]["explicit"]))
        elif variant in {"saved-default", "saved-parent"}:
            helper["definition"]["settings"]["model_selection"] = None
            if variant == "saved-parent":
                case["defaults"]["code"] = None
            source, model = (
                ("purpose_default", "default")
                if variant == "saved-default"
                else ("parent", "parent")
            )
            case["expected"]["helper-1"] = (source, deepcopy(case["models"][model]))
        elif variant == "rich-parent":
            next(row for row in case["requested"] if row["slot_id"] == "root")["selection"] = (
                deepcopy(case["models"]["rich"])
            )
            case["expected"]["root"] = ("explicit", deepcopy(case["models"]["rich"]))
            case["expected"]["helper-1"] = ("parent", deepcopy(case["models"]["rich"]))
        else:
            raise AssertionError("Unknown independent subcase")
    original = deepcopy(
        {name: case[name] for name in ("requested", "slots", "scope", "defaults", "eligible")}
    )
    context = None
    before_context = None

    def invoke():
        nonlocal context, before_context
        context = owner.BindingContext(
            **case["scope"],
            slots=tuple(owner.TrustedBindingSlot(**row) for row in case["slots"]),
            purpose_defaults=case["defaults"],
            eligible_selections=tuple(case["eligible"]),
        )
        before_context = context_value(context)
        if case["after_context"] == "mutate_originals":
            case["slots"][1]["definition"]["settings"]["model_selection"] = deepcopy(
                case["models"]["explicit"]
            )
            case["defaults"]["code"]["settings"]["temperature"] = 0.25
            for purpose, selection in case["eligible"]:
                if purpose == "code":
                    selection["configuration_id"] = "s21-mutated-input"
            assert context_value(context) == before_context
        result = owner.SpecialistContracts().choose_bindings(case["requested"], context)
        assert isinstance(result, tuple)
        assert [choice.slot_id for choice in result] == [
            row["slot_id"] for row in case["requested"]
        ]
        for choice in result:
            assert {
                name
                for name in dir(choice)
                if not name.startswith("_") and not callable(getattr(choice, name))
            } == {"slot_id", "source", "selection"}
            source, selection = case["expected"][choice.slot_id]
            assert choice.source == source
            assert plain(choice.selection) == selection
            assert choice.selection is not selection
        if case["after_result"] == "mutate_returned":
            helper = next(choice for choice in result if choice.slot_id == "helper-1")
            helper.selection["settings"]["temperature"] = 0.01
            repeated = owner.SpecialistContracts().choose_bindings(case["requested"], context)
            assert (
                plain(next(choice for choice in repeated if choice.slot_id == "helper-1").selection)
                == case["models"]["rich"]
            )
        # Two originally equal choices must still have independent nested copies.
        equal = [choice for choice in result if choice.slot_id in {"root", "reviewer", "verifier"}]
        if len(equal) >= 2 and plain(equal[0].selection) == plain(equal[1].selection):
            assert equal[0].selection is not equal[1].selection
            assert equal[0].selection["settings"] is not equal[1].selection["settings"]
        return result

    try:
        if case["errors"] is not None:
            with pytest.raises(owner.SpecialistContractError) as caught:
                invoke()
            error_contract(caught.value, owner, case["errors"])
        else:
            invoke()
    finally:
        assert case["requested"] == original["requested"]
        assert case["scope"] == original["scope"]
        if case["after_context"] is None:
            assert {name: case[name] for name in ("slots", "defaults", "eligible")} == {
                name: original[name] for name in ("slots", "defaults", "eligible")
            }
        if context is not None and before_context is not None:
            assert context_value(context) == before_context
        assert (FIXTURES / "catalog.json").read_bytes() == CATALOG_BYTES


def execute_wire(index):
    row = WIRE[VECTORS[index]["id"]]
    for call in row["calls"]:
        value = deepcopy(call["value"])
        if row["id"] in CURRENT_BUDGET_CALLS:
            value = budget_composition_controls(row["id"], call)
        elif row["id"] in CURRENT_SUPPORT_CALLS:
            support_composition_controls(row["id"], call)
            missing_id = deepcopy(value)
            with pytest.raises(ValueError):
                ContractRegistry().validate("RunCreate", value)
            assert value == missing_id
            value = current_support_value(row["id"], call)
            reference = value["support_case"]
            assert ContractRegistry().validate("SupportCaseReference", reference) is reference
            if value["entry_point"] == "project_run":
                without_case = deepcopy(value)
                without_case["support_case"] = None
                assert ContractRegistry().validate("RunCreate", without_case) is without_case
        before = deepcopy(value)
        boundary, selector = call["boundary"], call["selector"]
        owner = None
        if boundary == "contract":
            validator = ContractRegistry().validate
        else:
            owner = product()
            consumer = owner.SpecialistContracts()
            validator = consumer.validate_input if boundary == "input" else consumer.validate_result
        try:
            if call["accepted"]:
                assert validator(selector, value) is value
            else:
                with pytest.raises(ValueError) as caught:
                    validator(selector, value)
                if owner is not None:
                    error_contract(caught.value, owner)
        finally:
            assert value == before


def no_effects(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("Unexpected external or persistence effect")

    original_open, original_io_open, original_os_open = builtins.open, io.open, os.open

    def read_descriptor(path, flags, *args, **kwargs):
        assert not flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC)
        return original_os_open(path, flags, *args, **kwargs)

    def read_only(original):
        def guarded(file, mode="r", *args, **kwargs):
            assert not any(flag in mode for flag in "wax+")
            return original(file, mode, *args, **kwargs)

        return guarded

    class NoEnvironment(dict):
        def __getitem__(self, key):
            raise AssertionError("Environment-selected source is forbidden")

        def get(self, key, default=None):
            raise AssertionError("Environment-selected source is forbidden")

    with monkeypatch.context() as scope:
        scope.setattr(socket, "socket", denied)
        scope.setattr(socket, "getaddrinfo", denied)
        scope.setattr(socket, "create_connection", denied)
        scope.setattr(urllib.request, "urlopen", denied)
        scope.setattr(subprocess, "Popen", denied)
        for name in (
            "system",
            "fork",
            "execv",
            "execve",
            "posix_spawn",
            "posix_spawnp",
            "mkdir",
            "makedirs",
            "remove",
            "unlink",
            "rmdir",
            "removedirs",
            "rename",
            "replace",
            "link",
            "symlink",
            "chmod",
            "chown",
            "utime",
            "truncate",
            "write",
        ):
            if hasattr(os, name):
                scope.setattr(os, name, denied)
        scope.setattr(os, "open", read_descriptor)
        scope.setattr(os, "environ", NoEnvironment())
        scope.setattr(builtins, "open", read_only(original_open))
        scope.setattr(io, "open", read_only(original_io_open))
        owner = product()
        consumer = owner.SpecialistContracts()
        profile = CATALOG["profiles"][0]
        assert consumer.profile(binding_fixture().profile_reference(profile)) == profile
        value = deepcopy(CORPUS["baselines"]["DecisionTaskInput"])
        assert consumer.validate_input("decision-advisor", value) is value
        execute_binding(125, owner)


@pytest.mark.parametrize("index", INDICES, ids=[VECTORS[i]["id"] for i in INDICES])
def test_specialist_contract_vector(index, monkeypatch):
    if VECTORS[index]["id"] in WIRE:
        execute_wire(index)
        return
    if 126 <= index <= 132:
        if index == 132:
            value = strict_json(json.dumps(CORPUS["baselines"]["DecisionTaskInput"]).encode())
            assert (
                product().SpecialistContracts().validate_input("decision-advisor", value) is value
            )
        else:
            data = {
                126: b'{"duplicate":1,"duplicate":2}',
                127: b'"\xff"',
                128: b"NaN",
                129: b"Infinity",
                130: b"-Infinity",
                131: b" " * (1024 * 1024 + 1) + b"0",
            }[index]
            if index == 131:
                # Both payloads are valid JSON; only the byte limit differs.
                assert json.loads(data) == 0
                assert strict_json(b" " * (1024 * 1024 - 1) + b"0") == 0
            with pytest.raises(ValueError):
                strict_json(data)
        return
    if index == 125:
        # A fresh process places the first import and first construction inside
        # sentinels, independently of every earlier parametrized case.
        script = "import runpy,sys,pytest; m=runpy.run_path(sys.argv[1]); m['no_effects'](pytest.MonkeyPatch())"
        subprocess.run(
            [sys.executable, "-B", "-c", script, str(Path(__file__).resolve())],
            cwd=PROJECT,
            check=True,
        )
        return
    owner = product()
    consumer = owner.SpecialistContracts()
    if index == 108:
        packaged = (
            importlib.resources.files("ai_support")
            .joinpath("data", "agent-templates.json")
            .read_bytes()
        )
        assert packaged == CATALOG_BYTES
        assert len(CATALOG["templates"]) == 5 and len(CATALOG["profiles"]) == 9
        assert len({row["profile_id"] for row in CATALOG["profiles"]}) == 9
    elif 109 <= index <= 117 or index == 121:
        profile_id = VECTORS[index]["vector"] if index != 121 else "coding"
        expected = next(row for row in CATALOG["profiles"] if row["profile_id"] == profile_id)
        reference = binding_fixture().profile_reference(expected)
        actual = consumer.profile(reference)
        assert actual == expected and actual is not expected
        assert actual["examples"] is not expected["examples"]
        actual["examples"].append("s21-mutated-returned-copy")
        assert consumer.profile(reference) == expected
    elif 118 <= index <= 120:
        reference = binding_fixture().profile_reference(CATALOG["profiles"][0])
        reference[{118: "profile_id", 119: "revision", 120: "digest"}[index]] = {
            118: "s21-unknown",
            119: 2,
            120: "f" * 64,
        }[index]
        before = deepcopy(reference)
        with pytest.raises(owner.SpecialistContractError) as caught:
            consumer.profile(reference)
        error_contract(caught.value, owner, {"catalog"})
        assert reference == before
    else:
        execute_binding(index, owner)
        for variant in {
            194: ("rich-parent",),
            204: ("explicit-null-members",),
            205: ("saved-default", "saved-parent"),
        }.get(index, ()):
            execute_binding(index, owner, variant)
