"""Migration 29: retain audience observations after their live group is deleted."""

from psycopg import sql

# Exact migration-27 body, excluding only surrounding whitespace. Refuse an
# unknown predecessor rather than replacing unrelated authority semantics.
_PREVIOUS_GUARD = """
        BEGIN
          IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Retain Case authority fence'; END IF;
          PERFORM tenant_id FROM aep.tenants WHERE tenant_id=NEW.tenant_id FOR UPDATE;
          IF TG_OP='UPDATE' AND (
            NEW.tenant_id<>OLD.tenant_id OR NEW.application_project_id<>OLD.application_project_id
            OR NEW.revision<>OLD.revision+1
            OR (to_jsonb(NEW)-ARRAY['record','canonical_bytes','record_digest','revision','observation_id','observation_digest']) IS DISTINCT FROM
               (to_jsonb(OLD)-ARRAY['record','canonical_bytes','record_digest','revision','observation_id','observation_digest'])) THEN
            RAISE EXCEPTION 'Invalid Case authority replacement';
          END IF;
          RETURN NEW;
        END
""".strip()
_TENANT_LOCK = "PERFORM tenant_id FROM aep.tenants WHERE tenant_id=NEW.tenant_id FOR UPDATE;"
_AUDIENCE_CHECK = """
          IF TG_TABLE_NAME='case_audience_projections' THEN
            IF NOT EXISTS (
              SELECT 1 FROM aep.groups WHERE tenant_id=NEW.tenant_id
              AND application_project_id=NEW.application_project_id
              AND group_id=NEW.output_audience_id
            ) THEN
              RAISE EXCEPTION 'Current project audience group required' USING ERRCODE='23503';
            END IF;
          END IF;"""


def migrate_case_audiences(connection, ledger, _runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=29").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=27").format(ledger)
    ).fetchone():
        raise ValueError("Case migration 27 must precede audience lifecycle")
    connection.execute("LOCK TABLE aep.case_audience_projections IN ACCESS EXCLUSIVE MODE")
    owned = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.case_audience_projections'::regclass"
    ).fetchone()
    if owned != (True, True, True):
        raise ValueError("Unexpected audience owner or row security")
    previous = connection.execute(
        "SELECT c.conname,ARRAY(SELECT a.attname FROM unnest(c.conkey) WITH ORDINALITY k(n,p) "
        "JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.n ORDER BY k.p),"
        "ARRAY(SELECT a.attname FROM unnest(c.confkey) WITH ORDINALITY k(n,p) "
        "JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.n ORDER BY k.p),"
        "c.convalidated,c.conenforced,c.condeferrable,c.condeferred,c.confupdtype,c.confdeltype,c.confmatchtype "
        "FROM pg_constraint c WHERE c.conrelid='aep.case_audience_projections'::regclass "
        "AND c.contype='f' AND c.confrelid='aep.groups'::regclass"
    ).fetchall()
    if len(previous) != 1 or previous[0][1:] != (
        ["tenant_id", "application_project_id", "output_audience_id"],
        ["tenant_id", "application_project_id", "group_id"],
        True,
        True,
        False,
        False,
        "a",
        "a",
        "s",
    ):
        raise ValueError("Unexpected audience group foreign key")
    guard = connection.execute(
        "SELECT p.prosrc,pg_get_userbyid(p.proowner)=current_user,l.lanname,"
        "p.prorettype='trigger'::regtype,p.prosecdef,p.provolatile,p.proisstrict,"
        "p.proleakproof,p.proparallel,p.proconfig "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang "
        "WHERE p.oid='aep.case_authority_guard()'::regprocedure"
    ).fetchone()
    if (
        guard is None
        or guard[0].strip() != _PREVIOUS_GUARD
        or guard[1:]
        != (
            True,
            "plpgsql",
            True,
            False,
            "v",
            False,
            False,
            "u",
            None,
        )
    ):
        raise ValueError("Unexpected Case authority guard")
    # CREATE OR REPLACE retains the existing function identity/owner/ACL and all
    # callers. Nested IF avoids referencing an audience-only NEW field elsewhere.
    body = guard[0].replace(_TENANT_LOCK, _TENANT_LOCK + _AUDIENCE_CHECK, 1)
    connection.execute(
        sql.SQL(
            "CREATE OR REPLACE FUNCTION aep.case_authority_guard() RETURNS trigger LANGUAGE plpgsql AS {}"
        ).format(sql.Literal(body))
    )
    connection.execute(
        sql.SQL("ALTER TABLE aep.case_audience_projections DROP CONSTRAINT {}").format(
            sql.Identifier(previous[0][0])
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (29)").format(ledger))
