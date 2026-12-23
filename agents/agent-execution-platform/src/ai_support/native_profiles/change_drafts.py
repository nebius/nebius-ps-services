"""Private original-owned draft commands; no public or detached write authority."""

from __future__ import annotations

import asyncio
import copy
import re
from datetime import UTC, datetime
from urllib.parse import quote

from psycopg.types.json import Jsonb
from starlette.requests import Request

from ai_support.configuration_native_resources import (
    MAX_BYTES,
    _scalars,
    _scope,
    _select_native_revisions,
    _validate,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.transaction import tenant_transaction
from ai_support.deployment_control.configuration_inputs import closed, digest, integer, require
from ai_support.deployment_control.configuration_publication import _head
from ai_support.deployment_control.installation_database_io import validate_payload
from ai_support.domain import Domain, fail, identifier

from .change_intent import _change_selection
from .change_storage import (
    _hydrate_revision,
    _lock_head,
    _read_head,
    _read_metadata,
    _store_revision,
)
from .current_review import _compile_locked
from .review_evidence import _Admission

CREATE = "private.configuration_change.create"
REVISE = "private.configuration_change.revise"
_COMMAND_BYTES = 2 * MAX_BYTES
_RECEIPT_KEYS = ("version", "change_id", "revision", "candidate_digest", "configuration_digest")


def _change_id(value):
    require(type(value) is str)
    _scalars([value])
    return value


def _retry_key(value):
    require(type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value) is not None)
    return value


def _request(scope, operation, change_id, generation, command):
    """One canonical private encoder, also used to verify retained correspondence."""
    require(operation in (CREATE, REVISE))
    require((operation == CREATE) == (change_id is None))
    target = "private.configuration_change:" + canonical_json(
        {"version": 1, "scope": scope, "change_id": change_id}
    ).decode("utf-8")
    body = {
        "version": 1,
        "scope": scope,
        "expected_desired_generation": generation,
        "command": command,
    }
    request_digest = digest(
        canonical_json({"operation": operation, "target": target, "body": body})
    )
    return target, body, request_digest


def _location(scope, change_id, revision):
    return (
        "urn:aep:private:configuration-change:"
        + digest(canonical_json(scope))
        + ":"
        + quote(change_id, safe="")
        + ":"
        + str(revision)
    )


def _receipt(metadata):
    return {key: metadata[key] for key in _RECEIPT_KEYS}


def _inputs(owner, domain, request, tenant_id, application_project_id):
    owner._local()
    require(type(domain) is Domain and isinstance(request, Request))
    original = validate_payload(strict_json(owner._lineage.payload_raw))
    identity = original["origin"]["identity"]
    scope_tuple = _scope(tenant_id, application_project_id, identity["environment_id"])
    scope = {
        "tenant_id": scope_tuple[0],
        "application_project_id": scope_tuple[1],
        "deployment_id": identity["deployment_id"],
        "environment_id": scope_tuple[2],
    }
    require(original["binding"] == domain.pool.binding)
    return original, identity, scope, scope_tuple, copy.deepcopy(domain.registry.schema)


def _command(raw, *, revise, scope, schema):
    limit = _COMMAND_BYTES if revise else MAX_BYTES
    require(type(raw) is bytes and 0 < len(raw) <= limit)
    command = strict_json(raw, max_bytes=limit)
    require(canonical_json(command) == raw)
    _validate(
        "ConfigurationChangeUpdate" if revise else "ConfigurationChangeCreate", command, schema
    )
    prior = integer(command["expected_revision"]) if revise else None
    intent = canonical_json(command["candidate"]) if revise else raw
    selection = _change_selection(intent, scope=scope, schema=schema)
    selected = _select_native_revisions(selection, scope=scope, schema=schema)
    return command, prior, intent, selection, selected


