"""Restricted-role journal controls and real populated migration12→16 upgrades."""

import copy
import importlib
import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration import test_tenant_group_membership as membership
from tests.integration.migration_support import migration_function, migration_module

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def insert_audit(db, row):
    db.execute(
        "INSERT INTO aep.tenant_access_audit (tenant_id,event_id,group_id,user_id,record,metadata) VALUES (%s,%s,%s,%s,%s,%s)",
        (
            row["tenant_id"],
            row["event_id"],
            row["group_id"],
            row["user_id"],
            Jsonb(row["record"]),
            Jsonb(row["metadata"]),
        ),
    )


def insert_outbox(db, row):
    db.execute(
        "INSERT INTO aep.tenant_access_outbox (tenant_id,event_id,group_id,user_id,record) VALUES (%s,%s,%s,%s,%s)",
        (row["tenant_id"], row["event_id"], row["group_id"], row["user_id"], Jsonb(row["record"])),
    )


def sample(world):
    base = f"/v1/tenants/{world.protocol.tenant}/access/groups"
    response = world.client.post(
        base, json={"name": "Journal sample"}, headers=world.headers(project=False)
    )
    value = membership.checked(response, "AccessGroup")
    return world.database.observe(
        "SELECT to_jsonb(a) FROM aep.tenant_access_audit a WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, value["group_id"]),
    )[0][0]


def test_restricted_runtime_rejects_null_and_missing_catalog_branch_fields(world):
    original = sample(world)
    cases = [
        ("null_actor", lambda r: r["record"].update(actor_id=None)),
        ("null_revision", lambda r: r["record"].update(revision=None)),
        ("null_time", lambda r: r["record"].update(occurred_at=None)),
        ("missing_affected_user", lambda r: r["metadata"].pop("affected_user_id")),
        ("unknown_metadata", lambda r: r["metadata"].update(extra=True)),
        ("metadata_event_overlap", lambda r: r["metadata"].update(operation="create_accessgroup")),
        (
            "wrong_null_user_operation",
            lambda r: r["record"].update(operation="set_access_membership"),
        ),
        ("missing_operation", lambda r: r["record"].pop("operation")),
        ("nonnull_catalog_user", lambda r: r.update(user_id=world.protocol.person)),
        (
            "nonnull_affected_user",
            lambda r: r["metadata"].update(affected_user_id=world.protocol.person),
        ),
        (
            "catalog_permissions",
            lambda r: r["record"].update(changed_permissions=["tenant.access.manage"]),
        ),
        ("missing_permissions", lambda r: r["record"].pop("changed_permissions")),
        ("missing_epoch", lambda r: r["metadata"].pop("tenant_authorization_revision")),
        ("wrong_epoch", lambda r: r["metadata"].update(tenant_authorization_revision=0)),
        (
            "project_fencing_claim",
            lambda r: r["metadata"].update(authority_scope="tenant_and_project_projections"),
        ),
        ("wrong_group", lambda r: r["metadata"].update(group_id="other")),
        ("wrong_scope", lambda r: r["metadata"].update(scope={"kind": "project"})),
        ("null_metadata", lambda r: r.update(metadata=None)),
    ]
    before = membership.snapshot(world)
    for name, mutate in cases:
        row = copy.deepcopy(original)
        row["event_id"] = row["record"]["event_id"] = uuid.uuid4().hex
        mutate(row)
        with pytest.raises(psycopg.IntegrityError), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            insert_audit(db, row)
        assert membership.snapshot(world) == before, name


