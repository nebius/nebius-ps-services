"""M72 direct transaction mechanics with real BrowserOIDC/Domain authority.

Historical M70 project/role fixture setup precedes the actual M71/M72 upgrade.
Current HTTP admission/receipt/replay is an explicit unresolved ingress boundary.
"""

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

import pytest
from fastapi import HTTPException
from psycopg.errors import CheckViolation
from starlette.requests import Request
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_workspace_archive_migration import LEDGER
from tests.integration.backend.test_workspace_lifecycle_migration import prepare_historical
from tests.integration.backend.test_workspace_retained_lifecycle_migration import historical_suspend
from tests.integration.backend.test_workspace_retained_lifecycle_native import children
from tests.integration.backend.test_workspace_upload_storage import (
    QUOTA,
    manifest,
    ready,
    store,
    upload_value,
)

from ai_support.cloud_workspaces import lifecycle as product
from ai_support.cloud_workspaces import upload_attempts as attempts
from ai_support.cloud_workspaces.archive_lifecycle_migration import TABLES, migrate_archive
from ai_support.cloud_workspaces.service import CloudWorkspaces
from ai_support.contracts import ContractRegistry
from ai_support.db.current_source_registration import migrate_current_source
from ai_support.db.pool import DomainPool
from ai_support.domain import COOKIE, Domain
from ai_support.login_freshness import load_recovery_generation

pytestmark = pytest.mark.local_network


@contextmanager
def populated_predecessor():
    with OwnedDatabase(migrate_schemas=False) as database, ExitStack() as stack:
        prepare_historical(database, 70)
        workspaces = stack.enter_context(
            closing(lifecycle.workspace_protocol.__wrapped__(database))
        )
        trial = next(workspaces)
        permissions = stack.enter_context(closing(lifecycle.protocol.__wrapped__(trial)))
        trial = next(permissions)
        # Product creation and explicit old SQL terminal fixtures precede M71.
        # Their issuer/project/data setup confers no current admission authority.
        saved = lifecycle.create(trial).json()
        historical_suspend(trial, saved)
        trial.historical_saved = saved
        foreign_generator = stack.enter_context(
            closing(lifecycle.workspace_protocol.__wrapped__(database))
        )
        foreign = next(foreign_generator)
        foreign_saved = lifecycle.create(foreign).json()
        historical_suspend(foreign, foreign_saved)
        trial.foreign = foreign
        trial.foreign_saved = foreign_saved
        pending = lifecycle.create(trial).json()
        trial.workspace = pending["cloud_workspace_id"]
        with store(trial) as service:
            service.admit(upload_value(), quota_limit=QUOTA, storage_binding_id="fixture-storage")
        with database.connect() as connection:
            migrate_current_source(
                connection, LEDGER, database.bindings["application"]["runtime_role"]
            )
        yield trial


def retained_rows(database):
    return {
        table: database.observe(
            f"SELECT row_to_json(r) FROM aep.{table} r ORDER BY row_to_json(r)::text"
        )
        for table in TABLES
        if table != "workspace_suspensions"
    }


@pytest.fixture(scope="module")
def protocol():
    with populated_predecessor() as trial:
        database = trial.database
        before = retained_rows(database)
        fences = database.observe(
            "SELECT record FROM aep.workspace_suspensions ORDER BY operation_id"
        )
        with database.connect() as connection:
            migrate_archive(connection, LEDGER, database.bindings["application"]["runtime_role"])
        assert retained_rows(database) == before
        assert (
            database.observe("SELECT record FROM aep.workspace_suspensions ORDER BY operation_id")
            == fences
        )
        assert (
            database.observe("SELECT target_state FROM aep.workspace_suspensions")
            == [("suspended",)] * 2
        )
        yield trial


@contextmanager
def transaction(trial):
    """Actual Domain session; no resolver, current-authority or admission injection."""
    settings = json.loads((trial.directory / "server.json").read_bytes())["settings"]
    pool = DomainPool(settings["database_binding"], settings["database_urls"]["application_db"])
    domain = Domain(
        pool,
        ContractRegistry(Path(settings["contracts_dir"])),
        base64.b64decode(settings["session_secret"], validate=True),
        trial.session["contract_identity"],
        load_recovery_generation(Path(settings["recovery_generation_file"])),
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": trial.base,
            "query_string": b"",
            "headers": [(b"cookie", (COOKIE + "=" + trial.client.cookies.get(COOKIE)).encode())],
        }
    )
    pool.open()
    try:
        with domain.session(request, trial.project, trial.tenant, content=True) as (db, session, _):
            yield CloudWorkspaces(db, domain, session, trial.project), request
    finally:
        pool.close()


@pytest.fixture
def workspace(protocol):
    with transaction(protocol) as (service, _):
        status, saved, _ = service.create({"name": "Archive transaction fixture"})
        assert status == 201
    protocol.workspace = saved["cloud_workspace_id"]
    return saved


