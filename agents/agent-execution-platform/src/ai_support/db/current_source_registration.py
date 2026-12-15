"""Immutable M71 ordinary-source registration; current owners stay outside its closure."""

from psycopg import sql

from ai_support.db.resource_control_predecessor_schema import (
    verify_migration_catalog as verify_m70_catalog,
)
from ai_support.domain_budgets.enrollment_forward import _binding

from .current_source_registration_schema import (
    verify_component_catalog,
    verify_migration_catalog,
    verify_predecessor_catalog,
)


def _require(value):
    if not value:
        raise ValueError("current_source_registration")


def lock_schema(connection):
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('aep.foundation.migration', 0))"
    )


_NAMES = (
    "aep.budget_allocations",
    "aep.budget_envelopes",
    "aep.budget_intents",
    "aep.budget_operations",
    "aep.budget_projects",
    "aep.budget_requests",
    "aep.configuration_pending_publications",
    "aep.configuration_publication_activations",
    "aep.configuration_publication_heads",
    "aep.configuration_publication_imports",
    "aep.configuration_verification_budgets",
    "aep.configuration_verification_completions",
    "aep.configuration_verification_grants",
    "aep.configuration_verification_plans",
    "aep.resource_journal",
    "aep.resource_outbox",
    "aep.resource_pools",
    "aep.resource_project_allocations",
    "aep.resource_release_evidence",
    "aep.resource_reservations",
    "aep.resource_tenant_allocations",
    "aep.resource_vectors",
    "aep.tenant_budget_policies",
    "aep.project_model_operations",
    "aep.configuration_evidence",
    "aep.project_model_qualifications",
    "aep.project_model_disablement_audit",
    "aep.project_model_disablement_outbox",
    "aep.project_model_configurations",
    "aep.idempotency_requests",
)

ASSERT_BODY = """
DECLARE guard text; outer_guard text;
BEGIN
 IF current_database()<>'application_db' OR current_user<>$OWNER$ OR session_user<>$MIGRATION$
    OR pg_current_xact_id_if_assigned() IS NULL
 THEN RAISE EXCEPTION 'ordinary_source_owner'; END IF;
 IF jsonb_typeof(identity_) IS DISTINCT FROM 'object'
    OR identity_->>'deployment_id' IS NULL OR identity_->>'environment_id' IS NULL
 THEN RAISE EXCEPTION 'ordinary_source_identity'; END IF;
 outer_guard:=format('["aep.lifecycle",%s,%s]',to_jsonb(identity_->>'deployment_id')::text,
                     to_jsonb(identity_->>'environment_id')::text);
 FOREACH guard IN ARRAY ARRAY['aep.foundation.migration','aep.domain.enrollment.v1',outer_guard] LOOP
  IF NOT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND pid=pg_backend_pid()
      AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
      AND mode='ExclusiveLock' AND granted AND objsubid=1
      AND ((classid::bigint << 32)|objid::bigint)=hashtextextended(guard,0))
  THEN RAISE EXCEPTION 'ordinary_source_guard_missing'; END IF;
 END LOOP;
 IF (SELECT count(DISTINCT relation) FROM pg_locks WHERE pid=pg_backend_pid()
     AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
     AND granted AND locktype='relation' AND mode='ShareLock'
     AND relation=ANY(ARRAY[$RELATIONS$]::regclass[]))<>30
 THEN RAISE EXCEPTION 'ordinary_source_guard_missing'; END IF;
END;
"""


SOURCE_BODY = """
DECLARE original_identity jsonb;
BEGIN
 IF TG_OP NOT IN ('INSERT','UPDATE') THEN RAISE EXCEPTION 'ordinary_source_immutable'; END IF;
 SELECT convert_from(record,'UTF8')::jsonb#>'{authority,identity}' INTO STRICT original_identity
 FROM aep.domain_enrollment_head WHERE singleton;
 PERFORM aep.ordinary_source_assert_guard(original_identity);
 RETURN NULL;
END;
"""