def test_restricted_outbox_requires_exact_nonnull_parent_and_payload(world):
    parent = sample(world)
    parent["event_id"] = parent["record"]["event_id"] = uuid.uuid4().hex
    other = membership.seed_group(world)
    # Declared audit-parent fixture, not a product command or publication proof.
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        insert_audit(db, parent)
    original = {**parent, "record": parent["record"] | parent["metadata"]}
    cases = [
        ("missing_parent", lambda r: r.update(event_id=uuid.uuid4().hex)),
        ("null_event", lambda r: r.update(event_id=None)),
        ("null_group", lambda r: r.update(group_id=None)),
        ("wrong_group_parent", lambda r: r.update(group_id=other)),
        ("foreign_parent", lambda r: r.update(tenant_id=world.protocol.other_tenant)),
        ("wrong_user", lambda r: r.update(user_id=world.protocol.person)),
        ("divergent_payload", lambda r: r["record"].update(revision=99)),
        ("missing_metadata", lambda r: r["record"].pop("affected_user_id")),
    ]
    before = membership.snapshot(world)
    for name, mutate in cases:
        row = copy.deepcopy(original)
        mutate(row)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            insert_outbox(db, row)
        assert membership.snapshot(world) == before, name
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        insert_outbox(db, original)
    for table in ("tenant_access_audit", "tenant_access_outbox"):
        for verb in ("UPDATE", "DELETE"):
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                world.database.connect(runtime=True) as db,
            ):
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
                statement = (
                    "UPDATE aep.{} SET record=record" if verb == "UPDATE" else "DELETE FROM aep.{}"
                )
                db.execute(sql.SQL(statement).format(sql.Identifier(table)))
    with world.database.connect(runtime=True) as db:
        assert db.execute("SELECT count(*) FROM aep.tenant_access_audit").fetchone() == (0,)


def histories(database):
    return {
        table: database.observe(
            "SELECT to_jsonb(t) FROM aep." + table + " t ORDER BY to_jsonb(t)::text"
        )
        for table in membership.TABLES
    }


def policies(database):
    return database.observe(
        "SELECT tablename,policyname,cmd,roles,qual,with_check FROM pg_policies WHERE schemaname='aep' AND tablename IN ('tenant_access_audit','tenant_access_outbox') ORDER BY tablename,policyname"
    )


def catalog_flags(database):
    with database.connect() as db:
        return db.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,c.relacl,a.attnotnull "
            "FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='user_id' "
            "WHERE c.relnamespace='aep'::regnamespace AND c.relname IN ('tenant_access_audit','tenant_access_outbox') ORDER BY c.relname"
        ).fetchall()


def populate_history(database):
    # Synthetic setup uses the existing public membership command under schema12.
    tenants = []
    for _ in range(2):
        with membership.fixture.World(database) as world:
            membership.seed_group(
                world, users=[world.protocol.person], roles=[("tenant-administrator", None)]
            )
            _, user = world.login_pending()
            group = membership.seed_group(world)
            membership.checked(membership.command(world, group, user))
            membership.checked(membership.command(world, group, user, False, 1))
            tenants.append(world.protocol.tenant)
    return tenants


