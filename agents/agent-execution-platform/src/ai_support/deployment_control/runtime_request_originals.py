"""Creation-effect originals and historical receipt joins, never supplied authority."""

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain_budgets.enrollment_records import natural, require
from ai_support.domain_budgets.runtime_request_source_records import (
    OPERATION,
    SCOPE_FIELDS,
    check_identity,
    check_terminal_admission,
    location,
)
from ai_support.human_access_catalog import capture_current_catalog

from .c10_source_guard import _assert_current

MAX_ORIGINAL_BYTES = 1024 * 1024


def _permissions():
    roles = {row["role_id"]: row for row in strict_json(capture_current_catalog())["builtin_roles"]}
    return sorted(
        set(roles["project-administrator"]["permissions"]) | set(roles["user"]["permissions"])
    )


def _check_originals(identity, rows, *, first=False, tenant_before=None):
    """Pure data validation; first admission additionally checks actual new effects."""
    check_identity(identity)
    require(
        type(first) is bool and len(canonical_json(rows)) <= MAX_ORIGINAL_BYTES,
        "runtime_request_originals",
    )
    tenant, project, person = (
        identity["tenant_id"],
        identity["application_project_id"],
        identity["idempotency_scope"]["principal_id"],
    )
    receipt = rows["receipt"]
    require(
        receipt is not None
        and receipt[0] == identity["request_sha256"]
        and type(receipt[1]) is int
        and receipt[1] == 202
        and receipt[3] == location(identity),
        "runtime_request_receipt_originals",
    )
    response = receipt[2]
    registry = ContractRegistry()
    registry.validate("ProjectProvisioningReceipt", response)
    for name in ("expected_project_revision", "expected_authorization_revision"):
        natural(response[name])
    expected = dict(
        tenant_id=tenant,
        application_project_id=project,
        receipt_id=identity["provisioning_receipt_id"],
        request_digest=identity["request_sha256"],
        requester_id=person,
        expected_project_revision=1,
        expected_authorization_revision=1,
        state="accepted",
        bootstrap_assignment_ids=response["bootstrap_assignment_ids"],
        blocking_codes=[],
        operation="create",
    )
    require(
        response == expected and len(set(response["bootstrap_assignment_ids"])) == 2,
        "runtime_request_receipt_originals",
    )
    actual_project, provisioning = rows["project"], rows["provisioning"]
    require(
        actual_project is not None and provisioning is not None,
        "runtime_request_creation_originals",
    )
    registry.validate("AccessProject", actual_project)
    registry.validate("ProjectProvisioningReceipt", provisioning)
    for name in ("revision", "authorization_revision"):
        natural(actual_project[name])
    for name in ("expected_project_revision", "expected_authorization_revision"):
        natural(provisioning[name])
    require(
        all(
            actual_project[name] == expected[name]
            for name in ("tenant_id", "application_project_id")
        )
        and actual_project["creation_receipt_id"] == identity["provisioning_receipt_id"]
        and all(
            provisioning[name] == expected[name]
            for name in expected
            if name not in ("state", "blocking_codes")
        ),
        "runtime_request_creation_originals",
    )
    audit, outbox = rows["audit"], rows["outbox"]
    require(audit is not None and outbox is not None, "runtime_request_audit_originals")
    event, metadata = audit
    registry.validate("AccessAuditEvent", event)
    natural(event["revision"])
    require(
        event
        == dict(
            event_id=identity["creation_event_id"],
            tenant_id=tenant,
            actor_id=person,
            operation=OPERATION,
            outcome="succeeded",
            resource_id=project,
            revision=1,
            occurred_at=event["occurred_at"],
            # First admission checks creation inputs. Historical audit/outbox
            # originals retain their own permissions across catalog evolution;
            # the admission owner reauthorizes the caller independently.
            changed_permissions=_permissions() if first else event["changed_permissions"],
        ),
        "runtime_request_audit_originals",
    )
    before, after = (
        metadata["previous_tenant_authorization_revision"],
        metadata["tenant_authorization_revision"],
    )
    natural(before)
    natural(after)
    natural(metadata["previous_authorization_revision"])
    natural(metadata["authorization_revision"])
    require(len(outbox) == 1 and type(outbox[0]) is dict, "runtime_request_audit_originals")
    for name in (
        "revision",
        "previous_authorization_revision",
        "authorization_revision",
        "previous_tenant_authorization_revision",
        "tenant_authorization_revision",
    ):
        natural(outbox[0][name])
    require(
        after == before + 1
        and metadata
        == dict(
            application_project_id=project,
            previous_authorization_revision=0,
            authorization_revision=1,
            previous_tenant_authorization_revision=before,
            tenant_authorization_revision=after,
            affected_user_ids=[person],
        )
        and canonical_json(outbox) == canonical_json([event | metadata]),
        "runtime_request_audit_originals",
    )
    if first:
        natural(tenant_before)
        natural(rows["tenant_revision"])
        require(
            before == tenant_before and rows["tenant_revision"] == after,
            "runtime_request_tenant_fence",
        )
        require(
            actual_project
            == dict(
                tenant_id=tenant,
                application_project_id=project,
                display_name=identity["command"]["display_name"],
                status="provisioning",
                revision=1,
                authorization_revision=1,
                creation_receipt_id=identity["provisioning_receipt_id"],
                execution_binding_id=None,
                blocking_codes=[],
            )
            and provisioning == expected,
            "runtime_request_creation_originals",
        )
        groups = rows["groups"]
        require(
            all(
                type(row[-1]) is int and row[-1] == 1
                for name in ("groups", "memberships", "membership_revisions", "assignments")
                for row in rows[name]
            ),
            "runtime_request_membership_originals",
        )
        require(
            len(groups) == 1 and groups[0][1:] == ["Project administrators", 1],
            "runtime_request_bootstrap_originals",
        )
        group = groups[0][0]
        require(
            rows["memberships"] == [[group, person, 1]]
            and rows["membership_revisions"] == [[group, person, 1]],
            "runtime_request_membership_originals",
        )
        assignments = sorted(
            [
                [assignment, group, role, 1]
                for assignment, role in zip(
                    response["bootstrap_assignment_ids"],
                    ("project-administrator", "user"),
                    strict=True,
                )
            ]
        )
        require(rows["assignments"] == assignments, "runtime_request_bootstrap_originals")
    return response


