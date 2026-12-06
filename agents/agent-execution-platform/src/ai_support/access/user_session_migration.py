"""Migration 37: closed user-session denial events in the tenant journals."""

from psycopg import sql

from .assignment_migration import TABLES, owned_tables
from .catalog_migration import EVENT_KEYS

USER_KEYS = (
    "ARRAY['scope','group_id','affected_user_id','authority_scope',"
    "'previous_tenant_authorization_revision','tenant_authorization_revision',"
    "'previous_principal_authorization_revision','principal_authorization_revision']"
)


def extend_shape(db, table, old_name, new_name, branch):
    # Retain the installed validated predecessor predicate verbatim. Only the
    # checked migration owner can change pg_constraint; this is not caller SQL.
    rows = db.execute(
        "SELECT pg_get_expr(conbin,conrelid),convalidated FROM pg_constraint "
        "WHERE conrelid=%s::regclass AND conname=%s AND contype='c'",
        ("aep." + table, old_name),
    ).fetchall()
    if len(rows) != 1 or not rows[0][1] or not rows[0][0]:
        raise ValueError("Unexpected tenant predecessor shape")
    db.execute(
        sql.SQL(
            "ALTER TABLE aep.{} DROP CONSTRAINT {}, ADD CONSTRAINT {} CHECK "
            "(((group_id IS NOT NULL AND ({})) OR ({})) IS TRUE)"
        ).format(
            sql.Identifier(table),
            sql.Identifier(old_name),
            sql.Identifier(new_name),
            sql.SQL(rows[0][0]),
            sql.SQL(branch),
        )
    )


