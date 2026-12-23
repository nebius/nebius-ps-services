"""Inert model-draft data/history controls; no current or browser authority."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
from tests.unit.test_project_model_configurations import settings
from tests.unit.test_source_tail_records import admission as probe_admission
from tests.unit.test_source_tail_records import identity as probe_identity
from tests.unit.test_source_tail_records import witness
from tests.unit.test_source_tail_transitions import history, source_step

from ai_support.contracts import canonical_json
from ai_support.deployment_control import c10_source_delta as delta
from ai_support.deployment_control import model_draft_originals as originals
from ai_support.domain_budgets.c10_tail_records import capacity_totals
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    EnrollmentError,
    digest,
    encode,
)
from ai_support.domain_budgets.model_draft_source_records import SCOPE_FIELDS, location, target
from ai_support.domain_budgets.source_tail_records import (
    SourceIdentity,
    SourceRequest,
    changes_growth,
    initial_reserve,
    source_key,
)
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition
from ai_support.model_configurations.policy import candidate_digest, unavailable_views


def material(action="create", configuration="configuration"):
    """Fixed public fixture originals, not a constructor for enrollment custody."""
    pins = dict(
        approval_policy_sha256="a" * 64,
        deployment_profile_sha256="b" * 64,
        effective_binding_sha256="c" * 64,
        connection_revision=1,
    )
    previous = dict(
        tenant_id="tenant",
        application_project_id="project",
        configuration_id=configuration,
        revision=1,
        settings=settings(),
        source_pins=pins,
        requires_credentials_manage=False,
        connection_id="connection",
        connection_revision=1,
    )
    previous["candidate_digest"] = candidate_digest(
        tenant="tenant",
        project="project",
        environment="environment",
        settings=previous["settings"],
        pins=pins,
    )
    row = deepcopy(previous)
    if action == "revise":
        row["revision"] = 2
        row["settings"]["max_output_tokens"] = 99
        row["candidate_digest"] = candidate_digest(
            tenant="tenant",
            project="project",
            environment="environment",
            settings=row["settings"],
            pins=pins,
        )
    else:
        previous = None
    ident = dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
        configuration_id=configuration,
        configuration_revision=row["revision"],
        operation_kind="model_draft",
        action=action,
        expected_revision=row["revision"] - 1,
        candidate_digest=row["candidate_digest"],
        revision_sha256=digest(canonical_json(row)),
        predecessor_sha256=digest(canonical_json(previous)) if previous else None,
    )
    scope = dict(
        tenant_id="tenant",
        principal_id="principal",
        operation=action + "_project_model_configuration",
        target=target(ident),
        retry_key="model_draft_retry_" + configuration,
    )
    ident.update(
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(encode(scope)),
        operation_id="model-draft:" + digest(encode(scope)),
    )
    body = dict(
        settings=row["settings"],
        **({"environment_id": "environment"} if action == "create" else {"expected_revision": 1}),
    )
    ident["request_sha256"] = digest(
        canonical_json(dict(operation=scope["operation"], target=scope["target"], body=body))
    )
    response = dict(
        configuration_id=configuration,
        tenant_id="tenant",
        application_project_id="project",
        environment_id="environment",
        revision=row["revision"],
        candidate_digest=row["candidate_digest"],
        settings=row["settings"],
        active_revision=None,
        credential_generation=None,
        state="draft",
        blocking_codes=["configuration_not_checked"],
        **unavailable_views(),
    )
    return ident, row, previous, (ident["request_sha256"], 200, response, location(ident))


def admission(identity=None):
    ident = identity or material()[0]
    return dict(
        identity=ident,
        transition="admit",
        before=None,
        after=dict(revision=1, phase="terminal", plan_sha256=None),
        operation_state="succeeded",
        blocking_codes=[],
        plan=None,
        source_before_sha256="f" * 64,
        source_after_sha256="e" * 64,
        changes=[
            witness("idempotency_requests"),
            witness(
                "project_model_configurations",
                before=None if ident["action"] == "create" else dict(sha256="a" * 64, bytes=9),
            ),
        ],
    )


@pytest.mark.parametrize("action", ("create", "revise"))
def test_exact_originals_terminal_history_replay_and_zero_reserve(action):
    ident, row, predecessor, receipt = material(action)
    assert originals._check_originals(ident, row, predecessor, receipt) == receipt[2]
    assert SourceIdentity.from_record(ident).record == ident
    request = admission(ident)
    assert SourceRequest.from_record(request).record == request
    assert initial_reserve(ident, request["after"]) == dict(
        tail_rows=0, plan_rows=0, plan_bytes=0, refusal_bytes=0
    )
    h = history()
    plan = source_step(h, request)
    from ai_support.domain_budgets.c10_tail_records import C10Tail

    retained = C10Tail(plan.appended_tails[0]).record["body"]["request"]
    replay = plan_source_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=retained,
        previous_source_tail=h.tails[-1],
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=h.tails[-1],
    )
    assert replay.replay and not replay.appended_tails and replay.head == h.plan.head
    h.close()
    h.validate()


@pytest.mark.parametrize("field", tuple(material()[0]))
def test_identity_is_closed_and_requires_every_field(field):
    ident = material()[0]
    del ident[field]
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(ident)


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_revision", True),
        ("configuration_revision", 1.0),
        ("configuration_revision", 2**53),
        ("operation_id", "caller-operation"),
        ("action", "probe"),
        ("predecessor_sha256", "a" * 64),
        ("context_sha256", "a" * 64),
    ],
)
def test_identity_refuses_aliases_loose_integers_or_probe_fields(field, value):
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(material()[0] | {field: value})


@pytest.mark.parametrize(
    "fault",
    ("third-row", "head-shape", "receipt-update", "order", "plan", "phase", "before", "state"),
)
def test_only_two_selected_witnesses_and_one_terminal_transition(fault):
    value = admission()
    if fault == "third-row":
        value["changes"].append(witness("project_model_operations"))
    elif fault == "head-shape":
        value["changes"][1]["before"] = dict(sha256="a" * 64, bytes=1)
    elif fault == "receipt-update":
        value["changes"][0]["before"] = dict(sha256="a" * 64, bytes=1)
    elif fault == "order":
        value["changes"].reverse()
    elif fault == "plan":
        value["transition"] = "plan"
    elif fault == "phase":
        value["after"]["phase"] = "admitted"
    elif fault == "before":
        value["before"] = value["after"]
    else:
        value["operation_state"] = "accepted"
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(value)


@pytest.mark.parametrize("first", ("draft", "probe"))
def test_cross_family_operation_collision_in_both_arrival_orders(first):
    draft = admission()
    probe = probe_admission(probe_identity(draft["identity"]["operation_id"]))
    assert source_key(draft["identity"]) == source_key(probe["identity"])
    h = history()
    source_step(h, draft if first == "draft" else probe)
    with pytest.raises(EnrollmentError):
        source_step(h, probe if first == "draft" else draft)


@pytest.mark.parametrize(
    "fault",
    (
        "missing-row",
        "missing-predecessor",
        "orphan-receipt",
        "row-digest",
        "request-digest",
        "candidate",
        "foreign-scope",
        "receipt-body",
        "receipt-location",
        "credential-change",
    ),
)
def test_actual_revision_predecessor_and_receipt_must_correspond(fault):
    ident, row, predecessor, receipt = material("revise")
    if fault == "missing-row":
        row = None
    elif fault == "missing-predecessor":
        predecessor = None
    elif fault == "orphan-receipt":
        receipt = None
    elif fault == "row-digest":
        ident["revision_sha256"] = "0" * 64
    elif fault == "request-digest":
        ident["request_sha256"] = "0" * 64
    elif fault == "candidate":
        row["candidate_digest"] = "0" * 64
    elif fault == "foreign-scope":
        row["tenant_id"] = "foreign"
    elif fault == "receipt-body":
        receipt[2]["settings"]["max_output_tokens"] = 1
    elif fault == "receipt-location":
        receipt = (*receipt[:3], "/foreign")
    else:
        row["requires_credentials_manage"] = True
        ident["revision_sha256"] = digest(canonical_json(row))
    with pytest.raises((EnrollmentError, ValueError)):
        originals._check_originals(ident, row, predecessor, receipt)


def test_positive_only_row_growth_and_capacity_reserve_are_preserved():
    request = admission(material("revise")[0])
    request["changes"][1]["before"]["bytes"] = 1000
    assert changes_growth(request["changes"]) == (1, request["changes"][0]["after"]["bytes"])
    h = history()
    source_step(h, request)
    assert capacity_totals(h.head)[0] <= MAX_ROWS and capacity_totals(h.head)[1] <= MAX_BYTES
    h.validate()


@pytest.mark.parametrize(
    "field", ("revision", "active_revision", "credential_generation", "pin_revision")
)
def test_retained_original_integer_fields_reject_json_float_aliases(field):
    ident, row, predecessor, receipt = material("revise")
    if field == "pin_revision":
        row["source_pins"]["connection_revision"] = 1.0
    else:
        receipt[2][field] = float(2 if field == "revision" else 1)
    with pytest.raises((EnrollmentError, ValueError)):
        originals._check_originals(ident, row, predecessor, receipt)


@pytest.mark.parametrize("field", ("max_output_tokens", "max_cost_microunits", "deadline_seconds"))
def test_receipt_settings_cannot_alias_exact_original_integers(field):
    ident, row, predecessor, receipt = material()
    receipt = deepcopy(receipt)
    receipt[2]["settings"][field] = float(row["settings"][field])
    with pytest.raises((EnrollmentError, ValueError)):
        originals._check_originals(ident, row, predecessor, receipt)


def wrapper_fixture(monkeypatch, action):
    """Only the custody check is a fixture seam; no genuine original is minted."""
    ident, row, predecessor, receipt = material(action)
    response = receipt[2]
    key = tuple(ident[name] for name in ("tenant_id", "application_project_id", "configuration_id"))
    scope = tuple(ident["idempotency_scope"][name] for name in SCOPE_FIELDS)
    queries = []
    expected = [(originals.MAX_ORIGINAL_BYTES, *key, ident["configuration_revision"])]
    results = [(row,)]
    if action == "revise":
        expected.append((originals.MAX_ORIGINAL_BYTES, *key, ident["expected_revision"]))
        results.append((predecessor,))
    expected.extend(((originals.MAX_ORIGINAL_BYTES, *scope), key))
    results.extend(
        (
            receipt,
            tuple(
                response[name]
                for name in (
                    "environment_id",
                    "revision",
                    "active_revision",
                    "credential_generation",
                    "state",
                    "blocking_codes",
                )
            ),
        )
    )

    def execute(query, parameters):
        index = len(queries)
        assert parameters == expected[index]
        if index < len(expected) - 1:
            assert "octet_length(convert_to(" in query and "ELSE NULL END" in query
        queries.append(query)
        return SimpleNamespace(fetchone=lambda: results[index])

    connection = SimpleNamespace(execute=execute)
    owner = SimpleNamespace(
        _opened_connection=connection,
        _lineage=SimpleNamespace(
            payload_raw=encode(
                dict(
                    origin=dict(
                        identity=dict(deployment_id="deployment", environment_id="environment")
                    )
                )
            )
        ),
    )
    lease = object()
    checks = []

    def custody(actual_owner, actual_lease):
        if actual_owner is not owner or actual_lease is not lease:
            raise EnrollmentError("fixture_custody_refused")
        checks.append((actual_owner, actual_lease))

    def typed_key(values):
        return canonical_json(
            [dict(sql_type="text", is_null=False, value=value) for value in values]
        )

    changes = (
        delta._PhysicalChange("idempotency_requests", typed_key(scope), None, ("a" * 64, 100)),
        delta._PhysicalChange(
            "project_model_configurations",
            typed_key(key),
            None if action == "create" else ("b" * 64, 200),
            ("c" * 64, 150),
        ),
    )
    monkeypatch.setattr(originals, "_assert_current", custody)

    def no_probe(*_args):
        pytest.fail("A model draft must not use a fake probe original")

    monkeypatch.setattr(delta, "_operation_original", no_probe)
    return SimpleNamespace(
        owner=owner,
        lease=lease,
        request=admission(ident),
        changes=changes,
        queries=queries,
        results=results,
        checks=checks,
    )


@pytest.mark.parametrize("action", ("create", "revise"))
def test_fixed_dispatch_reads_actual_originals_on_one_connection_and_rechecks_custody(
    monkeypatch, action
):
    f = wrapper_fixture(monkeypatch, action)
    delta._source_originals(f.owner, f.lease, f.request, f.changes)
    assert len(f.queries) == (3 if action == "create" else 4)
    assert f.checks == [(f.owner, f.lease), (f.owner, f.lease)]
    assert all(query.startswith("SELECT ") for query in f.queries)


@pytest.mark.parametrize(
    "fault",
    (
        "deployment",
        "environment",
        "lease",
        "foreign-key",
        "third-row",
        "receipt-update",
        "head-insert",
        "wrong-relation",
    ),
)
def test_original_scope_and_exact_physical_witnesses_refuse_before_io(monkeypatch, fault):
    f = wrapper_fixture(monkeypatch, "revise")
    if fault in ("deployment", "environment"):
        f.owner._lineage.payload_raw = encode(
            dict(
                origin=dict(
                    identity=dict(
                        deployment_id="foreign" if fault == "deployment" else "deployment",
                        environment_id="foreign" if fault == "environment" else "environment",
                    )
                )
            )
        )
    elif fault == "lease":
        f.lease = object()
    elif fault == "foreign-key":
        f.changes = (replace(f.changes[0], key=encode([dict(value="foreign")])), f.changes[1])
    elif fault == "third-row":
        f.changes += (f.changes[1],)
    elif fault == "receipt-update":
        f.changes = (replace(f.changes[0], before=("d" * 64, 1)), f.changes[1])
    elif fault == "head-insert":
        f.changes = (f.changes[0], replace(f.changes[1], before=None))
    else:
        f.changes = (replace(f.changes[0], relation="project_model_revisions"), f.changes[1])
    with pytest.raises(EnrollmentError):
        delta._source_originals(f.owner, f.lease, f.request, f.changes)
    assert not f.queries


@pytest.mark.parametrize(
    "fault",
    (
        "hidden-revision",
        "oversized-revision",
        "hidden-receipt",
        "oversized-receipt",
        "head-mismatch",
        "custody-lost",
    ),
)
def test_fixed_reader_refuses_missing_bounded_data_head_mismatch_or_lost_custody(
    monkeypatch, fault
):
    f = wrapper_fixture(monkeypatch, "create")
    if fault == "hidden-revision":
        f.results[0] = None
    elif fault == "oversized-revision":
        f.results[0] = (None,)
    elif fault == "hidden-receipt":
        f.results[1] = None
    elif fault == "oversized-receipt":
        f.results[1] = (*f.results[1][:2], None, f.results[1][3])
    elif fault == "head-mismatch":
        f.results[2] = ("foreign", *f.results[2][1:])
    else:
        prior = originals._assert_current

        def custody(owner, lease):
            prior(owner, lease)
            if f.queries:
                raise EnrollmentError("fixture_custody_lost")

        monkeypatch.setattr(originals, "_assert_current", custody)
    with pytest.raises(EnrollmentError):
        delta._source_originals(f.owner, f.lease, f.request, f.changes)


@pytest.mark.parametrize("dimension", ("rows", "bytes"))
@pytest.mark.parametrize("above", (0, 1))
def test_terminal_model_draft_capacity_boundary_keeps_reserved_close(dimension, above):
    from tests.unit.test_c10_tail_transitions import History

    sample = History(source=dict(sha256="f" * 64, rows=0, bytes=0))
    source_step(sample, admission())
    rows, size = capacity_totals(sample.head)
    initial = dict(sha256="f" * 64, rows=0, bytes=0)
    initial[dimension] = (MAX_ROWS - rows if dimension == "rows" else MAX_BYTES - size) + above
    h = History(source=initial)
    if above:
        with pytest.raises(EnrollmentError):
            source_step(h, admission())
    else:
        source_step(h, admission())
        assert capacity_totals(h.head)[dimension == "bytes"] == (
            MAX_BYTES if dimension == "bytes" else MAX_ROWS
        )
        h.close()
        h.validate()


@pytest.mark.parametrize("draft_first", (False, True))
def test_cross_workspace_family_collision_in_both_orders(draft_first):
    from tests.unit.test_workspace_lifecycle_source import admission as workspace_admission
    from tests.unit.test_workspace_lifecycle_source import identity as workspace_identity

    draft = admission()
    workspace = workspace_admission(workspace_identity(operation=draft["identity"]["operation_id"]))
    h = history()
    source_step(h, draft if draft_first else workspace)
    with pytest.raises(EnrollmentError):
        source_step(h, workspace if draft_first else draft)
