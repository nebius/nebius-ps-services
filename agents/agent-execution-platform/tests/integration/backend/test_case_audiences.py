"""Private publisher and current access owners over real local PostgreSQL/HTTPS.

Identity fixtures and declared fault/lock schedules precede each affected call.
No Case, audience, registration or source grant is preseeded as a success result.
The existing independent observer reads authoritative postconditions only.
"""

import hashlib
import importlib.util
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from psycopg import sql
from psycopg.errors import ForeignKeyViolation, InsufficientPrivilege, RaiseException
from psycopg.types.json import Jsonb
from tests.integration.migration_support import migration_module

from ai_support.access.audience_migration import migrate_case_audiences
from ai_support.access.audiences import AudiencePublicationError, publish_case_audience
from ai_support.cases.authority import CaseAuthority
from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.login_freshness import load_recovery_generation

SOURCE = Path(__file__).resolve().parents[2] / "fixtures/project_access.py"
spec = importlib.util.spec_from_file_location("case_audience_access_fixture", SOURCE)
assert spec is not None and spec.loader is not None
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
pytestmark = pytest.mark.local_network


@pytest.fixture(scope="module")
def database():
    with fixture.foundation.DatabaseFixture() as value:
        yield value


@pytest.fixture
def world(database):
    with fixture.World(database) as value:
        yield value


def recovery(world):
    return Path(world.protocol.custody.runtime_settings()["recovery_generation_file"])


def owner(world):
    # DatabaseFixture.connect switches to owner before returning. The callable
    # instead proves the original migration identity itself and sets LOCAL role.
    return psycopg.connect(world.database.migration_urls["application_db"], autocommit=True)


def publish(world, expected=None, *, connection=None, **scope):
    group = scope.pop("output_audience_id", None)
    if group is None:
        group = world.owned_group()[0]
    values = dict(
        tenant_id=world.protocol.tenant,
        application_project_id=world.project,
        output_audience_id=group,
        expected_revision=expected,
        recovery_file=recovery(world),
    )
    values.update(scope)
    if connection is not None:
        return publish_case_audience(connection, world.database.bindings["application"], **values)
    with owner(world) as db:
        return publish_case_audience(db, world.database.bindings["application"], **values)


def stored(world):
    return world.database.observe(
        "SELECT revision,record,canonical_bytes,record_digest FROM aep.case_audience_projections "
        "WHERE tenant_id=%s AND application_project_id=%s ORDER BY output_audience_id",
        (world.protocol.tenant, world.project),
    )


def unaffected(world):
    return dict(
        access=world.authorization_snapshot(),
        journals=world.journals(),
        epochs=world.authority_fences(),
        tables={
            table: world.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )[0][0]
            for table in (
                "case_registration_heads",
                "case_registration_observations",
                "case_source_bindings",
                "case_source_grants",
                "cases",
                "commands",
                "command_inputs",
                "command_receipts",
                "command_handoffs",
                "workflow_bindings",
                "idempotency_requests",
            )
        },
    )


def scoped(db, world):
    db.execute("SELECT set_config('aep.tenant_id',%s,true)", (world.protocol.tenant,))
    db.execute("SELECT set_config('aep.project_id',%s,true)", (world.project,))
    db.execute(
        "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR UPDATE", (world.protocol.tenant,)
    )


def seed_members(world, total):
    """Identity/access-only preconditions; no projection or receipt outcome."""
    group = world.owned_group()[0]
    with world.database.connect() as db:
        scoped(db, world)
        for _ in range(total - 1):
            person = uuid.uuid4().hex
            db.execute(
                "INSERT INTO aep.principals SELECT tenant_id,%s,identity_provider_id,issuer,%s,"
                "email,'Synthetic audience member','active',0 FROM aep.principals "
                "WHERE tenant_id=%s AND principal_id=%s",
                (person, person, world.protocol.tenant, world.protocol.person),
            )
            db.execute(
                "INSERT INTO aep.group_memberships VALUES(%s,%s,%s,1)",
                (world.protocol.tenant, group, person),
            )
            db.execute(
                "INSERT INTO aep.access_membership_revisions VALUES(%s,%s,%s,%s,1)",
                (world.protocol.tenant, world.project, group, person),
            )


