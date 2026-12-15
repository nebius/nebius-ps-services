"""Private, unregistered permission component over ordinary Application M72.

No caller can choose a vocabulary, upgrade installed originals or assign a role.
"""

import json
from hashlib import sha256

from psycopg import sql

from ai_support.cloud_workspaces.archive_lifecycle_schema import predecessor_projection
from ai_support.contracts import DATA, canonical_json, strict_json
from ai_support.db import current_source_registration_schema as source
from ai_support.db.historical_migration_data import verify_historical_permission_input
from ai_support.db.workspace_archive_registration_schema import _checked_binding
from ai_support.human_access_catalog import capture_current_catalog

_KEYS = ("project.knowledge.manage", "project.knowledge.import", "project.knowledge.read")
_NAME = "custom_role_permissions_valid"


def _require(value):
    if not value:
        raise ValueError("knowledge_role_predecessor")


def _vocabularies():
    historical = (DATA / "human-access.json").read_bytes()
    verify_historical_permission_input(historical)
    prior = strict_json(historical)
    current = strict_json(capture_current_catalog())
    additions = [dict(key=k, scope="project", custom_assignable=True) for k in _KEYS]
    expected = prior | {"permissions": prior["permissions"] + additions}
    _require(canonical_json(current) == canonical_json(expected))
    return prior, current


def _body(db, catalog):
    # Match M39 exactly apart from the independently verified project list.
    def values(scope):
        keys = [
            p["key"]
            for p in catalog["permissions"]
            if p["scope"] == scope and p["custom_assignable"]
        ]
        return sql.Literal(json.dumps(keys)).as_string(db)

    return f"""
        BEGIN
          IF jsonb_typeof(permissions) IS DISTINCT FROM 'array' THEN RETURN false; END IF;
          RETURN role_scope IN ('tenant','project') AND jsonb_array_length(permissions)<=44
            AND permissions <@ CASE role_scope WHEN 'tenant' THEN {values("tenant")}::jsonb ELSE {values("project")}::jsonb END
            AND (SELECT count(*)=count(DISTINCT value) FROM jsonb_array_elements(permissions));
        END """


def _audit_clause(db, catalog, *, extended):
    allowed = sorted(
        {
            p["key"]
            for p in catalog["permissions"]
            if p["custom_assignable"] and p["scope"] in ("project", "tenant")
        }
    )
    changes = "(record -> 'changed_permissions'::text)"
    clause = f"({changes} <@ {sql.Literal(json.dumps(allowed)).as_string(db)}::jsonb)"
    if not extended:
        return clause
    # A move between scopes is legal. Only removals can refer to the old
    # project, and only additions can refer to the new one.
    predicates = [clause]
    for key in _KEYS:
        changed = f"({changes} ? '{key}'::text)"
        removed = f"((metadata -> 'removed_permissions'::text) ? '{key}'::text)"
        prior = "((metadata ->> 'previous_role_scope'::text) = 'project'::text)"
        target = "((metadata ->> 'role_scope'::text) = 'project'::text)"
        predicates.append(
            f"((NOT {changed}) OR ({removed} AND {prior}) OR ((NOT {removed}) AND {target}))"
        )
    return "(" + " AND ".join(predicates) + ")"


def _state(db, binding, old, new):
    _checked_binding(db, binding, 72)
    _require(
        db.execute("SELECT to_regclass('aep.application_migration_checksums')").fetchone()
        == (None,)
    )
    catalog = source._catalog(db, binding)
    functions = catalog["functions"]
    matches = [i for i, row in enumerate(functions) if row[0] == _NAME]
    _require(len(matches) == 1)
    index = matches[0]
    row = functions[index]
    before, after = (sha256(body.encode()).hexdigest() for body in (old, new))
    _require(row[1] == "text, jsonb" and row[2] in (before, after))
    functions[index] = (*row[:2], before, *row[3:])
    upgraded = row[2] == after
    checks = catalog["tables"]["aep.tenant_access_audit"]["constraints"]
    matches = [i for i, check in enumerate(checks) if check[0] == "tenant_role_event_shape"]
    _require(len(matches) == 1)
    index = matches[0]
    check = checks[index]
    definition = check[2]
    prior, current = _vocabularies()
    legacy = _audit_clause(db, prior, extended=False)
    forward = _audit_clause(db, current, extended=True)
    if upgraded:
        _require(definition.count(forward) == 1)
        definition = definition.replace(forward, legacy)
    _require(definition.count(legacy) == 1)
    checks[index] = (*check[:2], definition, *check[3:])
    original = predecessor_projection(catalog)
    _require(sha256(canonical_json(original)).hexdigest() == source.ORDINARY_CATALOG_SHA256)
    return upgraded, definition.replace(legacy, forward)


def _apply_knowledge_role_permissions(db, binding):
    """Require the migration owner's existing transaction. Replay only verifies."""
    from psycopg.pq import TransactionStatus

    _require(db.info.transaction_status == TransactionStatus.INTRANS)
    with db.transaction():
        db.execute(
            "SELECT pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended('aep.foundation.migration',0))"
        )
        db.execute("SET LOCAL search_path=pg_catalog")
        db.execute("LOCK TABLE aep.application_migrations IN EXCLUSIVE MODE")
        db.execute("LOCK TABLE aep.custom_access_roles IN ACCESS EXCLUSIVE MODE")
        db.execute("LOCK TABLE aep.tenant_access_audit IN ACCESS EXCLUSIVE MODE")
        old, new = (_body(db, catalog) for catalog in _vocabularies())
        upgraded, audit = _state(db, binding, old, new)
        if upgraded:
            return
        # Retain all original journal branches authenticated against the
        # complete M72 catalog under lock. Only the M39 delta expression changes.
        db.execute("ALTER TABLE aep.custom_access_roles DROP CONSTRAINT custom_role_shape")
        db.execute(
            sql.SQL("""CREATE OR REPLACE FUNCTION aep.custom_role_permissions_valid(
             role_scope text,permissions jsonb) RETURNS boolean LANGUAGE plpgsql
             IMMUTABLE SET search_path=pg_catalog AS {}""").format(sql.Literal(new))
        )
        db.execute("""ALTER TABLE aep.custom_access_roles ADD CONSTRAINT custom_role_shape CHECK ((
            record ?& ARRAY['tenant_id','role_id','scope','revision','name','kind','permissions']
            AND record - ARRAY['tenant_id','role_id','scope','revision','name','kind','permissions']='{}'::jsonb
            AND record->'tenant_id'=to_jsonb(tenant_id) AND record->'role_id'=to_jsonb(role_id)
            AND record->'scope'=to_jsonb(scope) AND record->'revision'=to_jsonb(revision)
            AND record->>'kind'='custom' AND jsonb_typeof(record->'name')='string'
            AND length(record->>'name') BETWEEN 1 AND 512 AND length(btrim(record->>'name'))>0
            AND aep.custom_role_permissions_valid(scope,record->'permissions')) IS TRUE)""")
        db.execute(
            sql.SQL("""ALTER TABLE aep.tenant_access_audit DROP CONSTRAINT tenant_role_event_shape,
            ADD CONSTRAINT tenant_role_event_shape {}""").format(sql.SQL(audit))
        )
        _require(_state(db, binding, old, new) == (True, audit))