def transition(protocol, saved, **changes):
    with transaction(protocol) as (service, request):
        return product.transition(
            service,
            request,
            saved["cloud_workspace_id"],
            lifecycle.command(saved, **({"action": "archive"} | changes)),
        )


def observed(protocol, saved):
    return protocol.database.observe(
        "SELECT record FROM aep.cloud_workspaces WHERE cloud_workspace_id=%s",
        (saved["cloud_workspace_id"],),
    )[0][0]


@pytest.mark.parametrize("action,state", [("archive", "archived"), ("suspend", "suspended")])
def test_terminal_transaction_and_original_status(protocol, workspace, action, state):
    with transaction(protocol) as (service, request):
        status, original, location = product.transition(
            service,
            request,
            workspace["cloud_workspace_id"],
            lifecycle.command(workspace, action=action),
        )
        assert status == 202 and location.endswith(original["operation_id"])
        assert product.operation_record(service, request, original["operation_id"]) == original
    assert observed(protocol, workspace) == {**workspace, "state": state, "lifecycle_revision": 1}
    assert protocol.database.observe(
        "SELECT target_state,record FROM aep.workspace_suspensions WHERE cloud_workspace_id=%s",
        (workspace["cloud_workspace_id"],),
    ) == [(state, original)]
    # This is the immutable WorkOperation, not a fabricated Domain receipt.
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.idempotency_requests WHERE response->>'operation_id'=%s",
        (original["operation_id"],),
    ) == [(0,)]


@pytest.mark.parametrize(
    "change",
    [
        {"expected_head_revision_id": "stale"},
        {"expected_lifecycle_revision": 1},
        {"active_work_disposition": "cancel_and_drain"},
    ],
)
def test_stale_or_unsupported_transition_rolls_back(protocol, workspace, change):
    with pytest.raises(HTTPException) as error:
        transition(protocol, workspace, **change)
    assert error.value.status_code == 409
    assert observed(protocol, workspace) == workspace


@pytest.mark.parametrize("first", ["archive", "suspend"])
def test_terminal_winner_is_sticky(protocol, workspace, first):
    with transaction(protocol) as (service, request):
        product.transition(
            service,
            request,
            workspace["cloud_workspace_id"],
            lifecycle.command(workspace, action=first),
        )
    with pytest.raises(HTTPException) as error:
        transition(protocol, workspace)
    assert error.value.status_code == 409
    with pytest.raises(CheckViolation), protocol.database.connect(runtime=True) as connection:
        lifecycle.runtime_scope(connection, protocol)
        connection.execute(
            "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{state}','\"active\"') WHERE cloud_workspace_id=%s",
            (workspace["cloud_workspace_id"],),
        )


def test_current_public_admission_refuses_without_forged_source_authority(protocol, workspace):
    response = lifecycle.suspend(
        protocol, workspace, value=lifecycle.command(workspace, action="archive")
    )
    assert response.status_code == 500
    assert observed(protocol, workspace) == workspace


@pytest.mark.parametrize("purpose", ["put", "recover", "scan", "download", "gc"])
@pytest.mark.parametrize("state", ["prepared", "dispatched", "quiescent"])
def test_each_attempt_purpose_requires_actual_positive_release(protocol, workspace, purpose, state):
    # Explicit synthetic custody; real upload/attempt owners and M72 guards.
    source = ready(protocol)
    worker = "archive-fixture-worker"
    with store(protocol) as service:
        row = service.upload(source["upload_id"], lock=True)
        attempt, owned = attempts.reserve(
            service,
            row,
            purpose,
            "archive-fixture-" + protocol.tenant,
            worker,
            scan=purpose == "scan",
        )
        assert owned
        if state != "prepared":
            assert attempts.claim(service, attempt["attempt_id"], worker)
        if state == "quiescent":
            service.db.execute(
                "UPDATE aep.workspace_upload_attempts SET state='quiescent',worker_quiescent=true WHERE attempt_id=%s",
                (attempt["attempt_id"],),
            )
        assert not attempts.release(
            service, attempt["attempt_id"], worker, quiescent=True, cleaned=False
        )
    before = children(protocol)
    with pytest.raises(HTTPException) as error:
        transition(protocol, workspace)
    assert error.value.status_code == 409
    assert children(protocol) == before and observed(protocol, workspace) == workspace
    with store(protocol) as service:
        assert attempts.release(
            service, attempt["attempt_id"], worker, quiescent=True, cleaned=True
        )
    settled = children(protocol)
    assert transition(protocol, workspace)[0] == 202
    assert children(protocol) == settled