HEAD_BODY = """
DECLARE old_value jsonb; value jsonb; reserves jsonb; key text; rows_ bigint; bytes_ bigint;
BEGIN
 IF TG_OP NOT IN ('INSERT','UPDATE') THEN RAISE EXCEPTION 'domain_enrollment_immutable'; END IF;
 value:=convert_from(NEW.record,'UTF8')::jsonb;
 PERFORM aep.ordinary_source_assert_guard(value#>'{authority,identity}');
 reserves:=value->'reserves';
 IF jsonb_typeof(value) IS DISTINCT FROM 'object' OR value->'schema_version' IS DISTINCT FROM '3'::jsonb
    OR value#>>'{authority,domain}' IS DISTINCT FROM current_database()
    OR jsonb_typeof(reserves) IS DISTINCT FROM 'object'
 THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 FOREACH key IN ARRAY ARRAY['revision','fence','tail_sequence','c10_grant_count','source_operation_count','source_rows','source_bytes','metadata_rows','metadata_bytes'] LOOP
  IF (value->key)::text IS NULL OR (value->key)::text !~ '^(0|[1-9][0-9]*)$'
  THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 END LOOP;
 FOREACH key IN ARRAY ARRAY['close_rows','close_bytes','c10_tail_rows','c10_completion_rows','c10_completion_bytes','c10_source_growth_rows','c10_source_growth_bytes','c10_qualification_rows','c10_qualification_bytes','c10_operation_growth_bytes','source_tail_rows','source_plan_rows','source_plan_bytes','source_refusal_bytes'] LOOP
  IF (reserves->key)::text IS NULL OR (reserves->key)::text !~ '^(0|[1-9][0-9]*)$'
  THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 END LOOP;
 rows_:=(reserves->>'close_rows')::bigint+(reserves->>'c10_tail_rows')::bigint
       +(reserves->>'c10_completion_rows')::bigint+(reserves->>'c10_source_growth_rows')::bigint
       +(reserves->>'c10_qualification_rows')::bigint+(reserves->>'source_tail_rows')::bigint+(reserves->>'source_plan_rows')::bigint;
 bytes_:=(reserves->>'close_bytes')::bigint+(reserves->>'c10_tail_rows')::bigint*16384
       +(reserves->>'c10_completion_bytes')::bigint+(reserves->>'c10_source_growth_bytes')::bigint
       +(reserves->>'c10_qualification_bytes')::bigint+(reserves->>'c10_operation_growth_bytes')::bigint
       +(reserves->>'source_tail_rows')::bigint*16384+(reserves->>'source_plan_bytes')::bigint+(reserves->>'source_refusal_bytes')::bigint;
 IF NEW.source_rows IS DISTINCT FROM (value->>'source_rows')::bigint
    OR NEW.source_bytes IS DISTINCT FROM (value->>'source_bytes')::bigint
    OR NEW.metadata_rows IS DISTINCT FROM (value->>'metadata_rows')::bigint
    OR NEW.metadata_bytes IS DISTINCT FROM (value->>'metadata_bytes')::bigint
    OR NEW.reserved_rows IS DISTINCT FROM rows_ OR NEW.reserved_bytes IS DISTINCT FROM bytes_
    OR NEW.metadata_rows<>1+(value->>'revision')::bigint+(value->>'tail_sequence')::bigint
    OR NEW.metadata_bytes<>32768+16384*((value->>'revision')::bigint+(value->>'tail_sequence')::bigint)
    OR value->'revision' IS DISTINCT FROM value->'fence'
    OR NOT ((value->>'state'='enrolled' AND value->'revision'='1'::jsonb AND reserves->'close_rows'='2'::jsonb AND reserves->'close_bytes'='98304'::jsonb)
         OR (value->>'state'='closed' AND value->'revision'='2'::jsonb AND reserves->'close_rows'='0'::jsonb AND reserves->'close_bytes'='0'::jsonb))
 THEN RAISE EXCEPTION 'c10_tail_capacity'; END IF;
 IF TG_OP='INSERT' THEN
  IF value->>'state' IS DISTINCT FROM 'enrolled' THEN RAISE EXCEPTION 'c10_tail_initial'; END IF;
 ELSE
  old_value:=convert_from(OLD.record,'UTF8')::jsonb;
  IF old_value->'schema_version' IS DISTINCT FROM '3'::jsonb
     OR value->'authority' IS DISTINCT FROM old_value->'authority'
     OR value->'authority_sha256' IS DISTINCT FROM old_value->'authority_sha256'
     OR value->'inventory_sha256' IS DISTINCT FROM old_value->'inventory_sha256'
     OR (value->>'tail_sequence')::bigint<>(old_value->>'tail_sequence')::bigint+1
     OR (old_value->>'state'='closed' AND value->>'state' IS DISTINCT FROM 'closed')
     OR (value->>'revision')::bigint NOT BETWEEN (old_value->>'revision')::bigint AND (old_value->>'revision')::bigint+1
     OR NEW.source_rows<OLD.source_rows OR NEW.source_bytes<OLD.source_bytes
  THEN RAISE EXCEPTION 'c10_tail_cas'; END IF;
 END IF;
 RETURN NEW;
END;
"""


