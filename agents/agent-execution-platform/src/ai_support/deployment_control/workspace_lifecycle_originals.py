"""Private workspace-original joins; positive data is never enrollment authority."""

from psycopg.rows import dict_row

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import digest, require
from ai_support.domain_budgets.workspace_lifecycle_source_records import (
    KIND,
    OPERATION,
    SCOPE_FIELDS,
    check_identity,
    check_terminal_admission,
    location,
)

from .c10_source_guard import _assert_current


def _check_originals(identity, row, receipt, audit, outbox):
    """Validate closed original data; this helper does not admit a transaction."""
    check_identity(identity)
    require(row is not None, "workspace_source_originals")
    scope = identity["idempotency_scope"]
    command = identity["command"]
    record, workspace = row["operation_record"], row["workspace_record"]
    registry = ContractRegistry()
    registry.validate("WorkOperation", record)
    registry.validate("CloudWorkspace", workspace)
    require(
        all(
            row[name] == identity[name]
            for name in ("tenant_id", "application_project_id", "operation_id")
        )
        and row["cloud_workspace_id"] == identity["workspace_id"]
        and row["principal_id"] == scope["principal_id"],
        "workspace_source_originals",
    )
    require(
        record
        == dict(
            tenant_id=identity["tenant_id"],
            application_project_id=identity["application_project_id"],
            operation_id=identity["operation_id"],
            kind=KIND,
            target_id=identity["workspace_id"],
            originating_operation_id=OPERATION,
            originating_principal_id=scope["principal_id"],
            state="succeeded",
            result_artifact_id=None,
            reason_code=None,
            created_at=record["created_at"],
            updated_at=record["created_at"],
        ),
        "workspace_source_originals",
    )
    state = {"archive": "archived", "suspend": "suspended"}[command["action"]]
    require(
        workspace["tenant_id"] == identity["tenant_id"]
        and workspace["application_project_id"] == identity["application_project_id"]
        and workspace["cloud_workspace_id"] == identity["workspace_id"]
        and workspace["owner_principal_id"] == scope["principal_id"]
        and row["target_state"] == workspace["state"] == state
        and type(workspace["lifecycle_revision"]) is int
        and workspace["lifecycle_revision"] == command["expected_lifecycle_revision"] + 1 == 1
        and workspace["head_revision_id"] == command["expected_head_revision_id"],
        "workspace_source_originals",
    )
    expected_digest = digest(
        canonical_json(dict(operation=scope["operation"], target=scope["target"], body=command))
    )
    require(
        receipt is not None and receipt == (expected_digest, 202, record, location(identity)),
        "workspace_source_receipt_originals",
    )
    event = dict(
        event_id=identity["operation_id"],
        tenant_id=identity["tenant_id"],
        actor_id=scope["principal_id"],
        operation=OPERATION,
        outcome="succeeded",
        resource_id=identity["workspace_id"],
        revision=1,
        occurred_at=record["created_at"],
        changed_permissions=[],
    )
    registry.validate("AccessAuditEvent", event)
    metadata = dict(application_project_id=identity["application_project_id"])
    require(
        audit == (event, metadata) and outbox == (event | metadata,),
        "workspace_source_audit_originals",
    )
    return record


def _read_originals(connection, identity):
    """Read actual rows only. The guarded caller owns transaction authorization."""
    check_identity(identity)
    with connection.cursor(row_factory=dict_row) as cursor:
        cursor.execute(
            "SELECT s.tenant_id,s.application_project_id,s.cloud_workspace_id,s.principal_id,"
            "s.operation_id,s.record AS operation_record,s.target_state,w.record AS workspace_record "
            "FROM aep.workspace_suspensions s JOIN aep.cloud_workspaces w "
            "USING(tenant_id,application_project_id,cloud_workspace_id) "
            "WHERE s.tenant_id=%s AND s.application_project_id=%s AND s.operation_id=%s FOR SHARE OF w",
            tuple(
                identity[name] for name in ("tenant_id", "application_project_id", "operation_id")
            ),
        )
        row = cursor.fetchone()
    receipt = connection.execute(
        "SELECT request_digest,status,response,location FROM aep.idempotency_requests "
        "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
        tuple(identity["idempotency_scope"][name] for name in SCOPE_FIELDS),
    ).fetchone()
    scope = tuple(
        identity[name] for name in ("tenant_id", "application_project_id", "operation_id")
    )
    audit = connection.execute(
        "SELECT record,metadata FROM aep.access_audit WHERE tenant_id=%s AND application_project_id=%s AND event_id=%s",
        scope,
    ).fetchone()
    outbox = connection.execute(
        "SELECT record FROM aep.access_outbox WHERE tenant_id=%s AND application_project_id=%s AND event_id=%s",
        scope,
    ).fetchone()
    return _check_originals(identity, row, receipt, audit, outbox)


def _workspace_originals(owner, lease, request, changes):
    """Authenticate current owner custody, physical attribution and actual originals."""
    _assert_current(owner, lease)
    identity = request["identity"]
    check_identity(identity)
    check_terminal_admission(request)
    original = strict_json(owner._lineage.payload_raw)["origin"]["identity"]
    require(
        all(identity[name] == original[name] for name in ("deployment_id", "environment_id")),
        "workspace_source_scope",
    )
    require(
        len(changes) == 1
        and changes[0].relation == "idempotency_requests"
        and changes[0].before is None,
        "c10_source_foreign_row",
    )
    require(
        tuple(cell["value"] for cell in strict_json(changes[0].key))
        == tuple(identity["idempotency_scope"][name] for name in SCOPE_FIELDS),
        "c10_source_foreign_row",
    )
    _read_originals(owner._opened_connection, identity)
    _assert_current(owner, lease)