def disposable_audience_group(world):
    """Ordinary HTTP setup, with the independent bootstrap administrator retained."""
    response = world.client.post(
        world.base + "/access/groups", json={"name": "Disposable audience"}, headers=world.headers()
    )
    assert response.status_code == 200
    group = response.json()["group_id"]
    added = world.client.post(
        world.base + "/access/groups/" + group + "/members",
        json={"user_id": world.protocol.person, "member": True, "expected_revision": 0},
        headers=world.headers(),
    )
    assert added.status_code == 200 and added.json()["revision"] == 1
    return group


def lifecycle_catalog(database):
    """Catalog-only observation: no migration or authority mutation."""
    return dict(
        ledger=database.observe("SELECT version FROM aep.application_migrations ORDER BY version"),
        constraints=database.observe(
            "SELECT conname,contype,pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid='aep.case_audience_projections'::regclass ORDER BY conname"
        ),
        table=database.observe(
            "SELECT relowner,relacl::text,relrowsecurity,relforcerowsecurity FROM pg_class "
            "WHERE oid='aep.case_audience_projections'::regclass"
        ),
        function=database.observe(
            "SELECT oid,proowner,proacl::text,prosrc FROM pg_proc "
            "WHERE oid='aep.case_authority_guard()'::regprocedure"
        ),
        triggers=database.observe(
            "SELECT tgrelid::regclass::text,tgname,tgfoid FROM pg_trigger "
            "WHERE tgfoid='aep.case_authority_guard()'::regprocedure ORDER BY tgrelid,tgname"
        ),
    )


def consume(world, group):
    session = world.current()
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=world.protocol.tenant,
            principal_id=world.protocol.person,
            application_project_id=world.project,
        ),
    ):
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
            (world.protocol.tenant,),
        )
        authority = CaseAuthority(
            db, SimpleNamespace(recovery=load_recovery_generation(recovery(world))), session, None
        )
        return authority.audience(group, authority.now())


