"""Migration 19: closed assignment events in the existing tenant journals."""

import re

from psycopg import sql

from ai_support.access.catalog_migration import EVENT_KEYS, META_KEYS

TABLES = ("tenant_access_audit", "tenant_access_outbox", "tenant_access_denials")
ROLE_KEYS = (
    "ARRAY['scope','group_id','affected_user_id','previous_tenant_authorization_revision',"
    "'tenant_authorization_revision','authority_scope','assignment_id','role_id','assignment_scope',"
    "'previous_project_authorization_revision','project_authorization_revision']"
)
ROLE_OPERATIONS = "('create_tenant_role_assignment','revoke_tenant_role_assignment')"


def owned_tables(connection):
    rows = connection.execute(
        "SELECT relname,pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname=ANY(%s)",
        (list(TABLES),),
    ).fetchall()
    if {name: (owner, enabled, forced) for name, owner, enabled, forced in rows} != {
        name: (True, True, True) for name in TABLES
    }:
        raise ValueError("Unexpected tenant journal ownership or row security")


def drop_original_check(connection, table, field, expected):
    rows = connection.execute(
        "SELECT conname,pg_get_constraintdef(oid),convalidated FROM pg_constraint "
        "WHERE conrelid=%s::regclass AND contype='c' AND conname<>'tenant_catalog_event_shape' "
        "AND strpos(pg_get_constraintdef(oid),%s)>0",
        ("aep." + table, field),
    ).fetchall()
    if len(rows) != 1 or not rows[0][2] or re.sub(r"[\s()]", "", rows[0][1]) != expected:
        raise ValueError("Unexpected tenant journal constraint")
    connection.execute(
        sql.SQL("ALTER TABLE aep.{} DROP CONSTRAINT {}").format(
            sql.Identifier(table), sql.Identifier(rows[0][0])
        )
    )


