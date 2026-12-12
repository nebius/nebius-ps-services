"""Pure data controls only: none of these fixtures is a genuine SQL observation."""

import ast
from dataclasses import FrozenInstanceError, fields, replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from ai_support import human_lease_records as records
from ai_support.contracts import ContractRegistry, canonical_json

RAW = (
    b'{"authorization_revision":5,"expires_at":"2026-01-02T04:04:05.000000Z",'
    b'"identity_provider_id":"provider","lease_id":"0123456789abcdef0123456789abcdef",'
    b'"provider_revision":2,"recovery_generation":"recovery","tenant_id":"tenant",'
    b'"user_id":"person","validated_at":"2026-01-02T03:04:05.000000Z"}'
)
START = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
END = datetime(2026, 1, 2, 4, 4, 5, tzinfo=UTC)
LEASE = "0123456789abcdef0123456789abcdef"


@pytest.fixture(scope="module")
def registry():
    return ContractRegistry()


def original(**changes):
    value = {
        "tenant_id": "tenant",
        "user_id": "person",
        "lease_id": LEASE,
        "identity_provider_id": "provider",
        "provider_revision": 2,
        "authorization_revision": 5,
        "recovery_generation": "recovery",
        "validated_at": "2026-01-02T03:04:05.000000Z",
        "expires_at": "2026-01-02T04:04:05.000000Z",
    }
    value.update(changes)
    return value


def custody():
    return (
        "tenant",
        LEASE,
        "person",
        "a" * 64,
        "b" * 64,
        "login",
        "c" * 64,
        "provider",
        2,
        5,
        "recovery",
        START,
        END,
        END,
        RAW,
        sha256(RAW).hexdigest(),
    )


def event(**changes):
    value = {
        "schema_version": 1,
        "tenant_id": "tenant",
        "event_id": LEASE,
        "operation": "human_identity_lease_issued",
        "lease_id": LEASE,
        "user_id": "person",
        "lease_sha256": sha256(RAW).hexdigest(),
        "occurred_at": "2026-01-02T03:04:05.000000Z",
        "source_transaction_hash": "b" * 64,
        "recovery_generation": "recovery",
    }
    value.update(changes)
    return value


def snapshot(status="current", reason=None):
    return (
        1,
        RAW,
        sha256(RAW).hexdigest(),
        START,
        5,
        "active",
        "active",
        2,
        "recovery",
        0,
        None,
        status,
        reason,
    )


def changed(row, index, value):
    return row[:index] + (value,) + row[index + 1 :]


def invalid(function, *args, **kwargs):
    with pytest.raises(records.HumanLeaseError) as captured:
        function(*args, **kwargs)
    assert captured.value.code == "invalid_argument"
    assert str(captured.value) == "invalid_argument"
    assert repr(captured.value) == "HumanLeaseError('invalid_argument')"


def test_original_uses_real_schema_and_preserves_independent_exact_bytes(registry):
    assert canonical_json(original()) == RAW
    assert records._validate_original(RAW, registry=registry) is RAW
    assert records._validate_original(
        canonical_json(original(provider_revision=0)), registry=registry
    )
    value = original(provider_revision=9007199254740991, authorization_revision=9007199254740991)
    assert records._validate_original(canonical_json(value), registry=registry)


@pytest.mark.parametrize("name", tuple(original()))
def test_every_original_field_required_and_nonnullable(registry, name):
    value = original()
    del value[name]
    invalid(records._validate_original, canonical_json(value), registry=registry)
    invalid(records._validate_original, canonical_json(original(**{name: None})), registry=registry)


@pytest.mark.parametrize("name", ["trusted", "runtime_qualified", "principal", "extra"])
def test_original_closed_against_unselected_authority_fields(registry, name):
    invalid(records._validate_original, canonical_json(original(**{name: True})), registry=registry)


@pytest.mark.parametrize("name", ["provider_revision", "authorization_revision"])
@pytest.mark.parametrize("value", [True, False, -1, 1.0, 1.5, "2", [], {}, 9007199254740992])
def test_original_exact_native_revision_not_jsonschema_integer_coercion(registry, name, value):
    # json.dumps retains a float's lexical representation; canonical_json would
    # already reject an unsafe integer or erase integral-float representation.
    import json

    raw = json.dumps(original(**{name: value}), sort_keys=True, separators=(",", ":")).encode()
    invalid(records._validate_original, raw, registry=registry)