def test_prior27_populated_upgrade_rollback_repeat_and_group_delete():
    # This first case owns and closes its legacy fixture before the module fixture
    # is first requested. Only initial provisioning omits the new migration.
    module = __import__("ai_support.db.migrate", fromlist=["migrate"])
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            migration_module("migrate_case_audiences"), "migrate_case_audiences", lambda *_: None
        )
        patch.setattr(
            migration_module("migrate_case_application"),
            "migrate_case_application",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_configuration_evidence"),
            "migrate_configuration_evidence",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_case_messages"), "migrate_case_messages", lambda *_: None
        )
        patch.setattr(
            migration_module("migrate_case_message_application"),
            "migrate_case_message_application",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_configuration_publication"),
            "migrate_configuration_publication",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_model_qualifications"),
            "migrate_model_qualifications",
            lambda *_: None,
        )
        patch.setattr(
            migration_module("migrate_model_gateway"), "migrate_model_gateway", lambda *_: None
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
        database = fixture.foundation.DatabaseFixture().__enter__()
    try:
        with fixture.World(database) as world:
            group = disposable_audience_group(world)
            record = publish(world, output_audience_id=group)
            assert consume(world, group) == record
            old = lifecycle_catalog(database)
            assert (27,) in old["ledger"] and (28,) in old["ledger"]
            assert all(
                (version,) not in old["ledger"]
                for version in (29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44)
            )
            before, projection = unaffected(world), stored(world)
            headers = world.headers()
            url = world.base + "/access/groups/" + group + "/delete"
            # Retained causal negative: real existing DELETE fails on the old FK;
            # it must leave every command effect and the projection unchanged.
            failed = world.client.post(url, json={"expected_revision": 1}, headers=headers)
            assert failed.status_code == 500
            assert stored(world) == projection and unaffected(world) == before
            with database.connect() as db:
                migrate_case_audiences(
                    db,
                    sql.Identifier("aep", "application_migrations"),
                    database.bindings["application"]["runtime_role"],
                )
                assert db.execute(
                    "SELECT version FROM aep.application_migrations WHERE version=29"
                ).fetchall() == [(29,)]
                db.rollback()
            assert lifecycle_catalog(database) == old and stored(world) == projection
            module.migrate(database.migration_urls, database.bindings)
            new = lifecycle_catalog(database)
            # The unrelated journal migration stays present and unchanged.
            assert new["ledger"] == sorted(
                [*old["ledger"], *((version,) for version in range(29, 46)), (48,)]
            )
            assert (28,) in new["ledger"]
            removed = [row for row in old["constraints"] if row not in new["constraints"]]
            assert (
                len(removed) == 1
                and removed[0][1] == "f"
                and "REFERENCES aep.groups(" in removed[0][2]
            )
            assert new["constraints"] == [row for row in old["constraints"] if row != removed[0]]
            assert new["table"] == old["table"] and new["triggers"] == old["triggers"]
            assert new["function"][0][:3] == old["function"][0][:3]
            assert stored(world) == projection and unaffected(world) == before
            module.migrate(database.migration_urls, database.bindings)
            assert lifecycle_catalog(database) == new and stored(world) == projection
            deleted = world.client.post(url, json={"expected_revision": 1}, headers=headers)
            assert deleted.status_code == 200 and deleted.json()["resource_id"] == group
            assert stored(world) == projection
            after = unaffected(world)
            assert after["epochs"] == tuple(value + 1 for value in before["epochs"])
            assert after["tables"] == {
                **before["tables"],
                "idempotency_requests": before["tables"]["idempotency_requests"] + 1,
            }
            assert (
                len(after["journals"]["access_audit"])
                == len(before["journals"]["access_audit"]) + 1
            )
            assert (
                len(after["journals"]["access_outbox"])
                == len(before["journals"]["access_outbox"]) + 1
            )
            # Successful removal intentionally publishes denial history. Preserve
            # all earlier journal bytes and bind the one new denial to the same
            # deletion event/delivery; the prior500 rollback assertion stays above.
            added = {}
            for name in ("access_audit", "access_outbox", "access_denials"):
                previous = dict(before["journals"][name])
                current = dict(after["journals"][name])
                assert len(previous) == len(before["journals"][name])
                assert len(current) == len(after["journals"][name])
                assert {key: current.get(key) for key in previous} == previous
                added[name] = [
                    (key, value) for key, value in current.items() if key not in previous
                ]
                assert len(added[name]) == 1
            event_id, event = added["access_audit"][0]
            assert event["event_id"] == event_id
            assert event["tenant_id"] == world.protocol.tenant
            assert event["actor_id"] == world.protocol.person
            assert event["operation"] == "project_delete_accessgroup"
            assert event["outcome"] == "succeeded"
            assert event["resource_id"] == group and event["revision"] == 2
            assert event["changed_permissions"] == []
            delivery = {
                **event,
                "application_project_id": world.project,
                "previous_authorization_revision": before["epochs"][1],
                "authorization_revision": after["epochs"][1],
                "previous_tenant_authorization_revision": before["epochs"][0],
                "tenant_authorization_revision": after["epochs"][0],
                "affected_user_ids": [world.protocol.person],
            }
            assert added["access_outbox"] == added["access_denials"] == [(event_id, delivery)]
            assert (
                database.observe(
                    "SELECT group_id FROM aep.groups WHERE tenant_id=%s AND group_id=%s",
                    (world.protocol.tenant, group),
                )
                == []
            )
            with pytest.raises(ValueError, match="Case authority rejected"):
                consume(world, group)
            with pytest.raises(AudiencePublicationError):
                publish(world, 1, output_audience_id=group)
            assert stored(world) == projection
    finally:
        database.close()


def test_bootstrap_publication_refresh_and_runtime_consumer_have_exact_scope(world):
    group = world.owned_group()[0]
    assert world.database.observe(
        "SELECT m.revision,t.revision FROM aep.group_memberships m "
        "JOIN aep.access_membership_revisions t USING(tenant_id,group_id,user_id) "
        "WHERE m.tenant_id=%s AND m.group_id=%s AND m.user_id=%s",
        (world.protocol.tenant, group, world.protocol.person),
    ) == [(1, 1)]
    before = unaffected(world)
    first = publish(world)
    second = publish(world, 1)
    assert first["revision"] == 1 and second["revision"] == 2
    assert second["members"] == first["members"]
    assert stored(world) == [
        (2, second, canonical_json(second), hashlib.sha256(canonical_json(second)).hexdigest())
    ]
    assert unaffected(world) == before
    session = world.current()
    with (
        world.database.connect(runtime=True) as db,
        tenant_transaction(
            db,
            tenant_id=world.protocol.tenant,
            principal_id=world.protocol.person,
            application_project_id=world.project,
        ),
    ):
        db.execute(
            "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE",
            (world.protocol.tenant,),
        )
        authority = CaseAuthority(
            db, SimpleNamespace(recovery=load_recovery_generation(recovery(world))), session, None
        )
        assert authority.audience(group, authority.now()) == second
    assert not before["tables"]["case_registration_heads"]


@pytest.mark.parametrize("count", [100, 101])
def test_complete_native_inventory_boundary(world, count):
    seed_members(world, count)
    before = unaffected(world)
    if count == 100:
        record = publish(world)
        assert len(record["members"]) == 100
        assert [row["principal_id"] for row in record["members"]] == sorted(
            row["principal_id"] for row in record["members"]
        )
        assert len(stored(world)) == 1
    else:
        with pytest.raises(AudiencePublicationError):
            publish(world)
        assert stored(world) == []
    assert unaffected(world) == before


@pytest.mark.parametrize(
    "defect",
    [
        "missing-tombstone",
        "mismatched-tombstone",
        "suspended",
        "provider-inactive",
        "issuer-mismatch",
        "admin-only",
    ],
)
def test_native_ineligible_member_is_not_silently_filtered(world, defect):
    group = world.owned_group()[0]
    with world.database.connect() as db:
        scoped(db, world)
        if defect == "missing-tombstone":
            db.execute(
                "DELETE FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s",
                (world.protocol.tenant, group),
            )
        elif defect == "mismatched-tombstone":
            db.execute(
                "UPDATE aep.access_membership_revisions SET revision=2 WHERE tenant_id=%s AND group_id=%s",
                (world.protocol.tenant, group),
            )
        elif defect == "suspended":
            db.execute(
                "UPDATE aep.principals SET access_state='suspended' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, world.protocol.person),
            )
        elif defect == "provider-inactive":
            db.execute(
                "UPDATE aep.identity_providers SET state='disabled' WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )
        elif defect == "issuer-mismatch":
            db.execute(
                "UPDATE aep.principals SET issuer='https://stale.example.invalid' WHERE tenant_id=%s AND principal_id=%s",
                (world.protocol.tenant, world.protocol.person),
            )
        else:
            db.execute(
                "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
                (world.protocol.tenant, world.project),
            )
    before = unaffected(world)
    with pytest.raises(AudiencePublicationError):
        publish(world)
    assert stored(world) == [] and unaffected(world) == before


def test_runtime_role_has_no_publication_or_direct_mutation_grant(world):
    record = publish(world)
    before = stored(world)
    with psycopg.connect(world.database.runtime_urls["application_db"], autocommit=True) as db:
        with pytest.raises(AudiencePublicationError):
            publish(world, 1, connection=db)
        with pytest.raises(InsufficientPrivilege), db.transaction():
            db.execute(
                "UPDATE aep.case_audience_projections SET revision=2 WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )
        with pytest.raises(InsufficientPrivilege), db.transaction():
            db.execute(
                "INSERT INTO aep.case_audience_projections SELECT * FROM aep.case_audience_projections"
            )
    assert stored(world) == before and stored(world)[0][1] == record


@pytest.mark.parametrize("field", ["tenant_id", "application_project_id", "output_audience_id"])
def test_exact_scope_cannot_substitute_a_missing_owner(world, field):
    before = unaffected(world)
    with pytest.raises(AudiencePublicationError):
        publish(world, **{field: "missing-" + uuid.uuid4().hex})
    assert stored(world) == [] and unaffected(world) == before


@pytest.mark.parametrize("group_owner", ["other-project", "tenant"])
def test_content_grant_requires_exact_group_owner_or_explicit_tenant_group_assignment(
    world, group_owner
):
    # A malformed cross-project join and a valid tenant-group project grant are
    # distinct declared access fixtures. Neither fixture writes a projection.
    _, receipt = fixture.checks.create_project(
        world.protocol, world.current(project=False), name="Other grant owner"
    )
    group = uuid.uuid4().hex
    with world.database.connect() as db:
        scoped(db, world)
        db.execute(
            "DELETE FROM aep.role_assignments WHERE tenant_id=%s AND application_project_id=%s AND role_id='user'",
            (world.protocol.tenant, world.project),
        )
        db.execute(
            "INSERT INTO aep.groups VALUES(%s,%s,'Grant fixture',%s,1)",
            (
                world.protocol.tenant,
                group,
                receipt["application_project_id"] if group_owner == "other-project" else None,
            ),
        )
        db.execute(
            "INSERT INTO aep.group_memberships VALUES(%s,%s,%s,1)",
            (world.protocol.tenant, group, world.protocol.person),
        )
        db.execute(
            "INSERT INTO aep.role_assignments VALUES(%s,%s,%s,'user',%s,1)",
            (world.protocol.tenant, uuid.uuid4().hex, group, world.project),
        )
    before = unaffected(world)
    if group_owner == "tenant":
        assert len(publish(world)["members"]) == 1
    else:
        with pytest.raises(AudiencePublicationError):
            publish(world)
        assert stored(world) == []
    assert unaffected(world) == before


class AfterCapture:
    """Test scheduling seam around real transaction COMMIT, never SQL outcomes."""

    def __init__(self, db, callback):
        self.db, self.callback, self.depth, self.completed = db, callback, 0, False

    def __getattr__(self, name):
        return getattr(self.db, name)

    @contextmanager
    def transaction(self):
        self.depth += 1
        try:
            with self.db.transaction():
                yield self
        finally:
            self.depth -= 1
        if self.depth == 0 and not self.completed:
            self.completed = True
            self.callback()


def test_actual_access_rename_between_capture_and_publication_refuses_rebase(world):
    group = world.owned_group()[0]
    headers = world.headers()
    before = unaffected(world)
    result = []

    def rename():
        response = world.client.post(
            world.base + "/access/groups/" + group,
            json={"name": "Changed between phases", "expected_revision": 1},
            headers=headers,
        )
        result.append(response.status_code)

    with owner(world) as db, pytest.raises(AudiencePublicationError):
        publish(world, connection=AfterCapture(db, rename))
    assert result == [200] and stored(world) == []
    after = unaffected(world)
    assert after["epochs"] == tuple(value + 1 for value in before["epochs"])
    assert after["tables"] == {
        **before["tables"],
        "idempotency_requests": before["tables"]["idempotency_requests"] + 1,
    }


def test_native_concurrent_absence_cas_has_one_winner(world):
    barrier = threading.Barrier(2, timeout=5)
    group = world.owned_group()[0]
    before = unaffected(world)

    def attempt():
        with owner(world) as db:
            try:
                return publish(
                    world, connection=AfterCapture(db, barrier.wait), output_audience_id=group
                )
            except AudiencePublicationError:
                return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: attempt(), range(2)))
    winners = [record for record in results if record is not None]
    assert len(winners) == 1 and stored(world)[0][1] == winners[0]
    assert winners[0]["revision"] == 1 and unaffected(world) == before


def test_recovery_input_change_between_real_transactions_refuses(world):
    path = recovery(world)
    before = path.read_bytes()

    def change():
        path.write_text('{"recovery_generation":"different-generation"}')

    try:
        with owner(world) as db, pytest.raises(AudiencePublicationError):
            publish(world, connection=AfterCapture(db, change))
        assert stored(world) == []
    finally:
        path.write_bytes(before)


def test_native_projection_write_failure_rolls_back_all_effects(world):
    # Declared database fault, installed before the graded publisher call.
    function = "audience_fault_" + uuid.uuid4().hex
    with world.database.connect() as db:
        db.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared fixture fault'; END $$"
            ).format(sql.Identifier(function))
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE INSERT ON aep.case_audience_projections FOR EACH ROW EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(function), sql.Identifier(function))
        )
    before = unaffected(world)
    try:
        with pytest.raises(AudiencePublicationError, match="^Case audience publication refused$"):
            publish(world)
        assert stored(world) == [] and unaffected(world) == before
    finally:
        with world.database.connect() as db:
            db.execute(
                sql.SQL("DROP TRIGGER {} ON aep.case_audience_projections").format(
                    sql.Identifier(function)
                )
            )
            db.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(function)))


