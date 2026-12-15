"""Frozen ordinary enrollment successors: application M67 and domain M3."""

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.allocation_inventory_migration import _role

from .enrollment_migration import TABLES, install_catalog
from .enrollment_predecessor_schema import verify_migration_catalog


def _require(value):
    if not value:
        raise ValueError("domain_enrollment_forward")


def _binding(connection, ledger, runtime, domain):
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _role(runtime)
    _require(type(ledger) is sql.Identifier)
    row = connection.execute("SELECT current_database(),current_user,session_user").fetchone()
    _require(type(row) is tuple and len(row) == 3 and row[0] == domain)
    _, owner, migration = row
    _role(owner)
    _role(migration)
    _require(len({owner, migration, runtime}) == 3)
    _require(
        connection.execute(
            "SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication FROM pg_roles WHERE rolname=ANY(%s) ORDER BY rolname",
            ([owner, migration, runtime],),
        ).fetchall()
        == sorted(
            [
                (owner, False, False, False, False, False, False, False),
                (migration, True, False, False, False, False, False, False),
                (runtime, True, False, False, False, False, False, False),
            ]
        )
    )
    _require(
        connection.execute(
            "SELECT count(*) FROM pg_auth_members WHERE member=to_regrole(%s)", (runtime,)
        ).fetchone()
        == (0,)
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
        ).fetchone()
        == (owner,)
    )
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
        ).fetchone()
        == (owner,)
    )
    relation = connection.execute(
        "SELECT n.nspname,c.relname,c.relkind,c.relpersistence,pg_get_userbyid(c.relowner) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.oid=to_regclass(%s)",
        (ledger.as_string(connection),),
    ).fetchone()
    _require(type(relation) is tuple and len(relation) == 5)
    schema, name, kind, persistence, relation_owner = relation
    _role(name)
    _require((schema, kind, persistence, relation_owner) == ("aep", "r", "p", owner))
    _require(ledger == sql.Identifier("aep", name))
    return dict(
        database_name=domain,
        owner_role=owner,
        migration_role=migration,
        runtime_role=runtime,
        migration_ledger="aep." + name,
    )


def _migrate(connection, ledger, runtime, domain, version):
    binding = _binding(connection, ledger, runtime, domain)
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    versions = connection.execute(select).fetchall()
    predecessor = [(n,) for n in range(1, version)]
    current = [*predecessor, (version,)]
    _require(versions in (predecessor, current))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if versions == current:
        verify_migration_catalog(connection, binding)
        return
    install_catalog(connection, binding)
    verify_migration_catalog(connection, binding)
    for name in TABLES:
        _require(
            connection.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("aep", name))
            ).fetchone()
            == (0,)
        )
    _require(connection.execute(select).fetchall() == predecessor)
    _require(
        connection.execute(
            sql.SQL("INSERT INTO {}(version) VALUES (%s)").format(ledger), (version,)
        ).rowcount
        == 1
    )
    _require(connection.execute(select).fetchall() == current)


def migrate_application_enrollment(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "application_db", 67)


def migrate_knowledge_enrollment(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "knowledge_db", 3)


def migrate_memory_enrollment(connection, ledger, runtime):
    _migrate(connection, ledger, runtime, "memory_db", 3)
