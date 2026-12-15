"""Original-owned artifact correspondence, never publication or qualification."""

from __future__ import annotations

import asyncio

from ai_support.configuration_native_resources import MAX_BYTES, _ArtifactDestinationRevision
from ai_support.contracts import canonical_json
from ai_support.credential_connections.current_review import (
    _disconnected,
    _evidence_artifact,
    _identity_record,
)
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import integer, require
from ai_support.deployment_control.configuration_publication import _head, _import
from ai_support.deployment_control.inputs import identity
from ai_support.domain import fail
from ai_support.native_profiles.change_drafts import _inputs
from ai_support.native_profiles.current_connection_review import (
    _disabled,
    _native_head,
    _native_revision,
)
from ai_support.native_profiles.current_review import _decode, _retained_base, _transport
from ai_support.native_profiles.review_evidence import _Admission, _read_project_evidence

from .review_binding import (
    _artifact_destination_review_commands,
    _compare_current_artifact_destination_review,
)


def _destination_head(connection, scope, destination_id):
    return connection.execute(
        "SELECT revision FROM aep.artifact_destination_heads WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s AND destination_id=%s FOR SHARE",
        (
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            destination_id,
        ),
    ).fetchone()


def _destination_revision(connection, scope, destination_id, revision):
    # Bound both originals in SQL before their transfer or JSON decoding.
    row = connection.execute(
        "SELECT tenant_id,application_project_id,environment_id,destination_id,revision,"
        "CASE WHEN octet_length(configuration_bytes) BETWEEN 1 AND %s "
        "THEN configuration_bytes ELSE NULL END,configuration_digest,connection_id,"
        "CASE WHEN octet_length(record::text) BETWEEN 1 AND %s THEN record ELSE NULL END "
        "FROM aep.artifact_destination_revisions WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s AND destination_id=%s "
        "AND revision=%s",
        (
            MAX_BYTES,
            MAX_BYTES,
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            destination_id,
            revision,
        ),
    ).fetchone()
    if row is None:
        return None
    require(type(row[5]) in {bytes, memoryview} and type(row[8]) is dict)
    require(0 < len(row[5]) <= MAX_BYTES)
    return _ArtifactDestinationRevision(*row[:5], bytes(row[5]), *row[6:8], canonical_json(row[8]))


def _reservation(connection, scope, connection_id):
    # Keep the accepted seven-column contract while bounding payloads before fetch.
    row = connection.execute(
        "SELECT CASE WHEN octet_length(request_bytes) BETWEEN 1 AND %s "
        "THEN request_bytes ELSE NULL END,request_sha256,"
        "CASE WHEN octet_length(record::text) BETWEEN 1 AND %s THEN record ELSE NULL END,"
        "identity_id,identity_generation,identity_intent_digest,configuration_revision "
        "FROM aep.credential_connections WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s AND connection_id=%s FOR SHARE",
        (
            MAX_BYTES,
            MAX_BYTES,
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            connection_id,
        ),
    ).fetchone()
    if row is None:
        return None
    require(
        type(row[0]) in {bytes, memoryview}
        and type(row[1]) in {bytes, memoryview}
        and type(row[2]) is dict
    )
    require(0 < len(row[0]) <= MAX_BYTES and len(row[1]) == 32)
    return row


async def _observe(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    destination_id,
    raw_artifact_destination_create,
    integration_profile_id,
    raw_native_profile_create,
    raw_connection_enrollment,
):
    original, original_identity, scope, _, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    destination_id = identity(destination_id)
    integration_profile_id = identity(integration_profile_id)
    configuration, command = _artifact_destination_review_commands(
        raw_artifact_destination_create,
        raw_native_profile_create,
        raw_connection_enrollment,
        schema=schema,
    )
    connection_id = identity(configuration["connection_id"])
    generation = integer(command["expected_desired_generation"])
    deployment, environment = scope["deployment_id"], scope["environment_id"]

    def capture():
        owner._local()
        admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:
            isolation = connection.execute("SHOW transaction_isolation").fetchone()
            owner._local()
            require(isolation == ("read committed",))

            def check():
                admission.check(connection)
                owner._local()

            with tenant_transaction(
                connection,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                principal_id="session-resolution",
            ):
                check()
                head = _head(connection, deployment, environment, lock=True)
                check()
                require(head is not None and head["desired_generation"] == generation)
                recovery = connection.execute(
                    "SELECT recovery_generation FROM aep.local_platforms "
                    "WHERE deployment_id=%s AND environment_id=%s",
                    (deployment, environment),
                ).fetchone()
                check()
                require(
                    recovery is not None
                    and recovery[0] == original_identity["recovery_generation"]
                    and head["recovery_generation"] == recovery[0]
                )
                imported, loader = _import(connection, deployment, environment, generation)
                check()
                payload, _ = _retained_base(
                    imported,
                    loader,
                    deployment=deployment,
                    environment=environment,
                    generation=generation,
                    recovery=recovery[0],
                )
                transport = _transport(loader)
                check()
                destination_head = _destination_head(connection, scope, destination_id)
                check()
                if destination_head is None:
                    fail(404)
                destination_revision = _destination_revision(
                    connection, scope, destination_id, integer(destination_head[0])
                )
                check()
                if destination_revision is None:
                    fail(404)
                native_head = _native_head(connection, scope, integration_profile_id)
                check()
                if native_head is None:
                    fail(404)
                native_revision = _native_revision(
                    connection, scope, integration_profile_id, integer(native_head[0])
                )
                check()
                if native_revision is None:
                    fail(404)
                reservation = _reservation(connection, scope, connection_id)
                check()
                if reservation is None:
                    fail(404)
                require(type(reservation[6]) is int and reservation[6] == 1)
                disabled = _disabled(connection, scope, integration_profile_id)
                check()
                if disabled:
                    fail(409)
                disconnected = _disconnected(connection, scope, connection_id)
                check()
                if disconnected:
                    fail(409)
                raw_identity = _identity_record(connection, scope, reservation[3])
                check()
                artifact_id = _evidence_artifact(
                    connection, scope, command["configuration_review_evidence_id"]
                )
                check()
                retained = _read_project_evidence(
                    connection, **scope, evidence_artifact_id=artifact_id
                )
                check()
                if retained is None:
                    fail(404)
                result = _compare_current_artifact_destination_review(
                    destination_id=destination_id,
                    current_artifact_destination_revision=destination_revision,
                    raw_artifact_destination_create=raw_artifact_destination_create,
                    connection={
                        "raw_enrollment": raw_connection_enrollment,
                        "raw_native_profile_create": raw_native_profile_create,
                        "integration_profile_id": integration_profile_id,
                        "connection_id": connection_id,
                        "current_native_revision": native_revision,
                        "raw_reservation_request": bytes(reservation[0]),
                        "reservation_request_sha256": bytes(reservation[1]).hex(),
                        "raw_reservation_record": canonical_json(reservation[2]),
                        "identity_pins": tuple(reservation[3:6]),
                        "raw_identity_record": raw_identity,
                    },
                    raw_revision=_decode(transport["bytes"]["raw_revision"]),
                    raw_payload=payload,
                    raw_manifest=_decode(transport["bytes"]["raw_manifest"]),
                    raw_registry=_decode(transport["bytes"]["raw_registry"]),
                    release_manifest_digest=imported.record["release_manifest_digest"],
                    retained=retained,
                    scope=scope,
                    head_revision=integer(head["revision"]),
                    import_receipt_sha256=imported.digest,
                    schema=schema,
                )
                check()
            check()
        owner._local()
        final_admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        require(final_admission == admission)
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result
