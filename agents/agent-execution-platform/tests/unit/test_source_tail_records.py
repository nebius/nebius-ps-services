"""Closed source data and positive row-charge boundaries, without physical proof."""

from copy import deepcopy

import pytest

from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest, encode
from ai_support.domain_budgets.source_tail_records import (
    SourceIdentity,
    SourceRequest,
    SourceReserve,
    SourceSnapshot,
    changes_growth,
    initial_reserve,
)


def identity(operation="operation-one", kind="probe", **changes):
    scope = dict(
        tenant_id="tenant",
        principal_id="principal",
        operation=kind,
        target="configuration",
        retry_key=operation,
    )
    return dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
        configuration_id="configuration",
        configuration_revision=1,
        operation_id=operation,
        operation_kind=kind,
        candidate_digest="a" * 64,
        context_sha256="b" * 64,
        command=dict(expected_revision=1, candidate_digest="a" * 64),
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(encode(scope)),
        **changes,
    )


def witness(relation, *, before=None, size=1, key="a", after="b"):
    return dict(
        relation=relation,
        key_sha256=key * 64,
        before=before,
        after=dict(sha256=after * 64, bytes=size),
    )


def admission(ident=None, *, state=None):
    ident = ident or identity()
    state = state or ("accepted" if ident["operation_kind"] == "probe" else "succeeded")
    changes = [witness("idempotency_requests"), witness("project_model_operations")]
    if ident["operation_kind"] == "disable":
        changes += [
            witness("project_model_configurations", before=dict(sha256="a" * 64, bytes=2)),
            witness("project_model_disablement_audit"),
            witness("project_model_disablement_outbox"),
        ]
    return dict(
        identity=ident,
        transition="admit",
        before=None,
        after=dict(
            revision=1, phase="admitted" if state == "accepted" else "terminal", plan_sha256=None
        ),
        operation_state=state,
        blocking_codes=["qualification_unavailable"] if state == "failed" else [],
        plan=None,
        source_before_sha256="f" * 64,
        source_after_sha256="e" * 64,
        changes=sorted(changes, key=lambda row: (row["relation"], row["key_sha256"])),
    )


@pytest.mark.parametrize(
    "kind,state",
    [
        ("probe", "accepted"),
        ("probe", "failed"),
        ("validate", "succeeded"),
        ("disable", "succeeded"),
    ],
)
def test_closed_admissions_and_reserve_formula(kind, state):
    req = admission(identity(kind=kind), state=state)
    assert SourceRequest.from_record(req).record == req
    expected = initial_reserve(req["identity"], req["after"])
    assert SourceReserve.from_record(expected).record == expected
    assert expected["tail_rows"] == (2 if state == "accepted" else 0)
    assert (
        changes_growth(req["changes"]) == (4, 4)
        if kind == "disable"
        else changes_growth(req["changes"]) == (2, 2)
    )


@pytest.mark.parametrize(
    "record,value",
    [
        (SourceIdentity, identity()),
        (SourceSnapshot, dict(revision=1, phase="admitted", plan_sha256=None)),
        (SourceReserve, dict(tail_rows=2, plan_rows=1, plan_bytes=100, refusal_bytes=10)),
        (SourceRequest, admission()),
    ],
)
def test_each_field_is_required_and_no_extras(record, value):
    for name in value:
        altered = deepcopy(value)
        del altered[name]
        with pytest.raises(EnrollmentError):
            record.from_record(altered)
    with pytest.raises(EnrollmentError):
        record.from_record(value | {"extra": None})


@pytest.mark.parametrize("value", [True, 1.0, -1, 0, 2**53])
def test_identity_revision_exact_positive_integer(value):
    row = identity()
    row["configuration_revision"] = value
    row["command"]["expected_revision"] = value
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(row)


@pytest.mark.parametrize("value", ["", "x" * 513, "bad\x00text", "\ud800"])
def test_identity_strict_text(value):
    row = identity()
    row["deployment_id"] = value
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(row)


def test_multibyte_plan_formula_and_digit_boundary():
    ident = identity()
    ident.update(deployment_id="é" * 512, environment_id="界" * 512, operation_id="😀" * 512)
    reserve = initial_reserve(ident, dict(revision=1, phase="admitted", plan_sha256=None))
    assert reserve["plan_bytes"] == 2097152 + 512 * (2 + 3 + 4) + 4 * 64 + 16
    for rev in (9, 10, 2**53 - 1):
        ident["configuration_revision"] = ident["command"]["expected_revision"] = rev
        assert SourceIdentity.from_record(ident).record["configuration_revision"] == rev


def test_witness_five_not_six_sorted_unique_and_no_deletion():
    changes = [witness("project_model_operations", key=k) for k in "abcde"]
    assert changes_growth(changes) == (5, 5)
    for wrong in (
        changes + [witness("project_model_operations", key="f")],
        list(reversed(changes)),
        changes[:-1] + [changes[0]],
        [changes[0] | {"after": None}],
    ):
        with pytest.raises(EnrollmentError):
            changes_growth(wrong)


