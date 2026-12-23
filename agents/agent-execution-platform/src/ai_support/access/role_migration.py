"""Migration 39: tenant-owned custom roles and exact role-definition journals."""

import json

from psycopg import sql

from ai_support.access.assignment_migration import TABLES, owned_tables
from ai_support.access.catalog_migration import EVENT_KEYS
from ai_support.contracts import DATA

META_KEYS = (
    "ARRAY['scope','group_id','affected_user_id','authority_scope','role_id','role_scope',"
    "'previous_role_scope','previous_role_revision','removed_permissions',"
    "'previous_tenant_authorization_revision','tenant_authorization_revision']"
)
OPERATIONS = "('create_accessrole','update_accessrole','delete_accessrole')"


def extend_shape(db, table, predecessor, name, branch):
    rows = db.execute(
        "SELECT pg_get_expr(conbin,conrelid),convalidated FROM pg_constraint "
        "WHERE conrelid=%s::regclass AND conname=%s AND contype='c'",
        ("aep." + table, predecessor),
    ).fetchall()
    if len(rows) != 1 or not rows[0][1] or not rows[0][0]:
        raise ValueError("Unexpected tenant role predecessor shape")
    # Preserve the complete predecessor, including M37's null-group user events.
    db.execute(
        sql.SQL(
            "ALTER TABLE aep.{} DROP CONSTRAINT {}, ADD CONSTRAINT {} "
            "CHECK ((({}) OR ({})) IS TRUE)"
        ).format(
            sql.Identifier(table),
            sql.Identifier(predecessor),
            sql.Identifier(name),
            sql.SQL(rows[0][0]),
            sql.SQL(branch),
        )
    )


