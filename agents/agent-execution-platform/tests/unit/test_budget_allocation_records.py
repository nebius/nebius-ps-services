"""Synthetic closed metadata only; these records have no custody or authority."""

import copy
import json
from dataclasses import FrozenInstanceError
from functools import reduce

import pytest
from tests.unit.test_budget_allocation_authority import purpose as observation_purpose

from ai_support.contracts import canonical_json
from ai_support.deployment_control import budget_allocation_records as r
from ai_support.deployment_control.configuration_inputs import digest

STAMP = "2026-12-14T00:00:00.000000Z"
H = "a" * 64


def values():
    purpose = observation_purpose() | r.PURPOSE_LITERALS
    authority = digest(canonical_json(purpose))
    accounting = dict(
        assembly_intent_sha256=H,
        assembly_receipt_sha256=H,
        domains={
            name: {
                key: (
                    "enrollment"
                    if key == "enrollment_id"
                    else 1
                    if key == "fence"
                    else 0
                    if key == "tail_sequence"
                    else H
                )
                for key in r.ACK_FIELDS
            }
            for name in r.DOMAINS
        },
    )
    command = dict(
        format="aep.budget-allocation-command.v1",
        action="register",
        operation_id=purpose["operation_id"],
        authority_sha256=authority,
        expected_revision=0,
        expected_fence=0,
        subject=None,
    )
    registration = dict(
        format="aep.budget-allocation-registration.v1",
        deployment_id="deployment",
        authority_sha256=authority,
        registration_operation_id=purpose["operation_id"],
        request_sha256=digest(canonical_json(command)),
        accounting=accounting,
        source_accounting_sha256=digest(canonical_json(accounting)),
        registered_at=STAMP,
    )
    head = dict(
        format="aep.budget-allocation-head.v1",
        deployment_id="deployment",
        authority_sha256=authority,
        revision=0,
        fence=1,
        state="open",
        publication_revision=0,
        publication_sha256=None,
        terminal_operation_id=None,
    )
    publication = dict(
        format="aep.budget-allocation-publication.v1",
        deployment_id="deployment",
        publication_id=r.publication_id("deployment", 1, H),
        revision=1,
        operation_id="publish-1",
        request_sha256=H,
        previous_publication_sha256=None,
        authority_sha256=authority,
        origin={name: purpose[name] for name in r.ORIGIN_FIELDS},
        tenant_id="tenant",
        domain="application_db",
        policy_id="policy",
        policy_revision=1,
        policy_sha256=H,
        global_policy_sha256=purpose["global_policy_sha256"],
        window_id="window",
        window_start=purpose["window_start"],
        window_end=purpose["window_end"],
        recovery_generation="recovery",
        allocation_fence=1,
        allocated_vector=dict(tokens=100, tool_calls=100, model_calls=100, cost_microunits=100),
        allocation_original_sha256=H,
        review_import=dict(
            environment_id="environment",
            generation=1,
            record_sha256=H,
            review_source=purpose["review_sources"][0],
        ),
        accounting=accounting,
        source_accounting_sha256=digest(canonical_json(accounting)),
        published_at=STAMP,
    )
    verification = dict(
        format="aep.budget-allocation-verification.v1",
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
        allocation_operation_id=r.bind_operation_id("deployment", "verify"),
        request_sha256=H,
        operation_id="model-operation",
        verification_id="verify",
        c10_reservation_id="reservation",
        import_sha256=H,
        template_sha256=H,
        plan_sha256=H,
        outer_grant_sha256=H,
        inner_grant_sha256=H,
        publication_revision=1,
        publication_sha256=H,
        tenant_publication_sha256=H,
        policy_id="policy",
        policy_revision=1,
        policy_sha256=H,
        window_id="window",
        allocation_fence=1,
        recovery_generation="recovery",
        parent=dict(
            envelope_id="parent", revision=1, owner_kind="c10_operation", owner_id="model-operation"
        ),
        child=dict(
            envelope_id="child", revision=1, owner_kind="c10_verification", owner_id="verify"
        ),
        ancestry_sha256=H,
        deadline="2026-12-15T00:00:00Z",
        ceiling=dict(tokens=10, tool_calls=10, model_calls=10, cost_microunits=10),
    )
    verification["ancestry_sha256"] = r.ancestry(verification)
    receipt = dict(
        format="aep.budget-allocation-receipt.v1",
        deployment_id="deployment",
        operation_id=command["operation_id"],
        action="register",
        request_sha256=registration["request_sha256"],
        authority_sha256=authority,
        revision=0,
        fence=1,
        state="open",
        subject_sha256=digest(canonical_json(registration)),
        head_sha256=digest(canonical_json(head)),
        recorded_at=STAMP,
    )
    return dict(
        purpose=purpose,
        command=command,
        registration=registration,
        head=head,
        publication=publication,
        verification=verification,
        receipt=receipt,
    )


