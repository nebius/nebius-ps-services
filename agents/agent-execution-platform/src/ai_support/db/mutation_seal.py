"""Fresh-schema local mutation fencing; historical migrations stay immutable."""

import hashlib

from psycopg import sql

SOURCE_TABLES = (
    "local_operators",
    "local_enrollments",
    "local_challenges",
    "local_buckets",
    "local_attempts",
    "local_sessions",
    "local_audit",
    "local_outbox",
    "local_denials",
)
PROTECTED_TABLES = (
    "local_platforms",
    *SOURCE_TABLES,
    "local_journal_pins",
    "local_journal_operations",
)

GUARD_BODY = """DECLARE a record; d text; e text; expected jsonb;
BEGIN
  IF TG_TABLE_NAME='local_platforms' THEN
    IF TG_OP='INSERT' THEN
      IF NEW.mutation_seal IS NOT NULL THEN RAISE EXCEPTION 'Invalid initial seal'; END IF;
      RETURN NEW;
    END IF;
    IF TG_OP='DELETE' OR OLD.mutation_seal IS NOT NULL THEN
      RAISE EXCEPTION 'Immutable local source';
    END IF;
    IF NEW.mutation_seal IS NOT NULL THEN
      expected:=jsonb_build_object('format','aep.local-mutation-seal.v1',
        'original_installation',OLD.original_installation,
        'completed_enrollment',OLD.completed_enrollment,'epoch',OLD.epoch,
        'sequence',OLD.sequence,'head_sha256',OLD.head_sha256);
      IF OLD.original_installation IS NULL OR NEW.mutation_seal IS DISTINCT FROM expected
        OR (to_jsonb(NEW)-'mutation_seal') IS DISTINCT FROM (to_jsonb(OLD)-'mutation_seal') THEN
        RAISE EXCEPTION 'Invalid local seal';
      END IF;
    END IF;
    RETURN NEW;
  END IF;
  IF TG_OP='UPDATE' AND (NEW.deployment_id IS DISTINCT FROM OLD.deployment_id
    OR NEW.environment_id IS DISTINCT FROM OLD.environment_id) THEN
    RAISE EXCEPTION 'Immutable local scope';
  END IF;
  IF TG_OP='DELETE' THEN d:=OLD.deployment_id; e:=OLD.environment_id;
  ELSE d:=NEW.deployment_id; e:=NEW.environment_id; END IF;
  SELECT mutation_seal,recovery_generation INTO a FROM aep.local_platforms
    WHERE deployment_id=d AND environment_id=e FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Missing local source'; END IF;
  IF TG_TABLE_NAME='local_outbox' AND TG_OP='UPDATE' THEN
    IF OLD.external_acknowledgment='pending' AND NEW.external_acknowledgment='verified'
      AND (to_jsonb(NEW)-'external_acknowledgment')=(to_jsonb(OLD)-'external_acknowledgment')
      AND EXISTS(SELECT 1 FROM aep.local_journal_operations j
        WHERE j.deployment_id=d AND j.environment_id=e AND j.recovery_generation=a.recovery_generation
        AND j.kind='publish' AND j.state='verified'
        AND j.receipt->'sequence'=to_jsonb(NEW.sequence)
        AND j.receipt->>'event_sha256'=NEW.event_sha256) THEN RETURN NEW; END IF;
    RAISE EXCEPTION 'Invalid sealed-source drain';
  END IF;
  IF a.mutation_seal IS NOT NULL THEN RAISE EXCEPTION 'Sealed local source'; END IF;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
"""
TRUNCATE_BODY = """BEGIN RAISE EXCEPTION 'Retained local source'; END;
"""

# Exact immutable M28 bodies, including their original whitespace. These guards
# are dependencies of the post-seal drain exception, not just historical records.
JOURNAL_GUARD_SHA256 = "b8b915b36e67490e13f5111e7c3366e784dbe17ae00f6d8f331b038639485798"
JOURNAL_VERSION_SHA256 = "5128b5d4450cbffa98997f5c4b633807bff4fbba33823447956ccc7b98dd3cc3"


def _require(condition):
    if not condition:
        raise ValueError("installation_schema_unresolved")


def create_seal(connection, runtime_role):
    """Called only by the fresh-schema owner inside its existing transaction."""
    runtime = sql.Identifier(runtime_role)
    connection.execute("ALTER TABLE aep.local_platforms ADD COLUMN mutation_seal jsonb")
    for name, body in (
        ("local_mutation_guard", GUARD_BODY),
        ("local_mutation_truncate", TRUNCATE_BODY),
    ):
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql "
                "SECURITY INVOKER SET search_path=pg_catalog AS {}"
            ).format(sql.Identifier(name), sql.Literal(body))
        )
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(name))
        )
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION aep.{}() TO {}").format(
                sql.Identifier(name), runtime
            )
        )
    for table in ("local_platforms", *SOURCE_TABLES):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER mutation_seal BEFORE INSERT OR UPDATE OR DELETE ON aep.{} "
                "FOR EACH ROW EXECUTE FUNCTION aep.local_mutation_guard()"
            ).format(sql.Identifier(table))
        )
    for table in PROTECTED_TABLES:
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER mutation_seal_truncate BEFORE TRUNCATE ON aep.{} "
                "FOR EACH STATEMENT EXECUTE FUNCTION aep.local_mutation_truncate()"
            ).format(sql.Identifier(table))
        )
    connection.execute(
        sql.SQL("GRANT SELECT (mutation_seal) ON aep.local_platforms TO {}").format(runtime)
    )


