"""Detached refusal controls; none of these records can establish authority."""

import copy
import json
from dataclasses import asdict

import pytest
from fastapi import HTTPException
from tests.fixtures.model_consumer_access import detached_snapshot, retained_snapshot
from tests.integration.backend.test_agent_drafts import settings

from ai_support.agents.activation_bindings import _settings_slot
from ai_support.agents.invocation_records import sha
from ai_support.agents.model_consumer_access import (
    ModelConsumerAuthority,
    admit_activation_model_consumer,
)
from ai_support.agents.specialist_contracts import SpecialistContracts
from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_configurations import consumer_access_sql
from ai_support.model_configurations.consumer_access_records import decode_envelope, decode_snapshot
from ai_support.model_configurations.consumer_access_sql import functions

CURRENT_SCHEMA_SHA256 = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
GENERATOR_BINDING = {
    "owner_role": "application_owner",
    "runtime_role": "application_runtime",
    "database_name": "application_db",
}
CONSUMED_SCHEMA_ROOTS = (
    "AgentProfileReference",
    "AgentSettings",
    "ModelConfigurationDraftApprovals",
    "ModelConnectionSettings",
    "ModelSelection",
    "ProjectModelDraftSourcePins",
    "ProjectModelPublication",
    "ProjectModelSettings",
)
# Independently frozen from the original guarded generator and schema baa84beb….
# These are source-generation oracles, not database or runtime qualification.
ORIGINAL_CONSUMED_CLOSURE_SHA256 = (
    "3afbf02af5c497a4d55f8de69715fb8002496dbc9e938c58c6fd4372d5ce3b7c"
)
ORIGINAL_FUNCTION_FINGERPRINTS = (
    (
        "model_consumer_ascii_json",
        "e2478a65f00395444cc0b868cdd18860dfe3ffbf85cb1d3a050ac68dcea567e3",
        "5088646395d51cd5264512d00e7b8ad06d85e1611c61af193cc0bac021d55431",
    ),
    (
        "model_consumer_mapping_bytes",
        "e031ce28af4f4596dbfdef8a46783fcd7a6b96b27aeaf2a6c50626f43a6e3c19",
        "589b351291fde8af39171a519a005565036e7d4febcba3189cab67aefb57c7dc",
    ),
    (
        "model_consumer_snapshot",
        "3948c16426bf248d0493417342a942a2b0a500a08ab875830258ba3b74bc065e",
        "6197089bb4eca4223ad0e84975eeb1938bac9df42aadc9ed92560af96705a116",
    ),
    (
        "model_consumer_activation_inputs",
        "805cd7482f95f30bdb7b3a1d43de5c927782aa19b1b3099ca80737885a43c707",
        "c18427386359ed60c6f39248f93b84c8773a7a20c74117d5fcf8e5aee1df1cb7",
    ),
    (
        "model_consumer_activation_recheck",
        "8e6fc43cc48690701c120c74c52e3b143f92f6ba76ae5936e2a6210bd27aa994",
        "a45eb9f90b823e03c18797ef5d244bf2c3f7b76161cc6438dade6329b48b66b3",
    ),
)


def consumed_schema_closure(schema):
    """Independent traversal of the frozen generator's selected definition roots."""
    definitions = schema["$defs"]
    names, pending = set(CONSUMED_SCHEMA_ROOTS), list(CONSUMED_SCHEMA_ROOTS)
    while pending:
        stack = [definitions[pending.pop()]]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                reference = value.get("$ref")
                if reference is not None:
                    assert reference.startswith("#/$defs/")
                    name = reference[8:]
                    if name not in names:
                        names.add(name)
                        pending.append(name)
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
    return {name: definitions[name] for name in sorted(names)}


def test_packaged_schema_pin_selects_exact_current_bytes():
    name = "schemas/domain.schema.json"
    current = (consumer_access_sql.DATA / name).read_bytes()
    assert consumer_access_sql.INPUT_SHA256[name] == CURRENT_SCHEMA_SHA256
    assert sha(current) == CURRENT_SCHEMA_SHA256
    assert consumer_access_sql._inputs()[name] == json.loads(current)


