"""Internal browser admission on genuine original-owned SQL and source custody.

This owner mounts no route and creates no enrollment or runtime authority.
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
from ai_support.domain_budgets.enrollment_records import digest, require
from ai_support.domain_budgets.model_draft_source_records import check_terminal_admission, target
from ai_support.domain_budgets.source_tail_transitions import plan_source_transition
from ai_support.local_operators.installation import lock_platform
from ai_support.model_configurations.service import ModelConfigurations, validate_save
from ai_support.model_connections.service import validate_identity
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
from .model_draft_originals import MAX_ORIGINAL_BYTES, _read_originals
from .registry import _bounds, _deadline, _owner


def _decode(domain, request, tenant, project, configuration, raw):
    """Validate untrusted transport data before SQL or receipt lookup."""
    require(isinstance(request, Request), "model_draft_request_required")
    if (
        type(tenant) is not str
        or type(project) is not str
        or (configuration is not None and type(configuration) is not str)
    ):
        fail(422)
    validate_identity(tenant)
    validate_identity(project)
    if request.method != "POST" or request.query_params:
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
        domain.registry.validate(
            "ProjectModelConfigurationCreate"
            if configuration is None
            else "ProjectModelConfigurationRevision",
            value,
        )
    except ValueError:
        raise HTTPException(422) from None
    validate_save(value, configuration)
    route = target(
        dict(
            tenant_id=tenant,
            application_project_id=project,
            configuration_id=configuration,
            action="create" if configuration is None else "revise",
        )
    )
    if request.url.path != route:
        fail(400)
    return value


def _revision(connection, tenant, project, configuration, revision):
    row = connection.execute(
        "SELECT CASE WHEN octet_length(convert_to(to_jsonb(r)::text,'UTF8'))<=%s "
        "THEN to_jsonb(r) ELSE NULL END FROM aep.project_model_revisions r "
        "WHERE tenant_id=%s AND application_project_id=%s AND configuration_id=%s AND revision=%s",
        (MAX_ORIGINAL_BYTES, tenant, project, configuration, revision),
    ).fetchone()
    require(row is not None and row[0] is not None, "model_draft_originals")
    return row[0]


def _identity(connection, original, scope, request_sha, value, record, configuration):
    """Reconstruct hashes from actual immutable originals, never supplied claims."""
    revision = _revision(
        connection,
        scope["tenant_id"],
        record["application_project_id"],
        record["configuration_id"],
        record["revision"],
    )
    expected = value["expected_revision"] if configuration is not None else 0
    previous = (
        _revision(
            connection,
            scope["tenant_id"],
            record["application_project_id"],
            configuration,
            expected,
        )
        if configuration is not None
        else None
    )
    scope_sha = digest(canonical_json(scope))
    result = dict(
        deployment_id=original["deployment_id"],
        environment_id=original["environment_id"],
        tenant_id=scope["tenant_id"],
        application_project_id=record["application_project_id"],
        configuration_id=record["configuration_id"],
        configuration_revision=record["revision"],
        operation_id="model-draft:" + scope_sha,
        operation_kind="model_draft",
        candidate_digest=record["candidate_digest"],
        action="create" if configuration is None else "revise",
        expected_revision=expected,
        request_sha256=request_sha,
        revision_sha256=digest(canonical_json(revision)),
        predecessor_sha256=digest(canonical_json(previous)) if previous is not None else None,
        idempotency_scope=scope,
        idempotency_scope_sha256=scope_sha,
    )
    require(_read_originals(connection, result) == record, "model_draft_receipt_originals")
    return result


def _plan(change, identity, after, *, replay):
    stored = change.stored
    require(stored.head is not None and stored.tails, "model_draft_enrollment_required")
    matches = []
    for raw in stored.tails:
        retained = C10Tail(raw).record
        if retained["kind"] == "source":
            request = retained["body"]["request"]
            if request["identity"]["operation_id"] == identity["operation_id"]:
                matches.append((raw, request))
    if replay:
        require(
            len(matches) == 1 and matches[0][1]["identity"] == identity,
            "model_draft_receipt_tail_missing",
        )
        retained, request = matches[0]
        check_terminal_admission(request)
    else:
        require(not matches, "domain_enrollment_conflict")
        retained = None
        request = dict(
            identity=identity,
            transition="admit",
            before=None,
            after=dict(revision=1, phase="terminal", plan_sha256=None),
            operation_state="succeeded",
            blocking_codes=[],
            plan=None,
            source_before_sha256=change.before.source_sha256,
            source_after_sha256=after.source_sha256,
            changes=_source_witnesses(_physical_changes(change.before, after)),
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
        retained_transition_tail=retained,
    )


@dataclass(slots=True, repr=False)
class _Call:
    task: object
    connection: object
    request: Request
    tenant: str
    project: str
    configuration: str | None
    value: dict
    token: str
    thread: object = None


@dataclass(frozen=True, repr=False)
class _Denied:
    error: HTTPException


class ModelDraftAdmission:
    """Closed internal owner; an actual Request is data, not a permission projection."""

    def __init__(self, original_owner, domain, approvals, origin):
        _original_owner(original_owner)
        require(
            type(domain) is Domain
            and (approvals is None or type(approvals) is bytes)
            and type(origin) is str
            and bool(origin),
            "model_draft_dependencies_required",
        )
        self._owner, self._domain = original_owner, domain
        self._approvals, self._origin = approvals, origin
        self._call = None

    def __repr__(self):
        return "<PrivateModelDraftAdmission redacted>"

    def __reduce_ex__(self, protocol):
        raise TypeError("Model draft admission cannot be serialized")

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
            "model_draft_joined_execution_required",
        )

    def _activity(self, call):
        """Commit canonical activity before acquiring any admission foundation locks."""
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None
            and owner._current_source_lease is None
            and owner._current_source_prephase is None,
            "model_draft_fresh_transaction_required",
        )
        payload = validate_payload(strict_json(owner._lineage.payload_raw))
        require(payload["binding"] == domain.pool.binding, "model_draft_database_scope")
        started = monotonic()
        try:
            with connection.transaction():
                _bounds(connection)
                _owner(connection, payload["binding"])
                self._check(call)
                domain.observe_browser_activity(
                    connection, call.request, call.tenant, session_digest(call.token)
                )
                self._check(call)
                _deadline(started)
        except BaseException:
            # Domain marks its nested transaction complete before our outer commit.
            # A rollback or uncertain commit must not suppress a later observation.
            call.request.scope.pop("aep.activity_recorded", None)
            raise
        self._check(call)

    @contextmanager
    def _transaction(self, call):
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        require(
            type(connection) is psycopg.Connection
            and not connection.closed
            and connection.info.transaction_status == TransactionStatus.IDLE
            and owner._current_source_connection is None,
            "model_draft_fresh_transaction_required",
        )
        try:
            with connection.transaction():
                owner._current_source_connection = connection
                prephase = _enter_foundation(owner)
                for name, value in (
                    ("aep.tenant_id", call.tenant),
                    ("aep.project_id", call.project),
                    ("aep.principal_id", "session-resolution"),
                ):
                    connection.execute("SELECT set_config(%s,%s,true)", (name, value))
                connection.execute(
                    "SELECT tenant_id FROM aep.tenants WHERE tenant_id=%s FOR SHARE", (call.tenant,)
                )
                session = connection.execute(
                    "SELECT principal_id,identity_provider_id FROM aep.sessions "
                    "WHERE tenant_id=%s AND session_hash=%s FOR SHARE",
                    (call.tenant, session_digest(call.token)),
                ).fetchone()
                if session is None:
                    fail(401)
                for statement, parameters in (
                    (
                        "SELECT identity_provider_id FROM aep.identity_providers WHERE tenant_id=%s AND identity_provider_id=%s FOR SHARE",
                        (call.tenant, session[1]),
                    ),
                    (
                        "SELECT principal_id FROM aep.principals WHERE tenant_id=%s AND principal_id=%s FOR SHARE",
                        (call.tenant, session[0]),
                    ),
                    (
                        "SELECT application_project_id FROM aep.access_projects WHERE tenant_id=%s AND application_project_id=%s FOR SHARE",
                        (call.tenant, call.project),
                    ),
                ):
                    connection.execute(statement, parameters)
                    _assert_foundation(owner, prephase)

                def current():
                    self._check(call)
                    if domain.request_session(call.request, call.tenant) != (
                        call.tenant,
                        call.token,
                    ):
                        fail(401)
                    actual = connection.execute(
                        "SELECT principal_id,identity_provider_id FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
                        (call.tenant, session_digest(call.token)),
                    ).fetchone()
                    if actual != session:
                        fail(401)
                    authority = domain.current_project_authority(
                        connection,
                        call.tenant,
                        session_digest(call.token),
                        call.project,
                        content=True,
                    )
                    if "project.models.manage" not in authority.project_permissions:
                        fail(403)
                    if (
                        authority.current_session.principal_id != session[0]
                        or authority.current_session.provider_id != session[1]
                    ):
                        fail(401)
                    view = domain.session_view(authority, call.token)
                    key = domain.mutation(call.request, view, "project.models.manage", self._origin)
                    return view, key

                view, key = current()
                _assert_foundation(owner, prephase)
                lease = _continue_current(owner, prephase)
                payload = validate_payload(strict_json(lease.payload))
                original = payload["origin"]["identity"]
                platform = original["deployment_id"], original["environment_id"]
                lock_platform(connection, platform)
                with connection.cursor(row_factory=dict_row) as cursor:
                    require(_pair(cursor, payload) == "present", "model_draft_original_changed")
                    _require_unsealed(cursor, platform)

                def check():
                    _assert_current(owner, lease)
                    updated, updated_key = current()
                    if updated_key != key or updated["principal_id"] != view["principal_id"]:
                        fail(401)
                    return updated

                check()
                yield lease, original, key, check
                check()
        finally:
            owner._current_source_connection = owner._current_source_lease = None
            _clear_prephase(owner)
        self._check(call)

    def _execute(self, call):
        require(call.thread is None, "model_draft_joined_execution_required")
        call.thread = current_thread()
        self._check(call)
        owner, domain, connection = self._owner, self._domain, call.connection
        if browser_activity(call.request):
            self._activity(call)
        self._check(call)
        with (
            self._transaction(call) as (lease, original, key, check),
            _source_change_current(owner, lease) as change,
        ):
            require(change.stored.head is not None, "model_draft_enrollment_required")
            session = check()
            service = ModelConfigurations(
                connection, domain, session, call.project, self._approvals
            )
            operation = (
                "create_" if call.configuration is None else "revise_"
            ) + "project_model_configuration"
            scope = dict(
                tenant_id=call.tenant,
                principal_id=session["principal_id"],
                operation=operation,
                target=call.request.url.path,
                retry_key=key,
            )
            request_sha = digest(
                canonical_json(dict(operation=operation, target=scope["target"], body=call.value))
            )
            created = False

            def recheck():
                service.session = check()

            def save(actual_digest):
                nonlocal created
                require(actual_digest == request_sha, "model_draft_request_changed")
                created = True
                return service.save(call.value, call.configuration)

            result = domain.admitted(
                connection,
                session,
                key,
                operation,
                scope["target"],
                call.value,
                save,
                validate_after_lock=recheck,
            )
            recheck()
            service.authorize_result(result[1])
            identity = _identity(
                connection,
                original,
                scope,
                request_sha,
                call.value,
                result[1],
                call.configuration,
            )
            after = _capture_current(owner, lease)
            plan = _plan(change, identity, after, replay=not created)
            storage._persist_current(owner, lease, plan, change)
            require(
                _read_originals(connection, identity) == result[1], "model_draft_receipt_originals"
            )
            recheck()
            service.authorize_result(result[1])
        self._check(call)
        return result

    async def execute(
        self, request, tenant_id, application_project_id, configuration_id, raw_body, cancel_event
    ):
        owner, domain = self._owner, self._domain
        _original_owner(owner)
        require(
            type(cancel_event) is Event and cancel_event is owner._cancel,
            "model_draft_cancel_owner_required",
        )
        require(self._call is None, "model_draft_busy")
        value = _decode(
            domain, request, tenant_id, application_project_id, configuration_id, raw_body
        )
        tenant, token = domain.request_session(request, tenant_id)

        async def operation():
            await asyncio.sleep(0)
            await owner._refresh()
            original = validate_payload(strict_json(owner._lineage.payload_raw))
            require(original["binding"] == domain.pool.binding, "model_draft_database_scope")
            call = _Call(
                asyncio.current_task(),
                owner._opened_connection,
                request,
                tenant,
                application_project_id,
                configuration_id,
                value,
                token,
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
