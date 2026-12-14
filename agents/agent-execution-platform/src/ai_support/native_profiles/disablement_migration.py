"""Migration 41: immutable never-active native-profile disablement fences."""

from psycopg import sql


def migrate_native_profile_disablement(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=41").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=24").format(ledger)
    ).fetchone():
        raise ValueError("Native profile disablement requires migration 24")
    connection.execute(
        "LOCK TABLE aep.native_profile_heads, aep.native_profile_revisions IN ACCESS EXCLUSIVE MODE"
    )
    owner = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity "
        "FROM pg_class WHERE oid='aep.native_profile_revisions'::regclass"
    ).fetchone()
    if owner != (True, True, True):
        raise ValueError("Native profile migration requires the checked forced-RLS table owner")
    # Exclusive locks and transactional DDL keep runtime readers fenced while
    # the checked owner validates every tenant; committed policy stays forced.
    connection.execute("ALTER TABLE aep.native_profile_revisions NO FORCE ROW LEVEL SECURITY")
    row_security = connection.execute("SHOW row_security").fetchone()[0]
    # Fail closed if the migration principal cannot see every predecessor.
    connection.execute("SET LOCAL row_security=off")
    if connection.execute(
        "SELECT 1 FROM aep.native_profile_revisions WHERE record->>'state' IS DISTINCT FROM 'draft' "
        "OR record->'qualification_evidence_ref' IS DISTINCT FROM 'null'::jsonb "
        "OR record->'configuration_review_evidence_ref' IS DISTINCT FROM 'null'::jsonb LIMIT 1"
    ).fetchone():
        raise ValueError("Native profile predecessor is not a proven inert draft")
    connection.execute("SELECT set_config('row_security',%s,true)", (row_security,))
    connection.execute("ALTER TABLE aep.native_profile_revisions FORCE ROW LEVEL SECURITY")
    connection.execute("""
        CREATE TABLE aep.native_profile_disablements (
          tenant_id text NOT NULL, application_project_id text NOT NULL,
          profile_id text NOT NULL, environment_id text NOT NULL,
          revision bigint NOT NULL CHECK(revision BETWEEN 1 AND 9007199254740991),
          operation_id text NOT NULL, principal_id text NOT NULL, record jsonb NOT NULL,
          PRIMARY KEY(tenant_id,application_project_id,profile_id),
          UNIQUE(tenant_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,profile_id)
            REFERENCES aep.native_profile_heads(tenant_id,application_project_id,profile_id),
          FOREIGN KEY(tenant_id,application_project_id,profile_id,environment_id,revision)
            REFERENCES aep.native_profile_revisions(tenant_id,application_project_id,profile_id,environment_id,revision),
          FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
          FOREIGN KEY(tenant_id,application_project_id,operation_id)
            REFERENCES aep.access_audit(tenant_id,application_project_id,event_id),
          FOREIGN KEY(tenant_id,application_project_id,operation_id)
            REFERENCES aep.access_outbox(tenant_id,application_project_id,event_id),
          CHECK((jsonb_typeof(record->'created_at')='string' AND record=jsonb_build_object(
            'operation_id',operation_id,'tenant_id',tenant_id,'application_project_id',application_project_id,
            'environment_id',environment_id,'resource_id',profile_id,'kind','disable_native_resource',
            'state','succeeded','blocking_codes','[]'::jsonb,'created_at',record->>'created_at',
            'native_resource_kind','native_integration_profile','expected_revision',revision)) IS TRUE)
        )
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_native_profile_disablement() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE head aep.native_profile_heads%ROWTYPE; original jsonb; audit jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native profile disablement is immutable';
          END IF;
          SELECT * INTO head FROM aep.native_profile_heads WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND profile_id=NEW.profile_id FOR UPDATE;
          IF NOT FOUND OR head.revision<>NEW.revision OR head.environment_id<>NEW.environment_id THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native profile disablement head differs';
          END IF;
          SELECT record INTO original FROM aep.native_profile_revisions WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND profile_id=NEW.profile_id AND revision=NEW.revision;
          IF NOT FOUND OR original->>'state' IS DISTINCT FROM 'draft'
            OR original->'qualification_evidence_ref' IS DISTINCT FROM 'null'::jsonb
            OR original->'configuration_review_evidence_ref' IS DISTINCT FROM 'null'::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native profile disablement is not an inert draft';
          END IF;
          PERFORM (NEW.record->>'created_at')::timestamptz;
          expected:=jsonb_build_object('event_id',NEW.operation_id,'tenant_id',NEW.tenant_id,
            'actor_id',NEW.principal_id,'operation','disable_nativeintegrationprofile','outcome','succeeded',
            'resource_id',NEW.profile_id,'revision',NEW.revision,'occurred_at',NEW.record->>'created_at','changed_permissions','[]'::jsonb);
          SELECT a.record,a.metadata INTO audit,metadata FROM aep.access_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id AND a.event_id=NEW.operation_id;
          SELECT record INTO outbox FROM aep.access_outbox WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND event_id=NEW.operation_id;
          IF audit IS DISTINCT FROM expected OR metadata IS DISTINCT FROM jsonb_build_object('application_project_id',NEW.application_project_id)
             OR outbox IS DISTINCT FROM expected||metadata THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native profile disablement journals differ';
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_disabled_native_profile() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE t text; p text; identity text;
        BEGIN
          IF TG_OP='DELETE' THEN t:=OLD.tenant_id;p:=OLD.application_project_id;identity:=OLD.profile_id;
          ELSE t:=NEW.tenant_id;p:=NEW.application_project_id;identity:=NEW.profile_id;END IF;
          PERFORM 1 FROM aep.native_profile_heads WHERE tenant_id=t AND application_project_id=p AND profile_id=identity FOR UPDATE;
          IF EXISTS(SELECT 1 FROM aep.native_profile_disablements WHERE tenant_id=t AND application_project_id=p AND profile_id=identity) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disabled native profile cannot be changed';
          END IF;
          IF TG_OP='DELETE' THEN RETURN OLD;END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_native_profile_disablement() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.native_profile_disablements WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND operation_id=NEW.event_id
            AND principal_id=NEW.record->>'actor_id' AND profile_id=NEW.record->>'resource_id'
            AND revision=(NEW.record->>'revision')::bigint) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native disablement journal lacks its committed fence';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_native_disablement_journal() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF OLD.record->>'operation'='disable_nativeintegrationprofile' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native disablement journal is immutable';
          END IF;
          IF TG_OP='UPDATE' THEN
            IF NEW.record->>'operation'='disable_nativeintegrationprofile' THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native disablement journal requires insert admission';
            END IF;
            RETURN NEW;
          END IF;
          RETURN OLD;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_native_disablement_outbox() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE event jsonb; metadata jsonb;
        BEGIN
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id
            AND a.event_id=NEW.event_id;
          IF (NEW.record->>'operation'='disable_nativeintegrationprofile'
              OR event->>'operation'='disable_nativeintegrationprofile')
            AND NEW.record IS DISTINCT FROM (event || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Native disablement outbox differs from audit';
          END IF;
          RETURN NEW;
        END $$
    """)
    for function in (
        "check_native_profile_disablement",
        "guard_disabled_native_profile",
        "complete_native_profile_disablement",
        "guard_native_disablement_journal",
        "check_native_disablement_outbox",
    ):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(function))
        )
    connection.execute(
        "CREATE TRIGGER native_profile_disablement_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.native_profile_disablements FOR EACH ROW EXECUTE FUNCTION aep.check_native_profile_disablement()"
    )
    connection.execute(
        "CREATE TRIGGER native_profile_disabled_head_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.native_profile_heads FOR EACH ROW EXECUTE FUNCTION aep.guard_disabled_native_profile()"
    )
    connection.execute(
        "CREATE TRIGGER native_profile_disabled_revision_guard BEFORE INSERT ON aep.native_profile_revisions FOR EACH ROW EXECUTE FUNCTION aep.guard_disabled_native_profile()"
    )
    connection.execute(
        "CREATE CONSTRAINT TRIGGER native_profile_disablement_complete AFTER INSERT ON aep.access_audit DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.record->>'operation'='disable_nativeintegrationprofile') EXECUTE FUNCTION aep.complete_native_profile_disablement()"
    )
    connection.execute(
        "CREATE TRIGGER native_disablement_outbox_insert BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.check_native_disablement_outbox()"
    )
    connection.execute(
        "CREATE CONSTRAINT TRIGGER native_profile_disablement_outbox_complete AFTER INSERT ON aep.access_outbox DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.record->>'operation'='disable_nativeintegrationprofile') EXECUTE FUNCTION aep.complete_native_profile_disablement()"
    )
    for table in ("access_audit", "access_outbox"):
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER native_disablement_journal_immutable BEFORE UPDATE OR DELETE ON aep.{} "
                "FOR EACH ROW EXECUTE FUNCTION aep.guard_native_disablement_journal()"
            ).format(sql.Identifier(table))
        )
    connection.execute("ALTER TABLE aep.native_profile_disablements ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.native_profile_disablements FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.native_profile_disablements USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')) WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'') AND principal_id=nullif(current_setting('aep.principal_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.native_profile_disablements TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(41)").format(ledger))
