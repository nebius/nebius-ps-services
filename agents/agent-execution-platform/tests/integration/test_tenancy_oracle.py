"""TEN-01: independent local SQL, transaction-pool and authenticated API proof.

Fixture setup creates synthetic records and scoped principals before each trial.
The product owns migrations, RLS, pool/context management and every observed API
operation. Observer connections issue SELECT only. Fixture grants do not qualify
the role-assignment or provisioning lifecycle. No production or HA claim follows.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Barrier

import psycopg
import pytest
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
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
                insert_model_revision(connection, (tenant, project, record))
                insert_model_head(connection, (tenant, project, record))
                values.append((tenant, project, record))
    return values


def scope(connection, row):
    return tenant_transaction(
        connection,
        tenant_id=row[0],
        principal_id="synthetic-sql-principal",
        application_project_id=row[1],
    )


def insert_model_revision(connection, row):
    settings = {
        "name": "Synthetic tenancy model",
        "environment_id": "fixture-environment",
        "provider_profile_id": "fixture-unqualified",
        "provider_metadata": {
            "kind": "self_hosted",
            "locality": "fixture",
            "budget_owner_ref": "fixture-budget",
        },
    }
    connection.execute(
        "INSERT INTO aep.model_connection_revisions "
        "(tenant_id,application_project_id,connection_id,revision,settings,candidate_digest,"
        "credential_connection_id) VALUES (%s,%s,%s,1,%s,%s,'fixture-reference')",
        (*row, Jsonb(settings), hashlib.sha256(canonical_json(settings)).hexdigest()),
    )


def insert_model_head(connection, row, *, on_conflict=False):
    statement = (
        "INSERT INTO aep.model_connections "
        "(tenant_id,application_project_id,connection_id,revision,state,blocking_codes,page_key) "
        "VALUES (%s,%s,%s,1,'draft','[]',%s)"
    )
    if on_conflict:
        statement += (
            " ON CONFLICT (tenant_id,owner_key,connection_id) DO UPDATE SET state=EXCLUDED.state"
        )
    connection.execute(statement, (*row, hashlib.sha256(row[2].encode()).digest()))


def snapshot(database, records):
    return database.observe(
        "SELECT h.tenant_id,h.application_project_id,h.connection_id,"
        "jsonb_build_object('head',to_jsonb(h),'revision',to_jsonb(r))::text "
        "FROM aep.model_connections h JOIN aep.model_connection_revisions r "
        "USING (tenant_id,owner_key,connection_id,revision) "
        "WHERE h.connection_id=ANY(%s::text[]) "
        "ORDER BY h.tenant_id,h.application_project_id,h.connection_id",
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
            "AND c.relname IN ('access_projects','model_connections',"
            "'model_connection_revisions','project_provisioning_receipts')"
        ).fetchall()
        assert len(tables) == 4
        assert all(rls and forced and not owner for _name, rls, forced, owner in tables)
    assert database.identity["server_version"].startswith("18.6")
    record_property("tenancy_runtime", "PostgreSQL18.6/nonowner/FORCE-RLS/transaction-pool")


def test_tenancy_two_by_two_sql_read_write_denials(database, pooled, records):
    class RollbackControl(Exception):
        pass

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
                        "UPDATE aep.model_connections SET state='disabled' WHERE connection_id=%s",
                        (foreign[2],),
                    ).rowcount
                    == 0
                )
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    connection.execute(
                        "DELETE FROM aep.model_connections WHERE connection_id=%s", (foreign[2],)
                    )
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    insert_model_head(connection, foreign, on_conflict=True)
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    insert_model_revision(connection, (foreign[0], foreign[1], "foreign-insert"))
            # Revision rows are immutable even inside the runtime's own scope.
            for statement in (
                "UPDATE aep.model_connection_revisions SET settings=settings",
                "DELETE FROM aep.model_connection_revisions",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    connection.execute(statement)
            # Positive insert/update control rolls back through the transaction
            # owner; deleting immutable history is deliberately unavailable.
            with pytest.raises(RollbackControl), connection.transaction():
                positive = (own[0], own[1], "positive-" + own[2])
                insert_model_revision(connection, positive)
                insert_model_head(connection, positive)
                # Disabling requires its product-owned fence even in own scope.
                with pytest.raises(psycopg.errors.CheckViolation), connection.transaction():
                    connection.execute(
                        "UPDATE aep.model_connections SET state='disabled' WHERE connection_id=%s",
                        (positive[2],),
                    )
                assert (
                    connection.execute(
                        "UPDATE aep.model_connections SET blocking_codes=%s WHERE connection_id=%s",
                        (Jsonb(["provider_not_qualified"]), positive[2]),
                    ).rowcount
                    == 1
                )
                assert connection.execute(
                    "SELECT state,blocking_codes FROM aep.model_connections WHERE connection_id=%s",
                    (positive[2],),
                ).fetchall() == [("draft", ["provider_not_qualified"])]
                with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                    connection.execute(
                        "DELETE FROM aep.model_connections WHERE connection_id=%s", (positive[2],)
                    )
                raise RollbackControl()
            for table in ("model_connections", "model_connection_revisions"):
                assert (
                    connection.execute(
                        f"SELECT connection_id FROM aep.{table} WHERE connection_id=%s",
                        (positive[2],),
                    ).fetchall()
                    == []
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
            insert_model_revision(connection, (records[0][0], records[0][1], "missing-context"))
        with tenant_transaction(connection, tenant_id=records[0][0], principal_id="governance"):
            with (
                pytest.raises(ValueError, match="Invalid transaction identity"),
                tenant_transaction(
                    connection,
                    tenant_id=records[0][0],
                    principal_id="governance",
                    application_project_id=False,
                ),
            ):
                pytest.fail("Malformed nested project became tenant authority")
            assert (
                connection.execute("SELECT connection_id FROM aep.model_connections").fetchall()
                == []
            )
            assert (
                connection.execute("UPDATE aep.model_connections SET state='disabled'").rowcount
                == 0
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege), connection.transaction():
                insert_model_revision(
                    connection, (records[0][0], records[0][1], "tenant-only-context")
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
                        "UPDATE aep.model_connections SET blocking_codes=jsonb_build_array('attempt-' || %s::text) "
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
    assert (
        sum(json.loads(row[3])["head"]["blocking_codes"] == ["attempt-2"] for row in observed) == 2
    )
    assert sum(json.loads(row[3])["head"]["blocking_codes"] == [] for row in observed) == 2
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
        with pytest.raises(psycopg.errors.ForeignKeyViolation), connection.transaction():
            insert_model_revision(
                connection, (own[0], foreign[1], "foreign-link-" + uuid.uuid4().hex)
            )
        with pytest.raises(psycopg.errors.ForeignKeyViolation), connection.transaction():
            connection.execute(
                "INSERT INTO aep.project_provisioning_receipts "
                "(tenant_id,application_project_id,receipt_id,record) VALUES (%s,%s,%s,'{}')",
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


def test_tenancy_session_rejects_malformed_project_and_keeps_governance_explicit(database):
    with foundation.ProtocolFixture(database) as protocol:
        protocol_checks.authenticate(protocol)
        before = protocol_checks.mutation_snapshot(protocol)
        for project in ("", " ", "a/b", "a\x00b", "a" * 513):
            response = protocol.client.get(
                "/v1/session", params={"application_project_id": project}
            )
            assert response.status_code == 400
            assert response.json()["code"] == "invalid_input"
        # Valid but unknown IDs still reach the normal non-disclosing ownership check.
        for project in ("a", "a-_" + "z" * 509):
            response = protocol.client.get(
                "/v1/session", params={"application_project_id": project}
            )
            assert response.status_code == 404
        unscoped = protocol.client.get("/v1/session")
        assert unscoped.status_code == 200 and unscoped.json()["project_permissions"] is None
        assert "tenant.projects.create" in unscoped.json()["governance_permissions"]
        assert protocol_checks.mutation_snapshot(protocol) == before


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