def migrate_custom_roles(db, ledger, runtime):
    if db.execute(sql.SQL("SELECT version FROM {} WHERE version=39").format(ledger)).fetchone():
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
        "SELECT 1 FROM aep.tenant_access_audit a WHERE EXISTS "
        "(SELECT 1 FROM jsonb_object_keys(a.metadata) k WHERE a.record ? k) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_outbox o LEFT JOIN aep.tenant_access_audit a "
        "ON a.tenant_id=o.tenant_id AND a.event_id=o.event_id WHERE a.event_id IS NULL "
        "OR o.group_id IS DISTINCT FROM a.group_id OR o.user_id IS DISTINCT FROM a.user_id "
        "OR o.record IS DISTINCT FROM (a.record || a.metadata) "
        "UNION ALL SELECT 1 FROM aep.tenant_access_denials d LEFT JOIN aep.tenant_access_outbox o "
        "ON o.tenant_id=d.tenant_id AND o.event_id=d.event_id WHERE o.event_id IS NULL "
        "OR d.group_id IS DISTINCT FROM o.group_id OR d.user_id IS DISTINCT FROM o.user_id "
        "OR d.record IS DISTINCT FROM o.record LIMIT 1"
    ).fetchone():
        raise ValueError("Inconsistent tenant custom-role history")
    catalog = json.loads((DATA / "human-access.json").read_text())
    allowed = {
        scope: [
            p["key"]
            for p in catalog["permissions"]
            if p["scope"] == scope and p["custom_assignable"]
        ]
        for scope in ("tenant", "project")
    }
    db.execute(
        sql.SQL("""
        CREATE FUNCTION aep.custom_role_permissions_valid(role_scope text, permissions jsonb)
        RETURNS boolean LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $fn$
        BEGIN
          IF jsonb_typeof(permissions) IS DISTINCT FROM 'array' THEN RETURN false; END IF;
          RETURN role_scope IN ('tenant','project') AND jsonb_array_length(permissions)<=44
            AND permissions <@ CASE role_scope WHEN 'tenant' THEN {}::jsonb ELSE {}::jsonb END
            AND (SELECT count(*)=count(DISTINCT value) FROM jsonb_array_elements(permissions));
        END $fn$
    """).format(
            sql.Literal(json.dumps(allowed["tenant"])), sql.Literal(json.dumps(allowed["project"]))
        )
    )
    builtins = [row["role_id"] for row in catalog["builtin_roles"]]
    db.execute(
        sql.SQL("""
        CREATE TABLE aep.custom_access_roles (
          tenant_id text NOT NULL REFERENCES aep.tenants(tenant_id),
          role_id text NOT NULL CHECK(length(role_id) BETWEEN 1 AND 512),
          scope text NOT NULL CHECK(scope IN ('tenant','project')),
          revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
          deleted boolean NOT NULL DEFAULT false,
          record jsonb NOT NULL, page_key bytea NOT NULL,
          PRIMARY KEY(tenant_id,role_id), UNIQUE(tenant_id,page_key),
          CHECK(NOT role_id=ANY({}::text[])),
          CHECK(page_key=sha256(convert_to(role_id,'UTF8'))),
          CONSTRAINT custom_role_shape CHECK ((
            record ?& ARRAY['tenant_id','role_id','scope','revision','name','kind','permissions']
            AND record - ARRAY['tenant_id','role_id','scope','revision','name','kind','permissions']='{{}}'::jsonb
            AND record->'tenant_id'=to_jsonb(tenant_id) AND record->'role_id'=to_jsonb(role_id)
            AND record->'scope'=to_jsonb(scope) AND record->'revision'=to_jsonb(revision)
            AND record->>'kind'='custom' AND jsonb_typeof(record->'name')='string'
            AND length(record->>'name') BETWEEN 1 AND 512 AND length(btrim(record->>'name'))>0
            AND aep.custom_role_permissions_valid(scope,record->'permissions')) IS TRUE)
        )
    """).format(sql.Literal(builtins))
    )
    db.execute("ALTER TABLE aep.custom_access_roles ENABLE ROW LEVEL SECURITY")
    db.execute("ALTER TABLE aep.custom_access_roles FORCE ROW LEVEL SECURITY")
    db.execute(
        "CREATE POLICY scoped ON aep.custom_access_roles USING "
        "(tenant_id=nullif(current_setting('aep.tenant_id',true),'')) "
        "WITH CHECK(tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    db.execute(
        sql.SQL(
            "GRANT SELECT,INSERT,UPDATE(scope,revision,deleted,record) "
            "ON aep.custom_access_roles TO {}"
        ).format(sql.Identifier(runtime))
    )
    db.execute("""
        CREATE FUNCTION aep.custom_role_transition() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog AS $fn$ BEGIN
          IF TG_OP='INSERT' THEN
            IF NEW.revision<>1 OR NEW.deleted THEN RAISE EXCEPTION 'Invalid initial role'; END IF;
          ELSE
            IF OLD.deleted OR NEW.tenant_id<>OLD.tenant_id OR NEW.role_id<>OLD.role_id
              OR NEW.page_key<>OLD.page_key OR NEW.revision<>OLD.revision+1
              OR (NEW.deleted AND NEW.record-'revision'<>OLD.record-'revision') THEN
              RAISE EXCEPTION 'Invalid role transition'; END IF;
            IF (NEW.deleted OR NEW.scope<>OLD.scope) AND EXISTS(
              SELECT 1 FROM aep.role_assignments WHERE tenant_id=OLD.tenant_id AND role_id=OLD.role_id
            ) THEN RAISE EXCEPTION 'Assigned role transition'; END IF;
          END IF;
          RETURN NEW;
        END $fn$;
        CREATE TRIGGER custom_role_transition BEFORE INSERT OR UPDATE ON aep.custom_access_roles
        FOR EACH ROW EXECUTE FUNCTION aep.custom_role_transition()
    """)
    branch = (
        "group_id IS NULL AND user_id IS NULL "
        f"AND record ?& {EVENT_KEYS} AND record - {EVENT_KEYS}='{{}}'::jsonb "
        f"AND metadata ?& {META_KEYS} AND metadata - {META_KEYS}='{{}}'::jsonb "
        "AND record->'tenant_id'=to_jsonb(tenant_id) AND record->'event_id'=to_jsonb(event_id) "
        "AND record->'resource_id'=metadata->'role_id' "
        f"AND record->>'operation' IN {OPERATIONS} AND record->>'outcome'='succeeded' "
        "AND jsonb_typeof(record->'actor_id')='string' AND length(record->>'actor_id') BETWEEN 1 AND 512 "
        "AND jsonb_typeof(record->'occurred_at')='string' AND length(record->>'occurred_at')>0 "
        "AND metadata->'scope'='{\"kind\":\"tenant\"}'::jsonb "
        "AND metadata->'group_id'='null'::jsonb AND metadata->'affected_user_id'='null'::jsonb "
        "AND metadata->>'authority_scope'='tenant_role_definition' "
        "AND jsonb_typeof(metadata->'role_id')='string' AND length(metadata->>'role_id') BETWEEN 1 AND 512 "
        "AND metadata->>'role_scope' IN ('tenant','project') "
        "AND ((record->>'operation'='create_accessrole' AND metadata->'previous_role_scope'='null'::jsonb "
        "AND metadata->'previous_role_revision'='0'::jsonb AND metadata->'removed_permissions'='[]'::jsonb) "
        "OR (record->>'operation'<>'create_accessrole' AND metadata->>'previous_role_scope' IN ('tenant','project') "
        "AND (metadata->>'previous_role_revision')::numeric>=1)) "
        "AND jsonb_typeof(metadata->'previous_role_revision')='number' "
        "AND mod((metadata->>'previous_role_revision')::numeric,1)=0 "
        "AND jsonb_typeof(record->'revision')='number' "
        "AND (record->>'revision')::numeric=(metadata->>'previous_role_revision')::numeric+1 "
        "AND (record->>'revision')::numeric BETWEEN 1 AND 9007199254740991 "
        "AND jsonb_typeof(record->'changed_permissions')='array' "
        "AND jsonb_typeof(metadata->'removed_permissions')='array' "
        "AND (metadata->'removed_permissions') <@ (record->'changed_permissions') "
        "AND jsonb_typeof(metadata->'previous_tenant_authorization_revision')='number' "
        "AND jsonb_typeof(metadata->'tenant_authorization_revision')='number' "
        "AND (metadata->>'previous_tenant_authorization_revision')::numeric BETWEEN 0 AND 9007199254740990 "
        "AND mod((metadata->>'previous_tenant_authorization_revision')::numeric,1)=0 "
        "AND (metadata->>'tenant_authorization_revision')::numeric="
        "(metadata->>'previous_tenant_authorization_revision')::numeric+1"
    )
    allowed_changes = sql.Literal(
        json.dumps(sorted(set(allowed["tenant"] + allowed["project"])))
    ).as_string()
    branch += f" AND (record->'changed_permissions') <@ {allowed_changes}::jsonb"
    extend_shape(
        db, "tenant_access_audit", "tenant_user_event_shape", "tenant_role_event_shape", branch
    )
    extend_shape(
        db,
        "tenant_access_denials",
        "tenant_user_denial_shape",
        "tenant_role_denial_shape",
        "group_id IS NULL AND user_id IS NULL AND record->>'authority_scope'='tenant_role_definition' "
        "AND record->>'operation' IN ('update_accessrole','delete_accessrole') "
        "AND jsonb_array_length(record->'removed_permissions')>0",
    )
    db.execute("""
        CREATE FUNCTION aep.tenant_role_event_current() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog AS $fn$ BEGIN
          IF NEW.metadata->>'authority_scope'='tenant_role_definition' AND NOT EXISTS(
            SELECT 1 FROM aep.custom_access_roles r JOIN aep.tenants t USING(tenant_id)
            WHERE r.tenant_id=NEW.tenant_id AND r.role_id=NEW.record->>'resource_id'
              AND to_jsonb(r.revision)=NEW.record->'revision'
              AND to_jsonb(r.scope)=NEW.metadata->'role_scope'
              AND r.deleted=(NEW.record->>'operation'='delete_accessrole')
              AND to_jsonb(t.authorization_revision)=NEW.metadata->'tenant_authorization_revision'
          ) THEN RAISE EXCEPTION 'Invalid role event parent'; END IF;
          RETURN NEW;
        END $fn$;
        CREATE TRIGGER tenant_role_event_current BEFORE INSERT ON aep.tenant_access_audit
        FOR EACH ROW EXECUTE FUNCTION aep.tenant_role_event_current()
    """)
    for table in TABLES:
        db.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(table))
        )
    db.execute(sql.SQL("INSERT INTO {}(version) VALUES(39)").format(ledger))