RECORD_BODY = """
DECLARE value jsonb; head jsonb; prior jsonb; prior_raw bytea; count_ bigint; item jsonb; identity_ jsonb;
BEGIN
 value:=convert_from(NEW.record,'UTF8')::jsonb;
 IF value->'schema_version' IS DISTINCT FROM '3'::jsonb THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT head FROM aep.domain_enrollment_head WHERE singleton;
 PERFORM aep.ordinary_source_assert_guard(head#>'{authority,identity}');
 IF head->'schema_version' IS DISTINCT FROM '3'::jsonb THEN RAISE EXCEPTION 'c10_tail_v1_unavailable'; END IF;
 IF TG_TABLE_NAME='domain_enrollment_operations' THEN
  IF value#>>'{request,action}' IS DISTINCT FROM NEW.action
     OR value#>>'{request,operation_id}' IS DISTINCT FROM NEW.operation_id
     OR value#>>'{request,authority_sha256}' IS DISTINCT FROM head->>'authority_sha256'
  THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 ELSE
  SELECT count(*) INTO count_ FROM aep.domain_enrollment_tail;
  SELECT record INTO prior_raw FROM aep.domain_enrollment_tail ORDER BY sequence DESC LIMIT 1;
  IF NEW.sequence<>count_+1 OR value->'sequence' IS DISTINCT FROM to_jsonb(NEW.sequence)
     OR value->>'authority_sha256' IS DISTINCT FROM head->>'authority_sha256'
     OR value->>'enrollment_id' IS DISTINCT FROM head#>>'{authority,enrollment_id}'
     OR value->>'predecessor_sha256' IS DISTINCT FROM encode(sha256(prior_raw),'hex')
  THEN RAISE EXCEPTION 'c10_tail_cas'; END IF;
  IF value->>'kind'='c10' THEN
   identity_:=value#>'{body,request,identity}';
   FOR item IN SELECT convert_from(record,'UTF8')::jsonb FROM aep.domain_enrollment_tail ORDER BY sequence LOOP
    IF item->>'kind'='c10'
       AND item#>'{body,request,identity,deployment_id}'=identity_->'deployment_id'
       AND item#>'{body,request,identity,environment_id}'=identity_->'environment_id'
       AND item#>'{body,request,identity,verification_id}'=identity_->'verification_id' THEN
     IF item#>'{body,request,transition}'=value#>'{body,request,transition}'
        OR item#>'{body,request,after,reservation_revision}'=value#>'{body,request,after,reservation_revision}'
     THEN RAISE EXCEPTION 'c10_tail_duplicate'; END IF;
     prior:=item;
    END IF;
   END LOOP;
   IF value#>>'{body,request,transition}'='bind' THEN
    IF prior IS NOT NULL THEN RAISE EXCEPTION 'c10_tail_duplicate'; END IF;
   ELSIF prior IS NULL OR prior#>'{body,request,identity}' IS DISTINCT FROM identity_
      OR prior#>'{body,request,after}' IS DISTINCT FROM value#>'{body,request,before}' THEN
    RAISE EXCEPTION 'c10_tail_latest';
   END IF;
  ELSIF value->>'kind'='source' THEN
   identity_:=value#>'{body,request,identity}';
   FOR item IN SELECT convert_from(record,'UTF8')::jsonb FROM aep.domain_enrollment_tail ORDER BY sequence LOOP
    IF item->>'kind'='source' AND item#>>'{body,request,identity,operation_id}'=identity_->>'operation_id' THEN
     IF item#>'{body,request,transition}'=value#>'{body,request,transition}'
        OR item#>'{body,request,after,revision}'=value#>'{body,request,after,revision}'
     THEN RAISE EXCEPTION 'ordinary_source_duplicate'; END IF;
     prior:=item;
    END IF;
   END LOOP;
   IF value#>>'{body,request,transition}'='admit' THEN
    IF prior IS NOT NULL THEN RAISE EXCEPTION 'ordinary_source_duplicate'; END IF;
   ELSIF prior IS NULL OR prior#>'{body,request,identity}' IS DISTINCT FROM identity_
      OR prior#>'{body,request,after}' IS DISTINCT FROM value#>'{body,request,before}' THEN
    RAISE EXCEPTION 'ordinary_source_latest';
   END IF;
  ELSIF value->>'kind' IS DISTINCT FROM 'enrollment' THEN RAISE EXCEPTION 'c10_tail_record';
  END IF;
 END IF;
 RETURN NEW;
END;
"""


FUNCTIONS = {
    "ordinary_source_assert_guard": ("identity_ jsonb", "void", ASSERT_BODY),
    "ordinary_source_guard": ("", "trigger", SOURCE_BODY),
    "ordinary_source_head_guard": ("", "trigger", HEAD_BODY),
    "ordinary_source_record_guard": ("", "trigger", RECORD_BODY),
}


def _function_body(body, binding):
    return (
        body.replace("$OWNER$", "'" + binding["owner_role"] + "'")
        .replace("$MIGRATION$", "'" + binding["migration_role"] + "'")
        .replace("$RELATIONS$", ",".join("'" + name + "'" for name in _NAMES))
    )


