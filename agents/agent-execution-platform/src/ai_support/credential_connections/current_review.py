"""Original-owned current connection correspondence, never an enrollment grant."""

from __future__ import annotations

import asyncio

from ai_support.configuration_native_resources import MAX_BYTES
from ai_support.contracts import canonical_json
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import integer, require
from ai_support.deployment_control.configuration_publication import _head, _import
from ai_support.deployment_control.inputs import identity
from ai_support.domain import fail
from ai_support.native_profiles.change_drafts import _inputs
from ai_support.native_profiles.current_review import _decode, _retained_base, _transport
from ai_support.native_profiles.review_evidence import _Admission, _read_project_evidence

from .review_binding import _compare_current_connection_review, _connection_review_command


def _reservation(connection, scope, connection_id):
    return connection.execute(
        "SELECT request_bytes,request_sha256,record,identity_id,identity_generation,"
        "identity_intent_digest,configuration_revision FROM aep.credential_connections "
        "WHERE tenant_id=%s AND application_project_id=%s AND environment_id=%s "
        "AND connection_id=%s FOR SHARE",
        (
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            connection_id,
        ),
    ).fetchone()


def _disconnected(connection, scope, connection_id):
    # A new statement sees a disconnect that committed before our share lock won.
    return (
        connection.execute(
            "SELECT 1 FROM aep.connection_disconnections WHERE tenant_id=%s "
            "AND application_project_id=%s AND connection_id=%s",
            (scope["tenant_id"], scope["application_project_id"], connection_id),
        ).fetchone()
        is not None
    )


def _identity_record(connection, scope, identity_id):
    if identity_id is None:
        return None
    row = connection.execute(
        "SELECT CASE WHEN octet_length(record::text) BETWEEN 1 AND %s "
        "THEN record ELSE NULL END FROM aep.integration_identities WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s AND identity_id=%s",
        (
            MAX_BYTES,
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            identity_id,
        ),
    ).fetchone()
    if row is None:
        fail(404)
    require(type(row[0]) is dict)
    return canonical_json(row[0])


def _evidence_artifact(connection, scope, review_evidence_id):
    row = connection.execute(
        "SELECT evidence_artifact_id FROM aep.project_configuration_evidence "
        "WHERE tenant_id=%s AND application_project_id=%s AND deployment_id=%s "
        "AND environment_id=%s AND review_evidence_id=%s",
        (
            scope["tenant_id"],
            scope["application_project_id"],
            scope["deployment_id"],
            scope["environment_id"],
            review_evidence_id,
        ),
    ).fetchone()
    if row is None:
        fail(404)
    return identity(row[0])


async def _observe(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    connection_id,
    raw_connection_enrollment,
):
    original, original_identity, scope, _, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    connection_id = identity(connection_id)
    command = _connection_review_command(raw_connection_enrollment, schema=schema)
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
            # Fresh post-wait statements are essential to the disconnect fence.
            # Reject inherited isolation settings instead of silently changing them.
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
                reservation = _reservation(connection, scope, connection_id)
                check()
                if reservation is None:
                    fail(404)
                require(type(reservation[6]) is int and reservation[6] == 1)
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
                result = _compare_current_connection_review(
                    raw_enrollment=raw_connection_enrollment,
                    connection_id=connection_id,
                    raw_reservation_request=bytes(reservation[0]),
                    reservation_request_sha256=bytes(reservation[1]).hex(),
                    raw_reservation_record=canonical_json(reservation[2]),
                    identity_pins=tuple(reservation[3:6]),
                    raw_identity_record=raw_identity,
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
                    cancel_event=owner._cancel,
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
