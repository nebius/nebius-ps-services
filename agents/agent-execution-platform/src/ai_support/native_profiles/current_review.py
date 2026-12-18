"""Private current-base native review composition; no publication or disclosure grant."""

from __future__ import annotations

import asyncio
import base64
import copy
from dataclasses import dataclass, field

from starlette.requests import Request

from ai_support.configuration_admission import _record
from ai_support.configuration_native_resources import (
    MAX_BYTES,
    NativeReviewCandidate,
    _compile_native_resource_reviews,
    _scope,
    _select_native_revisions,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import (
    LOADER_BYTES,
    LOADER_PUBLIC,
    CanonicalRecord,
    PublicationLoaderInputs,
    closed,
    digest,
    integer,
    require,
)
from ai_support.deployment_control.configuration_publication import _head, _import
from ai_support.deployment_control.installation_database_io import validate_payload
from ai_support.domain import Domain, fail

from .change_intent import _change_selection, _check_change_context
from .review_compilation import _read_revision
from .review_evidence import _Admission

_TRANSPORT_BYTES = 32 * 1024**2


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentNativeReviewCandidate:
    """Detached private observation; the head may advance immediately after release."""

    deployment_id: str
    scope: tuple[str, str, str]
    desired_generation: int
    head_revision: int
    import_receipt_sha256: str
    base_configuration_digest: str
    base_commit_sha: str
    candidate: NativeReviewCandidate
    qualified_for_runtime: bool = field(default=False, init=False)

    def __repr__(self):
        return "<CurrentNativeReviewCandidate redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private native review candidates cannot be serialized")


@dataclass(frozen=True, slots=True, repr=False)
class _CurrentConfigurationChangeCandidate:
    """Exact private native-only intent observation, never persistence authority."""

    base: _CurrentNativeReviewCandidate
    intent_bytes: bytes
    candidate_digest: str
    configuration_digest: str
    qualified_for_runtime: bool = field(default=False, init=False)

    def __repr__(self):
        return "<CurrentConfigurationChangeCandidate redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Private configuration change candidates cannot be serialized")


