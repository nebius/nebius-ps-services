"""Migration19: restricted SQL controls and populated schema16 history."""

import copy
import importlib
import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration import test_tenant_catalog_migration as catalog
from tests.integration import test_tenant_group_membership as membership
from tests.integration import test_tenant_role_assignments as commands
from tests.integration.migration_support import migration_function, migration_module

pytestmark = pytest.mark.local_network
database = membership.database
world = membership.world
TABLES = ("tenant_access_audit", "tenant_access_outbox", "tenant_access_denials")


def audit(world, *, project=False):
    group = membership.seed_group(world)
    value = membership.checked(
        commands.grant(
            world,
            group,
            "project-viewer" if project else "auditor",
            world.project if project else None,
        ),
        "AccessRoleAssignment",
    )
    return world.database.observe(
        "SELECT to_jsonb(a) FROM aep.tenant_access_audit a WHERE tenant_id=%s AND record->>'resource_id'=%s",
        (world.protocol.tenant, value["assignment_id"]),
    )[0][0]


def test_restricted_role_branch_rejects_missing_null_scope_and_resource_fields(world):
    original = audit(world)
    mutations = [
        ("missing_assignment", lambda r: r["metadata"].pop("assignment_id")),
        ("null_assignment", lambda r: r["metadata"].update(assignment_id=None)),
        ("missing_user", lambda r: r["metadata"].pop("affected_user_id")),
        ("nonnull_user", lambda r: r.update(user_id=world.protocol.person)),
        ("resource_is_group", lambda r: r["record"].update(resource_id=r["group_id"])),
        ("catalog_operation", lambda r: r["record"].update(operation="create_accessgroup")),
        ("null_operation", lambda r: r["record"].update(operation=None)),
        ("null_actor", lambda r: r["record"].update(actor_id=None)),
        (
            "metadata_overlap",
            lambda r: r["metadata"].update(operation="create_tenant_role_assignment"),
        ),
        (
            "missing_scope_project",
            lambda r: r["metadata"]["assignment_scope"].pop("application_project_id"),
        ),
        (
            "wrong_scope",
            lambda r: r["metadata"].update(
                assignment_scope={"kind": "project", "application_project_id": None}
            ),
        ),
        ("extra_scope", lambda r: r["metadata"]["assignment_scope"].update(extra=True)),
        ("wrong_authority", lambda r: r["metadata"].update(authority_scope="tenant_catalog")),
        ("tenant_project_epoch", lambda r: r["metadata"].update(project_authorization_revision=1)),
        (
            "missing_project_epoch",
            lambda r: r["metadata"].pop("previous_project_authorization_revision"),
        ),
        ("null_role", lambda r: r["metadata"].update(role_id=None)),
        ("empty_role", lambda r: r["metadata"].update(role_id="")),
    ]
    before = membership.snapshot(world)
    for name, mutate in mutations:
        row = copy.deepcopy(original)
        row["event_id"] = row["record"]["event_id"] = uuid.uuid4().hex
        mutate(row)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            catalog.insert_audit(db, row)
        assert membership.snapshot(world) == before, name
    original = audit(world, project=True)
    before = membership.snapshot(world)
    for field, value in [
        ("project_authorization_revision", None),
        ("previous_project_authorization_revision", None),
        ("project_authorization_revision", 0),
        ("previous_project_authorization_revision", 0.5),
    ]:
        row = copy.deepcopy(original)
        row["event_id"] = row["record"]["event_id"] = uuid.uuid4().hex
        row["metadata"][field] = value
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            catalog.insert_audit(db, row)
        assert membership.snapshot(world) == before


def insert_denial(db, row):
    db.execute(
        "INSERT INTO aep.tenant_access_denials(tenant_id,event_id,group_id,user_id,record) VALUES (%s,%s,%s,%s,%s)",
        (row["tenant_id"], row["event_id"], row["group_id"], row["user_id"], Jsonb(row["record"])),
    )


def test_restricted_assignment_denial_requires_exact_revoke_parent(world):
    original = audit(world)
    # Declared parent setup exercises restrictive SQL, not product command proof.
    original["event_id"] = original["record"]["event_id"] = uuid.uuid4().hex
    original["record"]["operation"] = "revoke_tenant_role_assignment"
    original["record"]["revision"] = 2
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        catalog.insert_audit(db, original)
        catalog.insert_outbox(db, original | {"record": original["record"] | original["metadata"]})
    row = original | {"record": original["record"] | original["metadata"]}
    other = membership.seed_group(world)
    mutations = [
        ("missing_parent", lambda r: r.update(event_id=uuid.uuid4().hex)),
        ("null_event", lambda r: r.update(event_id=None)),
        ("null_group", lambda r: r.update(group_id=None)),
        ("wrong_group", lambda r: r.update(group_id=other)),
        ("foreign_parent", lambda r: r.update(tenant_id=world.protocol.other_tenant)),
        ("wrong_user", lambda r: r.update(user_id=world.protocol.person)),
        ("different_payload", lambda r: r["record"].update(revision=99)),
        ("missing_metadata", lambda r: r["record"].pop("assignment_id")),
    ]
    before = membership.snapshot(world)
    for name, mutate in mutations:
        bad = copy.deepcopy(row)
        mutate(bad)
        with pytest.raises(psycopg.Error), world.database.connect(runtime=True) as db:
            db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
            insert_denial(db, bad)
        assert membership.snapshot(world) == before, name
    grant = audit(world)
    with pytest.raises(psycopg.IntegrityError), world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        insert_denial(db, grant | {"record": grant["record"] | grant["metadata"]})
    with world.database.connect(runtime=True) as db:
        db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
        insert_denial(db, row)
    for table in TABLES:
        for verb in ["UPDATE", "DELETE"]:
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
        assert all(
            db.execute(
                sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
            ).fetchone()
            == (0,)
            for table in TABLES
        )


