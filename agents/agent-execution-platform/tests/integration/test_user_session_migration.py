"""Migration37: real populated upgrade, rollback and closed SQL event shapes."""

import copy
import importlib
import uuid

import psycopg
import pytest
from psycopg import sql
from tests.integration import test_tenant_assignment_migration as assignments
from tests.integration import test_tenant_catalog_migration as catalog
from tests.integration import test_tenant_group_membership as membership
from tests.integration import test_tenant_role_assignments as commands
from tests.integration import test_user_session_revocation as sessions
from tests.integration.migration_support import migration_function, migration_module

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world


def schema(database):
    return {
        "columns": database.observe(
            "SELECT c.relname,a.attname,a.attnotnull FROM pg_attribute a JOIN pg_class c "
            "ON c.oid=a.attrelid WHERE c.relnamespace='aep'::regnamespace "
            "AND c.relname=ANY(%s) AND a.attname IN ('group_id','user_id') ORDER BY 1,2",
            (list(assignments.TABLES),),
        ),
        "constraints": database.observe(
            "SELECT c.relname,k.conname,pg_get_constraintdef(k.oid),k.convalidated "
            "FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid "
            "WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) ORDER BY 1,2",
            (list(assignments.TABLES),),
        ),
        "policy": assignments.policies(database),
        "flags": assignments.flags(database),
    }


def populate(database):
    tenants = assignments.populate(database)
    with membership.fixture.World(database) as world:
        membership.seed_group(
            world, users=[world.protocol.person], roles=[("tenant-administrator", None)]
        )
        group = membership.seed_group(world)
        assigned = membership.checked(commands.grant(world, group), "AccessRoleAssignment")
        membership.checked(commands.revoke(world, assigned["assignment_id"]))
        tenants.append(world.protocol.tenant)
    return tenants


@pytest.mark.parametrize("fault", [False, True])
def test_populated_upgrade_preserves_history_and_is_atomic_repeatable(monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_user_sessions")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_: None
        )
        patch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            lambda *_: None,
        )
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
            populate(database)
            before, shape = catalog.histories(database), schema(database)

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
                        raise RuntimeError("Declared migration37 rollback fault")
                    return result

            if fault:
                patch.setattr(
                    migration_module("migrate_user_sessions"),
                    "migrate_user_sessions",
                    lambda db, ledger, runtime: original(Fault(db), ledger, runtime),
                )
                with pytest.raises(RuntimeError, match="Declared migration37 rollback fault"):
                    owner.migrate(database.migration_urls, database.bindings)
                assert catalog.histories(database) == before and schema(database) == shape
                assert (
                    database.observe(
                        "SELECT version FROM aep.application_migrations WHERE version=37"
                    )
                    == []
                )
            patch.setattr(
                migration_module("migrate_user_sessions"), "migrate_user_sessions", original
            )
            owner.migrate(database.migration_urls, database.bindings)
            upgraded = schema(database)
            owner.migrate(database.migration_urls, database.bindings)
            assert catalog.histories(database) == before and schema(database) == upgraded
            assert upgraded["policy"] == shape["policy"] and upgraded["flags"] == shape["flags"]
            assert all(not nullable for _, _, nullable in upgraded["columns"])
            assert database.observe(
                "SELECT version FROM aep.application_migrations WHERE version=37"
            ) == [(37,)]


