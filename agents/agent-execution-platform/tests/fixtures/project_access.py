"""TEN-02 setup and SELECT-only independent observations.

Synthetic principals/grants are created only before a declared API trial.
They do not qualify the mutation routes. All runtime credentials stay inside
the already-owned foundation fixture and are never returned by this helper.
"""

from __future__ import annotations

import importlib.util
import uuid
from contextlib import ExitStack
from pathlib import Path

import httpx

TESTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


foundation = load("project_access_foundation", TESTS / "fixtures/foundation.py")
checks = load("project_access_protocol_checks", TESTS / "integration/test_foundation_oracle.py")


class World:
    """Own real API clients; fixture writes finish before the caller's trial."""

    def __init__(self, database):
        self.database = database
        self.stack = ExitStack()

    def __enter__(self):
        try:
            self.protocol = self.stack.enter_context(foundation.ProtocolFixture(self.database))
            self.session = checks.authenticate(self.protocol)
            _, self.receipt = checks.create_project(self.protocol, self.session)
        except BaseException:
            self.stack.close()
            raise
        self.project = self.receipt["application_project_id"]
        self.base = f"/v1/tenants/{self.protocol.tenant}/projects/{self.project}"
        self.client = self.protocol.client
        return self

    def __exit__(self, *args):
        return self.stack.__exit__(*args)

    def current(self, client=None, *, project=True):
        client = self.client if client is None else client
        response = client.get(
            "/v1/session", params={"application_project_id": self.project} if project else {}
        )
        assert response.status_code == 200
        checks.source_validate("SessionView", response.json())
        return response.json()

    def headers(self, client=None, *, key=None, project=True):
        return self.protocol.headers(self.current(client, project=project), key)

    def login_pending(self, *, name="Eligible synthetic teammate"):
        client = self.stack.enter_context(
            httpx.Client(
                base_url=self.protocol.origin,
                verify=self.protocol.context,
                follow_redirects=False,
                trust_env=False,
                timeout=10,
            )
        )
        response, _ = self.protocol.login(
            browser=client, claims={"sub": uuid.uuid4().hex, "name": name}
        )
        assert response.status_code == 303
        session = self.current(client, project=False)
        assert session["access_state"] == "awaiting_assignment"
        return client, session["principal_id"]

    def seed_administrator(self):
        """Pre-trial second administrator, never evidence for the grant API."""
        client, user = self.login_pending(name="Synthetic second administrator")
        group, assignment = "group-" + uuid.uuid4().hex, "assignment-" + uuid.uuid4().hex
        with self.database.connect() as connection:
            connection.execute(
                "SELECT set_config('aep.tenant_id',%s,true)", (self.protocol.tenant,)
            )
            connection.execute(
                "UPDATE aep.principals SET access_state='active' WHERE tenant_id=%s AND principal_id=%s",
                (self.protocol.tenant, user),
            )
            connection.execute(
                "INSERT INTO aep.groups VALUES (%s,%s,'Synthetic second administrator',%s,1)",
                (self.protocol.tenant, group, self.project),
            )
            connection.execute(
                "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
                (self.protocol.tenant, group, user),
            )
            connection.execute(
                "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'project-administrator',%s,1)",
                (self.protocol.tenant, assignment, group, self.project),
            )
            connection.execute(
                "UPDATE aep.tenants SET authorization_revision=authorization_revision+1 WHERE tenant_id=%s",
                (self.protocol.tenant,),
            )
        return client, user, group, assignment

    def owned_group(self):
        rows = self.database.observe(
            "SELECT g.group_id,g.revision FROM aep.groups g JOIN aep.group_memberships m "
            "USING (tenant_id,group_id) JOIN aep.role_assignments a USING (tenant_id,group_id) "
            "WHERE g.tenant_id=%s AND g.application_project_id=%s "
            "AND m.user_id=%s AND a.role_id='project-administrator'",
            (self.protocol.tenant, self.project, self.protocol.person),
        )
        assert len(rows) == 1
        return rows[0]

    def authorization_snapshot(self):
        """No secrets, token values or product-generated observation facade."""
        tenant = self.protocol.tenant
        return {
            "groups": self.database.observe(
                "SELECT group_id,name,application_project_id,revision FROM aep.groups "
                "WHERE tenant_id=%s ORDER BY group_id",
                (tenant,),
            ),
            "memberships": self.database.observe(
                "SELECT group_id,user_id,revision FROM aep.group_memberships "
                "WHERE tenant_id=%s ORDER BY group_id,user_id",
                (tenant,),
            ),
            "assignments": self.database.observe(
                "SELECT assignment_id,group_id,role_id,application_project_id,revision "
                "FROM aep.role_assignments WHERE tenant_id=%s ORDER BY assignment_id",
                (tenant,),
            ),
        }

    def usable_administrators(self):
        return self.database.observe(
            "SELECT DISTINCT p.principal_id FROM aep.principals p "
            "JOIN aep.identity_providers i USING (tenant_id,identity_provider_id) "
            "JOIN aep.group_memberships m ON m.tenant_id=p.tenant_id AND m.user_id=p.principal_id "
            "JOIN aep.groups g ON g.tenant_id=m.tenant_id AND g.group_id=m.group_id "
            "JOIN aep.role_assignments a ON a.tenant_id=g.tenant_id AND a.group_id=g.group_id "
            "WHERE p.tenant_id=%s AND p.access_state='active' AND i.state='active' "
            "AND a.role_id='project-administrator' AND a.application_project_id=%s "
            "AND (g.application_project_id IS NULL OR g.application_project_id=a.application_project_id) "
            "ORDER BY p.principal_id",
            (self.protocol.tenant, self.project),
        )

    def authority_fences(self):
        tenant = self.database.observe(
            "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s",
            (self.protocol.tenant,),
        )[0][0]
        project = self.database.observe(
            "SELECT (record->>'authorization_revision')::bigint FROM aep.access_projects "
            "WHERE tenant_id=%s AND application_project_id=%s",
            (self.protocol.tenant, self.project),
        )[0][0]
        return tenant, project

    def journals(self):
        """Frozen local SQL observation seam, not a public API or a fixture writer.

        The plan requires durable audit/outbox/denial records. These three
        application-owned relations expose tenant_id, event_id and record JSON;
        audit records use the existing AccessAuditEvent contract, outbox/denial
        records bind that event and the committed authorization_revision.
        Production migrations own storage and RLS; tests never create the rows.
        """
        return {
            name: self.database.observe(
                "SELECT event_id,record FROM aep." + name + " WHERE tenant_id=%s ORDER BY event_id",
                (self.protocol.tenant,),
            )
            for name in ("access_audit", "access_outbox", "access_denials")
        }