def flags(database):
    with database.connect() as db:
        return db.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,c.relacl,a.attnotnull FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='user_id' WHERE c.relnamespace='aep'::regnamespace AND c.relname=ANY(%s) ORDER BY c.relname",
            (list(TABLES),),
        ).fetchall()


def policies(database):
    return database.observe(
        "SELECT tablename,policyname,cmd,roles,qual,with_check FROM pg_policies WHERE schemaname='aep' AND tablename=ANY(%s) ORDER BY tablename,policyname",
        (list(TABLES),),
    )


def populate(database):
    tenants = []
    for _ in range(2):
        with membership.fixture.World(database) as w:
            membership.seed_group(
                w, users=[w.protocol.person], roles=[("tenant-administrator", None)]
            )
            group = membership.checked(
                w.client.post(
                    f"/v1/tenants/{w.protocol.tenant}/access/groups",
                    json={"name": "Historical catalog"},
                    headers=w.headers(project=False),
                ),
                "AccessGroup",
            )["group_id"]
            _, user = w.login_pending()
            membership.checked(membership.command(w, group, user))
            membership.checked(membership.command(w, group, user, False, 1))
            tenants.append(w.protocol.tenant)
    return tenants


@pytest.mark.parametrize("fault", [False, True])
def test_populated_schema16_upgrade_is_atomic_repeatable_and_preserves_old_data(monkeypatch, fault):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_tenant_assignments")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_tenant_assignments"),
            "migrate_tenant_assignments",
            lambda *_: None,
        )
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
            before = catalog.histories(database)
            oldflags = flags(database)
            oldpolicies = policies(database)
            ledger = sql.Identifier(
                *database.bindings["application"]["migration_ledger"].split(".")
            )
            assert (
                len(before["tenant_access_audit"]) == 6
                and len(before["tenant_access_denials"]) == 2
            )
            with database.connect() as db:
                assert all(
                    db.execute(
                        sql.SQL("SELECT count(*) FROM aep.{}").format(sql.Identifier(table))
                    ).fetchone()
                    == (0,)
                    for table in TABLES
                )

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
                        raise RuntimeError("Declared migration19 restoration fault")
                    return result

            if fault:
                patch.setattr(
                    migration_module("migrate_tenant_assignments"),
                    "migrate_tenant_assignments",
                    lambda db, ledger, runtime: original(FaultConnection(db), ledger, runtime),
                )
                with pytest.raises(RuntimeError, match="Declared migration19 restoration fault"):
                    owner.migrate(database.migration_urls, database.bindings)
                assert (
                    catalog.histories(database) == before
                    and flags(database) == oldflags
                    and policies(database) == oldpolicies
                )
                with database.connect() as db:
                    assert (
                        db.execute(
                            sql.SQL("SELECT version FROM {} WHERE version=19").format(ledger)
                        ).fetchall()
                        == []
                    )
                    assert db.execute(
                        "SELECT to_regprocedure('aep.tenant_denial_matches_outbox()')"
                    ).fetchone() == (None,)
            patch.setattr(
                migration_module("migrate_tenant_assignments"),
                "migrate_tenant_assignments",
                original,
            )
            owner.migrate(database.migration_urls, database.bindings)
            owner.migrate(database.migration_urls, database.bindings)
            assert catalog.histories(database) == before and policies(database) == oldpolicies
            assert flags(database) == [(*row[:-1], False) for row in oldflags]
            with database.connect() as db:
                assert db.execute(
                    sql.SQL("SELECT count(*) FROM {} WHERE version=19").format(ledger)
                ).fetchone() == (1,)


def test_hidden_historical_denial_divergence_blocks_migration_without_rewriting(monkeypatch):
    owner = importlib.import_module("ai_support.db.migrate")
    original = migration_function("migrate_tenant_assignments")
    with monkeypatch.context() as patch:
        patch.setattr(
            migration_module("migrate_tenant_assignments"),
            "migrate_tenant_assignments",
            lambda *_: None,
        )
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
                    "UPDATE aep.tenant_access_denials SET record=jsonb_set(record,'{revision}','999') WHERE tenant_id=%s",
                    (tenants[-1],),
                )
                db.execute("ALTER TABLE aep.tenant_access_denials FORCE ROW LEVEL SECURITY")
            before = catalog.histories(database)
            oldflags = flags(database)
            oldpolicies = policies(database)
            patch.setattr(
                migration_module("migrate_tenant_assignments"),
                "migrate_tenant_assignments",
                original,
            )
            with pytest.raises(ValueError, match="Inconsistent tenant assignment history"):
                owner.migrate(database.migration_urls, database.bindings)
            assert (
                catalog.histories(database) == before
                and flags(database) == oldflags
                and policies(database) == oldpolicies
            )
            ledger = sql.Identifier(
                *database.bindings["application"]["migration_ledger"].split(".")
            )
            with database.connect() as db:
                assert (
                    db.execute(
                        sql.SQL("SELECT version FROM {} WHERE version=19").format(ledger)
                    ).fetchall()
                    == []
                )
                assert db.execute(
                    "SELECT to_regprocedure('aep.tenant_denial_matches_outbox()')"
                ).fetchone() == (None,)
