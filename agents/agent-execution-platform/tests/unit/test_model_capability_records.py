"""Detached structural records never qualify a model or issue capability authority."""

import builtins
import copy
import json
import socket
import subprocess
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from tests.unit.test_model_qualification import qualification_record

from ai_support.contracts import canonical_json
from ai_support.model_configurations import capability_records as records
from ai_support.model_configurations.capability_original import _records
from ai_support.model_configurations.capability_records import decode_capability_material


def test_empty_material_refuses():
    with pytest.raises(ValueError):
        decode_capability_material(b"{}")


def transport_material():
    """Invented detached bytes for structural tests, never actual owner custody."""
    q = qualification_record()
    q["started_at"] = "2030-01-01T00:00:02Z"
    chosen = {
        "model": {"model_id": "synthetic", "protocol": "responses"},
        "manifest": {
            "fixture_manifest_id": "fixture",
            "target_binding_id": "target",
            "implementation_sha256": "1" * 64,
            "executor_sha256": "2" * 64,
        },
    }
    attempt = {
        key: key
        for key in ("operation_id", "verification_id", "reservation_id", "attempt_id", "request_id")
    }
    attempt["request_sha256"] = "3" * 64
    claim = {"claimed_at": "2030-01-01T00:00:01Z", "execution_deadline": "2030-01-01T00:00:31Z"}
    report = {
        "response_sha256": "4" * 64,
        "observed_at": "2030-01-01T00:00:04Z",
        "usage": {
            "availability": "complete",
            "total_input_tokens": 2,
            "uncached_input_tokens": 2,
            "cache_read_input_tokens": 0,
            "cache_write_input_tokens": 0,
            "cache_write_breakdown": [],
            "output_tokens": 3,
            "billed_cost_microunits": 0,
            "billing_basis": "token",
            "pricing_revision": "synthetic-zero",
            "provider_receipt_ref": "synthetic-receipt",
        },
    }
    return _records(
        q, chosen, attempt, claim, "5" * 64, report, {"finished_at": "2030-01-01T00:00:03Z"}
    )


def rebound(value):
    value["subject_digest"] = records._hash(value["subject"])
    value["observation"]["subject_digest"] = value["subject_digest"]
    value["observation_digest"] = records._hash(value["observation"])
    return canonical_json(value)


def test_transport_material_is_detached_unavailable_and_not_authority():
    original = transport_material()
    decoded = decode_capability_material(original.canonical_bytes)
    assert decoded.digest == original.digest and len(decoded.canonical_bytes) < records.MAX_BYTES
    value = decoded.record
    assert value["observation"]["evidence_class"] == records.EVIDENCE_CLASS
    assert value["supported_settings"]["state"] == value["cache_options"]["state"] == "unavailable"
    assert value["supported_settings"]["settings_digest"] is None
    assert value["cache_options"]["capability_digest"] is None
    assert value["cache_options"]["options"] == []
    assert value["blocking_codes"] == list(records.BLOCKERS)
    assert all(item is None for item in value["observation"]["execution"].values())
    assert value["subject"]["release"]["adapter_digest"] is None
    assert value["subject"]["release"]["serializer_digest"] is None
    assert value["subject"]["release"]["declared_runtime_digest"] == "f" * 64
    value["cache_options"]["options"].append({"option_id": "invented"})
    assert decoded.record["cache_options"]["options"] == []
    with pytest.raises((FrozenInstanceError, AttributeError)):
        decoded.canonical_bytes = b"{}"
    assert not hasattr(decoded, "recheck") and not hasattr(decoded, "qualified_for_runtime")
    with pytest.raises(TypeError):
        records.CapabilityRecord()


@pytest.mark.parametrize(
    "path",
    [
        ("schema_version",),
        ("subject", "schema_version"),
        ("subject", "configuration", "revision"),
        ("subject", "connection", "revision"),
        ("subject", "release", "generation"),
        ("observation", "schema_version"),
        ("observation", "verifier", "version"),
        ("observation", "authority", "principal_revision"),
        ("observation", "usage", "total_input_tokens"),
    ],
)
@pytest.mark.parametrize("number", [1.0, True])
def test_raw_scalar_identity_is_not_coerced(path, number):
    value = transport_material().record
    cursor = value
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = number
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    with pytest.raises(ValueError):
        decode_capability_material(raw)


@pytest.mark.parametrize(
    "path",
    [
        (),
        ("subject",),
        ("subject", "configuration"),
        ("subject", "connection"),
        ("subject", "profile"),
        ("subject", "release"),
        ("subject", "request"),
        ("observation",),
        ("observation", "verifier"),
        ("observation", "authority"),
        ("observation", "execution"),
    ],
)
def test_closed_records_reject_unknown_fields_even_with_recomputed_digests(path):
    value = transport_material().record
    cursor = value
    for key in path:
        cursor = cursor[key]
    cursor["invented_original"] = "a" * 64
    with pytest.raises(ValueError):
        decode_capability_material(rebound(value))