@pytest.mark.parametrize(
    "name", ["tenant_id", "user_id", "identity_provider_id", "recovery_generation"]
)
@pytest.mark.parametrize("value", ["", "x" * 513, "secret\0suffix", 1, [], {}, False])
def test_original_private_text_bounds(registry, name, value):
    invalid(
        records._validate_original, canonical_json(original(**{name: value})), registry=registry
    )


def test_unicode_is_exact_not_normalized_and_counts_codepoints(registry):
    for text in ("é", "e\u0301", "界" * 512, "😀" * 512, "\n" * 512):
        raw = canonical_json(original(tenant_id=text))
        assert records._validate_original(raw, registry=registry) == raw
    assert canonical_json(original(tenant_id="é")) != canonical_json(original(tenant_id="e\u0301"))
    invalid(records._floor_from_row, ("\ud800", "person", 0, None, 0))
    invalid(records._validate_original, RAW.replace(b'"tenant"', b'"\\ud800"'), registry=registry)


@pytest.mark.parametrize("value", ["a" * 31, "a" * 33, "A" * 32, "g" * 32, "a" * 32 + "\n", 2])
def test_lease_identifier_exact_lowercase_fullmatch(registry, value):
    invalid(records._validate_original, canonical_json(original(lease_id=value)), registry=registry)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"null",
        b"[]",
        b"NaN",
        b"Infinity",
        b"\xff",
        b"\xef\xbb\xbf" + RAW,
        b" " + RAW,
        RAW + b"\n",
        RAW.replace(b'"tenant_id":"tenant"', b'"tenant_id":"tenant","tenant_id":"tenant"'),
        RAW.replace(b'"tenant"', b'"ten\\u0061nt"'),
        b"[" * 1100 + b"0" + b"]" * 1100,
    ],
)
def test_original_encoding_duplicate_canonical_and_structure_failures(registry, raw):
    invalid(records._validate_original, raw, registry=registry)


@pytest.mark.parametrize(
    "value",
    [
        "2026-01-02T03:04:05Z",
        "2026-01-02T03:04:05.00000Z",
        "2026-01-02T03:04:05.0000000Z",
        "2026-01-02T03:04:05.000000+00:00",
        "2026-01-02t03:04:05.000000z",
        "2026-01-02 03:04:05.000000Z",
        "2026-01-02T03:04:60.000000Z",
        "2026-02-29T03:04:05.000000Z",
        "0000-01-02T03:04:05.000000Z",
        "10000-01-02T03:04:05.000000Z",
        "٢٠٢٦-01-02T03:04:05.000000Z",
        "2026-01-02T03:04:05.000000Z\n",
    ],
)
def test_timestamp_grammar_rejects_aliases_and_non_gregorian_dates(registry, value):
    invalid(
        records._validate_original, canonical_json(original(validated_at=value)), registry=registry
    )


def test_finite_interval_endpoints_without_addition_overflow(registry):
    for start, end in (
        ("0001-01-01T00:00:00.000000Z", "0001-01-01T00:00:00.000001Z"),
        ("9999-12-31T23:59:58.999999Z", "9999-12-31T23:59:59.999999Z"),
        ("2024-02-29T23:00:00.000000Z", "2024-03-01T00:00:00.000000Z"),
    ):
        raw = canonical_json(original(validated_at=start, expires_at=end))
        assert records._validate_original(raw, registry=registry) == raw
    for end in (
        "2026-01-02T03:04:05.000000Z",
        "2026-01-02T03:04:04.999999Z",
        "2026-01-02T04:04:05.000001Z",
    ):
        invalid(
            records._validate_original, canonical_json(original(expires_at=end)), registry=registry
        )


def test_defensive_byte_and_node_ceilings_at_equal_and_one_over(registry):
    # Helper-only representation controls: valid nine-scalar originals have ten
    # nodes and cannot reach these ceilings under their smaller field bounds.
    exact = canonical_json({"x": "a" * 32760})
    assert len(exact) == 32768
    assert records._decode(exact) == {"x": "a" * 32760}
    invalid(records._decode, canonical_json({"x": "a" * 32761}))
    assert records._decode(canonical_json({"x": [0] * 62})) == {"x": [0] * 62}
    invalid(records._decode, canonical_json({"x": [0] * 63}))
    invalid(records._validate_original, exact, registry=registry)
    invalid(records._publication_event_from_record, exact)


