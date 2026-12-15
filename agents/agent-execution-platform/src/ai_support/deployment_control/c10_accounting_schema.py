"""M69's fixed policy and enrollment guards; no new authority or data backfill."""

from psycopg import sql

from ai_support.db.allocation_inventory_migration import _role

POLICY = "c10_accounting_original"
TABLES = ("project_model_operations", "configuration_evidence")


def create_c10_accounting_schema(connection, binding):
    """Apply only the three selected declarations inside the migration savepoint."""
    owner, migration = (_role(binding[name + "_role"]) for name in ("owner", "migration"))
    connection.execute(
        sql.SQL(
            "CREATE POLICY c10_accounting_original ON aep.project_model_operations "
            "AS PERMISSIVE FOR SELECT TO {} USING (SESSION_USER = {}::name)"
        ).format(sql.Identifier(owner), sql.Literal(migration))
    )
    for table in TABLES:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER enrollment_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
                "ON aep.{} FOR EACH STATEMENT EXECUTE FUNCTION aep.enrollment_source_guard()"
            ).format(sql.Identifier(table))
        )
