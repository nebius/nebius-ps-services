"""Unnumbered v2 storage preparation; no enrollment or ordinary-writer authority."""

from psycopg import sql

from ai_support.db.installation_schema import lock_schema
from ai_support.deployment_control.c10_accounting_predecessor_schema import (
    verify_migration_catalog as verify_predecessor,
)

from .enrollment_forward import _binding
from .enrollment_records import require

HEAD_BODY = """
DECLARE old_value jsonb; value jsonb; reserves jsonb; key text; rows_ bigint; bytes_ bigint;
BEGIN
 PERFORM aep.enrollment_assert_guard();
 IF TG_OP NOT IN ('INSERT','UPDATE') THEN RAISE EXCEPTION 'domain_enrollment_immutable'; END IF;
 value:=convert_from(NEW.record,'UTF8')::jsonb;
 reserves:=value->'reserves';
 IF jsonb_typeof(value) IS DISTINCT FROM 'object' OR value->'schema_version' IS DISTINCT FROM '2'::jsonb
    OR value#>>'{authority,domain}' IS DISTINCT FROM current_database()
    OR jsonb_typeof(reserves) IS DISTINCT FROM 'object'
 THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 FOREACH key IN ARRAY ARRAY['revision','fence','tail_sequence','c10_grant_count','source_rows','source_bytes','metadata_rows','metadata_bytes'] LOOP
  IF (value->key)::text IS NULL OR (value->key)::text !~ '^(0|[1-9][0-9]*)$'
  THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 END LOOP;
 FOREACH key IN ARRAY ARRAY['close_rows','close_bytes','c10_tail_rows','c10_completion_rows','c10_completion_bytes','c10_source_growth_rows','c10_source_growth_bytes'] LOOP
  IF (reserves->key)::text IS NULL OR (reserves->key)::text !~ '^(0|[1-9][0-9]*)$'
  THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 END LOOP;
 rows_:=(reserves->>'close_rows')::bigint+(reserves->>'c10_tail_rows')::bigint
       +(reserves->>'c10_completion_rows')::bigint+(reserves->>'c10_source_growth_rows')::bigint;
 bytes_:=(reserves->>'close_bytes')::bigint+(reserves->>'c10_tail_rows')::bigint*16384
       +(reserves->>'c10_completion_bytes')::bigint+(reserves->>'c10_source_growth_bytes')::bigint;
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
  IF old_value->'schema_version' IS DISTINCT FROM '2'::jsonb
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
 PERFORM aep.enrollment_assert_guard();
 value:=convert_from(NEW.record,'UTF8')::jsonb;
 IF value->'schema_version' IS DISTINCT FROM '2'::jsonb THEN RAISE EXCEPTION 'c10_tail_record'; END IF;
 SELECT convert_from(record,'UTF8')::jsonb INTO STRICT head FROM aep.domain_enrollment_head WHERE singleton;
 IF head->'schema_version' IS DISTINCT FROM '2'::jsonb THEN RAISE EXCEPTION 'c10_tail_v1_unavailable'; END IF;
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
  ELSIF value->>'kind' IS DISTINCT FROM 'enrollment' THEN RAISE EXCEPTION 'c10_tail_record';
  END IF;
 END IF;
 RETURN NEW;
END;
"""


def _checked_binding(connection, binding):
    require(type(binding) is dict and binding.get("database_name") == "application_db")
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    observed = _binding(connection, ledger, binding["runtime_role"], "application_db")
    require(all(binding[k] == value for k, value in observed.items()), "c10_tail_catalog")
    require(
        connection.execute(
            sql.SQL("SELECT version FROM {} ORDER BY version").format(ledger)
        ).fetchall()
        == [(n,) for n in range(1, 70)],
        "c10_tail_predecessor",
    )
    return ledger


def _install(connection):
    for name, body in (("c10_tail_head_guard", HEAD_BODY), ("c10_tail_record_guard", RECORD_BODY)):
        connection.execute(
            f"CREATE FUNCTION aep.{name}() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER "
            f"SET search_path=pg_catalog,pg_temp AS $body${body}$body$"
        )
        connection.execute(f"REVOKE ALL ON FUNCTION aep.{name}() FROM PUBLIC")
    connection.execute("DROP TRIGGER immutable ON aep.domain_enrollment_head")
    connection.execute(
        "CREATE TRIGGER immutable BEFORE INSERT OR UPDATE OR DELETE ON aep.domain_enrollment_head "
        "FOR EACH ROW EXECUTE FUNCTION aep.c10_tail_head_guard()"
    )
    for table in ("domain_enrollment_operations", "domain_enrollment_tail"):
        connection.execute(
            f"CREATE TRIGGER c10_insert BEFORE INSERT ON aep.{table} "
            "FOR EACH ROW EXECUTE FUNCTION aep.c10_tail_record_guard()"
        )


def apply_c10_tail_storage_forward(connection, binding):
    """Explicit preparation only; preserves numbered ledger and historical rows."""
    from .c10_tail_schema import verify_c10_tail_storage_forward

    ledger = _checked_binding(connection, binding)
    lock_schema(connection)
    connection.execute(sql.SQL("LOCK TABLE {} IN EXCLUSIVE MODE").format(ledger))
    connection.execute("SET LOCAL search_path=pg_catalog")
    if connection.execute("SELECT to_regprocedure('aep.c10_tail_head_guard()')").fetchone() != (
        None,
    ):
        verify_c10_tail_storage_forward(connection, binding)
        return
    verify_predecessor(connection, binding)
    with connection.transaction():
        connection.execute(
            "LOCK TABLE aep.domain_enrollment_head,aep.domain_enrollment_operations,"
            "aep.domain_enrollment_tail IN ACCESS EXCLUSIVE MODE"
        )
        for table in (
            "domain_enrollment_head",
            "domain_enrollment_operations",
            "domain_enrollment_tail",
        ):
            require(
                connection.execute(f"SELECT count(*) FROM aep.{table}").fetchone() == (0,),
                "c10_tail_v1_unavailable",
            )
        _install(connection)
        verify_c10_tail_storage_forward(connection, binding)