def test_custody_exact_fields_and_original_hash(registry):
    result = records._custody_from_row(custody(), registry=registry)
    assert tuple(getattr(result, field.name) for field in fields(result)) == custody()
    assert result.wire_bytes is RAW
    sensitive = changed(custody(), 5, "sensitive_reauthentication")
    assert records._custody_from_row(sensitive, registry=registry).source_purpose == sensitive[5]


@pytest.mark.parametrize(
    "index,value",
    [
        (0, "other"),
        (1, "f" * 32),
        (2, "other"),
        (7, "other"),
        (8, 3),
        (9, 6),
        (10, "other"),
        (11, START + timedelta(microseconds=1)),
        (12, END - timedelta(microseconds=1)),
        (15, "f" * 64),
    ],
)
def test_custody_rejects_each_valid_shaped_wire_column_mismatch(registry, index, value):
    invalid(records._custody_from_row, changed(custody(), index, value), registry=registry)


@pytest.mark.parametrize("index", range(16))
def test_every_custody_field_nonnullable(registry, index):
    invalid(records._custody_from_row, changed(custody(), index, None), registry=registry)


@pytest.mark.parametrize("index", [3, 4, 6, 15])
@pytest.mark.parametrize("value", ["a" * 63, "a" * 65, "A" * 64, "a" * 64 + "\n"])
def test_custody_digest_lexical_refinements(registry, index, value):
    invalid(records._custody_from_row, changed(custody(), index, value), registry=registry)


def test_original_token_ceiling_integral_seconds_and_microsecond_endpoints(registry):
    invalid(
        records._custody_from_row,
        changed(custody(), 13, END - timedelta(seconds=1)),
        registry=registry,
    )
    invalid(
        records._custody_from_row,
        changed(custody(), 13, END + timedelta(microseconds=1)),
        registry=registry,
    )
    row = changed(custody(), 13, END + timedelta(days=1))
    assert records._custody_from_row(row, registry=registry).original_id_token_expires_at == row[13]
    for start, end in (
        (datetime.min.replace(tzinfo=UTC), datetime(1, 1, 1, 0, 0, 1, tzinfo=UTC)),
        (
            datetime(9999, 12, 31, 23, 59, 58, 999999, tzinfo=UTC),
            datetime(9999, 12, 31, 23, 59, 59, tzinfo=UTC),
        ),
    ):

        def wire(value):
            return f"{value.year:04d}-{value.month:02d}-{value.day:02d}T{value.hour:02d}:{value.minute:02d}:{value.second:02d}.{value.microsecond:06d}Z"

        raw = canonical_json(original(validated_at=wire(start), expires_at=wire(end)))
        row = custody()[:11] + (start, end, end, raw, sha256(raw).hexdigest())
        assert records._custody_from_row(row, registry=registry).expires_at == end


@pytest.mark.parametrize(
    "zone", [UTC, timezone(timedelta(0), "zero"), ZoneInfo("UTC"), ZoneInfo("Etc/UTC")]
)
def test_native_utc_normalization_is_detached_and_never_float_based(registry, zone):
    row = (
        custody()[:11]
        + tuple(item.replace(tzinfo=zone) for item in custody()[11:14])
        + custody()[14:]
    )
    result = records._custody_from_row(row, registry=registry)
    assert result.validated_at.tzinfo is UTC
    assert result.expires_at.tzinfo is UTC
    assert result.original_id_token_expires_at.tzinfo is UTC
    snap = records._snapshot_from_fields(
        changed(snapshot(), 3, START.replace(tzinfo=zone)), registry=registry
    )
    assert snap.observed_at.tzinfo is UTC


@pytest.mark.parametrize(
    "zone",
    [
        None,
        timezone(timedelta(hours=1)),
        timezone(timedelta(hours=-1)),
        ZoneInfo("Etc/GMT"),
        ZoneInfo("Europe/London"),
    ],
)
def test_nonselected_timezones_are_rejected_even_when_offset_is_zero(registry, zone):
    instant = START.replace(tzinfo=zone)
    invalid(records._custody_from_row, changed(custody(), 11, instant), registry=registry)
    invalid(records._snapshot_from_fields, changed(snapshot(), 3, instant), registry=registry)


