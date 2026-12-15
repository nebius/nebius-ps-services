"""A refused delivery must leave the originating role change uncommitted."""

from hashlib import sha256

import pytest
from psycopg.errors import InsufficientPrivilege
from tests.integration.backend.test_knowledge_grant_admission import (
    _install,
    _role_fixture,
    _runtime,
)
from tests.integration.backend.test_knowledge_grant_admission import (
    world as world,
)

from ai_support.access.knowledge_grant_tail import _project_current_delivery
from ai_support.knowledge.grant_admission_records import parse_delivery

pytestmark = pytest.mark.local_network


def _originals(world, role_id):
    # One snapshot on the independent read-only fixture connection.
    (row,) = world.database.observe(
        """SELECT t.authorization_revision,r.record,p.record,
        (SELECT count(*) FROM aep.tenant_access_audit WHERE tenant_id=t.tenant_id),
        (SELECT count(*) FROM aep.tenant_access_outbox WHERE tenant_id=t.tenant_id),
        (SELECT count(*) FROM aep.tenant_access_denials WHERE tenant_id=t.tenant_id),
        (SELECT count(*) FROM aep.knowledge_grant_authorization_delivery WHERE tenant_id=t.tenant_id),
        (SELECT count(*) FROM aep.knowledge_grant_accounting WHERE tenant_id=t.tenant_id)
        FROM aep.tenants t JOIN aep.custom_access_roles r USING (tenant_id)
        JOIN aep.access_projects p USING (tenant_id)
        WHERE t.tenant_id=%s AND r.role_id=%s AND p.application_project_id=%s""",
        (world.protocol.tenant, role_id, world.project),
    )
    return row


def test_runtime_delivery_denial_rolls_back_the_originating_role_change(world):
    """No publisher grants, HTTP idempotency, installed producer or deferred trigger assumed."""
    _install(world.database)
    client, _, role, _ = world.manager
    tenant = world.protocol.tenant
    role_id = role["role_id"]
    before = _originals(world, role_id)
    assert before[1] == role and before[-2:] == (0, 0)
    attempts = []
    with pytest.raises(InsufficientPrivilege) as denied, _role_fixture(world) as (roles, _):
        db = roles.db
        assert db.execute("""SELECT current_user,has_table_privilege(
            'aep.knowledge_grant_authorization_delivery','INSERT')""").fetchone() == (
            _runtime(world.database),
            False,
        )
        command = dict(
            name=role["name"],
            scope="project",
            permissions=["project.view"],
            expected_revision=role["revision"],
        )
        roles.validate(command, role_id, "update_accessrole")
        status, changed, _ = roles.change(command, role_id, "update_accessrole")
        assert status == 200 and changed["revision"] == role["revision"] + 1
        (event,) = db.execute(
            """SELECT a.event_id FROM aep.tenant_access_audit a
           JOIN aep.tenant_access_outbox o USING(tenant_id,event_id)
           JOIN aep.tenant_access_denials d USING(tenant_id,event_id)
           WHERE tenant_id=%s AND a.record->>'resource_id'=%s AND a.record->>'operation'='update_accessrole'
           AND o.record=d.record AND a.metadata->'removed_permissions'='["project.knowledge.manage"]'::jsonb""",
            (tenant, role_id),
        ).fetchall()
        wire = _project_current_delivery(db, tenant_id=tenant, event_id=event[0])
        delivery = parse_delivery(wire)
        assert delivery["effect"] == "fence_tenant" and delivery["denial_sha256"]
        assert delivery["tenant_authorization_revision"] == before[0] + 1
        attempts.append(event[0])
        db.execute(
            "INSERT INTO aep.knowledge_grant_authorization_delivery VALUES (%s,%s,%s,%s,%s)",
            (tenant, event[0], before[0] + 1, wire, sha256(wire).hexdigest()),
        )
        pytest.fail("unexpected delivery access")
    assert len(attempts) == 1 and denied.value.sqlstate == "42501"
    assert _originals(world, role_id) == before
    assert "project.knowledge.manage" in world.current(client)["project_permissions"]["permissions"]
