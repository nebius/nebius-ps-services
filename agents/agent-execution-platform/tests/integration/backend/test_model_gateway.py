"""Actual PostgreSQL invariants; synthetic SQL fixtures are not publication proof.

These controls require the centrally migrated M34/M35/M36 source. They never
claim a genuine pending publication, qualification, load, acknowledgement or
executing gateway. All setup uses the explicitly owned non-production fixture.
"""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from psycopg import sql
from psycopg.errors import CheckViolation, ForeignKeyViolation, InsufficientPrivilege
from tests.integration.backend.test_credential_connections import ObservedDatabase
from tests.integration.backend.test_project_model_configurations import create, scoped
from tests.integration.backend.test_project_model_configurations import protocol as protocol
from tests.integration.backend.test_session_revocation import waiting_pid
from tests.integration.migration_support import migration_module

from ai_support.deployment_control.inputs import Leaf
from ai_support.deployment_control.registry import _bounds
from ai_support.model_gateway.contracts import GatewayError
from ai_support.model_gateway.migration import migrate_model_gateway
from ai_support.model_gateway.registry import _GatewayObservation

pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database(request):

    with pytest.MonkeyPatch.context() as patch:
        if getattr(request, "param", None) == "pre-gateway":
            patch.setattr(
                migration_module("migrate_model_gateway"), "migrate_model_gateway", lambda *_: None
            )
        with ObservedDatabase() as value:
            yield value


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


def test_gateway_registration_expires_while_reacquiring_the_row_lock(database):
    """Hold an unchanged fixture row across expiry between the two transactions."""
    identity = uuid.uuid4().hex
    scope = SimpleNamespace(deployment=identity, environment="environment")
    with (
        database.connect() as reader,
        ThreadPoolExecutor(max_workers=1) as workers,
        database.connect() as blocker,
    ):
        with database.connect() as first:
            fingerprint, start, end, expiry = first.execute(
                "INSERT INTO aep.lifecycle_registrations VALUES "
                "(%s,%s,%s,'environment','model-gateway',%s,1,clock_timestamp()-interval '1 minute',"
                "clock_timestamp()+interval '1 hour',clock_timestamp(),"
                "clock_timestamp()+interval '1 second',NULL) "
                "RETURNING certificate_sha256,certificate_not_before,certificate_not_after,expires_at",
                (identity, identity * 2, identity, identity),
            ).fetchone()
            first.execute(
                "INSERT INTO aep.model_gateway_designations VALUES (%s,'environment',1,%s)",
                (identity, identity),
            )
            observed = _GatewayObservation.capture(first, scope, Leaf(fingerprint, start, end))

        assert blocker.execute(
            "SELECT expires_at FROM aep.lifecycle_registrations WHERE registration_id=%s FOR UPDATE",
            (identity,),
        ).fetchone() == (expiry,)
        _bounds(reader)
        pending = workers.submit(observed.check, reader, time.monotonic())
        try:
            assert waiting_pid(database, blocker.info.backend_pid, future=pending) == (
                reader.info.backend_pid
            )
            now = blocker.execute("SELECT clock_timestamp()").fetchone()[0]
            assert now < expiry
            time.sleep((expiry - now).total_seconds() + 0.01)
            assert blocker.execute("SELECT clock_timestamp()").fetchone()[0] >= expiry
            assert not pending.done()
        finally:
            blocker.rollback()
        with pytest.raises(GatewayError):
            pending.result(timeout=5)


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
        assert db.execute(sql.SQL("DELETE FROM {} WHERE version=36").format(ledger)).rowcount == 1
        assert (
            db.execute(sql.SQL("SELECT version FROM {} WHERE version=36").format(ledger)).fetchone()
            is None
        )
        update_model(db, configuration, active=True)
        assert db.execute(
            "SELECT active_revision,environment_id FROM aep.project_model_configurations "
            "WHERE configuration_id=%s",
            (configuration,),
        ).fetchone() == (1, "environment")
        db.execute("SELECT set_config('aep.tenant_id','unrelated',true)")
        db.execute("SELECT set_config('aep.project_id','unrelated',true)")
        assert db.execute("SELECT count(*) FROM aep.project_model_configurations").fetchone() == (
            0,
        )
        try:
            migrate_model_gateway(db, ledger, binding["runtime_role"])
            assert db.execute(
                "SELECT convalidated FROM pg_constraint WHERE conname='project_model_gateway_active_fk'"
            ).fetchone() == (True,)
            db.execute("SET CONSTRAINTS aep.project_model_gateway_active_fk IMMEDIATE")
        finally:
            db.rollback()
    assert protocol.database.observe(
        "SELECT active_revision FROM aep.project_model_configurations WHERE configuration_id=%s",
        (configuration,),
    ) == [(None,)]