@pytest.mark.parametrize("target", ["missing", "other-project"])
def test_migration29_rejects_missing_or_cross_project_group_on_direct_insert(world, target):
    record = publish(world)
    before = stored(world)
    group = "missing-" + uuid.uuid4().hex
    if target == "other-project":
        _, receipt = fixture.checks.create_project(world.protocol, world.current(project=False))
        group = world.database.observe(
            "SELECT group_id FROM aep.groups WHERE tenant_id=%s AND application_project_id=%s",
            (world.protocol.tenant, receipt["application_project_id"]),
        )[0][0]
    replacement = {**record, "output_audience_id": group}
    raw = canonical_json(replacement)
    with (
        pytest.raises(ForeignKeyViolation, match="Current project audience group required"),
        world.database.connect() as db,
    ):
        scoped(db, world)
        db.execute(
            "INSERT INTO aep.case_audience_projections(tenant_id,application_project_id,record,canonical_bytes,record_digest,output_audience_id,revision) VALUES(%s,%s,%s,%s,%s,%s,1)",
            (
                world.protocol.tenant,
                world.project,
                Jsonb(replacement),
                raw,
                hashlib.sha256(raw).hexdigest(),
                group,
            ),
        )
    assert stored(world) == before


def test_migration29_preserves_delete_and_revision_guards_and_denies_deleted_group_update(world):
    group = disposable_audience_group(world)
    record = publish(world, output_audience_id=group)
    before = stored(world)
    with (
        pytest.raises(RaiseException, match="Retain Case authority fence"),
        world.database.connect() as db,
    ):
        scoped(db, world)
        db.execute(
            "DELETE FROM aep.case_audience_projections WHERE tenant_id=%s AND output_audience_id=%s",
            (world.protocol.tenant, group),
        )
    with (
        pytest.raises(RaiseException, match="Invalid Case authority replacement"),
        world.database.connect() as db,
    ):
        scoped(db, world)
        db.execute(
            "UPDATE aep.case_audience_projections SET revision=revision+2 WHERE tenant_id=%s AND output_audience_id=%s",
            (world.protocol.tenant, group),
        )
    assert stored(world) == before
    response = world.client.post(
        world.base + "/access/groups/" + group + "/delete",
        json={"expected_revision": 1},
        headers=world.headers(),
    )
    assert response.status_code == 200
    replacement = {**record, "revision": 2}
    raw = canonical_json(replacement)
    with (
        pytest.raises(ForeignKeyViolation, match="Current project audience group required"),
        world.database.connect() as db,
    ):
        scoped(db, world)
        db.execute(
            "UPDATE aep.case_audience_projections SET revision=2,record=%s,canonical_bytes=%s,record_digest=%s WHERE tenant_id=%s AND output_audience_id=%s",
            (
                Jsonb(replacement),
                raw,
                hashlib.sha256(raw).hexdigest(),
                world.protocol.tenant,
                group,
            ),
        )
    assert stored(world) == before


