"""Actual PostgreSQL invariants; synthetic SQL fixtures are not publication proof.

These controls require the centrally migrated M34/M35/M36 source. They never
claim a genuine pending publication, qualification, load, acknowledgement or
executing gateway. All setup uses the explicitly owned non-production fixture.
"""

import uuid

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from tests.integration.backend.test_project_model_configurations import create, scoped
from tests.integration.backend.test_project_model_configurations import database as database
from tests.integration.backend.test_project_model_configurations import protocol as protocol

from ai_support.model_gateway.migration import migrate_model_gateway

pytestmark = pytest.mark.local_network


def model(protocol):
    response = create(protocol)
    assert response.status_code == 200
    return response.json()["configuration_id"]


def update_model(db, configuration, *, active):
    db.execute(
        "UPDATE aep.project_model_configurations SET active_revision=%s,state=%s "
        "WHERE configuration_id=%s",
        (1 if active else None, "active" if active else "draft", configuration),
    )


def seed_load(db, protocol, configuration):
    """Fixture-only retained rows for constraints, never producer qualification."""
    identity = uuid.uuid4().hex
    db.execute(
        "INSERT INTO aep.lifecycle_registrations VALUES "
        "(%s,%s,%s,'environment','model-gateway',%s,1,clock_timestamp()-interval '1 minute',"
        "clock_timestamp()+interval '1 hour',clock_timestamp(),"
        "clock_timestamp()+interval '30 minutes',NULL)",
        (identity, identity * 2, identity, identity),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_boot_history VALUES(%s,'environment',1,%s,%s,1)",
        (identity, identity, identity),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_loads "
        "(deployment_id,environment_id,load_id,pending_publication_id,registration_id,"
        "designation_revision,boot_epoch,boot_id,load_generation,record,canonical_bytes,"
        "record_sha256,issued_at,expires_at) VALUES "
        "(%s,'environment',%s,%s,%s,1,1,%s,1,'{}',%s,%s,clock_timestamp(),"
        "clock_timestamp()+interval '10 minutes')",
        (identity, identity, identity, identity, identity, b"{}", "a" * 64),
    )
    db.execute(
        "INSERT INTO aep.model_gateway_load_heads "
        "(deployment_id,environment_id,tenant_id,application_project_id,configuration_id,"
        "load_generation,pending_load_id) VALUES(%s,'environment',%s,%s,%s,1,%s)",
        (identity, protocol.tenant, protocol.project, configuration, identity),
    )
    return identity


def activate_association(db, load):
    db.execute(
        "UPDATE aep.model_gateway_load_heads SET active_load_id=%s,"
        "configuration_revision=1,pending_load_id=NULL WHERE deployment_id=%s",
        (load, load),
    )


def test_gateway_schema_defers_exact_bidirectional_keys_and_has_no_runtime_grants(database):
    constraints = database.observe(
        "SELECT conname,condeferrable,condeferred,pg_get_constraintdef(oid) "
        "FROM pg_constraint WHERE conname IN "
        "('model_gateway_active_head_fk','project_model_gateway_active_fk') ORDER BY conname"
    )
    assert len(constraints) == 2
    assert all(
        deferred and initial and "environment_id" in definition
        for _, deferred, initial, definition in constraints
    )
    assert database.observe(
        "SELECT relforcerowsecurity FROM pg_class "
        "WHERE oid='aep.project_model_configurations'::regclass"
    ) == [(True,)]
    role = database.bindings["application"]["runtime_role"]
    assert database.observe(
        "SELECT has_table_privilege(%s,'aep.model_gateway_load_heads','SELECT,INSERT,UPDATE,DELETE')",
        (role,),
    ) == [(False,)]
    for column in ("active_revision", "credential_generation"):
        assert database.observe(
            "SELECT has_column_privilege(%s,'aep.project_model_configurations',%s,'INSERT'),"
            "has_column_privilege(%s,'aep.project_model_configurations',%s,'UPDATE')",
            (role, column, role, column),
        ) == [(False, False)]