@pytest.mark.parametrize("database", ["pre-gateway"], indirect=True)
def test_original_upgrade_rejects_committed_hidden_active_orphan(protocol):
    """M36 is absent at bootstrap; commit the deliberately invalid predecessor."""
    configuration = model(protocol)
    binding = protocol.database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    with protocol.database.connect() as db:
        scoped(db, protocol)
        assert (
            db.execute(sql.SQL("SELECT version FROM {} WHERE version=36").format(ledger)).fetchone()
            is None
        )
        assert db.execute("SELECT to_regclass('aep.model_gateway_load_heads')").fetchone() == (
            None,
        )
        update_model(db, configuration, active=True)
    assert protocol.database.observe(
        "SELECT active_revision,environment_id FROM aep.project_model_configurations WHERE configuration_id=%s",
        (configuration,),
    ) == [(1, "environment")]
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        db.execute("SELECT set_config('aep.tenant_id','unrelated',true)")
        db.execute("SELECT set_config('aep.project_id','unrelated',true)")
        assert db.execute("SELECT count(*) FROM aep.project_model_configurations").fetchone() == (
            0,
        )
        try:
            migrate_model_gateway(db, ledger, binding["runtime_role"])
        finally:
            db.rollback()
    assert protocol.database.observe("SELECT to_regclass('aep.model_gateway_load_heads')") == [
        (None,)
    ]


def test_migration_replay_restores_forced_rls_and_refuses_autocommit(database):
    binding = database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    with database.connect() as db:
        before = db.execute(
            "SELECT oid FROM pg_class WHERE oid='aep.model_gateway_load_heads'::regclass"
        ).fetchone()
        migrate_model_gateway(db, ledger, binding["runtime_role"])
        assert (
            db.execute(
                "SELECT oid FROM pg_class WHERE oid='aep.model_gateway_load_heads'::regclass"
            ).fetchone()
            == before
        )
        assert db.execute(
            "SELECT relforcerowsecurity FROM pg_class WHERE oid='aep.project_model_configurations'::regclass"
        ).fetchone() == (True,)
    with database.connect() as db:
        db.commit()
        db.autocommit = True
        with pytest.raises(ValueError, match="explicit transaction"):
            migrate_model_gateway(db, ledger, binding["runtime_role"])
    assert database.observe(
        "SELECT relforcerowsecurity FROM pg_class WHERE oid='aep.project_model_configurations'::regclass"
    ) == [(True,)]


def test_recorded_migration_rejects_an_older_hidden_orphan_without_adoption(protocol):
    configuration = model(protocol)
    binding = protocol.database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    with pytest.raises(ForeignKeyViolation), protocol.database.connect() as db:
        scoped(db, protocol)
        db.execute(
            "ALTER TABLE aep.project_model_configurations DROP CONSTRAINT project_model_gateway_active_fk"
        )
        update_model(db, configuration, active=True)
        db.execute("SELECT set_config('aep.tenant_id','unrelated',true)")
        db.execute("SELECT set_config('aep.project_id','unrelated',true)")
        # Reconstruct the old recorded M36 initial-validation defect only.
        db.execute("""
            ALTER TABLE aep.project_model_configurations ADD CONSTRAINT project_model_gateway_active_fk
            FOREIGN KEY(tenant_id,application_project_id,configuration_id,environment_id,active_revision)
            REFERENCES aep.model_gateway_load_heads
              (tenant_id,application_project_id,configuration_id,environment_id,configuration_revision)
            DEFERRABLE INITIALLY DEFERRED
        """)
        assert db.execute(
            sql.SQL("SELECT version FROM {} WHERE version=36").format(ledger)
        ).fetchone() == (36,)
        try:
            migrate_model_gateway(db, ledger, binding["runtime_role"])
        finally:
            db.rollback()
    assert protocol.database.observe(
        "SELECT active_revision FROM aep.project_model_configurations WHERE configuration_id=%s",
        (configuration,),
    ) == [(None,)]
    assert protocol.database.observe(
        "SELECT relforcerowsecurity FROM pg_class WHERE oid='aep.project_model_configurations'::regclass"
    ) == [(True,)]


@pytest.mark.parametrize("database", ["pre-gateway"], indirect=True)
def test_fresh_migration_refuses_autocommit_before_any_ddl(database):
    binding = database.bindings["application"]
    ledger = sql.Identifier(*binding["migration_ledger"].split("."))
    before = database.observe(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='lifecycle_registrations_service_role_check'"
    )
    with database.connect() as db:
        db.commit()
        db.autocommit = True
        with pytest.raises(ValueError, match="explicit transaction"):
            migrate_model_gateway(db, ledger, binding["runtime_role"])
        assert (
            db.execute(sql.SQL("SELECT version FROM {} WHERE version=36").format(ledger)).fetchone()
            is None
        )
    assert database.observe(
        "SELECT count(*) FROM pg_class WHERE relnamespace='aep'::regnamespace AND relname LIKE %s",
        ("model_gateway_%",),
    ) == [(0,)]
    assert (
        database.observe(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname='lifecycle_registrations_service_role_check'"
        )
        == before
    )
    assert database.observe(
        "SELECT relforcerowsecurity FROM pg_class WHERE oid='aep.project_model_configurations'::regclass"
    ) == [(True,)]