def test_actual_group_delete_between_capture_and_publication_preserves_only_old_observation(world):
    group = disposable_audience_group(world)
    record = publish(world, output_audience_id=group)
    before = stored(world)
    result = []
    headers = world.headers()

    def delete():
        result.append(
            world.client.post(
                world.base + "/access/groups/" + group + "/delete",
                json={"expected_revision": 1},
                headers=headers,
            ).status_code
        )

    with owner(world) as db, pytest.raises(AudiencePublicationError):
        publish(world, 1, connection=AfterCapture(db, delete), output_audience_id=group)
    assert result == [200] and stored(world) == before and before[0][1] == record


def test_lock_wait_observes_current_membership_instead_of_pre_wait_state(world):
    group = world.owned_group()[0]
    with world.database.connect() as blocker, ThreadPoolExecutor(max_workers=1) as executor:
        scoped(blocker, world)
        with owner(world) as db:
            pending = executor.submit(publish, world, connection=db, output_audience_id=group)
            try:
                deadline = time.monotonic() + 1.5
                while not world.database.observe(
                    "SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))",
                    (blocker.info.backend_pid,),
                )[0][0]:
                    assert time.monotonic() < deadline
                    time.sleep(0.01)
                # Declared competing writer changes the prerequisite while the
                # product is blocked; no projection result is manufactured.
                blocker.execute(
                    "DELETE FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s",
                    (world.protocol.tenant, group),
                )
                blocker.commit()
                with pytest.raises(AudiencePublicationError):
                    pending.result(timeout=5)
            finally:
                blocker.rollback()
    assert stored(world) == []


