"""Closed workspace source data and history mechanics; never SQL authority."""

from copy import deepcopy
from urllib.parse import quote

import pytest
from tests.unit.test_source_tail_records import admission as model_admission
from tests.unit.test_source_tail_records import identity as model_identity
from tests.unit.test_source_tail_records import witness
from tests.unit.test_source_tail_transitions import history, source_step

from ai_support.domain_budgets.c10_tail_records import C10Tail, capacity_totals
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    EnrollmentError,
    digest,
    encode,
)
from ai_support.domain_budgets.source_tail_records import (
    SourceIdentity,
    SourceRequest,
    initial_reserve,
    source_key,
)
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition


def identity(operation="workspace-operation", action="archive"):
    scope = dict(
        tenant_id="tenant",
        principal_id="principal",
        operation="change_workspace_lifecycle",
        target="/v1/tenants/tenant/projects/project/workspaces/workspace/lifecycle",
        retry_key="workspace_retry_001",
    )
    return dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
        workspace_id="workspace",
        operation_id=operation,
        operation_kind="workspace_lifecycle",
        command=dict(
            action=action,
            expected_head_revision_id=None,
            expected_lifecycle_revision=0,
            active_work_disposition="reject_if_active",
        ),
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(encode(scope)),
    )


def admission(ident=None):
    return dict(
        identity=ident or identity(),
        transition="admit",
        before=None,
        after=dict(revision=1, phase="terminal", plan_sha256=None),
        operation_state="succeeded",
        blocking_codes=[],
        plan=None,
        source_before_sha256="f" * 64,
        source_after_sha256="e" * 64,
        changes=[witness("idempotency_requests")],
    )


@pytest.mark.parametrize("action", ["archive", "suspend"])
def test_terminal_workspace_identity_and_admission(action):
    ident = identity(action=action)
    request = admission(ident)
    assert SourceIdentity.from_record(ident).record == ident
    assert SourceRequest.from_record(request).record == request
    assert initial_reserve(ident, request["after"]) == dict(
        tail_rows=0, plan_rows=0, plan_bytes=0, refusal_bytes=0
    )
    assert source_key(ident) == encode(ident["operation_id"])


def test_identity_and_command_are_closed_without_fabricated_model_fields():
    value = identity()
    for name in value:
        changed = deepcopy(value)
        del changed[name]
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(changed)
    for name in (
        "configuration_id",
        "configuration_revision",
        "candidate_digest",
        "context_sha256",
        "principal_id",
        "extra",
    ):
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(value | {name: "invented"})
    for name in value["command"]:
        changed = deepcopy(value)
        del changed["command"][name]
        with pytest.raises(EnrollmentError):
            SourceIdentity.from_record(changed)


@pytest.mark.parametrize(
    "field,value",
    [
        ("action", "restore"),
        ("action", "delete"),
        ("active_work_disposition", "cancel_and_drain"),
        ("expected_lifecycle_revision", True),
        ("expected_lifecycle_revision", 0.0),
        ("expected_lifecycle_revision", -1),
        ("expected_lifecycle_revision", 2**53),
        ("expected_head_revision_id", ""),
        ("expected_head_revision_id", "bad\x00id"),
    ],
)
def test_command_refuses_unsupported_or_noncanonical_values(field, value):
    ident = identity()
    ident["command"][field] = value
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(ident)


@pytest.mark.parametrize("mutation", ["tenant", "target", "operation", "retry", "digest"])
def test_idempotency_scope_is_exact_and_bound(mutation):
    ident = identity()
    if mutation == "digest":
        ident["idempotency_scope_sha256"] = "0" * 64
    else:
        name = {"tenant": "tenant_id", "retry": "retry_key"}.get(mutation, mutation)
        ident["idempotency_scope"][name] = "other"
        ident["idempotency_scope_sha256"] = digest(encode(ident["idempotency_scope"]))
    with pytest.raises(EnrollmentError):
        SourceIdentity.from_record(ident)


@pytest.mark.parametrize(
    "mutation",
    [
        "plan",
        "refuse",
        "state",
        "phase",
        "revision",
        "blocking",
        "before",
        "extra_row",
        "updated_row",
        "foreign_row",
    ],
)
def test_only_one_terminal_admit_and_one_new_idempotency_row(mutation):
    value = admission()
    if mutation in ("plan", "refuse"):
        value["transition"] = mutation
    elif mutation == "state":
        value["operation_state"] = "accepted"
    elif mutation in ("phase", "revision"):
        value["after"][mutation] = "admitted" if mutation == "phase" else 2
    elif mutation == "blocking":
        value["blocking_codes"] = ["qualification_unavailable"]
    elif mutation == "before":
        value["before"] = deepcopy(value["after"])
    elif mutation == "extra_row":
        value["changes"].append(witness("project_model_operations"))
    elif mutation == "updated_row":
        value["changes"][0]["before"] = dict(sha256="a" * 64, bytes=1)
    else:
        value["changes"] = [witness("project_model_operations")]
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(value)


