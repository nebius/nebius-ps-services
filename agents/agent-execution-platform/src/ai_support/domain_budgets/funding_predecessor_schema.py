"""Observe the exact ordinary funding predecessor without changing its transaction."""

from psycopg import sql
from psycopg.pq import TransactionStatus

from ai_support.db.current_source_registration_schema import _catalog
from ai_support.domain_budgets.enrollment_forward import _binding
from ai_support.domain_budgets.funding_predecessor_catalog import project_to_m71


def _require(value):
    if not value:
        raise ValueError("funding_predecessor_catalog")


def verify_funding_predecessor_catalog(connection, binding) -> None:
    """Authenticate an already active original-owner transaction; issue only reads."""
    _require(type(binding) is dict and binding.get("database_name") == "application_db")
    _require(binding.get("migration_ledger") == "aep.application_migrations")
    _require(type(binding.get("runtime_role")) is str)
    _require(connection.info.transaction_status == TransactionStatus.INTRANS)
    _require(connection.execute("SHOW search_path").fetchone() == ("pg_catalog",))
    ledger = sql.Identifier("aep", "application_migrations")
    actual = _binding(connection, ledger, binding["runtime_role"], "application_db")
    _require(all(binding.get(key) == value for key, value in actual.items()))
    owner, migration, runtime = (actual[key + "_role"] for key in ("owner", "migration", "runtime"))
    _require(
        connection.execute(
            "SELECT pg_get_userbyid(roleid),pg_get_userbyid(member),admin_option,inherit_option,set_option "
            "FROM pg_auth_members WHERE roleid=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) "
            "OR member=ANY(SELECT oid FROM pg_roles WHERE rolname=ANY(%s)) ORDER BY 1,2",
            ([owner, migration, runtime], [owner, migration, runtime]),
        ).fetchall()
        == [(owner, migration, False, False, True)]
    )
    _require(
        connection.execute(
            "SELECT version FROM aep.application_migrations ORDER BY version"
        ).fetchall()
        == [(version,) for version in range(1, 74)]
    )
    for name in ("application_migration_checksums", "domain_migration_checksums"):
        _require(
            connection.execute("SELECT to_regclass(%s)", ("aep." + name,)).fetchone() == (None,)
        )
    project_to_m71(_catalog(connection, binding))
