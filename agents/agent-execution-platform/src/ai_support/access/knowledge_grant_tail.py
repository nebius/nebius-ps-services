"""Private, read-only projection of the current journal event. No registration.

A caller still needs the guarded mutation transaction and a deferred final
check. Reconstructing a record here never authorizes a grant or an insert.
"""

import json
import re
from datetime import UTC, datetime

from ai_support.access.roles import PERMISSIONS, validate_custom
from ai_support.contracts import canonical_json
from ai_support.human_access_catalog import capture_current_catalog
from ai_support.knowledge.grant_admission_records import (
    TENANT_REVISION,
    _registry,
    digest,
    parse_delivery,
)
from ai_support.knowledge.grant_admission_sql import _disablement_delivery, _journal_originals


def _require(test):
    if not test:
        raise ValueError("knowledge_grant_journal")


def _one(db, sql, params):
    rows = db.execute(sql, params).fetchall()
    _require(len(rows) == 1)
    return rows[0]


def _membership(db, audit, project, user, removed):
    # No-denial alone cannot distinguish a new member from a missing denial.
    args = (audit["tenant_id"], audit["resource_id"], user)
    if project is not None:
        query = """SELECT r.revision,m.revision FROM aep.access_membership_revisions r
            LEFT JOIN aep.group_memberships m USING (tenant_id,group_id,user_id)
            WHERE r.tenant_id=%s AND r.group_id=%s AND r.user_id=%s
            AND r.application_project_id=%s LIMIT 2"""
        args += (project,)
    else:
        query = """SELECT r.revision,m.revision FROM aep.tenant_access_membership_revisions r
            LEFT JOIN aep.group_memberships m USING (tenant_id,group_id,user_id)
            WHERE r.tenant_id=%s AND r.group_id=%s AND r.user_id=%s LIMIT 2"""
    fence, member = _one(db, query, args)
    _require(type(fence) is int and fence == audit["revision"])
    _require(member is None if removed else type(member) is int and member == fence)
    return ("fence_principal", user) if removed else ("retain", None)


def _suspension(db, audit, metadata, project):
    _require(
        audit["resource_id"] == project
        and audit["changed_permissions"] == []
        and metadata["affected_user_ids"] == []
    )
    args = (
        audit["tenant_id"],
        project,
        audit["actor_id"],
        audit["revision"],
        metadata["authorization_revision"],
    )
    key, receipt = _one(
        db,
        """SELECT receipt_id,record FROM aep.project_provisioning_receipts
        WHERE tenant_id=%s AND application_project_id=%s AND record->>'requester_id'=%s
        AND record->>'operation'='suspend' AND record->>'state'='suspended'
        AND record->'expected_project_revision'=to_jsonb(%s::bigint)
        AND record->'expected_authorization_revision'=to_jsonb(%s::bigint) LIMIT 2""",
        args,
    )
    _registry().validate("ProjectProvisioningReceipt", receipt)
    _require(
        key == receipt["receipt_id"]
        and receipt["operation"] == "suspend"
        and receipt["state"] == "suspended"
        and receipt["blocking_codes"] == receipt["bootstrap_assignment_ids"] == []
    )
    _require(
        args
        == tuple(
            receipt[k]
            for k in (
                "tenant_id",
                "application_project_id",
                "requester_id",
                "expected_project_revision",
                "expected_authorization_revision",
            )
        )
    )
    raw = canonical_json(receipt)
    _require(len(raw) <= 16384)
    return key, digest(raw)


def _project_effect(db, audit, meta, project, removed):
    users = meta["affected_user_ids"]
    _require(type(project) is str and meta["application_project_id"] == project)
    _require(
        type(users) is list and all(type(u) is str for u in users) and sorted(set(users)) == users
    )
    _require(
        type(meta["previous_authorization_revision"]) is type(meta["authorization_revision"]) is int
        and meta["authorization_revision"] == meta["previous_authorization_revision"] + 1
    )
    op = audit["operation"]
    if op == "project_set_access_membership":
        _require(len(users) == 1)
        return _membership(db, audit, project, users[0], removed)
    if op in ("project_delete_accessgroup", "revoke_project_role_assignment"):
        _require(removed)
        return "fence_project", None
    if op == "change_project_lifecycle":
        _require(removed)
    else:
        _require(
            not removed
            and op
            in (
                "create_access_project",
                "project_create_accessgroup",
                "project_update_accessgroup",
                "create_project_role_assignment",
            )
        )
    return "retain", None