def migrate_user_sessions(db, ledger, _runtime):
    if db.execute(sql.SQL("SELECT version FROM {} WHERE version=37").format(ledger)).fetchone():
        return
    for table in TABLES:
        db.execute(
            sql.SQL("LOCK TABLE aep.{} IN ACCESS EXCLUSIVE MODE").format(sql.Identifier(table))
        )
    owned_tables(db)
    for table in TABLES:
        db.execute(
            sql.SQL("ALTER TABLE aep.{} NO FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    if db.execute(
        "SELECT 1 FROM aep.tenant_access_audit a WHERE a.group_id IS NULL OR EXISTS "
        "(SELECT 1 FROM jsonb_object_keys(a.metadata) k WHERE a.record ? k) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_outbox o LEFT JOIN aep.tenant_access_audit a "
        "ON a.tenant_id=o.tenant_id AND a.event_id=o.event_id "
        "WHERE a.event_id IS NULL OR o.group_id IS DISTINCT FROM a.group_id "
        "OR o.user_id IS DISTINCT FROM a.user_id OR o.record IS DISTINCT FROM (a.record || a.metadata) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_denials d LEFT JOIN aep.tenant_access_outbox o "
        "ON o.tenant_id=d.tenant_id AND o.event_id=d.event_id "
        "WHERE o.event_id IS NULL OR d.group_id IS DISTINCT FROM o.group_id "
        "OR d.user_id IS DISTINCT FROM o.user_id OR d.record IS DISTINCT FROM o.record LIMIT 1"
    ).fetchone():
        raise ValueError("Inconsistent tenant session-revocation history")
    for table in TABLES:
        db.execute(
            sql.SQL("ALTER TABLE aep.{} ALTER COLUMN group_id DROP NOT NULL").format(
                sql.Identifier(table)
            )
        )
    branch = (
        "group_id IS NULL AND user_id IS NOT NULL "
        f"AND record ?& {EVENT_KEYS} AND record - {EVENT_KEYS}='{{}}'::jsonb "
        f"AND metadata ?& {USER_KEYS} AND metadata - {USER_KEYS}='{{}}'::jsonb "
        "AND record->'tenant_id'=to_jsonb(tenant_id) AND record->'event_id'=to_jsonb(event_id) "
        "AND record->'resource_id'=to_jsonb(user_id) "
        "AND record->>'operation'='revoke_access_user_sessions' "
        "AND record->>'outcome'='succeeded' AND record->'changed_permissions'='[]'::jsonb "
        "AND jsonb_typeof(record->'actor_id')='string' AND length(record->>'actor_id') BETWEEN 1 AND 512 "
        "AND jsonb_typeof(record->'occurred_at')='string' AND length(record->>'occurred_at')>0 "
        "AND metadata->'scope'='{\"kind\":\"tenant\"}'::jsonb "
        "AND metadata->'group_id'='null'::jsonb AND metadata->'affected_user_id'=to_jsonb(user_id) "
        "AND metadata->>'authority_scope'='tenant_user_sessions' "
        "AND record->'revision'=metadata->'principal_authorization_revision' "
    )
    for prefix in ("tenant", "principal"):
        before = "previous_" + prefix + "_authorization_revision"
        after = prefix + "_authorization_revision"
        branch += (
            f"AND jsonb_typeof(metadata->'{before}')='number' "
            f"AND jsonb_typeof(metadata->'{after}')='number' "
            f"AND (metadata->>'{before}')::numeric BETWEEN 0 AND 9007199254740990 "
            f"AND mod((metadata->>'{before}')::numeric,1)=0 "
            f"AND (metadata->>'{after}')::numeric=(metadata->>'{before}')::numeric+1 "
        )
    extend_shape(
        db,
        "tenant_access_audit",
        "tenant_assignment_event_shape",
        "tenant_user_event_shape",
        branch,
    )
    extend_shape(
        db,
        "tenant_access_denials",
        "tenant_assignment_denial_shape",
        "tenant_user_denial_shape",
        "group_id IS NULL AND user_id IS NOT NULL "
        "AND record->>'operation'='revoke_access_user_sessions' "
        "AND record->>'authority_scope'='tenant_user_sessions' "
        "AND record->'resource_id'=to_jsonb(user_id) AND record->'affected_user_id'=to_jsonb(user_id)",
    )
    for child, parent in (
        ("tenant_access_outbox", "tenant_access_audit"),
        ("tenant_access_denials", "tenant_access_outbox"),
    ):
        db.execute(
            sql.SQL(
                "ALTER TABLE aep.{} ADD CONSTRAINT tenant_user_event_parent "
                "FOREIGN KEY (tenant_id,event_id) REFERENCES aep.{}(tenant_id,event_id)"
            ).format(
                sql.Identifier(child),
                sql.Identifier(parent),
            )
        )
    for function, parent, expression in (
        ("tenant_outbox_matches_audit", "tenant_access_audit", "record || metadata"),
        ("tenant_denial_matches_outbox", "tenant_access_outbox", "record"),
    ):
        db.execute(
            sql.SQL(
                "CREATE OR REPLACE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql "
                "SET search_path=pg_catalog AS $$ DECLARE expected jsonb; BEGIN "
                "SELECT {} INTO expected FROM aep.{} WHERE tenant_id=NEW.tenant_id "
                "AND event_id=NEW.event_id AND group_id IS NOT DISTINCT FROM NEW.group_id "
                "AND user_id IS NOT DISTINCT FROM NEW.user_id; "
                "IF NOT FOUND OR NEW.record IS DISTINCT FROM expected THEN "
                "RAISE EXCEPTION 'Tenant journal delivery mismatch' USING ERRCODE='23514'; "
                "END IF; RETURN NEW; END $$"
            ).format(sql.Identifier(function), sql.SQL(expression), sql.Identifier(parent))
        )
        db.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(function))
        )
    for table in TABLES:
        db.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    owned_tables(db)
    found = db.execute(
        "SELECT c.relname,k.conname,k.contype,k.convalidated FROM pg_constraint k "
        "JOIN pg_class c ON c.oid=k.conrelid WHERE c.relnamespace='aep'::regnamespace "
        "AND k.conname IN ('tenant_user_event_shape','tenant_user_denial_shape','tenant_user_event_parent')"
    ).fetchall()
    if set(found) != {
        ("tenant_access_audit", "tenant_user_event_shape", "c", True),
        ("tenant_access_denials", "tenant_user_denial_shape", "c", True),
        ("tenant_access_outbox", "tenant_user_event_parent", "f", True),
        ("tenant_access_denials", "tenant_user_event_parent", "f", True),
    }:
        raise ValueError("Tenant session constraints were not validated")
    db.execute(sql.SQL("INSERT INTO {}(version) VALUES (37)").format(ledger))
