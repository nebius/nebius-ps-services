"""Inert callback controls for the existing pure native-JSON boundaries."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_support import prompt_cache_contracts as cache
from ai_support import public_web_admission as web
from ai_support.agents import specialist_contracts as specialist
from ai_support.contracts import canonical_json


def foreign_value(markers, base=object):
    class ForeignMeta(type):
        def __eq__(cls, other):
            markers.append("class-equality")
            return False

        def __hash__(cls):
            markers.append("class-hash")
            return 1

        def __repr__(cls):
            markers.append("class-display")
            return "Foreign"

        def __str__(cls):
            markers.append("class-display")
            return "Foreign"

    class Foreign(base, metaclass=ForeignMeta):
        def __eq__(self, other):
            markers.append("value-equality")
            return False

        def __hash__(self):
            markers.append("value-hash")
            return 1

        def __bool__(self):
            markers.append("truthiness")
            return False

        def __iter__(self):
            markers.append("iteration")
            return iter(())

        def __len__(self):
            markers.append("length")
            return 0

        def __getitem__(self, key):
            markers.append("subscription")
            raise KeyError("inert")

        def items(self):
            markers.append("items")
            return ()

        def values(self):
            markers.append("values")
            return ()

        def keys(self):
            markers.append("keys")
            return ()

        def encode(self, *args, **kwargs):
            markers.append("encoding")
            return b"inert"

        def __int__(self):
            markers.append("integer-coercion")
            return 0

        def __float__(self):
            markers.append("float-coercion")
            return 0.0

        def __str__(self):
            markers.append("value-display")
            return "inert"

        def __repr__(self):
            markers.append("value-display")
            return "inert"

    return Foreign()


def web_arguments():
    return {
        "role_id": "knowledge-researcher",
        "role_profiles": [],
        "task": {"selected_tools": [], "required_tools": [], "verification_tools": []},
        "integration": None,
        "tools": [],
        "tool_profiles": [],
        "qualification": None,
        "current": {
            "authorized": True,
            "integration_available": False,
            "allowed_tools": [],
            "available_tool_ids": [],
            "revoked_tool_ids": [],
            "revoked_profile_ids": [],
            "policy_sha256": None,
        },
        "now": "2026-01-01T00:00:00Z",
    }


def binding_context(**changes):
    values = {
        "tenant_id": "tenant",
        "application_project_id": "project",
        "cloud_workspace_id": "workspace",
        "slots": (),
        "purpose_defaults": {},
        "eligible_selections": (),
    }
    return specialist.BindingContext(**(values | changes))


def rejected_without_callbacks(operation, markers, code=None):
    error = None
    try:
        operation()
    except ValueError as exc:
        error = exc
    assert markers == [], "Foreign callbacks reached: " + ", ".join(markers)
    assert error is not None, "Malformed foreign input was accepted"
    if code is not None:
        assert type(error) is specialist.SpecialistContractError and error.code == code


@pytest.mark.parametrize(
    "boundary",
    [
        "cache",
        "web",
        "snapshot",
        "registry",
        "profile",
        "slots",
        "eligible",
        "pair",
        "requested",
        "error-category",
    ],
)
def test_original_callback_boundary(boundary):
    markers = []
    value = foreign_value(markers, int if boundary == "snapshot" else object)
    owner = (
        specialist.SpecialistContracts()
        if boundary in ("registry", "profile", "requested")
        else None
    )
    if boundary == "cache":

        def operation():
            return cache.validate_cache_contract("ModelUsage", {"nested": value})

        code = None
    elif boundary == "web":
        arguments = web_arguments() | {"role_id": value}

        def operation():
            return web.admit(**arguments)

        code = None
    elif boundary == "snapshot":

        def operation():
            return specialist.BindingChoice("slot", "explicit", {"nested": value})

        code = "schema"
    elif boundary == "registry":

        def operation():
            return owner.validate_input("judge", {"nested": value})

        code = "schema"
    elif boundary == "profile":

        def operation():
            return owner.profile({"profile_id": value})

        code = "catalog"
    elif boundary == "slots":

        def operation():
            return binding_context(slots=value)

        code = "identity"
    elif boundary == "eligible":

        def operation():
            return binding_context(eligible_selections=value)

        code = "eligibility"
    elif boundary == "pair":

        def operation():
            return binding_context(eligible_selections=(value,))

        code = "eligibility"
    elif boundary == "requested":
        context = binding_context()

        def operation():
            return owner.choose_bindings(value, context)

        code = "graph"
    else:

        def operation():
            return specialist.SpecialistContractError(value)

        code = None
    rejected_without_callbacks(operation, markers, code)


@pytest.mark.parametrize("boundary", ["cache", "web", "snapshot", "registry"])
@pytest.mark.parametrize("kind", ["object", "str", "int", "float", "dict", "list", "tuple"])
def test_nested_foreign_values_and_subclasses_are_rejected_without_hooks(boundary, kind):
    markers = []
    base = {
        "object": object,
        "str": str,
        "int": int,
        "float": float,
        "dict": dict,
        "list": list,
        "tuple": tuple,
    }[kind]
    value = {"outer": [foreign_value(markers, base)]}
    if boundary == "cache":

        def operation():
            return cache.validate_cache_contract("ModelUsage", value)

        code = None
    elif boundary == "web":

        def operation():
            return web.admit(**(web_arguments() | {"qualification": value}))

        code = None
    elif boundary == "snapshot":

        def operation():
            return specialist.BindingChoice("slot", "explicit", value)

        code = "schema"
    else:
        owner = specialist.SpecialistContracts()

        def operation():
            return owner.validate_result("judge", value)

        code = "schema"
    rejected_without_callbacks(operation, markers, code)


@pytest.mark.parametrize("boundary", ["cache", "web", "snapshot", "registry"])
def test_foreign_keys_are_rejected_before_comparison_or_serialization(boundary):
    markers = []
    key = foreign_value(markers, str)
    value = {"nested": {key: None}}
    markers.clear()  # Dict construction is caller work, outside the boundary under test.
    if boundary == "cache":

        def operation():
            return cache.validate_cache_contract("ModelUsage", value)

        code = None
    elif boundary == "web":

        def operation():
            return web.admit(**(web_arguments() | {"qualification": value}))

        code = None
    elif boundary == "snapshot":

        def operation():
            return specialist.BindingChoice("slot", "explicit", value)

        code = "schema"
    else:
        owner = specialist.SpecialistContracts()

        def operation():
            return owner.validate_input("judge", value)

        code = "schema"
    rejected_without_callbacks(operation, markers, code)


@pytest.mark.parametrize("boundary", ["cache", "web", "snapshot", "registry"])
def test_preflight_precedes_serializer_or_registry_entry(boundary, monkeypatch):
    markers = []
    value = {"nested": foreign_value(markers)}

    def forbidden(*_args, **_kwargs):
        pytest.fail("Foreign input reached serializer or registry")

    if boundary == "cache":
        monkeypatch.setattr(cache, "canonical_json", forbidden)

        def operation():
            return cache.validate_cache_contract("ModelUsage", value)

        code = None
    elif boundary == "web":
        monkeypatch.setattr(web, "canonical_json", forbidden)

        def operation():
            return web.admit(**(web_arguments() | {"role_id": value}))

        code = None
    elif boundary == "snapshot":
        monkeypatch.setattr(specialist, "canonical_json", forbidden)

        def operation():
            return specialist.BindingChoice("slot", "explicit", value)

        code = "schema"
    else:
        owner = specialist.SpecialistContracts()
        monkeypatch.setattr(owner._registry, "validate", forbidden)

        def operation():
            return owner.validate_result("judge", value)

        code = "schema"
    rejected_without_callbacks(operation, markers, code)


def test_native_json_controls_preserve_canonical_bytes_and_snapshot_semantics():
    original = {"nested": [None, True, False, 0, -7, 0.25, "é"], "empty": {}}
    before = canonical_json(original)
    assert cache._json_record(original) is original
    choice = specialist.BindingChoice("slot", "explicit", original)
    assert canonical_json(choice.selection) == before
    original["nested"].append("caller mutation")
    assert canonical_json(choice.selection) == before
    detached = choice.selection
    detached["nested"].clear()
    assert canonical_json(choice.selection) == before
    arguments = web_arguments()
    before = canonical_json(arguments)
    first, second = web.admit(**arguments), web.admit(**arguments)
    assert first == second and first is not second
    assert canonical_json(arguments) == before


def test_specialist_shape_validators_keep_original_valid_object_identity():
    corpus = json.loads((Path(__file__).parents[1] / "slice021/corpus.json").read_bytes())
    owner = specialist.SpecialistContracts()
    for template, prefix in (
        ("decision-advisor", "Decision"),
        ("troubleshooter", "Troubleshooting"),
        ("judge", "Judge"),
    ):
        value = corpus["baselines"][prefix + "TaskInput"]
        before = canonical_json(value)
        assert owner.validate_input(template, value) is value
        assert canonical_json(value) == before


@pytest.mark.parametrize("factory", [list, tuple])
def test_native_specialist_outer_collection_choices_are_preserved(factory):
    context = binding_context(slots=factory(), eligible_selections=factory())
    assert context.slots == () and context.eligible_selections == ()
    owner = specialist.SpecialistContracts()
    with pytest.raises(specialist.SpecialistContractError) as error:
        owner.choose_bindings(factory(), context)
    assert error.value.code == "graph"


@pytest.mark.parametrize("boundary", ["cache", "web", "snapshot", "registry"])
def test_cycles_keep_existing_bounded_rejection(boundary):
    value = {"cycle": []}
    value["cycle"].append(value)
    if boundary == "cache":
        with pytest.raises(ValueError):
            cache.validate_cache_contract("ModelUsage", value)
    elif boundary == "web":
        with pytest.raises(ValueError, match="structural limits"):
            web.admit(**(web_arguments() | {"role_id": value}))
    elif boundary == "snapshot":
        with pytest.raises(specialist.SpecialistContractError) as error:
            specialist.BindingChoice("slot", "explicit", value)
        assert error.value.code == "schema"
    else:
        with pytest.raises(specialist.SpecialistContractError) as error:
            specialist.SpecialistContracts().validate_input("judge", value)
        assert error.value.code == "schema"


def test_public_web_exact_existing_depth_and_node_limits():
    value = None
    for _ in range(32):
        value = [value]
    web._json(value)
    with pytest.raises(ValueError, match="structural limits"):
        web._json([value])
    web._json([None] * 99999)
    with pytest.raises(ValueError, match="structural limits"):
        web._json([None] * 100000)


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_nonfinite_floats_remain_invalid(value):
    with pytest.raises(ValueError):
        cache._json_record({"number": value})
    with pytest.raises(specialist.SpecialistContractError):
        specialist.BindingChoice("slot", "explicit", {"number": value})
    with pytest.raises(ValueError):
        web._json({"number": value})


def test_public_web_still_rejects_finite_floats():
    with pytest.raises(ValueError, match="exact JSON scalar"):
        web._json({"number": 1.0})
