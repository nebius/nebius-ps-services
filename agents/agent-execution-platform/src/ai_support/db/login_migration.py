"""Append private login metadata without rehabilitating historical sessions."""

from psycopg import sql


def migrate_login(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=5").format(ledger)
    ).fetchone():
        return
    # Null remains null for old sessions. Only a new verified code flow may
    # establish creation authority and a process-pinned recovery generation.
    connection.execute("ALTER TABLE aep.sessions ADD COLUMN authentication_metadata jsonb")
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (5)").format(ledger))