def migrate_tenant_assignments(connection, ledger, _runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=19").format(ledger)
    ).fetchone():
        return
    for table in TABLES:
        connection.execute(
            sql.SQL("LOCK TABLE aep.{} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(table))
        )
    owned_tables(connection)
    for table in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    # All tenants are visible only to this checked owner; runtime RLS stays enabled.
    if connection.execute(
        "SELECT 1 FROM aep.tenant_access_audit a WHERE EXISTS "
        "(SELECT 1 FROM jsonb_object_keys(a.metadata) k WHERE a.record ? k) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_outbox o LEFT JOIN aep.tenant_access_audit a "
        "ON a.tenant_id=o.tenant_id AND a.event_id=o.event_id AND a.group_id=o.group_id "
        "WHERE a.event_id IS NULL OR o.user_id IS DISTINCT FROM a.user_id "
        "OR o.record IS DISTINCT FROM (a.record || a.metadata) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_denials d LEFT JOIN aep.tenant_access_outbox o "
        "ON o.tenant_id=d.tenant_id AND o.event_id=d.event_id AND o.group_id=d.group_id "
        "WHERE o.event_id IS NULL OR d.user_id IS DISTINCT FROM o.user_id "
        "OR d.record IS DISTINCT FROM o.record LIMIT 1"
    ).fetchone():
        raise ValueError("Inconsistent tenant assignment history")
    for table in TABLES:
        drop_original_check(
            connection,
            table,
            "resource_id",
            "CHECKrecord->>'resource_id'::textISNOTNULLANDrecord->>'resource_id'::text=group_id",
        )
    drop_original_check(
        connection,
        "tenant_access_denials",
        "affected_user_id",
        "CHECKrecord->>'affected_user_id'::textISNOTNULLANDrecord->>'affected_user_id'::text=user_id",
    )
    connection.execute("ALTER TABLE aep.tenant_access_denials ALTER COLUMN user_id DROP NOT NULL")
    common = (
        "metadata->'scope'='{\"kind\":\"tenant\"}'::jsonb "
        "AND metadata->'group_id'=to_jsonb(group_id) "
        "AND jsonb_typeof(metadata->'previous_tenant_authorization_revision')='number' "
        "AND jsonb_typeof(metadata->'tenant_authorization_revision')='number' "
        "AND (metadata->>'previous_tenant_authorization_revision')::numeric>=0 "
        "AND mod((metadata->>'previous_tenant_authorization_revision')::numeric,1)=0 "
        "AND (metadata->>'tenant_authorization_revision')::numeric="
        "(metadata->>'previous_tenant_authorization_revision')::numeric+1 "
        f"AND record ?& {EVENT_KEYS} AND record - {EVENT_KEYS}='{{}}'::jsonb "
        "AND record->'tenant_id'=to_jsonb(tenant_id) AND record->'event_id'=to_jsonb(event_id) "
        "AND jsonb_typeof(record->'actor_id')='string' AND length(record->>'actor_id') BETWEEN 1 AND 512 "
        "AND jsonb_typeof(record->'occurred_at')='string' AND length(record->>'occurred_at')>0 "
        "AND jsonb_typeof(record->'revision')='number' "
        "AND (record->>'revision')::numeric BETWEEN 1 AND 9007199254740991 "
        "AND mod((record->>'revision')::numeric,1)=0 AND record->>'outcome'='succeeded' "
        "AND jsonb_typeof(record->'changed_permissions')='array' "
    )
    old = (
        f"metadata ?& {META_KEYS} AND metadata - {META_KEYS}='{{}}'::jsonb "
        "AND record->'resource_id'=to_jsonb(group_id) AND "
        "((user_id IS NULL AND record->>'operation' IN ('create_accessgroup','update_accessgroup') "
        "AND metadata->'affected_user_id'='null'::jsonb AND metadata->>'authority_scope'='tenant_catalog' "
        "AND record->'changed_permissions'='[]'::jsonb) OR "
        "(user_id IS NOT NULL AND record->>'operation'='set_access_membership' "
        "AND metadata->'affected_user_id'=to_jsonb(user_id) "
        "AND metadata->>'authority_scope'='tenant_and_project_projections'))"
    )
    role = (
        f"metadata ?& {ROLE_KEYS} AND metadata - {ROLE_KEYS}='{{}}'::jsonb "
        f"AND user_id IS NULL AND record->>'operation' IN {ROLE_OPERATIONS} "
        "AND metadata->'affected_user_id'='null'::jsonb "
        "AND metadata->>'authority_scope'='tenant_role_assignment' "
        "AND jsonb_typeof(metadata->'assignment_id')='string' "
        "AND length(metadata->>'assignment_id') BETWEEN 1 AND 512 "
        "AND record->'resource_id'=metadata->'assignment_id' "
        "AND jsonb_typeof(metadata->'role_id')='string' AND length(metadata->>'role_id') BETWEEN 1 AND 512 "
        'AND ((metadata->\'assignment_scope\'=\'{"kind":"tenant","application_project_id":null}\'::jsonb '
        "AND metadata->'previous_project_authorization_revision'='null'::jsonb "
        "AND metadata->'project_authorization_revision'='null'::jsonb) OR "
        "((metadata->'assignment_scope') ?& ARRAY['kind','application_project_id'] "
        "AND (metadata->'assignment_scope') - ARRAY['kind','application_project_id']='{}'::jsonb "
        "AND metadata->'assignment_scope'->>'kind'='project' "
        "AND jsonb_typeof(metadata->'assignment_scope'->'application_project_id')='string' "
        "AND length(metadata->'assignment_scope'->>'application_project_id') BETWEEN 1 AND 512 "
        "AND jsonb_typeof(metadata->'previous_project_authorization_revision')='number' "
        "AND jsonb_typeof(metadata->'project_authorization_revision')='number' "
        "AND (metadata->>'previous_project_authorization_revision')::numeric>=0 "
        "AND mod((metadata->>'previous_project_authorization_revision')::numeric,1)=0 "
        "AND (metadata->>'project_authorization_revision')::numeric="
        "(metadata->>'previous_project_authorization_revision')::numeric+1))"
    )
    connection.execute(
        "ALTER TABLE aep.tenant_access_audit DROP CONSTRAINT tenant_catalog_event_shape, "
        "ADD CONSTRAINT tenant_assignment_event_shape CHECK (("
        + common
        + "AND (("
        + old
        + ") OR ("
        + role
        + "))) IS TRUE)"
    )
    connection.execute(
        "ALTER TABLE aep.tenant_access_outbox ADD CONSTRAINT tenant_assignment_parent "
        "UNIQUE (tenant_id,event_id,group_id)"
    )
    connection.execute(
        "ALTER TABLE aep.tenant_access_denials ADD CONSTRAINT tenant_assignment_parent "
        "FOREIGN KEY (tenant_id,event_id,group_id) "
        "REFERENCES aep.tenant_access_outbox(tenant_id,event_id,group_id), "
        "ADD CONSTRAINT tenant_assignment_denial_shape CHECK (((user_id IS NOT NULL "
        "AND record->>'operation'='set_access_membership' AND record->'resource_id'=to_jsonb(group_id) "
        "AND record->'affected_user_id'=to_jsonb(user_id)) OR (user_id IS NULL "
        "AND record->>'operation'='revoke_tenant_role_assignment' "
        "AND record->'affected_user_id'='null'::jsonb "
        "AND record->>'authority_scope'='tenant_role_assignment' "
        "AND record->'resource_id'=record->'assignment_id')) IS TRUE)"
    )
    connection.execute(
        "CREATE FUNCTION aep.tenant_denial_matches_outbox() RETURNS trigger "
        "LANGUAGE plpgsql SET search_path=pg_catalog AS $$ DECLARE expected jsonb; BEGIN "
        "SELECT record INTO expected FROM aep.tenant_access_outbox "
        "WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id AND group_id=NEW.group_id "
        "AND user_id IS NOT DISTINCT FROM NEW.user_id; "
        "IF NOT FOUND OR NEW.record IS DISTINCT FROM expected THEN "
        "RAISE EXCEPTION 'Tenant denial delivery mismatch' USING ERRCODE='23514'; "
        "END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.tenant_denial_matches_outbox() FROM PUBLIC")
    connection.execute(
        "CREATE TRIGGER tenant_denial_matches_outbox BEFORE INSERT ON aep.tenant_access_denials "
        "FOR EACH ROW EXECUTE FUNCTION aep.tenant_denial_matches_outbox()"
    )
    for table in TABLES:
        connection.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    owned_tables(connection)
    constraints = connection.execute(
        "SELECT c.relname,k.conname,k.contype,k.convalidated FROM pg_constraint k "
        "JOIN pg_class c ON c.oid=k.conrelid WHERE c.relnamespace='aep'::regnamespace "
        "AND c.relname=ANY(%s) AND k.conname IN "
        "('tenant_assignment_parent','tenant_assignment_event_shape','tenant_assignment_denial_shape')",
        (list(TABLES),),
    ).fetchall()
    if set(constraints) != {
        ("tenant_access_audit", "tenant_assignment_event_shape", "c", True),
        ("tenant_access_outbox", "tenant_assignment_parent", "u", True),
        ("tenant_access_denials", "tenant_assignment_parent", "f", True),
        ("tenant_access_denials", "tenant_assignment_denial_shape", "c", True),
    }:
        raise ValueError("Tenant assignment constraints were not validated")
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (19)").format(ledger))
