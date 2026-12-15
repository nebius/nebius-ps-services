"""Fixed component identity and current projection checks confer no authority."""

import copy
import hashlib
import io
import json

import pytest
from tests.unit.test_application_service_binding import profile

from ai_support import configuration
from ai_support import resource_contract as contract
from ai_support.contracts import ContractRegistry

DEFINITIONS = (
    "Binding",
    "BoundMethod",
    "ConditionCoverage",
    "MetricCoverage",
    "MetricSlot",
    "PlatformQualification",
    "PlatformTuple",
    "PressureCondition",
    "QualificationEvidenceRef",
    "RecoveryMetricRule",
    "ResourceDecision",
    "ResourceManagementPolicy",
    "ResourceObservation",
    "ResourceObservationBatch",
    "ResourceObservationReceipt",
    "ResourceQuantities",
    "ResourceRecoveryPolicy",
    "ResourceWatermarks",
    "ResourceWorkloadProfile",
    "RunResourceReservation",
)


@pytest.fixture
def schema():
    return ContractRegistry().schema


def test_configuration_refuses_changed_resource_definition_before_compilation(monkeypatch):
    schema = copy.deepcopy(ContractRegistry().schema)
    schema["$defs"]["ResourceManagementPolicy"]["description"] = "changed contract"
    compiled = []
    monkeypatch.setattr(
        configuration, "_compile_validated_resource_policy", lambda **_: compiled.append(True)
    )
    with pytest.raises(ValueError, match="Resource contract"):
        configuration.agent_configuration_profile_policy(profile(), schema=schema)
    assert compiled == []


@pytest.mark.parametrize("name", DEFINITIONS)
@pytest.mark.parametrize("change", ["content", "missing", "reference"])
def test_every_selected_definition_change_refuses_before_compilation(
    schema, name, change, monkeypatch
):
    if change == "missing":
        del schema["$defs"][name]
    elif change == "reference":
        schema["$defs"][name]["$ref"] = "https://invalid.example/never-resolve"
    else:
        schema["$defs"][name]["description"] = "different"
    monkeypatch.setattr(
        configuration,
        "_compile_validated_resource_policy",
        lambda **_: pytest.fail("compiled changed contract"),
    )
    with pytest.raises(ValueError, match="Resource contract projection"):
        configuration.agent_configuration_profile_policy(profile(), schema=schema)


@pytest.mark.parametrize("key", ["$schema", "$id", "title", "description"])
@pytest.mark.parametrize("change", ["missing", "changed"])
def test_every_root_identity_field_is_fixed(schema, key, change):
    if change == "missing":
        del schema[key]
    else:
        schema[key] += "changed"
    with pytest.raises(ValueError, match="Resource contract projection"):
        contract.require_current_resource_contract(schema)


