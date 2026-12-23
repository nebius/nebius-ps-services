"""Original-owned current repository correspondence, never source authority."""

from __future__ import annotations

import asyncio

from ai_support.configuration_native_resources import MAX_BYTES, _RepositoryRevision
from ai_support.contracts import canonical_json
from ai_support.credential_connections.current_review import (
    _disconnected,
    _evidence_artifact,
    _identity_record,
    _reservation,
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
    RepositoryReviewBindingError,
    _compare_current_repository_review,
    _repository_review_commands,
)


def _repository_head(connection, scope, repository_id):
    return connection.execute(
        "SELECT revision FROM aep.repository_heads WHERE tenant_id=%s "
        "AND application_project_id=%s AND environment_id=%s AND repository_id=%s FOR SHARE",
        (
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            repository_id,
        ),
    ).fetchone()


def _repository_revision(connection, scope, repository_id, revision):
    row = connection.execute(
        "SELECT tenant_id,application_project_id,environment_id,repository_id,revision,"
        "CASE WHEN octet_length(configuration_bytes) BETWEEN 1 AND %s "
        "THEN configuration_bytes ELSE NULL END,configuration_digest,connection_id,"
        "provider_api_connection_id,"
        "CASE WHEN octet_length(record::text) BETWEEN 1 AND %s THEN record ELSE NULL END "
        "FROM aep.repository_revisions WHERE tenant_id=%s AND application_project_id=%s "
        "AND environment_id=%s AND repository_id=%s AND revision=%s",
        (
            MAX_BYTES,
            MAX_BYTES,
            scope["tenant_id"],
            scope["application_project_id"],
            scope["environment_id"],
            repository_id,
            revision,
        ),
    ).fetchone()
    if row is None:
        return None
    require(type(row[5]) in {bytes, memoryview} and type(row[9]) is dict)
    return _RepositoryRevision(*row[:5], bytes(row[5]), *row[6:9], canonical_json(row[9]))


async def _observe(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    repository_id,
    raw_repository_binding_create,
    transport_integration_profile_id,
    raw_transport_native_profile_create,
    raw_transport_connection_enrollment,
    provider_integration_profile_id=None,
    raw_provider_native_profile_create=None,
    raw_provider_connection_enrollment=None,
):
    original, original_identity, scope, _, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    repository_id = identity(repository_id)
    configuration, command, _ = _repository_review_commands(
        raw_repository_binding_create=raw_repository_binding_create,
        raw_transport_native_profile_create=raw_transport_native_profile_create,
        raw_transport_enrollment=raw_transport_connection_enrollment,
        raw_provider_native_profile_create=raw_provider_native_profile_create,
        raw_provider_enrollment=raw_provider_connection_enrollment,
        schema=schema,
    )
    roles = {
        "transport": {
            "integration_profile_id": identity(transport_integration_profile_id),
            "connection_id": identity(configuration["connection_id"]),
            "raw_native_profile_create": raw_transport_native_profile_create,
            "raw_enrollment": raw_transport_connection_enrollment,
        }
    }
    provider_values = (
        provider_integration_profile_id,
        raw_provider_native_profile_create,
        raw_provider_connection_enrollment,
    )
    if configuration["provider_api_connection_id"] is None:
        if any(value is not None for value in provider_values):
            raise RepositoryReviewBindingError("repository_review_binding")
    else:
        if any(value is None for value in provider_values):
            raise RepositoryReviewBindingError("repository_review_binding")
        roles["provider"] = {
            "integration_profile_id": identity(provider_integration_profile_id),
            "connection_id": identity(configuration["provider_api_connection_id"]),
            "raw_native_profile_create": raw_provider_native_profile_create,
            "raw_enrollment": raw_provider_connection_enrollment,
        }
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
                check()
                originals = _transport(loader)
                check()
                repository_head = _repository_head(connection, scope, repository_id)
                check()
                if repository_head is None:
                    fail(404)
                repository_revision = _repository_revision(
                    connection, scope, repository_id, integer(repository_head[0])
                )
                check()
                if repository_revision is None:
                    fail(404)

                # Acquire all profile heads before any reservation, independently
                # of role order; the existing revision writers use this same order.
                profile_ids = sorted({role["integration_profile_id"] for role in roles.values()})
                connection_ids = sorted({role["connection_id"] for role in roles.values()})
                native_heads, native_revisions, reservations = {}, {}, {}
                for profile_id in profile_ids:
                    native_heads[profile_id] = _native_head(connection, scope, profile_id)
                    check()
                    if native_heads[profile_id] is None:
                        fail(404)
                for profile_id in profile_ids:
                    native_revisions[profile_id] = _native_revision(
                        connection, scope, profile_id, integer(native_heads[profile_id][0])
                    )
                    check()
                    if native_revisions[profile_id] is None:
                        fail(404)
                for connection_id in connection_ids:
                    reservations[connection_id] = _reservation(connection, scope, connection_id)
                    check()
                    row = reservations[connection_id]
                    if row is None:
                        fail(404)
                    require(type(row[6]) is int and row[6] == 1)

                # Separate statements observe fences committed before our locks
                # won. All selected heads and reservations stay held through exit.
                for profile_id in profile_ids:
                    disabled = _disabled(connection, scope, profile_id)
                    check()
                    if disabled:
                        fail(409)
                for connection_id in connection_ids:
                    disconnected = _disconnected(connection, scope, connection_id)
                    check()
                    if disconnected:
                        fail(409)
                captured_roles = {}
                for name, role in roles.items():
                    row = reservations[role["connection_id"]]
                    raw_identity = _identity_record(connection, scope, row[3])
                    check()
                    captured_roles[name] = {
                        **role,
                        "current_native_revision": native_revisions[role["integration_profile_id"]],
                        "raw_reservation_request": bytes(row[0]),
                        "reservation_request_sha256": bytes(row[1]).hex(),
                        "raw_reservation_record": canonical_json(row[2]),
                        "identity_pins": tuple(row[3:6]),
                        "raw_identity_record": raw_identity,
                    }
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
                result = _compare_current_repository_review(
                    repository_id=repository_id,
                    raw_repository_binding_create=raw_repository_binding_create,
                    current_repository_revision=repository_revision,
                    transport=captured_roles["transport"],
                    provider=captured_roles.get("provider"),
                    raw_revision=_decode(originals["bytes"]["raw_revision"]),
                    raw_payload=payload,
                    raw_manifest=_decode(originals["bytes"]["raw_manifest"]),
                    raw_registry=_decode(originals["bytes"]["raw_registry"]),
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
