"""Actual SQL creation/replay mechanics and unchanged current-schema refusals.

The small-table fixture is explicitly synthetic: no Human authority, original
custody, thirty-source enrollment or public ingress is qualified by it.
The separate current-schema fixture does not seed enrollment or weaken guards.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Barrier

import psycopg
import pytest
from psycopg.types.json import Jsonb
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.deployment_control import runtime_request_originals as originals
from ai_support.deployment_control.runtime_request_admission import _identity
from ai_support.deployment_control.runtime_request_originals import _read_originals
from ai_support.domain import Domain
from ai_support.human_access_catalog import capture_current_catalog

pytestmark = pytest.mark.local_network

# Deliberately small, isolated mechanics fixture; never a substitute catalog.
TABLES = {
    "tenants": "tenant_id text PRIMARY KEY,authorization_revision bigint NOT NULL",
    "access_projects": "tenant_id text,application_project_id text,record jsonb",
    "groups": "tenant_id text,group_id text,name text,application_project_id text,revision bigint",
    "group_memberships": "tenant_id text,group_id text,user_id text,revision bigint",
    "access_membership_revisions": "tenant_id text,application_project_id text,group_id text,user_id text,revision bigint",
    "role_assignments": "tenant_id text,assignment_id text,group_id text,role_id text,application_project_id text,revision bigint",
    "project_provisioning_receipts": "tenant_id text,application_project_id text,receipt_id text,record jsonb",
    "access_audit": "tenant_id text,application_project_id text,event_id text,record jsonb,metadata jsonb",
    "access_outbox": "tenant_id text,application_project_id text,event_id text,record jsonb",
    "idempotency_requests": "tenant_id text,principal_id text,operation text,target text,retry_key text,request_digest text,status integer,response jsonb,location text,expires_at timestamptz,PRIMARY KEY(tenant_id,principal_id,operation,target,retry_key)",
}


@pytest.fixture(scope="module")
def database():
    with OwnedDatabase(migrate_schemas=False) as actual:
        yield actual


@contextmanager
def world(database):
    with database.connect() as connection:
        try:
            connection.execute("CREATE SCHEMA IF NOT EXISTS aep")
            for name, definition in TABLES.items():
                connection.execute("CREATE TABLE aep." + name + "(" + definition + ")")
            connection.execute("INSERT INTO aep.tenants VALUES('tenant',7)")
            domain = object.__new__(Domain)
            domain.registry = ContractRegistry()
            domain.roles = {
                row["role_id"]: row
                for row in strict_json(capture_current_catalog())["builtin_roles"]
            }
            yield connection, domain
        finally:
            connection.rollback()


def create(connection, domain):
    view = dict(tenant_id="tenant", principal_id="principal")
    scope = dict(
        **view,
        operation="create_access_project",
        target="/v1/tenants/tenant/projects",
        retry_key="runtime_request_retry",
    )
    body = dict(display_name="Project")
    result = domain.admitted(
        connection,
        view,
        scope["retry_key"],
        scope["operation"],
        scope["target"],
        body,
        lambda request_sha: domain.create_project(connection, view, body, request_sha),
    )
    request_sha = connection.execute(
        "SELECT request_digest FROM aep.idempotency_requests"
    ).fetchone()[0]
    identity = _identity(
        connection,
        dict(deployment_id="deployment", environment_id="environment"),
        scope,
        body,
        request_sha,
        result[1],
    )
    return identity, result


def test_actual_creation_joins_all_effects_and_historical_replay_preserves_original(database):
    with world(database) as (connection, domain):
        identity, result = create(connection, domain)
        assert _read_originals(connection, identity, first=True, tenant_before=7) == result[1]
        connection.execute("DELETE FROM aep.group_memberships")
        connection.execute("DELETE FROM aep.access_membership_revisions")
        connection.execute("DELETE FROM aep.role_assignments")
        connection.execute("UPDATE aep.tenants SET authorization_revision=21")
        connection.execute(
            "UPDATE aep.access_projects SET record=record||%s",
            (
                Jsonb(
                    dict(
                        status="active",
                        revision=4,
                        authorization_revision=7,
                        display_name="Renamed",
                    )
                ),
            ),
        )
        connection.execute(
            "UPDATE aep.project_provisioning_receipts SET record=record||%s",
            (Jsonb(dict(state="active")),),
        )
        assert _read_originals(connection, identity) == result[1]
        scope = identity["idempotency_scope"]

        def forbidden(_):
            pytest.fail("Replay performed another creation")

        replay = domain.admitted(
            connection,
            dict(tenant_id="tenant", principal_id="principal"),
            scope["retry_key"],
            scope["operation"],
            scope["target"],
            identity["command"],
            forbidden,
        )
        assert replay == result
        assert connection.execute("SELECT authorization_revision FROM aep.tenants").fetchone() == (
            21,
        )
        assert connection.execute("SELECT count(*) FROM aep.group_memberships").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM aep.idempotency_requests").fetchone() == (
            1,
        )


def test_actual_retained_audit_replay_survives_catalog_change_without_new_effects(
    database, monkeypatch
):
    with world(database) as (connection, domain):
        identity, result = create(connection, domain)
        assert _read_originals(connection, identity, first=True, tenant_before=7) == result[1]
        catalog = strict_json(capture_current_catalog())
        role = next(
            row for row in catalog["builtin_roles"] if row["role_id"] == "project-administrator"
        )
        role["permissions"] = []
        monkeypatch.setattr(originals, "capture_current_catalog", lambda: canonical_json(catalog))
        assert _read_originals(connection, identity) == result[1]
        assert connection.execute("SELECT authorization_revision FROM aep.tenants").fetchone() == (
            8,
        )
        assert connection.execute("SELECT count(*) FROM aep.idempotency_requests").fetchone() == (
            1,
        )
        connection.execute(
            "UPDATE aep.access_outbox SET record=jsonb_set(record,'{changed_permissions}','[]')"
        )
        with pytest.raises(ValueError, match="audit_originals"):
            _read_originals(connection, identity)


@pytest.mark.parametrize("first", (False, True))
@pytest.mark.parametrize(
    "table,column,field",
    (
        ("access_projects", "record", "revision"),
        ("access_projects", "record", "authorization_revision"),
        ("idempotency_requests", "response", "expected_project_revision"),
        ("idempotency_requests", "response", "expected_authorization_revision"),
        ("project_provisioning_receipts", "record", "expected_project_revision"),
        ("project_provisioning_receipts", "record", "expected_authorization_revision"),
        ("access_audit", "record", "revision"),
        ("access_outbox", "record", "revision"),
        ("access_outbox", "record", "previous_authorization_revision"),
        ("access_outbox", "record", "authorization_revision"),
        ("access_outbox", "record", "previous_tenant_authorization_revision"),
        ("access_outbox", "record", "tenant_authorization_revision"),
    ),
)
def test_actual_jsonb_float_revision_refuses_and_rolls_back_creation(
    database, first, table, column, field
):
    """Real JSONB numeric roundtrip; table/column selectors are closed test constants."""
    with world(database) as (connection, domain):
        with pytest.raises(ValueError), connection.transaction():
            identity, _ = create(connection, domain)
            value = connection.execute(
                "SELECT " + column + "->%s FROM aep." + table, (field,)
            ).fetchone()[0]
            connection.execute(
                "UPDATE aep." + table + " SET " + column + "=jsonb_set(" + column + ",%s,%s)",
                ([field], Jsonb(float(value))),
            )
            actual = connection.execute(
                "SELECT " + column + "->%s FROM aep." + table, (field,)
            ).fetchone()[0]
            assert type(actual) is float and actual == value
            _read_originals(connection, identity, first=first, tenant_before=7)
        assert connection.execute("SELECT authorization_revision FROM aep.tenants").fetchone() == (
            7,
        )
        for name in TABLES:
            if name != "tenants":
                assert connection.execute("SELECT count(*) FROM aep." + name).fetchone() == (0,)


@pytest.mark.parametrize(
    "fault",
    (
        "membership-missing",
        "membership-wrong",
        "tenant-missing",
        "tenant-double",
        "audit",
        "outbox",
    ),
)
def test_actual_missing_or_mismatched_effect_rolls_back_entire_creation(database, fault):
    with world(database) as (connection, domain):
        with pytest.raises(ValueError), connection.transaction():
            identity, _ = create(connection, domain)
            statements = {
                "membership-missing": "DELETE FROM aep.access_membership_revisions",
                "membership-wrong": "UPDATE aep.access_membership_revisions SET revision=2",
                "tenant-missing": "UPDATE aep.tenants SET authorization_revision=7",
                "tenant-double": "UPDATE aep.tenants SET authorization_revision=9",
                "audit": "UPDATE aep.access_audit SET metadata=jsonb_set(metadata,'{previous_tenant_authorization_revision}','6')",
                "outbox": "UPDATE aep.access_outbox SET record=jsonb_set(record,'{tenant_authorization_revision}','9')",
            }
            connection.execute(statements[fault])
            _read_originals(connection, identity, first=True, tenant_before=7)
        assert connection.execute("SELECT authorization_revision FROM aep.tenants").fetchone() == (
            7,
        )
        for name in TABLES:
            if name != "tenants":
                assert connection.execute("SELECT count(*) FROM aep." + name).fetchone() == (0,)


@pytest.mark.parametrize("write", range(1, 12))
def test_failure_after_each_actual_write_rolls_back_command_and_receipt(database, write):
    with world(database) as (connection, domain):

        class FailAfterWrite:
            count = 0

            def execute(self, statement, values=None):
                result = connection.execute(statement, values)
                if statement.startswith(("INSERT", "UPDATE")):
                    self.count += 1
                    if self.count == write:
                        raise RuntimeError("declared write failure")
                return result

        with pytest.raises(RuntimeError, match="declared write failure"), connection.transaction():
            create(FailAfterWrite(), domain)
        assert connection.execute("SELECT authorization_revision FROM aep.tenants").fetchone() == (
            7,
        )
        for name in TABLES:
            if name != "tenants":
                assert connection.execute("SELECT count(*) FROM aep." + name).fetchone() == (0,)


def test_existing_digest_conflict_and_expiry_remain_409_and_410(database):
    from fastapi import HTTPException

    with world(database) as (connection, domain):
        identity, _ = create(connection, domain)
        scope = identity["idempotency_scope"]
        view = dict(tenant_id="tenant", principal_id="principal")
        with pytest.raises(HTTPException) as changed:
            domain.lookup_admission(
                connection,
                view,
                scope["retry_key"],
                scope["operation"],
                scope["target"],
                dict(display_name="Other"),
            )
        assert changed.value.status_code == 409
        connection.execute(
            "UPDATE aep.idempotency_requests SET expires_at=%s",
            (datetime.now(UTC) - timedelta(seconds=1),),
        )
        with pytest.raises(HTTPException) as expired:
            domain.lookup_admission(
                connection,
                view,
                scope["retry_key"],
                scope["operation"],
                scope["target"],
                identity["command"],
            )
        assert expired.value.status_code == 410 and expired.value.headers["Location"].endswith(
            identity["provisioning_receipt_id"]
        )


@pytest.mark.parametrize("conflicting", (False, True))
def test_actual_concurrent_command_receipts_serialize_without_duplicate_creation(
    database, conflicting
):
    """Real PostgreSQL locks/commits; synthetic Human prerequisite, no custody claim."""
    from fastapi import HTTPException

    with world(database) as (connection, domain):
        connection.commit()
        ready = Barrier(2)

        def worker(index):
            with database.connect() as actual:
                actual.execute("SET LOCAL statement_timeout='5s'")
                actual.execute("SET LOCAL lock_timeout='5s'")
                ready.wait(timeout=5)
                actual.execute(
                    "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                    ("tenant",),
                ).fetchone()
                view = dict(tenant_id="tenant", principal_id="principal")
                body = dict(display_name="Other" if conflicting and index else "Project")
                try:
                    result = domain.admitted(
                        actual,
                        view,
                        "runtime_request_retry",
                        "create_access_project",
                        "/v1/tenants/tenant/projects",
                        body,
                        lambda request_sha: domain.create_project(actual, view, body, request_sha),
                    )
                    actual.commit()
                    return result
                except HTTPException as error:
                    actual.rollback()
                    return error.status_code

        try:
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(worker, index) for index in range(2)]
                results = [future.result(timeout=15) for future in futures]
            if conflicting:
                assert sum(result == 409 for result in results) == 1
                assert (
                    sum(isinstance(result, tuple) and result[0] == 202 for result in results) == 1
                )
            else:
                assert results[0] == results[1] and results[0][0] == 202
            assert connection.execute(
                "SELECT count(*) FROM aep.idempotency_requests"
            ).fetchone() == (1,)
            assert connection.execute("SELECT count(*) FROM aep.access_projects").fetchone() == (1,)
            assert connection.execute("SELECT count(*) FROM aep.role_assignments").fetchone() == (
                2,
            )
            assert connection.execute(
                "SELECT authorization_revision FROM aep.tenants"
            ).fetchone() == (8,)
        finally:
            connection.rollback()
            for name in reversed(TABLES):
                connection.execute("DROP TABLE aep." + name)
            connection.commit()


def test_current_whole_table_guard_and_ordinary_runtime_refusal_remain():
    """Real current catalog; zero-row statements create no synthetic enrollment."""
    with OwnedDatabase() as actual:
        with actual.connect() as connection:
            with (
                pytest.raises(psycopg.errors.RaiseException, match="ordinary_source_immutable"),
                connection.transaction(),
            ):
                connection.execute("DELETE FROM aep.idempotency_requests WHERE false")
            connection.rollback()
        with actual.connect(runtime=True) as connection:
            with pytest.raises(psycopg.Error) as refused, connection.transaction():
                connection.execute("DELETE FROM aep.idempotency_requests WHERE false")
            assert refused.value.sqlstate in ("42501", "P0001")
            connection.rollback()
