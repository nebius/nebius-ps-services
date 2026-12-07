"""Populated M38→M39 history preservation and restricted SQL authority."""

import copy
import importlib
import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration import test_custom_access_roles as commands
from tests.integration import test_tenant_assignment_migration as assignments
from tests.integration import test_tenant_catalog_migration as catalog
from tests.integration import test_tenant_group_membership as membership
from tests.integration import test_user_session_migration as sessions
from tests.integration.migration_support import migration_function, migration_module

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


@pytest.mark.parametrize("fault", [False, True])
def test_upgrade_preserves_group_assignment_and_null_group_session_events(monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_custom_roles")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_custom_roles"), "migrate_custom_roles", lambda *_: None
        )
        patch.setattr(
            migration_module("migrate_model_disablement"),
            "migrate_model_disablement",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_native_profile_disablement"),
            "migrate_native_profile_disablement",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_connection_disconnection"),
            "migrate_connection_disconnection",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_model_connection_disablement"),
            "migrate_model_connection_disablement",
            lambda *_: None,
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
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_case_cancellation"),
            "migrate_case_cancellation",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_extension_uploads"),
            "migrate_extension_uploads",
            lambda *_: None,
        )
        with membership.fixture.foundation.DatabaseFixture() as database:
            sessions.populate(database)
            with membership.fixture.World(database) as world:
                membership.seed_group(
                    world, users=[world.protocol.person], roles=[("tenant-administrator", None)]
                )
                sessions.sample(world)
            before, shape = catalog.histories(database), sessions.schema(database)

            class Fault:
                def __init__(self, db):
                    self.db = db

                def execute(self, statement, *args):
                    text = (
                        statement.as_string(self.db)
                        if isinstance(statement, sql.Composable)
                        else statement
                    )
                    result = self.db.execute(statement, *args)
                    if text.startswith('ALTER TABLE aep."tenant_access_audit" FORCE'):
                        raise RuntimeError("Declared migration39 rollback fault")
                    return result

            if fault:
                patch.setattr(
                    migration_module("migrate_custom_roles"),
                    "migrate_custom_roles",
                    lambda db, ledger, runtime: original(Fault(db), ledger, runtime),
                )
                with pytest.raises(RuntimeError, match="Declared migration39 rollback fault"):
                    owner.migrate(database.migration_urls, database.bindings)
                assert catalog.histories(database) == before and sessions.schema(database) == shape
                assert database.observe("SELECT to_regclass('aep.custom_access_roles')") == [
                    (None,)
                ]
            patch.setattr(
                migration_module("migrate_custom_roles"), "migrate_custom_roles", original
            )
            owner.migrate(database.migration_urls, database.bindings)
            owner.migrate(database.migration_urls, database.bindings)
            assert catalog.histories(database) == before
            assert database.observe(
                "SELECT version FROM aep.application_migrations WHERE version=39"
            ) == [(39,)]
            with membership.fixture.World(database) as world:
                membership.seed_group(
                    world, users=[world.protocol.person], roles=[("tenant-administrator", None)]
                )
                sessions.sample(world)
                commands.checked(commands.create(world), "AccessRole")


def test_runtime_role_tombstone_ownership_permission_and_transition_guards(world):
    role = commands.checked(commands.create(world), "AccessRole")
    before = commands.snapshot(world)
    for mutate in (
        lambda r: r.update(tenant_id=world.protocol.other_tenant),
        lambda r: r.update(role_id="auditor"),
        lambda r: r.update(permissions=["tenant.access.manage"]),
        lambda r: r.update(permissions=["tenant.audit.read"]),
        lambda r: r.update(permissions=["case.read", "case.read"]),
        lambda r: r.update(revision=1.5),
        lambda r: r.update(kind="builtin"),
        lambda r: r.update(extra=True),
        lambda r: r.pop("permissions"),
    ):
        value = role | {"revision": 2}
        mutate(value)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            db.execute(
                "UPDATE aep.custom_access_roles SET revision=2,record=%s WHERE role_id=%s",
                (Jsonb(value), role["role_id"]),
            )
    assert commands.snapshot(world) == before
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.other_tenant,))
        assert db.execute("SELECT role_id FROM aep.custom_access_roles").fetchall() == []
        assert db.execute("UPDATE aep.custom_access_roles SET revision=revision+1").rowcount == 0
    commands.checked(commands.delete(world, role))
    with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        db.execute(
            "UPDATE aep.custom_access_roles SET deleted=false,revision=3,record=%s",
            (Jsonb(role | {"revision": 3}),),
        )
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        world.database.connect(runtime=True) as db,
    ):
        db.execute("DELETE FROM aep.custom_access_roles")
    assert world.database.observe(
        "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='aep.custom_access_roles'::regclass"
    ) == [(True, True)]


def test_closed_role_journal_and_exact_null_group_parent_delivery(world):
    role = commands.checked(commands.create(world), "AccessRole")
    commands.checked(commands.update(world, role, permissions=[]), "AccessRole")
    parent = world.database.observe(
        "SELECT to_jsonb(a) FROM aep.tenant_access_audit a WHERE tenant_id=%s "
        "AND record->>'operation'='update_accessrole'",
        (world.protocol.tenant,),
    )[0][0]
    before = commands.snapshot(world)
    for mutate in (
        lambda r: r["metadata"].pop("group_id"),
        lambda r: r["metadata"].update(extra=True),
        lambda r: r.update(user_id=world.protocol.person),
        lambda r: r["record"].update(revision=999),
        lambda r: r["record"].update(changed_permissions=["tenant.access.manage"]),
        lambda r: r["record"].update(resource_id="foreign"),
        lambda r: r["metadata"].update(tenant_authorization_revision=None),
        lambda r: r["metadata"].update(removed_permissions=["project.view"]),
    ):
        row = copy.deepcopy(parent)
        row["event_id"] = row["record"]["event_id"] = uuid.uuid4().hex
        mutate(row)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            catalog.insert_audit(db, row)
    assert commands.snapshot(world) == before
    parent["event_id"] = parent["record"]["event_id"] = uuid.uuid4().hex
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        catalog.insert_audit(db, parent)
    delivery = parent | {"record": parent["record"] | parent["metadata"]}
    for insert in (catalog.insert_outbox, assignments.insert_denial):
        for mutate in (
            lambda r: r.update(event_id=uuid.uuid4().hex),
            lambda r: r.update(tenant_id=world.protocol.other_tenant),
            lambda r: r.update(group_id="foreign"),
            lambda r: r["record"].pop("role_scope"),
        ):
            row = copy.deepcopy(delivery)
            mutate(row)
            with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
                insert(db, row)
        with world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            insert(db, delivery)
