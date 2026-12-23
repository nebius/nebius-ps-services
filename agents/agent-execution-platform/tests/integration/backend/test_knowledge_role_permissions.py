"""Disposable ordinary M72 component. Never a migration registration."""

import pytest
from psycopg import sql
from psycopg.types.json import Jsonb
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.access import knowledge_role_permissions as component
from ai_support.access.knowledge_role_permissions import _apply_knowledge_role_permissions as apply
from ai_support.cloud_workspaces.archive_lifecycle_migration import migrate_archive
from ai_support.contracts import canonical_json, strict_json

pytestmark = pytest.mark.local_network
keys = ["project.knowledge.manage", "project.knowledge.import", "project.knowledge.read"]


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase() as database:
        yield database


def grants(db, permissions, scope="project"):
    return db.execute(
        "SELECT aep.custom_role_permissions_valid(%s,%s)", (scope, Jsonb(permissions))
    ).fetchone()[0]


def archive(db, binding):
    migrate_archive(db, sql.Identifier("aep", "application_migrations"), binding["runtime_role"])


def read(db):
    return db.execute("""SELECT p.oid,p.prosrc,p.proacl,c.oid,c.convalidated,
            t.relrowsecurity,t.relforcerowsecurity
            FROM pg_proc p JOIN pg_constraint c ON c.conrelid='aep.custom_access_roles'::regclass
            AND c.conname='custom_role_shape' JOIN pg_class t ON t.oid=c.conrelid
            WHERE p.oid='aep.custom_role_permissions_valid(text,jsonb)'::regprocedure""").fetchone()


def test_only_the_project_vocabulary_changes_and_replay_has_no_ddl(database):
    binding = database.bindings["application"]
    with database.connect() as db:
        with pytest.raises(ValueError):
            apply(db, binding)
        with db.transaction(force_rollback=True):
            archive(db, binding)
            old = read(db)
            assert not any(grants(db, [key]) for key in keys)
            ledger = db.execute(
                "SELECT * FROM aep.application_migrations ORDER BY version"
            ).fetchall()
            apply(db, binding)
            changed = read(db)
            assert (
                changed[0] == old[0] and changed[2] == old[2] and changed[4:] == (True, True, True)
            )
            for key in keys:
                assert grants(db, [key]) and not grants(db, [key], "tenant")
                assert not grants(db, [key, key])
            assert grants(db, keys + ["project.view"])
            assert not grants(db, ["project.knowledge.other"])
            assert not grants(db, [None]) and not grants(db, {"key": keys[0]})
            _, current = component._vocabularies()
            allowed = [
                x["key"]
                for x in current["permissions"]
                if x["custom_assignable"] and x["scope"] == "project"
            ]
            assert grants(db, allowed[:44]) and not grants(db, allowed[:45])
            apply(db, binding)
            assert read(db) == changed
            assert (
                db.execute("SELECT * FROM aep.application_migrations ORDER BY version").fetchall()
                == ledger
            )
        assert not grants(db, keys)


def test_changed_catalog_never_repaired(database):
    binding = database.bindings["application"]
    with database.connect() as db, db.transaction(force_rollback=True):
        archive(db, binding)
        db.execute("ALTER FUNCTION aep.custom_role_permissions_valid(text,jsonb) STABLE")
        before = read(db)
        with pytest.raises(ValueError):
            apply(db, binding)
        assert read(db) == before and not grants(db, keys)


def test_late_failure_rolls_back_function_and_constraint(database, monkeypatch):
    binding = database.bindings["application"]
    with database.connect() as db, db.transaction(force_rollback=True):
        archive(db, binding)
        before = read(db), audit_check(db)
        real = component._state

        def fault(*args):
            result = real(*args)
            if result[0]:
                raise RuntimeError("late failure")
            return result

        monkeypatch.setattr(component, "_state", fault)
        with pytest.raises(RuntimeError, match="late failure"):
            apply(db, binding)
        assert (read(db), audit_check(db)) == before and not grants(db, keys)


