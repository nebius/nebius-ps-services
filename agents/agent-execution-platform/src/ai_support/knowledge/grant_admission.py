"""Private, original-owned metadata admissions. No public HTTP or issuer adapter."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic_ns

from fastapi import HTTPException
from psycopg import Error
from starlette.requests import Request

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import Domain, fail, identifier
from ai_support.human_lease_records import _original
from ai_support.human_leases import _wire_time, read_corpus_grant_admin_original
from ai_support.knowledge.corpus_grant_records import SCOPE_FIELDS, _parse_record, _scalar
from ai_support.knowledge.grant_admission_records import digest, parse_admission
from ai_support.knowledge.grant_admission_sql import _runtime_catalog
from ai_support.session_activity import read_activity

# Match DomainPool._bounded_connection's ten-second transaction ceiling.
# One budget covers parsing, checkout, lock waits and final revalidation.
_REQUEST_NS = 10_000_000_000


def _require(value):
    if not value:
        fail(503)


def _scope(request, tenant, project, source, corpus):
    if type(request) is not Request:
        fail(400)
    scope = dict(zip(SCOPE_FIELDS, (tenant, project, source, corpus), strict=True))
    for value in scope.values():
        _scalar(value, "text")
    return scope


def _retained_apply(db, scope, operation):
    # The tenant write guard serializes both the missing-key and replay paths.
    # Keep missing Human originals distinguishable from a genuinely new operation.
    row = db.execute(
        """SELECT a.wire_bytes,a.wire_sha256,a.admission_id,a.actor_user_id,
                  a.command_sha256,l.wire_sha256,l.source_session_hash,l.lease_id,l.user_id
           FROM aep.knowledge_grant_admissions a
           LEFT JOIN aep.human_identity_leases l
             ON (l.tenant_id,l.lease_id)=(a.tenant_id,a.human_lease_id)
             AND l.wire_sha256=encode(sha256(l.wire_bytes),'hex')
           WHERE a.tenant_id=%s AND a.application_project_id=%s
             AND a.source_profile_id=%s AND a.corpus_id=%s
             AND a.operation_id=%s AND a.purpose='apply'""",
        (*(scope[key] for key in SCOPE_FIELDS), operation),
    ).fetchone()
    if row is None:
        return None
    wire = row[0]
    value = parse_admission(wire)
    _require(
        row[1:]
        == (
            digest(wire),
            value["admission_id"],
            value["actor_user_id"],
            value["command_sha256"],
            value["human_lease_sha256"],
            value["source_session_sha256"],
            value["human_lease_id"],
            value["actor_user_id"],
        )
    )
    _require(value["operation_id"] == operation and all(value[k] == scope[k] for k in SCOPE_FIELDS))
    return wire


def _insert(db, wire):
    value = _columns(wire)
    return db.execute(
        """INSERT INTO aep.knowledge_grant_admissions(
            tenant_id,application_project_id,source_profile_id,corpus_id,operation_id,
            admission_id,purpose,actor_user_id,human_lease_id,command_sha256,
            target_apply_admission_id,target_apply_admission_sha256,scope_digest,wire_bytes,wire_sha256
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING wire_bytes""",
        (*value, digest(canonical_json(list(value[:4]))), wire, digest(wire)),
    ).fetchone()[0]


def _columns(wire):
    value = strict_json(wire, max_bytes=131072, max_nodes=8192)
    return tuple(
        value[key]
        for key in (
            *SCOPE_FIELDS,
            "operation_id",
            "admission_id",
            "purpose",
            "actor_user_id",
            "human_lease_id",
            "command_sha256",
            "target_apply_admission_id",
            "target_apply_admission_sha256",
        )
    )


@dataclass(slots=True, repr=False)
class _Budget:
    start_ns: int
    deadline: datetime | None = None
    previous: datetime | None = None

    def check(self, now):
        elapsed = monotonic_ns() - self.start_ns
        _require(0 <= elapsed < _REQUEST_NS and (self.previous is None or self.previous <= now))
        # Round down and never move a database-clock deadline later.
        bound = now + timedelta(microseconds=(_REQUEST_NS - elapsed) // 1000)
        self.deadline = bound if self.deadline is None else min(self.deadline, bound)
        self.previous = now
        _require(self.deadline > now)
        return self.deadline


def _facts(domain, context, scope, budget):
    db = context.db
    tenant, project = scope["tenant_id"], scope["application_project_id"]
    session = context.authority.current_session
    _require(session.tenant_id == tenant and context.authority.application_project_id == project)
    current = domain.current_project_authority(
        db, tenant, session.session_id, project, content=False
    )
    if (
        current.access_state != "active"
        or "project.knowledge.manage" not in current.project_permissions
    ):
        fail(403)
    _require(current.current_session == session and current.application_project_id == project)
    human = read_corpus_grant_admin_original(
        db, domain, original_session_hash=session.session_id, application_project_id=project
    )
    lease, validated, expires = _original(human, domain.registry)
    _require(
        lease["tenant_id"] == tenant
        and lease["user_id"] == session.principal_id
        and lease["identity_provider_id"] == session.provider_id
        and lease["provider_revision"] == session.provider_revision
        and lease["authorization_revision"] <= session.authorization_revision
        and lease["recovery_generation"]
        == session.recovery_generation
        == domain.recovery.recovery_generation
        and expires == session.expires_at
    )
    idle, now = read_activity(db, tenant, session.session_id, expires, lock=True)
    _require(validated <= now < idle <= expires)
    request_deadline = budget.check(now)
    fields = dict(
        actor_user_id=session.principal_id,
        source_session_sha256=session.session_id,
        human_lease_id=lease["lease_id"],
        human_lease_sha256=digest(human),
        identity_provider_id=session.provider_id,
        provider_revision=session.provider_revision,
        principal_authorization_revision=session.authorization_revision,
        tenant_authorization_revision=current.tenant_authorization_revision,
        project_authorization_revision=current.project_authorization_revision,
        application_recovery_generation=session.recovery_generation,
        idle_expires_at=_wire_time(idle),
        human_expires_at=_wire_time(expires),
    )
    return fields, now, min(now + timedelta(seconds=30), expires, idle, request_deadline)


@dataclass(frozen=True, slots=True, repr=False)
class GrantAdmissionOwner:
    """A capture is always resolved inside a fresh bounded Domain transaction."""

    domain: Domain

    def __post_init__(self):
        if type(self.domain) is not Domain:
            raise ValueError("knowledge_grant_domain")

    def capture_apply(
        self,
        request,
        tenant_id,
        application_project_id,
        source_profile_id,
        corpus_id,
        command_bytes,
    ) -> bytes:
        budget = _Budget(monotonic_ns())
        scope = _scope(request, tenant_id, application_project_id, source_profile_id, corpus_id)
        command = _parse_record(command_bytes, "command")
        if any(command[key] != scope[key] for key in SCOPE_FIELDS):
            fail(400)
        return self._capture(request, scope, command["operation_id"], command_bytes, budget)

    def capture_observe(
        self, request, tenant_id, application_project_id, source_profile_id, corpus_id, operation_id
    ) -> bytes:
        budget = _Budget(monotonic_ns())
        scope = _scope(request, tenant_id, application_project_id, source_profile_id, corpus_id)
        _scalar(operation_id, "control")
        return self._capture(request, scope, operation_id, None, budget)

    def _capture(self, request, scope, operation, command, budget):
        domain = self.domain
        try:
            with domain.session_context(
                request,
                scope["application_project_id"],
                scope["tenant_id"],
                content=False,
                activity=False,
                _bounded=True,
                authorization_write=True,
                session_write=True,
            ) as context:
                before, _, _ = _facts(domain, context, scope, budget)
                _runtime_catalog(context.db, domain.pool.binding)
                retained = _retained_apply(context.db, scope, operation)
                prior = parse_admission(retained) if retained is not None else None
                current, now, expires = _facts(domain, context, scope, budget)
                _require(current == before)
                if prior is not None and prior["actor_user_id"] != current["actor_user_id"]:
                    fail(404)
                if command is None and prior is None:
                    fail(404)
                if command is not None and prior is not None:
                    if canonical_json(prior["command"]) != command:
                        fail(409)
                    # Even a now-expired apply is replayed byte-for-byte.
                    wire = retained
                else:
                    apply = command is not None
                    wire = canonical_json(
                        dict(
                            schema_version=1,
                            admission_id=identifier(),
                            purpose="apply" if apply else "observe",
                            **scope,
                            operation_id=operation,
                            **current,
                            admitted_at=_wire_time(now),
                            expires_at=_wire_time(expires),
                            request_expires_at=_wire_time(budget.deadline),
                            command=_parse_record(command, "command") if apply else None,
                            command_sha256=digest(command) if apply else prior["command_sha256"],
                            target_apply_admission_id=None if apply else prior["admission_id"],
                            target_apply_admission_sha256=None if apply else digest(retained),
                        )
                    )
                    parse_admission(wire, target_apply_bytes=retained)
                    _require(0 <= monotonic_ns() - budget.start_ns < _REQUEST_NS)
                    _require(_insert(context.db, wire) == wire)
                after, finished, _ = _facts(domain, context, scope, budget)
                _require(after == before and finished < expires)
            return wire
        except (Error, ValueError, OverflowError):
            raise HTTPException(status_code=503) from None

    def __reduce_ex__(self, protocol):
        raise TypeError("Private admission owner cannot be serialized")
