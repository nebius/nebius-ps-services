"""Migration 43: sticky project draft disablement with retained credential custody."""

from psycopg import sql


def migrate_model_connection_disablement(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=43").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=42").format(ledger)
    ).fetchone():
        raise ValueError("Model connection disablement requires migration 42")
    connection.execute(
        "LOCK TABLE aep.model_connections, aep.model_connection_revisions, aep.model_credentials IN ACCESS EXCLUSIVE MODE"
    )
    owner = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.model_connections'::regclass"
    ).fetchone()
    if owner != (True, True, True):
        raise ValueError("Model connection migration requires the checked forced-RLS owner")
    connection.execute("ALTER TABLE aep.model_connections NO FORCE ROW LEVEL SECURITY")
    row_security = connection.execute("SHOW row_security").fetchone()[0]
    connection.execute("SET LOCAL row_security=off")
    if connection.execute(
        "SELECT 1 FROM aep.model_connections WHERE application_project_id IS NOT NULL AND (state<>'draft' OR active_revision IS NOT NULL OR credential_generation IS NOT NULL OR blocking_codes IS DISTINCT FROM '[\"provider_not_qualified\"]'::jsonb) LIMIT 1"
    ).fetchone():
        raise ValueError("Project model connection predecessor is not a proven never-active draft")
    connection.execute("SELECT set_config('row_security',%s,true)", (row_security,))
    connection.execute("ALTER TABLE aep.model_connections FORCE ROW LEVEL SECURITY")
    connection.execute("""
        CREATE TABLE aep.project_model_connection_disablements (
          tenant_id text NOT NULL, application_project_id text NOT NULL,
          connection_id text NOT NULL, revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
          candidate_digest text NOT NULL CHECK(candidate_digest ~ '^[a-f0-9]{64}$'),
          operation_id text NOT NULL, principal_id text NOT NULL, record jsonb NOT NULL,
          PRIMARY KEY(tenant_id,application_project_id,connection_id), UNIQUE(tenant_id,application_project_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,connection_id)
            REFERENCES aep.model_connections(tenant_id,owner_key,connection_id),
          FOREIGN KEY(tenant_id,application_project_id,connection_id,revision)
            REFERENCES aep.model_connection_revisions(tenant_id,owner_key,connection_id,revision),
          FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
          FOREIGN KEY(tenant_id,event_id) REFERENCES aep.access_audit(tenant_id,event_id),
          event_id text GENERATED ALWAYS AS (operation_id) STORED,
          CHECK(record=jsonb_build_object('operation_id',operation_id,'tenant_id',tenant_id,
            'application_project_id',application_project_id,'owner_scope','project','connection_id',connection_id,
            'revision',revision,'kind','disable','state','succeeded','blocking_codes','[]'::jsonb,
            'created_at',record->>'created_at') AND (record->>'created_at')::timestamptz IS NOT NULL)
        )
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_project_model_connection_disablement() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE head aep.model_connections%ROWTYPE; digest text; event jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable fence is immutable';
          END IF;
          SELECT * INTO head FROM aep.model_connections WHERE tenant_id=NEW.tenant_id
            AND owner_key=NEW.application_project_id AND connection_id=NEW.connection_id FOR UPDATE;
          SELECT candidate_digest INTO digest FROM aep.model_connection_revisions WHERE tenant_id=NEW.tenant_id
            AND owner_key=NEW.application_project_id AND connection_id=NEW.connection_id AND revision=head.revision;
          IF head.connection_id IS NULL OR head.revision<>NEW.revision OR digest IS DISTINCT FROM NEW.candidate_digest
            OR head.active_revision IS NOT NULL OR head.credential_generation IS NOT NULL OR head.state<>'draft'
            OR head.blocking_codes IS DISTINCT FROM '["provider_not_qualified"]'::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable predecessor differs';
          END IF;
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a WHERE a.tenant_id=NEW.tenant_id
            AND a.application_project_id=NEW.application_project_id AND a.event_id=NEW.operation_id;
          SELECT o.record INTO outbox FROM aep.access_outbox o WHERE o.tenant_id=NEW.tenant_id
            AND o.application_project_id=NEW.application_project_id AND o.event_id=NEW.operation_id;
          expected=jsonb_build_object('event_id',NEW.operation_id,'tenant_id',NEW.tenant_id,'actor_id',NEW.principal_id,
            'operation','disable_project_model_connection','outcome','succeeded','resource_id',NEW.connection_id,
            'revision',NEW.revision,'occurred_at',NEW.record->>'created_at','changed_permissions','[]'::jsonb);
          IF event IS DISTINCT FROM expected OR metadata IS DISTINCT FROM jsonb_build_object('application_project_id',NEW.application_project_id)
            OR outbox IS DISTINCT FROM (expected || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable journals differ';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_disabled_model_connection_head() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE fenced boolean;
        BEGIN
          IF TG_OP='INSERT' THEN
            IF NEW.application_project_id IS NOT NULL AND NEW.state='disabled' THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Initial disabled connection lacks command admission';
            END IF;
            RETURN NEW;
          END IF;
          IF OLD.application_project_id IS NULL THEN
            IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW;
          END IF;
          SELECT EXISTS(SELECT 1 FROM aep.project_model_connection_disablements WHERE tenant_id=OLD.tenant_id
            AND application_project_id=OLD.application_project_id AND connection_id=OLD.connection_id) INTO fenced;
          IF TG_OP='DELETE' THEN
            IF fenced THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disabled connection head is retained'; END IF;
            RETURN OLD;
          END IF;
          IF fenced THEN
            IF OLD.state='disabled' OR NEW.state<>'disabled' OR NEW.blocking_codes IS DISTINCT FROM '["connection_disabled"]'::jsonb
              OR (to_jsonb(NEW)-'owner_key'-'state'-'blocking_codes') IS DISTINCT FROM (to_jsonb(OLD)-'owner_key'-'state'-'blocking_codes') THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disablement is sticky';
            END IF;
          ELSIF NEW.state='disabled' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disabled connection lacks its fence';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_disabled_model_connection_revision() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE head_state text;
        BEGIN
          IF NEW.application_project_id IS NULL THEN RETURN NEW; END IF;
          SELECT state INTO head_state FROM aep.model_connections WHERE tenant_id=NEW.tenant_id
            AND owner_key=NEW.application_project_id AND connection_id=NEW.connection_id FOR UPDATE;
          IF head_state='disabled' OR EXISTS(SELECT 1 FROM aep.project_model_connection_disablements
            WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disabled model connection cannot be revised';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_disabled_model_connection_credential() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE head_state text;
        BEGIN
          IF NEW.application_project_id IS NULL THEN RETURN NEW; END IF;
          -- Services already lock the head before credential rows. Direct UPDATE
          -- callers can reverse this order and may be aborted by deadlock detection.
          SELECT state INTO head_state FROM aep.model_connections WHERE tenant_id=NEW.tenant_id
            AND owner_key=NEW.application_project_id AND connection_id=NEW.connection_id FOR UPDATE;
          IF (TG_OP='INSERT' OR NEW.status IN ('uncertain','staged')) AND
            (head_state='disabled' OR EXISTS(SELECT 1 FROM aep.project_model_connection_disablements
              WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disabled connection cannot admit or stage credentials';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_disabled_model_connection_head() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.model_connections WHERE tenant_id=NEW.tenant_id
            AND owner_key=NEW.application_project_id AND connection_id=NEW.connection_id AND revision=NEW.revision
            AND state='disabled' AND active_revision IS NULL AND credential_generation IS NULL
            AND blocking_codes='["connection_disabled"]'::jsonb) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection fence lacks disabled head';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_project_model_connection_disablement() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.project_model_connection_disablements WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND operation_id=NEW.event_id
            AND principal_id=NEW.record->>'actor_id' AND connection_id=NEW.record->>'resource_id'
            AND revision=(NEW.record->>'revision')::bigint) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable journal lacks its fence';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_project_model_connection_disablement_journal() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF OLD.record->>'operation'='disable_project_model_connection' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable journal is immutable';
          END IF;
          IF TG_OP='UPDATE' THEN
            IF NEW.record->>'operation'='disable_project_model_connection' THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable journal requires insert admission';
            END IF;
            RETURN NEW;
          END IF;
          RETURN OLD;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_project_model_connection_disablement_outbox() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE event jsonb; metadata jsonb;
        BEGIN
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id
            AND a.event_id=NEW.event_id;
          IF (NEW.record->>'operation'='disable_project_model_connection'
              OR event->>'operation'='disable_project_model_connection')
            AND NEW.record IS DISTINCT FROM (event || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Model connection disable outbox differs from audit';
          END IF;
          RETURN NEW;
        END $$
    """)

    functions = (
        "check_project_model_connection_disablement",
        "guard_disabled_model_connection_head",
        "guard_disabled_model_connection_revision",
        "guard_disabled_model_connection_credential",
        "complete_disabled_model_connection_head",
        "complete_project_model_connection_disablement",
        "guard_project_model_connection_disablement_journal",
        "check_project_model_connection_disablement_outbox",
    )
    for function in functions:
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(function))
        )
    for trigger, timing, table, function in (
        (
            "project_model_connection_disable_guard",
            "BEFORE INSERT OR UPDATE OR DELETE",
            "project_model_connection_disablements",
            "check_project_model_connection_disablement",
        ),
        (
            "disabled_model_connection_head_guard",
            "BEFORE INSERT OR UPDATE OR DELETE",
            "model_connections",
            "guard_disabled_model_connection_head",
        ),
        (
            "disabled_model_connection_revision_guard",
            "BEFORE INSERT",
            "model_connection_revisions",
            "guard_disabled_model_connection_revision",
        ),
        (
            "disabled_model_connection_credential_guard",
            "BEFORE INSERT OR UPDATE",
            "model_credentials",
            "guard_disabled_model_connection_credential",
        ),
        (
            "model_connection_disable_outbox_insert",
            "BEFORE INSERT",
            "access_outbox",
            "check_project_model_connection_disablement_outbox",
        ),
    ):
        connection.execute(
            sql.SQL("CREATE TRIGGER {} {} ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.{}()").format(
                sql.Identifier(trigger),
                sql.SQL(timing),
                sql.Identifier(table),
                sql.Identifier(function),
            )
        )
    connection.execute(
        "CREATE CONSTRAINT TRIGGER disabled_model_connection_head_complete AFTER INSERT ON aep.project_model_connection_disablements DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION aep.complete_disabled_model_connection_head()"
    )
    for table in ("access_audit", "access_outbox"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER model_connection_disable_complete AFTER INSERT ON aep.{} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.record->>'operation'='disable_project_model_connection') EXECUTE FUNCTION aep.complete_project_model_connection_disablement()"
            ).format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER model_connection_disable_journal_immutable BEFORE UPDATE OR DELETE ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.guard_project_model_connection_disablement_journal()"
            ).format(sql.Identifier(table))
        )
    connection.execute(
        "ALTER TABLE aep.project_model_connection_disablements ENABLE ROW LEVEL SECURITY"
    )
    connection.execute(
        "ALTER TABLE aep.project_model_connection_disablements FORCE ROW LEVEL SECURITY"
    )
    connection.execute(
        "CREATE POLICY scoped ON aep.project_model_connection_disablements USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')) WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'') AND principal_id=nullif(current_setting('aep.principal_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.project_model_connection_disablements TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(43)").format(ledger))