def test_hidden_cross_tenant_corruption_refuses_upgrade_without_rewriting(monkeypatch):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_user_sessions")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_user_sessions"), "migrate_user_sessions", lambda *_: None
        )
        patch.setattr(
            migration_module("migrate_federation_disablement"),
            "migrate_federation_disablement",
            lambda *_: None,
        )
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
            tenants = populate(database)
            with database.connect() as db:
                db.execute("ALTER TABLE aep.tenant_access_denials NO FORCE ROW LEVEL SECURITY")
                db.execute(
                    "UPDATE aep.tenant_access_denials SET record=jsonb_set(record,'{revision}','999') "
                    "WHERE tenant_id=%s",
                    (tenants[-1],),
                )
                db.execute("ALTER TABLE aep.tenant_access_denials FORCE ROW LEVEL SECURITY")
            before, shape = catalog.histories(database), schema(database)
            patch.setattr(
                migration_module("migrate_user_sessions"), "migrate_user_sessions", original
            )
            with pytest.raises(ValueError, match="Inconsistent tenant session-revocation history"):
                owner.migrate(database.migration_urls, database.bindings)
            assert catalog.histories(database) == before and schema(database) == shape
            assert (
                database.observe("SELECT version FROM aep.application_migrations WHERE version=37")
                == []
            )


def sample(world):
    _, user = world.login_pending()
    response = sessions.revoke(world, user, sessions.principal(world, user)[1])
    sessions.result(response)
    return world.database.observe(
        "SELECT to_jsonb(a) FROM aep.tenant_access_audit a WHERE tenant_id=%s "
        "AND record->>'resource_id'=%s",
        (world.protocol.tenant, user),
    )[0][0]


def test_closed_user_shape_rejects_null_bypasses_extra_fields_and_old_operations(world):
    original = sample(world)
    cases = [
        lambda r: r.update(user_id=None),
        lambda r: r["metadata"].pop("group_id"),
        lambda r: r["metadata"].pop("scope"),
        lambda r: r["metadata"].update(extra=True),
        lambda r: r["metadata"].update(affected_user_id=world.protocol.person),
        lambda r: r["metadata"].update(authority_scope="tenant_catalog"),
        lambda r: r["metadata"].update(previous_principal_authorization_revision=0.5),
        lambda r: r["metadata"].update(principal_authorization_revision=None),
        lambda r: r["metadata"].update(tenant_authorization_revision=0),
        lambda r: r["record"].update(operation="create_accessgroup"),
        lambda r: r["record"].update(operation="revoke_tenant_role_assignment"),
        lambda r: r["record"].update(operation=None),
        lambda r: r["record"].update(resource_id=world.protocol.person),
        lambda r: r["record"].update(changed_permissions=["tenant.access.manage"]),
        lambda r: r["record"].update(revision=999),
        lambda r: r["record"].update(extra=True),
    ]
    before = membership.snapshot(world)
    for mutate in cases:
        row = copy.deepcopy(original)
        row["event_id"] = row["record"]["event_id"] = uuid.uuid4().hex
        mutate(row)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            catalog.insert_audit(db, row)
        assert membership.snapshot(world) == before


def test_null_group_deliveries_require_exact_parent_user_and_payload(world):
    parent = sample(world)
    parent["event_id"] = parent["record"]["event_id"] = uuid.uuid4().hex
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        catalog.insert_audit(db, parent)
    delivery = parent | {"record": parent["record"] | parent["metadata"]}
    for insert in (catalog.insert_outbox, assignments.insert_denial):
        before = membership.snapshot(world)
        for mutate in (
            lambda r: r.update(event_id=uuid.uuid4().hex),
            lambda r: r.update(tenant_id=world.protocol.other_tenant),
            lambda r: r.update(user_id=world.protocol.person),
            lambda r: r["record"].update(revision=999),
            lambda r: r["record"].pop("affected_user_id"),
        ):
            row = copy.deepcopy(delivery)
            mutate(row)
            with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
                insert(db, row)
            assert membership.snapshot(world) == before
        with world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            insert(db, delivery)
    for table in assignments.TABLES:
        for verb in ("UPDATE", "DELETE"):
            with (
                pytest.raises(psycopg.errors.InsufficientPrivilege),
                world.database.connect(runtime=True) as db,
            ):
                db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
                db.execute(
                    sql.SQL("{} aep.{} ").format(
                        sql.SQL(verb if verb == "UPDATE" else "DELETE FROM"), sql.Identifier(table)
                    )
                    + sql.SQL("SET record=record" if verb == "UPDATE" else "")
                )