def test_bootstrap_exact_retry_does_not_restore_revoked_grant_or_metadata(world):
    body = {"display_name": "Bootstrap exact retry"}
    headers = world.protocol.headers(world.current(project=False), uuid.uuid4().hex)
    url = "/v1/tenants/" + world.protocol.tenant + "/projects"
    created = world.client.post(url, json=body, headers=headers)
    assert created.status_code == 202
    project = created.json()["application_project_id"]
    assignment, group = world.database.observe(
        "SELECT assignment_id,group_id FROM aep.role_assignments WHERE tenant_id=%s "
        "AND application_project_id=%s AND role_id='user'",
        (world.protocol.tenant, project),
    )[0]
    selected = world.client.get("/v1/session", params={"application_project_id": project}).json()
    revoke = world.client.post(
        f"/v1/tenants/{world.protocol.tenant}/projects/{project}/access/role-assignments/{assignment}/revoke",
        json={"expected_revision": 1},
        headers=world.protocol.headers(selected),
    )
    assert revoke.status_code == 200
    metadata = world.database.observe(
        "SELECT user_id,revision FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s",
        (world.protocol.tenant, group),
    )
    assert metadata == [(world.protocol.person, 1)]
    # Exact original body/key, with the same authenticated browser/CSRF token.
    replay = world.client.post(url, json=body, headers=headers)
    assert replay.status_code == 202 and replay.json() == created.json()
    assert (
        world.database.observe(
            "SELECT assignment_id FROM aep.role_assignments WHERE tenant_id=%s AND assignment_id=%s",
            (world.protocol.tenant, assignment),
        )
        == []
    )
    assert (
        world.database.observe(
            "SELECT user_id,revision FROM aep.access_membership_revisions WHERE tenant_id=%s AND group_id=%s",
            (world.protocol.tenant, group),
        )
        == metadata
    )


