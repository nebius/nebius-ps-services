"""Migration 26: column-limited runtime authentication and invoker guards."""

from psycopg import sql

from .common import AUTH_COLUMNS


def migrate_local_authentication(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=26").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=25").format(ledger)
    ).fetchone():
        raise ValueError("Local operators migration 25 must precede authentication")
    connection.execute("ALTER TABLE aep.local_challenges ALTER COLUMN account_key DROP NOT NULL")
    connection.execute(
        "ALTER TABLE aep.local_challenges DROP CONSTRAINT local_challenges_stage_check"
    )
    connection.execute("""ALTER TABLE aep.local_challenges ADD CHECK(stage IN ('unbound','password','mfa','complete','recovery_only')),
        ADD CHECK(((stage='unbound' AND account_key IS NULL AND operator_id IS NULL AND account_revision IS NULL AND enrollment_id IS NULL AND password_at IS NULL) OR
          (stage<>'unbound' AND account_key IS NOT NULL AND ((operator_id IS NULL AND account_revision IS NULL AND enrollment_id IS NULL) OR
            (operator_id IS NOT NULL AND account_revision BETWEEN 1 AND 9007199254740991)))) IS TRUE)""")
    connection.execute("""CREATE FUNCTION aep.local_auth_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE t timestamptz := clock_timestamp();
      BEGIN
        IF current_user<>TG_ARGV[0] THEN
          IF TG_OP='DELETE' THEN RETURN OLD; END IF;
          RETURN NEW;
        END IF;
        IF TG_TABLE_NAME='local_enrollments' THEN
          IF TG_OP<>'UPDATE' OR NEW.last_counter<OLD.last_counter OR NEW.last_counter>9007199254740991
             OR OLD.state<>'confirmed' OR NEW.consumed_slots[1:cardinality(OLD.consumed_slots)] IS DISTINCT FROM OLD.consumed_slots
             OR EXISTS(SELECT 1 FROM unnest(NEW.consumed_slots) s WHERE s IS NULL OR s<0 OR s>9)
             OR cardinality(NEW.consumed_slots)<>(SELECT count(DISTINCT s) FROM unnest(NEW.consumed_slots) s)
             OR (NEW.consumed_slots IS DISTINCT FROM OLD.consumed_slots AND
                (cardinality(NEW.consumed_slots)<>cardinality(OLD.consumed_slots)+1 OR array_ndims(NEW.consumed_slots)<>1
                 OR array_lower(NEW.consumed_slots,1)<>1 OR NEW.last_counter<>OLD.last_counter))
             OR (to_jsonb(NEW)-ARRAY['last_counter','consumed_slots']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['last_counter','consumed_slots']) THEN
            RAISE EXCEPTION 'Invalid local factor transition';
          END IF;
        ELSIF TG_TABLE_NAME='local_challenges' THEN
          IF TG_OP='INSERT' THEN
            IF NEW.stage<>'unbound' OR NEW.created_at>t OR NEW.expires_at<=t OR NEW.expires_at>NEW.created_at+interval '300 seconds'
               OR (NEW.purpose='login' AND NEW.prior_session_hash IS NOT NULL) OR (NEW.purpose='sensitive' AND NEW.prior_session_hash IS NULL) THEN
              RAISE EXCEPTION 'Invalid local challenge admission';
            END IF;
          ELSE
            IF (to_jsonb(NEW)-ARRAY['account_key','operator_id','account_revision','enrollment_id','stage','password_at']) IS DISTINCT FROM
               (to_jsonb(OLD)-ARRAY['account_key','operator_id','account_revision','enrollment_id','stage','password_at']) OR OLD.expires_at<=t THEN
              RAISE EXCEPTION 'Immutable local challenge';
            END IF;
            IF OLD.stage='unbound' THEN
              IF NEW.stage<>'password' OR NEW.password_at IS NOT NULL OR NEW.account_key IS NULL THEN
                RAISE EXCEPTION 'Invalid local challenge binding';
              END IF;
              IF NEW.operator_id IS NOT NULL AND NOT EXISTS(SELECT 1 FROM aep.local_operators o WHERE o.deployment_id=NEW.deployment_id AND o.environment_id=NEW.environment_id
                AND o.operator_id=NEW.operator_id AND o.revision=NEW.account_revision AND o.active_enrollment IS NOT DISTINCT FROM NEW.enrollment_id) THEN
                RAISE EXCEPTION 'Invalid local account observation';
              END IF;
              IF NEW.prior_session_hash IS NOT NULL AND NOT EXISTS(SELECT 1 FROM aep.local_sessions s WHERE s.deployment_id=NEW.deployment_id AND s.environment_id=NEW.environment_id
                AND s.session_hash=NEW.prior_session_hash
                AND NOT s.revoked AND s.authority='authenticated' AND s.expires_at>t AND s.idle_expires_at>t) THEN
                RAISE EXCEPTION 'Invalid local predecessor';
              END IF;
            ELSE
              IF (to_jsonb(NEW)-ARRAY['stage','password_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['stage','password_at']) OR
                (((OLD.stage='password' AND NEW.stage='mfa' AND OLD.password_at IS NULL AND NEW.password_at BETWEEN OLD.created_at AND t) OR
                     (OLD.stage='mfa' AND NEW.stage IN ('complete','recovery_only') AND NEW.password_at IS NOT DISTINCT FROM OLD.password_at)) IS NOT TRUE) THEN
                RAISE EXCEPTION 'Invalid local challenge stage';
              END IF;
            END IF;
          END IF;
        ELSIF TG_TABLE_NAME='local_attempts' THEN
          IF TG_OP='INSERT' THEN
            IF NEW.status<>'pending' OR NEW.kind NOT IN ('password','mfa','recovery') OR NEW.created_at>t OR NEW.ip_key IS NULL THEN
              RAISE EXCEPTION 'Invalid local attempt admission';
            END IF;
          ELSIF OLD.status<>'pending' OR NEW.status NOT IN ('failed','succeeded') OR
             (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
            RAISE EXCEPTION 'Immutable local attempt';
          END IF;
        ELSIF TG_TABLE_NAME='local_buckets' THEN
          IF TG_OP='DELETE' THEN
            IF OLD.expires_at>t OR EXISTS(SELECT 1 FROM aep.local_attempts a WHERE a.deployment_id=OLD.deployment_id AND a.environment_id=OLD.environment_id AND a.status='pending'
              AND (a.account_key=OLD.bucket_key OR a.ip_key=OLD.bucket_key)) THEN RAISE EXCEPTION 'Retained local reservation'; END IF;
            RETURN OLD;
          END IF;
          IF NOT isfinite(NEW.expires_at) OR NEW.expires_at<=t OR NEW.expires_at>t+interval '300 seconds' OR
            (TG_OP='UPDATE' AND (to_jsonb(NEW)-'expires_at') IS DISTINCT FROM (to_jsonb(OLD)-'expires_at')) THEN
            RAISE EXCEPTION 'Invalid local bucket';
          END IF;
        ELSIF TG_TABLE_NAME='local_sessions' THEN
          IF TG_OP='INSERT' THEN
            IF NEW.created_at>t OR NEW.expires_at<=t OR NEW.revoked OR NEW.idle_expires_at<=t OR NEW.idle_expires_at>NEW.created_at+interval '900 seconds'
              OR NEW.password_at IS NULL OR NEW.password_at>NEW.created_at OR NEW.password_at<NEW.created_at-interval '300 seconds'
              OR (NEW.authority='authenticated' AND (NEW.totp_at IS NULL OR NEW.totp_at>NEW.created_at OR NEW.totp_at<NEW.created_at-interval '300 seconds'
                OR NEW.sensitive_until IS NULL OR NEW.sensitive_until>least(NEW.password_at,NEW.totp_at)+interval '300 seconds')) THEN
              RAISE EXCEPTION 'Invalid local session admission';
            END IF;
            IF NOT EXISTS(SELECT 1 FROM aep.local_operators o JOIN aep.local_enrollments e ON e.deployment_id=o.deployment_id AND e.environment_id=o.environment_id AND e.enrollment_id=o.active_enrollment
              WHERE o.deployment_id=NEW.deployment_id AND o.environment_id=NEW.environment_id AND o.operator_id=NEW.operator_id AND o.enabled AND o.revision=NEW.account_revision
              AND e.enrollment_id=NEW.enrollment_id AND e.state='confirmed' AND e.recovery_generation=NEW.recovery_generation) THEN
              RAISE EXCEPTION 'Invalid local session subject';
            END IF;
          ELSE
            IF (to_jsonb(NEW)-ARRAY['revoked','idle_expires_at']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['revoked','idle_expires_at']) OR (OLD.revoked AND NOT NEW.revoked)
              OR (NEW.idle_expires_at IS DISTINCT FROM OLD.idle_expires_at AND
                (OLD.revoked OR OLD.expires_at<=t OR OLD.idle_expires_at<=t OR NEW.idle_expires_at<OLD.idle_expires_at OR NEW.idle_expires_at>t+interval '900 seconds' OR NEW.idle_expires_at>OLD.expires_at)) THEN
              RAISE EXCEPTION 'Immutable local session authority';
            END IF;
          END IF;
        END IF;
        RETURN NEW;
      END $$""")
    for table in (
        "local_enrollments",
        "local_challenges",
        "local_attempts",
        "local_buckets",
        "local_sessions",
    ):
        events = "UPDATE" if table == "local_enrollments" else "INSERT OR UPDATE"
        if table == "local_buckets":
            events += " OR DELETE"
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER runtime_guard BEFORE {} ON {} FOR EACH ROW EXECUTE FUNCTION aep.local_auth_guard({})"
            ).format(sql.SQL(events), sql.Identifier("aep", table), sql.Literal(runtime))
        )
    _journal(connection, runtime)
    updates = {
        "local_platforms": ("epoch", "sequence", "head_sha256"),
        "local_enrollments": ("last_counter", "consumed_slots"),
        "local_challenges": (
            "account_key",
            "operator_id",
            "account_revision",
            "enrollment_id",
            "stage",
            "password_at",
        ),
        "local_attempts": ("status",),
        "local_buckets": ("expires_at",),
        "local_sessions": ("revoked", "idle_expires_at"),
    }
    for table, columns in AUTH_COLUMNS.items():
        grants = [("SELECT", columns)]
        if table in updates:
            grants.append(("UPDATE", updates[table]))
        if table in (
            "local_challenges",
            "local_attempts",
            "local_buckets",
            "local_sessions",
            "local_audit",
            "local_outbox",
            "local_denials",
        ):
            grants.append(("INSERT", columns))
        for privilege, names in grants:
            connection.execute(
                sql.SQL("GRANT {} ({}) ON {} TO {}").format(
                    sql.SQL(privilege),
                    sql.SQL(",").join(map(sql.Identifier, names)),
                    sql.Identifier("aep", table),
                    sql.Identifier(runtime),
                )
            )
    connection.execute(
        sql.SQL("GRANT DELETE ON aep.local_buckets TO {}").format(sql.Identifier(runtime))
    )
    for function in ("local_auth_guard", "local_auth_journal_guard", "local_replay_facts_guard"):
        signature = "()" if function != "local_replay_facts_guard" else "(jsonb,text,text)"
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION {}{} FROM PUBLIC").format(
                sql.Identifier("aep", function), sql.SQL(signature)
            )
        )
        # Invoker trigger calls the fact function; it gains no owner authority.
        connection.execute(
            sql.SQL("GRANT EXECUTE ON FUNCTION {}{} TO {}").format(
                sql.Identifier("aep", function), sql.SQL(signature), sql.Identifier(runtime)
            )
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(26)").format(ledger))


def _journal(connection, runtime):
    _facts(connection)
    connection.execute("""CREATE FUNCTION aep.local_auth_journal_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE a record; e record; r jsonb;
      BEGIN
        IF TG_TABLE_NAME='local_platforms' THEN
          IF NEW.sequence=OLD.sequence THEN
            IF NEW.head_sha256<>OLD.head_sha256 THEN RAISE EXCEPTION 'Unbound local head'; END IF;
          ELSE
            IF NEW.sequence<>OLD.sequence+1 OR NOT EXISTS(SELECT 1 FROM aep.local_audit audit_event JOIN aep.local_outbox o USING(deployment_id,environment_id,sequence,event_sha256)
              WHERE audit_event.deployment_id=NEW.deployment_id AND audit_event.environment_id=NEW.environment_id AND audit_event.sequence=NEW.sequence AND audit_event.previous_sha256=OLD.head_sha256
                AND audit_event.event_sha256=NEW.head_sha256 AND (audit_event.record->>'epoch')::bigint=NEW.epoch) THEN RAISE EXCEPTION 'Unbound local head'; END IF;
          END IF;
          RETURN NEW;
        END IF;
        SELECT deployment_id,environment_id,recovery_generation,epoch,sequence,head_sha256 INTO a FROM aep.local_platforms WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id;
        IF a IS NULL OR NEW.sequence<>a.sequence+1 THEN RAISE EXCEPTION 'Unbound local event'; END IF;
        IF TG_TABLE_NAME='local_audit' THEN
          r := NEW.record;
          IF (NEW.previous_sha256=a.head_sha256 AND jsonb_typeof(r)='object'
             AND r-ARRAY['actor','authority_scope','deployment_id','environment_id','operation','resource_id','outcome','epoch','sequence','occurred_at','replay_facts_version','recovery_generation','replay_facts']='{}'::jsonb
             AND (SELECT count(*) FROM jsonb_object_keys(r))=13 AND r->>'actor'=session_user AND r->>'authority_scope'='platform'
             AND r->>'deployment_id'=NEW.deployment_id AND r->>'environment_id'=NEW.environment_id
             AND r->'epoch'=to_jsonb(a.epoch) AND r->'sequence'=to_jsonb(NEW.sequence)
             AND jsonb_typeof(r->'resource_id')='string' AND length(r->>'resource_id') BETWEEN 1 AND 512
             AND r->>'outcome' IN ('succeeded','denied') AND jsonb_typeof(r->'occurred_at')='string'
             AND (r->>'occurred_at')::timestamptz<=clock_timestamp() AND isfinite((r->>'occurred_at')::timestamptz)
             AND r->>'replay_facts_version'='1' AND jsonb_typeof(r->'replay_facts_version')='number' AND r->>'recovery_generation'=a.recovery_generation
             AND (CASE WHEN current_user=TG_ARGV[0] THEN r->>'operation' IN ('factor.result','session.login','session.recovery')
                  ELSE r->>'operation' IN ('factor.result','enrollment.prepare','enrollment.custody','enrollment.disclosure_claim','enrollment.abandon','enrollment.confirm','operator.disable') END)) IS NOT TRUE THEN
            RAISE EXCEPTION 'Invalid local audit record';
          END IF;
          PERFORM aep.local_replay_facts_guard(r, NEW.deployment_id, NEW.environment_id);
        ELSE
          SELECT event_sha256,record INTO e FROM aep.local_audit WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND sequence=NEW.sequence;
          IF e IS NULL OR e.event_sha256<>NEW.event_sha256 THEN RAISE EXCEPTION 'Unbound local outbox'; END IF;
          IF TG_TABLE_NAME='local_denials' AND (e.record->>'operation' NOT IN ('session.recovery','enrollment.abandon','enrollment.confirm','operator.disable') OR
            NOT EXISTS(SELECT 1 FROM aep.local_outbox WHERE deployment_id=NEW.deployment_id AND environment_id=NEW.environment_id AND sequence=NEW.sequence AND event_sha256=NEW.event_sha256)) THEN
            RAISE EXCEPTION 'Unbound local denial';
          END IF;
        END IF;
        RETURN NEW;
      END $$""")
    for table in ("local_platforms", "local_audit", "local_outbox", "local_denials"):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER journal_order BEFORE {} ON {} FOR EACH ROW EXECUTE FUNCTION aep.local_auth_journal_guard({})"
            ).format(
                sql.SQL("UPDATE" if table == "local_platforms" else "INSERT"),
                sql.Identifier("aep", table),
                sql.Literal(runtime),
            )
        )


