"""TEN-01: independent local SQL, transaction-pool and authenticated API proof.

Fixture setup creates synthetic records and scoped principals before each trial.
The product owns migrations, RLS, pool/context management and every observed API
operation. Observer connections issue SELECT only. Fixture grants do not qualify
the role-assignment or provisioning lifecycle. No production or HA claim follows.
"""

from __future__ import annotations

import importlib.util
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Barrier

import psycopg
import pytest

from ai_support.db.pool import DomainPool
from ai_support.db.transaction import tenant_transaction

pytestmark = pytest.mark.local_network
TESTS = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


foundation = load("tenancy_foundation", TESTS / "fixtures/foundation.py")
storage = load("tenancy_storage", TESTS / "fixtures/domain_storage.py")
protocol_checks = load("tenancy_protocol", TESTS / "integration/test_foundation_oracle.py")


@pytest.fixture(scope="module")
def database():
    with foundation.DatabaseFixture() as value:
        yield value


@pytest.fixture(scope="module")
def pooled(database):
    with ExitStack() as stack:
        # Exercise valid dash-prefixed credentials during fixture setup only.
        # Restore randomness before any product test body starts.
        with pytest.MonkeyPatch.context() as patch:
            original = storage.secrets.token_urlsafe
            patch.setattr(storage.secrets, "token_urlsafe", lambda size: "-" + original(size))
            services = stack.enter_context(storage.DomainServices(database))
        pool = DomainPool(database.bindings["application"], services.pooled_urls["application"])
        pool.open()
        try:
            yield pool
        finally:
            pool.close()


@pytest.fixture(scope="module")
def records(database):
    """Pre-trial SQL data only; no claim about the project lifecycle API."""
    values = []
    for _tenant in range(2):
        tenant = "tenant-" + uuid.uuid4().hex
        with database.connect() as connection:
            connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (tenant,))
            connection.execute(
                "INSERT INTO aep.tenants VALUES (%s,%s,'Synthetic tenancy fixture',1)",
                (tenant, tenant),
            )
            for _project in range(2):
                project, record = "project-" + uuid.uuid4().hex, "model-" + uuid.uuid4().hex
                connection.execute(
                    "INSERT INTO aep.access_projects VALUES (%s,%s,'{}')", (tenant, project)
                )
                connection.execute("SELECT set_config('aep.project_id',%s,true)", (project,))
                connection.execute(
                    "INSERT INTO aep.model_connections VALUES (%s,%s,%s,'{}')",
                    (tenant, project, record),
                )
                values.append((tenant, project, record))
    return values


def scope(connection, row):
    return tenant_transaction(
        connection,
        tenant_id=row[0],
        principal_id="synthetic-sql-principal",
        application_project_id=row[1],
    )


def snapshot(database, records):
    return database.observe(
        "SELECT tenant_id,application_project_id,connection_id,record::text "
        "FROM aep.model_connections WHERE connection_id=ANY(%s::text[]) "
        "ORDER BY tenant_id,application_project_id,connection_id",
        ([row[2] for row in records],),
    )


