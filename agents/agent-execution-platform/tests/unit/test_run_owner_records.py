"""Invented inert records exercise shape only, never actual Run or lease evidence."""

import ast
import itertools
import json
import traceback
from dataclasses import FrozenInstanceError, fields, replace
from datetime import datetime, tzinfo
from pathlib import Path

import pytest

from ai_support.runs.records import (
    RunFenceOriginal,
    RunLeaseRenewalOriginal,
    RunLeaseTarget,
    RunResumeOutcomeOriginal,
    _decode_run_control,
    _encode_run_control,
)

H = "a" * 64
MAX_INTEGER = 9007199254740991
TARGET = {
    "schema_version": 1,
    "task_id": "task",
    "execution_epoch": 1,
    "lease_id": "lease",
    "lease_revision": 2,
    "expected_renewal_revision": 3,
    "expected_lease_sha256": H,
}
FENCE = {
    "schema_version": 1,
    "tenant_id": "tenant",
    "application_project_id": "project",
    "run_id": "run",
    "request_id": "request",
    "expected_head_revision": 1,
    "expected_cancellation_generation": 0,
    "expected_authorization_revision": 0,
    "kind": "lease_lost",
    "authorization_reason": None,
    "lease_target": TARGET,
    "cause_original_id": "cause",
    "cause_original_sha256": H,
}
RENEWAL = {
    "schema_version": 1,
    "tenant_id": "tenant",
    "application_project_id": "project",
    "run_id": "run",
    "request_id": "request",
    "task_id": "task",
    "execution_epoch": 1,
    "expected_head_revision": 2,
    "expected_renewal_revision": 3,
    "expected_lease_sha256": H,
    "binding_sha256": H,
    "lease_id": "lease",
    "lease_revision": 4,
    "controller_original_id": "controller",
    "controller_original_sha256": H,
    "controller_fence": 5,
    "authority_original_id": "authority",
    "authority_original_sha256": H,
    "resource_generation": 6,
    "renewed_expires_at": "2024-02-29T23:59:59.123456Z",
    "reservation_original_ids": ["reservation-a", "reservation-b"],
    "budget_envelope_ids": ["budget-a"],
}
OUTCOME = {
    "schema_version": 1,
    "tenant_id": "tenant",
    "application_project_id": "project",
    "run_id": "run",
    "request_id": "request",
    "command_id": "command",
    "expected_head_revision": 1,
    "authorization_block_revision": 0,
    "claim_input_sha256": H,
    "authority_reference_sha256": H,
    "observed_cancellation_generation": 0,
    "outcome": "applied",
    "reason": None,
    "successor_task_id": "successor",
    "successor_epoch": 2,
    "successor_epoch_original_sha256": H,
    "successor_lease_sha256": H,
    "checkpoint_original_id": "checkpoint",
    "quiescence_original_id": "quiescence",
    "reconciliation_original_ids": ["reconciliation"],
}
CASES = (
    (RunLeaseTarget, TARGET),
    (RunFenceOriginal, FENCE),
    (RunLeaseRenewalOriginal, RENEWAL),
    (RunResumeOutcomeOriginal, OUTCOME),
)

# These independent ASCII fixtures freeze every field and canonical byte order.
FROZEN_BYTES = (
    b'{"execution_epoch":1,"expected_lease_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_renewal_revision":3,"lease_id":"lease","lease_revision":2,"schema_version":1,"task_id":"task"}',
    b'{"application_project_id":"project","authorization_reason":null,"cause_original_id":"cause","cause_original_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_authorization_revision":0,"expected_cancellation_generation":0,"expected_head_revision":1,"kind":"lease_lost","lease_target":{"execution_epoch":1,"expected_lease_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_renewal_revision":3,"lease_id":"lease","lease_revision":2,"schema_version":1,"task_id":"task"},"request_id":"request","run_id":"run","schema_version":1,"tenant_id":"tenant"}',
    b'{"application_project_id":"project","authority_original_id":"authority","authority_original_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","binding_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","budget_envelope_ids":["budget-a"],"controller_fence":5,"controller_original_id":"controller","controller_original_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","execution_epoch":1,"expected_head_revision":2,"expected_lease_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_renewal_revision":3,"lease_id":"lease","lease_revision":4,"renewed_expires_at":"2024-02-29T23:59:59.123456Z","request_id":"request","reservation_original_ids":["reservation-a","reservation-b"],"resource_generation":6,"run_id":"run","schema_version":1,"task_id":"task","tenant_id":"tenant"}',
    b'{"application_project_id":"project","authority_reference_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","authorization_block_revision":0,"checkpoint_original_id":"checkpoint","claim_input_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","command_id":"command","expected_head_revision":1,"observed_cancellation_generation":0,"outcome":"applied","quiescence_original_id":"quiescence","reason":null,"reconciliation_original_ids":["reconciliation"],"request_id":"request","run_id":"run","schema_version":1,"successor_epoch":2,"successor_epoch_original_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","successor_lease_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","successor_task_id":"successor","tenant_id":"tenant"}',
)


