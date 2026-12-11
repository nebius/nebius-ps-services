"""Migration 40: immutable local draft-disable fences and exact event delivery."""

from psycopg import sql


def migrate_model_disablement(db, ledger, runtime):
    if db.execute(sql.SQL("SELECT version FROM {} WHERE version=40").format(ledger)).fetchone():
        return
    if not db.execute(sql.SQL("SELECT version FROM {} WHERE version=35").format(ledger)).fetchone():
        raise ValueError("Model disablement prerequisite is absent")
    db.execute("""
        ALTER TABLE aep.project_model_operations DROP CONSTRAINT project_model_operations_kind_check;
        ALTER TABLE aep.project_model_operations ADD CONSTRAINT project_model_operations_kind_check
            CHECK(kind IN ('validate','probe','disable'));
        ALTER TABLE aep.project_model_operations ADD CONSTRAINT model_disable_terminal
            CHECK(kind<>'disable' OR (state='succeeded' AND send_claimed_at IS NULL
                AND record->'blocking_codes'='[]'::jsonb));
    """)
    for name in ("project_model_disablement_audit", "project_model_disablement_outbox"):
        db.execute(
            sql.SQL("""
            CREATE TABLE aep.{} (
                tenant_id text NOT NULL, application_project_id text NOT NULL,
                configuration_id text NOT NULL, revision bigint NOT NULL,
                operation_id text NOT NULL, record jsonb NOT NULL,
                PRIMARY KEY(tenant_id,application_project_id,operation_id),
                UNIQUE(tenant_id,application_project_id,configuration_id),
                UNIQUE(tenant_id,application_project_id,configuration_id,revision,operation_id),
                FOREIGN KEY(tenant_id,application_project_id,configuration_id,revision,operation_id)
                    REFERENCES aep.project_model_operations
                    (tenant_id,application_project_id,configuration_id,revision,operation_id),
                CHECK((record ?& ARRAY['event_id','tenant_id','actor_id','operation','outcome',
                    'resource_id','revision','occurred_at','changed_permissions']
                    AND record-ARRAY['event_id','tenant_id','actor_id','operation','outcome',
                        'resource_id','revision','occurred_at','changed_permissions']='{{}}'::jsonb
                    AND record->>'event_id'=operation_id AND record->>'tenant_id'=tenant_id
                    AND record->>'resource_id'=configuration_id AND record->'revision'=to_jsonb(revision)
                    AND record->>'operation'='disable_project_model_configuration'
                    AND record->>'outcome'='succeeded' AND record->'changed_permissions'='[]'::jsonb) IS TRUE)
            )
        """).format(sql.Identifier(name))
        )
        db.execute(
            sql.SQL("ALTER TABLE aep.{} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(name))
        )
        db.execute(
            sql.SQL("ALTER TABLE aep.{} FORCE ROW LEVEL SECURITY").format(sql.Identifier(name))
        )
        predicate = sql.SQL(
            "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
            "application_project_id=nullif(current_setting('aep.project_id',true),'')"
        )
        db.execute(
            sql.SQL("CREATE POLICY scoped ON aep.{} USING ({}) WITH CHECK ({})").format(
                sql.Identifier(name), predicate, predicate
            )
        )
        db.execute(sql.SQL("REVOKE ALL ON aep.{} FROM PUBLIC").format(sql.Identifier(name)))
        db.execute(
            sql.SQL("GRANT SELECT,INSERT ON aep.{} TO {}").format(
                sql.Identifier(name), sql.Identifier(runtime)
            )
        )
    db.execute("""
        ALTER TABLE aep.project_model_disablement_outbox ADD FOREIGN KEY
            (tenant_id,application_project_id,configuration_id,revision,operation_id)
            REFERENCES aep.project_model_disablement_audit
            (tenant_id,application_project_id,configuration_id,revision,operation_id);
        CREATE FUNCTION aep.guard_model_disablement_event() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog AS $fn$
        DECLARE op record; parent jsonb;
        BEGIN
            IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Immutable model disablement event'; END IF;
            SELECT * INTO op FROM aep.project_model_operations WHERE tenant_id=NEW.tenant_id
                AND application_project_id=NEW.application_project_id AND operation_id=NEW.operation_id;
            IF op.kind IS DISTINCT FROM 'disable' OR op.state IS DISTINCT FROM 'succeeded'
                OR NEW.record->>'actor_id' IS DISTINCT FROM op.principal_id
                OR NEW.record->>'occurred_at' IS DISTINCT FROM op.record->>'created_at' THEN
                RAISE EXCEPTION 'Invalid model disablement event';
            END IF;
            IF TG_TABLE_NAME='project_model_disablement_outbox' THEN
                SELECT record INTO parent FROM aep.project_model_disablement_audit
                    WHERE tenant_id=NEW.tenant_id AND application_project_id=NEW.application_project_id
                    AND operation_id=NEW.operation_id;
                IF parent IS DISTINCT FROM NEW.record THEN
                    RAISE EXCEPTION 'Model disablement delivery differs';
                END IF;
            END IF;
            RETURN NEW;
        END $fn$;
        CREATE TRIGGER model_disablement_event BEFORE INSERT OR UPDATE OR DELETE
            ON aep.project_model_disablement_audit FOR EACH ROW EXECUTE FUNCTION aep.guard_model_disablement_event();
        CREATE TRIGGER model_disablement_event BEFORE INSERT OR UPDATE OR DELETE
            ON aep.project_model_disablement_outbox FOR EACH ROW EXECUTE FUNCTION aep.guard_model_disablement_event();
        CREATE FUNCTION aep.guard_disabled_model_head() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog AS $fn$
        BEGIN
            IF TG_OP='INSERT' THEN
                IF NEW.state='disabled' THEN RAISE EXCEPTION 'Disable an existing model draft'; END IF;
                RETURN NEW;
            END IF;
            IF OLD.state='disabled' THEN
                IF TG_OP='DELETE' OR to_jsonb(NEW) IS DISTINCT FROM to_jsonb(OLD) THEN
                    RAISE EXCEPTION 'Disabled model configuration is fenced';
                END IF;
            END IF;
            IF TG_OP='DELETE' THEN RETURN OLD; END IF;
            IF NEW.state='disabled' AND OLD.state<>'disabled' THEN
                IF OLD.state='revoked' OR OLD.active_revision IS NOT NULL
                    OR (to_jsonb(NEW)-'state'-'blocking_codes') IS DISTINCT FROM
                        (to_jsonb(OLD)-'state'-'blocking_codes')
                    OR NEW.blocking_codes<>'["configuration_disabled"]'::jsonb
                    OR NOT EXISTS (
                        SELECT 1 FROM aep.project_model_disablement_audit a
                        JOIN aep.project_model_disablement_outbox o
                          USING(tenant_id,application_project_id,configuration_id,revision,operation_id)
                        JOIN aep.project_model_operations op USING(tenant_id,application_project_id,operation_id)
                        JOIN aep.project_model_revisions r ON r.tenant_id=a.tenant_id
                          AND r.application_project_id=a.application_project_id
                          AND r.configuration_id=a.configuration_id AND r.revision=a.revision
                        WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id
                          AND a.configuration_id=NEW.configuration_id AND a.revision=NEW.revision
                          AND a.record=o.record AND op.candidate_digest=r.candidate_digest) THEN
                    RAISE EXCEPTION 'Model disablement requires exact committed journal';
                END IF;
            END IF;
            RETURN NEW;
        END $fn$;
        CREATE TRIGGER disabled_model_head BEFORE INSERT OR UPDATE OR DELETE
            ON aep.project_model_configurations FOR EACH ROW EXECUTE FUNCTION aep.guard_disabled_model_head();
        CREATE FUNCTION aep.complete_model_disablement() RETURNS trigger LANGUAGE plpgsql
        SET search_path=pg_catalog AS $fn$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM aep.project_model_configurations h
                JOIN aep.project_model_revisions r
                  USING(tenant_id,application_project_id,configuration_id,revision)
                JOIN aep.project_model_disablement_audit a
                  USING(tenant_id,application_project_id,configuration_id,revision)
                JOIN aep.project_model_disablement_outbox o
                  USING(tenant_id,application_project_id,configuration_id,revision,operation_id)
                WHERE h.tenant_id=NEW.tenant_id AND h.application_project_id=NEW.application_project_id
                  AND h.configuration_id=NEW.configuration_id AND h.revision=NEW.revision
                  AND h.state='disabled' AND h.active_revision IS NULL
                  AND h.blocking_codes='["configuration_disabled"]'::jsonb
                  AND r.candidate_digest=NEW.candidate_digest AND a.operation_id=NEW.operation_id
                  AND a.record=o.record AND a.record->>'actor_id'=NEW.principal_id) THEN
                RAISE EXCEPTION 'Incomplete model disablement transaction';
            END IF;
            RETURN NULL;
        END $fn$;
        CREATE CONSTRAINT TRIGGER complete_model_disablement AFTER INSERT
            ON aep.project_model_operations DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW WHEN (NEW.kind='disable') EXECUTE FUNCTION aep.complete_model_disablement();
        REVOKE ALL ON FUNCTION aep.guard_model_disablement_event() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.guard_disabled_model_head() FROM PUBLIC;
        REVOKE ALL ON FUNCTION aep.complete_model_disablement() FROM PUBLIC;
    """)
    db.execute(sql.SQL("INSERT INTO {}(version) VALUES(40)").format(ledger))