def test_positive_growth_never_offsets_shrink_or_refunds():
    changes = [
        witness("idempotency_requests", before=dict(sha256="a" * 64, bytes=100), size=1),
        witness("project_model_operations", before=dict(sha256="a" * 64, bytes=1), size=4),
    ]
    assert changes_growth(changes) == (0, 3)
    with pytest.raises(EnrollmentError):
        changes_growth([changes[0] | {"before": changes[0]["after"]}])


@pytest.mark.parametrize("field", ("tail_rows", "plan_rows", "plan_bytes", "refusal_bytes"))
@pytest.mark.parametrize("invalid", (True, 1.0, -1))
def test_source_reserve_strict_integers(field, invalid):
    value = initial_reserve(identity(), dict(revision=1, phase="admitted", plan_sha256=None))
    with pytest.raises(EnrollmentError):
        SourceReserve.from_record(value | {field: invalid})


@pytest.mark.parametrize(
    "field,limit",
    (("tail_rows", 2), ("plan_rows", 1), ("plan_bytes", 67108864), ("refusal_bytes", 262144)),
)
def test_source_reserve_limits(field, limit):
    value = dict(tail_rows=0, plan_rows=0, plan_bytes=0, refusal_bytes=0)
    SourceReserve.from_record(value | {field: limit})
    with pytest.raises(EnrollmentError):
        SourceReserve.from_record(value | {field: limit + 1})


@pytest.mark.parametrize(
    "mutation", ("scope_hash", "command_revision", "command_digest", "scope_tenant")
)
def test_source_command_and_idempotency_original_links(mutation):
    value = identity()
    if mutation == "scope_hash":
        value["idempotency_scope_sha256"] = "0" * 64
    elif mutation == "command_revision":
        value["command"]["expected_revision"] += 1
    elif mutation == "command_digest":
        value["command"]["candidate_digest"] = "0" * 64
    else:
        value["idempotency_scope"]["tenant_id"] = "other"
        value["idempotency_scope_sha256"] = digest(encode(value["idempotency_scope"]))
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize("invalid", (True, 1.0, -1, 0, 67108865))
def test_witness_actual_byte_bounds(invalid):
    with pytest.raises(EnrollmentError):
        changes_growth([witness("project_model_operations", size=invalid)])


@pytest.mark.parametrize("kind", ("probe", "validate", "disable"))
@pytest.mark.parametrize(
    "relation",
    (
        "budget_allocations",
        "budget_projects",
        "budget_envelopes",
        "budget_requests",
        "budget_operations",
        "budget_intents",
    ),
)
def test_structural_budget_witness_never_authorizes_a_historical_family(kind, relation):
    row = witness(relation)
    assert changes_growth([row]) == (1, 1)
    request = admission(identity(kind=kind))
    request["changes"] = [row]
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(request)


@pytest.mark.parametrize(
    "variant,expected",
    (
        ("allocation", (1, 7)),
        ("partition", (1, 8)),
        ("parent", (1, 11)),
        ("child", (1, 11)),
        ("reserve", (3, 25)),
    ),
)
def test_new_terminal_growth_and_zero_future_reserve(variant, expected):
    from tests.unit.test_application_funding_source import funding_request
    from tests.unit.test_project_partition_source import partition_request

    request = partition_request() if variant == "partition" else funding_request(variant)
    SourceRequest.from_record(request)
    assert changes_growth(request["changes"]) == expected
    assert initial_reserve(request["identity"], request["after"]) == dict.fromkeys(
        ("tail_rows", "plan_rows", "plan_bytes", "refusal_bytes"), 0
    )
    with pytest.raises(EnrollmentError):
        initial_reserve(request["identity"], dict(revision=1, phase="admitted", plan_sha256=None))


def test_new_record_parsers_are_detached_canonical_and_perform_no_io(monkeypatch):
    import builtins
    import os
    import socket

    from tests.unit.test_application_funding_source import funding_request
    from tests.unit.test_project_partition_source import partition_request

    from ai_support.domain_budgets.application_funding_source_records import (
        check_terminal_admission as funding,
    )
    from ai_support.domain_budgets.project_partition_source_records import (
        check_terminal_admission as partition,
    )

    requests = [funding_request(stage) for stage in ("allocation", "parent", "child", "reserve")]
    requests.append(partition_request())

    def forbidden(*_args, **_kwargs):
        raise AssertionError("pure parser attempted I/O")

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "open", forbidden)
        patch.setattr(os, "open", forbidden)
        patch.setattr(socket, "socket", forbidden)
        for request in requests:
            (
                partition
                if request["identity"]["operation_kind"] == "project_partition"
                else funding
            )(request)
            parsed = SourceRequest.from_record(request)
            detached = parsed.record
            detached["identity"]["tenant_id"] = "changed"
            assert parsed.record == request
            with pytest.raises(EnrollmentError):
                SourceRequest(parsed.canonical_bytes + b"\n")