@pytest.mark.parametrize(
    "name",
    (
        "human-access.json",
        "agent-templates.json",
        "mandatory-duty-policy.json",
        "schemas/domain.schema.json",
    ),
)
def test_byte_changed_packaged_inputs_refuse_without_relaxing_pins(tmp_path, monkeypatch, name):
    for input_name in consumer_access_sql.INPUT_SHA256:
        target = tmp_path / input_name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((consumer_access_sql.DATA / input_name).read_bytes())
    target = tmp_path / name
    original = target.read_bytes()
    target.write_bytes(original + b"\n")
    assert json.loads(target.read_bytes()) == json.loads(original)
    expected_pins = dict(consumer_access_sql.INPUT_SHA256)
    monkeypatch.setattr(consumer_access_sql, "DATA", tmp_path)
    with pytest.raises(ValueError, match="^Model consumer packaged input changed$"):
        functions(GENERATOR_BINDING)
    assert expected_pins == consumer_access_sql.INPUT_SHA256


def test_current_consumed_schema_closure_matches_frozen_original():
    schema = consumer_access_sql._inputs()["schemas/domain.schema.json"]
    closure = consumed_schema_closure(schema)
    assert len(CONSUMED_SCHEMA_ROOTS) == 8 and len(closure) == 19
    assert sha(canonical_json(closure)) == ORIGINAL_CONSUMED_CLOSURE_SHA256


def test_generated_five_function_declarations_and_bodies_match_frozen_original():
    actual = []
    for function in functions(GENERATOR_BINDING):
        declaration = json.loads(json.dumps(asdict(function)))
        body = declaration.pop("body")
        actual.append((function.name, sha(canonical_json(declaration)), sha(body.encode())))
    assert tuple(actual) == ORIGINAL_FUNCTION_FINGERPRINTS


def raw(value):
    # Preserve raw integral floats for strict wire rejection tests.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


@pytest.mark.parametrize("authority", [None, {}, object(), {"authorized": True}])
def test_detached_values_cannot_enter(authority):
    with pytest.raises(ValueError):
        admit_activation_model_consumer(authority, "invocation")


def test_authority_has_no_public_constructor_or_restoration():
    with pytest.raises(TypeError):
        ModelConsumerAuthority()
    with pytest.raises(TypeError):
        ModelConsumerAuthority.__setstate__(object(), {})


def test_exact_pg_byte_digest_is_distinct_from_canonical_copy_and_original_digest():
    value = detached_snapshot()
    snapshot_raw = json.dumps(value, ensure_ascii=False).encode()
    assert snapshot_raw != canonical_json(value)
    assert value["invocation_original_sha256"] != value["invocation_bytes_sha256"]
    envelope = {
        "schema_version": 1,
        "snapshot": value,
        "snapshot_sha256": sha(snapshot_raw),
        "observed_at": "2026-12-13T10:00:01.000000Z",
    }
    decoded, digest, _ = decode_envelope(raw(envelope), snapshot_raw)
    assert decoded == value and digest == sha(snapshot_raw)
    decoded["slots"][0]["selection"]["configuration_id"] = "changed"
    assert decode_snapshot(snapshot_raw) == value
    envelope["snapshot_sha256"] = sha(canonical_json(value))
    with pytest.raises(ValueError):
        decode_envelope(raw(envelope), snapshot_raw)


@pytest.mark.parametrize(
    "key,value",
    [
        ("schema_version", True),
        ("invocation_head_revision", 1.0),
        ("cancellation_generation", False),
        ("backend_pid", 0),
        ("backend_pid", 2**31),
        ("transaction_id", "01"),
        ("transaction_id", str(2**64)),
        ("tenant_id", ""),
        ("expires_at", "2026-12-13T10:03:00.000000Z"),
    ],
)
def test_scalar_or_expiry_contradictions_refuse(key, value):
    record = detached_snapshot()
    record[key] = value
    with pytest.raises(ValueError):
        decode_snapshot(raw(record))


@pytest.mark.parametrize(
    "change",
    [
        "extra",
        "duplicate",
        "role",
        "purpose",
        "parent",
        "provenance",
        "tokens",
        "depth",
        "surrogate",
    ],
)
def test_closed_three_slot_projection_refuses(change):
    value = detached_snapshot()
    slot = value["slots"][1]
    if change == "extra":
        slot["authority"] = True
    elif change == "duplicate":
        value["slots"][1] = copy.deepcopy(value["slots"][0])
    elif change == "role":
        slot["slot"] = "helper"
    elif change == "purpose":
        slot["purpose"] = "general"
    elif change == "parent":
        slot["parent_agent_definition_id"] = "other"
    elif change == "provenance":
        slot["default_provenance"]["state"] = "absent"
    elif change == "tokens":
        slot["selection"]["settings"]["max_output_tokens"] = 1.0
    elif change == "surrogate":
        slot["definition"]["agent_definition_id"] = "\ud800"
    else:
        nested = {}
        for _ in range(25):
            nested = {"x": nested}
        value["unexpected"] = nested
    with pytest.raises((ValueError, UnicodeError)):
        decode_snapshot(raw(value))


