"""Scoped migration logins explicitly assume their non-login domain owner."""

from __future__ import annotations

import psycopg
from psycopg import sql

from ai_support.db.application_migrations import migrate_application
from ai_support.db.binding import check_identity, validate_binding, validate_connection
from ai_support.db.foundation_migration import migrate_domain_records
from ai_support.domain_budgets.migration import migrate_knowledge_budgets, migrate_memory_budgets

DOMAINS = {"application_db", "knowledge_db", "memory_db"}


def migrate(database_urls, bindings):
    if set(database_urls) != DOMAINS or set(bindings) != {"application", "knowledge", "memory"}:
        raise ValueError("Exactly three scoped migration bindings are required")
    bindings = {name: validate_binding(row) for name, row in bindings.items()}
    roles = [
        row[field]
        for row in bindings.values()
        for field in ("owner_role", "runtime_role", "migration_role")
    ]
    if len(set(roles)) != 9 or len({row["migration_ledger"] for row in bindings.values()}) != 3:
        raise ValueError("Domain identities and ledgers must be distinct")
    for name, binding in bindings.items():
        if binding["database_name"] != name + "_db":
            raise ValueError("Binding belongs to another domain")
        validate_connection(binding, database_urls[binding["database_name"]], "migration")
    # Preflight every connection before the first domain mutation.
    for binding in bindings.values():
        url = database_urls[binding["database_name"]]
        with psycopg.connect(url, autocommit=True) as connection:
            check_identity(connection, binding, "migration")
            owner = connection.execute(
                "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit FROM pg_roles WHERE rolname=%s",
                (binding["owner_role"],),
            ).fetchone()
            if owner != (False, False, False, False, False, False):
                raise ValueError("Unsafe migration owner")
            ownership = connection.execute(
                "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
            ).fetchone()
            if ownership != (binding["owner_role"],):
                raise ValueError("Unexpected database owner")
    for binding in bindings.values():
        domain = binding["database_name"]
        url = database_urls[domain]
        with psycopg.connect(url) as connection:
            check_identity(connection, binding, "migration")
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(binding["owner_role"]))
            )
            runtime = binding["runtime_role"]
            ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
            )
            schema = connection.execute(
                "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
            ).fetchone()
            if schema is not None and schema != (binding["owner_role"],):
                raise ValueError("Unexpected schema owner")
            connection.execute("CREATE SCHEMA IF NOT EXISTS aep")
            connection.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
            connection.execute("REVOKE ALL ON SCHEMA aep FROM PUBLIC")
            connection.execute(
                sql.SQL("GRANT USAGE ON SCHEMA aep TO {}").format(sql.Identifier(runtime))
            )
            existing_ledger = connection.execute(
                "SELECT c.relkind,pg_get_userbyid(c.relowner) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
                (binding["migration_ledger"].split(".")[-1],),
            ).fetchone()
            if existing_ledger is not None and existing_ledger != ("r", binding["owner_role"]):
                raise ValueError("Unexpected migration ledger ownership")
            connection.execute(
                sql.SQL(
                    "CREATE TABLE IF NOT EXISTS {} (version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
                ).format(ledger)
            )
            if domain == "application_db":
                migrate_application(connection, ledger, runtime)
            else:
                migrate_domain_records(connection, ledger, runtime)
                if domain == "knowledge_db":
                    migrate_knowledge_budgets(connection, ledger, runtime)
                else:
                    migrate_memory_budgets(connection, ledger, runtime)
