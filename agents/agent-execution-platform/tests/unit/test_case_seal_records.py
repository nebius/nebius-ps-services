"""Literal wire and refusal oracles for inert Case seal records."""

import asyncio
import builtins
import hashlib
import json
import socket
import time
import uuid
from datetime import datetime
from pathlib import Path

import pytest

from ai_support import contracts
from ai_support.cases import seal_records as codec

REQUEST = (
    b'{"expected_last_sequence":3,"schema_version":1,'
    b'"terminal_transition_id":"00112233-4455-6677-8899-aabbccddeeff",'
    b'"workflow_binding_id":"binding"}'
)
REQUEST_DIGEST = "c2b9c0629e23e4b0db5450c3f48f819c1ed21f5c800247f2a2c4541063970cbf"
RETRY = (
    b'{"case_id":"Case_1.~","expected_last_sequence":3,"generation":1,'
    b'"observed_last_sequence":4,"resolved_through_sequence":4,"schema_version":1,'
    b'"status":"retry_drain","terminal_transition_id":"00112233-4455-6677-8899-aabbccddeeff",'
    b'"workflow_binding_id":"binding"}'
)
SEALED = (
    b'{"application_project_id":"project","case_id":"Case_1.~",'
    b'"committed_at":"2024-02-28T23:59:59.123456Z","deployment_id":"deployment",'
    b'"environment_id":"environment","event_id":"00112233-4455-6677-8899-aabbccddeeff",'
    b'"event_sequence":1,"expected_last_sequence":3,"generation":1,'
    b'"notification_expires_at":"2024-02-29T23:59:59.123456Z",'
    b'"notification_id":"00000000-0000-0000-0000-000000000000",'
    b'"notification_original_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
    b'"phase":"unresolved",'
    b'"producer_admission_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",'
    b'"projection_version":1,"reason_code":"initial_create_rejected",'
    b'"request_sha256":"c2b9c0629e23e4b0db5450c3f48f819c1ed21f5c800247f2a2c4541063970cbf",'
    b'"schema_version":1,"status":"sealed","tenant_id":"tenant",'
    b'"terminal_transition_id":"00112233-4455-6677-8899-aabbccddeeff",'
    b'"transition_sequence":4,"workflow_binding_id":"binding"}'
)
SCOPE = {
    "deployment_id": "deployment",
    "environment_id": "environment",
    "tenant_id": "tenant",
    "application_project_id": "project",
}


class BytesSubclass(bytes):
    pass


class DictSubclass(dict):
    pass


class IntSubclass(int):
    pass


class StringSubclass(str):
    pass


