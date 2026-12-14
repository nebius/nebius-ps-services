"""Migration 49: require original activity evidence, with no historical backfill."""

from psycopg import sql


def migrate_session_activity(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=49").format(ledger)
    ).fetchone():
        return
    owned = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.sessions'::regclass"
    ).fetchone()
    if owned != (True, True, True):
        raise ValueError("Unexpected session ownership or row security")
    connection.execute(
        "CREATE TABLE aep.session_activity (tenant_id text NOT NULL,session_hash text NOT NULL,"
        "idle_expires_at timestamptz NOT NULL CHECK (isfinite(idle_expires_at)),"
        "PRIMARY KEY (tenant_id,session_hash),FOREIGN KEY (tenant_id,session_hash) "
        "REFERENCES aep.sessions(tenant_id,session_hash))"
    )
    connection.execute("ALTER TABLE aep.session_activity ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.session_activity FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY tenant_scope ON aep.session_activity "
        "USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'')) "
        "WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    connection.execute("REVOKE ALL ON aep.session_activity FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT,UPDATE(idle_expires_at) ON aep.session_activity TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (49)").format(ledger))
