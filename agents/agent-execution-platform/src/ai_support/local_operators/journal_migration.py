"""Migration 28: secondary original journal pins and exact publication receipts."""

from psycopg import sql


def migrate_local_journal(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=28").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=26").format(ledger)
    ).fetchone():
        raise ValueError("Local authentication migration 26 must precede journal publication")
    connection.execute("""CREATE TABLE aep.local_journal_pins (
      deployment_id text NOT NULL, environment_id text NOT NULL,
      recovery_generation text NOT NULL CHECK(length(recovery_generation) BETWEEN 1 AND 512),
      record jsonb NOT NULL CHECK(jsonb_typeof(record)='object' AND octet_length(record::text)<=16384),
      PRIMARY KEY(deployment_id,environment_id,recovery_generation),
      FOREIGN KEY(deployment_id,environment_id) REFERENCES aep.local_platforms(deployment_id,environment_id))""")
    connection.execute("""CREATE TABLE aep.local_journal_operations (
      deployment_id text NOT NULL, environment_id text NOT NULL, recovery_generation text NOT NULL,
      operation_id text NOT NULL CHECK(length(operation_id) BETWEEN 1 AND 512),
      kind text NOT NULL CHECK(kind IN ('publish','freeze')),
      request jsonb NOT NULL CHECK(jsonb_typeof(request)='object' AND octet_length(request::text)<=16384),
      request_sha256 text NOT NULL CHECK(request_sha256 ~ '^[a-f0-9]{64}$'),
      state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','verified')),
      receipt jsonb CHECK(receipt IS NULL OR (jsonb_typeof(receipt)='object' AND octet_length(receipt::text)<=16384)),
      CHECK((state='pending' AND receipt IS NULL) OR (state='verified' AND receipt IS NOT NULL)),
      PRIMARY KEY(deployment_id,environment_id,recovery_generation,operation_id),
      FOREIGN KEY(deployment_id,environment_id,recovery_generation) REFERENCES aep.local_journal_pins(deployment_id,environment_id,recovery_generation))""")
    connection.execute("""CREATE UNIQUE INDEX local_journal_once_sequence ON aep.local_journal_operations
      (deployment_id,environment_id,recovery_generation,((request->'entry'->>'sequence')::bigint)) WHERE kind='publish'""")
    connection.execute("""CREATE FUNCTION aep.local_journal_object_version(value jsonb, expected_key text)
      RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
      SELECT (jsonb_typeof(value)='object'
        AND value ?& ARRAY['key','version_id','sha256','bytes']
        AND value-ARRAY['key','version_id','sha256','bytes']='{}'::jsonb
        AND jsonb_typeof(value->'key')='string' AND value->>'key'=expected_key
        AND octet_length(value->>'key') BETWEEN 1 AND 1024
        AND jsonb_typeof(value->'version_id')='string' AND value->>'version_id'<>'null'
        AND length(value->>'version_id') BETWEEN 1 AND 1024
        AND value->>'version_id' ~ '^[ -~]+$'
        AND jsonb_typeof(value->'sha256')='string' AND value->>'sha256' ~ '^[a-f0-9]{64}$'
        AND jsonb_typeof(value->'bytes')='number' AND (value->'bytes')::text ~ '^[1-9][0-9]*$'
        AND (value->>'bytes')::numeric<=16384) IS TRUE
      $$""")
    connection.execute("""CREATE FUNCTION aep.local_journal_guard() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE p jsonb; s jsonb; h jsonb; r jsonb; e jsonb; v jsonb; a record;
      BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Immutable journal evidence'; END IF;
        IF TG_TABLE_NAME='local_journal_pins' THEN
          IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Immutable journal pin'; END IF;
          p:=NEW.record->'pin'; r:=NEW.record->'installation';
          s:=jsonb_build_object('deployment_id',NEW.deployment_id,'environment_id',NEW.environment_id,'recovery_generation',NEW.recovery_generation);
          IF (NEW.record ?& ARRAY['pin','installation'] AND NEW.record-ARRAY['pin','installation']='{}'::jsonb
            AND p->>'format'='aep.local-journal-initialization.v1' AND r->>'format'='aep.local-journal-installation.v1'
            AND p->'identity'=s AND r->'identity'=s AND p->>'profile_sha256' ~ '^[a-f0-9]{64}$'
            AND p ?& ARRAY['format','identity','initialization_id','profile_sha256','service_binding_id','endpoint','region','bucket','key_prefix','head_key']
            AND p-ARRAY['format','identity','initialization_id','profile_sha256','service_binding_id','endpoint','region','bucket','key_prefix','head_key']='{}'::jsonb
            AND r ?& ARRAY['format','identity','kubernetes_api_origin','namespace','pin_uid','pin_sha256','genesis_head']
            AND r-ARRAY['format','identity','kubernetes_api_origin','namespace','pin_uid','pin_sha256','genesis_head']='{}'::jsonb
            AND jsonb_typeof(p->'initialization_id')='string' AND length(p->>'initialization_id') BETWEEN 1 AND 512
            AND jsonb_typeof(r->'pin_uid')='string' AND length(r->>'pin_uid') BETWEEN 1 AND 512
            AND r->>'pin_sha256' ~ '^[a-f0-9]{64}$'
            AND aep.local_journal_object_version(r->'genesis_head',p->>'head_key')
            AND EXISTS(SELECT 1 FROM aep.local_platforms WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND recovery_generation=NEW.recovery_generation)) IS NOT TRUE THEN
            RAISE EXCEPTION 'Unbound original journal pin';
          END IF;
          RETURN NEW;
        END IF;
        IF TG_TABLE_NAME='local_outbox' THEN
          IF TG_OP<>'UPDATE' OR (to_jsonb(NEW)-'external_acknowledgment') IS DISTINCT FROM (to_jsonb(OLD)-'external_acknowledgment')
            OR OLD.external_acknowledgment<>'pending' OR NEW.external_acknowledgment<>'verified'
            OR NOT EXISTS(SELECT 1 FROM aep.local_journal_operations j WHERE j.deployment_id=NEW.deployment_id AND j.environment_id=NEW.environment_id
              AND j.kind='publish' AND j.state='verified' AND j.receipt->'sequence'=to_jsonb(NEW.sequence) AND j.receipt->>'event_sha256'=NEW.event_sha256) THEN
            RAISE EXCEPTION 'Unbound journal acknowledgment';
          END IF;
          RETURN NEW;
        END IF;
        SELECT record INTO p FROM aep.local_journal_pins WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND recovery_generation=NEW.recovery_generation;
        IF p IS NULL THEN RAISE EXCEPTION 'Missing original journal pin'; END IF;
        s:=jsonb_build_object('deployment_id',NEW.deployment_id,'environment_id',NEW.environment_id,'recovery_generation',NEW.recovery_generation,'profile_sha256',p->'pin'->>'profile_sha256');
        r:=NEW.request; h:=r->'predecessor'->'head';
        IF current_user=TG_ARGV[0] AND NEW.kind<>'publish' THEN RAISE EXCEPTION 'Runtime journal freeze refused'; END IF;
        IF (r->'predecessor' ?& ARRAY['head','object_version','etag'] AND (r->'predecessor')-ARRAY['head','object_version','etag']='{}'::jsonb
          AND h ?& ARRAY['format','scope','initialization_pin','revision','phase','sequence','event_sha256','entry','freeze_id']
          AND h-ARRAY['format','scope','initialization_pin','revision','phase','sequence','event_sha256','entry','freeze_id']='{}'::jsonb
          AND h->>'format'='aep.local-journal-head.v1'
          AND h->'scope'=s AND h->'initialization_pin'=p->'pin' AND h->>'phase'='publishing' AND h->'freeze_id'='null'::jsonb
          AND jsonb_typeof(h->'sequence')='number' AND (h->'sequence')::text ~ '^(0|[1-9][0-9]*)$'
          AND (h->>'sequence')::numeric<9007199254740991
          AND jsonb_typeof(h->'revision')='number' AND (h->'revision')::text ~ '^[1-9][0-9]*$'
          AND (h->>'revision')::numeric=(h->>'sequence')::numeric+1
          AND jsonb_typeof(h->'event_sha256')='string' AND h->>'event_sha256' ~ '^[a-f0-9]{64}$'
          AND CASE WHEN h->'sequence'='0'::jsonb THEN h->'entry'='null'::jsonb AND h->>'event_sha256'=repeat('0',64)
              ELSE aep.local_journal_object_version(h->'entry',left(p->'pin'->>'head_key',length(p->'pin'->>'head_key')-5)||'/entries/'||(h->>'sequence')) END
          AND aep.local_journal_object_version(r->'predecessor'->'object_version',p->'pin'->>'head_key')
          AND jsonb_typeof(r->'predecessor'->'etag')='string'
          AND length(r->'predecessor'->>'etag') BETWEEN 1 AND 1024
          AND r->'predecessor'->>'etag' ~ '^[ -~]+$') IS NOT TRUE THEN
          RAISE EXCEPTION 'Unbound journal predecessor';
        END IF;
        IF NEW.kind='publish' THEN
          e:=r->'entry';
          SELECT previous_sha256,event_sha256,record INTO a FROM aep.local_audit WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND sequence=(e->>'sequence')::bigint;
          IF (r ?& ARRAY['entry','entry_sha256','entry_bytes','predecessor'] AND r-ARRAY['entry','entry_sha256','entry_bytes','predecessor']='{}'::jsonb
            AND r->>'entry_sha256' ~ '^[a-f0-9]{64}$' AND jsonb_typeof(r->'entry_bytes')='number'
            AND (r->'entry_bytes')::text ~ '^[1-9][0-9]*$' AND (r->>'entry_bytes')::numeric<=16384
            AND e->'scope'=s AND e->>'format'='aep.local-journal-entry.v1'
            AND e ?& ARRAY['format','scope','sequence','previous_sha256','event_sha256','record','previous_entry']
            AND e-ARRAY['format','scope','sequence','previous_sha256','event_sha256','record','previous_entry']='{}'::jsonb
            AND jsonb_typeof(e->'sequence')='number' AND (e->'sequence')::text ~ '^[1-9][0-9]*$' AND (e->>'sequence')::numeric<=9007199254740991
            AND NEW.operation_id='publish-'||(e->>'sequence')
            AND (e->>'sequence')::numeric=(h->>'sequence')::numeric+1
            AND e->>'previous_sha256'=h->>'event_sha256' AND e->'previous_entry'=h->'entry'
            AND e->>'previous_sha256'=a.previous_sha256 AND e->>'event_sha256'=a.event_sha256 AND e->'record'=a.record
            AND EXISTS(SELECT 1 FROM aep.local_outbox WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND sequence=(e->>'sequence')::bigint AND event_sha256=e->>'event_sha256')) IS NOT TRUE THEN
            RAISE EXCEPTION 'Unbound journal source';
          END IF;
        ELSE
          IF (r ?& ARRAY['head','predecessor'] AND r-ARRAY['head','predecessor']='{}'::jsonb
            AND ((r->'head')-ARRAY['revision','phase','freeze_id'])=(h-ARRAY['revision','phase','freeze_id'])
            AND (r->'head'->>'revision')::numeric=(h->>'revision')::numeric+1
            AND r->'head'->>'phase'='frozen' AND jsonb_typeof(r->'head'->'freeze_id')='string'
            AND length(r->'head'->>'freeze_id') BETWEEN 1 AND 512) IS NOT TRUE THEN RAISE EXCEPTION 'Invalid journal freeze'; END IF;
        END IF;
        IF TG_OP='INSERT' THEN
          IF NEW.state<>'pending' OR NEW.receipt IS NOT NULL THEN RAISE EXCEPTION 'Journal dispatch must be pending'; END IF;
        ELSE
          IF (to_jsonb(NEW)-ARRAY['state','receipt']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['state','receipt']) OR OLD.state<>'pending' OR NEW.state<>'verified' THEN
            RAISE EXCEPTION 'Immutable journal operation';
          END IF;
          v:=NEW.receipt->'observed_head';
          IF (v ?& ARRAY['head','object_version','etag'] AND v-ARRAY['head','object_version','etag']='{}'::jsonb
            AND NEW.receipt->'scope'=s AND v->'head'->'scope'=s AND v->'head'->'initialization_pin'=p->'pin'
            AND v->'head' ?& ARRAY['format','scope','initialization_pin','revision','phase','sequence','event_sha256','entry','freeze_id']
            AND (v->'head')-ARRAY['format','scope','initialization_pin','revision','phase','sequence','event_sha256','entry','freeze_id']='{}'::jsonb
            AND v->'head'->>'format'='aep.local-journal-head.v1'
            AND aep.local_journal_object_version(v->'object_version',p->'pin'->>'head_key')
            AND jsonb_typeof(v->'etag')='string' AND length(v->>'etag') BETWEEN 1 AND 1024
            AND v->>'etag' ~ '^[ -~]+$'
            AND jsonb_typeof(v->'head'->'revision')='number' AND (v->'head'->'revision')::text ~ '^[1-9][0-9]*$'
            AND (v->'head'->>'revision')::numeric<=9007199254740991
            AND (v->'head'->>'revision')::numeric=(h->>'revision')::numeric+1) IS NOT TRUE THEN RAISE EXCEPTION 'Unbound journal receipt'; END IF;
          IF NEW.kind='publish' THEN
            IF (NEW.receipt ?& ARRAY['scope','sequence','event_sha256','entry','observed_head'] AND NEW.receipt-ARRAY['scope','sequence','event_sha256','entry','observed_head']='{}'::jsonb
              AND NEW.receipt->'sequence'=e->'sequence' AND NEW.receipt->>'event_sha256'=e->>'event_sha256'
              AND v->'head'->'sequence'=e->'sequence' AND v->'head'->>'event_sha256'=e->>'event_sha256'
              AND v->'head'->'entry'=NEW.receipt->'entry' AND v->'head'->>'phase'='publishing' AND v->'head'->'freeze_id'='null'::jsonb
              AND aep.local_journal_object_version(NEW.receipt->'entry',left(p->'pin'->>'head_key',length(p->'pin'->>'head_key')-5)||'/entries/'||(e->>'sequence'))
              AND NEW.receipt->'entry'->'sha256'=r->'entry_sha256' AND NEW.receipt->'entry'->'bytes'=r->'entry_bytes') IS NOT TRUE THEN RAISE EXCEPTION 'Unbound publication receipt'; END IF;
          ELSE
            IF (NEW.receipt ?& ARRAY['scope','freeze_id','observed_head'] AND NEW.receipt-ARRAY['scope','freeze_id','observed_head']='{}'::jsonb
              AND v->'head'=r->'head' AND NEW.receipt->'freeze_id'=r->'head'->'freeze_id') IS NOT TRUE THEN RAISE EXCEPTION 'Unbound freeze receipt'; END IF;
          END IF;
        END IF;
        RETURN NEW;
      END $$""")
    # The original insertion guards stay intact. Only the acknowledgment column
    # can now move after the matching exact receipt has been inserted.
    connection.execute(
        "ALTER TABLE aep.local_outbox DROP CONSTRAINT local_outbox_external_acknowledgment_check"
    )
    connection.execute(
        "ALTER TABLE aep.local_outbox ADD CONSTRAINT local_outbox_external_acknowledgment_check CHECK(external_acknowledgment IN ('pending','verified'))"
    )
    connection.execute("DROP TRIGGER immutable ON aep.local_outbox")
    for table, events in (
        ("local_journal_pins", "INSERT OR UPDATE OR DELETE"),
        ("local_journal_operations", "INSERT OR UPDATE OR DELETE"),
        ("local_outbox", "UPDATE OR DELETE"),
    ):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER journal_publication BEFORE {} ON {} FOR EACH ROW EXECUTE FUNCTION aep.local_journal_guard({})"
            ).format(sql.SQL(events), sql.Identifier("aep", table), sql.Literal(runtime))
        )
    for table in ("local_journal_pins", "local_journal_operations"):
        connection.execute(
            sql.SQL("REVOKE ALL ON {} FROM PUBLIC, {}").format(
                sql.Identifier("aep", table), sql.Identifier(runtime)
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(
                sql.Identifier("aep", table), sql.Identifier(runtime)
            )
        )
    connection.execute(
        sql.SQL(
            "GRANT INSERT (deployment_id,environment_id,recovery_generation,operation_id,kind,request,request_sha256), UPDATE (state,receipt) ON aep.local_journal_operations TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(
        sql.SQL("GRANT UPDATE (external_acknowledgment) ON aep.local_outbox TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.local_journal_guard() FROM PUBLIC")
    connection.execute(
        "REVOKE ALL ON FUNCTION aep.local_journal_object_version(jsonb,text) FROM PUBLIC"
    )
    connection.execute(
        sql.SQL(
            "GRANT EXECUTE ON FUNCTION aep.local_journal_object_version(jsonb,text) TO {}"
        ).format(sql.Identifier(runtime))
    )
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.local_journal_guard() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(28)").format(ledger))
