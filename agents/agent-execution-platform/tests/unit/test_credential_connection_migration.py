"""Migration entrypoint replay and quoted owner boundaries; SQL behavior is native-tested."""

from types import SimpleNamespace

import pytest
from psycopg import sql

from ai_support.credential_connections.migration import migrate_connection_reservations


class Recorder:
    def __init__(self, applied=False, fail_at=None):
        self.applied, self.fail_at, self.statements = applied, fail_at, []

    def execute(self, statement):
        text = statement if isinstance(statement, str) else statement.as_string()
        self.statements.append(text)
        if self.fail_at and self.fail_at in text:
            raise RuntimeError("declared migration failure")
        return SimpleNamespace(fetchone=lambda: (22,) if self.applied else None)


def test_already_applied_migration_performs_no_grants_or_schema_changes():
    connection = Recorder(applied=True)
    migrate_connection_reservations(connection, sql.Identifier("aep", "ledger"), "runtime")
    assert connection.statements == ['SELECT version FROM "aep"."ledger" WHERE version=22']


def test_failed_ddl_never_records_success():
    connection = Recorder(fail_at="CREATE TRIGGER")
    with pytest.raises(RuntimeError, match="declared migration failure"):
        migrate_connection_reservations(connection, sql.Identifier("aep", "ledger"), "runtime")
    assert not any("VALUES (22)" in statement for statement in connection.statements)


def test_runtime_identifier_is_quoted_and_immutable_permissions_are_narrow():
    connection = Recorder()
    migrate_connection_reservations(connection, sql.Identifier("aep", "ledger"), 'runtime"odd')
    grants = [statement for statement in connection.statements if statement.startswith("GRANT")]
    assert grants == ['GRANT SELECT, INSERT ON aep.credential_connections TO "runtime""odd"']
    assert (
        len(
            [
                statement
                for statement in connection.statements
                if statement.startswith("CREATE TABLE")
            ]
        )
        == 1
    )
    assert connection.statements[-1] == 'INSERT INTO "aep"."ledger"(version) VALUES (22)'
