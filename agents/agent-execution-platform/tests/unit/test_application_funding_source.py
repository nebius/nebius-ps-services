"""Pure source-record oracles; fabricated witnesses never establish SQL effects."""

import hashlib
from copy import deepcopy

import pytest
from tests.unit.test_source_tail_records import witness

from ai_support.contracts import canonical_json
from ai_support.domain_budgets.enrollment_records import EnrollmentError
from ai_support.domain_budgets.source_tail_records import SourceIdentity, SourceRequest, source_key

VARIANTS = ("allocation", "parent", "child", "reserve")


def funding_identity(variant="allocation", **changes):
    value = dict(deployment_id="deployment", environment_id="environment", tenant_id="tenant")
    if variant == "allocation":
        value.update(
            operation_kind="application_allocation",
            policy_id="policy",
            window_id="window",
            recovery_generation="recovery",
            publication_operation_id="publish-operation",
            publication_request_sha256="a" * 64,
            allocation_original_sha256="b" * 64,
        )
    else:
        value.update(
            operation_kind="c10_funding",
            application_project_id="project",
            original_operation_id="operation-one",
            verification_id="verification",
            c10_reservation_id="reservation",
            plan_sha256="a" * 64,
            tenant_publication_sha256="b" * 64,
            allocation_original_sha256="c" * 64,
            partition_original_sha256="d" * 64,
            parent_envelope_id="parent",
            child_envelope_id="child",
            ceiling=dict(tokens=5, tool_calls=3, model_calls=2, cost_microunits=7),
            deadline="2026-12-14T00:00:00Z",
            stage=variant,
        )
    value.update(changes)
    fields = (
        ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
        if variant == "allocation"
        else ("deployment_id", "original_operation_id", "verification_id", "stage")
    )
    prefix = "application-allocation:" if variant == "allocation" else "c10-funding:"
    value["operation_id"] = (
        prefix + hashlib.sha256(canonical_json([value[k] for k in fields])).hexdigest()
    )
    return value


def terminal_request(identity, changes):
    return dict(
        identity=identity,
        transition="admit",
        before=None,
        after=dict(revision=1, phase="terminal", plan_sha256=None),
        operation_state="succeeded",
        blocking_codes=[],
        plan=None,
        source_before_sha256="f" * 64,
        source_after_sha256="e" * 64,
        changes=sorted(changes, key=lambda row: (row["relation"], row["key_sha256"])),
    )


def funding_request(variant="allocation", **changes):
    update = dict(sha256="c" * 64, bytes=4)
    rows = {
        "allocation": [witness("budget_allocations", size=7)],
        "parent": [
            witness("budget_projects", before=update, size=8),
            witness("budget_envelopes", size=7),
        ],
        "child": [
            witness("budget_envelopes", before=update, size=8),
            witness("budget_envelopes", key="b", size=7),
        ],
        "reserve": [
            witness("budget_envelopes", before=update, size=8),
            witness("budget_requests", size=7),
            witness("budget_operations", size=7),
            witness("budget_intents", size=7),
        ],
    }[variant]
    return terminal_request(funding_identity(variant, **changes), rows)


@pytest.mark.parametrize("variant", VARIANTS)
def test_selected_funding_source_admission(variant):
    request = funding_request(variant)
    assert SourceRequest.from_record(request).record == request
    assert source_key(request["identity"]) == canonical_json(request["identity"]["operation_id"])


@pytest.mark.parametrize("variant,field", [(v, k) for v in VARIANTS for k in funding_identity(v)])
@pytest.mark.parametrize("mutation", ("missing", "null", "extra"))
def test_every_identity_field_is_closed_required_and_nonnull(variant, field, mutation):
    value = funding_identity(variant)
    if mutation == "missing":
        del value[field]
    elif mutation == "null":
        value[field] = None
    else:
        value[field + "_extra"] = value[field]
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize("invalid", (True, 1, [], {}, "", "x" * 513, "bad\x00text", "\ud800"))
def test_bounded_text_and_exact_types(variant, invalid):
    value = funding_identity(variant)
    value["environment_id"] = invalid
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "field",
    ("application_project_id", "c10_reservation_id", "parent_envelope_id", "child_envelope_id"),
)
def test_domain_identifier_bounds(field):
    value = funding_identity("parent", **{field: "界" * 128})
    SourceIdentity.from_record(value)
    value[field] += "x"
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "variant,field", [(v, k) for v in VARIANTS for k in funding_identity(v) if k.endswith("sha256")]
)
@pytest.mark.parametrize("invalid", (None, True, "A" * 64, "a" * 63, "a" * 65, "g" * 64))
def test_lowercase_sha256_fields(variant, field, invalid):
    value = funding_identity(variant)
    value[field] = invalid
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize("field", ("tokens", "tool_calls", "model_calls", "cost_microunits"))
@pytest.mark.parametrize("invalid", (True, 1.0, -1, 2**53, "1", None))
def test_vec4_exact_integer_bounds(field, invalid):
    value = funding_identity("parent")
    value["ceiling"][field] = invalid
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