def wire(value):
    """Independent JSON spelling: preserve floats and invalid scalar spellings."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def context(**changes):
    return {
        "request_bytes": REQUEST,
        "case_id": "Case_1.~",
        "expected_scope": dict(SCOPE),
        **changes,
    }


def refusal(call, code, status):
    with pytest.raises(codec.SealRecordError) as error:
        call()
    assert error.value.code == code
    assert error.value.status == status
    assert str(error.value) == code
    assert error.value.args == (code,)
    return error.value


def reject_response(value, **changes):
    refusal(
        lambda: codec.encode_response(value, **context(**changes)), "case_seal_response_record", 500
    )
    refusal(
        lambda: codec.decode_response(wire(value), **context(**changes)),
        "case_seal_response_record",
        500,
    )


def test_independent_literal_request_and_digest():
    assert hashlib.sha256(REQUEST).hexdigest() == REQUEST_DIGEST
    assert codec.encode_request(json.loads(REQUEST)) == REQUEST
    assert codec.decode_request(REQUEST) == json.loads(REQUEST)


@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
def test_independent_literal_response_both_directions(raw):
    assert codec.decode_response(raw, **context()) == json.loads(raw)
    assert codec.encode_response(json.loads(raw), **context()) == raw


@pytest.mark.parametrize("field", sorted(json.loads(REQUEST)))
def test_request_missing_field(field):
    value = json.loads(REQUEST)
    del value[field]
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)
    refusal(lambda: codec.decode_request(wire(value)), "case_seal_request_record", 422)


@pytest.mark.parametrize(
    "raw,field",
    [(raw, field) for raw in (RETRY, SEALED) for field in sorted(json.loads(raw))],
    ids=[
        f"{json.loads(raw)['status']}-{field}"
        for raw in (RETRY, SEALED)
        for field in sorted(json.loads(raw))
    ],
)
def test_response_every_missing_field(raw, field):
    value = json.loads(raw)
    del value[field]
    reject_response(value)


@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
@pytest.mark.parametrize("extra", ["unexpected", "receipt", "scope", "authority"])
def test_response_extra_field(raw, extra):
    value = json.loads(raw)
    value[extra] = None
    reject_response(value)


@pytest.mark.parametrize(
    "field",
    sorted(set(json.loads(SEALED)) - set(json.loads(RETRY))),
)
def test_retry_rejects_each_sealed_only_field(field):
    value = json.loads(RETRY)
    value[field] = json.loads(SEALED)[field]
    reject_response(value)


@pytest.mark.parametrize("field", ["observed_last_sequence", "resolved_through_sequence"])
def test_sealed_rejects_each_retry_only_field(field):
    value = json.loads(SEALED)
    value[field] = 3
    reject_response(value)


@pytest.mark.parametrize("value", [None, [], True, DictSubclass(json.loads(REQUEST)), {"extra": 1}])
def test_request_encoder_requires_closed_plain_object(value):
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)


def test_request_extra_field():
    value = {**json.loads(REQUEST), "unexpected": 1}
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)
    refusal(lambda: codec.decode_request(wire(value)), "case_seal_request_record", 422)


@pytest.mark.parametrize("field", ["schema_version", "expected_last_sequence"])
@pytest.mark.parametrize("invalid", [True, False, 1.0, "1", None, 0, -1])
def test_request_integer_exact_types_and_lower_bounds(field, invalid):
    value = {**json.loads(REQUEST), field: invalid}
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)
    refusal(lambda: codec.decode_request(wire(value)), "case_seal_request_record", 422)


@pytest.mark.parametrize("invalid", [9007199254740991, 9007199254740992, IntSubclass(3)])
def test_request_integer_upper_bound_and_subclass(invalid):
    value = {**json.loads(REQUEST), "expected_last_sequence": invalid}
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)


def test_request_schema_version_is_fixed():
    value = {**json.loads(REQUEST), "schema_version": 2}
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)
    refusal(lambda: codec.decode_request(wire(value)), "case_seal_request_record", 422)


def test_raw_safe_integer_range_is_distinct_from_field_range():
    refusal(
        lambda: codec.decode_request(REQUEST.replace(b'":3,', b'":9007199254740991,')),
        "case_seal_request_record",
        422,
    )
    refusal(
        lambda: codec.decode_request(REQUEST.replace(b'":3,', b'":9007199254740992,')),
        "case_seal_request_encoding",
        400,
    )


@pytest.mark.parametrize("sequence", [1, 9007199254740990])
def test_request_sequence_boundaries_and_reserved_terminal_increment(sequence):
    request = {**json.loads(REQUEST), "expected_last_sequence": sequence}
    request_bytes = wire(request)
    assert codec.encode_request(request) == request_bytes
    assert codec.decode_request(request_bytes) == request
    value = {
        **json.loads(SEALED),
        "expected_last_sequence": sequence,
        "transition_sequence": sequence + 1,
        "request_sha256": hashlib.sha256(request_bytes).hexdigest(),
    }
    assert codec.decode_response(wire(value), **context(request_bytes=request_bytes)) == value
    assert codec.encode_response(value, **context(request_bytes=request_bytes)) == wire(value)


@pytest.mark.parametrize(
    "raw,field",
    [
        (RETRY, field)
        for field in (
            "schema_version",
            "generation",
            "expected_last_sequence",
            "observed_last_sequence",
            "resolved_through_sequence",
        )
    ]
    + [
        (SEALED, field)
        for field in (
            "schema_version",
            "generation",
            "expected_last_sequence",
            "transition_sequence",
            "projection_version",
            "event_sequence",
        )
    ],
    ids=lambda value: value if type(value) is str else json.loads(value)["status"],
)
@pytest.mark.parametrize("invalid", [True, 1.0, "1", -1, 9007199254740992])
def test_response_integer_fields_are_strict(raw, field, invalid):
    reject_response({**json.loads(raw), field: invalid})


@pytest.mark.parametrize(
    "raw,field,invalid",
    [
        (SEALED, "schema_version", 2),
        (SEALED, "generation", 2),
        (SEALED, "projection_version", 2),
        (SEALED, "event_sequence", 2),
        (SEALED, "transition_sequence", 3),
        (SEALED, "transition_sequence", 5),
        (RETRY, "observed_last_sequence", 9007199254740991),
        (RETRY, "resolved_through_sequence", 9007199254740991),
    ],
    ids=[
        "schema",
        "generation",
        "projection",
        "event",
        "transition-low",
        "transition-high",
        "observed-high",
        "resolved-high",
    ],
)
def test_response_fixed_values_and_reserved_sequence(raw, field, invalid):
    reject_response({**json.loads(raw), field: invalid})


@pytest.mark.parametrize("text", ["é雪😀", "line\n\r\t\b\f\x01", "x" * 512, "\x01" * 512])
def test_case_text_unicode_controls_and_maximum(text):
    request = {**json.loads(REQUEST), "workflow_binding_id": text}
    raw = wire(request)
    assert len(raw) < 4096  # No valid exactly-4096-byte request is invented.
    assert codec.encode_request(request) == raw
    assert codec.decode_request(raw) == request
    scope = dict.fromkeys(SCOPE, text)
    retry = {**json.loads(RETRY), "workflow_binding_id": text}
    assert (
        codec.decode_response(wire(retry), **context(request_bytes=raw, expected_scope=scope))
        == retry
    )


def test_unicode_and_escaped_control_scope_in_sealed_record():
    scope = dict.fromkeys(SCOPE, "雪😀\n\t\x01")
    value = {**json.loads(SEALED), **scope}
    assert codec.decode_response(wire(value), **context(expected_scope=scope)) == value
    assert codec.encode_response(value, **context(expected_scope=scope)) == wire(value)


@pytest.mark.parametrize(
    "invalid",
    ["", "x" * 513, "nul\x00value", "\ud800", "\udfff", 1, None, StringSubclass("binding")],
)
def test_case_text_invalid_encoder_values(invalid):
    request = {**json.loads(REQUEST), "workflow_binding_id": invalid}
    refusal(lambda: codec.encode_request(request), "case_seal_request_record", 422)
    value = {**json.loads(RETRY), "workflow_binding_id": invalid}
    refusal(lambda: codec.encode_response(value, **context()), "case_seal_response_record", 500)


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "x" * 513,
        "a/b",
        "a%2Fb",
        "é",
        "a b",
        "a\n",
        "a\x00",
        "\ud800",
        None,
        StringSubclass("Case_1.~"),
    ],
)
def test_case_path_and_expected_case_refusals(invalid):
    refusal(
        lambda: codec.encode_response({**json.loads(RETRY), "case_id": invalid}, **context()),
        "case_seal_response_record",
        500,
    )
    refusal(
        lambda: codec.decode_response(RETRY, **context(case_id=invalid)),
        "case_seal_response_record",
        500,
    )


@pytest.mark.parametrize("case_id", ["Aaz09._~-", "x" * 512])
def test_case_id_permitted_ascii(case_id):
    value = {**json.loads(RETRY), "case_id": case_id}
    assert codec.encode_response(value, **context(case_id=case_id)) == wire(value)


@pytest.mark.parametrize(
    "invalid",
    [
        "",
        "00112233-4455-6677-8899-AABBCCDDEEFF",
        "00112233445566778899aabbccddeeff",
        "g0112233-4455-6677-8899-aabbccddeeff",
        "00112233-4455-6677-8899-aabbccddeeff\n",
        None,
    ],
)
def test_uuid_exact_shape(invalid):
    refusal(
        lambda: codec.encode_request({**json.loads(REQUEST), "terminal_transition_id": invalid}),
        "case_seal_request_record",
        422,
    )
    for field in ("event_id", "notification_id", "terminal_transition_id"):
        reject_response({**json.loads(SEALED), field: invalid})


def test_uuid_has_no_version_variant_or_cross_field_uniqueness_rule():
    same = "ffffffff-ffff-ffff-ffff-ffffffffffff"
    request = {**json.loads(REQUEST), "terminal_transition_id": same}
    raw = wire(request)
    value = {
        **json.loads(SEALED),
        "terminal_transition_id": same,
        "event_id": same,
        "notification_id": same,
        "request_sha256": hashlib.sha256(raw).hexdigest(),
    }
    assert codec.encode_response(value, **context(request_bytes=raw)) == wire(value)


@pytest.mark.parametrize(
    "field", ["notification_original_sha256", "producer_admission_sha256", "request_sha256"]
)
@pytest.mark.parametrize("invalid", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, None])
def test_digest_exact_shape(field, invalid):
    reject_response({**json.loads(SEALED), field: invalid})


def test_exact_request_digest_correspondence():
    reject_response({**json.loads(SEALED), "request_sha256": "0" * 64})


@pytest.mark.parametrize(
    "observed,resolved,accepted",
    [
        (3, 0, True),
        (3, 2, True),
        (3, 3, False),
        (4, 0, True),
        (4, 3, True),
        (4, 4, True),
        (2, 1, False),
        (2, 2, False),
        (3, 4, False),
        (4, 5, False),
        (0, 0, False),
        (9007199254740990, 9007199254740990, True),
    ],
)
def test_retry_matrix(observed, resolved, accepted):
    value = {
        **json.loads(RETRY),
        "observed_last_sequence": observed,
        "resolved_through_sequence": resolved,
    }
    if accepted:
        assert codec.encode_response(value, **context()) == wire(value)
        assert codec.decode_response(wire(value), **context()) == value
    else:
        reject_response(value)


@pytest.mark.parametrize(
    "field,replacement",
    [
        ("workflow_binding_id", "other"),
        ("terminal_transition_id", "00000000-0000-0000-0000-000000000000"),
        ("expected_last_sequence", 4),
    ],
)
@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
def test_request_field_correspondence(raw, field, replacement):
    reject_response({**json.loads(raw), field: replacement})
    request_bytes = wire({**json.loads(REQUEST), field: replacement})
    reject_response(json.loads(raw), request_bytes=request_bytes)


@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
def test_case_correspondence(raw):
    reject_response({**json.loads(raw), "case_id": "other"})
    reject_response(json.loads(raw), case_id="other")


@pytest.mark.parametrize("field", sorted(SCOPE))
def test_scope_correspondence_and_closed_context(field):
    reject_response({**json.loads(SEALED), field: "other"})
    reject_response(json.loads(SEALED), expected_scope={**SCOPE, field: "other"})
    for raw in (RETRY, SEALED):
        missing = dict(SCOPE)
        del missing[field]
        reject_response(json.loads(raw), expected_scope=missing)
        for invalid in (None, "", "x" * 513, "\x00", "\ud800", StringSubclass("scope")):
            refusal(
                lambda raw=raw, invalid=invalid: codec.decode_response(
                    raw, **context(expected_scope={**SCOPE, field: invalid})
                ),
                "case_seal_response_record",
                500,
            )


@pytest.mark.parametrize("scope", [None, [], DictSubclass(SCOPE), {**SCOPE, "extra": "value"}])
@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
def test_response_scope_requires_exact_plain_object(raw, scope):
    reject_response(json.loads(raw), expected_scope=scope)


def test_retry_scope_is_required_but_is_not_receipt_correspondence():
    other_scope = dict.fromkeys(SCOPE, "different valid scope")
    assert codec.encode_response(json.loads(RETRY), **context(expected_scope=other_scope)) == RETRY


@pytest.mark.parametrize(
    "supplied_request",
    [
        None,
        bytearray(REQUEST),
        BytesSubclass(REQUEST),
        b"",
        REQUEST + b" ",
        b"{" * 4097,
        b"{}",
        REQUEST.replace(b'":3,', b'":3.0,'),
    ],
)
@pytest.mark.parametrize("raw", [RETRY, SEALED], ids=["retry", "sealed"])
def test_invalid_supplied_request_always_response_error(raw, supplied_request):
    reject_response(json.loads(raw), request_bytes=supplied_request)


@pytest.mark.parametrize("reason", ["initial_create_rejected", "initial_create_expired"])
def test_both_reasons_are_inert_vocabulary(reason):
    value = {**json.loads(SEALED), "reason_code": reason}
    assert codec.encode_response(value, **context()) == wire(value)
    assert codec.decode_response(wire(value), **context()) == value


@pytest.mark.parametrize(
    "field,value",
    [
        ("phase", "resolved"),
        ("reason_code", "expired"),
        ("status", "complete"),
        ("phase", True),
        ("reason_code", []),
        ("status", {}),
    ],
)
def test_literal_vocabularies(field, value):
    reject_response({**json.loads(SEALED), field: value})


@pytest.mark.parametrize(
    "committed,expires",
    [
        ("2023-12-31T23:59:59.999999Z", "2024-01-01T23:59:59.999999Z"),
        ("2024-02-29T00:00:00.000000Z", "2024-03-01T00:00:00.000000Z"),
        ("2025-04-30T12:00:00.000001Z", "2025-05-01T12:00:00.000001Z"),
        ("0001-01-01T00:00:00.000000Z", "0001-01-02T00:00:00.000000Z"),
        ("9999-12-30T23:59:59.999999Z", "9999-12-31T23:59:59.999999Z"),
    ],
)
def test_exact_calendar_day_without_current_clock(committed, expires):
    value = {**json.loads(SEALED), "committed_at": committed, "notification_expires_at": expires}
    assert codec.encode_response(value, **context()) == wire(value)
    assert codec.decode_response(wire(value), **context()) == value


@pytest.mark.parametrize(
    "invalid",
    [
        "2023-02-29T00:00:00.000000Z",
        "2024-13-01T00:00:00.000000Z",
        "2024-02-28T24:00:00.000000Z",
        "2024-02-28T23:59:60.000000Z",
        "2024-02-28T23:59:59Z",
        "2024-02-28T23:59:59.12345Z",
        "2024-02-28T23:59:59.1234567Z",
        "2024-02-28T23:59:59.123456+00:00",
        "2024-02-28 23:59:59.123456Z",
        "٢٠٢٤-02-28T23:59:59.123456Z",
        "0000-01-01T00:00:00.000000Z",
        None,
    ],
)
@pytest.mark.parametrize("field", ["committed_at", "notification_expires_at"])
def test_timestamp_exact_spelling_and_calendar(field, invalid):
    reject_response({**json.loads(SEALED), field: invalid})


@pytest.mark.parametrize(
    "expires",
    [
        "2024-02-29T23:59:59.123455Z",
        "2024-02-29T23:59:59.123457Z",
        "2024-02-28T23:59:59.123456Z",
        "2024-03-01T23:59:59.123456Z",
    ],
)
def test_expiry_must_be_exactly_86400_seconds(expires):
    reject_response({**json.loads(SEALED), "notification_expires_at": expires})


def test_timestamp_arithmetic_overflow_refuses():
    reject_response(
        {
            **json.loads(SEALED),
            "committed_at": "9999-12-31T00:00:00.000000Z",
            "notification_expires_at": "9999-12-31T00:00:00.000000Z",
        }
    )


@pytest.mark.parametrize(
    "raw", [None, "{}", [], bytearray(REQUEST), memoryview(REQUEST), BytesSubclass(REQUEST), b""]
)
def test_exact_request_raw_type(raw):
    refusal(lambda: codec.decode_request(raw), "case_seal_request_encoding", 400)


@pytest.mark.parametrize(
    "raw",
    [
        b"{",
        b' {"x":1,"x":2}',
        b'"\xff"',
        b'{"x":NaN}',
        b'{"x":Infinity}',
        b'{"x":1e400}',
        b'{"x":"\\ud800"}',
        b"[" * 40 + b"0" + b"]" * 40,
        b"[" + b"0," * 16 + b"0]",
    ],
)
def test_strict_json_failures_are_request_encoding_errors(raw):
    refusal(lambda: codec.decode_request(raw), "case_seal_request_encoding", 400)


@pytest.mark.parametrize("raw", [b"[]", b"null", b"true", b"{}", b"1"])
def test_parsed_nonrecords_are_request_record_errors(raw):
    refusal(lambda: codec.decode_request(raw), "case_seal_request_record", 422)


@pytest.mark.parametrize(
    "raw",
    [
        REQUEST + b"\n",
        b" " + REQUEST,
        REQUEST.replace(b'"binding"', b'"\\u0062inding"'),
        REQUEST.replace(b'":1,', b'":1.0,'),
        REQUEST.replace(b'":3,', b'":3.0,'),
    ],
)
def test_noncanonical_request_or_raw_float_refuses(raw):
    refusal(lambda: codec.decode_request(raw), "case_seal_request_record", 422)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "{}",
        bytearray(RETRY),
        memoryview(RETRY),
        BytesSubclass(RETRY),
        b"",
        RETRY + b"\n",
        b"{" * 8193,
        RETRY.replace(b'"binding"', b'"\\u0062inding"'),
        b'{"x":1,"x":2}',
        b'{"x":"\\ud800"}',
        b"[" + b"0," * 32 + b"0]",
    ],
)
def test_all_response_raw_errors_have_one_fixed_error(raw):
    refusal(lambda: codec.decode_response(raw, **context()), "case_seal_response_record", 500)


@pytest.mark.parametrize(
    "value", [None, [], True, DictSubclass(json.loads(RETRY)), DictSubclass(json.loads(SEALED))]
)
def test_response_encoder_requires_exact_plain_object(value):
    refusal(lambda: codec.encode_response(value, **context()), "case_seal_response_record", 500)


def test_byte_limit_precedence_without_parsing(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("parser must not run")

    monkeypatch.setattr(codec, "strict_json", forbidden)
    refusal(lambda: codec.decode_request(b"{" * 4097), "case_seal_request_too_large", 413)
    refusal(
        lambda: codec.decode_request(BytesSubclass(b"{" * 4097)), "case_seal_request_encoding", 400
    )


def test_exact_byte_limit_is_parsed_then_rejected_as_syntax():
    refusal(lambda: codec.decode_request(b" " * 4096), "case_seal_request_encoding", 400)
    refusal(lambda: codec.decode_request(b" " * 4097), "case_seal_request_too_large", 413)


def test_large_invalid_encoder_value_is_rejected_before_canonicalizing(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("invalid fields must be checked first")

    monkeypatch.setattr(codec, "canonical_json", forbidden)
    refusal(
        lambda: codec.encode_request({**json.loads(REQUEST), "workflow_binding_id": "x" * 4097}),
        "case_seal_request_record",
        422,
    )


def test_response_valid_scalar_values_can_exceed_wire_limit():
    scope = dict.fromkeys(SCOPE, "\x01" * 512)
    value = {**json.loads(SEALED), **scope}
    assert len(wire(value)) > 8192
    reject_response(value, expected_scope=scope)


def test_existing_parser_receives_exact_selected_bounds(monkeypatch):
    calls = []
    original = codec.strict_json

    def observe(raw, **kwargs):
        calls.append(kwargs)
        return original(raw, **kwargs)

    monkeypatch.setattr(codec, "strict_json", observe)
    codec.decode_request(REQUEST)
    codec.decode_response(SEALED, **context())
    assert calls == [
        {"max_bytes": 4096, "max_nodes": 16},
        {"max_bytes": 4096, "max_nodes": 16},
        {"max_bytes": 8192, "max_nodes": 32},
    ]


def test_inputs_unchanged_and_decoded_snapshots_are_fresh():
    request, response, scope = json.loads(REQUEST), json.loads(SEALED), dict(SCOPE)
    codec.encode_request(request)
    codec.encode_response(response, **context(expected_scope=scope))
    assert request == json.loads(REQUEST) and response == json.loads(SEALED) and scope == SCOPE
    first, second = codec.decode_request(REQUEST), codec.decode_request(REQUEST)
    assert type(first) is dict and first is not second
    first["workflow_binding_id"] = "mutated"
    assert second == json.loads(REQUEST)
    for raw in (RETRY, SEALED):
        first, second = (
            codec.decode_response(raw, **context()),
            codec.decode_response(raw, **context()),
        )
        assert type(first) is dict and first is not second
        first["case_id"] = "mutated"
        assert second == json.loads(raw)


def test_object_hooks_are_not_invoked_for_invalid_values_or_keys():
    class Hostile:
        def __eq__(self, other):
            raise AssertionError("caller equality callback")

    for field in json.loads(REQUEST):
        refusal(
            lambda field=field: codec.encode_request({**json.loads(REQUEST), field: Hostile()}),
            "case_seal_request_record",
            422,
        )
    for field in json.loads(SEALED):
        refusal(
            lambda field=field: codec.encode_response(
                {**json.loads(SEALED), field: Hostile()}, **context()
            ),
            "case_seal_response_record",
            500,
        )
    value = {StringSubclass(key): item for key, item in json.loads(REQUEST).items()}
    refusal(lambda: codec.encode_request(value), "case_seal_request_record", 422)


@pytest.mark.parametrize(
    "exception",
    [asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit, RuntimeError],
)
@pytest.mark.parametrize(
    "operation", ["decode_request", "encode_request", "decode_response", "encode_response"]
)
def test_process_control_and_unexpected_failures_propagate(monkeypatch, exception, operation):
    def interrupted(*args, **kwargs):
        raise exception("stop")

    monkeypatch.setattr(
        codec, "strict_json" if operation != "encode_request" else "canonical_json", interrupted
    )
    with pytest.raises(exception, match="stop"):
        if operation == "decode_request":
            codec.decode_request(REQUEST)
        elif operation == "encode_request":
            codec.encode_request(json.loads(REQUEST))
        elif operation == "decode_response":
            codec.decode_response(RETRY, **context())
        else:
            codec.encode_response(json.loads(RETRY), **context())


def test_error_contains_only_fixed_public_diagnostic():
    marker = "untrusted-input-marker"
    error = refusal(
        lambda: codec.decode_request((marker + "{").encode()), "case_seal_request_encoding", 400
    )
    assert marker not in str(error) and marker not in repr(error)
    assert vars(error) == {"code": "case_seal_request_encoding", "status": 400}
    assert error.__suppress_context__


def test_pure_operations_have_no_io_clock_registry_or_identifier_effects(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("pure codec performed an external effect")

    class NoClock(datetime):
        now = classmethod(forbidden)
        utcnow = classmethod(forbidden)
        today = classmethod(forbidden)

    with monkeypatch.context() as guard:
        guard.setattr(builtins, "open", forbidden)
        guard.setattr(Path, "read_bytes", forbidden)
        guard.setattr(Path, "read_text", forbidden)
        guard.setattr(contracts.ContractRegistry, "__init__", forbidden)
        guard.setattr(socket, "socket", forbidden)
        guard.setattr(time, "time", forbidden)
        guard.setattr(time, "monotonic", forbidden)
        guard.setattr(uuid, "uuid4", forbidden)
        guard.setattr(codec, "datetime", NoClock)
        assert codec.decode_request(REQUEST) == json.loads(REQUEST)
        assert codec.encode_request(json.loads(REQUEST)) == REQUEST
        for raw in (RETRY, SEALED):
            assert codec.decode_response(raw, **context()) == json.loads(raw)
            assert codec.encode_response(json.loads(raw), **context()) == raw
