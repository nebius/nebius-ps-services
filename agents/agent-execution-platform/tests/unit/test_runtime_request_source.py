"""Detached runtime request originals/history; no enrollment or SQL authority."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from tests.unit.test_source_tail_records import admission as probe_admission
from tests.unit.test_source_tail_records import identity as probe_identity
from tests.unit.test_source_tail_records import witness
from tests.unit.test_source_tail_transitions import history, source_step

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import runtime_request_originals as originals
from ai_support.deployment_control.runtime_request_admission import _retained
from ai_support.domain_budgets.c10_tail_records import capacity_totals
from ai_support.domain_budgets.enrollment_records import (
    MAX_BYTES,
    MAX_ROWS,
    EnrollmentError,
    digest,
)
from ai_support.domain_budgets.runtime_request_source_records import (
    IDENTITY_FIELDS,
    location,
    target,
)
from ai_support.domain_budgets.source_tail_records import (
    SourceIdentity,
    SourceRequest,
    changes_growth,
    initial_reserve,
)
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition
from ai_support.human_access_catalog import capture_current_catalog


def material():
    scope = dict(
        tenant_id="tenant",
        principal_id="principal",
        operation="create_access_project",
        target=target("tenant"),
        retry_key="runtime_request_retry",
    )
    command = dict(display_name="Created project")
    identity = dict(
        deployment_id="deployment",
        environment_id="environment",
        tenant_id="tenant",
        application_project_id="project",
        operation_kind="runtime_request",
        command=command,
        idempotency_scope=scope,
        idempotency_scope_sha256=digest(canonical_json(scope)),
        request_sha256=digest(
            canonical_json(dict(operation=scope["operation"], target=scope["target"], body=command))
        ),
        provisioning_receipt_id="receipt",
        creation_event_id="creation-event",
    )
    identity["operation_id"] = "runtime-request:" + identity["idempotency_scope_sha256"]
    response = dict(
        tenant_id="tenant",
        application_project_id="project",
        receipt_id="receipt",
        request_digest=identity["request_sha256"],
        requester_id="principal",
        expected_project_revision=1,
        expected_authorization_revision=1,
        state="accepted",
        bootstrap_assignment_ids=["assignment1", "assignment2"],
        blocking_codes=[],
        operation="create",
    )
    roles = {row["role_id"]: row for row in strict_json(capture_current_catalog())["builtin_roles"]}
    event = dict(
        event_id="creation-event",
        tenant_id="tenant",
        actor_id="principal",
        operation="create_access_project",
        outcome="succeeded",
        resource_id="project",
        revision=1,
        occurred_at="2030-01-01T00:00:00Z",
        changed_permissions=sorted(
            set(roles["project-administrator"]["permissions"]) | set(roles["user"]["permissions"])
        ),
    )
    metadata = dict(
        application_project_id="project",
        previous_authorization_revision=0,
        authorization_revision=1,
        previous_tenant_authorization_revision=7,
        tenant_authorization_revision=8,
        affected_user_ids=["principal"],
    )
    rows = dict(
        receipt=[identity["request_sha256"], 202, response, location(identity)],
        project=dict(
            tenant_id="tenant",
            application_project_id="project",
            display_name=command["display_name"],
            status="provisioning",
            revision=1,
            authorization_revision=1,
            creation_receipt_id="receipt",
            execution_binding_id=None,
            blocking_codes=[],
        ),
        provisioning=deepcopy(response),
        audit=[event, metadata],
        outbox=[event | metadata],
        tenant_revision=8,
        groups=[["group", "Project administrators", 1]],
        memberships=[["group", "principal", 1]],
        membership_revisions=[["group", "principal", 1]],
        assignments=[
            ["assignment1", "group", "project-administrator", 1],
            ["assignment2", "group", "user", 1],
        ],
    )
    return identity, rows


def admission():
    return dict(
        identity=material()[0],
        transition="admit",
        before=None,
        after=dict(revision=1, phase="terminal", plan_sha256=None),
        operation_state="accepted",
        blocking_codes=[],
        plan=None,
        source_before_sha256="a" * 64,
        source_after_sha256="b" * 64,
        changes=[witness("idempotency_requests", size=75)],
    )


def test_terminal_admission_preserves_accepted_receipt_and_only_receipt_charge():
    value = SourceRequest.from_record(admission()).record
    assert value["operation_state"] == "accepted"
    assert changes_growth(value["changes"]) == (1, 75)
    assert initial_reserve(value["identity"], value["after"]) == dict(
        tail_rows=0, plan_rows=0, plan_bytes=0, refusal_bytes=0
    )
    identity, rows = material()
    assert (
        originals._check_originals(identity, rows, first=True, tenant_before=7)
        == rows["receipt"][2]
    )


@pytest.mark.parametrize("field", IDENTITY_FIELDS)
def test_every_identity_member_is_required(field):
    identity = material()[0]
    identity.pop(field)
    with pytest.raises(ValueError):
        SourceIdentity.from_record(identity)


@pytest.mark.parametrize(
    "fault", ("operation", "prefix", "extra", "command", "target", "scope", "digest", "retry")
)
def test_runtime_family_cannot_smuggle_alternate_operations_or_scope(fault):
    identity = material()[0]
    if fault == "operation":
        identity["operation_kind"] = "probe"
    elif fault == "prefix":
        identity["operation_id"] = "model-draft:" + identity["idempotency_scope_sha256"]
    elif fault == "extra":
        identity["connection"] = "supplied"
    elif fault == "command":
        identity["command"]["authority"] = True
    elif fault == "target":
        identity["idempotency_scope"]["target"] += "/other"
    elif fault == "scope":
        identity["idempotency_scope"]["tenant_id"] = "foreign"
    elif fault == "digest":
        identity["request_sha256"] = "c" * 64
    else:
        identity["idempotency_scope"]["retry_key"] = "short"
    with pytest.raises(ValueError):
        SourceIdentity.from_record(identity)


@pytest.mark.parametrize(
    "fault", ("extra-row", "update", "zero-bytes", "plan", "state", "phase", "before")
)
def test_only_the_matching_new_receipt_can_be_charged(fault):
    value = admission()
    if fault == "extra-row":
        value["changes"].append(witness("project_model_operations"))
    elif fault == "update":
        value["changes"][0]["before"] = dict(sha256="c" * 64, bytes=1)
    elif fault == "zero-bytes":
        value["changes"][0]["after"]["bytes"] = 0
    elif fault == "plan":
        value["transition"] = "plan"
    elif fault == "state":
        value["operation_state"] = "succeeded"
    elif fault == "phase":
        value["after"]["phase"] = "admitted"
    else:
        value["before"] = value["after"]
    with pytest.raises(ValueError):
        SourceRequest.from_record(value)


@pytest.mark.parametrize(
    "fault",
    (
        "membership-missing",
        "membership-wrong",
        "membership-bool",
        "member-foreign",
        "tenant-missing-increment",
        "tenant-double-increment",
        "tenant-before",
        "audit-before",
        "audit-after",
        "audit-bool",
        "outbox-bool",
        "audit-project",
        "audit-user",
        "outbox",
        "receipt",
        "project",
        "provisioning",
        "group",
        "assignment",
    ),
)
def test_first_creation_requires_all_effects_and_exact_fence_correspondence(fault):
    identity, rows = material()
    if fault == "membership-missing":
        rows["membership_revisions"] = []
    elif fault == "membership-wrong":
        rows["membership_revisions"][0][2] = 2
    elif fault == "membership-bool":
        rows["membership_revisions"][0][2] = True
    elif fault == "member-foreign":
        rows["memberships"][0][1] = "foreign"
    elif fault == "tenant-missing-increment":
        rows["tenant_revision"] = 7
    elif fault == "tenant-double-increment":
        rows["tenant_revision"] = 9
    elif fault == "tenant-before":
        rows["audit"][1]["previous_tenant_authorization_revision"] = 6
    elif fault == "audit-before":
        rows["audit"][1]["previous_authorization_revision"] = 1
    elif fault == "audit-after":
        rows["audit"][1]["authorization_revision"] = 2
    elif fault == "audit-bool":
        rows["audit"][1]["authorization_revision"] = True
        rows["outbox"][0]["authorization_revision"] = True
    elif fault == "outbox-bool":
        rows["outbox"][0]["revision"] = True
    elif fault == "audit-project":
        rows["audit"][1]["application_project_id"] = "foreign"
    elif fault == "audit-user":
        rows["audit"][1]["affected_user_ids"] = ["foreign"]
    elif fault == "outbox":
        rows["outbox"][0]["tenant_authorization_revision"] = 9
    elif fault == "receipt":
        rows["receipt"][3] = "/wrong"
    elif fault == "project":
        rows["project"]["creation_receipt_id"] = "wrong"
    elif fault == "provisioning":
        rows["provisioning"]["requester_id"] = "wrong"
    elif fault == "group":
        rows["groups"] = []
    else:
        rows["assignments"][1][2] = "wrong"
    with pytest.raises(ValueError):
        originals._check_originals(identity, rows, first=True, tenant_before=7)


def test_historical_replay_ignores_legitimate_mutable_state_without_restoring_it():
    identity, rows = material()
    rows["project"].update(
        status="active", revision=4, authorization_revision=9, display_name="Renamed"
    )
    rows["provisioning"]["state"] = "active"
    rows["memberships"], rows["membership_revisions"], rows["assignments"], rows["groups"] = (
        [],
        [],
        [],
        [],
    )
    rows["tenant_revision"] = 30
    frozen = deepcopy(rows)
    assert originals._check_originals(identity, rows) == rows["receipt"][2]
    assert rows == frozen


def changed_catalog(monkeypatch):
    catalog = strict_json(capture_current_catalog())
    role = next(
        row for row in catalog["builtin_roles"] if row["role_id"] == "project-administrator"
    )
    role["permissions"] = []
    monkeypatch.setattr(originals, "capture_current_catalog", lambda: canonical_json(catalog))


def test_historical_replay_authenticates_retained_permissions_after_catalog_change(monkeypatch):
    identity, rows = material()
    assert (
        originals._check_originals(identity, rows, first=True, tenant_before=7)
        == rows["receipt"][2]
    )
    frozen = deepcopy(rows)
    changed_catalog(monkeypatch)
    assert originals._check_originals(identity, rows) == rows["receipt"][2]
    assert rows == frozen


def test_first_creation_still_requires_creation_permission_inputs(monkeypatch):
    identity, rows = material()
    changed_catalog(monkeypatch)
    with pytest.raises(ValueError, match="audit_originals"):
        originals._check_originals(identity, rows, first=True, tenant_before=7)


@pytest.mark.parametrize("fault", ("audit", "outbox"))
def test_historical_catalog_change_never_waives_audit_outbox_correspondence(monkeypatch, fault):
    identity, rows = material()
    changed_catalog(monkeypatch)
    if fault == "audit":
        rows["audit"][0]["changed_permissions"] = []
    else:
        rows["outbox"][0]["changed_permissions"] = []
    with pytest.raises(ValueError, match="audit_originals"):
        originals._check_originals(identity, rows)


@pytest.mark.parametrize("first", (False, True))
@pytest.mark.parametrize(
    "field",
    (
        "project.revision",
        "project.authorization_revision",
        "receipt.expected_project_revision",
        "receipt.expected_authorization_revision",
        "provisioning.expected_project_revision",
        "provisioning.expected_authorization_revision",
        "audit.revision",
        "audit.previous_authorization_revision",
        "audit.authorization_revision",
        "audit.previous_tenant_authorization_revision",
        "audit.tenant_authorization_revision",
        "outbox.revision",
        "outbox.previous_authorization_revision",
        "outbox.authorization_revision",
        "outbox.previous_tenant_authorization_revision",
        "outbox.tenant_authorization_revision",
    ),
)
def test_every_json_original_revision_rejects_integral_float(first, field):
    identity, rows = material()
    kind, name = field.split(".")
    record = (
        rows["receipt"][2]
        if kind == "receipt"
        else rows["audit"][0 if name == "revision" else 1]
        if kind == "audit"
        else rows["outbox"][0]
        if kind == "outbox"
        else rows[kind]
    )
    record[name] = float(record[name])
    # Preserve paired semantic equality so only the numeric type is wrong.
    if kind == "audit":
        rows["outbox"][0][name] = record[name]
    if kind == "receipt":
        rows["provisioning"][name] = record[name]
    with pytest.raises(ValueError):
        originals._check_originals(identity, rows, first=first, tenant_before=7)


@pytest.mark.parametrize("first", ("runtime", "probe"))
def test_cross_family_collision_is_rejected_in_both_arrival_orders(first):
    request = admission()
    other = probe_admission(probe_identity(request["identity"]["operation_id"]))
    h = history()
    source_step(h, request if first == "runtime" else other)
    with pytest.raises(EnrollmentError):
        source_step(h, other if first == "runtime" else request)


def test_history_replay_uses_original_tail_without_new_charge():
    h = history()
    plan = source_step(h, admission())
    identity = admission()["identity"]
    retained = _retained(
        SimpleNamespace(tails=h.tails), identity["idempotency_scope"], identity["request_sha256"]
    )
    assert retained is not None
    repeated = plan_source_transition(
        authority=h.authority,
        head=h.plan.head,
        tail_anchor=h.tails[-1],
        request=retained[1],
        previous_source_tail=None,
        operations=h.operations,
        tails=h.tails,
        retained_transition_tail=retained[0],
    )
    assert repeated.replay and repeated.head == plan.head and repeated.appended_tails == ()
    assert capacity_totals(h.head)[0] <= MAX_ROWS and capacity_totals(h.head)[1] <= MAX_BYTES


@pytest.mark.parametrize("size", (0, MAX_BYTES + 1))
def test_physical_byte_bounds_are_not_widened(size):
    request = admission()
    request["changes"][0]["after"]["bytes"] = size
    with pytest.raises(EnrollmentError):
        SourceRequest.from_record(request)


@pytest.mark.parametrize("metric,limit", (("rows", MAX_ROWS), ("bytes", MAX_BYTES)))
@pytest.mark.parametrize("above", (False, True))
def test_terminal_admission_exact_capacity_boundary_preserves_closing_reserve(metric, limit, above):
    from tests.unit.test_c10_tail_transitions import History

    reference = History()
    before = capacity_totals(reference.head)
    source_step(reference, admission())
    delta = tuple(
        new - old for new, old in zip(capacity_totals(reference.head), before, strict=True)
    )
    index = 0 if metric == "rows" else 1
    source = dict(sha256="f" * 64, rows=10, bytes=1000)
    source[metric] += limit - before[index] - delta[index] + int(above)
    actual = History(source=source)
    original = actual.plan.head
    if above:
        with pytest.raises(EnrollmentError, match="capacity"):
            source_step(actual, admission())
        assert actual.plan.head == original
    else:
        source_step(actual, admission())
        assert capacity_totals(actual.head)[index] == limit
        assert actual.head["reserves"]["close_rows"] == 2
        actual.close()
        actual.validate()


@pytest.mark.parametrize("fault", ("extra-census", "receipt-update", "deletion", "foreign-key"))
def test_actual_physical_difference_refuses_extra_or_wrong_receipt_changes(monkeypatch, fault):
    from ai_support.deployment_control import runtime_request_admission as runtime
    from ai_support.deployment_control.c10_source_delta import _PhysicalChange

    identity = material()[0]
    scope = identity["idempotency_scope"]
    key = canonical_json(
        [
            dict(value=scope[name])
            for name in ("tenant_id", "principal_id", "operation", "target", "retry_key")
        ]
    )
    receipt = (key, "a" * 64, 75)
    old_rows = (("aep.idempotency_requests", ()), ("aep.project_model_operations", ()))
    new_rows = (("aep.idempotency_requests", (receipt,)), ("aep.project_model_operations", ()))
    if fault == "extra-census":
        new_rows = (
            new_rows[0],
            ("aep.project_model_operations", ((canonical_json([]), "b" * 64, 1),)),
        )
    elif fault == "receipt-update":
        old_rows = (("aep.idempotency_requests", ((key, "c" * 64, 2),)), old_rows[1])
    elif fault == "deletion":
        old_rows, new_rows = new_rows, old_rows
    else:
        monkeypatch.setattr(originals, "_assert_current", lambda *args: None)
        owner = SimpleNamespace(
            _lineage=SimpleNamespace(
                payload_raw=canonical_json(
                    dict(
                        origin=dict(
                            identity=dict(deployment_id="deployment", environment_id="environment")
                        )
                    )
                )
            )
        )
        monkeypatch.setattr(
            originals,
            "_read_originals",
            lambda *args: pytest.fail("foreign receipt reached original reads"),
        )
        wrong = canonical_json([dict(value="foreign") for _ in scope])
        with pytest.raises(EnrollmentError, match="foreign_row"):
            originals._runtime_request_originals(
                owner,
                object(),
                admission(),
                (_PhysicalChange("idempotency_requests", wrong, None, ("a" * 64, 75)),),
            )
        return
    h = history()
    before = SimpleNamespace(rows=old_rows, source_sha256=h.head["source_sha256"])
    after = SimpleNamespace(rows=new_rows, source_sha256="c" * 64)
    change = SimpleNamespace(
        before=before,
        stored=SimpleNamespace(head=h.plan.head, tails=h.tails, operations=h.operations),
        authority=SimpleNamespace(record=h.authority),
    )
    with pytest.raises(EnrollmentError):
        runtime._plan(change, identity, after, None)