def test_tenancy_actual_nonowner_forced_rls(database, pooled, record_property):
    with pooled.connection() as connection:
        identity = connection.execute(
            "SELECT current_user,rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone()
        assert identity == (database.bindings["application"]["runtime_role"], False, False)
        tables = connection.execute(
            "SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,r.rolname=current_user "
            "FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_roles r ON r.oid=c.relowner WHERE n.nspname='aep' "
            "AND c.relname IN ('access_projects','model_connections','project_provisioning_receipts')"
        ).fetchall()
        assert len(tables) == 3
        assert all(rls and forced and not owner for _name, rls, forced, owner in tables)
    assert database.identity["server_version"].startswith("18.6")
    record_property("tenancy_runtime", "PostgreSQL18.6/nonowner/FORCE-RLS/transaction-pool")


def test_tenancy_two_by_two_sql_read_write_denials(database, pooled, records):
    before = snapshot(database, records)
    for own in records:
        with pooled.connection() as connection, scope(connection, own):
            assert connection.execute(
                "SELECT connection_id FROM aep.model_connections"
            ).fetchall() == [(own[2],)]
            for foreign in (row for row in records if row != own):
                assert (
                    connection.execute(
                        "SELECT connection_id FROM aep.model_connections WHERE connection_id=%s",
                        (foreign[2],),
                    ).fetchall()
                    == []
                )
                assert (
                    connection.execute(
                        "UPDATE aep.model_connections SET record='{}' WHERE connection_id=%s",
                        (foreign[2],),
                    ).rowcount
                    == 0
                )
                assert (
                    connection.execute(
                        "DELETE FROM aep.model_connections WHERE connection_id=%s", (foreign[2],)
                    ).rowcount
                    == 0
                )
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    connection.execute(
                        "INSERT INTO aep.model_connections VALUES (%s,%s,%s,'{}') "
                        "ON CONFLICT (tenant_id,application_project_id,connection_id) "
                        "DO UPDATE SET record=EXCLUDED.record",
                        foreign,
                    )
            # Positive control: the runtime can write inside its exact owner.
            with connection.transaction():
                connection.execute(
                    "INSERT INTO aep.model_connections VALUES (%s,%s,%s,'{}')",
                    (own[0], own[1], "positive-" + own[2]),
                )
                assert (
                    connection.execute(
                        "DELETE FROM aep.model_connections WHERE connection_id=%s",
                        ("positive-" + own[2],),
                    ).rowcount
                    == 1
                )
    assert snapshot(database, records) == before


def test_tenancy_missing_context_denies_project_operations(database, pooled, records):
    before = snapshot(database, records)
    with pooled.connection() as connection:
        assert connection.execute(
            "SELECT nullif(current_setting('aep.tenant_id',true),''),"
            "nullif(current_setting('aep.project_id',true),'')"
        ).fetchone() == (None, None)
        assert (
            connection.execute("SELECT connection_id FROM aep.model_connections").fetchall() == []
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
            connection.execute(
                "INSERT INTO aep.model_connections VALUES (%s,%s,%s,'{}')",
                (records[0][0], records[0][1], "missing-context"),
            )
        with tenant_transaction(connection, tenant_id=records[0][0], principal_id="governance"):
            assert (
                connection.execute("SELECT connection_id FROM aep.model_connections").fetchall()
                == []
            )
            assert connection.execute("UPDATE aep.model_connections SET record='{}'").rowcount == 0
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                connection.execute(
                    "INSERT INTO aep.model_connections VALUES (%s,%s,%s,'{}')",
                    (records[0][0], records[0][1], "tenant-only-context"),
                )
    assert snapshot(database, records) == before


def test_tenancy_pooled_retry_and_nested_rollback(database, pooled, records):
    barrier = Barrier(2)

    class RetryTrial(Exception):
        pass

    def operation(own):
        for attempt in (1, 2):
            try:
                with pooled.connection() as connection, scope(connection, own):
                    assert connection.execute(
                        "SELECT connection_id FROM aep.model_connections"
                    ).fetchall() == [(own[2],)]
                    with (
                        pytest.raises(ValueError, match="Nested authority cannot change"),
                        scope(connection, records[2] if own == records[0] else records[0]),
                    ):
                        pytest.fail("Nested transaction changed authority")
                    connection.execute(
                        "UPDATE aep.model_connections SET record=jsonb_build_object('attempt',%s::int) "
                        "WHERE connection_id=%s",
                        (attempt, own[2]),
                    )
                    if attempt == 1:
                        barrier.wait(timeout=10)
                        raise RetryTrial()
                return own[2]
            except RetryTrial:
                # A fresh product transaction reapplies scope after rollback.
                continue
        raise AssertionError("Retry did not commit")

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert set(workers.map(operation, (records[0], records[2]))) == {
            records[0][2],
            records[2][2],
        }
    observed = snapshot(database, records)
    assert sum(row[3] == '{"attempt": 2}' for row in observed) == 2
    assert sum(row[3] == "{}" for row in observed) == 2
    for own in reversed(records):
        with pooled.connection() as connection:
            assert connection.execute(
                "SELECT nullif(current_setting('aep.tenant_id',true),''),"
                "nullif(current_setting('aep.project_id',true),'')"
            ).fetchone() == (None, None)
            with scope(connection, own):
                assert connection.execute(
                    "SELECT connection_id FROM aep.model_connections"
                ).fetchall() == [(own[2],)]


def test_tenancy_composite_foreign_key_rejects_foreign_owner(database, pooled, records):
    before = snapshot(database, records)
    own, foreign = records[0], records[2]
    # Deliberately supplied synthetic context makes RLS's WITH CHECK true;
    # the actual composite FK must independently reject the foreign project.
    with pooled.connection() as connection, scope(connection, (own[0], foreign[1], "unused")):
        for table, key in (
            ("model_connections", "connection_id"),
            ("project_provisioning_receipts", "receipt_id"),
        ):
            with pytest.raises(psycopg.errors.ForeignKeyViolation), connection.transaction():
                connection.execute(
                    psycopg.sql.SQL(
                        "INSERT INTO aep.{} (tenant_id,application_project_id,{},record) VALUES (%s,%s,%s,'{{}}')"
                    ).format(psycopg.sql.Identifier(table), psycopg.sql.Identifier(key)),
                    (own[0], foreign[1], "foreign-link-" + uuid.uuid4().hex),
                )
    assert snapshot(database, records) == before


def grant_models(protocol, project):
    """Pre-trial principal fixture, never role-assignment API proof."""
    group = "model-group-" + uuid.uuid4().hex
    with protocol.database.connect() as connection:
        connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
        connection.execute(
            "INSERT INTO aep.groups VALUES (%s,%s,'Model fixture',%s,1)",
            (protocol.tenant, group, project),
        )
        connection.execute(
            "INSERT INTO aep.group_memberships VALUES (%s,%s,%s,1)",
            (protocol.tenant, group, protocol.person),
        )
        connection.execute(
            "INSERT INTO aep.role_assignments VALUES (%s,%s,%s,'model-administrator',%s,1)",
            (protocol.tenant, "assignment-" + uuid.uuid4().hex, group, project),
        )


@contextmanager
def protocol_world(database, *, governance=False):
    with ExitStack() as stack:
        worlds = []
        for _ in range(2):
            protocol = stack.enter_context(foundation.ProtocolFixture(database))
            session = protocol_checks.authenticate(protocol)
            receipts = [protocol_checks.create_project(protocol, session)[1] for _ in range(2)]
            models = []
            for receipt in receipts:
                project = receipt["application_project_id"]
                grant_models(protocol, project)
                selected = protocol.client.get(
                    "/v1/session", params={"application_project_id": project}
                )
                assert selected.status_code == 200
                created = protocol.client.post(
                    f"/v1/tenants/{protocol.tenant}/projects/{project}/model-connections",
                    json={
                        "settings": {
                            "name": "Synthetic model",
                            "environment_id": "foundation-fixture",
                            "provider_profile_id": "fixture-unqualified-provider",
                            "provider_metadata": {
                                "kind": "self_hosted",
                                "locality": "fixture",
                                "budget_owner_ref": "fixture-budget",
                            },
                        }
                    },
                    headers=protocol.headers(selected.json()),
                )
                assert created.status_code == 201
                models.append(created.json())
            worlds.append((protocol, session, receipts, models))
        if governance:
            protocol = worlds[0][0]
            with database.connect() as connection:
                connection.execute("SELECT set_config('aep.tenant_id',%s,true)", (protocol.tenant,))
                connection.execute(
                    "DELETE FROM aep.role_assignments WHERE application_project_id IS NOT NULL"
                )
                connection.execute(
                    "UPDATE aep.role_assignments SET role_id='tenant-administrator' WHERE application_project_id IS NULL"
                )
                connection.execute(
                    "UPDATE aep.tenants SET authorization_revision=authorization_revision+1"
                )
        # All fixture custody and permission setup ends before yielding the trial.
        yield worlds


def test_tenancy_api_collections_and_stored_owner_routes(database):
    with protocol_world(database) as worlds:
        left, session, receipts, models = worlds[0]
        right, _, foreign_receipts, foreign_models = worlds[1]
        own_ids = {row["application_project_id"] for row in receipts}
        projects = left.client.get(f"/v1/tenants/{left.tenant}/projects")
        assert projects.status_code == 200
        assert {row["application_project_id"] for row in projects.json()["items"]} == own_ids
        for receipt, model in zip(receipts, models, strict=True):
            project = receipt["application_project_id"]
            base = f"/v1/tenants/{left.tenant}/projects/{project}"
            assert left.client.get(base).json()["application_project_id"] == project
            assert (
                left.client.get(base + "/provisioning/" + receipt["receipt_id"]).json() == receipt
            )
            found = left.client.get(base + "/model-connections/" + model["connection_id"])
            assert found.status_code == 200 and found.json() == model
            foreign = foreign_models[0]
            assert (
                left.client.get(base + "/model-connections/" + foreign["connection_id"]).status_code
                == 404
            )
        p1, p2 = [row["application_project_id"] for row in receipts]
        base2 = f"/v1/tenants/{left.tenant}/projects/{p2}"
        for suffix in (
            "/model-connections/" + models[0]["connection_id"],
            "/provisioning/" + receipts[0]["receipt_id"],
        ):
            rejected = left.client.get(base2 + suffix)
            assert rejected.status_code == 404
            assert rejected.json()["code"] == "not_found"
        assert left.client.get(f"/v1/tenants/{right.tenant}/projects").status_code == 404
        assert (
            left.client.get(
                f"/v1/tenants/{left.tenant}/projects/{foreign_receipts[0]['application_project_id']}"
            ).status_code
            == 404
        )
        before = protocol_checks.mutation_snapshot(left)
        rejected = left.client.post(
            f"/v1/tenants/{right.tenant}/projects",
            json={"display_name": "Foreign"},
            headers=left.headers(session),
        )
        assert rejected.status_code == 404 and protocol_checks.mutation_snapshot(left) == before
        forged = left.client.post(
            f"/v1/tenants/{left.tenant}/projects",
            json={"display_name": "Forged", "application_project_id": p1},
            headers=left.headers(session),
        )
        assert forged.status_code == 422 and protocol_checks.mutation_snapshot(left) == before
        _, created = protocol_checks.create_project(left, session, name="Owned trial project")
        assert database.observe(
            "SELECT tenant_id FROM aep.access_projects WHERE application_project_id=%s",
            (created["application_project_id"],),
        ) == [(left.tenant,)]


def test_tenancy_governance_metadata_never_inherits_content(database):
    with protocol_world(database, governance=True) as worlds:
        protocol, _, receipts, models = worlds[0]
        listed = protocol.client.get(f"/v1/tenants/{protocol.tenant}/projects")
        assert listed.status_code == 200 and len(listed.json()["items"]) == 2
        before = snapshot(
            database,
            [
                (protocol.tenant, row["application_project_id"], model["connection_id"])
                for row, model in zip(receipts, models, strict=True)
            ],
        )
        for receipt, model in zip(receipts, models, strict=True):
            project = receipt["application_project_id"]
            base = f"/v1/tenants/{protocol.tenant}/projects/{project}"
            assert protocol.client.get(base).status_code == 200
            selected = protocol.client.get(
                "/v1/session", params={"application_project_id": project}
            )
            assert selected.status_code == 200
            session = selected.json()
            assert "tenant.projects.manage" in session["governance_permissions"]
            assert session["project_permissions"]["permissions"] == []
            assert protocol.client.get(base + "/model-connections").status_code == 403
            assert (
                protocol.client.get(
                    base + "/model-connections/" + model["connection_id"]
                ).status_code
                == 403
            )
            denied = protocol.client.post(
                base + "/model-connections/" + model["connection_id"] + "/revisions",
                json={"expected_revision": model["revision"], "settings": model["settings"]},
                headers=protocol.headers(session),
            )
            assert denied.status_code == 403
        assert (
            snapshot(
                database,
                [
                    (protocol.tenant, row["application_project_id"], model["connection_id"])
                    for row, model in zip(receipts, models, strict=True)
                ],
            )
            == before
        )