def test_vec4_closed_shape_and_zero_data_is_not_capacity():
    value = funding_identity("parent")
    for amount in (0, 2**53 - 1):
        value["ceiling"] = dict.fromkeys(value["ceiling"], amount)
        SourceIdentity.from_record(value)
    for bad in ({}, value["ceiling"] | {"other": 0}):
        value["ceiling"] = bad
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "deadline", ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00.1Z", "2026-01-01T00:00:00.123456Z")
)
def test_domain_deadline_wire_grammar(deadline):
    SourceIdentity.from_record(funding_identity("parent", deadline=deadline))


@pytest.mark.parametrize(
    "deadline",
    (
        None,
        1,
        "2026-02-30T00:00:00Z",
        "2026-01-01T24:00:00Z",
        "2026-01-01T00:00:00+00:00",
        "2026-01-01T00:00:00.1234567Z",
    ),
)
def test_domain_deadline_refusals(deadline):
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(funding_identity("parent", deadline=deadline))


@pytest.mark.parametrize("variant", VARIANTS)
def test_derived_key_and_kind_stage_substitutions_refuse(variant):
    value = funding_identity(variant)
    for field, changed in (
        ("operation_id", "wrong"),
        ("deployment_id", "other"),
        ("operation_kind", "project_partition"),
        ("stage", "other"),
    ):
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(value | {field: changed})
    if variant != "allocation":
        for field in ("original_operation_id", "verification_id", "stage"):
            with pytest.raises(EnrollmentError):
                SourceIdentity.from_record(
                    value
                    | {field: "child" if field == "stage" and variant != "child" else "parent"}
                )


@pytest.mark.parametrize(
    "variant,field",
    [
        ("allocation", field)
        for field in ("deployment_id", "tenant_id", "policy_id", "window_id", "recovery_generation")
    ]
    + [
        ("parent", field) for field in ("deployment_id", "original_operation_id", "verification_id")
    ],
)
def test_each_derived_key_input_is_bound(variant, field):
    value = funding_identity(variant)
    value[field] = "other"
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize("variant", VARIANTS)
def test_direct_entrypoints_and_complete_terminal_envelope(variant):
    from ai_support.domain_budgets.application_funding_source_records import (
        check_identity,
        check_terminal_admission,
    )

    request = funding_request(variant)
    assert check_identity(request["identity"]) is None
    assert check_terminal_admission(request) is None
    mutations = dict(
        transition="plan",
        before=request["after"],
        after=dict(revision=1.0, phase="terminal", plan_sha256=None),
        operation_state="accepted",
        blocking_codes=["qualification_unavailable"],
        plan={},
    )
    for field, invalid in mutations.items():
        with pytest.raises(EnrollmentError):
            check_terminal_admission(request | {field: invalid})
    for field in request:
        invalid = deepcopy(request)
        del invalid[field]
        with pytest.raises(EnrollmentError):
            check_terminal_admission(invalid)


@pytest.mark.parametrize("variant", VARIANTS)
@pytest.mark.parametrize(
    "mutation", ("status", "relation", "missing", "duplicate", "order", "delete", "unchanged")
)
def test_exact_witness_pattern(variant, mutation):
    value = funding_request(variant)
    row = value["changes"][0]
    if mutation == "status":
        row["before"] = dict(sha256="d" * 64, bytes=1) if row["before"] is None else None
    elif mutation == "relation":
        row["relation"] = "project_model_operations"
    elif mutation == "missing":
        value["changes"].pop()
    elif mutation == "duplicate":
        value["changes"].append(deepcopy(row))
    elif mutation == "order":
        if len(value["changes"]) == 1:
            value["changes"].append(witness("budget_allocations", key="0"))
        else:
            value["changes"].reverse()
    elif mutation == "delete":
        row["after"] = None
    else:
        row["before"] = deepcopy(row["after"])
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(value)


def test_direct_terminal_entrypoint_retains_the_common_record_byte_bound():
    from ai_support.domain_budgets.application_funding_source_records import (
        check_terminal_admission,
    )
    from ai_support.domain_budgets.enrollment_records import RECORD_BYTES

    changes = dict.fromkeys(
        ("deployment_id", "environment_id", "tenant_id", "original_operation_id"), "\x01" * 512
    )
    request = None
    for length in range(512, 0, -1):
        candidate = funding_request("reserve", **changes, verification_id="\x01" * length)
        if (
            len(canonical_json(candidate["identity"]))
            <= RECORD_BYTES
            < len(canonical_json(candidate))
        ):
            request = candidate
            break
    assert request is not None
    SourceIdentity.from_record(request["identity"])
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(request)
    with pytest.raises(EnrollmentError):
        check_terminal_admission(request)