def _check_current_role(db, audit, meta, lost):
    """Compare the current event to its definition, including a deletion tombstone."""
    tenant, role = audit["tenant_id"], audit["resource_id"]
    revision, scope, deleted, record = _one(
        db,
        """SELECT revision,scope,deleted,record FROM aep.custom_access_roles
           WHERE tenant_id=%s AND role_id=%s LIMIT 2""",
        (tenant, role),
    )
    builtins = {r["role_id"] for r in json.loads(capture_current_catalog())["builtin_roles"]}
    validate_custom(_registry(), builtins, tenant, record)
    previous = meta["previous_role_revision"]
    prior_scope = meta["previous_role_scope"]
    created = audit["operation"] == "create_accessrole"
    _require(
        record["role_id"] == role
        and type(revision) is type(previous) is int
        and revision == audit["revision"] == record["revision"] == previous + 1
        and scope == record["scope"] == meta["role_scope"]
        and deleted is (audit["operation"] == "delete_accessrole")
        and (previous == 0) == created
    )
    changed = audit["changed_permissions"]
    _require(changed == sorted(set(changed)))
    permissions = set(record["permissions"])
    if created:
        _require(prior_scope is None and not lost and set(changed) == permissions)
        return
    _require(prior_scope in ("tenant", "project"))
    if deleted:
        # The tombstone preserves the last live definition.
        _require(scope == prior_scope and set(lost) == permissions)
        return
    # A claimed addition must exist now and a removal must be absent.
    additions = set(changed) - set(lost)
    _require(additions <= permissions and permissions.isdisjoint(lost))
    prior = (permissions - additions) | set(lost)
    _require(
        len(prior) <= 44
        and all(
            key in PERMISSIONS
            and PERMISSIONS[key]["custom_assignable"]
            and PERMISSIONS[key]["scope"] == prior_scope
            for key in prior
        )
    )


def _tenant_effect(db, audit, meta, project, removed):
    _require(meta["scope"] == {"kind": "tenant"})
    scope = meta["authority_scope"]
    op = audit["operation"]
    user = meta["affected_user_id"]
    resource = audit["resource_id"]
    if scope == "tenant_role_assignment":
        _require(op in ("create_tenant_role_assignment", "revoke_tenant_role_assignment"))
        _require(user is None and removed == (op == "revoke_tenant_role_assignment"))
        _require(
            resource == meta["assignment_id"]
            and meta["assignment_scope"]
            == {
                "kind": "tenant" if project is None else "project",
                "application_project_id": project,
            }
        )
        if project is None:
            _require(
                meta["previous_project_authorization_revision"]
                is meta["project_authorization_revision"]
                is None
            )
        else:
            previous = meta["previous_project_authorization_revision"]
            current = meta["project_authorization_revision"]
            _require(type(previous) is type(current) is int and current == previous + 1)
        return (
            ("fence_tenant" if project is None else "fence_project") if removed else "retain"
        ), None
    _require(project is None)
    if scope == "tenant_user_sessions":
        _require(
            removed
            and op == "revoke_access_user_sessions"
            and resource == user
            and meta["group_id"] is None
        )
        _require(
            type(meta["principal_authorization_revision"])
            is type(meta["previous_principal_authorization_revision"])
            is int
            and audit["revision"]
            == meta["principal_authorization_revision"]
            == meta["previous_principal_authorization_revision"] + 1
        )
        return "fence_principal", user
    if scope == "tenant_and_project_projections":
        _require(
            op == "set_access_membership" and meta["group_id"] == resource and type(user) is str
        )
        return _membership(db, audit, None, user, removed)
    _require(user is None)
    if scope == "tenant_catalog":
        _require(
            op in ("create_accessgroup", "update_accessgroup", "delete_accessgroup")
            and not removed
            and meta["group_id"] == resource
            and audit["changed_permissions"] == []
        )
        return "retain", None
    _require(
        scope == "tenant_role_definition"
        and op in ("create_accessrole", "update_accessrole", "delete_accessrole")
    )
    _require(meta["role_id"] == resource and meta["group_id"] is None)
    lost = meta["removed_permissions"]
    _require(
        type(lost) is list
        and all(type(k) is str for k in lost)
        and sorted(set(lost)) == lost
        and set(lost) <= set(audit["changed_permissions"])
        and bool(lost) == removed
    )
    _require(op != "delete_accessrole" or lost == audit["changed_permissions"])
    _check_current_role(db, audit, meta, lost)
    return ("fence_tenant" if removed else "retain"), None


