"""Inert, private DDL contribution for the future composed catalog."""

from psycopg import sql

from .case_verification_schema import TABLES


def case_verification_statements(runtime):
    """Return fixed component DDL. No registration, version selection or application."""
    for name, columns in TABLES.items():
        table = sql.Identifier("aep", name)
        yield sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(columns))
        yield sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(table, sql.Identifier(runtime))
        yield sql.SQL(
            "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON {} "
            "FOR EACH ROW EXECUTE FUNCTION aep.configuration_immutable()"
        ).format(table)
        yield sql.SQL(
            "CREATE TRIGGER immutable_truncate BEFORE TRUNCATE ON {} "
            "FOR EACH STATEMENT EXECUTE FUNCTION aep.configuration_immutable()"
        ).format(table)
