"""M61: fixed original application-owner SELECT policies, without runtime grants."""

import re

from psycopg import sql

POLICY = "allocation_inventory_original"
TABLES = (
    "budget_allocations",
    "budget_envelopes",
    "budget_intents",
    "budget_operations",
    "budget_projects",
    "budget_requests",
    "resource_journal",
    "resource_outbox",
    "resource_pools",
    "resource_project_allocations",
    "resource_release_evidence",
    "resource_reservations",
    "resource_tenant_allocations",
    "resource_vectors",
    "tenant_budget_policies",
)


def _require(condition):
    if not condition:
        raise ValueError("allocation_inventory_schema_unresolved")


def _role(value):
    _require(type(value) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", value) is not None)
    return value


def expected_policies(table, owner_oid, *, allocation_migration_role):
    """Exact old-plus-new rows; None is an explicit frozen/domain-only cohort."""
    _require(type(table) is str and table in TABLES)
    predicate = "(tenant_id = NULLIF(current_setting('aep.tenant_id'::text, true), ''::text))"
    name = "owned" if table.startswith("resource_") else "scoped"
    if table == "resource_pools":
        predicate = "(current_setting('aep.resource_pool'::text, true) = 'physical-v1'::text)"
    elif table not in (
        "budget_allocations",
        "resource_tenant_allocations",
        "tenant_budget_policies",
    ):
        predicate = (
            "("
            + predicate
            + " AND (application_project_id = NULLIF(current_setting('aep.project_id'::text, true), ''::text)))"
        )
    result = [(name, "*", True, [0], predicate, predicate)]
    if allocation_migration_role is not None:
        migration = _role(allocation_migration_role)
        _require(type(owner_oid) is int and owner_oid > 0)
        result.insert(
            0, (POLICY, "r", True, [owner_oid], f"(SESSION_USER = '{migration}'::name)", None)
        )
    return result


def verify_policies(connection, owner, migration):
    """Current application accepts only complete exact old-plus-new policy sets."""
    _role(owner)
    _role(migration)
    _require(owner != migration)
    row = connection.execute("SELECT oid FROM pg_roles WHERE rolname=%s", (owner,)).fetchone()
    _require(type(row) is tuple and len(row) == 1 and type(row[0]) is int and row[0] > 0)
    for table in TABLES:
        relation = "aep." + table
        _require(
            connection.execute(
                "SELECT relkind,relpersistence,relrowsecurity,relforcerowsecurity,relispartition,pg_get_userbyid(relowner) "
                "FROM pg_class WHERE oid=to_regclass(%s)",
                (relation,),
            ).fetchone()
            == ("r", "p", True, True, False, owner)
        )
        _require(
            connection.execute(
                "SELECT polname,polcmd,polpermissive,polroles,pg_get_expr(polqual,polrelid,false),"
                "pg_get_expr(polwithcheck,polrelid,false) FROM pg_policy "
                "WHERE polrelid=to_regclass(%s) ORDER BY polname",
                (relation,),
            ).fetchall()
            == expected_policies(table, row[0], allocation_migration_role=migration)
        )


def _identities(connection, runtime):
    _role(runtime)
    row = connection.execute("SELECT current_user,session_user,current_database()").fetchone()
    _require(type(row) is tuple and len(row) == 3)
    owner, migration, database = row
    _role(owner)
    _role(migration)
    _require(database == "application_db" and len({owner, migration, runtime}) == 3)
    roles = connection.execute(
        "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication "
        "FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
        ([owner, migration],),
    ).fetchall()
    _require(
        roles
        == sorted(
            [
                (owner, False, False, False, False, False, False, False),
                (migration, True, False, False, False, False, False, False),
            ]
        )
    )
    return owner, migration


def migrate_allocation_inventory(connection, ledger, runtime):
    """Forward-only transaction participant; no role change, repair or internal commit."""
    owner, migration = _identities(connection, runtime)
    versions = connection.execute(
        sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    ).fetchall()
    _require(versions[:60] == [(version,) for version in range(1, 61)])
    if len(versions) > 60:
        _require(versions[60] == (61,))
        return
    for table in TABLES:
        connection.execute(
            sql.SQL(
                "CREATE POLICY {} ON aep.{} AS PERMISSIVE FOR SELECT TO {} USING (SESSION_USER = {})"
            ).format(
                sql.Identifier(POLICY),
                sql.Identifier(table),
                sql.Identifier(owner),
                sql.Literal(migration),
            )
        )
    verify_policies(connection, owner, migration)
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (61)").format(ledger))