def test_active_head_without_gateway_fails_and_rolls_back(protocol):
    configuration = model(protocol)
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        scoped(db, protocol)
        update_model(db, configuration, active=True)
        # Violation must be deferred until commit, not silently filtered by RLS.
        assert db.execute(
            "SELECT active_revision FROM aep.project_model_configurations WHERE configuration_id=%s",
            (configuration,),
        ).fetchone() == (1,)
    assert protocol.database.observe(
        "SELECT active_revision,state FROM aep.project_model_configurations WHERE configuration_id=%s",
        (configuration,),
    ) == [(None, "draft")]
    with pytest.raises(InsufficientPrivilege), protocol.database.connect(runtime=True) as db:
        scoped(db, protocol)
        update_model(db, configuration, active=True)


def test_association_and_head_commit_together_and_reject_unpaired_change(protocol):
    configuration = model(protocol)
    with protocol.database.connect() as db:
        scoped(db, protocol)
        load = seed_load(db, protocol, configuration)
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        scoped(db, protocol)
        activate_association(db, load)
    with protocol.database.connect() as db:
        scoped(db, protocol)
        activate_association(db, load)
        update_model(db, configuration, active=True)
    for mutation in (
        "UPDATE aep.model_gateway_load_heads SET active_load_id=NULL,configuration_revision=NULL WHERE deployment_id=%s",
        "UPDATE aep.model_gateway_load_heads SET environment_id='foreign' WHERE deployment_id=%s",
    ):
        with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
            db.execute(mutation, (load,))
    with pytest.raises(CheckViolation), protocol.database.connect() as db:
        db.execute(
            "UPDATE aep.model_gateway_load_heads SET configuration_revision=NULL WHERE deployment_id=%s",
            (load,),
        )
    assert protocol.database.observe(
        "SELECT active_load_id,configuration_revision FROM aep.model_gateway_load_heads WHERE deployment_id=%s",
        (load,),
    ) == [(load, 1)]
    with protocol.database.connect() as db:
        scoped(db, protocol)
        update_model(db, configuration, active=False)
        db.execute(
            "UPDATE aep.model_gateway_load_heads SET active_load_id=NULL,configuration_revision=NULL WHERE deployment_id=%s",
            (load,),
        )


def test_migration_rejects_preexisting_hidden_orphan_without_adoption(protocol):
    configuration = model(protocol)
    binding = protocol.database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    # Transaction-scoped historical fixture reconstruction. The expected failure
    # rolls all DDL and model state back; no production workflow evidence is used.
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "ALTER TABLE aep.project_model_configurations DROP CONSTRAINT project_model_gateway_active_fk"
        )
        db.execute(
            "ALTER TABLE aep.model_gateway_load_heads DROP CONSTRAINT model_gateway_active_head_fk"
        )
        db.execute(
            "ALTER TABLE aep.project_model_configurations DROP CONSTRAINT project_model_active_revision_key"
        )
        for table in (
            "command_receipts",
            "load_heads",
            "acknowledgements",
            "loads",
            "generations",
            "boot_history",
            "boots",
            "designations",
        ):
            db.execute(
                sql.SQL("DROP TABLE {}").format(sql.Identifier("aep", "model_gateway_" + table))
            )
        db.execute(sql.SQL("DELETE FROM {} WHERE version=36").format(ledger))
        update_model(db, configuration, active=True)
        db.execute("SELECT set_config('aep.tenant_id','unrelated',true)")
        db.execute("SELECT set_config('aep.project_id','unrelated',true)")
        assert db.execute("SELECT count(*) FROM aep.project_model_configurations").fetchone() == (
            0,
        )
        migrate_model_gateway(db, ledger, binding["runtime_role"])
    assert protocol.database.observe(
        "SELECT active_revision FROM aep.project_model_configurations WHERE configuration_id=%s",
        (configuration,),
    ) == [(None,)]
