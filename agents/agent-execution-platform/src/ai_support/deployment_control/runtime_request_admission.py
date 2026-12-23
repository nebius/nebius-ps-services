"""Internal create-project receipt admission on the genuine enrollment original.

No public routing, alternative operation, caller connection or supplied authority.
Creation, retained receipt and terminal source accounting share one transaction.
"""

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Event, current_thread
from time import monotonic

import psycopg
from fastapi import HTTPException
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from starlette.requests import Request

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import CurrentAuthorityError, Domain, fail
from ai_support.domain_budgets import c10_tail_storage as storage
from ai_support.domain_budgets.c10_tail_records import C10Tail
from ai_support.domain_budgets.enrollment_records import digest, require, text
from ai_support.domain_budgets.runtime_request_source_records import (
    KIND,
    OPERATION,
    check_identity,
    check_terminal_admission,
    target,
)
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition
from ai_support.local_operators.installation import lock_platform
from ai_support.security import digest as session_digest
from ai_support.session_activity import browser_activity

from .c10_source_delta import _physical_changes, _source_change_current, _source_witnesses
from .c10_source_footprint import _capture_current
from .c10_source_guard import (
    _assert_current,
    _assert_foundation,
    _clear_prephase,
    _continue_current,
    _enter_foundation,
)
from .configuration_database import _require_unsealed
from .domain_enrollment_authority import _original_owner
from .installation_database_child import _pair
from .installation_database_io import validate_payload
from .registry import _bounds, _deadline, _owner
from .runtime_request_originals import _read_originals


def _decode(domain, request, tenant, raw):
    require(isinstance(request, Request), "runtime_request_actual_request_required")
    try:
        text(tenant)
    except ValueError:
        fail(422)
    if request.method != "POST" or request.query_params or request.url.path != target(tenant):
        fail(400)
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        fail(415)
    if type(raw) is not bytes:
        fail(400)
    if len(raw) > 1024 * 1024:
        fail(413)
    try:
        value = strict_json(raw, max_bytes=1024 * 1024)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400) from None
    try:
        domain.registry.validate("AccessProjectCreate", value)
    except ValueError:
        raise HTTPException(422) from None
    return value


def _retained(stored, scope, request_sha):
    """Resolve source history before any new identity or creation predicates."""
    operation = "runtime-request:" + digest(canonical_json(scope))
    matches = []
    for raw in stored.tails:
        tail = C10Tail(raw).record
        if (
            tail["kind"] == "source"
            and tail["body"]["request"]["identity"]["operation_id"] == operation
        ):
            request = tail["body"]["request"]
            require(request["identity"]["operation_kind"] == KIND, "domain_enrollment_conflict")
            check_terminal_admission(request)
            require(
                request["identity"]["idempotency_scope"] == scope
                and request["identity"]["request_sha256"] == request_sha,
                "domain_enrollment_conflict",
            )
            matches.append((raw, request))
    require(len(matches) <= 1, "domain_enrollment_conflict")
    return matches[0] if matches else None


def _identity(connection, original, scope, command, request_sha, response):
    project = response["application_project_id"]
    rows = connection.execute(
        "SELECT event_id FROM aep.access_audit WHERE tenant_id=%s AND application_project_id=%s "
        "AND record->>'operation'='create_access_project' ORDER BY event_id LIMIT 2",
        (scope["tenant_id"], project),
    ).fetchall()
    require(len(rows) == 1, "runtime_request_audit_originals")
    scope_sha = digest(canonical_json(scope))
    identity = dict(
        deployment_id=original["deployment_id"],
        environment_id=original["environment_id"],
        tenant_id=scope["tenant_id"],
        application_project_id=project,
        operation_id="runtime-request:" + scope_sha,
        operation_kind=KIND,
        command=command,
        idempotency_scope=scope,
        idempotency_scope_sha256=scope_sha,
        request_sha256=request_sha,
        provisioning_receipt_id=response["receipt_id"],
        creation_event_id=rows[0][0],
    )
    check_identity(identity)
    return identity


