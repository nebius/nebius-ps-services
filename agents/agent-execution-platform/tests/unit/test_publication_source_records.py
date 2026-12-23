"""Strict publication projections; no detached record is SQL authority."""

from copy import deepcopy

import pytest
from tests.unit.test_publication_profile_records import document
from tests.unit.test_source_tail_records import admission as probe_admission
from tests.unit.test_source_tail_records import identity as probe_identity
from tests.unit.test_source_tail_transitions import plan_request as probe_plan

from ai_support.contracts import canonical_json
from ai_support.deployment_control.publication_profile_records import PublicationPlan
from ai_support.domain_budgets.enrollment_records import digest
from ai_support.domain_budgets.publication_source_records import plan_binding
from ai_support.domain_budgets.source_tail_records import (
    SourceIdentity,
    SourceRequest,
    initial_reserve,
)


def identity(operation="activation"):
    value = probe_identity(operation)
    value["operation_kind"] = "activate"
    scope = value["idempotency_scope"]
    scope["operation"] = "activate_project_model_configuration"
    scope["target"] = scope["target"].replace("/probe", "/activate")
    value["idempotency_scope_sha256"] = digest(canonical_json(scope))
    value["publication_binding"] = plan_binding(PublicationPlan(canonical_json(document())))
    return value


def admission(value=None):
    return probe_admission(value or identity(), state="accepted")


def planned(value=None, *, size=1):
    admitted = value or admission()
    result = probe_plan(
        admitted, size=size, record=admitted["identity"]["publication_binding"]["plan_sha256"]
    )
    result["plan"].update(
        import_sha256=admitted["identity"]["publication_binding"]["import_sha256"],
        generation=admitted["identity"]["publication_binding"]["desired_generation"],
    )
    return result


def test_two_closed_transitions_and_bounded_conservative_plan_reserve():
    first, second = admission(), planned()
    assert SourceRequest.from_record(first).record == first
    assert SourceRequest.from_record(second).record == second
    reserve = initial_reserve(first["identity"], first["after"])
    # Bytea's worst hex expansion plus metadata is below the retained reserve.
    assert reserve["plan_bytes"] > 4 * 65536 + 4096
    assert reserve["plan_rows"] == 1 and reserve["tail_rows"] == 2


@pytest.mark.parametrize(
    "field",
    (
        "plan_sha256",
        "import_sha256",
        "desired_generation",
        "mapping_sha256",
        "affected_scopes_sha256",
        "expected_active_generation",
    ),
)
def test_binding_members_are_required_without_compatibility_defaults(field):
    value = identity()
    del value["publication_binding"][field]
    with pytest.raises(ValueError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize("bad", (True, False, 0, -1, 1.0, "1", None, 2**53))
def test_generation_is_a_strict_positive_bounded_integer(bad):
    value = identity()
    value["publication_binding"]["desired_generation"] = bad
    with pytest.raises(ValueError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "field",
    ("expected_active_digest", "expected_active_generation", "expected_active_publication_id"),
)
def test_predecessor_triple_cannot_be_partly_null(field):
    value = identity()
    value["publication_binding"].update(
        expected_active_digest="f" * 64,
        expected_active_generation=1,
        expected_active_publication_id="original-publication",
    )
    assert SourceIdentity.from_record(value).record == value
    value["publication_binding"][field] = None
    with pytest.raises(ValueError):
        SourceIdentity.from_record(value)


@pytest.mark.parametrize(
    "fault", ("digest", "import", "generation", "update", "foreign", "terminal", "unbound")
)
def test_plan_must_consume_exact_reserved_original(fault):
    value = deepcopy(planned())
    if fault == "digest":
        value["after"]["plan_sha256"] = value["plan"]["record_sha256"] = "f" * 64
    elif fault == "import":
        value["plan"]["import_sha256"] = "f" * 64
    elif fault == "generation":
        value["plan"]["generation"] += 1
    elif fault == "update":
        value["changes"][0]["before"] = dict(sha256="a" * 64, bytes=1)
    elif fault == "foreign":
        value["changes"][0]["relation"] = "project_model_operations"
    elif fault == "terminal":
        value["operation_state"] = "succeeded"
    else:
        value["before"] = None
    with pytest.raises(ValueError):
        SourceRequest.from_record(value)


@pytest.mark.parametrize("column", (None, 1, 3, 4, 5, 6, "scope", "template"))
def test_retained_plan_reader_checks_every_original_column_before_use(column):
    from types import SimpleNamespace

    from ai_support.deployment_control.publication_source_originals import _retained_plan

    value = document()
    raw_template = b"{}"
    value["template"]["sha256"] = digest(raw_template)
    plan = PublicationPlan(canonical_json(value))
    row = [
        plan.canonical_bytes,
        plan.digest,
        raw_template,
        digest(raw_template),
        value["context_sha256"],
        value["original"]["import_sha256"],
        value["original"]["desired_generation"],
    ]
    if type(column) is int:
        row[column] = row[column] + 1 if column == 6 else "f" * 64
    if column == "template":
        row[2] = b'{"changed":true}'
    connection = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: tuple(row)))
    scope = ("deployment", "environment", "foreign" if column == "scope" else "activation")
    if column is None:
        assert _retained_plan(connection, scope) == (plan, raw_template)
    else:
        with pytest.raises(ValueError):
            _retained_plan(connection, scope)