def _decode(encoded):
    require(type(encoded) is str and 0 < len(encoded) <= 4 * ((MAX_BYTES + 2) // 3))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ValueError("current_native_review_encoding") from None
    require(0 < len(raw) <= MAX_BYTES)
    require(base64.b64encode(raw).decode("ascii") == encoded)
    return raw


def _transport(loader):
    require(type(loader) is PublicationLoaderInputs)
    raw = loader.transport_bytes
    require(type(raw) is bytes and 0 < len(raw) <= _TRANSPORT_BYTES)
    transport = strict_json(raw, max_bytes=_TRANSPORT_BYTES)
    closed(transport, ("bytes", "public", "artifacts"))
    require(canonical_json(transport) == raw)
    closed(transport["bytes"], LOADER_BYTES)
    closed(transport["public"], LOADER_PUBLIC)
    require(type(transport["artifacts"]) is dict and len(transport["artifacts"]) <= 120)
    return transport


def _retained_base(imported, loader, *, deployment, environment, generation, recovery):
    """Validate consumed retained originals without executing signature or provider I/O."""
    require(type(imported) is CanonicalRecord)
    transport = _transport(loader)
    public = transport["public"]
    record = imported.record
    require(
        record["schema_version"] == 1
        and type(record["schema_version"]) is int
        and record["deployment_id"] == deployment
        and record["environment_id"] == environment
        and record["recovery_generation"] == recovery
        and record["qualified_for_runtime"] is False
        and public["expected_deployment_id"] == deployment
        and public["expected_environment_id"] == environment
    )
    desired = record["desired_revision"]
    _record("DesiredConfigurationRevision", desired)
    require(
        integer(desired["generation"]) == generation
        and desired["environment_id"] == environment
        and desired["repository_binding_id"] == public["expected_repository_binding_id"]
    )
    revision = strict_json(_decode(transport["bytes"]["raw_revision"]), max_bytes=MAX_BYTES)
    require(revision == desired)
    payload = _decode(transport["bytes"]["raw_payload"])
    require(digest(payload) == desired["configuration_digest"])
    # The import also retains the reconstructed profile identity. Check that
    # correspondence, but feed only original signed payload bytes to the compiler.
    profile = strict_json(payload, max_bytes=MAX_BYTES)
    bindings = profile["spec"]["configuration_repositories"]
    identities = [row["binding_id"] for row in bindings]
    matching = [
        row
        for row in bindings
        if row["binding_id"] == desired["repository_binding_id"]
        and row["environment_id"] == environment
    ]
    require(
        profile["metadata"]["name"] == deployment
        and len(identities) == len(set(identities))
        and len(matching) == 1
    )
    profile["spec"]["configuration_digest"] = desired["configuration_digest"]
    profile["spec"]["release_manifest_digest"] = record["release_manifest_digest"]
    require(digest(canonical_json(profile)) == record["profile_sha256"])
    return payload, desired


async def _compile(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    expected_desired_generation,
    raw_capability_selection,
):
    return await _compile_current(
        owner,
        domain=domain,
        request=request,
        tenant_id=tenant_id,
        application_project_id=application_project_id,
        expected_desired_generation=expected_desired_generation,
        raw_capability_selection=raw_capability_selection,
    )


async def _compile_change(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    expected_desired_generation,
    raw_configuration_change,
):
    return await _compile_current(
        owner,
        domain=domain,
        request=request,
        tenant_id=tenant_id,
        application_project_id=application_project_id,
        expected_desired_generation=expected_desired_generation,
        raw_configuration_change=raw_configuration_change,
    )


def _compile_locked(
    owner,
    connection,
    *,
    admission,
    identity,
    deployment,
    environment,
    scope,
    schema,
    generation,
    head,
    selected,
    raw_capability_selection,
    raw_configuration_change,
):
    """Compile on the original transaction while its desired-head lock is held."""
    require(head is not None and head["desired_generation"] == generation)
    revision = integer(head["revision"])
    recovery = connection.execute(
        "SELECT recovery_generation FROM aep.local_platforms "
        "WHERE deployment_id=%s AND environment_id=%s",
        (deployment, environment),
    ).fetchone()
    require(
        recovery is not None
        and recovery[0] == identity["recovery_generation"]
        and head["recovery_generation"] == recovery[0]
    )
    imported, loader = _import(connection, deployment, environment, generation)
    payload, desired = _retained_base(
        imported,
        loader,
        deployment=deployment,
        environment=environment,
        generation=generation,
        recovery=recovery[0],
    )
    if raw_configuration_change is not None:
        transport = _transport(loader)
        _check_change_context(
            raw_configuration_change,
            raw_payload=payload,
            raw_manifest=_decode(transport["bytes"]["raw_manifest"]),
            raw_registry=_decode(transport["bytes"]["raw_registry"]),
            desired_revision=desired,
            release_manifest_digest=imported.record["release_manifest_digest"],
            scope=scope,
            schema=schema,
        )
    admission.check(connection)
    owner._local()
    revisions, used = [], 0
    for binding in selected:
        observed = _read_revision(connection, binding)
        admission.check(connection)
        owner._local()
        if observed is None:
            fail(404)
        used += len(observed.configuration_bytes)
        require(used <= MAX_BYTES)
        revisions.append(observed)
    candidate = _compile_native_resource_reviews(
        raw_payload=payload,
        raw_selection=raw_capability_selection,
        scope=scope,
        revisions=tuple(revisions),
        schema=schema,
    )
    admission.check(connection)
    owner._local()
    result = _CurrentNativeReviewCandidate(
        deployment,
        scope,
        generation,
        revision,
        imported.digest,
        desired["configuration_digest"],
        desired["commit_sha"],
        candidate,
    )
    if raw_configuration_change is not None:
        result = _CurrentConfigurationChangeCandidate(
            result,
            raw_configuration_change,
            digest(raw_configuration_change),
            digest(candidate.payload_bytes),
        )
    return result


async def _compile_current(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    expected_desired_generation,
    raw_capability_selection=None,
    raw_configuration_change=None,
):
    owner._local()
    require(type(domain) is Domain and isinstance(request, Request))
    generation = integer(expected_desired_generation)
    require((raw_capability_selection is None) != (raw_configuration_change is None))
    original = validate_payload(strict_json(owner._lineage.payload_raw))
    identity = original["origin"]["identity"]
    deployment, environment = identity["deployment_id"], identity["environment_id"]
    scope = _scope(tenant_id, application_project_id, environment)
    schema = copy.deepcopy(domain.registry.schema)
    if raw_configuration_change is not None:
        raw_capability_selection = _change_selection(
            raw_configuration_change, scope=scope, schema=schema
        )
    require(
        type(raw_capability_selection) is bytes and 0 < len(raw_capability_selection) <= MAX_BYTES
    )
    selected = _select_native_revisions(raw_capability_selection, scope=scope, schema=schema)
    require(original["binding"] == domain.pool.binding)

    def capture():
        owner._local()
        admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:
            with tenant_transaction(
                connection,
                tenant_id=tenant_id,
                application_project_id=application_project_id,
                principal_id="session-resolution",
            ):
                admission.check(connection)
                owner._local()
                head = _head(connection, deployment, environment, lock=True)
                admission.check(connection)
                owner._local()
                result = _compile_locked(
                    owner,
                    connection,
                    admission=admission,
                    identity=identity,
                    deployment=deployment,
                    environment=environment,
                    scope=scope,
                    schema=schema,
                    generation=generation,
                    head=head,
                    selected=selected,
                    raw_capability_selection=raw_capability_selection,
                    raw_configuration_change=raw_configuration_change,
                )
            admission.check(connection)
            owner._local()
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result