@pytest.mark.parametrize("fault", [False, True])
def test_populated_migration_is_atomic_repeatable_and_preserves_membership_history(
    monkeypatch, fault
):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_tenant_catalog")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_tenant_catalog"),
            "migrate_tenant_catalog",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_tenant_assignments"),
            "migrate_tenant_assignments",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_args: None
        )
        patch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_args: None
        )
        patch.setattr(
            migration_module("migrate_model_disablement"),
            "migrate_model_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_connection_disconnection"),
            "migrate_connection_disconnection",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_model_connection_disablement"),
            "migrate_model_connection_disablement",
            lambda *_args: None,
        )
        # M48 cannot run while its M44 predecessor is omitted by this fixture.
        patch.setattr(
            migration_module("migrate_retained_workspace_lifecycle"),
            "migrate_retained_workspace_lifecycle",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_workspace_lifecycle"),
            "migrate_workspace_lifecycle",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_case_cancellation"),
            "migrate_case_cancellation",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_extension_uploads"),
            "migrate_extension_uploads",
            lambda *_args: None,
        )
        with membership.fixture.foundation.DatabaseFixture() as database:
            populate_history(database)
            before = histories(database)
            flags = catalog_flags(database)
            original_policies = policies(database)
            ledger = sql.Identifier(
                *database.bindings["application"]["migration_ledger"].split(".")
            )
            with database.connect() as db:
                # FORCE hides every historical tenant without trusted context.
                assert db.execute("SELECT count(*) FROM aep.tenant_access_audit").fetchone() == (0,)
            assert len(before["tenant_access_audit"]) == 4

            class FaultConnection:
                def __init__(self, connection):
                    self.connection = connection

                def execute(self, statement, *args):
                    text = (
                        statement.as_string(self.connection)
                        if isinstance(statement, sql.Composable)
                        else statement
                    )
                    result = self.connection.execute(statement, *args)
                    if text.startswith('ALTER TABLE aep."tenant_access_audit" FORCE'):
                        raise RuntimeError("Declared post-DDL migration fault")
                    return result

            if fault:
                patch.setattr(
                    migration_module("migrate_tenant_catalog"),
                    "migrate_tenant_catalog",
                    lambda db, ledger, runtime: original(FaultConnection(db), ledger, runtime),
                )
                with pytest.raises(RuntimeError, match="Declared post-DDL migration fault"):
                    owner.migrate(database.migration_urls, database.bindings)
                assert histories(database) == before and catalog_flags(database) == flags
                with database.connect() as db:
                    assert (
                        db.execute(
                            sql.SQL("SELECT version FROM {} WHERE version=16").format(ledger)
                        ).fetchall()
                        == []
                    )
                    assert db.execute(
                        "SELECT to_regprocedure('aep.tenant_outbox_matches_audit()')"
                    ).fetchone() == (None,)
            patch.setattr(
                migration_module("migrate_tenant_catalog"), "migrate_tenant_catalog", original
            )
            owner.migrate(database.migration_urls, database.bindings)
            owner.migrate(database.migration_urls, database.bindings)
            assert histories(database) == before
            assert policies(database) == original_policies
            assert catalog_flags(database) == [(*row[:-1], False) for row in flags]
            with database.connect() as db:
                assert db.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE version=16").format(ledger)
                ).fetchone() == (1,)


@pytest.mark.parametrize("corruption", ["payload", "metadata_overlap"])
def test_migration_rejects_hidden_historical_divergence_without_rewriting(monkeypatch, corruption):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_tenant_catalog")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_tenant_catalog"),
            "migrate_tenant_catalog",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_tenant_assignments"),
            "migrate_tenant_assignments",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_args: None
        )
        patch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_args: None
        )
        patch.setattr(
            migration_module("migrate_model_disablement"),
            "migrate_model_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_connection_disconnection"),
            "migrate_connection_disconnection",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_model_connection_disablement"),
            "migrate_model_connection_disablement",
            lambda *_args: None,
        )
        # M48 cannot run while its M44 predecessor is omitted by this fixture.
        patch.setattr(
            migration_module("migrate_retained_workspace_lifecycle"),
            "migrate_retained_workspace_lifecycle",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_workspace_lifecycle"),
            "migrate_workspace_lifecycle",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_case_cancellation"),
            "migrate_case_cancellation",
            lambda *_args: None,
        )
        patch.setattr(
            migration_module("migrate_extension_uploads"),
            "migrate_extension_uploads",
            lambda *_args: None,
        )
        with membership.fixture.foundation.DatabaseFixture() as database:
            tenants = populate_history(database)
            with database.connect() as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenants[-1],))
                if corruption == "payload":
                    db.execute(
                        "UPDATE aep.tenant_access_outbox SET record=record||'{\"revision\":99}'::jsonb WHERE tenant_id=%s",
                        (tenants[-1],),
                    )
                else:
                    db.execute(
                        'UPDATE aep.tenant_access_audit SET metadata=metadata||\'{"operation":"overlap"}\'::jsonb WHERE tenant_id=%s',
                        (tenants[-1],),
                    )
            before, flags = histories(database), catalog_flags(database)
            patch.setattr(
                migration_module("migrate_tenant_catalog"), "migrate_tenant_catalog", original
            )
            with pytest.raises(ValueError, match="Inconsistent tenant journal history"):
                owner.migrate(database.migration_urls, database.bindings)
            assert histories(database) == before and catalog_flags(database) == flags
            with database.connect() as db:
                ledger = sql.Identifier(
                    *database.bindings["application"]["migration_ledger"].split(".")
                )
                assert (
                    db.execute(
                        sql.SQL("SELECT version FROM {} WHERE version=16").format(ledger)
                    ).fetchall()
                    == []
                )