def _function(
    connection,
    signature,
    owner,
    runtime,
    body_sha256,
    language="plpgsql",
    result="trigger",
    volatility="v",
):
    row = connection.execute(
        "SELECT pg_get_userbyid(p.proowner),p.prosecdef,p.proconfig,p.prosrc,l.lanname,"
        "p.prorettype::regtype::text,p.provolatile,p.prokind,p.proleakproof "
        "FROM pg_proc p JOIN pg_language l ON l.oid=p.prolang WHERE p.oid=to_regprocedure(%s)",
        (signature,),
    ).fetchone()
    _require(row is not None)
    _require(row[:3] == (owner, False, ["search_path=pg_catalog"]))
    _require(hashlib.sha256(row[3].encode()).hexdigest() == body_sha256)
    _require(row[4:] == (language, result, volatility, "f", False))
    privileges = connection.execute(
        "SELECT pg_get_userbyid(a.grantee),a.privilege_type,a.is_grantable "
        "FROM pg_proc p,LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a "
        "WHERE p.oid=to_regprocedure(%s) ORDER BY 1,2,3",
        (signature,),
    ).fetchall()
    _require(privileges == sorted([(owner, "EXECUTE", False), (runtime, "EXECUTE", False)]))


def _trigger(connection, table, trigger, function, event_mask, args=b""):
    row = connection.execute(
        "SELECT t.tgenabled,t.tgtype,t.tgqual,t.tgnargs,t.tgattr::text,t.tgargs,"
        "t.tgparentid,t.tgconstraint,t.tgoldtable,t.tgnewtable "
        "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='aep' AND c.relname=%s AND t.tgname=%s AND NOT t.tgisinternal "
        "AND t.tgfoid=to_regprocedure(%s)",
        (table, trigger, "aep." + function + "()"),
    ).fetchone()
    _require(row == ("O", event_mask, None, int(bool(args)), "", args, 0, 0, None, None))


def verify_seal(connection, owner, runtime):
    """Exact seal and drain predicates, readable under migration or runtime role."""
    _require(
        connection.execute(
            "SELECT a.attname,t.typname,a.attnotnull,pg_get_expr(d.adbin,d.adrelid),a.attgenerated,a.attidentity "
            "FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_type t ON t.oid=a.atttypid LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum "
            "WHERE n.nspname='aep' AND c.relname='local_platforms' AND a.attname='mutation_seal' "
            "AND a.attnum>0 AND NOT a.attisdropped"
        ).fetchall()
        == [("mutation_seal", "jsonb", False, None, "", "")]
    )
    _require(
        connection.execute(
            "SELECT has_column_privilege(%s,'aep.local_platforms','mutation_seal','SELECT'),"
            "has_column_privilege(%s,'aep.local_platforms','mutation_seal','SELECT WITH GRANT OPTION'),"
            "has_column_privilege(%s,'aep.local_platforms','mutation_seal','INSERT,UPDATE,REFERENCES')",
            (runtime, runtime, runtime),
        ).fetchone()
        == (True, False, False)
    )
    for name, body in (
        ("local_mutation_guard", GUARD_BODY),
        ("local_mutation_truncate", TRUNCATE_BODY),
    ):
        _function(
            connection,
            "aep." + name + "()",
            owner,
            runtime,
            hashlib.sha256(body.encode()).hexdigest(),
        )
    _function(connection, "aep.local_journal_guard()", owner, runtime, JOURNAL_GUARD_SHA256)
    _function(
        connection,
        "aep.local_journal_object_version(jsonb,text)",
        owner,
        runtime,
        JOURNAL_VERSION_SHA256,
        language="sql",
        result="boolean",
        volatility="i",
    )
    for table in ("local_platforms", *SOURCE_TABLES):
        _trigger(connection, table, "mutation_seal", "local_mutation_guard", 31)
    for table in PROTECTED_TABLES:
        _trigger(connection, table, "mutation_seal_truncate", "local_mutation_truncate", 34)
    for table, events in (
        ("local_journal_pins", 31),
        ("local_journal_operations", 31),
        ("local_outbox", 27),
    ):
        _trigger(
            connection,
            table,
            "journal_publication",
            "local_journal_guard",
            events,
            runtime.encode() + b"\0",
        )
