"""Live human prerequisite only: no Run admission, publication or service authority."""

from __future__ import annotations

import os
import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from weakref import WeakKeyDictionary

from fastapi import Request
from fastapi.routing import APIRoute
from psycopg import Connection
from psycopg.pq import TransactionStatus

from ai_support import human_lease_records, human_leases
from ai_support.db.pool import DomainPool
from ai_support.domain import Domain
from ai_support.runs.owner_records import RunOriginalHumanReference, _encode_run_owner_record

_OPERATION = "create_project_run"
_TEMPLATE = "/v1/tenants/{tenant_id}/projects/{application_project_id}/runs"
_PERMISSIONS = ("project.agents.read", "project.models.use", "project.runs.create")


class RunHumanAuthorityError(ValueError):
    def __init__(self):
        super().__init__("run_human_authority_unavailable")


def _require(condition):
    if not condition:
        raise RunHumanAuthorityError()


def _request_target(request, tenant, project):
    _require(type(request) is Request)
    for value in (tenant, project):
        _require(type(value) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value))
    target = f"/v1/tenants/{tenant}/projects/{project}/runs"
    scope = request.scope
    route = scope.get("route")
    _require(
        type(route) is APIRoute
        and route.operation_id == _OPERATION
        and route.path == _TEMPLATE
        and route.methods == {"POST"}
        and scope.get("endpoint") is route.endpoint
        and scope.get("type") == "http"
        and scope.get("scheme") == "https"
        and scope.get("method") == "POST"
        and scope.get("path") == target
        and scope.get("raw_path") == target.encode("ascii")
        and scope.get("query_string") == b""
        and not scope.get("root_path")
        and scope.get("path_params") == {"tenant_id": tenant, "application_project_id": project}
    )
    for name in ("origin", "x-csrf-token"):
        _require(len(request.headers.getlist(name)) == 1)
    return target


@dataclass(slots=True, repr=False)
class _State:
    domain: Domain
    request: Request
    connection: Connection
    tenant: str
    project: str
    origin: str
    target: str
    session_hash: str
    view: dict
    headers: tuple
    transaction: str
    pid: int
    thread: int
    lease: bytes | None = None
    reference: RunOriginalHumanReference | None = None
    encoded_reference: bytes | None = None


_STATES = WeakKeyDictionary()


def _live(state):
    db = state.connection
    _require(
        os.getpid() == state.pid
        and threading.get_ident() == state.thread
        and type(db) is Connection
        and not db.closed
        and db.info.transaction_status == TransactionStatus.INTRANS
    )
    _require(
        db.execute(
            "SELECT pg_current_xact_id()::text, current_setting('aep.tenant_id',true), "
            "current_setting('aep.principal_id',true), current_setting('aep.project_id',true)"
        ).fetchone()
        == (state.transaction, state.tenant, state.view["principal_id"], state.project)
    )


def _current(state):
    _live(state)
    domain, db = state.domain, state.connection
    _require(_request_target(state.request, state.tenant, state.project) == state.target)
    _require(tuple(state.request.scope["headers"]) == state.headers)
    # Domain owns sealed session authentication and mutation headers. Its view
    # supplies only the CSRF binding here; permissions below are resolved anew.
    domain.mutation(state.request, state.view, "project.runs.create", state.origin)
    raw = human_leases.read_browser_original(
        db, domain, original_session_hash=state.session_hash, application_project_id=state.project
    )
    original, validated, expires = human_lease_records._original(raw, domain.registry)
    authority = domain.current_project_authority(
        db, state.tenant, state.session_hash, state.project, content=True
    )
    current = authority.current_session
    _require(
        authority.access_state == "active"
        and set(_PERMISSIONS) <= authority.project_permissions
        and current.tenant_id == original["tenant_id"] == state.tenant
        and current.principal_id == original["user_id"] == state.view["principal_id"]
        and current.session_id == state.session_hash
        and current.provider_id == original["identity_provider_id"]
        and current.provider_revision == original["provider_revision"]
        and current.recovery_generation == original["recovery_generation"]
        and current.recovery_generation == domain.recovery.recovery_generation
        and current.authorization_revision >= original["authorization_revision"]
        and authority.identity_validated_at == validated
        and current.expires_at == expires
    )
    # The lease reader joins original authorization revision to immutable
    # session metadata. Current principal revision can legitimately advance.
    reference = RunOriginalHumanReference(
        1,
        state.tenant,
        state.project,
        current.principal_id,
        state.session_hash,
        current.provider_id,
        current.provider_revision,
        current.recovery_generation,
        original["expires_at"],
        original["validated_at"],
        authority.tenant_authorization_revision,
        authority.project_authorization_revision,
        _OPERATION,
        state.target,
        _PERMISSIONS,
    )
    encoded = _encode_run_owner_record(reference, registry=domain.registry)
    if state.lease is not None:
        _require(raw == state.lease and encoded == state.encoded_reference)
    # Use wall time after all SQL waits. No recheck can replace the retained
    # original or renew its deadline with a newer current session expiry.
    _live(state)
    domain.check_activity(db, state.tenant, state.session_hash, expires)
    _require(db.execute("SELECT clock_timestamp()").fetchone()[0] < expires)
    return raw, reference, encoded


class CurrentRunHumanEvidence:
    """Process/thread/transaction-bound evidence, invalidated on every exit."""

    __slots__ = ("__weakref__",)

    def __new__(cls, *args, **kwargs):
        raise RunHumanAuthorityError()

    def __repr__(self):
        return "CurrentRunHumanEvidence()"

    def __reduce_ex__(self, protocol):
        raise RunHumanAuthorityError()

    def __copy__(self):
        raise RunHumanAuthorityError()

    def __deepcopy__(self, memo):
        raise RunHumanAuthorityError()

    def _state(self):
        _require(type(self) is CurrentRunHumanEvidence)
        state = _STATES.get(self)
        _require(state is not None)
        try:
            _live(state)
        except BaseException:
            _STATES.pop(self, None)
            raise
        return state

    @property
    def connection(self):
        return self._state().connection

    @property
    def reference(self):
        return self._state().reference

    @property
    def reference_bytes(self):
        return self._state().encoded_reference

    @property
    def lease_bytes(self):
        return self._state().lease

    def recheck(self):
        state = self._state()
        try:
            _current(state)
        except BaseException:
            _STATES.pop(self, None)
            raise


@contextmanager
def run_human_context(domain, request, *, tenant_id, application_project_id, origin):
    """Own current SQL custody; no caller-supplied facts or cancellation signal."""
    _require(type(domain) is Domain and type(domain.pool) is DomainPool)
    _require(type(origin) is str and bool(origin))
    target = _request_target(request, tenant_id, application_project_id)
    with domain.session_context(
        request, application_project_id, tenant_id, content=True, activity=False, _bounded=True
    ) as context:
        db = context.db
        _require(type(db) is Connection and db.info.transaction_status == TransactionStatus.INTRANS)
        state = _State(
            domain,
            request,
            db,
            tenant_id,
            application_project_id,
            origin,
            target,
            context.authority.current_session.session_id,
            context.view,
            tuple(request.scope["headers"]),
            db.execute("SELECT pg_current_xact_id()::text").fetchone()[0],
            os.getpid(),
            threading.get_ident(),
        )
        state.lease, state.reference, state.encoded_reference = _current(state)
        evidence = object.__new__(CurrentRunHumanEvidence)
        _STATES[evidence] = state
        try:
            yield evidence
            evidence.recheck()
        finally:
            _STATES.pop(evidence, None)