@pytest.mark.parametrize(
    "row",
    [
        ("tenant", "person", 0, None, 0),
        ("tenant", "person", 1, "ordinary source ID", 1),
        ("tenant", "person", 9007199254740991, "e" * 512, 9007199254740991),
    ],
)
def test_floor_zero_and_positive_forms_preserve_original_event_vocabulary(row):
    result = records._floor_from_row(row)
    assert tuple(getattr(result, field.name) for field in fields(result)) == row


@pytest.mark.parametrize(
    "minimum,event_id,tenant_revision",
    [
        (0, "event", 0),
        (0, None, 1),
        (1, None, 1),
        (1, "event", 0),
        (True, "event", 1),
        (1, "", 1),
        (1, "x" * 513, 1),
        (1, "event", 1.0),
        (-1, None, 0),
        (1, "event", 9007199254740992),
    ],
)
def test_floor_intrinsic_consistency_and_exact_types(minimum, event_id, tenant_revision):
    invalid(records._floor_from_row, ("tenant", "person", minimum, event_id, tenant_revision))


@pytest.mark.parametrize("count,charge", [(0, 0), (1, 1), (4096, 67108864)])
def test_budget_inclusive_bounds_are_data_not_reservation(count, charge):
    result = records._budget_from_row(("tenant", count, charge))
    assert (result.original_count, result.charged_bytes) == (count, charge)


@pytest.mark.parametrize(
    "count,charge",
    [
        (0, 1),
        (1, 0),
        (-1, 1),
        (4097, 1),
        (1, -1),
        (1, 67108865),
        (True, 1),
        (1, False),
        (1.0, 1),
        (1, "1"),
    ],
)
def test_budget_denies_one_over_and_inconsistent_counters(count, charge):
    invalid(records._budget_from_row, ("tenant", count, charge))


def test_event_closed_round_trip_preserves_fields_without_issuing_event():
    value = event()
    result = records._publication_event_from_record(canonical_json(value))
    assert {field.name: getattr(result, field.name) for field in fields(result)} == value
    value["tenant_id"] = "mutated fixture"
    assert result.tenant_id == "tenant"


@pytest.mark.parametrize("name", tuple(event()))
def test_every_event_field_required_nonnullable_and_no_extensions(name):
    value = event()
    del value[name]
    invalid(records._publication_event_from_record, canonical_json(value))
    invalid(records._publication_event_from_record, canonical_json(event(**{name: None})))
    invalid(records._publication_event_from_record, canonical_json(event(unknown="rejected")))


@pytest.mark.parametrize(
    "name,value",
    [
        ("schema_version", True),
        ("schema_version", 0),
        ("schema_version", 2),
        ("operation", "other"),
        ("event_id", "f" * 32),
        ("lease_id", "A" * 32),
        ("lease_sha256", "g" * 64),
        ("source_transaction_hash", "b" * 64 + "\n"),
        ("occurred_at", "2026-01-02T03:04:05Z"),
        ("tenant_id", "\0"),
        ("user_id", "x" * 513),
        ("recovery_generation", ""),
    ],
)
def test_event_intrinsic_fields_have_no_issuance_fallback(name, value):
    invalid(records._publication_event_from_record, canonical_json(event(**{name: value})))


SNAPSHOT_CASES = (
    ("unavailable", "missing_original", "none"),
    ("unavailable", "invalid_original", "none"),
    ("unavailable", "missing_current", "original"),
    ("unavailable", "inconsistent_denial", "original"),
    ("unavailable", "revision_regression", "complete"),
    ("expired", "expired", "complete"),
    ("revoked", "provider_changed", "complete"),
    ("revoked", "identity_suspended", "complete"),
    ("revoked", "recovery_required", "complete"),
    ("revoked", "explicit_revocation", "complete"),
    ("current", None, "complete"),
)


def shaped_snapshot(status, reason, shape):
    row = snapshot(status, reason)
    if shape == "none":
        return (1, None, None, START, *([None] * 7), status, reason)
    if shape == "original":
        return row[:4] + (None,) * 7 + row[11:]
    return row


@pytest.mark.parametrize("status,reason,shape", SNAPSHOT_CASES)
def test_every_selected_snapshot_shape_and_fixed_false(registry, status, reason, shape):
    row = shaped_snapshot(status, reason, shape)
    result = records._snapshot_from_fields(row, registry=registry)
    assert tuple(getattr(result, field.name) for field in fields(result)) == row
    assert result.runtime_qualified is False