def wire(data):
    """Independent fixture serializer for fixed ASCII object keys and native integers."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def inert(cls, data):
    values = dict(data)
    if cls is RunFenceOriginal and type(values.get("lease_target")) is dict:
        values["lease_target"] = RunLeaseTarget(**values["lease_target"])
    for key in ("reservation_original_ids", "budget_envelope_ids", "reconciliation_original_ids"):
        if type(values.get(key)) is list:
            values[key] = tuple(values[key])
    return cls(**values)


def rejects(call, *args):
    with pytest.raises(ValueError) as caught:
        call(*args)
    error = caught.value
    assert type(error) is ValueError
    assert error.args == ("run_owner_input",)
    assert error.__cause__ is None
    return error


def check_both(cls, data, valid):
    raw = wire(data)
    record = inert(cls, data)
    if valid:
        decoded = _decode_run_control(cls.__name__, raw)
        assert type(decoded) is cls
        assert decoded == record
        assert _encode_run_control(record) == raw
        assert _encode_run_control(decoded) == raw
    else:
        rejects(_decode_run_control, cls.__name__, raw)
        rejects(_encode_run_control, record)


@pytest.mark.parametrize("case,expected", tuple(zip(CASES, FROZEN_BYTES, strict=True)))
def test_four_complete_frozen_round_trips(case, expected):
    cls, data = case
    assert wire(data) == expected
    assert tuple(field.name for field in fields(cls)) == tuple(data)
    decoded = _decode_run_control(cls.__name__, expected)
    assert decoded == inert(cls, data)
    assert _encode_run_control(decoded) == expected
    assert _encode_run_control(inert(cls, data)) == expected
    assert repr(decoded) == cls.__name__ + "()"
    assert not hasattr(decoded, "__dict__")


@pytest.mark.parametrize("cls,data", CASES)
def test_every_field_is_required_and_unknown_keys_are_rejected(cls, data):
    for key in data:
        changed = dict(data)
        del changed[key]
        rejects(_decode_run_control, cls.__name__, wire(changed))
    rejects(_decode_run_control, cls.__name__, wire({**data, "unexpected": 1}))
    rejects(_decode_run_control, cls.__name__, wire({**data, "version": 1}))


@pytest.mark.parametrize("cls,data", CASES)
def test_null_is_not_a_default_for_required_values(cls, data):
    allowed = (
        {"authorization_reason", "expected_authorization_revision"}
        if cls is RunFenceOriginal
        else set()
    )
    if cls is RunResumeOutcomeOriginal:
        allowed = {"reason"}
    for key in data.keys() - allowed:
        check_both(cls, {**data, key: None}, False)


@pytest.mark.parametrize("key", tuple(TARGET))
def test_nested_target_closed_fields(key):
    nested = {name: value for name, value in TARGET.items() if name != key}
    rejects(_decode_run_control, "RunFenceOriginal", wire({**FENCE, "lease_target": nested}))
    nested = {**TARGET, "unexpected": 1}
    rejects(_decode_run_control, "RunFenceOriginal", wire({**FENCE, "lease_target": nested}))


@pytest.mark.parametrize("cls,data", CASES)
@pytest.mark.parametrize("bad", [True, False, 0, 2, -1, 1.0, "1", None, [], {}])
def test_schema_version_is_exact_integer_one(cls, data, bad):
    check_both(cls, {**data, "schema_version": bad}, False)


@pytest.mark.parametrize("bad", [True, 0, 2, 1.0, "1", None])
def test_nested_version_has_no_alias_or_default(bad):
    check_both(
        RunFenceOriginal, {**FENCE, "lease_target": {**TARGET, "schema_version": bad}}, False
    )


AUTH_REASONS = (
    "identity_expired",
    "permission_removed",
    "identity_suspended",
    "provider_changed",
    "recovery_required",
)
FENCE_VALID = {
    ("lease_expired", None, True, False, False, False),
    ("lease_expired", None, True, False, False, True),
    ("lease_lost", None, True, True, True, False),
    ("lease_lost", None, True, True, True, True),
    ("controller_replaced", None, True, True, True, False),
    ("controller_replaced", None, True, True, True, True),
    ("authorization_block", "identity_expired", False, True, True, True),
    ("authorization_block", "permission_removed", False, True, True, True),
    ("authorization_block", "identity_suspended", False, True, True, True),
    ("authorization_block", "provider_changed", False, True, True, True),
    ("authorization_block", "recovery_required", False, True, True, True),
}


@pytest.mark.parametrize(
    "combination",
    tuple(
        itertools.product(
            ("lease_expired", "lease_lost", "controller_replaced", "authorization_block"),
            (None, *AUTH_REASONS),
            (False, True),
            (False, True),
            (False, True),
            (False, True),
        )
    ),
)
def test_complete_fence_presence_and_reason_matrix(combination):
    kind, reason, target, cause_id, cause_hash, authorization = combination
    data = {
        **FENCE,
        "kind": kind,
        "authorization_reason": reason,
        "lease_target": TARGET if target else None,
        "cause_original_id": "cause" if cause_id else None,
        "cause_original_sha256": H if cause_hash else None,
        "expected_authorization_revision": 0 if authorization else None,
    }
    check_both(RunFenceOriginal, data, combination in FENCE_VALID)


OUTCOME_REASON_PAIRS = {
    ("applied", None),
    ("rejected", "authority_denied"),
    ("rejected", "authority_unavailable"),
    ("rejected", "selection_stale"),
    ("rejected", "reconciliation_incomplete"),
    ("rejected", "capacity_unavailable"),
    ("rejected", "binding_stale"),
    ("expired", "command_deadline_expired"),
    ("expired", "identity_lease_expired"),
    ("canceled", "cancellation_won"),
}
EVIDENCE_KEYS = (
    "successor_task_id",
    "successor_epoch",
    "successor_epoch_original_sha256",
    "successor_lease_sha256",
    "checkpoint_original_id",
    "quiescence_original_id",
    "reconciliation_original_ids",
)


def outcome_data(outcome, reason):
    data = {**OUTCOME, "outcome": outcome, "reason": reason}
    if outcome != "applied":
        data.update({key: None for key in EVIDENCE_KEYS[:-1]})
        data["reconciliation_original_ids"] = []
    return data


@pytest.mark.parametrize("outcome", ("applied", "rejected", "expired", "canceled"))
@pytest.mark.parametrize(
    "reason",
    (
        None,
        "authority_denied",
        "authority_unavailable",
        "selection_stale",
        "reconciliation_incomplete",
        "capacity_unavailable",
        "binding_stale",
        "command_deadline_expired",
        "identity_lease_expired",
        "cancellation_won",
        "unknown",
    ),
)
def test_complete_outcome_reason_matrix(outcome, reason):
    check_both(
        RunResumeOutcomeOriginal,
        outcome_data(outcome, reason),
        (outcome, reason) in OUTCOME_REASON_PAIRS,
    )


@pytest.mark.parametrize(
    "outcome,reason,valid_mask",
    (
        ("applied", None, 127),
        ("rejected", "authority_denied", 0),
        ("expired", "command_deadline_expired", 0),
        ("canceled", "cancellation_won", 0),
    ),
)
@pytest.mark.parametrize("mask", range(128))
def test_every_partial_successor_and_evidence_combination(outcome, reason, valid_mask, mask):
    data = outcome_data(outcome, reason)
    for bit, key in enumerate(EVIDENCE_KEYS):
        data[key] = OUTCOME[key] if mask & (1 << bit) else ([] if bit == 6 else None)
    check_both(RunResumeOutcomeOriginal, data, mask == valid_mask)


# Independent per-field expectations ensure no field silently escapes revalidation.
FIELD_KINDS = (
    (
        RunLeaseTarget,
        TARGET,
        {
            "task_id": "id",
            "execution_epoch": "pos",
            "lease_id": "id",
            "lease_revision": "pos",
            "expected_renewal_revision": "pos",
            "expected_lease_sha256": "digest",
        },
    ),
    (
        RunFenceOriginal,
        FENCE,
        {
            "tenant_id": "id",
            "application_project_id": "id",
            "run_id": "id",
            "request_id": "request",
            "expected_head_revision": "pos",
            "expected_cancellation_generation": "nonneg",
            "expected_authorization_revision": "nonneg",
            "cause_original_id": "id",
            "cause_original_sha256": "digest",
        },
    ),
    (
        RunLeaseRenewalOriginal,
        RENEWAL,
        {
            "tenant_id": "id",
            "application_project_id": "id",
            "run_id": "id",
            "request_id": "request",
            "task_id": "id",
            "execution_epoch": "pos",
            "expected_head_revision": "pos",
            "expected_renewal_revision": "pos",
            "expected_lease_sha256": "digest",
            "binding_sha256": "digest",
            "lease_id": "id",
            "lease_revision": "pos",
            "controller_original_id": "id",
            "controller_original_sha256": "digest",
            "controller_fence": "pos",
            "authority_original_id": "id",
            "authority_original_sha256": "digest",
            "resource_generation": "pos",
        },
    ),
    (
        RunResumeOutcomeOriginal,
        OUTCOME,
        {
            "tenant_id": "id",
            "application_project_id": "id",
            "run_id": "id",
            "request_id": "request",
            "command_id": "id",
            "expected_head_revision": "pos",
            "authorization_block_revision": "nonneg",
            "claim_input_sha256": "digest",
            "authority_reference_sha256": "digest",
            "observed_cancellation_generation": "nonneg",
            "successor_task_id": "id",
            "successor_epoch": "pos",
            "successor_epoch_original_sha256": "digest",
            "successor_lease_sha256": "digest",
            "checkpoint_original_id": "id",
            "quiescence_original_id": "id",
        },
    ),
)
BAD_SCALARS = {
    "id": ("", "a" * 513, "a\x00b", 1, True, [], {}),
    "request": ("", "a" * 129, "a\x00b", "😀" * 33, 1, True, [], {}),
    "digest": ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64, "0" * 63 + "\n", 1, True, [], {}),
    "pos": (0, -1, MAX_INTEGER + 1, True, False, 1.0, "1", [], {}),
    "nonneg": (-1, MAX_INTEGER + 1, True, False, 0.0, "0", [], {}),
}


@pytest.mark.parametrize(
    "cls,data,key,bad",
    tuple(
        (cls, data, key, bad)
        for cls, data, kinds in FIELD_KINDS
        for key, category in kinds.items()
        for bad in BAD_SCALARS[category]
    ),
)
def test_each_scalar_field_rejects_bad_types_and_bounds(cls, data, key, bad):
    check_both(cls, {**data, key: bad}, False)


@pytest.mark.parametrize(
    "cls,data,key,minimum",
    tuple(
        (cls, data, key, 1 if category == "pos" else 0)
        for cls, data, kinds in FIELD_KINDS
        for key, category in kinds.items()
        if category in ("pos", "nonneg")
    ),
)
def test_each_integer_field_accepts_both_safe_endpoints(cls, data, key, minimum):
    for value in (minimum, MAX_INTEGER):
        check_both(cls, {**data, key: value}, True)


@pytest.mark.parametrize("value", ("x", " ", "😀" * 512, "e\u0301", "é"))
def test_identifier_counts_codepoints_without_normalization(value):
    check_both(RunLeaseTarget, {**TARGET, "task_id": value}, True)


@pytest.mark.parametrize("value", ("x", "a" * 128, "😀" * 32, "é" * 64))
def test_request_identity_counts_utf8_bytes(value):
    check_both(RunLeaseRenewalOriginal, {**RENEWAL, "request_id": value}, True)


@pytest.mark.parametrize("value", ("\ud800", "\udfff", "a\ud800b"))
def test_surrogates_are_rejected_in_both_directions(value):
    rejects(_encode_run_control, replace(inert(RunLeaseTarget, TARGET), task_id=value))
    raw = json.dumps({**TARGET, "task_id": value}, sort_keys=True, separators=(",", ":")).encode()
    rejects(_decode_run_control, "RunLeaseTarget", raw)


@pytest.mark.parametrize(
    "value,valid",
    (
        ("0001-01-01T00:00:00.000000Z", True),
        ("9999-12-31T23:59:59.999999Z", True),
        ("2000-02-29T00:00:00.000000Z", True),
        ("1900-02-29T00:00:00.000000Z", False),
        ("2023-02-29T00:00:00.000000Z", False),
        ("2024-04-31T00:00:00.000000Z", False),
        ("0000-01-01T00:00:00.000000Z", False),
        ("2024-00-01T00:00:00.000000Z", False),
        ("2024-13-01T00:00:00.000000Z", False),
        ("2024-01-00T00:00:00.000000Z", False),
        ("2024-01-01T24:00:00.000000Z", False),
        ("2024-01-01T00:60:00.000000Z", False),
        ("2024-01-01T00:00:60.000000Z", False),
        ("2024-01-01T00:00:00.00000Z", False),
        ("2024-01-01T00:00:00.0000000Z", False),
        ("2024-01-01T00:00:00Z", False),
        ("2024-01-01T00:00:00.000000+00:00", False),
        ("2024-01-01t00:00:00.000000z", False),
        ("2024-01-01 00:00:00.000000Z", False),
        ("２０２４-01-01T00:00:00.000000Z", False),
        ("2024-01-01T00:00:00.000000Z\n", False),
        (None, False),
        (1, False),
    ),
)
def test_utc6_is_exact_gregorian_syntax_without_clock_freshness(value, valid):
    check_both(RunLeaseRenewalOriginal, {**RENEWAL, "renewed_expires_at": value}, valid)


ID_LIST_FIELDS = (
    (RunLeaseRenewalOriginal, RENEWAL, "reservation_original_ids"),
    (RunLeaseRenewalOriginal, RENEWAL, "budget_envelope_ids"),
    (RunResumeOutcomeOriginal, OUTCOME, "reconciliation_original_ids"),
)


@pytest.mark.parametrize("cls,data,key", ID_LIST_FIELDS)
@pytest.mark.parametrize(
    "value,valid",
    (
        ([], False),
        (["a"], True),
        ([f"{i:02}" for i in range(64)], True),
        ([f"{i:02}" for i in range(65)], False),
        (["a", "a"], False),
        (["b", "a"], False),
        (["a", "aa", "ab", "b"], True),
        (["a", "ab", "aa"], False),
        (["\ue000", "\U00010000"], True),
        (["\U00010000", "\ue000"], False),
        (["e\u0301", "é"], True),
        ([""], False),
        (["x\x00y"], False),
        (["😀" * 512], True),
        (["a" * 513], False),
        ([True], False),
        ([1], False),
        ([["a"]], False),
        ([{}], False),
        (None, False),
        ("a", False),
        ({}, False),
    ),
)
def test_original_ids_have_complete_codepoint_order_and_closed_bounds(cls, data, key, value, valid):
    check_both(cls, {**data, key: value}, valid)


@pytest.mark.parametrize("cls,data,key", ID_LIST_FIELDS)
def test_encoder_rejects_list_instead_of_repairing_it_to_tuple(cls, data, key):
    rejects(_encode_run_control, replace(inert(cls, data), **{key: ["a"]}))


def sized_renewal(size):
    data = {
        **RENEWAL,
        "reservation_original_ids": [f"{i:03}" for i in range(64)],
        "budget_envelope_ids": [f"{i:03}" for i in range(64)],
    }
    remaining = size - len(wire(data))
    for key in ("reservation_original_ids", "budget_envelope_ids"):
        for i in range(64):
            addition = min(509, remaining)
            data[key][i] += "x" * addition
            remaining -= addition
    assert remaining == 0
    assert len(wire(data)) == size
    return data


@pytest.mark.parametrize("size,valid", ((65535, True), (65536, True), (65537, False)))
def test_inclusive_canonical_byte_bound_in_both_directions(size, valid):
    check_both(RunLeaseRenewalOriginal, sized_renewal(size), valid)


@pytest.mark.parametrize(
    "raw",
    (
        b"",
        b"null",
        b"[]",
        b"true",
        b"1",
        b'"private-raw"',
        b"{",
        b"\xff",
        b"\xef\xbb\xbf{}",
        b'{"schema_version":1,"schema_version":1}',
        b"NaN",
        b"Infinity",
        b"-Infinity",
        b"1e999",
        b"[" * 33 + b"0" + b"]" * 33,
        b"[" * 2000 + b"0" + b"]" * 2000,
        b"[" * 32768 + b"]" * 32768,
    ),
)
def test_parser_failures_have_one_value_free_diagnostic_without_chaining(raw):
    error = rejects(_decode_run_control, "RunLeaseTarget", raw)
    formatted = "".join(traceback.format_exception_only(error))
    assert formatted == "ValueError: run_owner_input\n"
    assert error.__suppress_context__


@pytest.mark.parametrize("cls,data", CASES)
def test_noncanonical_json_and_trailing_data_reject(cls, data):
    raw = wire(data)
    variants = (
        b" " + raw,
        raw + b"\n",
        raw + b"{}",
        json.dumps(data).encode(),
        json.dumps(dict(reversed(tuple(data.items()))), separators=(",", ":")).encode(),
        raw.replace(b'"schema_version":1', b'"schema_version":1.0'),
        raw.replace(b'"schema_version":1', b'"schema_version":1e0'),
        raw.replace(b'"schema_version":1', b'"schema_version":01'),
        raw.replace(b'"schema_version":1', b'"schema_version":1,"schema_version":1'),
        raw.replace(b'"schema_version"', b'"schema_versio\\u006e"'),
    )
    for changed in variants:
        assert changed != raw
        rejects(_decode_run_control, cls.__name__, changed)


def test_unicode_escapes_and_negative_zero_are_not_canonical():
    data = {**TARGET, "task_id": "é"}
    raw = json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()
    rejects(_decode_run_control, "RunLeaseTarget", raw)
    check_both(RunLeaseTarget, data, True)
    raw = wire(FENCE).replace(
        b'"expected_cancellation_generation":0', b'"expected_cancellation_generation":-0'
    )
    rejects(_decode_run_control, "RunFenceOriginal", raw)


@pytest.mark.parametrize("kind", ("", "Run", "__class__", "runs.RunLeaseTarget", "runleasetarget"))
def test_selector_is_a_closed_finite_name(kind):
    rejects(_decode_run_control, kind, FROZEN_BYTES[0])


@pytest.mark.parametrize("cls,data", CASES)
def test_records_are_frozen_slotted_detached_and_defensively_revalidated(cls, data):
    raw = wire(data)
    record = _decode_run_control(cls.__name__, raw)
    with pytest.raises(FrozenInstanceError):
        record.schema_version = 2
    with pytest.raises(FrozenInstanceError):
        del record.schema_version
    mutable = json.loads(raw)
    mutable["schema_version"] = 7
    if cls is RunFenceOriginal:
        mutable["lease_target"]["task_id"] = "different"
        assert type(record.lease_target) is RunLeaseTarget
        with pytest.raises(FrozenInstanceError):
            record.lease_target.task_id = "different"
    for key in ("reservation_original_ids", "budget_envelope_ids", "reconciliation_original_ids"):
        if key in mutable:
            mutable[key].append("changed")
            assert type(getattr(record, key)) is tuple
    assert _encode_run_control(record) == raw
    object.__setattr__(record, "schema_version", False)
    rejects(_encode_run_control, record)
    assert repr(record) == cls.__name__ + "()"
    rejects(_encode_run_control, object.__new__(cls))


def hostile_objects(calls):
    def trip(*args, **kwargs):
        calls.append("callback")
        raise AssertionError("foreign callback invoked")

    class ForeignMeta(type):
        __hash__ = trip
        __eq__ = trip

    class Foreign(metaclass=ForeignMeta):
        __getattribute__ = trip
        __len__ = trip
        __iter__ = trip
        __getitem__ = trip
        __hash__ = trip
        __eq__ = trip
        __lt__ = trip
        __bool__ = trip
        __str__ = trip
        __repr__ = trip
        __bytes__ = trip
        __int__ = trip
        __index__ = trip

    class Text(str):
        __len__ = trip
        __hash__ = trip
        __eq__ = trip
        __lt__ = trip
        __iter__ = trip
        encode = trip

    class Integer(int):
        __eq__ = trip
        __lt__ = trip
        __le__ = trip
        __int__ = trip
        __index__ = trip

    class Tuple(tuple):
        __len__ = trip
        __iter__ = trip

    class List(list):
        __len__ = trip
        __iter__ = trip

    class Mapping(dict):
        __len__ = trip
        __iter__ = trip
        __getitem__ = trip
        items = trip

    class Bytes(bytes):
        __len__ = trip
        decode = trip

    class Zone(tzinfo):
        utcoffset = trip
        dst = trip
        tzname = trip

    return (
        Foreign(),
        Text("private-value"),
        Integer(1),
        Tuple(("a",)),
        List(["a"]),
        Mapping(a=1),
        Bytes(b"{}"),
        datetime(2024, 1, 1, tzinfo=Zone()),
    )


def test_selector_bytes_and_nonselected_classes_reject_without_foreign_callbacks():
    calls = []
    for bad in hostile_objects(calls):
        rejects(_decode_run_control, bad, FROZEN_BYTES[0])
        rejects(_decode_run_control, "RunLeaseTarget", bad)
        rejects(_encode_run_control, bad)
    assert calls == []
    for bad in (None, True, 1, bytearray(FROZEN_BYTES[0]), memoryview(FROZEN_BYTES[0]), {}, []):
        rejects(_decode_run_control, "RunLeaseTarget", bad)
        rejects(_encode_run_control, bad)


@pytest.mark.parametrize("cls,data", CASES)
def test_every_field_rejects_hostile_values_without_callbacks(cls, data):
    calls = []
    record = inert(cls, data)
    for bad in hostile_objects(calls):
        for field in fields(cls):
            rejects(_encode_run_control, replace(record, **{field.name: bad}))
    assert calls == []


@pytest.mark.parametrize("cls,data,key", ID_LIST_FIELDS)
def test_original_id_elements_reject_callbacks_before_comparison(cls, data, key):
    calls = []
    record = inert(cls, data)
    for bad in hostile_objects(calls):
        for value in ((bad,), ("a", bad), (bad, "b")):
            rejects(_encode_run_control, replace(record, **{key: value}))
    assert calls == []


@pytest.mark.parametrize("cls,data", CASES)
def test_subclasses_are_not_selected_even_with_hostile_metaclass(cls, data):
    calls = []

    class Meta(type):
        def __hash__(self):
            calls.append("hash")
            return 1

        def __eq__(self, other):
            calls.append("eq")
            return True

    class Child(cls, metaclass=Meta):
        def __getattribute__(self, name):
            calls.append("attribute")
            raise AssertionError("field access before exact class admission")

    rejects(_encode_run_control, object.__new__(Child))
    assert calls == []


def test_nested_target_rejects_nonexact_record_without_callbacks():
    calls = []

    class TargetChild(RunLeaseTarget):
        def __getattribute__(self, name):
            calls.append(name)
            raise AssertionError("nested foreign access")

    record = inert(RunFenceOriginal, FENCE)
    rejects(_encode_run_control, replace(record, lease_target=object.__new__(TargetChild)))
    assert calls == []


@pytest.mark.parametrize(
    "cls,data,key",
    (
        (RunFenceOriginal, FENCE, "kind"),
        (RunFenceOriginal, FENCE, "authorization_reason"),
        (RunResumeOutcomeOriginal, OUTCOME, "outcome"),
        (RunResumeOutcomeOriginal, OUTCOME, "reason"),
    ),
)
@pytest.mark.parametrize("bad", ("", "UNKNOWN", " applied", "private-value", 1, True, [], {}))
def test_enum_fields_are_closed_native_strings(cls, data, key, bad):
    check_both(cls, {**data, key: bad}, False)


def test_safe_repr_does_not_inspect_even_forged_field_values():
    calls = []
    bad = hostile_objects(calls)[0]
    for cls, data in CASES:
        record = cls(**{key: bad for key in data})
        assert repr(record) == cls.__name__ + "()"
    assert calls == []


def test_module_dependencies_and_public_receipt_contract_remain_separate():
    root = Path(__file__).resolve().parents[2]
    source = root / "src/ai_support/runs/records.py"
    tree = ast.parse(source.read_text())
    imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)} | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert imports <= {"__future__", "re", "dataclasses", "datetime", "ai_support.contracts"}
    package = ast.parse((source.parent / "__init__.py").read_text())
    assert len(package.body) == 1 and isinstance(package.body[0], ast.Expr)
    schema = json.loads((root / "src/ai_support/data/schemas/domain.schema.json").read_bytes())
    statuses = schema["$defs"]["CommandReceipt"]["properties"]["status"]["enum"]
    assert "canceled" not in statuses
    assert "applied" in statuses and "rejected" in statuses and "expired" in statuses
    for cls, data in CASES:
        names = {field.name for field in fields(cls)}
        assert not names & {"authorized", "qualified", "ready", "dispatch_allowed"}
        assert set(data) == names
