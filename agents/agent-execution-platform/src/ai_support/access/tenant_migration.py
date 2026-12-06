"""Migration 12: explicit tenant journals and monotonic membership tombstones."""

from psycopg import sql


def migrate_tenant_access(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=12").format(ledger)
    ).fetchone():
        return
    identity = (
        "tenant_id text NOT NULL, group_id text NOT NULL, user_id text NOT NULL, "
        "FOREIGN KEY (tenant_id,group_id) REFERENCES aep.groups(tenant_id,group_id), "
        "FOREIGN KEY (tenant_id,user_id) REFERENCES aep.principals(tenant_id,principal_id), "
    )
    journal = identity + (
        "event_id text NOT NULL, record jsonb NOT NULL CHECK (jsonb_typeof(record)='object'), "
        "PRIMARY KEY (tenant_id,event_id), UNIQUE (tenant_id,event_id,group_id,user_id), "
        "CHECK (record->>'tenant_id' IS NOT NULL AND record->>'tenant_id'=tenant_id), "
        "CHECK (record->>'event_id' IS NOT NULL AND record->>'event_id'=event_id), "
        "CHECK (record->>'resource_id' IS NOT NULL AND record->>'resource_id'=group_id)"
    )
    delivery = (
        ", CHECK (record->'scope'='{" + '"kind":"tenant"' + "}'::jsonb), "
        "CHECK (record->>'affected_user_id' IS NOT NULL AND record->>'affected_user_id'=user_id)"
    )
    tables = {
        "tenant_access_audit": journal
        + ", metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata)='object')",
        "tenant_access_outbox": journal
        + delivery
        + ", FOREIGN KEY (tenant_id,event_id,group_id,user_id) "
        "REFERENCES aep.tenant_access_audit(tenant_id,event_id,group_id,user_id)",
        "tenant_access_denials": journal
        + delivery
        + ", FOREIGN KEY (tenant_id,event_id,group_id,user_id) "
        "REFERENCES aep.tenant_access_outbox(tenant_id,event_id,group_id,user_id)",
        "tenant_access_membership_revisions": identity
        + "revision bigint NOT NULL CHECK (revision BETWEEN 1 AND 9007199254740991), "
        "PRIMARY KEY (tenant_id,group_id,user_id)",
    }
    for name, definition in tables.items():
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("CREATE TABLE {} ({})").format(table, sql.SQL(definition)))
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        predicate = sql.SQL("tenant_id=nullif(current_setting('aep.tenant_id',true),'')")
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table,
                predicate,
                predicate,
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT, INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(
        sql.SQL("GRANT UPDATE (revision) ON aep.tenant_access_membership_revisions TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE FUNCTION aep.tenant_membership_revision_monotonic() RETURNS trigger "
        "LANGUAGE plpgsql SET search_path=pg_catalog AS $$ BEGIN "
        "IF NEW.revision<>OLD.revision+1 THEN "
        "RAISE EXCEPTION 'Membership revision must advance once' USING ERRCODE='23514'; "
        "END IF; RETURN NEW; END $$"
    )
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.tenant_membership_revision_monotonic() FROM PUBLIC"
    )
    connection.execute(
        "CREATE TRIGGER tenant_membership_revision_monotonic BEFORE UPDATE "
        "ON aep.tenant_access_membership_revisions FOR EACH ROW "
        "EXECUTE FUNCTION aep.tenant_membership_revision_monotonic()"
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (12)").format(ledger))