def audit_check(db):
    return db.execute("""SELECT oid,pg_get_constraintdef(oid),pg_get_expr(conbin,conrelid)
     FROM pg_constraint WHERE conrelid='aep.tenant_access_audit'::regclass
     AND conname='tenant_role_event_shape' AND convalidated AND conenforced""").fetchone()


def test_audit_delta_uses_previous_and_current_project_scopes(database):
    binding = database.bindings["application"]
    with database.connect() as db, db.transaction(force_rollback=True):
        archive(db, binding)
        apply(db, binding)
        # Evaluate the actual validated expression independently of the
        # role writer. The signed fixture separately exercises its trigger.
        check = sql.SQL("""SELECT {} FROM (SELECT 't'::text AS tenant_id,'e'::text AS event_id,
          NULL::text AS group_id, NULL::text AS user_id,%s::jsonb AS record,%s::jsonb AS metadata) AS event""").format(
            sql.SQL(audit_check(db)[2])
        )

        def accepted(before, after, changes, removed):
            event = dict(
                event_id="e",
                tenant_id="t",
                actor_id="a",
                operation="update_accessrole",
                outcome="succeeded",
                resource_id="r",
                revision=2,
                occurred_at="2026-12-01T10:20:00Z",
                changed_permissions=changes,
            )
            meta = dict(
                scope=dict(kind="tenant"),
                group_id=None,
                affected_user_id=None,
                authority_scope="tenant_role_definition",
                role_id="r",
                role_scope=after,
                previous_role_scope=before,
                previous_role_revision=1,
                removed_permissions=removed,
                previous_tenant_authorization_revision=1,
                tenant_authorization_revision=2,
            )
            return db.execute(check, (Jsonb(event), Jsonb(meta))).fetchone()[0]

        for key in keys:
            assert accepted("tenant", "project", [key], []) is True
            assert accepted("project", "tenant", [key], [key]) is True
            assert accepted("tenant", "tenant", [key], []) is False
            assert accepted("tenant", "project", [key], [key]) is False
            assert accepted("project", "tenant", [key], []) is False
            assert accepted("project", "project", [], [key]) is False
        assert accepted("project", "project", keys, [keys[0]]) is True
        assert accepted("project", "project", ["project.knowledge.other"], []) is False


def test_partial_role_and_audit_transition_is_never_repaired(database):
    binding = database.bindings["application"]
    with database.connect() as db, db.transaction(force_rollback=True):
        archive(db, binding)
        old = audit_check(db)
        apply(db, binding)
        changed = audit_check(db)
        assert changed[0] != old[0] and changed[1] != old[1]
        apply(db, binding)
        assert audit_check(db) == changed
        db.execute(
            sql.SQL("""ALTER TABLE aep.tenant_access_audit DROP CONSTRAINT tenant_role_event_shape,
          ADD CONSTRAINT tenant_role_event_shape {}""").format(sql.SQL(old[1]))
        )
        partial = (read(db), audit_check(db))
        with pytest.raises(ValueError, match="knowledge_role_predecessor"):
            apply(db, binding)
        assert (read(db), audit_check(db)) == partial


def test_installed_profile_is_never_accepted(database):
    binding = database.bindings["application"]
    with database.connect() as db, db.transaction(force_rollback=True):
        archive(db, binding)
        db.execute("CREATE TABLE aep.application_migration_checksums(version int)")
        before = (read(db), audit_check(db))
        with pytest.raises(ValueError, match="knowledge_role_predecessor"):
            apply(db, binding)
        assert (read(db), audit_check(db)) == before


def test_no_builtin_or_scope_expansion(monkeypatch):
    current = strict_json(component.capture_current_catalog())
    current["builtin_roles"][0]["permissions"].append(keys[0])
    monkeypatch.setattr(component, "capture_current_catalog", lambda: canonical_json(current))
    with pytest.raises(ValueError):
        component._vocabularies()
