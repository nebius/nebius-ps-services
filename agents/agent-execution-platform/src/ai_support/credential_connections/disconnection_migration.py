"""Migration 42: immutable authorization fence for never-enrolled reservations."""

from psycopg import sql

INERT = """
    r.record IS NOT DISTINCT FROM (convert_from(r.request_bytes,'UTF8')::jsonb || jsonb_build_object(
      'connection_id',r.connection_id,'tenant_id',r.tenant_id,'owner_scope','project',
      'approved_configuration_digest',NULL,'generation',1,'authorization_generation',1,
      'credential_generation',NULL,'credential_ref',NULL,'state','reserved',
      'granted_scopes','[]'::jsonb,'verified_subject',NULL,'verified_provider_tenant',NULL,
      'expires_at',NULL,'last_verified_at',NULL,'refresh_supported',false,
      'upstream_revocation','not_requested','blocking_codes','["configuration_review_required"]'::jsonb,
      'workload_identity_binding_id',NULL))
"""


def migrate_connection_disconnection(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=42").format(ledger)
    ).fetchone():
        return
    if not connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=41").format(ledger)
    ).fetchone():
        raise ValueError("Connection disconnection requires migration 41")
    connection.execute(
        "LOCK TABLE aep.credential_connections, aep.native_profile_revisions IN ACCESS EXCLUSIVE MODE"
    )
    owner = connection.execute(
        "SELECT pg_get_userbyid(relowner)=current_user,relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.credential_connections'::regclass"
    ).fetchone()
    if owner != (True, True, True):
        raise ValueError("Connection migration requires the checked forced-RLS table owner")
    connection.execute("ALTER TABLE aep.credential_connections NO FORCE ROW LEVEL SECURITY")
    row_security = connection.execute("SHOW row_security").fetchone()[0]
    connection.execute("SET LOCAL row_security=off")
    if connection.execute(
        "SELECT 1 FROM aep.credential_connections r WHERE NOT (" + INERT + ") LIMIT 1"
    ).fetchone():
        raise ValueError("Connection predecessor is not a proven never-enrolled reservation")
    connection.execute("SELECT set_config('row_security',%s,true)", (row_security,))
    connection.execute("ALTER TABLE aep.credential_connections FORCE ROW LEVEL SECURITY")
    connection.execute("""
        CREATE TABLE aep.connection_disconnections (
          tenant_id text NOT NULL, application_project_id text NOT NULL,
          connection_id text NOT NULL, environment_id text NOT NULL,
          generation bigint NOT NULL CHECK(generation=1),
          previous_authorization_generation bigint NOT NULL CHECK(previous_authorization_generation=1),
          authorization_generation bigint NOT NULL CHECK(authorization_generation=2),
          operation_id text NOT NULL, principal_id text NOT NULL, record jsonb NOT NULL,
          PRIMARY KEY(tenant_id,application_project_id,connection_id), UNIQUE(tenant_id,operation_id),
          FOREIGN KEY(tenant_id,application_project_id,connection_id)
            REFERENCES aep.credential_connections(tenant_id,application_project_id,connection_id),
          FOREIGN KEY(tenant_id,principal_id) REFERENCES aep.principals(tenant_id,principal_id),
          FOREIGN KEY(tenant_id,application_project_id,operation_id) REFERENCES aep.access_audit(tenant_id,application_project_id,event_id),
          FOREIGN KEY(tenant_id,application_project_id,operation_id) REFERENCES aep.access_outbox(tenant_id,application_project_id,event_id),
          CHECK((jsonb_typeof(record->'created_at')='string' AND record=jsonb_build_object(
            'operation_id',operation_id,'tenant_id',tenant_id,'application_project_id',application_project_id,
            'environment_id',environment_id,'resource_id',connection_id,'kind','disconnect',
            'state','succeeded','blocking_codes','[]'::jsonb,'created_at',record->>'created_at')) IS TRUE)
        )
    """)
    connection.execute(
        """
        CREATE FUNCTION aep.check_connection_disconnection() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE r aep.credential_connections%ROWTYPE; event jsonb; metadata jsonb; outbox jsonb; expected jsonb;
        BEGIN
          IF TG_OP<>'INSERT' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect is immutable';
          END IF;
          SELECT * INTO r FROM aep.credential_connections WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id FOR UPDATE;
          IF NOT FOUND OR r.environment_id<>NEW.environment_id OR NOT ("""
        + INERT
        + """) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection is not a never-enrolled reservation';
          END IF;
          PERFORM (NEW.record->>'created_at')::timestamptz;
          expected:=jsonb_build_object('event_id',NEW.operation_id,'tenant_id',NEW.tenant_id,
            'actor_id',NEW.principal_id,'operation','tenant_disconnect_connection','outcome','succeeded',
            'resource_id',NEW.connection_id,'revision',NEW.authorization_generation,
            'occurred_at',NEW.record->>'created_at','changed_permissions','[]'::jsonb);
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id AND a.event_id=NEW.operation_id;
          SELECT record INTO outbox FROM aep.access_outbox WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND event_id=NEW.operation_id;
          IF event IS DISTINCT FROM expected OR metadata IS DISTINCT FROM jsonb_build_object('application_project_id',NEW.application_project_id)
            OR outbox IS DISTINCT FROM (expected || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect journals differ';
          END IF;
          RETURN NEW;
        END $$
    """
    )
    connection.execute("""
        CREATE FUNCTION aep.guard_immutable_reservation() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Reservation metadata is immutable';
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_disconnected_profile_attachment() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NEW.connection_id IS NOT NULL THEN
            -- Preserve service and existing trigger order: profile head, then connection.
            PERFORM 1 FROM aep.native_profile_heads WHERE tenant_id=NEW.tenant_id
              AND application_project_id=NEW.application_project_id AND profile_id=NEW.profile_id FOR UPDATE;
            PERFORM 1 FROM aep.credential_connections WHERE tenant_id=NEW.tenant_id
              AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id FOR UPDATE;
            -- A separate statement sees a fence committed while the immutable row lock waited.
            IF EXISTS(SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=NEW.tenant_id
              AND application_project_id=NEW.application_project_id AND connection_id=NEW.connection_id) THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Disconnected reservation cannot be attached';
            END IF;
          END IF;
          RETURN NEW;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.complete_connection_disconnection() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF NOT EXISTS(SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=NEW.tenant_id
            AND application_project_id=NEW.application_project_id AND operation_id=NEW.event_id
            AND principal_id=NEW.record->>'actor_id' AND connection_id=NEW.record->>'resource_id'
            AND authorization_generation=(NEW.record->>'revision')::bigint) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect journal lacks its fence';
          END IF;
          RETURN NULL;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.guard_connection_disconnection_journal() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        BEGIN
          IF OLD.record->>'operation'='tenant_disconnect_connection' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect journal is immutable';
          END IF;
          IF TG_OP='UPDATE' THEN
            IF NEW.record->>'operation'='tenant_disconnect_connection' THEN
              RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect journal requires insert admission';
            END IF;
            RETURN NEW;
          END IF;
          RETURN OLD;
        END $$
    """)
    connection.execute("""
        CREATE FUNCTION aep.check_connection_disconnection_outbox() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog,aep AS $$
        DECLARE event jsonb; metadata jsonb;
        BEGIN
          SELECT a.record,a.metadata INTO event,metadata FROM aep.access_audit a
            WHERE a.tenant_id=NEW.tenant_id AND a.application_project_id=NEW.application_project_id
            AND a.event_id=NEW.event_id;
          IF (NEW.record->>'operation'='tenant_disconnect_connection'
              OR event->>'operation'='tenant_disconnect_connection')
            AND NEW.record IS DISTINCT FROM (event || metadata) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Connection disconnect outbox differs from audit';
          END IF;
          RETURN NEW;
        END $$
    """)
    for function in (
        "check_connection_disconnection",
        "guard_immutable_reservation",
        "guard_disconnected_profile_attachment",
        "complete_connection_disconnection",
        "guard_connection_disconnection_journal",
        "check_connection_disconnection_outbox",
    ):
        connection.execute(
            sql.SQL("REVOKE ALL ON FUNCTION aep.{}() FROM PUBLIC").format(sql.Identifier(function))
        )
    connection.execute(
        "CREATE TRIGGER connection_disconnection_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.connection_disconnections FOR EACH ROW EXECUTE FUNCTION aep.check_connection_disconnection()"
    )
    connection.execute(
        "CREATE TRIGGER connection_disconnected_reservation_guard BEFORE UPDATE OR DELETE ON aep.credential_connections FOR EACH ROW EXECUTE FUNCTION aep.guard_immutable_reservation()"
    )
    connection.execute(
        "CREATE TRIGGER native_profile_reservation_disconnect_guard BEFORE INSERT ON aep.native_profile_revisions FOR EACH ROW EXECUTE FUNCTION aep.guard_disconnected_profile_attachment()"
    )
    connection.execute(
        "CREATE TRIGGER connection_disconnection_outbox_insert BEFORE INSERT ON aep.access_outbox FOR EACH ROW EXECUTE FUNCTION aep.check_connection_disconnection_outbox()"
    )
    for table in ("access_audit", "access_outbox"):
        connection.execute(
            sql.SQL(
                "CREATE CONSTRAINT TRIGGER connection_disconnection_complete AFTER INSERT ON aep.{} DEFERRABLE INITIALLY DEFERRED FOR EACH ROW WHEN (NEW.record->>'operation'='tenant_disconnect_connection') EXECUTE FUNCTION aep.complete_connection_disconnection()"
            ).format(sql.Identifier(table))
        )
        connection.execute(
            sql.SQL(
                "CREATE TRIGGER connection_disconnection_journal_immutable BEFORE UPDATE OR DELETE ON aep.{} FOR EACH ROW EXECUTE FUNCTION aep.guard_connection_disconnection_journal()"
            ).format(sql.Identifier(table))
        )
    connection.execute("ALTER TABLE aep.connection_disconnections ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.connection_disconnections FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.connection_disconnections USING (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'')) WITH CHECK (tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND application_project_id=nullif(current_setting('aep.project_id',true),'') AND principal_id=nullif(current_setting('aep.principal_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.connection_disconnections TO {}").format(
            sql.Identifier(runtime)
        )
    )
    # PostgreSQL row locks require UPDATE on at least one column. The unconditional
    # trigger above forbids actual mutations for runtime and privileged writers.
    connection.execute(
        sql.SQL("GRANT UPDATE(connection_id) ON aep.credential_connections TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(42)").format(ledger))