@pytest.mark.parametrize("workspace_first", [False, True])
def test_operation_identity_collision_cannot_alias_model_history(workspace_first):
    h = history()
    workspace = admission()
    model = model_admission(
        model_identity(operation=workspace["identity"]["operation_id"], kind="validate")
    )
    first, second = (workspace, model) if workspace_first else (model, workspace)
    source_step(h, first)
    before = (h.plan.head, list(h.tails))
    with pytest.raises(EnrollmentError):
        source_step(h, second)
    assert (h.plan.head, h.tails) == before


@pytest.mark.parametrize("action", ["archive", "suspend"])
@pytest.mark.parametrize("grant_first", [False, True])
def test_same_operation_model_claim_refuses_workspace_source_without_changing_history(
    action, grant_first
):
    from tests.unit.test_c10_tail_records import identity as grant_identity

    from ai_support.domain_budgets.c10_tail_records import grant_key
    from ai_support.domain_budgets.c10_tail_transitions import plan_c10_transition

    h = history()
    workspace = admission(identity(action=action))
    grant = grant_identity()
    grant["operation_id"] = workspace["identity"]["operation_id"]
    if not grant_first:
        source_step(h, workspace)
    h.transition("bind", grant)
    h.transition("hold", grant)
    if grant_first:
        source_step(h, workspace)
    before = h.plan.head, tuple(h.tails), tuple(h.operations), dict(h.latest)
    with pytest.raises(EnrollmentError, match="^domain_enrollment_conflict$"):
        plan_c10_transition(
            authority=h.authority,
            head=h.plan.head,
            tail_anchor=h.tails[-1],
            request=h.request("claim", grant),
            previous_grant_tail=h.latest[grant_key(grant)],
            operations=h.operations,
            tails=h.tails,
        )
    assert (h.plan.head, tuple(h.tails), tuple(h.operations), h.latest) == before
    h.validate()


@pytest.mark.parametrize("action", ["archive", "suspend"])
def test_workspace_source_keeps_distinct_model_plan_claim_valid(action):
    from tests.unit.test_c10_tail_records import identity as grant_identity

    from ai_support.domain_budgets.c10_tail_records import grant_key

    h = history()
    source_step(h, admission(identity(action=action)))
    workspace_tail = h.tails[-1]
    grant = grant_identity()
    h.transition("bind", grant)
    h.transition("hold", grant)
    h.transition("claim", grant)
    assert C10Tail(h.latest[grant_key(grant)]).record["body"]["request"]["after"]["state"] == (
        "claimed"
    )
    assert workspace_tail in h.tails and h.head["source_operation_count"] == 2
    h.validate()


def test_mixed_history_replay_is_identical_without_second_charge():
    h = history()
    source_step(h, model_admission(model_identity(operation="separate-model", kind="validate")))
    result = source_step(h, admission())
    retained = result.appended_tails[0]
    request = C10Tail(retained).record["body"]["request"]
    before = h.plan.head
    replay = plan_source_transition(
        authority=h.authority,
        head=before,
        tail_anchor=h.tails[-1],
        request=request,
        previous_source_tail=retained,
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=retained,
    )
    assert (
        replay.replay
        and replay.head == before
        and not replay.appended_tails
        and replay.receipt == result.receipt
    )
    h.validate()
    assert h.head["source_operation_count"] == 2


def test_stale_source_head_and_changed_replay_refuse():
    h = history()
    value = admission()
    result = source_step(h, value)
    retained = result.appended_tails[0]
    value = C10Tail(retained).record["body"]["request"]
    for mutation in ("stale", "changed"):
        changed = deepcopy(value)
        changed["source_before_sha256" if mutation == "stale" else "source_after_sha256"] = "0" * 64
        with pytest.raises(EnrollmentError):
            plan_source_transition(
                authority=h.authority,
                head=h.plan.head,
                tail_anchor=h.tails[-1],
                request=changed,
                previous_source_tail=retained,
                operations=h.operations,
                tails=h.tails,
                retained_transition_tail=retained if mutation == "changed" else None,
            )


@pytest.mark.parametrize("dimension", ["rows", "bytes"])
@pytest.mark.parametrize("above", [False, True])
def test_terminal_admission_accounts_exact_capacity_and_one_above(dimension, above):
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


def test_encoded_workspace_path_is_unique():
    value = identity()
    value["workspace_id"] = "a/b"
    value["idempotency_scope"]["target"] = (
        "/v1/tenants/tenant/projects/project/workspaces/" + quote("a/b", safe="") + "/lifecycle"
    )
    value["idempotency_scope_sha256"] = digest(encode(value["idempotency_scope"]))
    assert SourceIdentity.from_record(value).record == value