def _plan(change, identity, after, retained):
    stored = change.stored
    require(stored.head is not None and stored.tails, "runtime_request_enrollment_required")
    if retained is None:
        raw = None
        request = dict(
            identity=identity,
            transition="admit",
            before=None,
            after=dict(revision=1, phase="terminal", plan_sha256=None),
            operation_state="accepted",
            blocking_codes=[],
            plan=None,
            source_before_sha256=change.before.source_sha256,
            source_after_sha256=after.source_sha256,
            changes=_source_witnesses(_physical_changes(change.before, after)),
        )
    else:
        raw, request = retained
        require(
            request["identity"] == identity and after == change.before,
            "runtime_request_replay_changed",
        )
    check_terminal_admission(request)
    return plan_source_transition(
        authority=change.authority.record,
        head=stored.head,
        tail_anchor=stored.tails[-1],
        request=request,
        previous_source_tail=None,
        operations=stored.operations,
        tails=stored.tails,
        retained_transition_tail=raw,
    )


@dataclass(slots=True, repr=False)
class _Call:
    task: object
    connection: object
    request: Request
    tenant: str
    command: dict
    token: str
    thread: object = None


@dataclass(frozen=True, repr=False)
class _Denied:
    error: HTTPException


class RuntimeRequestAdmission:
    def __init__(self, original_owner, domain, origin):
        _original_owner(original_owner)
        require(
            type(domain) is Domain and type(origin) is str and bool(origin),
            "runtime_request_dependencies_required",
        )
        self._owner, self._domain, self._origin = original_owner, domain, origin
        self._call = None

    def __repr__(self):
        return "<PrivateRuntimeRequestAdmission redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Runtime request admission cannot be serialized")

    def _check(self, call):
        owner = self._owner
        _original_owner(owner)
        require(
            self._call is call
            and type(call) is _Call
            and call.connection is owner._opened_connection
            and tuple(owner._workers) == (call.task,)
            and not call.task.done()
            and owner._busy
            and call.thread is current_thread(),
            "runtime_request_joined_execution_required",
        )

    def _activity(self, call):
        self._check(call)
        owner, connection = self._owner, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None
            and owner._current_source_lease is None
            and owner._current_source_prephase is None,
            "runtime_request_fresh_transaction_required",
        )
        payload = validate_payload(strict_json(owner._lineage.payload_raw))
        require(payload["binding"] == self._domain.pool.binding, "runtime_request_database_scope")
        started = monotonic()
        try:
            with connection.transaction():
                _bounds(connection)
                _owner(connection, payload["binding"])
                self._check(call)
                self._domain.observe_browser_activity(
                    connection, call.request, call.tenant, session_digest(call.token)
                )
                self._check(call)
                _deadline(started)
        except BaseException:
            call.request.scope.pop("aep.activity_recorded", None)
            raise

    @contextmanager
    def _transaction(self, call):
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None,
            "runtime_request_fresh_transaction_required",
        )
        try:
            with connection.transaction():
                owner._current_source_connection = connection
                foundation = _enter_foundation(owner)
                for name, value in (
                    ("aep.tenant_id", call.tenant),
                    ("aep.project_id", ""),
                    ("aep.principal_id", "session-resolution"),
                ):
                    connection.execute("SELECT set_config(%s,%s,true)", (name, value))
                row = connection.execute(
                    "SELECT authorization_revision FROM aep.tenants WHERE tenant_id=%s FOR UPDATE",
                    (call.tenant,),
                ).fetchone()
                require(row is not None, "runtime_request_tenant_unavailable")
                # Direct tenant write lock precedes session/provider/principal;
                # never acquire SHARE then upgrade during project creation.
                domain.resolve_current_session(
                    connection, call.tenant, session_digest(call.token), lock=True
                )

                def current():
                    self._check(call)
                    require(
                        domain.request_session(call.request, call.tenant)
                        == (call.tenant, call.token),
                        "runtime_request_session_changed",
                    )
                    authority = domain.current_project_authority(
                        connection,
                        call.tenant,
                        session_digest(call.token),
                        authorization_write=True,
                        session_write=True,
                    )
                    if "tenant.projects.create" not in authority.governance_permissions:
                        fail(403)
                    view = domain.session_view(authority, call.token)
                    key = domain.mutation(
                        call.request, view, "tenant.projects.create", self._origin
                    )
                    return view, key

                view, key = current()
                _assert_foundation(owner, foundation)
                lease = _continue_current(owner, foundation)
                payload = validate_payload(strict_json(lease.payload))
                require(payload["binding"] == domain.pool.binding, "runtime_request_database_scope")
                original = payload["origin"]["identity"]
                platform = original["deployment_id"], original["environment_id"]
                lock_platform(connection, platform)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present", "runtime_request_original_changed")
                    _require_unsealed(cursor, platform)

                def check():
                    _assert_current(owner, lease)
                    updated, updated_key = current()
                    require(
                        updated_key == key and updated["principal_id"] == view["principal_id"],
                        "runtime_request_session_changed",
                    )
                    return updated

                check()
                yield lease, original, key, row[0], check
                check()
        finally:
            owner._current_source_connection = owner._current_source_lease = None
            _clear_prephase(owner)
        self._check(call)

    def _execute(self, call):
        require(call.thread is None, "runtime_request_joined_execution_required")
        call.thread = current_thread()
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        if browser_activity(call.request):
            self._activity(call)
        with (
            self._transaction(call) as (lease, original, key, before_tenant, check),
            _source_change_current(owner, lease) as change,
        ):
            require(change.stored.head is not None, "runtime_request_enrollment_required")
            view = check()
            scope = dict(
                tenant_id=call.tenant,
                principal_id=view["principal_id"],
                operation=OPERATION,
                target=call.request.url.path,
                retry_key=key,
            )
            request_sha, previous = domain.lookup_admission(
                connection,
                view,
                key,
                OPERATION,
                scope["target"],
                call.command,
                validate_after_lock=check,
            )
            retained = _retained(change.stored, scope, request_sha)
            require((previous is None) == (retained is None), "runtime_request_orphan_receipt")
            if previous is None:

                def produce(actual_sha):
                    require(actual_sha == request_sha, "runtime_request_digest_changed")
                    return domain.create_project(connection, check(), call.command, actual_sha)

                result = domain.admitted(
                    connection,
                    view,
                    key,
                    OPERATION,
                    scope["target"],
                    call.command,
                    produce,
                    validate_after_lock=check,
                )
                identity = _identity(
                    connection, original, scope, call.command, request_sha, result[1]
                )
                require(
                    _read_originals(connection, identity, first=True, tenant_before=before_tenant)
                    == result[1],
                    "runtime_request_creation_originals",
                )
            else:
                result = previous
                identity = retained[1]["identity"]
                require(
                    _read_originals(connection, identity) == result[1],
                    "runtime_request_receipt_originals",
                )
            check()
            after = _capture_current(owner, lease)
            plan = _plan(change, identity, after, retained)
            storage._persist_current(owner, lease, plan, change)
            require(
                _read_originals(
                    connection, identity, first=previous is None, tenant_before=before_tenant
                )
                == result[1],
                "runtime_request_creation_originals",
            )
            check()
        self._check(call)
        return result

    async def create_access_project(self, request, tenant_id, raw_body, cancel_event):
        owner, domain = self._owner, self._domain
        _original_owner(owner)
        require(
            type(cancel_event) is Event and cancel_event is owner._cancel,
            "runtime_request_cancel_owner_required",
        )
        require(self._call is None, "runtime_request_busy")
        command = _decode(domain, request, tenant_id, raw_body)
        tenant, token = domain.request_session(request, tenant_id)

        async def operation():
            await asyncio.sleep(0)
            await owner._refresh()
            payload = validate_payload(strict_json(owner._lineage.payload_raw))
            require(payload["binding"] == domain.pool.binding, "runtime_request_database_scope")
            call = _Call(
                asyncio.current_task(), owner._opened_connection, request, tenant, command, token
            )
            self._call = call
            try:
                return await asyncio.to_thread(self._execute, call)
            except CurrentAuthorityError as error:
                return _Denied(HTTPException(error.status))
            except HTTPException as error:
                return _Denied(error)
            finally:
                self._call = None

        result = await owner._invoke(operation)
        if type(result) is _Denied:
            raise result.error
        return result