def test_projection_matches_independent_selected_identity_and_leaves_input_unchanged(
    schema, monkeypatch
):
    before = copy.deepcopy(schema)
    projection = {key: schema[key] for key in ("$schema", "$id", "title", "description")}
    projection["$defs"] = {name: schema["$defs"][name] for name in DEFINITIONS}
    raw = json.dumps(
        projection, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")
    assert len(raw) == 27202
    assert (
        hashlib.sha256(raw).hexdigest()
        == "e4ca3ea78c7e402fbefedf06d09e3ff8d31c68ded786a71394eaec454467894e"
    )
    monkeypatch.setattr(contract, "files", lambda *_: pytest.fail("pure check read a resource"))
    assert contract.require_current_resource_contract(schema) is None
    assert schema == before


def test_unrelated_authored_definitions_may_evolve_without_substitution(schema):
    schema["$defs"]["AgentSettings"]["description"] = "new ASA contract"
    schema["$defs"]["RegistryResourceFuture"] = {"type": "object"}
    contract.require_current_resource_contract(schema)
    resources, budgets = configuration.agent_configuration_profile_policy(profile(), schema=schema)
    assert resources and budgets
    # Existing resource APIs continue refusing any changed whole-file input.
    from tests.unit.test_resource_policy import compile_policy, policy

    with pytest.raises(ValueError):
        compile_policy(policy(), json.dumps(schema).encode())


@pytest.mark.parametrize("bad", [None, [], {}, {"$defs": []}])
def test_invalid_schema_shape_is_refused(bad):
    with pytest.raises(ValueError, match="Resource contract projection"):
        contract.require_current_resource_contract(bad)


@pytest.mark.parametrize(
    "kind", ["extra-root", "wide", "deep", "cycle", "text", "integer", "nonfinite", "object", "key"]
)
def test_selected_input_is_bounded_before_serialization(schema, kind):
    if kind == "extra-root":
        schema["extra"] = None
    else:
        value = schema["$defs"]["Binding"]
        if kind == "wide":
            value["x"] = [None] * 27203
        elif kind in {"deep", "cycle"}:
            nested = []
            value["x"] = nested
            if kind == "cycle":
                nested.append(nested)
            else:
                for _ in range(34):
                    inner = []
                    nested.append(inner)
                    nested = inner
        elif kind == "text":
            value["x"] = "x" * 27203
        elif kind == "integer":
            value["x"] = 2**10000
        elif kind == "nonfinite":
            value["x"] = float("nan")
        elif kind == "object":
            value["x"] = object()
        else:
            value[1] = None
    with pytest.raises(ValueError, match="Resource contract projection"):
        contract.require_current_resource_contract(schema)


def test_default_registry_is_resolved_once_and_same_schema_reaches_all_consumers(
    schema, monkeypatch
):
    calls = []

    class Registry:
        def __init__(self):
            calls.append("registry")
            self.schema = schema

    monkeypatch.setattr(configuration, "ContractRegistry", Registry)
    seen = []
    monkeypatch.setattr(
        configuration, "_check_project_model_publications", lambda _, *, schema: seen.append(schema)
    )
    monkeypatch.setattr(
        configuration, "_check_native_resource_reviews", lambda _, *, schema: seen.append(schema)
    )
    value = profile()
    value["spec"]["native_resource_reviews"] = []
    resources, budgets = configuration.agent_configuration_profile_policy(value)
    assert resources and budgets and calls == ["registry"]
    assert len(seen) == 2 and all(item is schema for item in seen)


def test_explicit_current_registry_uses_actual_profile_admission(schema, monkeypatch):
    registry = ContractRegistry()
    registry.schema = schema
    monkeypatch.setattr(configuration, "ContractRegistry", lambda: pytest.fail("resolved twice"))
    resources, budgets = configuration.agent_configuration_profiles(profile(), registry=registry)
    assert resources and budgets


@pytest.mark.parametrize("fault", ["missing", "truncated", "altered", "oversize"])
def test_fixed_asset_refuses_missing_or_changed_bytes_without_fallback(fault, monkeypatch):
    original = contract.load_resource_contract_schema()
    payload = {
        "truncated": original[:-1],
        "altered": b"!" + original[1:],
        "oversize": original + b"x",
    }.get(fault)
    reads = []

    class Reader(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    class Asset:
        def joinpath(self, name):
            assert name == "data/schemas/resource-control-v1.schema.json"
            return self

        def open(self, mode):
            assert mode == "rb"
            if fault == "missing":
                raise FileNotFoundError
            return Reader(payload)

    monkeypatch.setattr(
        contract,
        "files",
        lambda package: Asset() if package == "ai_support" else pytest.fail("wrong package"),
    )
    with pytest.raises(ValueError, match="Resource contract asset rejected"):
        contract.load_resource_contract_schema()
    assert reads == ([] if fault == "missing" else [1415757])


def test_packaged_asset_is_exact_and_loader_has_no_selector():
    raw = contract.load_resource_contract_schema()
    assert len(raw) == 1415756
    assert (
        hashlib.sha256(raw).hexdigest()
        == "baa84bebc4f219859bd26b079c32e98ce00e7b5eabcc1fdfbb3f4b6bb28d54fa"
    )
    with pytest.raises(TypeError):
        contract.load_resource_contract_schema("alternate")
