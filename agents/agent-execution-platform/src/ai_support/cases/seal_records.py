"""Pure Case seal records; representation and correspondence confer no authority."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

from ai_support.contracts import canonical_json, strict_json

from .message_application_records import _text

MAX_INTEGER = 9007199254740991
MAX_SEQUENCE = MAX_INTEGER - 1
MAX_REQUEST = 4096
MAX_RESPONSE = 8192
_REQUEST_FIELDS = frozenset(
    {"schema_version", "workflow_binding_id", "expected_last_sequence", "terminal_transition_id"}
)
_SCOPE_FIELDS = frozenset(
    {"deployment_id", "environment_id", "tenant_id", "application_project_id"}
)
_COMMON_FIELDS = _REQUEST_FIELDS | {"status", "case_id", "generation"}
_RETRY_FIELDS = _COMMON_FIELDS | {"observed_last_sequence", "resolved_through_sequence"}
_SEALED_FIELDS = (
    _COMMON_FIELDS
    | _SCOPE_FIELDS
    | {
        "transition_sequence",
        "projection_version",
        "event_sequence",
        "event_id",
        "phase",
        "reason_code",
        "notification_id",
        "notification_original_sha256",
        "producer_admission_sha256",
        "request_sha256",
        "committed_at",
        "notification_expires_at",
    }
)
_VALIDATION_ERRORS = (ValueError, TypeError, OverflowError, RecursionError)
_ERRORS = {
    "case_seal_request_encoding": 400,
    "case_seal_request_too_large": 413,
    "case_seal_request_record": 422,
    "case_seal_response_record": 500,
}


class SealRecordError(Exception):
    """Fixed public code/status without supplied records or nested diagnostics."""

    def __init__(self, code):
        self.code = code
        self.status = _ERRORS[code]
        super().__init__(code)


def _require(condition):
    if not condition:
        raise ValueError


def _fields(value, expected):
    return (
        type(value) is dict and all(type(key) is str for key in value) and value.keys() == expected
    )


def _integer(value, minimum=1, maximum=MAX_INTEGER):
    return type(value) is int and minimum <= value <= maximum


def _case_id(value):
    return (
        type(value) is str
        and 1 <= len(value) <= 512
        and re.fullmatch(r"[A-Za-z0-9._~-]+", value) is not None
    )


def _uuid(value):
    return (
        type(value) is str
        and len(value) == 36
        and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value) is not None
    )


def _digest(value):
    return (
        type(value) is str and len(value) == 64 and re.fullmatch(r"[0-9a-f]{64}", value) is not None
    )


def _timestamp(value):
    _require(
        type(value) is str
        and len(value) == 27
        and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z", value)
        is not None
    )
    return datetime(
        int(value[:4]),
        int(value[5:7]),
        int(value[8:10]),
        int(value[11:13]),
        int(value[14:16]),
        int(value[17:19]),
        int(value[20:26]),
    )


def _request(value):
    _require(
        _fields(value, _REQUEST_FIELDS)
        and _integer(value["schema_version"], 1, 1)
        and _text(value["workflow_binding_id"])
        and _integer(value["expected_last_sequence"], 1, MAX_SEQUENCE)
        and _uuid(value["terminal_transition_id"])
    )
    return dict(value)


def decode_request(raw: bytes) -> dict:
    if type(raw) is not bytes or not raw:
        raise SealRecordError("case_seal_request_encoding")
    if len(raw) > MAX_REQUEST:
        raise SealRecordError("case_seal_request_too_large")
    try:
        value = strict_json(raw, max_bytes=MAX_REQUEST, max_nodes=16)
    except _VALIDATION_ERRORS:
        raise SealRecordError("case_seal_request_encoding") from None
    try:
        result = _request(value)
        _require(canonical_json(result) == raw)
        return result
    except _VALIDATION_ERRORS:
        raise SealRecordError("case_seal_request_record") from None


def encode_request(value: dict) -> bytes:
    try:
        raw = canonical_json(_request(value))
    except _VALIDATION_ERRORS:
        raise SealRecordError("case_seal_request_record") from None
    if len(raw) > MAX_REQUEST:
        raise SealRecordError("case_seal_request_too_large")
    return raw


def _context(request_bytes, case_id, expected_scope):
    _require(_case_id(case_id) and _fields(expected_scope, _SCOPE_FIELDS))
    _require(all(_text(value) for value in expected_scope.values()))
    return decode_request(request_bytes)


def _response(value, request, request_bytes, case_id, expected_scope):
    _require(type(value) is dict and all(type(key) is str for key in value))
    status = value.get("status")
    _require(type(status) is str and status in {"retry_drain", "sealed"})
    _require(_fields(value, _RETRY_FIELDS if status == "retry_drain" else _SEALED_FIELDS))
    _require(
        _integer(value["schema_version"], 1, 1)
        and _integer(value["generation"], 1, 1)
        and _case_id(value["case_id"])
        and value["case_id"] == case_id
        and _text(value["workflow_binding_id"])
        and value["workflow_binding_id"] == request["workflow_binding_id"]
        and _uuid(value["terminal_transition_id"])
        and value["terminal_transition_id"] == request["terminal_transition_id"]
        and _integer(value["expected_last_sequence"], 1, MAX_SEQUENCE)
        and value["expected_last_sequence"] == request["expected_last_sequence"]
    )
    expected = request["expected_last_sequence"]
    if status == "retry_drain":
        observed, resolved = value["observed_last_sequence"], value["resolved_through_sequence"]
        _require(
            _integer(observed, 1, MAX_SEQUENCE)
            and _integer(resolved, 0, MAX_SEQUENCE)
            and expected <= observed
            and resolved <= observed
            and (observed > expected or resolved < observed)
        )
    else:
        _require(
            all(_text(value[key]) and value[key] == expected_scope[key] for key in _SCOPE_FIELDS)
        )
        _require(
            _integer(value["transition_sequence"], 2, MAX_INTEGER)
            and value["transition_sequence"] == expected + 1
            and _integer(value["projection_version"], 1, 1)
            and _integer(value["event_sequence"], 1, 1)
            and _uuid(value["event_id"])
            and _uuid(value["notification_id"])
            and type(value["phase"]) is str
            and value["phase"] == "unresolved"
            and type(value["reason_code"]) is str
            and value["reason_code"] in {"initial_create_rejected", "initial_create_expired"}
            and all(
                _digest(value[key])
                for key in (
                    "notification_original_sha256",
                    "producer_admission_sha256",
                    "request_sha256",
                )
            )
            and value["request_sha256"] == hashlib.sha256(request_bytes).hexdigest()
        )
        committed = _timestamp(value["committed_at"])
        expires = _timestamp(value["notification_expires_at"])
        _require(expires == committed + timedelta(seconds=86400))
    return dict(value)


def decode_response(
    raw: bytes,
    *,
    request_bytes: bytes,
    case_id: str,
    expected_scope: dict,
) -> dict:
    try:
        request = _context(request_bytes, case_id, expected_scope)
        _require(type(raw) is bytes and 0 < len(raw) <= MAX_RESPONSE)
        value = strict_json(raw, max_bytes=MAX_RESPONSE, max_nodes=32)
        result = _response(value, request, request_bytes, case_id, expected_scope)
        _require(canonical_json(result) == raw)
        return result
    except (*_VALIDATION_ERRORS, SealRecordError):
        raise SealRecordError("case_seal_response_record") from None


def encode_response(
    value: dict,
    *,
    request_bytes: bytes,
    case_id: str,
    expected_scope: dict,
) -> bytes:
    try:
        request = _context(request_bytes, case_id, expected_scope)
        raw = canonical_json(_response(value, request, request_bytes, case_id, expected_scope))
        _require(len(raw) <= MAX_RESPONSE)
        return raw
    except (*_VALIDATION_ERRORS, SealRecordError):
        raise SealRecordError("case_seal_response_record") from None
