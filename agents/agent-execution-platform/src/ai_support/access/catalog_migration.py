"""Migration 16: closed catalog events in the existing tenant journal."""

import re

from psycopg import sql

TABLES = ("tenant_access_audit", "tenant_access_outbox")
META_KEYS = (
    "ARRAY['scope','group_id','affected_user_id','previous_tenant_authorization_revision',"
    "'tenant_authorization_revision','authority_scope']"
)
EVENT_KEYS = (
    "ARRAY['event_id','tenant_id','actor_id','operation','outcome','resource_id',"
    "'revision','occurred_at','changed_permissions']"
)


def owned_forced_tables(connection):
    rows = connection.execute(
        "SELECT relname,pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(TABLES),),
    ).fetchall()
    if {name: (owner, enabled, forced) for name, owner, enabled, forced in rows} != {
        name: (True, True, True) for name in TABLES
    }:
        raise ValueError("Unexpected tenant journal ownership or row security")


def migrate_tenant_catalog(connection, ledger, _runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=16").format(ledger)
    ).fetchone():
        return
    # One lock order, held by the existing migration transaction through its commit.
    connection.execute("LOCK TABLE aep.tenant_access_audit IN ACCESS EXCLUSIVE MODE")
    connection.execute("LOCK TABLE aep.tenant_access_outbox IN ACCESS EXCLUSIVE MODE")
    owned_forced_tables(connection)
    for name in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(name))
        )
    # RLS remains enabled. Only the checked table owner can now inspect ALL tenants;
    # ordinary owner SELECT under FORCE would silently miss historical corruption.
    if connection.execute(
        "SELECT 1 FROM aep.tenant_access_audit a "
        "WHERE EXISTS (SELECT 1 FROM jsonb_object_keys(a.metadata) k WHERE a.record ? k) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_outbox o "
        "LEFT JOIN aep.tenant_access_audit a ON a.tenant_id=o.tenant_id "
        "AND a.event_id=o.event_id AND a.group_id=o.group_id "
        "WHERE a.event_id IS NULL OR o.user_id IS DISTINCT FROM a.user_id "
        "OR o.record IS DISTINCT FROM (a.record || a.metadata) LIMIT 1"
    ).fetchone():
        raise ValueError("Inconsistent tenant journal history")

    # Replace only migration 12's nonnullable affected-user check, retaining its
    # group/resource/tenant checks, membership foreign keys and append-only grants.
    previous = connection.execute(
        "SELECT conname,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
        "WHERE conrelid='aep.tenant_access_outbox'::regclass AND contype='c' "
        "AND strpos(pg_get_constraintdef(oid),'affected_user_id')>0"
    ).fetchall()
    expected = (
        "CHECKrecord->>'affected_user_id'::textISNOTNULL"
        "ANDrecord->>'affected_user_id'::text=user_id"
    )
    if (
        len(previous) != 1
        or re.sub(r"[\s()]", "", previous[0][1]) != expected
        or not previous[0][2]
    ):
        raise ValueError("Unexpected tenant journal user constraint")
    connection.execute(
        sql.SQL("ALTER TABLE aep.tenant_access_outbox DROP CONSTRAINT {}").format(
            sql.Identifier(previous[0][0])
        )
    )
    for name in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} ALTER COLUMN user_id DROP NOT NULL").format(
                sql.Identifier(name)
            )
        )
    common = (
        f"metadata ?& {META_KEYS} AND metadata - {META_KEYS}='{{}}'::jsonb "
        "AND metadata->'scope'='{\"kind\":\"tenant\"}'::jsonb "
        "AND metadata->'group_id'=to_jsonb(group_id) "
        "AND jsonb_typeof(metadata->'previous_tenant_authorization_revision')='number' "
        "AND jsonb_typeof(metadata->'tenant_authorization_revision')='number' "
        "AND (metadata->>'previous_tenant_authorization_revision')::numeric>=0 "
        "AND mod((metadata->>'previous_tenant_authorization_revision')::numeric,1)=0 "
        "AND (metadata->>'tenant_authorization_revision')::numeric="
        "(metadata->>'previous_tenant_authorization_revision')::numeric+1 "
        f"AND record ?& {EVENT_KEYS} AND record - {EVENT_KEYS}='{{}}'::jsonb "
        "AND record->'tenant_id'=to_jsonb(tenant_id) "
        "AND record->'event_id'=to_jsonb(event_id) "
        "AND record->'resource_id'=to_jsonb(group_id) "
        "AND jsonb_typeof(record->'actor_id')='string' "
        "AND length(record->>'actor_id') BETWEEN 1 AND 512 "
        "AND jsonb_typeof(record->'occurred_at')='string' "
        "AND length(record->>'occurred_at')>0 "
        "AND jsonb_typeof(record->'revision')='number' "
        "AND (record->>'revision')::numeric BETWEEN 1 AND 9007199254740991 "
        "AND mod((record->>'revision')::numeric,1)=0 "
        "AND record->>'outcome'='succeeded' "
        "AND jsonb_typeof(record->'changed_permissions')='array' "
    )
    branches = (
        "((user_id IS NULL AND record->>'operation' IN ('create_accessgroup','update_accessgroup') "
        "AND metadata->'affected_user_id'='null'::jsonb "
        "AND metadata->>'authority_scope'='tenant_catalog' "
        "AND record->'changed_permissions'='[]'::jsonb) "
        "OR (user_id IS NOT NULL AND record->>'operation'='set_access_membership' "
        "AND metadata->'affected_user_id'=to_jsonb(user_id) "
        "AND metadata->>'authority_scope'='tenant_and_project_projections'))"
    )
    connection.execute(
        "ALTER TABLE aep.tenant_access_audit ADD CONSTRAINT tenant_catalog_event_shape CHECK (("
        + common
        + "AND "
        + branches
        + ") IS TRUE), ADD CONSTRAINT tenant_catalog_parent UNIQUE (tenant_id,event_id,group_id)"
    )
    connection.execute(
        "ALTER TABLE aep.tenant_access_outbox ADD CONSTRAINT tenant_catalog_parent "
        "FOREIGN KEY (tenant_id,event_id,group_id) "
        "REFERENCES aep.tenant_access_audit(tenant_id,event_id,group_id)"
    )
    connection.execute(
        "CREATE FUNCTION aep.tenant_outbox_matches_audit() RETURNS trigger "
        "LANGUAGE plpgsql SET search_path=pg_catalog AS $$ DECLARE expected jsonb; BEGIN "
        "SELECT record || metadata INTO expected FROM aep.tenant_access_audit "
        "WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id AND group_id=NEW.group_id "
        "AND user_id IS NOT DISTINCT FROM NEW.user_id; "
        "IF NOT FOUND OR NEW.record IS DISTINCT FROM expected THEN "
        "RAISE EXCEPTION 'Tenant journal delivery mismatch' USING ERRCODE='23514'; "
        "END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.tenant_outbox_matches_audit() FROM PUBLIC")
    connection.execute(
        "CREATE TRIGGER tenant_outbox_matches_audit BEFORE INSERT ON aep.tenant_access_outbox "
        "FOR EACH ROW EXECUTE FUNCTION aep.tenant_outbox_matches_audit()"
    )
    for name in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(name))
        )
    owned_forced_tables(connection)
    constraints = connection.execute(
        "SELECT c.relname,k.conname,k.contype,k.convalidated FROM pg_constraint k "
        "JOIN pg_class c ON c.oid=k.conrelid WHERE c.relnamespace='aep'::regnamespace "
        "AND c.relname=ANY(%s) AND k.conname IN ('tenant_catalog_parent','tenant_catalog_event_shape')",
        (list(TABLES),),
    ).fetchall()
    if set(constraints) != {
        ("tenant_access_audit", "tenant_catalog_event_shape", "c", True),
        ("tenant_access_audit", "tenant_catalog_parent", "u", True),
        ("tenant_access_outbox", "tenant_catalog_parent", "f", True),
    }:
        raise ValueError("Tenant journal constraints were not validated")
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (16)").format(ledger))
