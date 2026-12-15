"""Current-authority tenant session revocation with replay before effects."""

from urllib.parse import quote

from ai_support.access.journal import tenant_session_change
from ai_support.domain import fail
from ai_support.human_leases import advance_user_lease_floor


def revoke_sessions(db, domain, session, user, revision):
    tenant = session["tenant_id"]
    # Login shares the tenant guard. Retain session-before-principal lock order.
    db.execute(
        "SELECT session_hash FROM aep.sessions WHERE tenant_id=%s AND principal_id=%s "
        "ORDER BY session_hash FOR UPDATE",
        (tenant, user),
    ).fetchall()
    row = db.execute(
        "SELECT authorization_revision FROM aep.principals "
        "WHERE tenant_id=%s AND principal_id=%s FOR UPDATE",
        (tenant, user),
    ).fetchone()
    if row is None:
        fail(404)
    if row[0] != revision:
        fail(409)
    db.execute(
        "UPDATE aep.sessions SET revoked=true,authentication_metadata="
        "jsonb_set(authentication_metadata,'{sensitive_authentication_proof}','null'::jsonb) "
        "WHERE tenant_id=%s AND principal_id=%s",
        (tenant, user),
    )
    next_revision = db.execute(
        "UPDATE aep.principals SET authorization_revision=authorization_revision+1 "
        "WHERE tenant_id=%s AND principal_id=%s RETURNING authorization_revision",
        (tenant, user),
    ).fetchone()[0]
    authorization = tenant_session_change(db, domain.registry, session, user, next_revision)
    advance_user_lease_floor(db, tenant_id=tenant, user_id=user)
    result = {
        "resource_id": user,
        "revision": next_revision,
        "authorization_revision": authorization,
    }
    domain.registry.validate("AccessMutationReceipt", result)
    # The existing users collection is the declared reconciliation surface.
    return 200, result, f"/v1/tenants/{quote(tenant, safe='')}/access/users"