@pytest.mark.parametrize("status", ["current", "expired", "revoked", "unavailable"])
@pytest.mark.parametrize(
    "reason",
    [
        None,
        "missing_original",
        "invalid_original",
        "missing_current",
        "inconsistent_denial",
        "revision_regression",
        "expired",
        "provider_changed",
        "identity_suspended",
        "recovery_required",
        "explicit_revocation",
    ],
)
def test_snapshot_status_reason_cross_product_is_closed(registry, status, reason):
    selected = {(a, b): c for a, b, c in SNAPSHOT_CASES}
    if (status, reason) in selected:
        row = shaped_snapshot(status, reason, selected[status, reason])
        assert records._snapshot_from_fields(row, registry=registry).runtime_qualified is False
    else:
        invalid(records._snapshot_from_fields, snapshot(status, reason), registry=registry)


@pytest.mark.parametrize("status,reason,shape", SNAPSHOT_CASES)
def test_snapshot_nullability_cannot_smuggle_partial_facts(registry, status, reason, shape):
    row = shaped_snapshot(status, reason, shape)
    indices = range(4, 11) if shape != "complete" else range(4, 10)
    for index in indices:
        replacement = snapshot()[index] if shape != "complete" else None
        if shape != "complete" and replacement is None:
            replacement = "event"
        invalid(records._snapshot_from_fields, changed(row, index, replacement), registry=registry)
    invalid(
        records._snapshot_from_fields,
        changed(row, 1, None if row[1] is not None else RAW),
        registry=registry,
    )
    invalid(
        records._snapshot_from_fields,
        changed(row, 2, None if row[2] is not None else "a" * 64),
        registry=registry,
    )


def test_snapshot_does_not_recompute_current_diagnosis(registry):
    # Deliberately contrary semantic facts: a pure factory checks supplied shape,
    # while the genuine future SQL owner alone selects current diagnostics.
    row = (
        1,
        RAW,
        sha256(RAW).hexdigest(),
        END + timedelta(days=30),
        0,
        "suspended",
        "disabled",
        99,
        "different",
        100,
        "event",
        "current",
        None,
    )
    result = records._snapshot_from_fields(row, registry=registry)
    assert result.sql_status == "current" and result.runtime_qualified is False
    for state in ("active", "awaiting_assignment", "suspended"):
        for provider in ("draft", "tested", "active", "disabled", "retired"):
            records._snapshot_from_fields(
                changed(changed(snapshot(), 5, state), 6, provider), registry=registry
            )


@pytest.mark.parametrize(
    "index,value",
    [
        (0, True),
        (0, 0),
        (0, 2),
        (2, "a" * 64),
        (4, True),
        (4, -1),
        (5, "unknown"),
        (6, "unknown"),
        (7, 1.0),
        (8, ""),
        (9, 9007199254740992),
        (10, "\0"),
        (11, "ready"),
        (12, "unknown"),
    ],
)
def test_snapshot_scalar_failures_are_invalid_argument(registry, index, value):
    invalid(records._snapshot_from_fields, changed(snapshot(), index, value), registry=registry)


def test_all_records_have_closed_private_construction_and_safe_immutable_repr(registry):
    values = (
        records._custody_from_row(custody(), registry=registry),
        records._floor_from_row(("tenant", "person", 0, None, 0)),
        records._budget_from_row(("tenant", 0, 0)),
        records._publication_event_from_record(canonical_json(event())),
        records._snapshot_from_fields(snapshot(), registry=registry),
    )
    for value in values:
        assert repr(value) == "<" + type(value).__name__ + ">"
        assert not hasattr(value, "__dict__")
        first = fields(value)[0].name
        with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
            setattr(value, first, "changed")
        invalid(type(value))
        invalid(type(value), authority=object(), runtime_qualified=True)
        invalid(replace, value, **{first: "changed"})
    snap = values[-1]
    assert "runtime_qualified" not in {field.name for field in fields(snap)}
    with pytest.raises((FrozenInstanceError, AttributeError, TypeError)):
        snap.runtime_qualified = True
    with pytest.raises((records.HumanLeaseError, TypeError)):
        replace(snap, runtime_qualified=True)
    with pytest.raises(AttributeError):
        object.__setattr__(snap, "runtime_qualified", True)
    assert snap.runtime_qualified is False