def _facts(connection):
    # Built below beside the authoritative event producer; no credential projection.
    connection.execute("""CREATE FUNCTION aep.local_replay_facts_guard(r jsonb, deployment text, environment text) RETURNS void
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE op text := r->>'operation'; facts jsonb := r->'replay_facts'; subject text := r->>'resource_id'; e record; o record; expected jsonb; f jsonb; k text;
      BEGIN
        IF jsonb_typeof(facts)<>'array' OR jsonb_array_length(facts)>2 THEN RAISE EXCEPTION 'Invalid local replay facts'; END IF;
        FOR f IN SELECT value FROM jsonb_array_elements(facts) LOOP
          IF jsonb_typeof(f)<>'object' THEN RAISE EXCEPTION 'Invalid local replay fact'; END IF;
          FOREACH k IN ARRAY ARRAY['account_revision','counter','slot'] LOOP
            IF f ? k AND NOT (jsonb_typeof(f->k)='number' AND (f->k)::text ~ '^(0|[1-9][0-9]*)$' AND (f->>k)::numeric<=9007199254740991) THEN
              RAISE EXCEPTION 'Invalid local fact integer';
            END IF;
          END LOOP;
        END LOOP;
        IF op IN ('factor.result','enrollment.custody') THEN
          expected := '[]'::jsonb;
        ELSIF op LIKE 'enrollment.%' THEN
          SELECT enrollment_id,operator_id,kind,bootstrap_id,bootstrap_uid,state,disclosure_claimed,last_counter INTO e FROM aep.local_enrollments
            WHERE deployment_id=deployment AND environment_id=environment AND enrollment_id=subject;
          IF e IS NULL THEN RAISE EXCEPTION 'Missing local fact subject'; END IF;
          IF op='enrollment.prepare' THEN
            expected := CASE WHEN e.kind='initial' THEN jsonb_build_array(jsonb_build_object('kind','bootstrap_consumed','bootstrap_id',e.bootstrap_id,'secret_uid',e.bootstrap_uid,'operator_id',e.operator_id,'enrollment_id',subject)) ELSE '[]'::jsonb END;
          ELSIF op='enrollment.disclosure_claim' THEN
            IF NOT e.disclosure_claimed THEN RAISE EXCEPTION 'Missing disclosure claim'; END IF;
            expected := jsonb_build_array(jsonb_build_object('kind','disclosure_claimed','operator_id',e.operator_id,'enrollment_id',subject));
          ELSIF op='enrollment.abandon' THEN
            IF e.state<>'abandoned' THEN RAISE EXCEPTION 'Missing abandonment'; END IF;
            expected := jsonb_build_array(jsonb_build_object('kind','enrollment_abandoned','operator_id',e.operator_id,'enrollment_id',subject));
          ELSE
            SELECT operator_id,revision,active_enrollment INTO o FROM aep.local_operators WHERE deployment_id=deployment AND environment_id=environment AND operator_id=e.operator_id;
            IF e.state<>'confirmed' OR o.active_enrollment<>subject OR e.last_counter<0 OR e.last_counter>9007199254740991 OR
              NOT (facts->0 ? 'predecessor_enrollment_id') OR NOT (facts->0->'predecessor_enrollment_id'='null'::jsonb OR
                (jsonb_typeof(facts->0->'predecessor_enrollment_id')='string' AND length(facts->0->>'predecessor_enrollment_id') BETWEEN 1 AND 512)) THEN RAISE EXCEPTION 'Invalid enrollment fact'; END IF;
            expected := jsonb_build_array(jsonb_build_object('kind','enrollment_committed','operator_id',e.operator_id,'account_revision',o.revision,'enrollment_id',subject,'predecessor_enrollment_id',facts->0->'predecessor_enrollment_id'),
              jsonb_build_object('kind','totp_consumed','operator_id',e.operator_id,'enrollment_id',subject,'counter',e.last_counter));
          END IF;
        ELSE
          SELECT operator_id,revision,enabled,active_enrollment INTO o FROM aep.local_operators WHERE deployment_id=deployment AND environment_id=environment AND operator_id=subject;
          IF o IS NULL THEN RAISE EXCEPTION 'Missing local account fact'; END IF;
          IF op='operator.disable' THEN
            IF o.enabled THEN RAISE EXCEPTION 'Missing disable'; END IF;
            expected := jsonb_build_array(jsonb_build_object('kind','operator_disabled','operator_id',subject,'account_revision',o.revision,'enrollment_id',o.active_enrollment));
          ELSE
            SELECT last_counter,consumed_slots INTO e FROM aep.local_enrollments WHERE deployment_id=deployment AND environment_id=environment AND enrollment_id=o.active_enrollment;
            IF e IS NULL THEN RAISE EXCEPTION 'Missing local factor fact'; END IF;
            IF op='session.login' THEN
              IF e.last_counter<0 OR e.last_counter>9007199254740991 THEN RAISE EXCEPTION 'Invalid local counter'; END IF;
              expected := jsonb_build_array(jsonb_build_object('kind','totp_consumed','operator_id',subject,'enrollment_id',o.active_enrollment,'counter',e.last_counter));
            ELSE
              IF cardinality(e.consumed_slots)<1 THEN RAISE EXCEPTION 'Missing local recovery slot'; END IF;
              expected := jsonb_build_array(jsonb_build_object('kind','recovery_slot_consumed','operator_id',subject,'enrollment_id',o.active_enrollment,'slot',e.consumed_slots[cardinality(e.consumed_slots)]));
            END IF;
          END IF;
        END IF;
        IF facts IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Invalid local replay facts'; END IF;
      END $$""")
