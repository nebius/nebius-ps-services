"""Inert codec fixtures use real pure owners, never authenticated runtime evidence."""

import base64
import dataclasses
import hashlib
import json
from threading import Event

import pytest
from tests.unit import test_resource_coverage as coverage_fixtures
from tests.unit import test_resource_recovery as recovery_fixtures

from ai_support import resource_control_records as records
from ai_support import resource_coverage as c3
from ai_support import resource_observation_candidates as c2
from ai_support.contracts import canonical_json
from ai_support.resource_contract import load_resource_contract_schema

HASH = "a" * 64
EVIDENCE = b"invented evidence, not an issuer"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def projection(value):
    """Independent test projection using declared dataclass fields, not codec layouts."""
    if type(value) is bytes:
        return {
            "encoding": "base64",
            "sha256": sha(value),
            "data": base64.b64encode(value).decode(),
        }
    if type(value) is tuple:
        return [projection(item) for item in value]
    if dataclasses.is_dataclass(value):
        return {
            field.name: projection(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    return value


def request_wire(value):
    return canonical_json(
        {
            "format": value.format,
            "operation": value.operation,
            "request_id": value.request_id,
            "scope": projection(value.scope),
            "original_controller_fence": projection(value.original_controller_fence),
            "payload": {key: projection(item) for key, item in value.payload},
            "evidence": projection(value.evidence),
        }
    )


def request(operation, scope, fence, payload, evidence_ids):
    result = records.ResourceControlRequest(
        format="aep.resource-control-store-request.v1",
        operation=operation,
        request_id=operation + "-request",
        scope=scope,
        original_controller_fence=fence,
        payload=tuple(sorted(payload.items())),
        evidence=tuple(
            records.EvidenceBlob(
                evidence_id=ident, media_type="application/octet-stream", content=EVIDENCE
            )
            for ident in sorted(set(evidence_ids))
        ),
        canonical_bytes=b"",
    )
    return dataclasses.replace(result, canonical_bytes=request_wire(result))


@pytest.fixture(scope="module")
def schema_bytes():
    return load_resource_contract_schema()


@pytest.fixture(scope="module")
def scenario(schema_bytes):
    original = coverage_fixtures.arguments(schema_bytes)
    reg = original["registration"]
    reg = dataclasses.replace(
        reg,
        recovery=recovery_fixtures.seal(reg.recovery, qualification_receipt_sha256=sha(EVIDENCE)),
    )
    args = coverage_fixtures.arguments(schema_bytes, reg=reg)
    args["qualification"] = dataclasses.replace(
        args["qualification"],
        qualification_receipt_sha256=sha(EVIDENCE),
        method_receipts=tuple(
            dataclasses.replace(item, receipt_sha256=sha(EVIDENCE))
            for item in args["qualification"].method_receipts
        ),
    )
    args["correlations"] = tuple(
        dataclasses.replace(item, evidence_sha256=sha(EVIDENCE)) for item in args["correlations"]
    )
    coverage = coverage_fixtures.classify(args)
    assert coverage.intervals
    scope = records.StoreScope(
        binding_json=reg.recovery.binding_json,
        binding_sha256=sha(reg.recovery.binding_json),
        resource_generation=1,
    )
    fence = records.ControllerFence(
        acquisition_request_id="fence-request",
        binding_sha256=scope.binding_sha256,
        controller_id="controller",
        custody_evidence_sha256=sha(EVIDENCE),
        epoch=1,
        predecessor_fence_sha256=None,
        receive_clock_id=reg.recovery.receive_clock_id,
        resource_generation=1,
    )
    source = reg.observation.registered_sources[0]
    assignment = records.SourceAssignment(
        source_id=source.source_id,
        source_incarnation=source.source_incarnation,
        source_kind=source.source_kind,
        scope=source.scope,
        scope_uid=source.scope_uid,
        allowed_metric_keys=reg.recovery.metric_keys,
        allowed_condition_keys=reg.recovery.condition_keys,
        authenticated_subject_sha256=sha(EVIDENCE),
        clock_correlation_id=args["correlations"][0].correlation_id,
    )
    pin = records.OwnerClockPin(
        evidence_sha256=sha(EVIDENCE),
        observation_id="clock-observation",
        observed_at=args["observation_candidate"].received_time_pins.received_at,
        observed_monotonic_ms=100,
        receive_clock_id=fence.receive_clock_id,
    )
    registration = records.RegistrationReceipt(
        accepted_at=pin.observed_at,
        binding_sha256=scope.binding_sha256,
        controller_fence=fence,
        platform_profile_digest=reg.recovery.platform_profile_digest,
        policy_sha256=reg.recovery.policy_sha256,
        profile_sha256=reg.recovery.profile_sha256,
        qualification_receipt_ids=("qualified",),
        receive_clock_id=fence.receive_clock_id,
        registration_id="registration",
        registration_sha256=reg.recovery.registration_sha256,
        request_sha256=HASH,
        revision=1,
        source_assignments=(assignment,),
        topology_sha256=sha(b"{}"),
    )
    head = records.SourceHeadRevision(
        source_id=source.source_id,
        source_incarnation=source.source_incarnation,
        last_sequence=1,
        revision=1,
    )
    expected = records.ExpectedRecoveryHead(
        authority_revision=1,
        binding_sha256=scope.binding_sha256,
        decision_revision=1,
        lease_epoch=1,
        lease_id="lease",
        recovery_revision=0,
        registration_revision=1,
        resource_generation=1,
        source_head_revisions=(head,),
        stop_sha256=None,
    )
    current = records.CurrentRecoveryFences(
        authority_revision=1,
        binding_sha256=scope.binding_sha256,
        cancellation_revision=0,
        containment_receipt_sha256=HASH,
        decision_revision=1,
        lease_epoch=1,
        lease_id="lease",
        owner_clock_pin=pin,
        recovery_revision=0,
        registration_revision=1,
        reservation_snapshot_sha256=HASH,
        resource_generation=1,
        source_head_revisions=(head,),
        stop_sha256=None,
    )
    batch = json.loads(args["batch_json"])
    public_receipt = canonical_json(
        {
            "batch_id": batch["batch_id"],
            "receipt_id": "ingestion",
            "accepted_at": pin.observed_at,
            "observation_ids": list(args["observation_candidate"].validated_observation_ids),
        }
    )
    ingestion = records.DurableIngestionReceipt(
        batch_candidate_sha256=sha(canonical_json(projection(args["observation_candidate"]))),
        batch_sha256=sha(args["batch_json"]),
        binding_sha256=scope.binding_sha256,
        controller_fence=fence,
        coverage_candidate_sha256=sha(canonical_json(projection(coverage))),
        custody_sha256=HASH,
        first_received_pins=args["observation_candidate"].received_time_pins,
        observation_receipt=public_receipt,
        prior_source_heads=(),
        registration_id="registration",
        registration_revision=1,
        registration_sha256=reg.recovery.registration_sha256,
        request_id="ingestion-request",
        request_sha256=HASH,
        resource_generation=1,
        source_heads=(head,),
    )
    snapshot = records.StoreSnapshot(
        controller_fence=fence,
        receive_custody=args["received_pins"],
        recovery_revision=0,
        recovery_state=None,
        registration_receipt=registration,
        registration_status="active",
        registration_status_revision=1,
        replay_snapshot=c2.ObservationReplaySnapshot(
            batches=(), sequence_heads=(), retained_sequences=()
        ),
        retained_request_ids=("ingestion-request",),
        scope=scope,
        source_heads=(head,),
    )
    durable_recovery = records.DurableRecoveryReceipt(
        candidate_sha256=HASH,
        controller_fence=fence,
        evidence_sha256=HASH,
        history_sha256=HASH,
        preserved_stop_sha256=None,
        prior_recovery_revision=0,
        recovery_revision=1,
        request_id="recovery-request",
        request_sha256=HASH,
    )
    status = records.RegistrationStatusReceipt(
        controller_fence=fence,
        evidence_sha256=HASH,
        prior_status_revision=1,
        registration_id="registration",
        request_id="revoke",
        request_sha256=HASH,
        status="revoked",
        status_revision=2,
    )
    values = (
        scope,
        fence,
        assignment,
        head,
        pin,
        registration,
        status,
        expected,
        current,
        ingestion,
        snapshot,
        durable_recovery,
    )
    qualification_ids = [
        args["qualification"].qualification_receipt_id,
        *(row.receipt_id for row in args["qualification"].method_receipts),
    ]
    clock_ids = [row.correlation_id for row in args["correlations"]]
    registration_payload = {
        "accepted_pin": pin,
        "assembly_evidence_id": "assembly",
        "clock_evidence_ids": tuple(sorted(clock_ids)),
        "correlations": args["correlations"],
        "coverage_registration": reg,
        "expected_registration_revision": 0,
        "qualification": args["qualification"],
        "qualification_evidence_ids": tuple(sorted(set(qualification_ids))),
        "registration_id": "registration",
        "service_peer_evidence_id": "peer",
        "source_assignments": (assignment,),
        "topology_evidence_id": "topology",
        "topology_json": b"{}",
    }
    requests = [
        request(
            "fence",
            scope,
            None,
            {
                "controller_id": "controller",
                "custody_evidence_id": "custody",
                "expected_fence": None,
                "receive_clock_id": fence.receive_clock_id,
            },
            ("custody",),
        ),
        request(
            "registration",
            scope,
            fence,
            registration_payload,
            (*qualification_ids, *clock_ids, "assembly", "peer", "topology"),
        ),
        request(
            "revocation",
            scope,
            fence,
            {
                "expected_registration_revision": 1,
                "expected_status_revision": 1,
                "registration_id": "registration",
                "revocation_evidence_id": "revoke",
            },
            ("revoke",),
        ),
        request(
            "ingestion",
            scope,
            fence,
            {
                "batch_candidate": args["observation_candidate"],
                "batch_json": args["batch_json"],
                "correlations": args["correlations"],
                "coverage_candidate": coverage,
                "expected_source_heads": (),
                "first_received_pins": args["observation_candidate"].received_time_pins,
                "originating_batch_ids": (),
                "qualification": args["qualification"],
                "receipt_id": "ingestion",
                "receive_clock_evidence_id": "clock",
                "registration_receipt": registration,
                "schema_sha256": sha(schema_bytes),
                "source_peer_evidence_id": "peer",
            },
            ("clock", "peer"),
        ),
    ]
    recovery_case = recovery_fixtures.make_case(schema_bytes)
    recovery_candidate = recovery_fixtures.evaluate(recovery_case)
    recovery_fence = dataclasses.replace(fence, receive_clock_id="clock")
    recovery_current = dataclasses.replace(
        current, owner_clock_pin=dataclasses.replace(pin, receive_clock_id="clock")
    )
    requests.append(
        request(
            "recovery",
            scope,
            recovery_fence,
            {
                "candidate": recovery_candidate,
                "compiler_policy": recovery_case["policy"],
                "current_fences": recovery_current,
                "expected_head": expected,
                "ingestion_receipt_ids": ("ingestion",),
                "now": recovery_case["now"],
                "owner_evidence_ids": ("owner",),
                "policy_json": recovery_case["policy"].policy_json,
                "prior_state_sha256": None,
                "recovery_evidence": recovery_case["evidence"],
                "registration": recovery_case["registration"],
                "schema_sha256": sha(schema_bytes),
            },
            ("owner",),
        )
    )
    return {
        "records": {type(row).__name__: row for row in values},
        "requests": {row.operation: row for row in requests},
        "coverage_args": args,
        "coverage_candidate": coverage,
        "recovery_case": recovery_case,
        "recovery_candidate": recovery_candidate,
    }


RECORD_NAMES = (
    "ControllerFence",
    "CurrentRecoveryFences",
    "DurableIngestionReceipt",
    "DurableRecoveryReceipt",
    "ExpectedRecoveryHead",
    "OwnerClockPin",
    "RegistrationReceipt",
    "RegistrationStatusReceipt",
    "SourceAssignment",
    "SourceHeadRevision",
    "StoreScope",
    "StoreSnapshot",
)


def encode(value, schema):
    return records._encode_resource_control_record(value, schema_bytes=schema, cancel_event=Event())


def decode(kind, raw, schema):
    return records._decode_resource_control_record(
        kind, raw, schema_bytes=schema, cancel_event=Event()
    )


@pytest.mark.parametrize("kind", RECORD_NAMES)
def test_all_twelve_exact_records_round_trip_complete_values(kind, scenario, schema_bytes):
    value = scenario["records"][kind]
    expected = canonical_json(projection(value))
    raw = encode(value, schema_bytes)
    assert raw == expected
    result = decode(kind, expected, schema_bytes)
    assert type(result) is type(value) and result == value and result is not value
    assert not hasattr(result, "__dict__")
    assert "controller" not in repr(result).removeprefix("<ai_support.resource_control_records.")


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
def test_all_five_complete_envelopes_preserve_original_bytes(operation, scenario, schema_bytes):
    value = scenario["requests"][operation]
    raw = records._encode_resource_control_request(
        value, schema_bytes=schema_bytes, cancel_event=Event()
    )
    assert raw == request_wire(value) == value.canonical_bytes
    result = records._decode_resource_control_request(
        raw, schema_bytes=schema_bytes, cancel_event=Event()
    )
    assert type(result) is records.ResourceControlRequest and result == value
    assert result is not value and type(result.payload) is tuple


def test_decoded_originals_work_with_real_c3_and_c4_functions(scenario, schema_bytes):
    registration = records._decode_resource_control_request(
        scenario["requests"]["registration"].canonical_bytes,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )
    payload = dict(registration.payload)
    args = {
        **scenario["coverage_args"],
        "registration": payload["coverage_registration"],
        "qualification": payload["qualification"],
        "correlations": payload["correlations"],
    }
    assert coverage_fixtures.classify(args) == scenario["coverage_candidate"]
    decoded = records._decode_resource_control_request(
        scenario["requests"]["recovery"].canonical_bytes,
        schema_bytes=schema_bytes,
        cancel_event=Event(),
    )
    payload = dict(decoded.payload)
    case = {
        **scenario["recovery_case"],
        "policy": payload["compiler_policy"],
        "registration": payload["registration"],
        "evidence": payload["recovery_evidence"],
        "now": payload["now"],
    }
    assert recovery_fixtures.evaluate(case) == scenario["recovery_candidate"]


@pytest.mark.parametrize("kind", RECORD_NAMES)
def test_every_wire_field_required_and_no_extras(kind, scenario, schema_bytes):
    body = projection(scenario["records"][kind])
    for key in body:
        changed = dict(body)
        del changed[key]
        with pytest.raises(ValueError, match="^resource_control_shape$"):
            decode(kind, canonical_json(changed), schema_bytes)
    with pytest.raises(ValueError, match="^resource_control_shape$"):
        decode(kind, canonical_json({**body, "extra": None}), schema_bytes)


def replace_payload(value, **changes):
    changed = dataclasses.replace(
        value, payload=tuple(sorted((dict(value.payload) | changes).items()))
    )
    return dataclasses.replace(changed, canonical_bytes=request_wire(changed))


def check_request(value, schema):
    raw = records._encode_resource_control_request(value, schema_bytes=schema, cancel_event=Event())
    return records._decode_resource_control_request(raw, schema_bytes=schema, cancel_event=Event())


@pytest.mark.parametrize("field", ("operation", "payload-name"))
def test_native_envelope_names_are_bounded_before_hashing(
    field, monkeypatch, scenario, schema_bytes
):
    value = scenario["requests"]["fence"]
    oversized = "x" * 129
    if field == "operation":

        class CheckedOperations(dict):
            def __contains__(self, key):
                assert len(key) <= 128, "unbounded operation reached a hash lookup"
                return super().__contains__(key)

        monkeypatch.setattr(records, "_PAYLOADS", CheckedOperations(records._PAYLOADS))
        changed = dataclasses.replace(value, operation=oversized)
    else:
        original_set = set

        def checked_set(items):
            items = tuple(items)
            assert all(type(item) is not str or len(item) <= 128 for item in items), (
                "unbounded payload name reached hashing"
            )
            return original_set(items)

        monkeypatch.setattr(records, "set", checked_set, raising=False)
        changed = dataclasses.replace(
            value, payload=((oversized, value.payload[0][1]), *value.payload[1:])
        )
    with pytest.raises(ValueError, match="^resource_control_bounds$"):
        records._encode_resource_control_request(
            changed, schema_bytes=schema_bytes, cancel_event=Event()
        )


@pytest.mark.parametrize("api", ("encode", "decode"))
def test_resealed_empty_recovery_metrics_refuse_at_codec_boundary(api, scenario, schema_bytes):
    value = scenario["requests"]["recovery"]
    registration = recovery_fixtures.seal(dict(value.payload)["registration"], metric_keys=())
    # The original evaluator refuses this intrinsically invalid registration even
    # with a matching fingerprint. The inert codec must retain that same boundary.
    with pytest.raises(ValueError):
        recovery_fixtures.evaluate(scenario["recovery_case"], registration=registration)
    changed = replace_payload(value, registration=registration)
    with pytest.raises(ValueError, match="^resource_control_identity$"):
        if api == "encode":
            records._encode_resource_control_request(
                changed, schema_bytes=schema_bytes, cancel_event=Event()
            )
        else:
            records._decode_resource_control_request(
                changed.canonical_bytes, schema_bytes=schema_bytes, cancel_event=Event()
            )


@pytest.mark.parametrize(
    "slot",
    (
        "memory-container",
        "memory-ancestor",
        "storage-container",
        "storage-volume",
        "inodes-container",
        "pids-container",
        "cpu-container",
    ),
)
@pytest.mark.parametrize("mutation", ("at-limit", "over-limit", "wrong-limit"))
def test_recovery_interval_original_limit_and_counter_bounds(
    slot, mutation, scenario, schema_bytes
):
    value = scenario["requests"]["recovery"]
    evidence = dict(value.payload)["recovery_evidence"]
    interval = next(row for row in evidence.intervals if row.key.signal_slot == slot)
    if mutation == "wrong-limit":
        # CPU has no finite effective limit; its selected counter is independently
        # bounded to10000 and its nullable limit is already a shape obligation.
        updates = {"effective_limit": (interval.effective_limit or 10000) + 1}
        code = "shape" if slot == "cpu-container" else "identity"
    else:
        cap = interval.effective_limit if interval.effective_limit is not None else 10000
        field = "max_usage" if interval.max_usage is not None else "min_available"
        updates = {field: cap + (mutation == "over-limit")}
        code = "bounds"
    changed_interval = dataclasses.replace(interval, **updates)
    changed_evidence = dataclasses.replace(
        evidence,
        intervals=tuple(changed_interval if row is interval else row for row in evidence.intervals),
    )
    changed = replace_payload(value, recovery_evidence=changed_evidence)
    if mutation == "at-limit":
        # A valid counter may be unsafe for recovery; codecs preserve the supplied
        # value and the original evaluator remains responsible for that decision.
        recovery_fixtures.evaluate(scenario["recovery_case"], evidence=changed_evidence)
        decoded = check_request(changed, schema_bytes)
        assert dict(decoded.payload)["recovery_evidence"] == changed_evidence
    else:
        with pytest.raises(ValueError):
            recovery_fixtures.evaluate(scenario["recovery_case"], evidence=changed_evidence)
        refuse_request(changed, schema_bytes, code)


def refuse_record(value, schema, code):
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        encode(value, schema)
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        decode(type(value).__name__, canonical_json(projection(value)), schema)


def refuse_request(value, schema, code):
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        records._encode_resource_control_request(value, schema_bytes=schema, cancel_event=Event())
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        records._decode_resource_control_request(
            value.canonical_bytes, schema_bytes=schema, cancel_event=Event()
        )


@pytest.mark.parametrize("kind", RECORD_NAMES)
def test_records_frozen_and_required_false_flags(kind, scenario, schema_bytes):
    original = scenario["records"][kind]
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(original, dataclasses.fields(original)[0].name, None)
    for member in dataclasses.fields(original):
        if member.init:
            continue
        assert getattr(original, member.name) is False
        changed = dataclasses.replace(original)
        object.__setattr__(changed, member.name, True)
        refuse_record(changed, schema_bytes, "candidate")


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
def test_complete_envelope_nested_closed_shapes(operation, scenario, schema_bytes):
    raw = scenario["requests"][operation].canonical_bytes
    body = json.loads(raw)
    nodes = []

    def visit(value, path=()):
        if type(value) is dict:
            nodes.append(path)
            for key, item in value.items():
                visit(item, (*path, key))
        elif type(value) is list:
            for index, item in enumerate(value):
                visit(item, (*path, index))

    visit(body)
    for path in nodes:
        for extra in (False, True):
            changed = json.loads(raw)
            nested = changed
            for step in path:
                nested = nested[step]
            if extra:
                nested["private-unexpected"] = "do-not-echo"
            else:
                del nested[next(iter(nested))]
            with pytest.raises(ValueError, match="^resource_control_shape$") as failure:
                records._decode_resource_control_request(
                    canonical_json(changed), schema_bytes=schema_bytes, cancel_event=Event()
                )
            assert failure.value.__cause__ is None


@pytest.mark.parametrize(
    "value,code", [(True, "shape"), (1.0, "shape"), (-1, "bounds"), (2**53, "bounds")]
)
def test_exact_counter_types_and_bounds(value, code, scenario, schema_bytes):
    original = scenario["records"]["SourceHeadRevision"]
    changed = dataclasses.replace(original, last_sequence=value)
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        encode(changed, schema_bytes)
    raw = json.dumps(projection(changed), separators=(",", ":"), sort_keys=True).encode()
    with pytest.raises(ValueError, match=f"^resource_control_{code}$"):
        decode("SourceHeadRevision", raw, schema_bytes)


@pytest.mark.parametrize("length", (1, 128, 129))
def test_id_limits_count_unicode_characters(length, scenario, schema_bytes):
    value = dataclasses.replace(scenario["records"]["SourceHeadRevision"], source_id="😀" * length)
    if length <= 128:
        assert decode("SourceHeadRevision", encode(value, schema_bytes), schema_bytes) == value
    else:
        refuse_record(value, schema_bytes, "bounds")


@pytest.mark.parametrize("text", ("", "bad\0id", "\ud800"))
def test_invalid_unicode_or_empty_identity(text, scenario, schema_bytes):
    value = dataclasses.replace(scenario["records"]["SourceHeadRevision"], source_id=text)
    with pytest.raises(ValueError, match="^resource_control_(shape|bounds)$"):
        encode(value, schema_bytes)


@pytest.mark.parametrize(
    "stamp", ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00.123456+00:00", "2026-01-01T00:00:00.1Z")
)
def test_exact_utc_spellings_preserved(stamp, scenario, schema_bytes):
    value = dataclasses.replace(scenario["records"]["OwnerClockPin"], observed_at=stamp)
    assert decode("OwnerClockPin", encode(value, schema_bytes), schema_bytes).observed_at == stamp


@pytest.mark.parametrize(
    "stamp",
    (
        "2026-01-01",
        "2026-01-01T00:00:00+01:00",
        "2026-01-01T00:00:00.1234567Z",
        "2026-02-30T00:00:00Z",
    ),
)
def test_strict_utc_rejects_bad_precision_and_calendar(stamp, scenario, schema_bytes):
    refuse_record(
        dataclasses.replace(scenario["records"]["OwnerClockPin"], observed_at=stamp),
        schema_bytes,
        "clock",
    )


@pytest.mark.parametrize("mutation", ("negative", "reverse", "zero-window", "bool", "overflow"))
def test_signed_clock_correlation_original_boundary(mutation, scenario, schema_bytes):
    value = scenario["requests"]["registration"]
    correlation = dict(value.payload)["correlations"][0]
    changes = {
        "negative": {"offset_lower_ms": -10, "offset_upper_ms": -1},
        "reverse": {"offset_lower_ms": 1, "offset_upper_ms": 0},
        "zero-window": {"valid_until_ms": correlation.valid_from_ms},
        "bool": {"offset_lower_ms": True},
        "overflow": {"offset_lower_ms": -(2**53)},
    }[mutation]
    if mutation == "overflow":
        body = json.loads(value.canonical_bytes)
        body["payload"]["correlations"][0].update(changes)
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        changed = dataclasses.replace(
            value,
            payload=tuple(
                sorted(
                    (
                        dict(value.payload)
                        | {"correlations": (dataclasses.replace(correlation, **changes),)}
                    ).items()
                )
            ),
            canonical_bytes=raw,
        )
        refuse_request(changed, schema_bytes, "bounds")
        return
    changed = replace_payload(value, correlations=(dataclasses.replace(correlation, **changes),))
    if mutation == "negative":
        assert (
            dict(check_request(changed, schema_bytes).payload)["correlations"][0].offset_lower_ms
            == -10
        )
    else:
        refuse_request(
            changed,
            schema_bytes,
            "shape" if mutation == "bool" else "bounds" if mutation == "overflow" else "clock",
        )


@pytest.mark.parametrize(
    "mutation", ("extra", "missing", "encoding", "hash", "padding", "alphabet", "whitespace")
)
def test_strict_byte_records(mutation, scenario, schema_bytes):
    body = projection(scenario["records"]["StoreScope"])
    byte = body["binding_json"]
    if mutation == "extra":
        byte["other"] = 1
    elif mutation == "missing":
        del byte["sha256"]
    elif mutation == "encoding":
        byte["encoding"] = "base64url"
    elif mutation == "hash":
        byte["sha256"] = "0" * 64
    elif mutation == "padding":
        byte["data"] += "="
    elif mutation == "alphabet":
        byte["data"] = "____"
    else:
        byte["data"] += "\n"
    with pytest.raises(
        ValueError,
        match="^resource_control_"
        + ("shape" if mutation in ("extra", "missing") else "custody")
        + "$",
    ):
        decode("StoreScope", canonical_json(body), schema_bytes)


@pytest.mark.parametrize("mutation", ("duplicate", "noncanonical", "badutf8", "float", "nonfinite"))
def test_parser_errors_are_value_free(mutation, schema_bytes):
    raw = {
        "duplicate": b'{"SECRET":1,"SECRET":2}',
        "noncanonical": b'{ "SECRET":1}',
        "badutf8": b'"\xffSECRET"',
        "float": b'{"SECRET":1.5}',
        "nonfinite": b'{"SECRET":NaN}',
    }[mutation]
    with pytest.raises(ValueError, match="^resource_control_(shape|custody)$") as failure:
        decode("StoreScope", raw, schema_bytes)
    assert "SECRET" not in str(failure.value) and failure.value.__cause__ is None


@pytest.mark.parametrize("kind", RECORD_NAMES)
def test_missing_native_slots_are_value_free(kind, scenario, schema_bytes):
    changed = dataclasses.replace(scenario["records"][kind])
    object.__delattr__(changed, dataclasses.fields(changed)[0].name)
    with pytest.raises(ValueError, match="^resource_control_shape$"):
        encode(changed, schema_bytes)


def test_foreign_metaclass_and_scalar_container_subclasses_never_called(scenario, schema_bytes):
    calls = []

    class HostileMeta(type):
        def __eq__(self, other):
            calls.append("metaclass")
            raise AssertionError("callback")

    class Foreign(metaclass=HostileMeta):
        def __getattribute__(self, name):
            calls.append("attribute")
            raise AssertionError("callback")

    class BadStr(str):
        def __len__(self):
            calls.append("length")
            raise AssertionError("callback")

    class BadTuple(tuple):
        def __iter__(self):
            calls.append("iterator")
            raise AssertionError("callback")

    class BadInt(int):
        def __le__(self, other):
            calls.append("comparison")
            raise AssertionError("callback")

    head = scenario["records"]["SourceHeadRevision"]
    for value in (
        Foreign(),
        dataclasses.replace(head, source_id=BadStr("source")),
        dataclasses.replace(head, revision=BadInt(1)),
        dataclasses.replace(
            scenario["records"]["ExpectedRecoveryHead"], source_head_revisions=BadTuple()
        ),
    ):
        with pytest.raises(ValueError, match="^resource_control_shape$"):
            encode(value, schema_bytes)
    assert calls == []


@pytest.mark.parametrize(
    "api", ("record-encode", "record-decode", "request-encode", "request-decode")
)
@pytest.mark.parametrize("event_kind", ("set", "extra", "sparse", "hostile-key"))
def test_cancel_event_closed_native_shape(api, event_kind, scenario, schema_bytes):
    event = Event()
    calls = []

    class Key:
        def __hash__(self):
            return hash("_flag")

        def __eq__(self, other):
            calls.append("equality")
            return False

    if event_kind == "set":
        event.set()
    elif event_kind == "extra":
        event.extra = True
    elif event_kind == "sparse":
        for index in range(2000):
            event.__dict__[str(index)] = None
        for index in range(2000):
            del event.__dict__[str(index)]
        assert len(event.__dict__) == 2 and dict.__sizeof__(event.__dict__) > 1024
    else:
        del event.__dict__["_flag"]
        event.__dict__[Key()] = False
    scope = scenario["records"]["StoreScope"]
    value = scenario["requests"]["fence"]
    kwargs = {"schema_bytes": schema_bytes, "cancel_event": event}
    with pytest.raises(
        RuntimeError if event_kind == "set" else ValueError,
        match="^resource_control_" + ("cancelled" if event_kind == "set" else "shape") + "$",
    ):
        if api == "record-encode":
            records._encode_resource_control_record(scope, **kwargs)
        elif api == "record-decode":
            records._decode_resource_control_record(
                "StoreScope", canonical_json(projection(scope)), **kwargs
            )
        elif api == "request-encode":
            records._encode_resource_control_request(value, **kwargs)
        else:
            records._decode_resource_control_request(value.canonical_bytes, **kwargs)
    assert calls == []


@pytest.mark.parametrize("mutation", ("duplicate", "reversed", "changed-duplicate"))
def test_source_head_pair_identity_not_revision(mutation, scenario, schema_bytes):
    head = scenario["records"]["SourceHeadRevision"]
    other = dataclasses.replace(head, source_id=head.source_id + "z")
    rows = {
        "duplicate": (head, head),
        "reversed": (other, head),
        "changed-duplicate": (head, dataclasses.replace(head, revision=2, last_sequence=2)),
    }[mutation]
    refuse_record(
        dataclasses.replace(
            scenario["records"]["ExpectedRecoveryHead"], source_head_revisions=rows
        ),
        schema_bytes,
        "identity",
    )


@pytest.mark.parametrize("mutation", ("bad-time", "duplicate-ids", "empty-ids", "wrong-type"))
def test_original_public_receipt_validation(mutation, scenario, schema_bytes):
    receipt = scenario["records"]["DurableIngestionReceipt"]
    body = json.loads(receipt.observation_receipt)
    if mutation == "bad-time":
        body["accepted_at"] = "2026-01-01T00:00:00Z"
    elif mutation == "duplicate-ids":
        body["observation_ids"] *= 2
    elif mutation == "empty-ids":
        body["observation_ids"] = []
    else:
        refuse_record(dataclasses.replace(receipt, observation_receipt=body), schema_bytes, "shape")
        return
    refuse_record(
        dataclasses.replace(receipt, observation_receipt=canonical_json(body)),
        schema_bytes,
        "clock" if mutation == "bad-time" else "shape",
    )


def test_public_receipt_keeps_original_observation_order(scenario, schema_bytes):
    receipt = scenario["records"]["DurableIngestionReceipt"]
    body = json.loads(receipt.observation_receipt) | {"observation_ids": ["z-last", "a-first"]}
    value = dataclasses.replace(receipt, observation_receipt=canonical_json(body))
    assert (
        decode(
            "DurableIngestionReceipt", encode(value, schema_bytes), schema_bytes
        ).observation_receipt
        == value.observation_receipt
    )


@pytest.mark.parametrize("case", (False, True))
def test_binding_keeps_twelve_fields_and_512_character_ids(case, scenario, schema_bytes):
    scope = scenario["records"]["StoreScope"]
    binding = json.loads(scope.binding_json)
    assert len(binding) == 12
    binding.update(
        tenant_id="😀" * 512, case_id="case" if case else None, generation=1 if case else None
    )
    raw = canonical_json(binding)
    changed = dataclasses.replace(scope, binding_json=raw, binding_sha256=sha(raw))
    assert decode("StoreScope", encode(changed, schema_bytes), schema_bytes) == changed
    binding["generation"] = None if case else 1
    raw = canonical_json(binding)
    refuse_record(
        dataclasses.replace(scope, binding_json=raw, binding_sha256=sha(raw)), schema_bytes, "shape"
    )


def test_opaque_empty_evidence_and_json_evidence(scenario, schema_bytes):
    value = scenario["requests"]["fence"]
    for media, content in (("application/octet-stream", b""), ("application/json", b"{}")):
        changed = dataclasses.replace(
            value,
            evidence=(dataclasses.replace(value.evidence[0], media_type=media, content=content),),
        )
        changed = dataclasses.replace(changed, canonical_bytes=request_wire(changed))
        assert check_request(changed, schema_bytes).evidence[0].content == content


@pytest.mark.parametrize(
    "mutation", ("missing-evidence", "duplicate-evidence", "extra-payload", "wrong-original")
)
def test_request_custody_and_closed_payload(mutation, scenario, schema_bytes):
    value = scenario["requests"]["fence"]
    if mutation == "wrong-original":
        changed = dataclasses.replace(value, canonical_bytes=value.canonical_bytes + b" ")
        with pytest.raises(ValueError, match="^resource_control_custody$"):
            records._encode_resource_control_request(
                changed, schema_bytes=schema_bytes, cancel_event=Event()
            )
        return
    changed = (
        dataclasses.replace(
            value, evidence=() if mutation == "missing-evidence" else value.evidence * 2
        )
        if mutation != "extra-payload"
        else dataclasses.replace(value, payload=(*value.payload, ("x", None)))
    )
    changed = dataclasses.replace(changed, canonical_bytes=request_wire(changed))
    refuse_request(
        changed,
        schema_bytes,
        {"missing-evidence": "custody", "duplicate-evidence": "identity", "extra-payload": "shape"}[
            mutation
        ],
    )


def expanded_registration(scenario, schema, scopes=("ancestor", "ancestor"), count=2):
    original = scenario["requests"]["registration"]
    payload = dict(original.payload)
    declaration = coverage_fixtures.declaration()
    declaration["metric_slots"] = [
        dict(
            declaration["metric_slots"][0],
            slot_id=scope,
            scope=scope,
            coverage_role={
                "ancestor": "all_effective_ancestors",
                "container": "bound_container",
                "node": "bound_node",
            }[scope],
        )
        for scope in sorted(set(scopes))
    ]
    keys = tuple(
        coverage_fixtures.metric_key(
            rule_id=scopes[index % len(scopes)] + "-rule",
            source_kind="trusted_node_adapter",
            scope=scopes[index % len(scopes)],
            scope_uid=f"uid-{index:03}",
            signal_slot=scopes[index % len(scopes)],
        )
        for index in range(count)
    )
    reg = coverage_fixtures.registration(declaration, keys=keys)
    reg = dataclasses.replace(
        reg,
        recovery=recovery_fixtures.seal(reg.recovery, qualification_receipt_sha256=sha(EVIDENCE)),
    )
    qualification = dataclasses.replace(
        payload["qualification"], declaration_json=canonical_json(declaration)
    )
    assignments = tuple(
        sorted(
            (
                dataclasses.replace(
                    payload["source_assignments"][0],
                    source_kind=row.source_kind,
                    scope=row.scope,
                    scope_uid=row.scope_uid,
                    allowed_metric_keys=tuple(
                        key
                        for key in reg.recovery.metric_keys
                        if (key.scope, key.scope_uid) == (row.scope, row.scope_uid)
                    ),
                )
                for row in reg.observation.registered_sources
            ),
            key=lambda row: (row.source_id, row.source_incarnation, row.scope, row.scope_uid),
        )
    )
    return replace_payload(
        original,
        coverage_registration=reg,
        qualification=qualification,
        source_assignments=assignments,
    ), reg


@pytest.mark.parametrize(
    "scopes", (("ancestor", "ancestor"), ("container", "ancestor"), ("node", "ancestor"))
)
def test_same_source_multiple_uids_and_scopes_preserve_pair_head(scopes, scenario, schema_bytes):
    value, reg = expanded_registration(scenario, schema_bytes, scopes)
    first = reg.recovery.metric_keys[0]
    body = coverage_fixtures.batch(
        coverage_fixtures.observation(
            source_kind=first.source_kind, scope=first.scope, scope_uid=first.scope_uid
        ),
        metric_proofs=[],
    )
    args = coverage_fixtures.arguments(schema_bytes, value=body, reg=reg)
    args.update(qualification=dict(value.payload)["qualification"], correlations=())
    assert coverage_fixtures.classify(args).intervals == ()
    decoded = check_request(value, schema_bytes)
    rows = dict(decoded.payload)["source_assignments"]
    assert len(rows) == 2 and rows[0].source_id == rows[1].source_id
    receipt = dataclasses.replace(
        scenario["records"]["RegistrationReceipt"],
        source_assignments=rows,
        platform_profile_digest=reg.recovery.platform_profile_digest,
        registration_sha256=reg.recovery.registration_sha256,
    )
    assert decode("RegistrationReceipt", encode(receipt, schema_bytes), schema_bytes) == receipt
    head = scenario["records"]["SourceHeadRevision"]
    assert (
        len(
            dataclasses.replace(
                scenario["records"]["ExpectedRecoveryHead"], source_head_revisions=(head,)
            ).source_head_revisions
        )
        == 1
    )


@pytest.mark.parametrize(
    "mutation", ("duplicate", "different-payload", "reversed", "runtime-guard")
)
def test_complete_assignment_key_controls(mutation, scenario, schema_bytes):
    value, _ = expanded_registration(scenario, schema_bytes)
    rows = dict(value.payload)["source_assignments"]
    if mutation == "duplicate":
        changed = (rows[0], rows[0])
    elif mutation == "different-payload":
        changed = (rows[0], dataclasses.replace(rows[0], authenticated_subject_sha256=HASH))
    elif mutation == "reversed":
        changed = tuple(reversed(rows))
    else:
        changed = tuple(
            dataclasses.replace(row, source_kind="trusted_runtime_guard") for row in rows
        )
    refuse_request(replace_payload(value, source_assignments=changed), schema_bytes, "identity")
    receipt = dataclasses.replace(
        scenario["records"]["RegistrationReceipt"], source_assignments=changed
    )
    refuse_record(receipt, schema_bytes, "identity")


@pytest.mark.parametrize("count", (64, 65))
def test_assignment_boundary_in_complete_envelope(count, scenario, schema_bytes):
    value, _ = expanded_registration(scenario, schema_bytes, count=count)
    if count == 64:
        assert len(dict(check_request(value, schema_bytes).payload)["source_assignments"]) == count
    else:
        refuse_request(value, schema_bytes, "bounds")


@pytest.mark.parametrize("count", (256, 257))
def test_original_clock_collection_not_invented_64_cap(count, scenario, schema_bytes):
    value = scenario["requests"]["registration"]
    base = dict(value.payload)["correlations"][0]
    correlations = (base,) + tuple(
        dataclasses.replace(base, correlation_id=f"correlation-{index:03}")
        for index in range(1, count)
    )
    identifiers = tuple(sorted(row.correlation_id for row in correlations))
    payload = dict(value.payload) | {
        "correlations": correlations,
        "clock_evidence_ids": identifiers,
    }
    changed = request(
        "registration",
        value.scope,
        value.original_controller_fence,
        payload,
        (*identifiers, *(row.evidence_id for row in value.evidence)),
    )
    if count == 256:
        assert (
            len(dict(check_request(changed, schema_bytes).payload)["clock_evidence_ids"]) == count
        )
    else:
        refuse_request(changed, schema_bytes, "bounds")


@pytest.mark.parametrize(
    "mutation",
    (
        "bad-observation-time",
        "bad-delta",
        "bad-replay-hash",
        "bad-reason",
        "bad-action",
        "bad-rule",
        "bad-window-limit",
    ),
)
def test_original_intrinsic_matrices(mutation, scenario, schema_bytes):
    if mutation.startswith("bad-observation") or mutation == "bad-delta":
        value = scenario["records"]["StoreSnapshot"]
        entry = value.receive_custody.current
        candidate = entry.first_ingestion_candidate
        if mutation == "bad-delta":
            delta = candidate.proposed_sequence_deltas[0]
            candidate = dataclasses.replace(
                candidate,
                proposed_sequence_deltas=(dataclasses.replace(delta, proposed_last_sequence=20),),
            )
            entry = dataclasses.replace(entry, first_ingestion_candidate=candidate)
        else:
            body = json.loads(entry.original_batch_json)
            body["observations"][0]["observed_at"] = "not-a-time"
            raw = canonical_json(body)
            candidate = dataclasses.replace(
                candidate,
                batch_sha256=sha(raw),
                validated_observation_bytes=tuple(
                    canonical_json(row) for row in body["observations"]
                ),
            )
            entry = dataclasses.replace(
                entry, original_batch_json=raw, first_ingestion_candidate=candidate
            )
        changed = dataclasses.replace(
            value, receive_custody=dataclasses.replace(value.receive_custody, current=entry)
        )
        refuse_record(
            changed, schema_bytes, "clock" if mutation == "bad-observation-time" else "identity"
        )
        return
    if mutation == "bad-replay-hash":
        _, mixed, _, _ = coverage_fixtures.mixed_history(schema_bytes)
        value = scenario["records"]["StoreSnapshot"]
        entry = mixed["received_pins"].current
        candidate = entry.first_ingestion_candidate
        replay = candidate.replay_receipts[0]
        sequence = dataclasses.replace(replay.observations[0], canonical_sha256="0" * 64)
        candidate = dataclasses.replace(
            candidate, replay_receipts=(dataclasses.replace(replay, observations=(sequence,)),)
        )
        entry = dataclasses.replace(entry, first_ingestion_candidate=candidate)
        changed = dataclasses.replace(
            value, receive_custody=dataclasses.replace(mixed["received_pins"], current=entry)
        )
        refuse_record(changed, schema_bytes, "custody")
        return
    value = scenario["requests"]["recovery"]
    payload = dict(value.payload)
    candidate = payload["candidate"]
    if mutation in ("bad-reason", "bad-action"):
        changed = replace_payload(
            value,
            candidate=dataclasses.replace(
                candidate,
                **{
                    ("reason_codes" if mutation == "bad-reason" else "required_owner_actions"): (
                        "invented",
                    )
                },
            ),
        )
    elif mutation == "bad-rule":
        policy = payload["compiler_policy"]
        profile = policy.profiles[0]
        rules = profile.recovery.metric_rules
        profile = dataclasses.replace(
            profile,
            recovery=dataclasses.replace(
                profile.recovery,
                metric_rules=(
                    dataclasses.replace(rules[0], predicate="usage_below", threshold=None),
                    *rules[1:],
                ),
            ),
        )
        changed = replace_payload(
            value,
            compiler_policy=dataclasses.replace(policy, profiles=(profile, *policy.profiles[1:])),
        )
    else:
        state = candidate.next_state
        windows = state.metric_windows
        finite_index = next(
            index for index, window in enumerate(windows) if window.effective_limit is not None
        )
        windows = tuple(
            dataclasses.replace(window, effective_limit=None) if index == finite_index else window
            for index, window in enumerate(windows)
        )
        changed = replace_payload(
            value,
            candidate=dataclasses.replace(
                candidate, next_state=dataclasses.replace(state, metric_windows=windows)
            ),
        )
    refuse_request(changed, schema_bytes, "shape")


@pytest.mark.parametrize(
    "current_present,first_present", ((False, False), (True, False), (True, True))
)
def test_original_mixed_and_retained_custody_survives_full_snapshot(
    current_present, first_present, scenario, schema_bytes
):
    _, mixed, replay, prior = coverage_fixtures.mixed_history(schema_bytes)
    custody = mixed["received_pins"]
    if not current_present:
        custody = dataclasses.replace(custody, current=None)
    elif not first_present:
        custody = dataclasses.replace(
            custody, current=dataclasses.replace(custody.current, first_ingestion_candidate=None)
        )
    value = dataclasses.replace(
        scenario["records"]["StoreSnapshot"], receive_custody=custody, replay_snapshot=prior
    )
    decoded = decode("StoreSnapshot", encode(value, schema_bytes), schema_bytes)
    assert decoded == value
    args = mixed | {"received_pins": decoded.receive_custody}
    result = coverage_fixtures.classify(args)
    assert bool(result.intervals) == (current_present and first_present)
    again = coverage_fixtures.candidate(
        json.loads(replay["batch_json"]),
        replay["registration"],
        schema_bytes,
        decoded.replay_snapshot,
        500,
    )
    assert again == replay["observation_candidate"]


def test_original_stop_and_persisted_state_nullable_branches(scenario, schema_bytes):
    case = scenario["recovery_case"]
    state = scenario["recovery_candidate"].next_state
    value = dataclasses.replace(
        scenario["records"]["StoreSnapshot"], recovery_state=state, recovery_revision=state.revision
    )
    decoded = decode("StoreSnapshot", encode(value, schema_bytes), schema_bytes)
    resumed = recovery_fixtures.next_case(case, decoded.recovery_state)
    assert recovery_fixtures.evaluate(resumed) == recovery_fixtures.evaluate(
        recovery_fixtures.next_case(case, state)
    )
    stop = recovery_fixtures.stop()
    for translated in (False, True):
        changed_stop = dataclasses.replace(
            stop,
            translation_receipt_id="translation" if translated else None,
            translation_receipt_sha256=HASH if translated else None,
        )
        state_with_stop = dataclasses.replace(state, stop=changed_stop)
        changed = dataclasses.replace(value, recovery_state=state_with_stop)
        assert (
            decode("StoreSnapshot", encode(changed, schema_bytes), schema_bytes).recovery_state.stop
            == changed_stop
        )


@pytest.mark.parametrize(
    "limit,field",
    (
        (64, "source_heads"),
        (64, "retained_request_ids"),
        (64, "batches"),
        (256, "retained_sequences"),
    ),
)
def test_selected_snapshot_collection_boundaries(limit, field, scenario, schema_bytes):
    value = scenario["records"]["StoreSnapshot"]
    first, _, _, prior = coverage_fixtures.mixed_history(schema_bytes)
    for count in (limit, limit + 1):
        if field == "source_heads":
            changed = dataclasses.replace(
                value,
                source_heads=tuple(
                    dataclasses.replace(value.source_heads[0], source_id=f"source-{index:03}")
                    for index in range(count)
                ),
            )
        elif field == "retained_request_ids":
            changed = dataclasses.replace(
                value, retained_request_ids=tuple(f"request-{index:03}" for index in range(count))
            )
        elif field == "batches":
            rows = tuple(
                dataclasses.replace(
                    prior.batches[0], batch_id=f"batch-{index:03}", receipt_id=f"receipt-{index:03}"
                )
                for index in range(count)
            )
            changed = dataclasses.replace(
                value, replay_snapshot=dataclasses.replace(value.replay_snapshot, batches=rows)
            )
        else:
            rows = tuple(
                dataclasses.replace(
                    prior.retained_sequences[0],
                    sequence=index + 1,
                    observation_id=f"observation-{index:03}",
                )
                for index in range(count)
            )
            changed = dataclasses.replace(
                value,
                replay_snapshot=dataclasses.replace(value.replay_snapshot, retained_sequences=rows),
            )
        if count == limit:
            assert decode("StoreSnapshot", encode(changed, schema_bytes), schema_bytes) == changed
        else:
            refuse_record(changed, schema_bytes, "bounds")


@pytest.mark.parametrize("size", (1048576, 1048577))
def test_component_exact_byte_limit(size, scenario, schema_bytes):
    value = scenario["requests"]["registration"]
    raw = b'{"x":"' + b"x" * (size - 8) + b'"}'
    assert len(raw) == size
    changed = replace_payload(value, topology_json=raw)
    if size == 1048576:
        assert dict(check_request(changed, schema_bytes).payload)["topology_json"] == raw
    else:
        refuse_request(changed, schema_bytes, "bounds")


@pytest.mark.parametrize(
    "field,limit",
    (
        ("raw", 134217728),
        ("encoded", 268435456),
        ("request", 16777216),
        ("nodes", 100000),
        ("depth", 32),
    ),
)
def test_no_allocation_preflight_boundary_arithmetic(field, limit):
    """Inspect the exact charging seam; this does not allocate a 256 MiB graph."""
    budget = records._Budget(16777216 if field == "request" else 268435456, Event())
    if field == "raw":
        budget.blob(limit, 0)
        assert budget.raw == limit
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            budget.blob(1, 0)
    elif field in ("encoded", "request"):
        budget.charge(0, limit)
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            budget.charge(0, 1)
    elif field == "nodes":
        budget.charge(0, 0, limit - 4)
        budget.blob(0, 0)
        assert budget.nodes == limit
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            budget.charge(0, 0)
    else:
        budget.blob(0, limit - 1)
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            budget.blob(0, limit)


def test_each_repeated_raw_occurrence_is_charged(schema_bytes):
    raw = b'{"x":1}'
    ctx = records._Context(schema_bytes, Event(), 268435456)
    captured = records._capture(ctx, (raw, raw), ("many", ("bytes", "json"), 2))
    assert captured == (raw, raw) and ctx.budget.raw == 2 * len(raw)
    expected = canonical_json(projection(captured))
    assert ctx.budget.encoded == len(expected)
    assert ctx.budget.nodes == 9  # array plus both complete four-node ByteRecords


@pytest.mark.parametrize("depth", (32, 33))
def test_actual_parser_depth_limit(depth):
    raw = b"[" * depth + b"0" + b"]" * depth
    if depth == 32:
        assert records._parse(raw, 1048576) is not None
    else:
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            records._parse(raw, 1048576)


@pytest.mark.parametrize("nodes", (100000, 100001))
def test_actual_parser_node_limit(nodes):
    raw = b"[" + b",".join([b"0"] * (nodes - 1)) + b"]"
    if nodes == 100000:
        assert len(records._parse(raw, 1048576)) == nodes - 1
    else:
        with pytest.raises(ValueError, match="^resource_control_bounds$"):
            records._parse(raw, 1048576)


@pytest.mark.parametrize(
    "api", ("record-encode", "record-decode", "request-encode", "request-decode")
)
@pytest.mark.parametrize("checkpoint", ("middle", "final"))
def test_cancellation_during_traversal_and_final_checkpoint(
    api, checkpoint, monkeypatch, scenario, schema_bytes
):
    value = scenario["records"]["StoreSnapshot"]
    envelope = scenario["requests"]["recovery"]
    raw = canonical_json(projection(value))
    event = Event()
    original = records._cancel
    count = 0
    target = None

    def observe(supplied):
        nonlocal count
        assert supplied is event
        count += 1
        if count == target:
            event.set()
        return original(supplied)

    def invoke():
        kwargs = {"schema_bytes": schema_bytes, "cancel_event": event}
        if api == "record-encode":
            return records._encode_resource_control_record(value, **kwargs)
        if api == "record-decode":
            return records._decode_resource_control_record("StoreSnapshot", raw, **kwargs)
        if api == "request-encode":
            return records._encode_resource_control_request(envelope, **kwargs)
        return records._decode_resource_control_request(envelope.canonical_bytes, **kwargs)

    monkeypatch.setattr(records, "_cancel", observe)
    invoke()
    target, count = (count if checkpoint == "final" else count // 2), 0
    with pytest.raises(RuntimeError, match="^resource_control_cancelled$"):
        invoke()
    assert count == target and event.is_set()
    event.clear()
    target = None
    assert invoke() is not None


def test_every_original_dataclass_identity_is_reconstructed(scenario, schema_bytes):
    first, mixed, _, prior = coverage_fixtures.mixed_history(schema_bytes)
    state = scenario["recovery_candidate"].next_state
    state = dataclasses.replace(state, stop=recovery_fixtures.stop())
    snapshot = dataclasses.replace(
        scenario["records"]["StoreSnapshot"],
        receive_custody=mixed["received_pins"],
        replay_snapshot=prior,
        recovery_state=state,
        recovery_revision=state.revision,
    )
    pairs = [(snapshot, decode("StoreSnapshot", encode(snapshot, schema_bytes), schema_bytes))]
    pairs.extend(
        (value, check_request(value, schema_bytes)) for value in scenario["requests"].values()
    )
    seen = set()

    def compare(original, decoded):
        assert type(original) is type(decoded)
        if dataclasses.is_dataclass(original):
            assert original is not decoded
            seen.add(type(original).__name__)
            for member in dataclasses.fields(original):
                compare(getattr(original, member.name), getattr(decoded, member.name))
        elif type(original) is tuple:
            for left, right in zip(original, decoded, strict=True):
                compare(left, right)
        else:
            assert original == decoded

    for pair in pairs:
        compare(*pair)
    expected = {
        "ClockCorrelation",
        "CoverageIngestionInput",
        "CoverageMethodReceipt",
        "CoverageQualification",
        "CoverageReceiveCustody",
        "CoverageRegistration",
        "RecoveryConditionInterval",
        "RecoveryConditionKey",
        "RecoveryCoverageCandidate",
        "RecoveryInterval",
        "RecoveryMetricKey",
        "RecoveryRegistration",
        "ObservationBatchCandidate",
        "ObservationReceivePins",
        "ObservationRegistration",
        "ObservationReplayReceipt",
        "ObservationReplaySnapshot",
        "ObservationSequenceDelta",
        "ObservationSequenceHead",
        "ObservationSource",
        "PriorObservationBatch",
        "RetainedObservationSequence",
        "CompiledRecovery",
        "CompiledRecoveryRule",
        "CompiledResourcePolicy",
        "CompiledResourceProfile",
        "RecoveryAuthority",
        "RecoveryCandidate",
        "RecoveryContainment",
        "RecoveryEvidence",
        "RecoveryNow",
        "RecoveryState",
        "RecoveryStop",
        "RecoveryWindow",
    }
    assert len(expected) == 34 and expected <= seen


def method_registration(scenario, count, shared=False):
    original = scenario["requests"]["registration"]
    payload = dict(original.payload)
    declaration = coverage_fixtures.declaration()
    slot = declaration["metric_slots"][0]
    declaration["metric_slots"] = [
        dict(slot, slot_id=f"slot-{index:02}", bound_method_id=f"method-{index:02}")
        for index in range(count)
    ]
    declaration["bound_methods"] = [
        coverage_fixtures.method(f"method-{index:02}") for index in range(count)
    ]
    keys = tuple(
        coverage_fixtures.metric_key(
            source_id=f"source-{index:02}",
            source_kind="trusted_node_adapter",
            rule_id=f"rule-{index:02}",
            signal_slot=f"slot-{index:02}",
        )
        for index in range(count)
    )
    reg = coverage_fixtures.registration(declaration, keys=keys)
    reg = dataclasses.replace(
        reg,
        recovery=recovery_fixtures.seal(reg.recovery, qualification_receipt_sha256=sha(EVIDENCE)),
    )
    qualification = dataclasses.replace(
        payload["qualification"],
        declaration_json=canonical_json(declaration),
        method_receipts=tuple(
            c3.CoverageMethodReceipt(
                method_id=f"method-{index:02}",
                receipt_id="qualified" if shared else f"method-receipt-{index:02}",
                receipt_sha256=sha(EVIDENCE),
            )
            for index in range(count)
        ),
    )
    correlations = tuple(
        dataclasses.replace(
            payload["correlations"][0],
            correlation_id=f"correlation-{index:02}",
            source_id=f"source-{index:02}",
            method_id=f"method-{index:02}",
        )
        for index in range(count)
    )
    assignments = tuple(
        dataclasses.replace(
            payload["source_assignments"][0],
            source_id=key.source_id,
            source_kind=key.source_kind,
            allowed_metric_keys=(key,),
            clock_correlation_id=f"correlation-{index:02}",
        )
        for index, key in enumerate(keys)
    )
    qualification_ids = tuple(
        sorted(
            {
                qualification.qualification_receipt_id,
                *(row.receipt_id for row in qualification.method_receipts),
            }
        )
    )
    clock_ids = tuple(row.correlation_id for row in correlations)
    payload.update(
        coverage_registration=reg,
        qualification=qualification,
        source_assignments=assignments,
        correlations=correlations,
        qualification_evidence_ids=qualification_ids,
        clock_evidence_ids=clock_ids,
    )
    return request(
        "registration",
        original.scope,
        original.original_controller_fence,
        payload,
        (*qualification_ids, *clock_ids, "assembly", "peer", "topology"),
    )


@pytest.mark.parametrize("count,shared", ((2, False), (2, True), (64, False)))
def test_method_receipt_projection_shared_ids_and_65_distinct_ids(
    count, shared, scenario, schema_bytes
):
    value = method_registration(scenario, count, shared)
    payload = dict(value.payload)
    reg = payload["coverage_registration"]
    first = reg.recovery.metric_keys[0]
    body = coverage_fixtures.batch(
        coverage_fixtures.observation(source_id=first.source_id, source_kind=first.source_kind),
        metric_proofs=[],
    )
    args = coverage_fixtures.arguments(schema_bytes, value=body, reg=reg)
    args.update(qualification=payload["qualification"], correlations=())
    assert coverage_fixtures.classify(args).intervals == ()
    decoded = check_request(value, schema_bytes)
    assert len(dict(decoded.payload)["qualification_evidence_ids"]) == (1 if shared else count + 1)


def test_conflicting_shared_evidence_id_digests_refuse(scenario, schema_bytes):
    value = method_registration(scenario, 2, True)
    qualification = dict(value.payload)["qualification"]
    receipts = qualification.method_receipts
    changed = replace_payload(
        value,
        qualification=dataclasses.replace(
            qualification,
            method_receipts=(receipts[0], dataclasses.replace(receipts[1], receipt_sha256=HASH)),
        ),
    )
    refuse_request(changed, schema_bytes, "identity")


def test_complete_snapshot_exceeds_request_cap_without_truncating_originals(scenario, schema_bytes):
    """A measured >16 MiB standalone snapshot; not a 256 MiB allocation or store trial."""
    original = scenario["requests"]["ingestion"]
    scope = scenario["records"]["StoreScope"]
    registration = scenario["coverage_args"]["registration"]
    source = "😀" * 128
    incarnation = "🟢" * 128
    uid = "🟦" * 128
    binding_id = "🟣" * 128
    key = dataclasses.replace(
        registration.recovery.metric_keys[0],
        source_id=source,
        source_incarnation=incarnation,
        scope_uid=uid,
    )
    observation_registration = dataclasses.replace(
        registration.observation,
        resource_binding_id=binding_id,
        registered_sources=(
            dataclasses.replace(
                registration.observation.registered_sources[0],
                source_id=source,
                source_incarnation=incarnation,
                scope_uid=uid,
            ),
        ),
        required_keys=(("container", uid, "memory_bytes"),),
    )
    recovery_registration = recovery_fixtures.seal(
        registration.recovery, resource_binding_id=binding_id, metric_keys=(key,)
    )
    registration = dataclasses.replace(
        registration, observation=observation_registration, recovery=recovery_registration
    )
    receipt = dict(original.payload)["registration_receipt"]
    assignment = dataclasses.replace(
        receipt.source_assignments[0],
        source_id=source,
        source_incarnation=incarnation,
        scope_uid=uid,
        allowed_metric_keys=(key,),
    )
    receipt = dataclasses.replace(
        receipt,
        registration_sha256=recovery_registration.registration_sha256,
        source_assignments=(assignment,),
    )
    prior = coverage_fixtures.empty_prior()
    entries, batches, sequences, request_ids = [], [], [], []
    for batch_index in range(40):
        items = tuple(
            coverage_fixtures.observation(
                f"{batch_index:02}-{index:02}-" + "😀" * 122,
                batch_index * 64 + index + 1,
                source_id=source,
                source_incarnation=incarnation,
                scope_uid=uid,
                resource_binding_id=binding_id,
            )
            for index in range(64)
        )
        body = coverage_fixtures.batch(*items, batch_id=f"large-{batch_index:02}", metric_proofs=[])
        args = coverage_fixtures.arguments(schema_bytes, value=body, reg=registration, prior=prior)
        args.update(qualification=scenario["coverage_args"]["qualification"], correlations=())
        coverage = coverage_fixtures.classify(args)
        assert args["observation_candidate"].disposition == "new" and coverage.intervals == ()
        payload = dict(original.payload) | {
            "batch_json": args["batch_json"],
            "batch_candidate": args["observation_candidate"],
            "coverage_candidate": coverage,
            "qualification": args["qualification"],
            "correlations": (),
            "first_received_pins": args["observation_candidate"].received_time_pins,
            "registration_receipt": receipt,
            "receipt_id": f"large-{batch_index:02}-receipt",
        }
        envelope = request(
            "ingestion", scope, original.original_controller_fence, payload, ("clock", "peer")
        )
        envelope = dataclasses.replace(envelope, request_id=f"large-request-{batch_index:02}")
        envelope = dataclasses.replace(envelope, canonical_bytes=request_wire(envelope))
        decoded_payload = dict(check_request(envelope, schema_bytes).payload)
        entry = args["received_pins"].current
        assert decoded_payload["batch_json"] == entry.original_batch_json
        assert decoded_payload["batch_candidate"] == entry.first_ingestion_candidate
        entries.append(entry)
        retained = coverage_fixtures.retained(entry)
        batches.extend(retained.batches)
        sequences.extend(retained.retained_sequences)
        prior = dataclasses.replace(prior, sequence_heads=retained.sequence_heads)
        request_ids.append(envelope.request_id)
    snapshot = dataclasses.replace(
        scenario["records"]["StoreSnapshot"],
        registration_receipt=receipt,
        receive_custody=c3.CoverageReceiveCustody(
            current=entries[-1], retained=tuple(entries[:-1])
        ),
        retained_request_ids=tuple(request_ids),
        source_heads=(
            records.SourceHeadRevision(
                source_id=source, source_incarnation=incarnation, revision=40, last_sequence=2560
            ),
        ),
        replay_snapshot=dataclasses.replace(
            prior, batches=tuple(batches), retained_sequences=tuple(sequences[-256:])
        ),
    )
    raw = encode(snapshot, schema_bytes)
    assert len(raw) > 16777216
    decoded = decode("StoreSnapshot", raw, schema_bytes)
    assert decoded == snapshot and raw == canonical_json(projection(snapshot))
    restored = (*decoded.receive_custody.retained, decoded.receive_custody.current)
    assert (
        len(restored) == 40
        and sum(len(row.first_ingestion_candidate.validated_observation_bytes) for row in restored)
        == 2560
    )
    assert tuple(row.original_batch_json for row in restored) == tuple(
        row.original_batch_json for row in entries
    )


def test_complete_request_exact_16mib_encoded_limit(scenario, schema_bytes):
    value = scenario["requests"]["fence"]
    empty = dataclasses.replace(
        value, evidence=(dataclasses.replace(value.evidence[0], content=b""),)
    )
    overhead = len(request_wire(empty))
    content = b"x" * (3 * ((16777216 - overhead) // 4))
    value = dataclasses.replace(
        empty, evidence=(dataclasses.replace(empty.evidence[0], content=content),)
    )
    remaining = 16777216 - len(request_wire(value))
    value = dataclasses.replace(value, request_id=value.request_id + "x" * remaining)
    value = dataclasses.replace(value, canonical_bytes=request_wire(value))
    assert len(value.canonical_bytes) == 16777216
    assert check_request(value, schema_bytes) == value
    changed = dataclasses.replace(value, request_id=value.request_id + "x")
    changed = dataclasses.replace(changed, canonical_bytes=request_wire(changed))
    assert len(changed.canonical_bytes) == 16777217
    refuse_request(changed, schema_bytes, "bounds")


@pytest.mark.parametrize("mutation", ("receipt", "pins", "proof", "batch-hash", "sequence-hash"))
def test_available_original_custody_joins_cannot_contradict(mutation, scenario, schema_bytes):
    _, mixed, _, prior = coverage_fixtures.mixed_history(schema_bytes)
    custody = mixed["received_pins"]
    original = custody.retained[0]
    code = "custody"
    if mutation == "receipt":
        original = dataclasses.replace(original, receipt_id="changed-receipt")
    elif mutation == "pins":
        code = "clock"
        pins = dataclasses.replace(original.first_receive, received_monotonic_ms=101)
        candidate = dataclasses.replace(original.first_ingestion_candidate, received_time_pins=pins)
        original = dataclasses.replace(
            original, first_receive=pins, first_ingestion_candidate=candidate
        )
    elif mutation == "proof":
        body = json.loads(original.original_batch_json)
        body["metric_coverage"][0]["max_usage"] += 1
        raw = canonical_json(body)
        original = dataclasses.replace(
            original,
            original_batch_json=raw,
            first_ingestion_candidate=dataclasses.replace(
                original.first_ingestion_candidate, batch_sha256=sha(raw)
            ),
        )
    elif mutation == "batch-hash":
        prior = dataclasses.replace(
            prior,
            batches=(
                dataclasses.replace(prior.batches[0], canonical_sha256="0" * 64),
                *prior.batches[1:],
            ),
        )
    else:
        prior = dataclasses.replace(
            prior,
            retained_sequences=(
                dataclasses.replace(prior.retained_sequences[0], canonical_sha256="0" * 64),
                *prior.retained_sequences[1:],
            ),
        )
    value = dataclasses.replace(
        scenario["records"]["StoreSnapshot"],
        receive_custody=dataclasses.replace(custody, retained=(original,)),
        replay_snapshot=prior,
    )
    refuse_record(value, schema_bytes, code)


@pytest.mark.parametrize("level", ("policy", "profile", "recovery"))
def test_compiled_fields_must_match_their_supplied_originals(level, scenario, schema_bytes):
    value = scenario["requests"]["recovery"]
    policy = dict(value.payload)["compiler_policy"]
    if level == "policy":
        policy = dataclasses.replace(policy, recovery_stable_ms=policy.recovery_stable_ms + 1)
    else:
        profile = policy.profiles[0]
        if level == "profile":
            profile = dataclasses.replace(profile, max_queue_items=profile.max_queue_items + 1)
        else:
            recovery = profile.recovery
            rules = recovery.metric_rules
            profile = dataclasses.replace(
                profile,
                recovery=dataclasses.replace(
                    recovery,
                    metric_rules=(
                        dataclasses.replace(rules[0], rule_id="changed-rule"),
                        *rules[1:],
                    ),
                ),
            )
        policy = dataclasses.replace(policy, profiles=(profile, *policy.profiles[1:]))
    refuse_request(replace_payload(value, compiler_policy=policy), schema_bytes, "identity")


@pytest.mark.parametrize(
    "bad_schema",
    (b"", b"{}", None, "valid-json"),
    ids=("empty", "wrong-size", "same-size-wrong-digest", "same-size-valid-json"),
)
@pytest.mark.parametrize(
    "api", ("record-encode", "record-decode", "request-encode", "request-decode")
)
def test_all_entrypoints_require_exact_original_schema(api, bad_schema, scenario, schema_bytes):
    if bad_schema == "valid-json":
        bad_schema = schema_bytes.replace(b"{\n", b"{ ", 1)
        assert len(bad_schema) == len(schema_bytes) and bad_schema != schema_bytes
        assert json.loads(bad_schema) == json.loads(schema_bytes)
    if bad_schema is None:
        bad_schema = b"[" + schema_bytes[1:]
        assert len(bad_schema) == len(schema_bytes) and bad_schema != schema_bytes
    scope = scenario["records"]["StoreScope"]
    value = scenario["requests"]["fence"]
    kwargs = {"schema_bytes": bad_schema, "cancel_event": Event()}
    with pytest.raises(ValueError, match="^resource_control_shape$"):
        if api == "record-encode":
            records._encode_resource_control_record(scope, **kwargs)
        elif api == "record-decode":
            records._decode_resource_control_record(
                "StoreScope", canonical_json(projection(scope)), **kwargs
            )
        elif api == "request-encode":
            records._encode_resource_control_request(value, **kwargs)
        else:
            records._decode_resource_control_request(value.canonical_bytes, **kwargs)


@pytest.mark.parametrize(
    "operation", ("fence", "registration", "revocation", "ingestion", "recovery")
)
def test_preflight_matches_independent_complete_wire_size(operation, scenario, schema_bytes):
    value = scenario["requests"][operation]
    context = records._Context(schema_bytes, Event(), 16777216)
    records._request_capture(context, value, value.canonical_bytes, wire=False)
    assert context.budget.encoded == len(request_wire(value))