def _replay(
    connection,
    previous,
    *,
    scope,
    operation,
    principal,
    change_id,
    prior,
    generation,
    request_sha256,
    retry_key_sha256,
    intent,
    schema,
):
    status, receipt, location, _ = previous
    require(type(status) is int and status == 200)
    closed(receipt, _RECEIPT_KEYS)
    retained_id = _change_id(receipt["change_id"])
    revision = integer(receipt["revision"])
    require(change_id is None or retained_id == change_id)
    metadata = _read_metadata(connection, scope=scope, change_id=retained_id, revision=revision)
    require(metadata is not None)
    document = metadata.document
    expected = {
        "scope": scope,
        "operation": operation,
        "principal_id": principal,
        "prior_revision": prior,
        "desired_generation": generation,
        "request_sha256": request_sha256,
        "retry_key_sha256": retry_key_sha256,
        "candidate_digest": digest(intent),
    }
    require(
        all(
            canonical_json(document[key]) == canonical_json(value)
            for key, value in expected.items()
        )
    )
    require(canonical_json(receipt) == canonical_json(_receipt(document)))
    require(location == _location(scope, retained_id, revision))
    result = _hydrate_revision(
        connection,
        scope=scope,
        change_id=retained_id,
        revision=revision,
        expected_metadata_sha256=metadata.metadata_sha256,
        schema=schema,
    )
    require(result.intent_bytes == intent)
    retained_intent = strict_json(result.intent_bytes, max_bytes=MAX_BYTES)
    command = (
        retained_intent
        if operation == CREATE
        else {"expected_revision": document["prior_revision"], "candidate": retained_intent}
    )
    _, _, reconstructed = _request(
        document["scope"],
        document["operation"],
        None if operation == CREATE else document["change_id"],
        document["desired_generation"],
        command,
    )
    require(reconstructed == request_sha256)
    return result


def _audit(domain, connection, scope, principal, change_id, revision, operation, timestamp):
    event = {
        "event_id": identifier(),
        "tenant_id": scope["tenant_id"],
        "actor_id": principal,
        "operation": operation,
        "outcome": "succeeded",
        "resource_id": change_id,
        "revision": revision,
        "occurred_at": timestamp,
        "changed_permissions": [],
    }
    domain.registry.validate("AccessAuditEvent", event)
    metadata = {"application_project_id": scope["application_project_id"]}
    key = scope["tenant_id"], scope["application_project_id"], event["event_id"]
    connection.execute(
        "INSERT INTO aep.access_audit VALUES (%s,%s,%s,%s,%s)",
        (*key, Jsonb(event), Jsonb(metadata)),
    )
    connection.execute(
        "INSERT INTO aep.access_outbox VALUES (%s,%s,%s,%s)",
        (*key, Jsonb({**event, **metadata})),
    )