@pytest.mark.parametrize(
    "fault", (None, "receipt", "principal", "location", "binding", "foreign-row")
)
def test_actual_original_reader_refuses_receipt_binding_or_physical_key_disagreement(
    monkeypatch, fault
):
    """Detached SQL response fixture; actual row/custody qualification is separate."""
    from types import SimpleNamespace

    from ai_support.deployment_control import publication_source_originals as reader
    from ai_support.deployment_control.c10_source_delta import _PhysicalChange, _source_witnesses

    request = planned()
    ident = request["identity"]
    ident["idempotency_scope"]["target"] = (
        "/v1/tenants/tenant/projects/project/model-configurations/configuration/activate"
    )
    ident["idempotency_scope_sha256"] = digest(canonical_json(ident["idempotency_scope"]))
    row = dict(
        principal_id="principal",
        session_hash="a" * 64,
        context_bytes=b"{}",
        send_claimed_at=None,
        state="accepted",
        record=dict(operation_id="activation", state="accepted", blocking_codes=[]),
    )
    scope = ident["idempotency_scope"]
    receipt = [
        digest(
            canonical_json(
                dict(operation=scope["operation"], target=scope["target"], body=ident["command"])
            )
        ),
        202,
        row["record"],
        "/v1/tenants/tenant/projects/project/model-configurations/operations/activation",
    ]
    if fault == "receipt":
        receipt[0] = "f" * 64
    elif fault == "principal":
        receipt[2] = row["record"] | dict(operation_id="foreign")
    elif fault == "location":
        receipt[3] += "/foreign"
    elif fault == "binding":
        ident["publication_binding"]["mapping_sha256"] = "f" * 64
    plan = PublicationPlan(canonical_json(document()))
    key = canonical_json(
        [
            dict(value=value)
            for value in (
                "deployment",
                "environment",
                "foreign" if fault == "foreign-row" else "activation",
            )
        ]
    )
    change = _PhysicalChange("configuration_verification_plans", key, None, ("d" * 64, 1))
    request["changes"] = _source_witnesses((change,))
    request["plan"]["template_sha256"] = plan.record["template"]["sha256"]
    owner = SimpleNamespace(
        _opened_connection=SimpleNamespace(
            execute=lambda *_: SimpleNamespace(fetchone=lambda: tuple(receipt))
        )
    )
    monkeypatch.setattr(reader, "_assert_current", lambda *_: None)
    monkeypatch.setattr(reader, "_operation_original", lambda *_: (row, {}))
    monkeypatch.setattr(reader, "_retained_plan", lambda *_: (plan, b"template"))
    monkeypatch.setattr(reader, "_reconstruct", lambda *_: None)
    # The original row digest is checked separately by _retained_plan above.
    request["plan"]["template_sha256"] = digest(b"template")
    if fault is None:
        reader._publication_source_originals(owner, object(), request, (change,))
    else:
        with pytest.raises(ValueError):
            reader._publication_source_originals(owner, object(), request, (change,))
