"""Unnumbered, caller-owned census installation; no terminal or enrollment write."""

from . import command_loader_schema as owner
from . import terminal_census_schema as schema


def migrate_case_terminal_census(connection, bindings, service, *, deployment_id, environment_id):
    domain, service = owner._authority(connection, bindings, service, deployment_id, environment_id)
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute("SET LOCAL idle_in_transaction_session_timeout='5s'")
    connection.execute("SET LOCAL transaction_timeout='10s'")
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration',0))"
    )
    arguments = dict(deployment_id=deployment_id, environment_id=environment_id)
    present = connection.execute(
        "SELECT EXISTS(SELECT 1 FROM pg_proc WHERE pronamespace='aep'::regnamespace "
        "AND proname='assert_case_terminal_census') OR EXISTS(SELECT 1 FROM pg_policy "
        "WHERE polname='case_terminal_census_scope')"
    ).fetchone()[0]
    if present:
        schema.verify_case_terminal_census(connection, bindings, service, **arguments)
        return
    schema.verify_predecessor(connection, bindings, service, **arguments)
    connection.execute(
        "LOCK TABLE aep.task_graph_revisions,aep.task_graph_contexts IN ACCESS EXCLUSIVE MODE"
    )
    schema.verify_predecessor(connection, bindings, service, **arguments)
    for statement in schema.declaration_statements(connection, domain, service):
        connection.execute(statement)
    schema.verify_case_terminal_census(connection, bindings, service, **arguments)


verify_case_terminal_census = schema.verify_case_terminal_census
