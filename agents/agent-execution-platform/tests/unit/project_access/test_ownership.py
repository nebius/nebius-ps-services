"""Isolated ownership, membership-fence and project-pagination regressions.

Controlled connections inspect emitted SQL and supply explicit query results.
The unchanged TEN-02 oracle proves actual database enforcement and transactions.
"""

from __future__ import annotations

from unittest.mock import Mock
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from psycopg import sql
from starlette.requests import Request
from starlette.responses import JSONResponse

from ai_support.access.journal import access_change
from ai_support.access.migration import migrate_access
from ai_support.access.service import ProjectAccess
from ai_support.pagination import Page


@pytest.mark.parametrize(
    ("tenant", "project", "resource", "expected"),
    [
        (
            "tenant-a",
            "project-a",
            "group-a",
            "/v1/tenants/tenant-a/projects/project-a/access/groups/group-a",
        ),
        (
            "tenant-😀!'()*",
            "project-%?#",
            "group é",
            "/v1/tenants/tenant-%F0%9F%98%80%21%27%28%29%2A/projects/project-%25%3F%23/access/groups/group%20%C3%A9",
        ),
        (
            "tenant?part",
            "project#part",
            "group%20",
            "/v1/tenants/tenant%3Fpart/projects/project%23part/access/groups/group%2520",
        ),
    ],
)
def test_project_location_survives_response_headers(tenant, project, resource, expected):
    access = ProjectAccess(None, None, {"tenant_id": tenant}, project)
    response = JSONResponse({}, headers={"Location": access.location("groups", resource)})
    assert response.headers["location"] == expected


@pytest.fixture
def connection(monkeypatch):
    """A closed connection protocol; no real database acquisition is permitted."""

    def reject_database(*_args, **_kwargs):
        pytest.fail("Project-access unit fixtures must not acquire a database connection")

    monkeypatch.setattr("psycopg.connect", reject_database)
    monkeypatch.setattr("psycopg_pool.ConnectionPool", reject_database)
    cursor = Mock(spec_set=["fetchone", "fetchall"])
    cursor.fetchone.return_value = None
    cursor.fetchall.return_value = []
    value = Mock(spec_set=["execute"])
    value.execute.return_value = cursor
    return value


@pytest.fixture
def session():
    return {
        "tenant_id": "tenant-a",
        "principal_id": "person-a",
        "authorization_revision": 7,
        "governance_permissions": [],
        "project_permissions": {
            "application_project_id": "project-a",
            "authorization_revision": 4,
            "permissions": ["project.access.manage"],
        },
    }


def test_project_access_journal_composite_ownership_and_append_only(session, connection):
    connection.execute.return_value.fetchone.return_value = None
    migrate_access(connection, "application_runtime", sql.Identifier("aep", "schema_migrations"))
    statements = [
        query.args[0].as_string() if isinstance(query.args[0], sql.Composable) else query.args[0]
        for query in connection.execute.call_args_list
    ]
    for table, parent in (
        ("access_audit", None),
        ("access_outbox", "access_audit"),
        ("access_denials", "access_outbox"),
    ):
        name = f'"aep"."{table}"'
        definition = next(
            value for value in statements if value.startswith(f"CREATE TABLE {name} ")
        )
        assert (
            "FOREIGN KEY (tenant_id,application_project_id) "
            "REFERENCES aep.access_projects(tenant_id,application_project_id)"
        ) in definition
        assert "record->>'event_id'=event_id" in definition
        assert "record->>'tenant_id'=tenant_id" in definition
        if parent:
            assert (
                "FOREIGN KEY (tenant_id,application_project_id,event_id) "
                f"REFERENCES aep.{parent}(tenant_id,application_project_id,event_id)"
            ) in definition
            assert "record->>'application_project_id'=application_project_id" in definition
        assert f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY" in statements
        assert f"ALTER TABLE {name} FORCE ROW LEVEL SECURITY" in statements
        grants = [
            value for value in statements if value.startswith("GRANT ") and f" ON {name} " in value
        ]
        assert grants == [f'GRANT SELECT, INSERT ON {name} TO "application_runtime"']

    assert statements[0] == 'SELECT version FROM "aep"."schema_migrations" WHERE version=3'
    assert statements[-1] == 'INSERT INTO "aep"."schema_migrations"(version) VALUES (3)'

    # Exercise the writer as well as its migration: every emitted journal row
    # carries the same tenant/project/event identity and revocation fences.
    connection.reset_mock()
    connection.execute.return_value.fetchone.side_effect = [(8,), (5,)]
    registry = Mock(spec=["validate"])
    authorization = access_change(
        connection,
        registry,
        session,
        "project-a",
        "project_set_access_membership",
        "group-a",
        2,
        ["project.models.read"],
        removed=True,
        users=["person-b"],
    )
    assert authorization == 5
    calls = connection.execute.call_args_list
    assert calls[0].args[1] == ("tenant-a",)
    assert calls[1].args[1] == ("tenant-a", "project-a")
    inserts = calls[2:]
    assert len(inserts) == 3
    event = inserts[0].args[1][3].obj
    registry.validate.assert_called_once_with("AccessAuditEvent", event)
    assert event["tenant_id"] == "tenant-a"
    assert event["actor_id"] == "person-a"
    assert event["revision"] == 2
    assert event["changed_permissions"] == ["project.models.read"]
    metadata = inserts[0].args[1][4].obj
    assert metadata == {
        "application_project_id": "project-a",
        "previous_authorization_revision": 4,
        "authorization_revision": 5,
        "previous_tenant_authorization_revision": 7,
        "tenant_authorization_revision": 8,
        "affected_user_ids": ["person-b"],
    }
    for query, table in zip(
        inserts, ("access_audit", "access_outbox", "access_denials"), strict=True
    ):
        assert query.args[0].startswith(f"INSERT INTO aep.{table}(")
        assert query.args[1][:3] == ("tenant-a", "project-a", event["event_id"])
    assert inserts[1].args[1][3].obj == inserts[2].args[1][3].obj == {**event, **metadata}