def _read_originals(connection, identity, *, first=False, tenant_before=None):
    check_identity(identity)
    tenant, project = identity["tenant_id"], identity["application_project_id"]
    connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))

    def one(statement, args):
        row = connection.execute(statement, args).fetchone()
        require(row is not None and row[0] is not None, "runtime_request_creation_originals")
        return row[0]

    def record(table, extra, args):
        # Table/extra strings below are fixed internal source constants.
        return one(
            "SELECT CASE WHEN octet_length(convert_to(record::text,'UTF8'))<=%s THEN record ELSE NULL END FROM aep."
            + table
            + " WHERE tenant_id=%s AND application_project_id=%s"
            + extra,
            (MAX_ORIGINAL_BYTES, tenant, project, *args),
        )

    receipt = connection.execute(
        "SELECT request_digest,status,CASE WHEN octet_length(convert_to(response::text,'UTF8'))<=%s "
        "THEN response ELSE NULL END,location FROM aep.idempotency_requests "
        "WHERE tenant_id=%s AND principal_id=%s AND operation=%s AND target=%s AND retry_key=%s",
        (MAX_ORIGINAL_BYTES, *(identity["idempotency_scope"][key] for key in SCOPE_FIELDS)),
    ).fetchone()
    audit = connection.execute(
        "SELECT CASE WHEN octet_length(convert_to(record::text,'UTF8'))<=%s THEN record ELSE NULL END,"
        "CASE WHEN octet_length(convert_to(metadata::text,'UTF8'))<=%s THEN metadata ELSE NULL END "
        "FROM aep.access_audit WHERE tenant_id=%s AND application_project_id=%s AND event_id=%s",
        (MAX_ORIGINAL_BYTES, MAX_ORIGINAL_BYTES, tenant, project, identity["creation_event_id"]),
    ).fetchone()
    outbox = connection.execute(
        "SELECT CASE WHEN octet_length(convert_to(record::text,'UTF8'))<=%s THEN record ELSE NULL END "
        "FROM aep.access_outbox WHERE tenant_id=%s AND application_project_id=%s AND event_id=%s",
        (MAX_ORIGINAL_BYTES, tenant, project, identity["creation_event_id"]),
    ).fetchone()
    rows = dict(
        receipt=list(receipt) if receipt else None,
        project=record("access_projects", "", ()),
        provisioning=record(
            "project_provisioning_receipts",
            " AND receipt_id=%s",
            (identity["provisioning_receipt_id"],),
        ),
        audit=list(audit) if audit else None,
        outbox=list(outbox) if outbox else None,
    )
    if first:
        rows["tenant_revision"] = one(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s", (tenant,)
        )
        for name, statement in (
            (
                "groups",
                "SELECT group_id,name,revision FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s ORDER BY group_id LIMIT 3",
            ),
            (
                "memberships",
                "SELECT m.group_id,m.user_id,m.revision FROM aep.group_memberships m JOIN aep.groups g USING(tenant_id,group_id) WHERE m.tenant_id=%s AND g.application_project_id=%s ORDER BY m.group_id,m.user_id LIMIT 3",
            ),
            (
                "membership_revisions",
                "SELECT group_id,user_id,revision FROM aep.access_membership_revisions WHERE tenant_id=%s AND application_project_id=%s ORDER BY group_id,user_id LIMIT 3",
            ),
            (
                "assignments",
                "SELECT assignment_id,group_id,role_id,revision FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s ORDER BY assignment_id LIMIT 4",
            ),
        ):
            rows[name] = [
                list(row) for row in connection.execute(statement, (tenant, project)).fetchall()
            ]
    return _check_originals(identity, rows, first=first, tenant_before=tenant_before)


def _runtime_request_originals(owner, lease, request, changes):
    _assert_current(owner, lease)
    check_terminal_admission(request)
    identity = request["identity"]
    original = strict_json(owner._lineage.payload_raw)["origin"]["identity"]
    require(
        all(identity[key] == original[key] for key in ("deployment_id", "environment_id")),
        "runtime_request_source_scope",
    )
    require(
        len(changes) == 1
        and changes[0].relation == "idempotency_requests"
        and changes[0].before is None
        and tuple(cell["value"] for cell in strict_json(changes[0].key))
        == tuple(identity["idempotency_scope"][name] for name in SCOPE_FIELDS),
        "c10_source_foreign_row",
    )
    # The admission owner already checked creation-only mutable rows in this
    # transaction; retained creation evidence must still join at persistence.
    _read_originals(owner._opened_connection, identity)
    _assert_current(owner, lease)