@pytest.mark.parametrize(
    "change",
    [
        "settings",
        "settings-digest",
        "cache",
        "option",
        "execution",
        "class",
        "adapter",
        "serializer",
        "blockers",
    ],
)
def test_no_synthetic_transport_promotion(change):
    value = transport_material().record
    if change == "settings":
        value["supported_settings"]["state"] = "supported"
    elif change == "settings-digest":
        value["supported_settings"]["settings_digest"] = value["observation_digest"]
    elif change == "cache":
        value["cache_options"]["capability_digest"] = value["observation_digest"]
    elif change == "option":
        value["cache_options"]["options"] = [{"option_id": "off"}]
    elif change == "execution":
        value["observation"]["execution"]["process_generation"] = "invented"
    elif change == "class":
        value["observation"]["evidence_class"] = "executing_model"
    elif change in ("adapter", "serializer"):
        value["subject"]["release"][change + "_digest"] = value["subject"]["request"][
            "executor_implementation_sha256"
        ]
    else:
        value["blocking_codes"] = []
    with pytest.raises(ValueError):
        decode_capability_material(rebound(value))


@pytest.mark.parametrize(
    "change", ["unknown", "partial", "missing", "null", "paid", "receipt", "arithmetic", "write"]
)
def test_unknown_usage_is_never_zero_or_capability_evidence(change):
    value = transport_material().record
    usage = value["observation"]["usage"]
    if change in ("unknown", "partial"):
        usage["availability"] = "unavailable" if change == "unknown" else "partial"
    elif change == "missing":
        usage.pop("cache_read_input_tokens")
    elif change == "null":
        usage["cache_read_input_tokens"] = None
    elif change == "paid":
        usage["billed_cost_microunits"] = 1
    elif change == "receipt":
        usage["provider_receipt_ref"] = None
    elif change == "arithmetic":
        usage["total_input_tokens"] += 1
    else:
        usage["cache_write_input_tokens"] = 1
        usage["total_input_tokens"] += 1
    with pytest.raises(ValueError):
        decode_capability_material(rebound(value))


@pytest.mark.parametrize(
    "change",
    ["subject", "observation", "case", "cycle", "duplicate-case", "expiry", "renewal", "deadline"],
)
def test_digest_graph_case_and_deadline_joins(change):
    value = transport_material().record
    if change == "subject":
        value["subject"]["configuration"]["configuration_id"] = "changed"
        raw = canonical_json(value)
    elif change == "observation":
        value["observation"]["request_id"] = "changed"
        raw = canonical_json(value)
    else:
        if change == "case":
            value["observation"]["cases"][0]["request_sha256"] = "0" * 64
        elif change == "cycle":
            value["subject"]["observation_digest"] = value["observation_digest"]
        elif change == "duplicate-case":
            value["observation"]["cases"].append(copy.deepcopy(value["observation"]["cases"][0]))
        elif change == "expiry":
            value["observation"]["valid_until"] = value["observation"]["completed_at"]
        elif change == "renewal":
            value["observation"]["valid_until"] = "2031-01-01T00:00:00Z"
        else:
            value["observation"]["execution_deadline"] = value["observation"]["finished_at"]
        raw = rebound(value)
    with pytest.raises(ValueError):
        decode_capability_material(raw)


def test_completion_can_follow_execution_cutoff_without_extending_original_expiry():
    value = transport_material().record
    assert value["observation"]["completed_at"] > value["observation"]["execution_deadline"]
    assert (
        decode_capability_material(rebound(value)).record["observation"]["valid_until"]
        == value["observation"]["valid_until"]
    )


def test_exact_identity_bound_and_invalid_unicode():
    value = transport_material().record
    value["subject"]["tenant_id"] = "x" * 512
    assert decode_capability_material(rebound(value))
    for invalid in ("x" * 513, "", "bad\0identity"):
        value["subject"]["tenant_id"] = invalid
        with pytest.raises(ValueError):
            decode_capability_material(rebound(value))


@pytest.mark.parametrize(
    "raw", [b"{}\n", b'{"kind":"x","kind":"y"}', b'{"x":NaN}', b"\xff", bytearray(b"{}"), None]
)
def test_noncanonical_or_nonbyte_input_refuses(raw):
    with pytest.raises((ValueError, UnicodeError)):
        decode_capability_material(raw)


def test_byte_limit_precedes_parser_and_unrelated_parser_errors_propagate(monkeypatch):
    class ParserUnavailable(OSError):
        pass

    def broken(*args, **kwargs):
        raise ParserUnavailable("inert parser error")

    monkeypatch.setattr(records, "strict_json", broken)
    with pytest.raises(ValueError):
        decode_capability_material(b"x" * (records.MAX_BYTES + 1))
    with pytest.raises(ParserUnavailable):
        decode_capability_material(b"x" * records.MAX_BYTES)


def test_pure_record_decoding_performs_no_io(monkeypatch):
    raw = transport_material().canonical_bytes

    def forbidden(*args, **kwargs):
        pytest.fail("Pure diagnostic decoding performed I/O")

    with monkeypatch.context() as fence:
        fence.setattr(builtins, "open", forbidden)
        fence.setattr(Path, "open", forbidden)
        fence.setattr(socket, "socket", forbidden)
        fence.setattr(subprocess, "Popen", forbidden)
        observed = decode_capability_material(raw)
        assert observed.record["supported_settings"]["settings_digest"] is None