@pytest.mark.parametrize("kind", tuple(r.PARSERS))
def test_closed_canonical_record_and_detached_immutable_carrier(kind):
    value = values()[kind]
    raw = canonical_json(value)
    assert r.PARSERS[kind](raw) == value
    record = r.AllocationRecord(kind, raw)
    assert record.sha256 == digest(raw)
    detached = record.record
    detached.clear()
    assert record.record == value
    with pytest.raises(FrozenInstanceError):
        record.canonical_bytes = raw


def fields():
    result = []

    def walk(kind, value, path):
        if type(value) is dict:
            for key, item in value.items():
                result.append((kind, path + (key,)))
                walk(kind, item, path + (key,))
        elif type(value) is list:
            for index, item in enumerate(value):
                walk(kind, item, path + (index,))

    for kind, value in values().items():
        walk(kind, value, ())
    return result


@pytest.mark.parametrize("kind,path", fields())
def test_every_nested_field_is_required_and_shapes_are_closed(kind, path):
    value = values()[kind]
    target = value
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    with pytest.raises(ValueError):
        r.PARSERS[kind](canonical_json(value))
    target["unexpected"] = None
    with pytest.raises(ValueError):
        r.PARSERS[kind](canonical_json(value))


@pytest.mark.parametrize("kind,path", fields())
def test_every_nonnullable_field_rejects_null(kind, path):
    value = values()[kind]
    target = value
    for key in path[:-1]:
        target = target[key]
    if target[path[-1]] is None:
        return  # Only the explicitly nullable positions retain null.
    target[path[-1]] = None
    with pytest.raises(ValueError):
        r.PARSERS[kind](canonical_json(value))


@pytest.mark.parametrize("kind", tuple(r.PARSERS))
@pytest.mark.parametrize(
    "fault", ("extra", "duplicate", "space", "utf8", "depth", "oversize", "float")
)
def test_parser_rejects_noncanonical_and_resource_abuse(kind, fault):
    value = values()[kind]
    raw = canonical_json(value)
    invalid = dict(
        extra=canonical_json(value | {"extra": None}),
        duplicate=raw[:-1] + b',"format":"duplicate"}',
        space=b" " + raw,
        utf8=b"\xff",
        depth=b"[" * 34 + b"0" + b"]" * 34,
        oversize=b" " * (r.LIMITS[kind] + 1),
        float=json.dumps(value, sort_keys=True).encode(),
    )[fault]
    with pytest.raises(ValueError):
        r.PARSERS[kind](invalid)


@pytest.mark.parametrize(
    "kind,path",
    [
        (kind, path)
        for kind, path in fields()
        if type(reduce(lambda value, key: value[key], path, values()[kind])) is int
    ],
)
def test_all_integer_positions_refuse_booleans_and_noncanonical_float(kind, path):
    value = values()[kind]
    target = value
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = True
    with pytest.raises(ValueError):
        r.PARSERS[kind](canonical_json(value))
    target[path[-1]] = 1.0
    with pytest.raises(ValueError):
        r.PARSERS[kind](json.dumps(value, separators=(",", ":"), sort_keys=True).encode())