def test_project_access_membership_readd_does_not_reuse_revision(session, connection):
    connection.execute.return_value.fetchall.return_value = []
    domain = Mock(spec=["roles", "current_roles", "access_change"])
    domain.current_roles.return_value = {}
    domain.roles = {
        "project-reader": {"role_id": "project-reader", "scope": "project"},
        "tenant-reader": {"role_id": "tenant-reader", "scope": "tenant"},
    }
    domain.access_change.return_value = 8
    access = ProjectAccess(connection, domain, session, "project-a")
    revisions = []
    # Query results model absent membership, removal, then the retained
    # tombstone after removal. The product calculates and persists each fence.
    for member, current, previous, expected in (
        (True, None, None, 0),
        (False, (1,), (1,), 1),
        (True, None, (2,), 0),
    ):
        connection.reset_mock()
        connection.execute.return_value.fetchone.side_effect = [
            ("group-a", "Revision fence", 1),
            ("person-b",),
            current,
            previous,
            *([] if member else [(1,)]),
        ]
        status, result, location = access.set_membership(
            {"user_id": "person-b", "member": member, "expected_revision": expected},
            "group-a",
        )
        assert status == 200
        revisions.append(result["revision"])
        assert result["authorization_revision"] == 8
        assert location == "/v1/tenants/tenant-a/projects/project-a/access/groups/group-a/members"
        queries = connection.execute.call_args_list
        assert queries[0].args[1] == ("tenant-a", "project-a", "group-a")
        tombstone = next(
            query
            for query in queries
            if query.args[0].startswith("INSERT INTO aep.access_membership_revisions")
        )
        assert tombstone.args[1] == ("tenant-a", "project-a", "group-a", "person-b", revisions[-1])
        if member:
            membership = next(
                query
                for query in queries
                if query.args[0].startswith("INSERT INTO aep.group_memberships")
            )
            assert membership.args[1] == ("tenant-a", "group-a", "person-b", revisions[-1])
        else:
            membership = next(
                query
                for query in queries
                if query.args[0].startswith("DELETE FROM aep.group_memberships")
            )
            assert membership.args[1] == ("tenant-a", "group-a", "person-b")
        reconcile = next(
            query for query in queries if query.args[0].startswith("UPDATE aep.principals")
        )
        # Membership alone cannot activate a pending principal: the emitted
        # update requires a valid role assignment and excludes suspended users.
        assert (
            "access_state=CASE WHEN p.access_state NOT IN ('active','awaiting_assignment') "
            "THEN p.access_state WHEN EXISTS ("
        ) in reconcile.args[0]
        assert "JOIN aep.role_assignments a USING (tenant_id,group_id)" in reconcile.args[0]
        assert "THEN 'active' ELSE 'awaiting_assignment' END" in reconcile.args[0]
        assert "p.access_state IN ('active','awaiting_assignment')" in reconcile.args[0]
        assert reconcile.args[1] == (
            [],
            [],
            "tenant-a",
            ["person-b"],
            False,
        )
        assert domain.access_change.call_args.kwargs == {
            "removed": not member,
            "users": ["person-b"],
        }
    assert revisions == [1, 2, 3]

    connection.reset_mock()
    domain.access_change.reset_mock()
    connection.execute.return_value.fetchone.side_effect = [
        ("group-a", "Revision fence", 1),
        ("person-b",),
        (3,),
    ]
    with pytest.raises(HTTPException) as stale:
        access.set_membership(
            {"user_id": "person-b", "member": False, "expected_revision": revisions[0]},
            "group-a",
        )
    assert stale.value.status_code == 409
    assert connection.execute.call_count == 3
    assert all(query.args[0].startswith("SELECT ") for query in connection.execute.call_args_list)
    domain.access_change.assert_not_called()

    connection.reset_mock()
    connection.execute.return_value.fetchone.side_effect = [("group-a", "Revision fence", 1)]
    connection.execute.return_value.fetchall.return_value = [
        (b"a" * 32, "person-b", 3, "Named teammate")
    ]
    page = Page(
        Request({"type": "http", "query_string": b""}),
        bytes(range(32)),
        session,
        {"project-a"},
        "members",
        "project-a",
    )
    assert access.members(page, "group-a") == {
        "items": [
            {
                "tenant_id": "tenant-a",
                "group_id": "group-a",
                "user_id": "person-b",
                "revision": 3,
                "display_name": "Named teammate",
            }
        ],
        "next_cursor": None,
    }


