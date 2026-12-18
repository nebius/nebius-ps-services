"""Declared Case predecessors and ordinary local storage, never issuer evidence."""

from __future__ import annotations

import copy
from contextlib import contextmanager

from tests.fixtures.case_intake import predecessor_records

from ai_support.cases.notification_original_records import digest


def original_tuple(source=False):
    """Unsigned pure input data; no current authority or database effects."""
    prior = predecessor_records()
    registration = prior["settings"]["registrations"][0]
    context = {
        "tenant_id": registration["tenant_id"],
        "application_project_id": registration["application_project_id"],
        "principal_id": "person-case",
        "recovery_generation": prior["audience"]["recovery_generation"],
        "audience": copy.deepcopy(prior["audience"]),
        "audience_digest": digest(prior["audience"]),
        "source_binding": copy.deepcopy(prior["binding"]) if source else None,
        "principal_grant": copy.deepcopy(prior["principal_grant"]) if source else None,
        "audience_grant": copy.deepcopy(prior["audience_grant"]) if source else None,
    }
    request = {
        "application_project_id": registration["application_project_id"],
        "message": "Private fixture text",
    }
    if source:
        request["source_binding_id"] = prior["binding"]["source_binding_id"]
    payload = dict(
        source_operation="create_case",
        actor_principal_id="person-case",
        case_id="case-original",
        request=request,
        registration=copy.deepcopy(registration),
        source_context=context,
        registration_observation_digest=digest(prior["observation"]),
    )
    command = dict(
        schema_version=1,
        tenant_id=registration["tenant_id"],
        application_project_id=registration["application_project_id"],
        command_id="initial-command",
        case_id="case-original",
        workflow_binding_id="case-workflow",
        generation=1,
        sequence=1,
        run_id=None,
        kind="create",
        principal_id="person-case",
        payload_ref="initial-command",
        payload_digest=digest(payload),
        audience_id=prior["audience"]["output_audience_id"],
    )
    workflow = dict(
        case_id="case-original",
        generation=1,
        run_id=None,
        workflow_id="case-case-original-1",
        registration=copy.deepcopy(registration),
        registration_observation_digest=payload["registration_observation_digest"],
        release=registration["release_manifest_digest"],
    )
    return command, payload, workflow, context["recovery_generation"]


@contextmanager
def database_fixture():
    """Actual ordinary M71 setup plus the explicit unnumbered contribution."""
    from tests.integration.backend.test_credential_connections import (
        ObservedDatabase,
        observe_owned,
    )

    from ai_support.cases.notification_original_migration import migrate_case_notification_original

    with ObservedDatabase() as database:
        observe_owned(
            "database-started",
            container=database.container_id,
            volumes=database.volume_ids,
            directory=str(database.directory),
        )
        with database.connect() as connection:
            try:
                migrate_case_notification_original(
                    connection, database.bindings["application"]["runtime_role"]
                )
            except ValueError:
                observe_owned(
                    "case-notification-catalog-diagnostic",
                    constraints=connection.execute(
                        "SELECT conname,contype,conkey,confkey,condeferrable,condeferred,convalidated,conenforced,confupdtype,confdeltype,confmatchtype,pg_get_constraintdef(oid) FROM pg_catalog.pg_constraint WHERE conrelid='aep.case_notification_originals'::regclass ORDER BY conname"
                    ).fetchall(),
                )
                raise
        yield database


@contextmanager
def protocol_fixture(database):
    from tests.integration.backend import test_case_intake as intake

    with intake.connections.prepared_connection_protocol(database) as protocol:
        intake.prior.prepare(protocol, intake.connections.fixture, intake.connections.scoped)
        yield protocol
