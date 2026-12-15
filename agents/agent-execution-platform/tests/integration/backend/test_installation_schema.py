"""Declared SQL-component setup and catalog drift; no signed-producer proof."""

import threading
from time import monotonic

import psycopg
import pytest
from psycopg import sql
from tests.fixtures.installation_database import TLSDatabaseFixture, synthetic_payload
from tests.fixtures.installation_schema import synthetic_application_context

from ai_support.db.installation_schema import create_schema, lock_schema
from ai_support.deployment_control.installation_database_io import DatabaseChildOwner

pytestmark = pytest.mark.local_network


@pytest.fixture
def schema(record_property):
    with TLSDatabaseFixture(migrate_schemas=False) as database:
        payload = synthetic_payload(database)
        with database.connect() as connection:
            lock_schema(connection)
            create_schema(connection, payload, synthetic_application_context(payload))
        rows = database.observe(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname='aep' AND c.relrowsecurity ORDER BY c.relname"
        )
        record_property("expected_rls_reference_observation", ",".join(row[0] for row in rows))
        yield database, payload


def observe_anchor(schema, tmp_path):
    database, payload = schema
    root = tmp_path / "child"
    root.mkdir(mode=0o700)
    child = DatabaseChildOwner(root)
    try:
        result = child.run(
            "preflight",
            payload,
            database.credential_files[
                database.bindings["application"]["migration_secret_ref"]
            ].read_bytes(),
            database.ca_file.read_bytes(),
            monotonic() + 20,
            threading.Event(),
        )
        assert result.local_quiescent and child.close() and not any(root.iterdir())
        return result.state
    finally:
        assert child.close()


def test_pristine_schema_allows_anchor_preflight(schema, tmp_path):
    assert observe_anchor(schema, tmp_path) == "absent"


