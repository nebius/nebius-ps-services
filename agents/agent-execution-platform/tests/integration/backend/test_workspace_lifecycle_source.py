"""Current lifecycle originals refuse without the receipt and roll back atomically.

Historical M70 project/role fixture setup precedes actual M71/M72 upgrade.
Actual Domain session/permission checks and product lifecycle effects remain
real. No enrollment/receipt seeds or current-owner guard replacement occur.
A current guarded source-persistence positive requires the separate private
ingress/enrollment owners and is not qualified by these refusal controls.
"""

import json
import os
from contextlib import ExitStack, closing
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from tests.integration.backend import test_workspace_archive as archive
from tests.integration.backend import test_workspace_lifecycle as lifecycle
from tests.integration.backend.test_domain_enrollment_forward import OwnedDatabase
from tests.integration.backend.test_workspace_archive_migration import LEDGER
from tests.integration.backend.test_workspace_lifecycle_migration import prepare_historical

from ai_support.cloud_workspaces import lifecycle as product
from ai_support.cloud_workspaces.archive_lifecycle_migration import migrate_archive
from ai_support.db.current_source_registration import migrate_current_source
from ai_support.deployment_control.workspace_lifecycle_originals import _read_originals
from ai_support.domain_budgets.enrollment_records import EnrollmentError, digest, encode
from ai_support.domain_budgets.workspace_lifecycle_source_records import OPERATION, target

pytestmark = pytest.mark.local_network


def evidence(value):
    path = os.environ.get("AEP_WORKSPACE_SOURCE_EVIDENCE")
    if path:
        with Path(path).open("a") as stream:
            stream.write(json.dumps(value, sort_keys=True) + "\n")


def selected_identity(trial, workspace, record, command, retry_key):
    value = dict(
        deployment_id="fixture",
        environment_id="fixture",
        tenant_id=trial.tenant,
        application_project_id=trial.project,
        workspace_id=workspace["cloud_workspace_id"],
        operation_id=record["operation_id"],
        operation_kind="workspace_lifecycle",
        command=command,
    )
    scope = dict(
        tenant_id=trial.tenant,
        principal_id=trial.person,
        operation=OPERATION,
        target=target(value),
        retry_key=retry_key,
    )
    return value | dict(idempotency_scope=scope, idempotency_scope_sha256=digest(encode(scope)))


@pytest.fixture(scope="module")
def protocol():
    trial = None
    owner = None
    try:
        with OwnedDatabase(migrate_schemas=False) as database, ExitStack() as stack:
            prepare_historical(database, 70)
            workspaces = stack.enter_context(
                closing(lifecycle.workspace_protocol.__wrapped__(database))
            )
            trial = next(workspaces)
            owner = dict(
                kind="protocol",
                pid=trial.server.pid,
                port=urlsplit(trial.origin).port,
                directory=str(trial.directory),
            )
            evidence(owner | dict(phase="started"))
            permissions = stack.enter_context(closing(lifecycle.protocol.__wrapped__(trial)))
            trial = next(permissions)
            with database.connect() as connection:
                migrate_current_source(
                    connection, LEDGER, database.bindings["application"]["runtime_role"]
                )
                migrate_archive(
                    connection, LEDGER, database.bindings["application"]["runtime_role"]
                )
            assert database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
            yield trial
    finally:
        if owner is not None:
            evidence(
                owner
                | dict(
                    phase="closed",
                    joined=trial.server is None and trial.client is None and trial.listener is None,
                    directory_absent=not Path(owner["directory"]).exists(),
                )
            )


def snapshot(trial):
    names = (
        "cloud_workspaces",
        "workspace_suspensions",
        "access_audit",
        "access_outbox",
        "idempotency_requests",
        "domain_enrollment_head",
        "domain_enrollment_tail",
    )
    return {
        name: trial.database.observe(
            f"SELECT row_to_json(r)::text FROM aep.{name} r ORDER BY row_to_json(r)::text"
        )
        for name in names
    }


@pytest.mark.parametrize("action", ["archive", "suspend"])
def test_current_lifecycle_missing_original_receipt_refuses_and_savepoint_rolls_back(
    protocol, action
):
    with archive.transaction(protocol) as (service, _):
        status, saved, _ = service.create({"name": "Source accounting refusal"})
        assert status == 201
    before = snapshot(protocol)
    with (
        archive.transaction(protocol) as (service, request),
        pytest.raises(EnrollmentError, match="workspace_source_receipt_originals"),
        service.db.transaction(),
    ):
        command = lifecycle.command(saved, action=action)
        status, record, _ = product.transition(
            service, request, saved["cloud_workspace_id"], command
        )
        assert status == 202
        assert service.db.execute(
            "SELECT record,target_state FROM aep.workspace_suspensions WHERE operation_id=%s",
            (record["operation_id"],),
        ).fetchone() == (record, {"archive": "archived", "suspend": "suspended"}[action])
        for table in ("access_audit", "access_outbox"):
            assert service.db.execute(
                f"SELECT count(*) FROM aep.{table} WHERE event_id=%s", (record["operation_id"],)
            ).fetchone() == (1,)
        value = selected_identity(protocol, saved, record, command, "archive_missing_0001")
        assert service.db.execute(
            "SELECT count(*) FROM aep.idempotency_requests WHERE response->>'operation_id'=%s",
            (record["operation_id"],),
        ).fetchone() == (0,)
        _read_originals(service.db, value)
    assert snapshot(protocol) == before
    assert protocol.database.observe("SELECT count(*) FROM aep.domain_enrollment_head") == [(0,)]