def original_data(action="archive"):
    """Synthetic row values exercise validation only, never transaction authority."""
    ident = identity(action=action)
    now = "2026-12-14T00:00:00+00:00"
    record = dict(
        tenant_id="tenant",
        application_project_id="project",
        operation_id=ident["operation_id"],
        kind="workspace_lifecycle",
        target_id="workspace",
        originating_operation_id="change_workspace_lifecycle",
        originating_principal_id="principal",
        state="succeeded",
        result_artifact_id=None,
        reason_code=None,
        created_at=now,
        updated_at=now,
    )
    state = "archived" if action == "archive" else "suspended"
    row = dict(
        tenant_id="tenant",
        application_project_id="project",
        cloud_workspace_id="workspace",
        principal_id="principal",
        operation_id=ident["operation_id"],
        operation_record=record,
        target_state=state,
        workspace_record=dict(
            tenant_id="tenant",
            application_project_id="project",
            cloud_workspace_id="workspace",
            name="Fixture data",
            owner_principal_id="principal",
            visibility="private",
            state=state,
            head_revision_id=None,
            capability_selection_revision=1,
            created_at=now,
            accepted_specification_head=None,
            lifecycle_revision=1,
        ),
    )
    scope = ident["idempotency_scope"]
    receipt = (
        digest(
            encode(
                dict(operation=scope["operation"], target=scope["target"], body=ident["command"])
            )
        ),
        202,
        record,
        "/v1/tenants/tenant/projects/project/work-operations/workspace-operation",
    )
    event = dict(
        event_id=ident["operation_id"],
        tenant_id="tenant",
        actor_id="principal",
        operation="change_workspace_lifecycle",
        outcome="succeeded",
        resource_id="workspace",
        revision=1,
        occurred_at=now,
        changed_permissions=[],
    )
    metadata = dict(application_project_id="project")
    return ident, row, receipt, (event, metadata), (event | metadata,)


@pytest.mark.parametrize("action", ["archive", "suspend"])
def test_original_row_data_requires_independent_receipt_audit_and_outbox(action):
    from ai_support.deployment_control.workspace_lifecycle_originals import _check_originals

    values = original_data(action)
    assert _check_originals(*values) == values[1]["operation_record"]


@pytest.mark.parametrize(
    "mutation",
    [
        "missing",
        "principal",
        "workspace",
        "kind",
        "state",
        "revision",
        "head",
        "digest",
        "status",
        "body",
        "location",
        "audit_missing",
        "audit_actor",
        "metadata",
        "outbox_missing",
        "outbox_event",
    ],
)
def test_forged_original_data_and_receipt_correspondence_refuse(mutation):
    from ai_support.deployment_control.workspace_lifecycle_originals import _check_originals

    ident, row, receipt, audit, outbox = deepcopy(original_data())
    if mutation == "missing":
        row = None
    elif mutation == "principal":
        row["principal_id"] = "other"
    elif mutation == "workspace":
        row["cloud_workspace_id"] = "other"
    elif mutation == "kind":
        row["operation_record"]["kind"] = "workspace_export"
    elif mutation in ("state", "revision", "head"):
        field = {"state": "state", "revision": "lifecycle_revision", "head": "head_revision_id"}[
            mutation
        ]
        row["workspace_record"][field] = {"state": "suspended", "revision": 2, "head": "other"}[
            mutation
        ]
    elif mutation in ("digest", "status", "body", "location"):
        index = {"digest": 0, "status": 1, "body": 2, "location": 3}[mutation]
        receipt = list(receipt)
        receipt[index] = {
            "digest": "0" * 64,
            "status": 200,
            "body": row["operation_record"] | {"operation_id": "other"},
            "location": "/other",
        }[mutation]
        receipt = tuple(receipt)
    elif mutation == "audit_missing":
        audit = None
    elif mutation == "audit_actor":
        audit[0]["actor_id"] = "other"
    elif mutation == "metadata":
        audit[1]["application_project_id"] = "other"
    elif mutation == "outbox_missing":
        outbox = None
    else:
        outbox[0]["event_id"] = "other"
    with pytest.raises(ValueError):
        _check_originals(ident, row, receipt, audit, outbox)


def test_detached_owner_cannot_reach_sql_or_confer_authority():
    from types import SimpleNamespace

    from ai_support.deployment_control.workspace_lifecycle_originals import _workspace_originals

    with pytest.raises(EnrollmentError):
        _workspace_originals(SimpleNamespace(), object(), admission(), ())


@pytest.mark.parametrize("extra", [False, True])
def test_physical_thirty_source_projection_allows_only_receipt_insertion(extra):
    from tests.unit.test_c10_source_delta import capture, row

    from ai_support.deployment_control import c10_source_delta as delta
    from ai_support.deployment_control.c10_source_footprint import _NAMES

    before = capture(dict.fromkeys(_NAMES, ()))
    tables = dict.fromkeys(_NAMES, ())
    scope = identity()["idempotency_scope"]
    key = [
        {"value": scope[name]}
        for name in ("tenant_id", "principal_id", "operation", "target", "retry_key")
    ]
    tables["aep.idempotency_requests"] = [row(key, "retained receipt", 200)]
    if extra:
        tables["aep.project_model_operations"] = [row("unrelated", "content", 20)]
    after = capture(tables)
    request = admission() | dict(
        source_before_sha256=before.source_sha256,
        source_after_sha256=after.source_sha256,
        changes=delta._source_witnesses(delta._physical_changes(before, after)),
    )
    if extra:
        with pytest.raises(EnrollmentError):
            SourceRequest.from_record(request)
    else:
        assert SourceRequest.from_record(request).record == request
