"""Application migration 8: candidate revisions beside the active identity head."""

from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.contracts import ContractRegistry


def migrate_federation(connection, ledger, runtime):
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=8").format(ledger)
    ).fetchone():
        return
    connection.execute("LOCK TABLE aep.identity_providers IN ACCESS EXCLUSIVE MODE")
    connection.execute("ALTER TABLE aep.identity_providers ADD COLUMN candidate_revision bigint")
    connection.execute(
        "CREATE TABLE aep.federation_revisions (tenant_id text NOT NULL, identity_provider_id text NOT NULL, "
        "revision bigint NOT NULL CHECK (revision>=0), record jsonb NOT NULL, profile jsonb NOT NULL, "
        "PRIMARY KEY (tenant_id,identity_provider_id,revision), "
        "FOREIGN KEY (tenant_id,identity_provider_id) REFERENCES aep.identity_providers(tenant_id,identity_provider_id) "
        "DEFERRABLE INITIALLY DEFERRED, "
        "CHECK (record->>'tenant_id' IS NOT NULL AND record->>'tenant_id'=tenant_id), "
        "CHECK (record->>'identity_provider_id' IS NOT NULL AND record->>'identity_provider_id'=identity_provider_id), "
        "CHECK (record->>'revision' IS NOT NULL AND (record->>'revision')::bigint=revision))"
    )
    registry = ContractRegistry()
    # The owner can inspect every historical tenant only inside this atomic migration.
    connection.execute("ALTER TABLE aep.identity_providers NO FORCE ROW LEVEL SECURITY")
    with connection.cursor(name="federation_migration") as rows:
        rows.itersize = 100
        rows.execute(
            "SELECT tenant_id,identity_provider_id,state,revision,connection,profile FROM aep.identity_providers"
        )
        for tenant, identity, state, revision, record, profile in rows:
            registry.validate("FederationConnection", record)
            registry.validate("OIDCProviderProfile", profile)
            if (
                record["tenant_id"] != tenant
                or record["identity_provider_id"] != identity
                or type(record["revision"]) is not int
                or record["revision"] != revision
                or record["state"] != state
                or (
                    record["active_revision"] is not None
                    and type(record["active_revision"]) is not int
                )
                or type(record["credential"]["credential_generation"]) is not int
                or record["active_revision"] not in (None, revision)
                or record["provider_profile_id"] != profile["profile_id"]
                or record["issuer"] != profile["issuer"]
            ):
                raise ValueError("Inconsistent federation revision history")
            connection.execute(
                "INSERT INTO aep.federation_revisions VALUES (%s,%s,%s,%s,%s)",
                (tenant, identity, revision, Jsonb(record), Jsonb(profile)),
            )
            connection.execute(
                "UPDATE aep.identity_providers SET candidate_revision=%s WHERE tenant_id=%s AND identity_provider_id=%s",
                (revision, tenant, identity),
            )
    # Resolve the copied rows' deferred ownership checks before further table DDL.
    connection.execute("SET CONSTRAINTS ALL IMMEDIATE")
    connection.execute("ALTER TABLE aep.identity_providers FORCE ROW LEVEL SECURITY")
    connection.execute(
        "ALTER TABLE aep.identity_providers ALTER COLUMN candidate_revision SET NOT NULL, "
        "ADD CONSTRAINT federation_candidate_owned FOREIGN KEY (tenant_id,identity_provider_id,candidate_revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision) DEFERRABLE INITIALLY DEFERRED, "
        "ADD CONSTRAINT federation_runtime_owned FOREIGN KEY (tenant_id,identity_provider_id,revision) "
        "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision) DEFERRABLE INITIALLY DEFERRED"
    )
    connection.execute(
        "CREATE FUNCTION aep.initialize_federation_revision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF NEW.candidate_revision IS NOT NULL AND NEW.candidate_revision<>NEW.revision THEN "
        "RAISE EXCEPTION 'Initial federation revision mismatch'; END IF; "
        "NEW.candidate_revision:=NEW.revision; "
        "INSERT INTO aep.federation_revisions VALUES "
        "(NEW.tenant_id,NEW.identity_provider_id,NEW.revision,NEW.connection,NEW.profile); "
        "RETURN NEW; END $$"
    )
    connection.execute("REVOKE ALL ON FUNCTION aep.initialize_federation_revision() FROM PUBLIC")
    connection.execute(
        sql.SQL("GRANT EXECUTE ON FUNCTION aep.initialize_federation_revision() TO {}").format(
            sql.Identifier(runtime)
        )
    )
    connection.execute(
        "CREATE TRIGGER initialize_federation_revision BEFORE INSERT ON aep.identity_providers "
        "FOR EACH ROW EXECUTE FUNCTION aep.initialize_federation_revision()"
    )
    for name in ("federation_audit", "federation_outbox"):
        connection.execute(
            sql.SQL(
                "CREATE TABLE aep.{} (tenant_id text NOT NULL REFERENCES aep.tenants(tenant_id), "
                "event_id text NOT NULL, identity_provider_id text NOT NULL, revision bigint NOT NULL, "
                "record jsonb NOT NULL, PRIMARY KEY (tenant_id,event_id), "
                "FOREIGN KEY (tenant_id,identity_provider_id,revision) "
                "REFERENCES aep.federation_revisions(tenant_id,identity_provider_id,revision), "
                "CHECK (record->>'tenant_id' IS NOT NULL AND record->>'tenant_id'=tenant_id), "
                "CHECK (record->>'event_id' IS NOT NULL AND record->>'event_id'=event_id))"
            ).format(sql.Identifier(name))
        )
    connection.execute(
        "ALTER TABLE aep.federation_outbox ADD FOREIGN KEY (tenant_id,event_id) "
        "REFERENCES aep.federation_audit(tenant_id,event_id)"
    )
    for name in ("federation_revisions", "federation_audit", "federation_outbox"):
        table = sql.Identifier("aep", name)
        connection.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(table))
        connection.execute(sql.SQL("ALTER TABLE {} FORCE ROW LEVEL SECURITY").format(table))
        predicate = sql.SQL("tenant_id=nullif(current_setting('aep.tenant_id',true),'')")
        connection.execute(
            sql.SQL("CREATE POLICY scoped ON {} USING ({}) WITH CHECK ({})").format(
                table, predicate, predicate
            )
        )
        connection.execute(
            sql.SQL("GRANT SELECT,INSERT ON {} TO {}").format(table, sql.Identifier(runtime))
        )
    connection.execute(sql.SQL("INSERT INTO {}(version) VALUES (8)").format(ledger))