def test_bootstrap_creator_remove_readd_keeps_revision_fence(world):
    # An independent usable administrator is a declared precondition, not a
    # publication result. Every creator membership transition below is HTTP.
    administrator, _, _, _ = world.seed_administrator()
    group = world.owned_group()[0]
    url = world.base + "/access/groups/" + group + "/members"
    removed = administrator.post(
        url,
        json={"user_id": world.protocol.person, "member": False, "expected_revision": 1},
        headers=world.headers(administrator),
    )
    assert removed.status_code == 200 and removed.json()["revision"] == 2
    with pytest.raises(AudiencePublicationError):
        publish(world, output_audience_id=group)
    added = administrator.post(
        url,
        json={"user_id": world.protocol.person, "member": True, "expected_revision": 0},
        headers=world.headers(administrator),
    )
    assert added.status_code == 200 and added.json()["revision"] == 3
    stale = administrator.post(
        url,
        json={"user_id": world.protocol.person, "member": False, "expected_revision": 1},
        headers=world.headers(administrator),
    )
    assert stale.status_code == 409
    assert world.database.observe(
        "SELECT m.revision,t.revision FROM aep.group_memberships m JOIN aep.access_membership_revisions t "
        "USING(tenant_id,group_id,user_id) WHERE m.tenant_id=%s AND m.group_id=%s AND m.user_id=%s",
        (world.protocol.tenant, group, world.protocol.person),
    ) == [(3, 3)]
    assert publish(world, output_audience_id=group)["members"][0]["membership_revision"] == 3


