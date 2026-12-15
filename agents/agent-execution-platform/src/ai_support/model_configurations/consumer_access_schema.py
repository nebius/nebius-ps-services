"""Unnumbered owner-only preparation; ordinary registration remains separate."""

from psycopg import sql

from ai_support.db.resource_control_predecessor_schema import verify_migration_catalog
from ai_support.model_configurations.consumer_access_catalog import (
    owner,
    prefixed_objects,
    protected_state,
    require,
    verify_schema,
)
from ai_support.model_configurations.consumer_access_sql import functions


def create_model_consumer_access_schema(connection, binding):
    """Create five declarations atomically inside the existing owner transaction."""
    binding = owner(connection, binding)
    verify_migration_catalog(connection, binding)
    require(not prefixed_objects(connection))
    require(
        connection.execute(
            "SELECT count(*) FROM pg_proc WHERE pronamespace='aep'::regnamespace AND starts_with(proname,'model_consumer_')"
        ).fetchone()
        == (0,)
    )
    prior = protected_state(connection)
    with connection.transaction():
        for function in functions(binding):
            arguments = sql.SQL(", ").join(
                sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(kind))
                for name, kind in function.arguments
            )
            signature = sql.SQL("aep.{}({})").format(
                sql.Identifier(function.name),
                sql.SQL(",").join(sql.SQL(t) for _, t in function.arguments),
            )
            connection.execute(
                sql.SQL(
                    "CREATE FUNCTION aep.{}({}) RETURNS {} LANGUAGE plpgsql SECURITY {} {} {} PARALLEL {} SET search_path=pg_catalog,pg_temp AS {}"
                ).format(
                    sql.Identifier(function.name),
                    arguments,
                    sql.SQL(function.result),
                    sql.SQL("DEFINER" if function.definer else "INVOKER"),
                    sql.SQL("IMMUTABLE" if function.volatility == "i" else "VOLATILE"),
                    sql.SQL("STRICT" if function.strict else "CALLED ON NULL INPUT"),
                    sql.SQL("SAFE" if function.parallel == "s" else "UNSAFE"),
                    sql.Literal(function.body),
                )
            )
            connection.execute(sql.SQL("REVOKE ALL ON FUNCTION {} FROM PUBLIC").format(signature))
            if function.definer:
                connection.execute(
                    sql.SQL("GRANT EXECUTE ON FUNCTION {} TO {}").format(
                        signature, sql.Identifier(binding["runtime_role"])
                    )
                )
        require(protected_state(connection) == prior)
        verify_schema(connection, binding)