def _project_current_delivery(db, *, tenant_id, event_id):
    """Read by original selectors only. A suspension receipt must already exist."""
    _require(type(tenant_id) is str and 0 < len(tenant_id) <= 512 and "\x00" not in tenant_id)
    _require(type(event_id) is str and re.fullmatch("[0-9a-f]{32}", event_id))
    try:
        original = _journal_originals(db, tenant_id, event_id)
        family, project, audit, meta, outbox, denial = original
        if family == "federation":
            raw = _disablement_delivery(tenant_id, event_id, original)
            (current,) = _one(
                db,
                "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s LIMIT 2",
                (tenant_id,),
            )
            _require(type(current) is int and current == meta[TENANT_REVISION])
            return raw
        _registry().validate("AccessAuditEvent", audit)
        _require(
            audit["tenant_id"] == tenant_id
            and audit["event_id"] == event_id
            and audit["outcome"] == "succeeded"
        )
        _require(type(meta) is dict and audit.keys().isdisjoint(meta))
        merged = canonical_json(audit | meta)
        _require(
            canonical_json(outbox) == merged
            and (denial is None or canonical_json(denial) == merged)
        )
        (current,) = _one(
            db,
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s LIMIT 2",
            (tenant_id,),
        )
        previous = meta["previous_tenant_authorization_revision"]
        _require(
            type(current) is type(previous) is type(meta[TENANT_REVISION]) is int
            and current == meta[TENANT_REVISION] == previous + 1
        )
        receipt = receipt_digest = None
        if family == "project":
            effect, user = _project_effect(db, audit, meta, project, denial is not None)
            if audit["operation"] == "change_project_lifecycle":
                receipt, receipt_digest = _suspension(db, audit, meta, project)
        else:
            _require(family == "tenant")
            effect, user = _tenant_effect(db, audit, meta, project, denial is not None)
        instant = datetime.fromisoformat(audit["occurred_at"])
        _require(instant.tzinfo is not None)
        row = dict(
            schema_version=1,
            family=family,
            event_id=event_id,
            tenant_id=tenant_id,
            application_project_id=project,
            affected_user_id=user,
            effect=effect,
            previous_tenant_authorization_revision=previous,
            tenant_authorization_revision=current,
            audit_sha256=digest(canonical_json(audit)),
            metadata_sha256=digest(canonical_json(meta)),
            outbox_sha256=digest(merged),
            denial_sha256=None if denial is None else digest(merged),
            suspension_receipt_id=receipt,
            suspension_receipt_sha256=receipt_digest,
            recorded_at=instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )
        raw = canonical_json(row)
        parse_delivery(raw)
        return raw
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError("knowledge_grant_journal") from None


def _verify_current_delivery(db, *, tenant_id, event_id):
    """Check a single final projection while the caller still holds the tenant guard.

    This component reads the current revision only. It cannot establish guard
    ownership, replace a deferred constraint or replay historical membership.
    """
    raw = _project_current_delivery(db, tenant_id=tenant_id, event_id=event_id)
    row = parse_delivery(raw)
    revision = row[TENANT_REVISION]
    # The event lookup already proved uniqueness by event. Independently
    # check revision ownership without filtering out incomplete originals.
    args = (tenant_id, str(revision))
    (original,) = _one(
        db,
        """SELECT event_id FROM (
            SELECT event_id FROM aep.access_audit
             WHERE tenant_id=%s AND CAST(metadata->>'tenant_authorization_revision' AS text)=%s
            UNION ALL
            SELECT event_id FROM aep.tenant_access_audit
             WHERE tenant_id=%s AND CAST(metadata->>'tenant_authorization_revision' AS text)=%s
            UNION ALL
            SELECT event_id FROM aep.federation_disablements
             WHERE tenant_id=%s AND authorization_after=%s
        ) AS originals LIMIT 2""",
        args + args + (tenant_id, revision),
    )
    _require(original == event_id)
    # Check both independent keys, including a split across two rows.
    current, event, stored, content, checksum = _one(
        db,
        """SELECT t.authorization_revision,d.event_id,d.tenant_authorization_revision,
             CASE WHEN octet_length(d.wire_bytes)=%s THEN d.wire_bytes END,d.wire_sha256
           FROM aep.tenants t LEFT JOIN aep.knowledge_grant_authorization_delivery d
             ON d.tenant_id=t.tenant_id AND (d.event_id=%s OR
                d.tenant_authorization_revision=t.authorization_revision)
           WHERE t.tenant_id=%s AND t.tenant_id=current_setting('aep.tenant_id',true)
           LIMIT 2""",
        (len(raw), event_id, tenant_id),
    )
    _require(
        type(current) is type(stored) is int
        and current == stored == revision
        and event == event_id
        and type(content) is bytes
        and content == raw
        and checksum == digest(raw)
    )
