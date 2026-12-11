"""Application migration 38: immutable scoped federation disablement denials."""

from psycopg import sql


def migrate_federation_disablement(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=38").format(ledger)
    ).fetchone():
        return
    connection.execute(
        "CREATE TABLE aep.federation_disablements ("
        "tenant_id text NOT NULL,identity_provider_id text NOT NULL,revision bigint NOT NULL,"
        "previous_candidate_revision bigint NOT NULL,previous_runtime jsonb NOT NULL,"
        "previous_digest text NOT NULL,disabled_digest text NOT NULL,"
        "principal_id text NOT NULL,session_hash text NOT NULL,alternative_provider_id text NOT NULL,"
        "alternative_provider_revision bigint NOT NULL,alternative_expires_at timestamptz NOT NULL,"
        "authorization_before bigint NOT NULL,authorization_after bigint NOT NULL,event_id text NOT NULL,"
        "PRIMARY KEY(tenant_id,identity_provider_id,revision),"
        "UNIQUE(tenant_id,identity_provider_id,disabled_digest),UNIQUE(tenant_id,event_id),"
        "FOREIGN KEY(tenant_id,identity_provider_id,revision) REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision),"
        "FOREIGN KEY(tenant_id,identity_provider_id,previous_candidate_revision) REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision),"
        "FOREIGN KEY(tenant_id,alternative_provider_id) REFERENCES aep.identity_providers(tenant_id,identity_provider_id),"
        "FOREIGN KEY(tenant_id,session_hash,principal_id) REFERENCES aep.sessions(tenant_id,session_hash,principal_id),"
        "FOREIGN KEY(tenant_id,event_id) REFERENCES aep.federation_audit(tenant_id,event_id),"
        "FOREIGN KEY(tenant_id,event_id) REFERENCES aep.federation_outbox(tenant_id,event_id),"
        "CHECK(previous_candidate_revision>=0 AND revision=previous_candidate_revision+1 AND revision<=9007199254740991),"
        "CHECK(authorization_before>=0 AND authorization_after=authorization_before+1 AND authorization_after<=9007199254740991),"
        "CHECK(alternative_provider_id<>identity_provider_id AND alternative_provider_revision>=0),"
        "CHECK(previous_digest ~ '^[a-f0-9]{64}$' AND disabled_digest ~ '^[a-f0-9]{64}$'),"
        "CHECK((jsonb_typeof(previous_runtime)='array' AND jsonb_array_length(previous_runtime)=5 "
        "AND previous_runtime->>0 IN ('active','draft') "
        "AND previous_runtime->2->>'tenant_id'=tenant_id "
        "AND previous_runtime->2->>'identity_provider_id'=identity_provider_id) IS TRUE))"
    )
    connection.execute(
        "CREATE FUNCTION aep.check_federation_disablement() RETURNS trigger LANGUAGE plpgsql AS $$ "
        "DECLARE a record; o record; s record; BEGIN "
        "SELECT * INTO a FROM aep.federation_audit WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id; "
        "SELECT * INTO o FROM aep.federation_outbox WHERE tenant_id=NEW.tenant_id AND event_id=NEW.event_id; "
        "SELECT * INTO s FROM aep.sessions WHERE tenant_id=NEW.tenant_id AND session_hash=NEW.session_hash; "
        "IF a.identity_provider_id IS DISTINCT FROM NEW.identity_provider_id "
        "OR o.identity_provider_id IS DISTINCT FROM NEW.identity_provider_id "
        "OR a.revision IS DISTINCT FROM NEW.revision OR o.revision IS DISTINCT FROM NEW.revision "
        "OR a.record IS DISTINCT FROM o.record "
        "OR a.record->>'operation' IS DISTINCT FROM 'disable_federation' "
        "OR a.record->>'outcome' IS DISTINCT FROM 'succeeded' "
        "OR a.record->>'resource_id' IS DISTINCT FROM NEW.identity_provider_id "
        "OR a.record->>'actor_id' IS DISTINCT FROM NEW.principal_id "
        "OR s.principal_id IS DISTINCT FROM NEW.principal_id "
        "OR s.identity_provider_id IS DISTINCT FROM NEW.alternative_provider_id "
        "OR s.provider_revision IS DISTINCT FROM NEW.alternative_provider_revision "
        "OR s.expires_at IS DISTINCT FROM NEW.alternative_expires_at THEN "
        "RAISE EXCEPTION 'Invalid federation disablement binding'; END IF; RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.check_federation_disablement() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.check_federation_disablement() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE TRIGGER check_federation_disablement BEFORE INSERT ON aep.federation_disablements FOR EACH ROW EXECUTE FUNCTION aep.check_federation_disablement()"
    )
    connection.execute("ALTER TABLE aep.federation_disablements ENABLE ROW LEVEL SECURITY")
    connection.execute("ALTER TABLE aep.federation_disablements FORCE ROW LEVEL SECURITY")
    connection.execute(
        "CREATE POLICY scoped ON aep.federation_disablements USING(tenant_id=nullif(current_setting('aep.tenant_id',true),'')) WITH CHECK(tenant_id=nullif(current_setting('aep.tenant_id',true),''))"
    )
    connection.execute(
        sql.SQL("GRANT SELECT,INSERT ON aep.federation_disablements TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES(38)").format(ledger))