async def _save(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    expected_desired_generation,
    raw_command,
    retry_key,
    operation,
    change_id=None,
):
    original, identity, scope, scope_tuple, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    generation = integer(expected_desired_generation)
    retry_key = _retry_key(retry_key)
    require(operation in (CREATE, REVISE))
    if operation == REVISE:
        change_id = _change_id(change_id)
    else:
        require(change_id is None)
    command, prior, intent, selection, selected = _command(
        raw_command, revise=operation == REVISE, scope=scope_tuple, schema=schema
    )
    target, body, request_sha256 = _request(scope, operation, change_id, generation, command)
    retry_key_sha256 = digest(retry_key.encode("utf-8"))

    def capture():
        owner._local()
        admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:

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
                session = {"tenant_id": admission.tenant, "principal_id": admission.principal}
                observed_request, previous = domain.lookup_admission(
                    connection,
                    session,
                    retry_key,
                    operation,
                    target,
                    body,
                    validate_after_lock=check,
                )
                require(observed_request == request_sha256)
                if previous is not None:
                    result = _replay(
                        connection,
                        previous,
                        scope=scope,
                        operation=operation,
                        principal=admission.principal,
                        change_id=change_id,
                        prior=prior,
                        generation=generation,
                        request_sha256=request_sha256,
                        retry_key_sha256=retry_key_sha256,
                        intent=intent,
                        schema=schema,
                    )
                    check()
                else:
                    desired_head = _head(
                        connection, scope["deployment_id"], scope["environment_id"], lock=True
                    )
                    check()
                    require(
                        desired_head is not None
                        and desired_head["desired_generation"] == generation
                    )
                    draft_head = None
                    if operation == REVISE:
                        draft_head = _lock_head(connection, scope=scope, change_id=change_id)
                        check()
                        if draft_head is None:
                            fail(404)
                        if draft_head.revision != prior:
                            fail(409)
                    compiled = _compile_locked(
                        owner,
                        connection,
                        admission=admission,
                        identity=identity,
                        deployment=scope["deployment_id"],
                        environment=scope["environment_id"],
                        scope=scope_tuple,
                        schema=schema,
                        generation=generation,
                        head=desired_head,
                        selected=selected,
                        raw_capability_selection=selection,
                        raw_configuration_change=intent,
                    )
                    check()
                    resource_id = identifier() if change_id is None else change_id
                    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                    result = _store_revision(
                        connection,
                        scope=scope,
                        change_id=resource_id,
                        expected_revision=prior,
                        principal_id=admission.principal,
                        operation=operation,
                        request_sha256=request_sha256,
                        retry_key_sha256=retry_key_sha256,
                        desired_generation=generation,
                        head_revision=compiled.base.head_revision,
                        import_receipt_sha256=compiled.base.import_receipt_sha256,
                        base_configuration_digest=compiled.base.base_configuration_digest,
                        intent_bytes=intent,
                        payload_bytes=compiled.base.candidate.payload_bytes,
                        created_at=timestamp if draft_head is None else draft_head.created_at,
                        updated_at=timestamp,
                        schema=schema,
                    )
                    check()
                    document = result.metadata.document
                    _audit(
                        domain,
                        connection,
                        scope,
                        admission.principal,
                        resource_id,
                        document["revision"],
                        operation,
                        timestamp,
                    )
                    check()
                    safe_receipt = _receipt(document)
                    location = _location(scope, resource_id, document["revision"])

                    def produce(observed):
                        require(observed == request_sha256)
                        return 200, safe_receipt, location

                    stored_receipt = domain.admitted(
                        connection,
                        session,
                        retry_key,
                        operation,
                        target,
                        body,
                        produce,
                        validate_after_lock=check,
                    )
                    require(
                        type(stored_receipt[0]) is int
                        and stored_receipt[0] == 200
                        and canonical_json(stored_receipt[1]) == canonical_json(safe_receipt)
                        and stored_receipt[2] == location
                    )
                    check()
            check()
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result


async def _read(
    owner,
    *,
    domain,
    request,
    tenant_id,
    application_project_id,
    change_id,
    revision=None,
):
    original, _, scope, _, schema = _inputs(
        owner, domain, request, tenant_id, application_project_id
    )
    change_id = _change_id(change_id)
    if revision is not None:
        revision = integer(revision)

    def capture():
        owner._local()
        admission = _Admission.capture(
            domain, request, tenant_id, application_project_id, _bounded=True
        )
        owner._local()
        require(original["binding"] == domain.pool.binding)
        with owner._original_transaction() as connection:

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
                selected_revision = revision
                if selected_revision is None:
                    head = _read_head(connection, scope=scope, change_id=change_id)
                    check()
                    if head is None:
                        fail(404)
                    selected_revision = head.revision
                metadata = _read_metadata(
                    connection, scope=scope, change_id=change_id, revision=selected_revision
                )
                check()
                if metadata is None:
                    fail(404)
                result = _hydrate_revision(
                    connection,
                    scope=scope,
                    change_id=change_id,
                    revision=selected_revision,
                    expected_metadata_sha256=metadata.metadata_sha256,
                    schema=schema,
                )
                check()
            check()
        owner._local()
        return result

    await owner._refresh()
    result = await asyncio.to_thread(capture)
    owner._local()
    return result
