"""Synthetic dispatch originals linked to real Run and stream comparisons."""

import json
from dataclasses import replace

import pytest
from tests.unit.test_model_request_plan import request_case
from tests.unit.test_response_stream import EVENT_SCHEMA, frame, pin, state

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.model_request_plan import check_response_plan
from ai_support.response_dispatch import RequestArtifact, ResponseTransport, check_dispatched_stream


def dispatch():
    case = request_case(event_schema=EVENT_SCHEMA)
    approved, _ = check_response_plan(**case)
    received = json.dumps(approved, indent=2).encode()
    upstream = case["request_bytes"]
    prep = strict_json(case["prepared"])
    record = {
        **{
            key: prep[key]
            for key in (
                "request_id",
                "preparation_id",
                "binding",
                "model_binding",
                "coordinator",
                "plan_sha256",
                "reservation_id",
            )
        },
        "received_artifact_id": "original",
        "received_sha256": pin(received),
        "upstream_artifact_id": "final",
        "upstream_sha256": pin(upstream),
        "actual_input_tokens": case["actual_input_tokens"],
        "actual_request_bytes": len(upstream),
        "claimed_at": "2026-01-01T00:00:00Z",
    }
    ContractRegistry().validate("ModelDispatchEvidence", record)
    wire = case["current"].wire
    events = state()["events"]
    for event in events:
        if "item" in event:
            event["item"]["name"] = approved["tools"][0]["name"]
        if "response" in event:
            event["response"]["model"] = approved["model"]
    events[-1]["response"]["output"] = [events[-2]["item"]]
    return dict(
        prepared=case["prepared"],
        verified_preparation_sha256=case["verified_preparation_sha256"],
        dispatch=canonical_json(record),
        verified_dispatch_sha256=pin(canonical_json(record)),
        policy=case["policy"],
        observation=case["observation"],
        wire=wire,
        event_schema=canonical_json(EVENT_SCHEMA),
        event_schema_artifact_id=strict_json(wire)["event_schema_artifact_id"],
        received=RequestArtifact("original", received),
        upstream=RequestArtifact("final", upstream),
        transport=ResponseTransport(
            prep["request_id"], pin(upstream), tuple(map(frame, events)), lambda: True
        ),
    )


def reseal(source, kind, **changes):
    record = strict_json(source[kind])
    record.update(changes)
    source[kind] = canonical_json(record)
    key = "verified_dispatch_sha256" if kind == "dispatch" else "verified_preparation_sha256"
    source[key] = pin(source[kind])


def test_exact_observations_allow_syntax_differences_with_distinct_digests():
    source = dispatch()
    record = strict_json(source["dispatch"])
    assert record["received_sha256"] != record["upstream_sha256"]
    batch = check_dispatched_stream(**source)
    assert batch.request_id == record["request_id"] and batch.calls[0].name == "inspect_fixture"
    assert "Inspect fixture" not in repr(source["transport"]) + repr(source["received"])


@pytest.mark.parametrize(
    "key,value",
    [
        ("preparation_id", "other"),
        ("request_id", "other"),
        ("reservation_id", "other"),
        ("actual_input_tokens", 0),
        ("actual_request_bytes", 1),
        ("plan_sha256", "1" * 64),
        ("received_artifact_id", "elsewhere"),
        ("upstream_artifact_id", "elsewhere"),
        ("received_sha256", "0" * 64),
        ("upstream_sha256", "0" * 64),
        ("claimed_at", "2030-01-01T00:00:00Z"),
        ("claimed_at", "2031-01-01T00:00:00Z"),
    ],
)
def test_record_must_match_the_original_even_with_an_independent_seal(key, value):
    source = dispatch()
    reseal(source, "dispatch", **{key: value})
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


@pytest.mark.parametrize(
    "key,field",
    [("binding", "task_id"), ("model_binding", "binding_id"), ("coordinator", "lease_id")],
)
def test_foreign_execution_identity(key, field):
    source = dispatch()
    record = strict_json(source["dispatch"])
    reseal(source, "dispatch", **{key: {**record[key], field: "foreign"}})
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


@pytest.mark.parametrize("name", ["received", "upstream"])
def test_resealed_artifact_cannot_substitute_a_body(name):
    source = dispatch()
    new = strict_json(source[name].body)
    new["input"][0]["content"] = "other"
    raw = canonical_json(new)
    source[name] = replace(source[name], body=raw)
    changes = {name + "_sha256": pin(raw)}
    if name == "upstream":
        changes.update(actual_request_bytes=len(raw))
        source["transport"] = replace(source["transport"], upstream_sha256=pin(raw))
    reseal(source, "dispatch", **changes)
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


@pytest.mark.parametrize(
    "key",
    [
        "received",
        "upstream",
        "wire",
        "event_schema",
        "verified_dispatch_sha256",
        "verified_preparation_sha256",
        "dispatch",
        "prepared",
        "transport",
        "observation",
        "policy",
    ],
)
def test_required_independent_sources(key):
    source = dispatch()
    source[key] = None
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


@pytest.mark.parametrize("field,value", [("request_id", "other"), ("upstream_sha256", "0" * 64)])
def test_mismatch_precedes_any_transport_consumption(field, value):
    source = dispatch()

    def chunks():
        pytest.fail("consumed unbound stream")
        yield b""

    source["transport"] = replace(source["transport"], chunks=chunks(), **{field: value})
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


@pytest.mark.parametrize(
    "field,value",
    [
        ("planned_request_bytes", 1),
        ("tool_manifest_digest", "3" * 64),
        ("execution_policy_digest", "f" * 64),
        ("wire_contract_digest", "e" * 64),
        ("reserved_output_tokens", 1),
        ("plan_sha256", "4" * 64),
    ],
)
def test_original_plan_controls_both_verified_records(field, value):
    source = dispatch()
    reseal(source, "prepared", **{field: value})
    if field == "plan_sha256":
        reseal(source, "dispatch", plan_sha256=value)
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


def test_one_artifact_identity_cannot_resolve_to_two_distinct_bodies():
    source = dispatch()
    identity = source["received"].artifact_id
    source["upstream"] = replace(source["upstream"], artifact_id=identity)
    reseal(source, "dispatch", upstream_artifact_id=identity)
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)


def test_transport_failure_after_completed_stream_does_not_release_or_request_again():
    source = dispatch()
    closes = []

    def closed():
        closes.append(True)
        raise TimeoutError("synthetic deadline")

    source["transport"] = replace(source["transport"], closed=closed)
    with pytest.raises(ValueError, match="^Response dispatch rejected$"):
        check_dispatched_stream(**source)
    assert closes == [True]