def test_retained_content_and_head_cas_survive_archive(protocol, workspace):
    source = ready(protocol)
    with store(protocol) as service:
        service.publish(
            {"expected_head_revision_id": None, "manifest": manifest(source)}, quota_limit=QUOTA
        )
    with pytest.raises(HTTPException) as error:
        transition(protocol, workspace)
    assert error.value.status_code == 409
    saved = observed(protocol, workspace)
    retained = children(protocol)
    assert transition(protocol, saved)[0] == 202
    assert children(protocol) == retained


@pytest.mark.parametrize("writer_first", [False, True])
def test_workspace_lock_orders_archive_and_attempt_writer(protocol, workspace, writer_first):
    source = ready(protocol)
    worker = "archive-race-worker"

    def write_attempt():
        with store(protocol) as service:
            row = service.upload(source["upload_id"], lock=True)
            return attempts.reserve(
                service, row, "download", "archive-race-" + protocol.tenant, worker
            )[0]

    with ThreadPoolExecutor(max_workers=1) as executor:
        if writer_first:
            with store(protocol) as service:
                row = service.upload(source["upload_id"], lock=True)
                attempts.reserve(
                    service, row, "download", "archive-race-" + protocol.tenant, worker
                )
                waiting = executor.submit(transition, protocol, workspace)
                lifecycle.wait_blocked(protocol, service.db.info.backend_pid)
                assert not waiting.done()
            with pytest.raises(HTTPException) as error:
                waiting.result(timeout=10)
            assert error.value.status_code == 409
        else:
            with transaction(protocol) as (service, request):
                product.transition(
                    service,
                    request,
                    workspace["cloud_workspace_id"],
                    lifecycle.command(workspace, action="archive"),
                )
                waiting = executor.submit(write_attempt)
                lifecycle.wait_blocked(protocol, service.db.info.backend_pid)
                assert not waiting.done()
            with pytest.raises(HTTPException) as error:
                waiting.result(timeout=10)
            assert error.value.status_code == 409


@pytest.mark.parametrize(
    "boundary",
    ["access_audit", "access_outbox", "workspace_suspensions", "UPDATE aep.cloud_workspaces"],
)
def test_terminal_transaction_rolls_back_each_write_boundary(protocol, workspace, boundary):
    before = children(protocol)

    class Fault:
        def __init__(self, connection):
            self.connection = connection

        def execute(self, statement, *args):
            result = self.connection.execute(statement, *args)
            if (
                statement.startswith("INSERT") or statement.startswith("UPDATE")
            ) and boundary in statement:
                raise RuntimeError("declared terminal write fault")
            return result

    with (
        pytest.raises(RuntimeError, match="declared terminal write fault"),
        transaction(protocol) as (service, request),
    ):
        service.db = Fault(service.db)
        product.transition(
            service,
            request,
            workspace["cloud_workspace_id"],
            lifecycle.command(workspace, action="archive"),
        )
    assert children(protocol) == before and observed(protocol, workspace) == workspace
    assert protocol.database.observe(
        "SELECT count(*) FROM aep.workspace_suspensions WHERE cloud_workspace_id=%s",
        (workspace["cloud_workspace_id"],),
    ) == [(0,)]


@pytest.mark.parametrize("first", ["archive", "suspend"])
def test_both_terminal_winner_orders_use_real_lock_wait(protocol, workspace, first):
    second = "suspend" if first == "archive" else "archive"
    with ThreadPoolExecutor(max_workers=1) as executor:
        with transaction(protocol) as (service, request):
            product.transition(
                service,
                request,
                workspace["cloud_workspace_id"],
                lifecycle.command(workspace, action=first),
            )
            waiting = executor.submit(transition, protocol, workspace, action=second)
            lifecycle.wait_blocked(protocol, service.db.info.backend_pid)
        with pytest.raises(HTTPException) as error:
            waiting.result(timeout=10)
        assert error.value.status_code == 409


def test_populated_m71_corruption_in_other_tenant_refuses_all_scope_upgrade():
    with populated_predecessor() as trial:
        database = trial.database
        before = retained_rows(database)
        with database.connect() as connection:
            lifecycle.runtime_scope(connection, trial.foreign)
            connection.execute(
                "ALTER TABLE aep.cloud_workspaces DISABLE TRIGGER workspace_only_head"
            )
            connection.execute(
                "UPDATE aep.cloud_workspaces SET record=jsonb_set(record,'{state}','\"archived\"') WHERE cloud_workspace_id=%s",
                (trial.foreign_saved["cloud_workspace_id"],),
            )
            connection.execute(
                "ALTER TABLE aep.cloud_workspaces ENABLE TRIGGER workspace_only_head"
            )
            with pytest.raises(ValueError, match="Workspace archive"):
                migrate_archive(
                    connection, LEDGER, database.bindings["application"]["runtime_role"]
                )
            connection.rollback()
        assert retained_rows(database) == before
        assert database.observe("SELECT max(version) FROM aep.application_migrations") == [(71,)]