def test_all_factories_reject_non_native_carriers_before_callbacks(registry):
    calls = []

    def trap(*args, **kwargs):
        calls.append("callback")
        raise AssertionError("Hostile callback executed")

    class Meta(type):
        __eq__ = __hash__ = trap

    class Hostile(metaclass=Meta):
        __len__ = __iter__ = __getitem__ = __eq__ = __hash__ = __str__ = __repr__ = trap

    class BadBytes(bytes):
        __len__ = __iter__ = __eq__ = __hash__ = decode = trap

    class BadTuple(tuple):
        __len__ = __iter__ = __getitem__ = trap

    class BadString(str):
        __len__ = __eq__ = __hash__ = encode = trap

    class BadInt(int):
        __lt__ = __le__ = __eq__ = __hash__ = __bool__ = trap

    class BadDate(datetime):
        __getattribute__ = trap

    class BadZone(tzinfo):
        utcoffset = dst = tzname = trap

    class BadZoneInfo(ZoneInfo):
        utcoffset = dst = tzname = trap

    class BadRegistry(ContractRegistry):
        validate = trap

    for carrier in (Hostile(), BadBytes(RAW), bytearray(RAW), memoryview(RAW), RAW.decode()):
        invalid(records._validate_original, carrier, registry=registry)
        invalid(records._publication_event_from_record, carrier)
    for function, row, kwargs in (
        (records._custody_from_row, custody(), {"registry": registry}),
        (records._floor_from_row, ("tenant", "person", 0, None, 0), {}),
        (records._budget_from_row, ("tenant", 0, 0), {}),
        (records._snapshot_from_fields, snapshot(), {"registry": registry}),
    ):
        for carrier in (Hostile(), BadTuple(row), list(row), iter(row), row[:-1], (*row, None)):
            invalid(function, carrier, **kwargs)
    for bad in (Hostile(), BadString("tenant")):
        invalid(records._budget_from_row, (bad, 0, 0))
        invalid(records._custody_from_row, changed(custody(), 3, bad), registry=registry)
        invalid(records._snapshot_from_fields, changed(snapshot(), 11, bad), registry=registry)
    for bad in (Hostile(), BadInt(1)):
        invalid(records._budget_from_row, ("tenant", bad, 1))
        invalid(records._snapshot_from_fields, changed(snapshot(), 4, bad), registry=registry)
    for bad in (
        BadDate(2026, 1, 1, tzinfo=UTC),
        START.replace(tzinfo=BadZone()),
        START.replace(tzinfo=BadZoneInfo("UTC")),
    ):
        invalid(records._snapshot_from_fields, changed(snapshot(), 3, bad), registry=registry)
        invalid(records._custody_from_row, changed(custody(), 11, bad), registry=registry)
    for bad in (Hostile(), object.__new__(BadRegistry), None):
        invalid(records._validate_original, RAW, registry=bad)
        invalid(records._custody_from_row, custody(), registry=bad)
        invalid(records._snapshot_from_fields, snapshot(), registry=bad)
    assert calls == []


def test_registry_is_real_class_owner_without_duck_validation(registry):
    invalid(records._validate_original, RAW, registry=object.__new__(ContractRegistry))
    # Internal schema/cache integrity stays with the existing registry owner;
    # this module deliberately adds no alternate loader or monkeypatch defense.
    assert type(registry) is ContractRegistry


@pytest.mark.parametrize(
    "code", ["invalid_argument", "unavailable", "expired", "capacity_exhausted", "source_conflict"]
)
def test_error_vocabulary_remains_available_only_as_fixed_diagnostics(code):
    error = records.HumanLeaseError(code)
    assert error.code == code and str(error) == code
    with pytest.raises(ValueError, match="^Invalid human lease diagnostic$"):
        records.HumanLeaseError("sensitive input must not appear")


def test_static_module_has_no_sql_authority_io_or_id_generation_owner():
    path = Path(records.__file__)
    tree = ast.parse(path.read_text())
    imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imports <= {"dataclasses", "datetime", "hashlib", "zoneinfo", "ai_support.contracts"}
    assert {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } <= {"re"}
    names = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    assert not names & {
        "publish_created_session",
        "read_browser_original",
        "read_identity_snapshot",
        "advance_user_lease_floor",
    }
    forbidden = {
        "open",
        "connect",
        "execute",
        "now",
        "utcnow",
        "time",
        "timestamp",
        "fromtimestamp",
        "token_hex",
        "uuid4",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = (
                node.func.attr
                if isinstance(node.func, ast.Attribute)
                else node.func.id
                if isinstance(node.func, ast.Name)
                else None
            )
            assert name not in forbidden