def test_generated_surface_is_closed_and_no_new_runtime_helpers():
    selected = functions(
        {
            "owner_role": "application_owner",
            "runtime_role": "application_runtime",
            "database_name": "application_db",
        }
    )
    assert len(selected) == 5
    assert {f.name for f in selected if f.definer} == {
        "model_consumer_activation_inputs",
        "model_consumer_activation_recheck",
    }
    recheck = selected[-1].body
    assert "model_consumer_snapshot(p_tenant,p_project,p_invocation,p_original,false)" in recheck
    assert "pg_advisory_xact_lock" not in recheck and "FOR UPDATE" not in recheck


def test_existing_preparation_roundtrip_limits_the_numeric_domain():
    authored = settings()
    # A float and its integer alias have the same canonical digest. Preparation
    # still has to reject the float before accepting a retained digest.
    authored["safeguards"]["max_helpers"] = 0.0
    reference = {"candidate_digest": sha(canonical_json(authored))}
    with pytest.raises(HTTPException) as error:
        _settings_slot(
            "root", None, reference, authored, ContractRegistry(), SpecialistContracts(), {}
        )
    assert error.value.status_code == 422
    authored["safeguards"]["max_helpers"] = 0
    assert sha(canonical_json(authored)) == reference["candidate_digest"]
    slot = _settings_slot(
        "root", None, reference, authored, ContractRegistry(), SpecialistContracts(), {}
    )
    assert strict_json(slot.canonical_settings)["safeguards"]["max_helpers"] == 0
    assert type(strict_json(slot.canonical_settings)["safeguards"]["max_helpers"]) is int
    # Canonicalization alone cannot enforce field-specific numeric limits.
    authored["unresolved_numeric_leaf"] = 1e30
    assert strict_json(canonical_json(authored))["unresolved_numeric_leaf"] == 1e30


def test_retained_original_bytes_and_active_predecessor_are_detached_inputs_only():
    value = retained_snapshot()
    decoded = decode_snapshot(raw(value))
    assert decoded == value
    assert decoded["slots"][0]["active"]["configuration"]["desired_revision"] == 2
    assert decoded["slots"][0]["active"]["configuration"]["active_revision"] == 1
    assert "authority" not in decoded


@pytest.mark.parametrize(
    "change",
    [
        "base64-space",
        "base64-pad",
        "sha",
        "receipt",
        "extra-q",
        "foreign",
        "candidate",
        "pmp",
        "connection",
        "active-revision",
        "raw-bytes",
        "variant",
        "expiry",
    ],
)
def test_retained_malformed_or_contradictory_original_refuses_whole_read(change):
    import base64

    value = retained_snapshot()
    active = value["slots"][0]["active"]
    packed = active["qualification"]["canonical_bytes"]
    if change == "base64-space":
        packed["data"] += "\n"
    elif change == "base64-pad":
        packed["data"] += "="
    elif change == "sha":
        packed["sha256"] = "0" * 64
    elif change == "receipt":
        active["qualification"]["completion_sha256"] = "0" * 64
    elif change == "extra-q":
        active["qualification"]["authority"] = True
    elif change == "foreign":
        value["tenant_id"] = "other"
    elif change == "candidate":
        active["configuration"]["candidate_digest"] = "0" * 64
    elif change == "pmp":
        active["declaration"]["publication_id"] = "pmp:" + "0" * 64
    elif change == "connection":
        active["connection"]["revision"] = 2
    elif change == "active-revision":
        active["configuration"]["active_revision"] = 2
    elif change == "variant":
        active["code"] = "qualification_unavailable"
    elif change == "expiry":
        active["gateway"]["expires_at"] = "2026-12-13T09:59:59.000000Z"
    else:
        original = base64.b64decode(packed["data"]) + b" "
        packed["data"] = base64.b64encode(original).decode()
        packed["sha256"] = sha(original)
    with pytest.raises(ValueError):
        decode_snapshot(raw(value))