@pytest.mark.parametrize(
    "deadline", ("2026-12-15T00:00:00Z", "2026-12-15T00:00:00.1Z", "2026-12-15T00:00:00.123456Z")
)
def test_original_deadline_retains_supported_original_spelling(deadline):
    value = values()["verification"] | dict(deadline=deadline)
    assert r.verification(canonical_json(value))["deadline"] == deadline


@pytest.mark.parametrize(
    "deadline",
    (
        "2026-02-30T00:00:00Z",
        "2026-12-15T00:00:60Z",
        "2026-12-15T00:00:00.1234567Z",
        "2026-12-15T00:00:00+00:00",
        True,
    ),
)
def test_invalid_original_deadline_refuses(deadline):
    with pytest.raises(ValueError):
        r.verification(canonical_json(values()["verification"] | dict(deadline=deadline)))


@pytest.mark.parametrize(
    "kind,field,bad",
    (
        ("verification", "operation_id", "a" * 129),
        ("verification", "verification_id", "a\x00b"),
        ("publication", "domain", "knowledge_db"),
        ("publication", "window_start", "2026-02-30T00:00:00.000000Z"),
        ("publication", "revision", 257),
        ("head", "fence", 3),
        ("command", "operation_id", "bad/id"),
        ("command", "authority_sha256", "A" * 64),
        ("purpose", "purpose", "configuration-verification-allocation-v1"),
    ),
)
def test_original_id_literal_calendar_and_capacity_grammar(kind, field, bad):
    with pytest.raises(ValueError):
        r.PARSERS[kind](canonical_json(values()[kind] | {field: bad}))


def test_accounting_needs_three_closed_acknowledgments_and_matching_digest():
    value = values()["registration"]
    for fault in ("missing", "changed", "extra"):
        bad = copy.deepcopy(value)
        if fault == "missing":
            del bad["accounting"]["domains"]["memory_db"]
        elif fault == "changed":
            bad["accounting"]["domains"]["memory_db"]["tail_sha256"] = "b" * 64
        else:
            bad["accounting"]["domains"]["other"] = {}
        with pytest.raises(ValueError):
            r.registration(canonical_json(bad))


def publisher_at_limit(extra=0):
    """Exact wire length using permitted escaped repository NULs, not padding."""
    value = values()["purpose"]
    value["review_sources"] = [
        dict(
            source_environment_id=f"{index:03}" + "é" * 509,
            repository_binding_id="\x00" * 512,
            review_policy_digest=H,
        )
        for index in range(256)
    ]
    remaining = len(canonical_json(value)) - r.LIMITS["purpose"] - extra
    assert remaining > 0
    for row in value["review_sources"]:
        replace = min(512, remaining // 5)
        row["repository_binding_id"] = "a" * replace + "\x00" * (512 - replace)
        remaining -= replace * 5
    # Replacing a two-byte character by ASCII supplies the remaining 0..4 bytes.
    value["review_sources"][-1]["source_environment_id"] = (
        "255" + "a" * remaining + "é" * (509 - remaining)
    )
    raw = canonical_json(value)
    assert len(raw) == r.LIMITS["purpose"] + extra
    return raw


def test_actual_publisher_carrier_limit_is_not_observation_rewrite_limit():
    raw = publisher_at_limit()
    assert len(raw) == 1048576
    assert r.purpose(raw)["purpose"] == r.PURPOSE_LITERALS["purpose"]
    with pytest.raises(ValueError):
        r.purpose(publisher_at_limit(1))


def test_publisher_review_lists_are_independent_sorted_unique_bounded():
    value = values()["purpose"]
    row = value["review_sources"][0]
    value["review_sources"] = [
        row | {"source_environment_id": f"review-{i:03}"} for i in range(256)
    ]
    assert len(r.purpose(canonical_json(value))["review_sources"]) == 256
    for rows in [
        [],
        list(reversed(value["review_sources"])),
        [row, row],
        value["review_sources"] + [row],
    ]:
        with pytest.raises(ValueError):
            r.purpose(canonical_json(value | {"review_sources": rows}))