@pytest.mark.parametrize(
    "fault",
    [
        "total",
        "bound",
        "hash",
        "project_fk",
        "disabled_fk_child",
        "replica_fk_child",
        "disabled_fk_parent",
        "replica_fk_parent",
        "operation_unique",
        "policy_extra",
        "policy_scope",
        "runtime_column",
        "public_column",
        "migration_grant",
        "function_body",
        "definer",
        "disabled_guard",
        "replica_guard",
        "conditional_guard",
        "truncate_missing",
        "unforced",
    ],
)
def test_project_evidence_schema_drift_blocks_anchor(schema, tmp_path, fault):
    database, payload = schema
    # Declared catalog fault injection is separate from product observation.
    table = "aep.project_configuration_evidence"
    with (
        psycopg.connect(database.admin_url, dbname=payload["binding"]["database_name"])
        if fault
        in {"disabled_fk_child", "replica_fk_child", "disabled_fk_parent", "replica_fk_parent"}
        else database.connect()
    ) as connection:
        if fault in {"total", "bound", "hash", "project_fk", "operation_unique"}:
            suffix = {
                "total": "total",
                "bound": "raw_payload_size",
                "hash": "metadata_digest",
                "project_fk": "project",
                "operation_unique": "operation",
            }[fault]
            connection.execute(
                sql.SQL("ALTER TABLE {} DROP CONSTRAINT {}").format(
                    sql.Identifier("aep", "project_configuration_evidence"),
                    sql.Identifier("project_evidence_" + suffix),
                )
            )
            if fault == "bound":
                connection.execute(
                    "ALTER TABLE aep.project_configuration_evidence ADD CONSTRAINT "
                    "project_evidence_raw_payload_size CHECK(octet_length(raw_payload) BETWEEN 1 AND 2097152)"
                )
            elif fault == "hash":
                connection.execute(
                    "ALTER TABLE aep.project_configuration_evidence ADD CONSTRAINT "
                    "project_evidence_metadata_digest CHECK(length(metadata_sha256)=64)"
                )
        elif fault in {
            "disabled_fk_child",
            "replica_fk_child",
            "disabled_fk_parent",
            "replica_fk_parent",
        }:
            relation = (
                "access_projects" if fault.endswith("parent") else "project_configuration_evidence"
            )
            trigger = connection.execute(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint "
                "WHERE c.conrelid='aep.project_configuration_evidence'::regclass "
                "AND c.conname='project_evidence_project' AND t.tgrelid=%s::regclass "
                "ORDER BY t.tgname LIMIT 1",
                ("aep." + relation,),
            ).fetchone()[0]
            mode = "DISABLE" if fault.startswith("disabled") else "ENABLE REPLICA"
            connection.execute(
                sql.SQL("ALTER TABLE {} {} TRIGGER {}").format(
                    sql.Identifier("aep", relation), sql.SQL(mode), sql.Identifier(trigger)
                )
            )
        elif fault == "policy_extra":
            connection.execute(
                "CREATE POLICY extra ON aep.project_configuration_evidence USING (true)"
            )
        elif fault == "policy_scope":
            connection.execute(
                "ALTER POLICY scoped ON aep.project_configuration_evidence USING (true)"
            )
        elif fault in {"runtime_column", "public_column", "migration_grant"}:
            role = (
                sql.SQL("PUBLIC")
                if fault == "public_column"
                else sql.Identifier(
                    payload["binding"][
                        "migration_role" if fault == "migration_grant" else "runtime_role"
                    ]
                )
            )
            privilege = sql.SQL("SELECT" if fault == "migration_grant" else "SELECT(metadata)")
            connection.execute(
                sql.SQL("GRANT {} ON aep.project_configuration_evidence TO {}").format(
                    privilege, role
                )
            )
        elif fault == "function_body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.guard_project_configuration_evidence() "
                "RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END'"
            )
        elif fault == "definer":
            connection.execute(
                "ALTER FUNCTION aep.guard_project_configuration_evidence() SECURITY DEFINER"
            )
        elif fault in {"disabled_guard", "replica_guard"}:
            mode = "DISABLE" if fault == "disabled_guard" else "ENABLE REPLICA"
            connection.execute(f"ALTER TABLE {table} {mode} TRIGGER immutable")
        elif fault == "conditional_guard":
            connection.execute("DROP TRIGGER immutable ON aep.project_configuration_evidence")
            connection.execute(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.project_configuration_evidence "
                "FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.guard_project_configuration_evidence()"
            )
        elif fault == "truncate_missing":
            connection.execute(
                "DROP TRIGGER immutable_truncate ON aep.project_configuration_evidence"
            )
        else:
            assert fault == "unforced"
            connection.execute(
                "ALTER TABLE aep.project_configuration_evidence NO FORCE ROW LEVEL SECURITY"
            )
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize(
    "table", ["extension_qualification_claims", "extension_qualification_observations"]
)
@pytest.mark.parametrize(
    "fault",
    ["predicates", "using", "check", "extra", "name", "command", "roles", "restrictive", "missing"],
)
def test_qualification_policy_drift_blocks_anchor(schema, tmp_path, table, fault):
    database, payload = schema
    relation = sql.Identifier("aep", table)
    # Declared privileged catalog fault after fresh product schema creation.
    with database.connect() as connection:
        if fault in {"predicates", "using", "check"}:
            clause = {
                "predicates": "USING (true) WITH CHECK (true)",
                "using": "USING (true)",
                "check": "WITH CHECK (true)",
            }[fault]
            connection.execute(
                sql.SQL("ALTER POLICY owned ON {} {}").format(relation, sql.SQL(clause))
            )
        elif fault == "extra":
            connection.execute(
                sql.SQL("CREATE POLICY extra_read ON {} FOR SELECT USING (true)").format(relation)
            )
        elif fault == "name":
            connection.execute(
                sql.SQL("ALTER POLICY owned ON {} RENAME TO renamed").format(relation)
            )
        elif fault == "roles":
            connection.execute(
                sql.SQL("ALTER POLICY owned ON {} TO {}").format(
                    relation, sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        else:
            assert fault in {"command", "restrictive", "missing"}
            connection.execute(sql.SQL("DROP POLICY owned ON {}").format(relation))
            if fault != "missing":
                predicate = sql.SQL(
                    "tenant_id=nullif(current_setting('aep.tenant_id',true),'') AND "
                    "application_project_id IS NOT DISTINCT FROM "
                    "nullif(current_setting('aep.project_id',true),'')"
                )
                attributes = "FOR UPDATE" if fault == "command" else "AS RESTRICTIVE"
                connection.execute(
                    sql.SQL("CREATE POLICY owned ON {} {} USING ({}) WITH CHECK ({})").format(
                        relation, sql.SQL(attributes), predicate, predicate
                    )
                )
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize(
    "fault",
    [
        "disabled_rls",
        "unforced_rls",
        "conditional_guard",
        "disabled_guard",
        "replica_guard",
        "foreign_guard",
        "extra_ledger",
        "missing_checksum",
        "checksum_mismatch",
        "wrong_provenance",
        "runtime_metadata_grant",
        "runtime_metadata_maintain",
        "public_schema_grant",
        "seal_default",
        "seal_disabled",
        "seal_body",
        "seal_definer",
        "seal_runtime_write",
        "seal_public_read",
        "seal_truncate_missing",
        "drain_guard_disabled",
        "drain_guard_body",
        "drain_version_body",
        "extension_consistency_disabled",
        "extension_reference_write",
        "extension_guard_body",
        "extension_consistency_body",
        "extension_public_function",
        "qualification_claim_rls",
        "qualification_observation_unforced",
        "qualification_claim_write",
        "qualification_observation_write",
        "qualification_select_grant_option",
        "qualification_worker_grant_option",
        "qualification_column_select_grant_option",
        "qualification_column_insert_grant_option",
        "qualification_column_references",
        "qualification_guard_body",
        "qualification_consistency_body",
        "qualification_guard_disabled",
        "qualification_consistency_disabled",
        "qualification_transfer_consistency_disabled",
        "qualification_public_function",
        "qualification_definer",
    ],
)
def test_schema_catalog_drift_blocks_anchor(schema, tmp_path, fault):
    database, payload = schema
    # Declared privileged out-of-band drift after setup, before product observation.
    with database.connect() as connection:
        if fault == "disabled_rls":
            connection.execute("ALTER TABLE aep.identity_providers DISABLE ROW LEVEL SECURITY")
        elif fault == "unforced_rls":
            connection.execute("ALTER TABLE aep.identity_providers NO FORCE ROW LEVEL SECURITY")
        elif fault in {"conditional_guard", "foreign_guard"}:
            connection.execute(
                "DROP TRIGGER immutable_schema_origin ON aep.application_schema_origin"
            )
            if fault == "conditional_guard":
                connection.execute("""CREATE TRIGGER immutable_schema_origin BEFORE INSERT OR UPDATE OR DELETE
                    OR TRUNCATE ON aep.application_schema_origin FOR EACH STATEMENT WHEN (false)
                    EXECUTE FUNCTION aep.immutable_schema_origin()""")
            else:
                connection.execute("""CREATE FUNCTION public.immutable_schema_origin() RETURNS trigger
                    LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$ BEGIN RETURN NULL; END $$""")
                connection.execute("""CREATE TRIGGER immutable_schema_origin BEFORE INSERT OR UPDATE OR DELETE
                    OR TRUNCATE ON aep.application_schema_origin FOR EACH STATEMENT
                    EXECUTE FUNCTION public.immutable_schema_origin()""")
        elif fault in {"disabled_guard", "replica_guard"}:
            command = "DISABLE" if fault == "disabled_guard" else "ENABLE REPLICA"
            connection.execute(
                "ALTER TABLE aep.application_schema_origin "
                + command
                + " TRIGGER immutable_schema_origin"
            )
        elif fault == "extra_ledger":
            ledger = sql.Identifier(*payload["binding"]["migration_ledger"].split("."))
            connection.execute(sql.SQL("INSERT INTO {} (version) VALUES (67)").format(ledger))
        elif fault in {"missing_checksum", "checksum_mismatch"}:
            connection.execute(
                "ALTER TABLE aep.application_migration_checksums DISABLE TRIGGER immutable_schema_origin"
            )
            if fault == "missing_checksum":
                connection.execute(
                    "DELETE FROM aep.application_migration_checksums WHERE version=1"
                )
            else:
                connection.execute(
                    "UPDATE aep.application_migration_checksums SET checksum=repeat('f',64) WHERE version=1"
                )
            connection.execute(
                "ALTER TABLE aep.application_migration_checksums ENABLE TRIGGER immutable_schema_origin"
            )
        elif fault == "wrong_provenance":
            connection.execute(
                "ALTER TABLE aep.application_schema_origin DISABLE TRIGGER immutable_schema_origin"
            )
            connection.execute("UPDATE aep.application_schema_origin SET origin='{}'::jsonb")
            connection.execute(
                "ALTER TABLE aep.application_schema_origin ENABLE TRIGGER immutable_schema_origin"
            )
        elif fault in {"runtime_metadata_grant", "runtime_metadata_maintain"}:
            privilege = sql.SQL("SELECT" if fault == "runtime_metadata_grant" else "MAINTAIN")
            connection.execute(
                sql.SQL("GRANT {} ON aep.application_schema_origin TO {}").format(
                    privilege, sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        elif fault == "seal_default":
            connection.execute(
                "ALTER TABLE aep.local_platforms ALTER COLUMN mutation_seal SET DEFAULT '{}'::jsonb"
            )
        elif fault == "seal_disabled":
            connection.execute("ALTER TABLE aep.local_sessions DISABLE TRIGGER mutation_seal")
        elif fault == "seal_body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.local_mutation_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END;'"
            )
        elif fault == "seal_definer":
            connection.execute("ALTER FUNCTION aep.local_mutation_guard() SECURITY DEFINER")
        elif fault == "seal_runtime_write":
            connection.execute(
                sql.SQL("GRANT UPDATE(mutation_seal) ON aep.local_platforms TO {}").format(
                    sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        elif fault == "seal_public_read":
            connection.execute("GRANT SELECT(mutation_seal) ON aep.local_platforms TO PUBLIC")
        elif fault == "seal_truncate_missing":
            connection.execute("DROP TRIGGER mutation_seal_truncate ON aep.local_audit")
        elif fault == "drain_guard_disabled":
            connection.execute(
                "ALTER TABLE aep.local_journal_operations DISABLE TRIGGER journal_publication"
            )
        elif fault == "drain_guard_body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.local_journal_guard() RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END;'"
            )
        elif fault == "drain_version_body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.local_journal_object_version(value jsonb, expected_key text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS 'SELECT true'"
            )
        elif fault == "extension_consistency_disabled":
            connection.execute(
                "ALTER TABLE aep.extension_installation_heads DISABLE TRIGGER installation_consistency"
            )
        elif fault == "extension_reference_write":
            connection.execute(
                sql.SQL("GRANT UPDATE(referenced) ON aep.extension_uploads TO {}").format(
                    sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        elif fault in {"extension_guard_body", "extension_consistency_body"}:
            name = (
                "extension_installation_guard"
                if fault == "extension_guard_body"
                else "extension_installation_consistency"
            )
            connection.execute(
                sql.SQL(
                    "CREATE OR REPLACE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END;'"
                ).format(sql.Identifier(name))
            )
        elif fault == "extension_public_function":
            connection.execute(
                "GRANT EXECUTE ON FUNCTION aep.extension_reference_derive() TO PUBLIC"
            )
        elif fault == "qualification_claim_rls":
            connection.execute(
                "ALTER TABLE aep.extension_qualification_claims DISABLE ROW LEVEL SECURITY"
            )
        elif fault == "qualification_observation_unforced":
            connection.execute(
                "ALTER TABLE aep.extension_qualification_observations NO FORCE ROW LEVEL SECURITY"
            )
        elif fault == "qualification_claim_write":
            connection.execute(
                sql.SQL(
                    "GRANT UPDATE(policy_revision) ON aep.extension_qualification_claims TO {}"
                ).format(sql.Identifier(payload["binding"]["runtime_role"]))
            )
        elif fault == "qualification_observation_write":
            connection.execute(
                sql.SQL("GRANT UPDATE ON aep.extension_qualification_observations TO {}").format(
                    sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        elif fault in {"qualification_select_grant_option", "qualification_worker_grant_option"}:
            grant = "SELECT" if fault == "qualification_select_grant_option" else "UPDATE(worker)"
            connection.execute(
                sql.SQL(
                    "GRANT {} ON aep.extension_qualification_claims TO {} WITH GRANT OPTION"
                ).format(sql.SQL(grant), sql.Identifier(payload["binding"]["runtime_role"]))
            )
        elif fault in {
            "qualification_column_select_grant_option",
            "qualification_column_insert_grant_option",
            "qualification_column_references",
        }:
            grant = {
                "qualification_column_select_grant_option": "SELECT(summary)",
                "qualification_column_insert_grant_option": "INSERT(summary)",
                "qualification_column_references": "REFERENCES(worker)",
            }[fault]
            option = "" if fault == "qualification_column_references" else " WITH GRANT OPTION"
            connection.execute(
                sql.SQL("GRANT {} ON aep.extension_qualification_observations TO {}{}").format(
                    sql.SQL(grant),
                    sql.Identifier(payload["binding"]["runtime_role"]),
                    sql.SQL(option),
                )
            )
        elif fault in {"qualification_guard_body", "qualification_consistency_body"}:
            function = (
                "extension_qualification_guard"
                if fault == "qualification_guard_body"
                else "extension_qualification_consistency"
            )
            connection.execute(
                sql.SQL(
                    "CREATE OR REPLACE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END;'"
                ).format(sql.Identifier(function))
            )
        elif fault == "qualification_guard_disabled":
            connection.execute(
                "ALTER TABLE aep.extension_qualification_observations DISABLE TRIGGER qualification_guard"
            )
        elif fault == "qualification_consistency_disabled":
            connection.execute(
                "ALTER TABLE aep.extension_qualification_claims DISABLE TRIGGER qualification_consistency"
            )
        elif fault == "qualification_transfer_consistency_disabled":
            connection.execute(
                "ALTER TABLE aep.extension_upload_attempts DISABLE TRIGGER qualification_consistency"
            )
        elif fault == "qualification_public_function":
            connection.execute(
                "GRANT EXECUTE ON FUNCTION aep.extension_qualification_guard() TO PUBLIC"
            )
        elif fault == "qualification_definer":
            connection.execute(
                "ALTER FUNCTION aep.extension_qualification_guard() SECURITY DEFINER"
            )
        else:
            assert fault == "public_schema_grant"
            connection.execute("GRANT USAGE ON SCHEMA aep TO PUBLIC")
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize("recipient", ["runtime", "public"])
@pytest.mark.parametrize("metadata", ["origin", "checksum", "ledger"])
def test_excess_column_privileges_on_metadata_block_anchor(schema, tmp_path, recipient, metadata):
    database, payload = schema
    table, column = {
        "origin": ("aep.application_schema_origin", "origin"),
        "checksum": ("aep.application_migration_checksums", "checksum"),
        "ledger": (payload["binding"]["migration_ledger"], "version"),
    }[metadata]
    grantee = (
        sql.Identifier(payload["binding"]["runtime_role"])
        if recipient == "runtime"
        else sql.SQL("PUBLIC")
    )
    # Runtime already has SELECT; only PUBLIC SELECT or runtime grant options drift.
    with database.connect() as connection:
        connection.execute(
            sql.SQL("GRANT SELECT ({}) ON {} TO {}{}").format(
                sql.Identifier(column),
                sql.Identifier(*table.split(".")),
                grantee,
                sql.SQL(" WITH GRANT OPTION" if recipient == "runtime" else ""),
            )
        )
        assert connection.execute(
            "SELECT has_column_privilege(%s,%s,%s,'SELECT'),has_table_privilege(%s,%s,'SELECT')",
            (
                payload["binding"]["runtime_role"],
                table,
                column,
                payload["binding"]["runtime_role"],
                table,
            ),
        ).fetchone() == (True, False)
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize(
    "fault",
    [
        "bound",
        "owner_unique",
        "parent_fk",
        "runtime_insert",
        "public_function",
        "function_body",
        "invoker",
        "search_path",
        "disabled_guard",
        "replica_guard",
        "conditional_guard",
        "truncate_missing",
        "policy_extra",
        "unforced",
        "counter_default",
    ],
)
def test_domain_budget_schema_drift_blocks_anchor(schema, tmp_path, fault):
    database, payload = schema
    # Fixture catalog changes are outside the subsequent product observation.
    with database.connect() as connection:
        if fault == "bound":
            connection.execute(
                "ALTER TABLE aep.budget_envelopes DROP CONSTRAINT budget_envelopes_tokens"
            )
            connection.execute(
                "ALTER TABLE aep.budget_envelopes ADD CONSTRAINT budget_envelopes_tokens CHECK (true)"
            )
        elif fault == "owner_unique":
            connection.execute(
                "ALTER TABLE aep.budget_envelopes DROP CONSTRAINT budget_envelope_owner"
            )
        elif fault == "parent_fk":
            connection.execute(
                "ALTER TABLE aep.budget_envelopes DROP CONSTRAINT budget_envelope_parent"
            )
        elif fault == "runtime_insert":
            connection.execute(
                sql.SQL("GRANT INSERT ON aep.budget_allocations TO {}").format(
                    sql.Identifier(payload["binding"]["runtime_role"])
                )
            )
        elif fault == "public_function":
            connection.execute("GRANT EXECUTE ON FUNCTION aep.budget_fence(text,bigint) TO PUBLIC")
        elif fault == "function_body":
            connection.execute(
                "CREATE OR REPLACE FUNCTION aep.budget_json_amount(value jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog,pg_temp AS 'SELECT true'"
            )
        elif fault == "invoker":
            connection.execute("ALTER FUNCTION aep.budget_reserve(jsonb) SECURITY INVOKER")
        elif fault == "search_path":
            connection.execute("ALTER FUNCTION aep.budget_reserve(jsonb) SET search_path=public")
        elif fault in {"disabled_guard", "replica_guard"}:
            mode = "DISABLE" if fault == "disabled_guard" else "ENABLE REPLICA"
            connection.execute(f"ALTER TABLE aep.budget_envelopes {mode} TRIGGER immutable")
        elif fault == "conditional_guard":
            connection.execute("DROP TRIGGER immutable ON aep.budget_envelopes")
            connection.execute(
                "CREATE TRIGGER immutable BEFORE UPDATE OR DELETE ON aep.budget_envelopes FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.budget_immutable()"
            )
        elif fault == "truncate_missing":
            connection.execute("DROP TRIGGER immutable_truncate ON aep.budget_requests")
        elif fault == "policy_extra":
            connection.execute("CREATE POLICY extra ON aep.budget_requests USING (true)")
        elif fault == "unforced":
            connection.execute("ALTER TABLE aep.budget_allocations NO FORCE ROW LEVEL SECURITY")
        else:
            assert fault == "counter_default"
            connection.execute(
                "ALTER TABLE aep.budget_envelopes ALTER COLUMN tokens_held SET DEFAULT 1"
            )
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize("bound", (70, 72))
def test_current_checksum_range_must_be_exactly_one_through_71(schema, tmp_path, bound):
    database, _payload = schema
    with database.connect() as connection:
        connection.execute(
            "ALTER TABLE aep.application_migration_checksums DROP CONSTRAINT application_migration_checksums_version_check"
        )
        # NOT VALID permits the deliberately incompatible bound70 fixture; both
        # the exact bound and its validated/enforced state remain required.
        connection.execute(
            sql.SQL(
                "ALTER TABLE aep.application_migration_checksums ADD CONSTRAINT application_migration_checksums_version_check CHECK(version BETWEEN 1 AND {}) NOT VALID"
            ).format(sql.Literal(bound))
        )
    assert observe_anchor(schema, tmp_path) == "unresolved"


@pytest.mark.parametrize(
    "fault",
    [
        "check_weakened",
        "check_unvalidated",
        "fk_target",
        "fk_disabled_child",
        "fk_replica_parent",
        "source_unique",
        "column_default",
        "column_grant",
        "floor_update_grant",
        "function_parallel",
        "function_public",
        "foreign_trigger",
        "conditional_trigger",
        "index_direction",
        "index_predicate",
        "index_missing",
        "extra_index",
        "policy_extra",
        "unforced",
    ],
)
def test_human_m62_catalog_drift_blocks_current_installation(schema, tmp_path, fault):
    database, payload = schema
    admin = fault in {"fk_disabled_child", "fk_replica_parent"}
    with (
        psycopg.connect(database.admin_url, dbname=payload["binding"]["database_name"])
        if admin
        else database.connect()
    ) as connection:
        if fault in {"check_weakened", "check_unvalidated"}:
            connection.execute(
                "ALTER TABLE aep.human_identity_leases DROP CONSTRAINT human_lease_wire_bytes_check"
            )
            clause = (
                "CHECK (octet_length(wire_bytes)>0)"
                if fault == "check_weakened"
                else "CHECK ((octet_length(wire_bytes) BETWEEN 1 AND 32768) IS TRUE) NOT VALID"
            )
            connection.execute(
                "ALTER TABLE aep.human_identity_leases ADD CONSTRAINT human_lease_wire_bytes_check "
                + clause
            )
        elif fault == "fk_target":
            connection.execute(
                "ALTER TABLE aep.human_lease_revocation_floors DROP CONSTRAINT human_lease_floor_person"
            )
            connection.execute(
                "ALTER TABLE aep.human_lease_revocation_floors ADD CONSTRAINT human_lease_floor_person FOREIGN KEY (tenant_id,user_id) REFERENCES aep.groups(tenant_id,group_id)"
            )
        elif fault in {"fk_disabled_child", "fk_replica_parent"}:
            table = "human_identity_leases" if fault.endswith("child") else "principals"
            trigger = connection.execute(
                "SELECT t.tgname FROM pg_trigger t JOIN pg_constraint c ON c.oid=t.tgconstraint "
                "WHERE c.conrelid='aep.human_identity_leases'::regclass AND c.conname='human_lease_person_parent' "
                "AND t.tgrelid=to_regclass(%s) ORDER BY t.tgname LIMIT 1",
                ("aep." + table,),
            ).fetchone()[0]
            connection.execute(
                sql.SQL("ALTER TABLE {} {} TRIGGER {}").format(
                    sql.Identifier("aep", table),
                    sql.SQL("DISABLE" if fault.endswith("child") else "ENABLE REPLICA"),
                    sql.Identifier(trigger),
                )
            )
        elif fault == "source_unique":
            connection.execute(
                "ALTER TABLE aep.human_identity_leases DROP CONSTRAINT human_lease_source_transaction_key"
            )
        elif fault == "column_default":
            connection.execute(
                "ALTER TABLE aep.human_lease_budgets ALTER COLUMN original_count SET DEFAULT 0"
            )
        elif fault in {"column_grant", "floor_update_grant"}:
            privilege = sql.SQL("SELECT(user_id)" if fault == "column_grant" else "UPDATE")
            role = (
                sql.SQL("PUBLIC")
                if fault == "column_grant"
                else sql.Identifier(payload["binding"]["runtime_role"])
            )
            connection.execute(
                sql.SQL("GRANT {} ON aep.human_lease_revocation_floors TO {}").format(
                    privilege, role
                )
            )
        elif fault == "function_parallel":
            connection.execute("ALTER FUNCTION aep.human_lease_floor_guard() PARALLEL SAFE")
        elif fault == "function_public":
            connection.execute("GRANT EXECUTE ON FUNCTION aep.human_lease_insert_guard() TO PUBLIC")
        elif fault in {"foreign_trigger", "conditional_trigger"}:
            connection.execute(
                "DROP TRIGGER human_lease_floor_guard ON aep.human_lease_revocation_floors"
            )
            if fault == "foreign_trigger":
                connection.execute(
                    "CREATE FUNCTION public.human_lease_floor_guard() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS 'BEGIN RETURN NEW; END'"
                )
                connection.execute(
                    "CREATE TRIGGER human_lease_floor_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.human_lease_revocation_floors FOR EACH ROW EXECUTE FUNCTION public.human_lease_floor_guard()"
                )
            else:
                connection.execute(
                    "CREATE TRIGGER human_lease_floor_guard BEFORE INSERT OR UPDATE OR DELETE ON aep.human_lease_revocation_floors FOR EACH ROW WHEN (false) EXECUTE FUNCTION aep.human_lease_floor_guard()"
                )
        elif fault in {"index_direction", "index_predicate", "index_missing"}:
            from ai_support.db.human_leases_migration import INDEX_DEFINITIONS

            connection.execute("DROP INDEX aep.human_lease_revoke_source")
            if fault != "index_missing":
                statement = INDEX_DEFINITIONS["human_lease_revoke_source"]
                connection.execute(
                    statement.replace(" DESC", " ASC")
                    if fault == "index_direction"
                    else statement.replace("revoke_access_user_sessions", "other_operation")
                )
        elif fault == "extra_index":
            connection.execute(
                "CREATE INDEX extra_human_floor ON aep.human_lease_revocation_floors(user_id)"
            )
        elif fault == "policy_extra":
            connection.execute("CREATE POLICY extra ON aep.human_lease_audit USING (true)")
        else:
            assert fault == "unforced"
            connection.execute("ALTER TABLE aep.human_lease_outbox NO FORCE ROW LEVEL SECURITY")
    assert observe_anchor(schema, tmp_path) == "unresolved"