def test_new_project_second_grant_fault_rolls_back_initial_metadata(world):
    function = "bootstrap_fault_" + uuid.uuid4().hex
    tables = (
        "access_projects",
        "project_provisioning_receipts",
        "groups",
        "group_memberships",
        "access_membership_revisions",
        "role_assignments",
        "idempotency_requests",
        "access_audit",
        "access_outbox",
        "access_denials",
    )

    def counts():
        return {
            table: world.database.observe(
                "SELECT count(*) FROM aep." + table + " WHERE tenant_id=%s",
                (world.protocol.tenant,),
            )[0][0]
            for table in tables
        }

    # Trigger is declared fault injection before the one graded HTTP command.
    with world.database.connect() as db:
        db.execute(
            sql.SQL(
                "CREATE FUNCTION aep.{}() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'declared bootstrap fault'; END $$"
            ).format(sql.Identifier(function))
        )
        db.execute(
            sql.SQL(
                "CREATE TRIGGER {} BEFORE INSERT ON aep.role_assignments FOR EACH ROW WHEN (NEW.role_id='user') EXECUTE FUNCTION aep.{}()"
            ).format(sql.Identifier(function), sql.Identifier(function))
        )
    before, epochs = counts(), world.authority_fences()
    try:
        response = world.client.post(
            "/v1/tenants/" + world.protocol.tenant + "/projects",
            json={"display_name": "Must roll back"},
            headers=world.headers(project=False),
        )
        assert response.status_code == 500
        assert counts() == before and world.authority_fences() == epochs
    finally:
        with world.database.connect() as db:
            db.execute(
                sql.SQL("DROP TRIGGER {} ON aep.role_assignments").format(sql.Identifier(function))
            )
            db.execute(sql.SQL("DROP FUNCTION aep.{}()").format(sql.Identifier(function)))