@pytest.mark.parametrize("collection,field", [("groups", "owner_scope"), ("assignments", "scope")])
def test_project_access_lists_and_cursors_remain_project_bound(
    session, connection, collection, field
):
    access = ProjectAccess(connection, Mock(), session, "project-a")
    rows = (
        [(b"a" * 32, "group-a", "One", 1), (b"b" * 32, "group-b", "Two", 1)]
        if collection == "groups"
        else [
            (b"a" * 32, "assignment-a", "group-a", "project-reader", 1),
            (b"b" * 32, "assignment-b", "group-b", "project-reader", 1),
        ]
    )
    connection.execute.return_value.fetchall.return_value = rows
    key, visible = bytes(range(32)), {"project-a", "project-b"}
    page = Page(
        Request({"type": "http", "query_string": b"limit=1"}),
        key,
        session,
        visible,
        collection,
        "project-a",
    )
    response = getattr(access, collection)(page)
    assert len(response["items"]) == 1
    assert response["items"][0][field] == {"kind": "project", "application_project_id": "project-a"}
    cursor = response["next_cursor"]
    assert cursor
    query, parameters = connection.execute.call_args.args
    if collection == "groups":
        assert "WHERE tenant_id=%s AND application_project_id=%s" in query
        assert parameters == ("tenant-a", "project-a", b"", 2)
    else:
        assert "a.application_project_id=%s AND g.application_project_id=%s" in query
        assert parameters == ("tenant-a", "project-a", "project-a", b"", 2)
    request = Request({"type": "http", "query_string": urlencode({"cursor": cursor}).encode()})
    continued = Page(request, key, session, visible, collection, "project-a")
    assert continued.after == b"a" * 32
    with pytest.raises(HTTPException) as copied:
        Page(request, key, session, visible, collection, "project-b")
    assert copied.value.status_code == 400
    with pytest.raises(HTTPException) as revoked:
        Page(
            request,
            key,
            {**session, "authorization_revision": session["authorization_revision"] + 1},
            visible,
            collection,
            "project-a",
        )
    assert revoked.value.status_code == 400

    access.project = "project-b"
    other_page = Page(
        Request({"type": "http", "query_string": b""}),
        key,
        session,
        visible,
        collection,
        "project-b",
    )
    other = getattr(access, collection)(other_page)
    assert len(other["items"]) == 2
    assert all(row[field]["application_project_id"] == "project-b" for row in other["items"])
    assert connection.execute.call_args.args[1][1] == "project-b"


def test_project_access_foreign_group_rejected_before_membership_write(session, connection):
    connection.execute.return_value.fetchone.return_value = None
    domain = Mock(spec=["access_change"])
    access = ProjectAccess(connection, domain, session, "project-b")
    with pytest.raises(HTTPException) as foreign:
        access.set_membership(
            {"user_id": "person-b", "member": True, "expected_revision": 0}, "foreign-group"
        )
    assert foreign.value.status_code == 404
    connection.execute.assert_called_once()
    query, parameters = connection.execute.call_args.args
    assert "tenant_id=%s AND application_project_id=%s AND group_id=%s" in query
    assert parameters == ("tenant-a", "project-b", "foreign-group")
    domain.access_change.assert_not_called()


@pytest.mark.parametrize("ledger", ["application_migrations", "custom_application_migrations"])
def test_project_access_migration_replay_preserves_prior_versions(connection, ledger):
    connection.execute.return_value.fetchone.return_value = (3,)
    migrate_access(connection, "application_runtime", sql.Identifier("aep", ledger))
    connection.execute.assert_called_once()
    statement = connection.execute.call_args.args[0].as_string()
    assert statement == f'SELECT version FROM "aep"."{ledger}" WHERE version=3'


def test_project_access_candidates_have_explicit_tenant_and_eligibility_filters(
    session, connection
):
    connection.execute.return_value.fetchall.return_value = [("person-b", "A teammate")]
    access = ProjectAccess(connection, Mock(), session, "project-a")
    assert access.candidates("team%_", 3) == {
        "items": [{"user_id": "person-b", "display_name": "A teammate"}]
    }
    statement, parameters = connection.execute.call_args.args
    assert "p.tenant_id=%s" in statement
    assert "p.access_state IN ('active','awaiting_assignment')" in statement
    assert "i.state='active'" in statement
    assert "strpos(lower(p.display_name),lower(%s))>0" in statement
    assert "LIMIT %s" in statement
    assert parameters == ("tenant-a", "team%_", 3)