def _install(connection, binding):
    for name, (arguments, returns, body) in FUNCTIONS.items():
        connection.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}("
                + arguments
                + ") RETURNS "
                + returns
                + " LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,pg_temp AS {}"
            ).format(sql.Identifier(name), sql.Literal(_function_body(body, binding)))
        )
        signature = "jsonb" if arguments else ""
        connection.execute(f"REVOKE ALL ON FUNCTION aep.{name}({signature}) FROM PUBLIC")
    for relation in _NAMES:
        if relation in _NAMES[:25]:
            connection.execute(f"DROP TRIGGER enrollment_guard ON {relation}")
        connection.execute(
            f"CREATE TRIGGER enrollment_guard BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {relation} FOR EACH STATEMENT EXECUTE FUNCTION aep.ordinary_source_guard()"
        )
        rls = connection.execute(
            "SELECT relrowsecurity FROM pg_class WHERE oid=to_regclass(%s)", (relation,)
        ).fetchone()
        if rls == (True,):
            commands = (
                ("SELECT", "INSERT", "UPDATE") if relation in _NAMES[25:] else ("INSERT", "UPDATE")
            )
            for command in commands:
                clause = (
                    " WITH CHECK (session_user={})"
                    if command == "INSERT"
                    else " USING (session_user={})"
                    + (" WITH CHECK (session_user={})" if command == "UPDATE" else "")
                )
                parts = [
                    sql.Identifier("ordinary_source_" + command.lower()),
                    sql.Identifier(*relation.split(".")),
                    sql.Identifier(binding["owner_role"]),
                    sql.Literal(binding["migration_role"]),
                ]
                if command == "UPDATE":
                    parts.append(sql.Literal(binding["migration_role"]))
                connection.execute(
                    sql.SQL("CREATE POLICY {} ON {} FOR " + command + " TO {}" + clause).format(
                        *parts
                    )
                )
    connection.execute("DROP TRIGGER immutable ON aep.domain_enrollment_head")
    connection.execute(
        "CREATE TRIGGER immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.domain_enrollment_head "
        "FOR EACH ROW EXECUTE FUNCTION aep.ordinary_source_head_guard()"
    )
    for name in ("domain_enrollment_operations", "domain_enrollment_tail"):
        connection.execute(
            f"CREATE TRIGGER ordinary_source_insert BEFORE INSERT ON aep.{name} "
            "FOR EACH ROW EXECUTE FUNCTION aep.ordinary_source_record_guard()"
        )


def apply_ordinary_source_forward(connection, binding):
    """Exact accepted ordinary component, frozen separately from runtime owners."""
    lock_schema(connection)
    connection.execute("LOCK TABLE aep.application_migrations IN EXCLUSIVE MODE")
    connection.execute("SET LOCAL search_path=pg_catalog")
    if connection.execute(
        "SELECT to_regprocedure('aep.ordinary_source_head_guard()')"
    ).fetchone() != (None,):
        verify_component_catalog(connection, binding)
        return
    verify_predecessor_catalog(connection, binding)
    verify_m70_catalog(connection, binding)
    with connection.transaction():
        connection.execute(
            "LOCK TABLE aep.domain_enrollment_head,aep.domain_enrollment_operations,"
            "aep.domain_enrollment_tail IN ACCESS EXCLUSIVE MODE"
        )
        for name in (
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        ):
            if connection.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("aep", name))
            ).fetchone() != (0,):
                raise ValueError("current_source_nonempty")
        _install(connection, binding)
        verify_component_catalog(connection, binding)


def migrate_current_source(connection, ledger, runtime):
    """Append 71 last; preserve the caller's outer work on every failure."""
    binding = _binding(connection, ledger, runtime, "application_db")
    _require(binding["migration_ledger"] == "aep.application_migrations")
    lock_schema(connection)
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    connection.execute("SET LOCAL search_path=pg_catalog")
    select = sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
    predecessor = [(version,) for version in range(1, 71)]
    current = [*predecessor, (71,)]
    versions = connection.execute(select).fetchall()
    _require(versions in (predecessor, current))
    if versions == current:
        verify_migration_catalog(connection, binding)
        return
    with connection.transaction():
        # Only the accepted ordinary predecessor is admissible. Existing signed
        # M70 provenance is never converted, removed or reauthenticated here.
        apply_ordinary_source_forward(connection, binding)
        _require(connection.execute(select).fetchall() == predecessor)
        _require(
            connection.execute(
                sql.SQL("INSERT INTO {}(version) VALUES (71)").format(ledger)
            ).rowcount
            == 1
        )
        verify_migration_catalog(connection, binding)
