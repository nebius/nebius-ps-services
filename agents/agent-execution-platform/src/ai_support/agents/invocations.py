"""Authenticated invocation custody. No successful activation or model execution."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from threading import Event
from urllib.parse import quote

from psycopg.types.json import Jsonb

from ai_support.agents.duty_assignment_records import (
    _original as assignment_original,
)
from ai_support.agents.duty_assignment_records import (
    _read_agents,
    read_current_duty_assignment,
)
from ai_support.agents.duty_policy import DutyPolicyError
from ai_support.agents.duty_policy_records import DutyPolicyAuthority, duty_policy_authority
from ai_support.agents.invocation_records import (
    AgentInvocationHead,
    AgentInvocationOriginal,
    InvocationError,
    command,
    require,
    sha,
    time_text,
    timestamp,
)
from ai_support.agents.invocation_records import (
    identifier as checked_identifier,
)
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import check_identity
from ai_support.domain import fail, identifier

_ISSUER = object()


def _human(current):
    session = current.current_session
    return {
        "principal_id": session.principal_id,
        "session_hash": session.session_id,
        "identity_provider_id": session.provider_id,
        "provider_revision": session.provider_revision,
        "principal_authorization_revision": session.authorization_revision,
        "tenant_authorization_revision": current.tenant_authorization_revision,
        "project_authorization_revision": current.project_authorization_revision,
        "recovery_generation": session.recovery_generation,
        "original_session_expires_at": time_text(session.expires_at),
        "identity_validated_at": time_text(current.identity_validated_at),
    }


@dataclass(frozen=True, slots=True, repr=False, init=False)
class CurrentAgentInvocationAuthority:
    """Issued only by the actual route transaction below; never a supplied DTO."""

    _duty: DutyPolicyAuthority

    def __init__(self, issuer, duty):
        require(issuer is _ISSUER and type(duty) is DutyPolicyAuthority)
        object.__setattr__(self, "_duty", duty)

    def __reduce__(self):
        raise TypeError("Invocation authority is not serializable")

    @property
    def db(self):
        return self._duty.db

    @property
    def tenant(self):
        return self._duty.tenant

    @property
    def project(self):
        return self._duty.project

    def fresh(self):
        now = self._duty.fresh()
        check_identity(self.db, self._duty.domain.pool.binding, "runtime")
        return now

    def manage(self):
        now = self.fresh()
        if "project.agents.manage" not in self._duty.context.authority.project_permissions:
            fail(403)
        return now


def _authority(value):
    require(type(value) is CurrentAgentInvocationAuthority)
    value.fresh()
    return value


def _storage(authority):
    row = authority.db.execute(
        "SELECT to_regclass('aep.agent_invocation_originals'),to_regclass('aep.agent_invocation_heads')"
    ).fetchone()
    if row is None or any(value is None for value in row):
        fail(409)  # Explicit custody installation is a prerequisite, never created here.


def _stored(authority, identity, root_id=None):
    checked_identifier(identity)
    row = authority.db.execute(
        "SELECT original_bytes,original_sha256 FROM aep.agent_invocation_originals WHERE tenant_id=%s AND application_project_id=%s AND invocation_id=%s",
        (authority.tenant, authority.project, identity),
    ).fetchone()
    if row is None:
        fail(404)
    original = AgentInvocationOriginal(bytes(row[0]))
    value = original.record
    require(
        (
            value["tenant_id"],
            value["application_project_id"],
            value["invocation_id"],
            value["original_sha256"],
        )
        == (authority.tenant, authority.project, identity, row[1])
    )
    if root_id is not None and value["canonical_target"] != root_id:
        fail(404)
    return original


def _head(authority, identity, *, lock=False):
    row = authority.db.execute(
        "SELECT revision,state,original_sha256,cancellation_generation,result_version_id,result_version_sha256,updated_at FROM aep.agent_invocation_heads WHERE tenant_id=%s AND application_project_id=%s AND invocation_id=%s"
        + (" FOR UPDATE" if lock else ""),
        (authority.tenant, authority.project, identity),
    ).fetchone()
    authority.fresh()
    require(row is not None)
    return AgentInvocationHead.from_mapping(
        {
            "schema_version": 1,
            "tenant_id": authority.tenant,
            "application_project_id": authority.project,
            "invocation_id": identity,
            **dict(
                zip(
                    (
                        "revision",
                        "state",
                        "original_sha256",
                        "cancellation_generation",
                        "result_version_id",
                        "result_version_sha256",
                    ),
                    row[:-1],
                    strict=True,
                )
            ),
            "updated_at": time_text(row[-1]),
        }
    )


def _assignment(authority, root_id):
    duty = authority._duty
    if (
        authority.db.execute(
            "SELECT 1 FROM aep.agent_definition_heads WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s",
            (authority.tenant, authority.project, root_id),
        ).fetchone()
        is None
    ):
        fail(404)
    if (
        authority.db.execute(
            "SELECT 1 FROM aep.duty_assignment_heads WHERE tenant_id=%s AND application_project_id=%s AND root_agent_definition_id=%s",
            (authority.tenant, authority.project, root_id),
        ).fetchone()
        is None
    ):
        fail(409)
    current = read_current_duty_assignment(duty, root_id)
    response = strict_json(current.original_bytes)
    refs = [response[slot] for slot in ("root", "reviewer", "verifier")]
    # Assignment intent permits pinned historical duties; invocation admission
    # requires all three exact current revisions under the same ordered locks.
    _read_agents(duty, refs, current=True)
    for ref in refs:
        settings = authority.db.execute(
            "SELECT settings FROM aep.agent_definitions WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s AND revision=%s",
            (authority.tenant, authority.project, ref["agent_definition_id"], ref["revision"]),
        ).fetchone()[0]
        require(settings["helpers"] == [] and settings["scorer_selection"] is None)
    original = assignment_original(
        duty, root_id, (response["assignment_id"], response["assignment_revision"])
    )
    require(response["root"]["author_principal_id"] != response["publisher_principal_id"])
    authority.manage()
    return current, original


def _pending_lock(authority, root_id):
    scope = canonical_json(
        ["agent-activation-invocation", authority.tenant, authority.project, root_id]
    ).decode()
    authority.db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (scope,))
    authority.manage()
    row = authority.db.execute(
        "SELECT invocation_id FROM aep.agent_invocation_heads WHERE tenant_id=%s AND application_project_id=%s AND canonical_target=%s AND state='pending' FOR UPDATE",
        (authority.tenant, authority.project, root_id),
    ).fetchone()
    authority.manage()
    return None if row is None else row[0]


def _terminal(authority, identity, state, now):
    require(state in {"expired", "canceled"})
    changed = authority.db.execute(
        "UPDATE aep.agent_invocation_heads SET revision=2,state=%s,cancellation_generation=%s,updated_at=%s WHERE tenant_id=%s AND application_project_id=%s AND invocation_id=%s AND revision=1 AND state='pending'",
        (state, int(state == "canceled"), now, authority.tenant, authority.project, identity),
    )
    require(changed.rowcount == 1)


def admit_invocation(authority, root_id, value):
    """Private route participant; all identity and authority come from its owner."""
    _authority(authority).manage()
    checked_identifier(root_id)
    command(value)
    _storage(authority)
    assignment, assignment_record = _assignment(authority, root_id)
    response = strict_json(assignment.original_bytes)
    root = response["root"]
    require(
        (root["revision"], root["candidate_digest"])
        == (value["expected_revision"], value["candidate_digest"])
    )
    active = authority.db.execute(
        "SELECT active_revision FROM aep.agent_definition_heads WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s",
        (authority.tenant, authority.project, root_id),
    ).fetchone()
    require(active is not None and active[0] != root["revision"])
    pending = _pending_lock(authority, root_id)
    now = authority.manage()
    if pending is not None:
        previous = _stored(authority, pending, root_id)
        if timestamp(previous.record["expires_at"]) > now:
            fail(409)
        _terminal(authority, pending, "expired", now)
    assignment.recheck()
    _read_agents(
        authority._duty, [response[slot] for slot in ("root", "reviewer", "verifier")], current=True
    )
    now = authority.manage()
    current = authority._duty.context.authority
    expires = min(now + timedelta(seconds=120), current.current_session.expires_at)
    require(now < expires)
    request_bytes = canonical_json(value)
    authority._duty.domain.registry.validate("AgentDefinitionCommand", value)
    original = AgentInvocationOriginal.create(
        {
            "schema_version": 1,
            "kind": "agent_activation_invocation",
            "invocation_id": identifier(),
            "tenant_id": authority.tenant,
            "application_project_id": authority.project,
            "canonical_target": root_id,
            "request_bytes": request_bytes,
            "request_sha256": sha(request_bytes),
            **{slot: response[slot] for slot in ("root", "reviewer", "verifier")},
            "assignment_id": response["assignment_id"],
            "assignment_revision": response["assignment_revision"],
            "assignment_original_sha256": sha(canonical_json(assignment_record)),
            "policy_publication_id": response["policy_publication_id"],
            "policy_original_sha256": assignment_record["policy_original_sha256"],
            "server_contract_identity_sha256": sha(authority._duty.identity_bytes),
            "human": _human(current),
            "created_at": time_text(now),
            "expires_at": time_text(expires),
        }
    )
    record = original.record
    inserted = authority.db.execute(
        "INSERT INTO aep.agent_invocation_originals(tenant_id,application_project_id,invocation_id,canonical_target,original_bytes,original_sha256,record,request_bytes,created_at,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            authority.tenant,
            authority.project,
            record["invocation_id"],
            root_id,
            original.canonical_bytes,
            record["original_sha256"],
            Jsonb(record),
            request_bytes,
            now,
            expires,
        ),
    )
    require(inserted.rowcount == 1)
    inserted = authority.db.execute(
        "INSERT INTO aep.agent_invocation_heads(tenant_id,application_project_id,invocation_id,canonical_target,original_sha256,revision,state,cancellation_generation,updated_at) VALUES(%s,%s,%s,%s,%s,1,'pending',0,%s)",
        (
            authority.tenant,
            authority.project,
            record["invocation_id"],
            root_id,
            record["original_sha256"],
            now,
        ),
    )
    require(inserted.rowcount == 1)
    assignment.recheck()
    _read_agents(
        authority._duty, [response[slot] for slot in ("root", "reviewer", "verifier")], current=True
    )
    require(authority.manage() < expires)
    return original


def cancel_disabled_invocations(authority, identity):
    """After the definition owner disables its locked head, in that transaction."""
    _authority(authority).manage()
    checked_identifier(identity)
    _storage(authority)
    rows = authority.db.execute(
        "SELECT h.invocation_id FROM aep.agent_invocation_heads h JOIN aep.agent_invocation_originals o USING(tenant_id,application_project_id,invocation_id) WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.state='pending' AND %s IN (o.record->'root'->>'agent_definition_id',o.record->'reviewer'->>'agent_definition_id',o.record->'verifier'->>'agent_definition_id') ORDER BY convert_to(h.invocation_id,'UTF8') FOR UPDATE OF h",
        (authority.tenant, authority.project, identity),
    ).fetchall()
    for (invocation_id,) in rows:
        _terminal(authority, invocation_id, "canceled", authority.manage())
    authority.manage()


def read_current_invocation(authority, identity):
    """Current protected original only; no binding adapter or model authority."""
    _authority(authority).manage()
    _storage(authority)
    original = _stored(authority, identity)
    value = original.record
    # The concrete caller's authenticated original human must still correspond.
    require(value["human"] == _human(authority._duty.context.authority))
    require(value["server_contract_identity_sha256"] == sha(authority._duty.identity_bytes))
    assignment, record = _assignment(authority, value["canonical_target"])
    require(sha(canonical_json(record)) == value["assignment_original_sha256"])
    require(record["policy_original_sha256"] == value["policy_original_sha256"])
    response = strict_json(assignment.original_bytes)
    require(all(value[slot] == response[slot] for slot in ("root", "reviewer", "verifier")))
    head = _head(authority, identity, lock=True).record
    require(
        head["state"] == "pending"
        and head["cancellation_generation"] == 0
        and head["original_sha256"] == value["original_sha256"]
    )
    require(authority.manage() < timestamp(value["expires_at"]))
    return original


class InvocationRoutes:
    """Concrete authenticated command/read owner; no caller authority context."""

    def __init__(self, domain, origin, cancel_event):
        require(type(cancel_event) is Event)
        self.domain, self.origin, self.cancel_event = domain, origin, cancel_event

    @contextmanager
    def _context(self, request, tenant, project, *, mutation):
        with self.domain.session_context(
            request, project, tenant, content=True, activity=False, _bounded=True
        ) as context:
            key = (
                self.domain.mutation(request, context.view, "project.agents.manage", self.origin)
                if mutation
                else None
            )
            duty = duty_policy_authority(self.domain, context, cancel_event=self.cancel_event)
            authority = CurrentAgentInvocationAuthority(_ISSUER, duty)
            authority.manage() if mutation else authority.fresh()
            yield authority, key
            authority.manage() if mutation else authority.fresh()

    def activate(self, request, tenant, project, root_id, value):
        command(value)
        checked_identifier(root_id)
        try:
            with self._context(request, tenant, project, mutation=True) as (authority, key):
                original = None

                def produce(_):
                    nonlocal original
                    original = admit_invocation(authority, root_id, value)
                    return (
                        202,
                        original.receipt,
                        request.url.path.removesuffix("/activate")
                        + "/activation-invocations/"
                        + quote(original.record["invocation_id"], safe=""),
                    )

                result = self.domain.admitted(
                    authority.db,
                    authority._duty.context.view,
                    key,
                    "activate_project_agent",
                    request.url.path,
                    value,
                    produce,
                    validate_after_lock=authority.manage,
                )
                require(result[0] == 202)
                saved = _stored(authority, result[1]["invocation_id"], root_id)
                require(saved.receipt == result[1])
                self.domain.registry.validate("AgentInvocationReceipt", result[1])
                result = result[0], saved.receipt, result[2], result[3]
                # Historical replay returns the immutable receipt, even terminal.
                if original is not None:
                    read_current_invocation(authority, original.record["invocation_id"])
                authority.manage()
            return result
        except (DutyPolicyError, InvocationError):
            fail(409)

    def read(self, request, tenant, project, root_id, identity):
        checked_identifier(root_id)
        checked_identifier(identity)
        try:
            with self._context(request, tenant, project, mutation=False) as (authority, _):
                _storage(authority)
                original = _stored(authority, identity, root_id)
                head = _head(authority, identity)
                require(head.record["original_sha256"] == original.record["original_sha256"])
                result = {"receipt": original.receipt, "head": head.public}
                self.domain.registry.validate("AgentInvocationView", result)
                authority.fresh()
            return result
        except (DutyPolicyError, InvocationError):
            fail(409)

    def disable(self, request, tenant, project, root_id, value):
        from ai_support.agents.service import AgentDrafts

        command(value)
        checked_identifier(root_id)
        try:
            with self._context(request, tenant, project, mutation=True) as (authority, key):
                service = AgentDrafts(
                    authority.db, self.domain, authority._duty.context.view, project
                )

                def produce(_):
                    result = service.disable(value, root_id, authority.manage)
                    cancel_disabled_invocations(authority, root_id)
                    return result

                result = self.domain.admitted(
                    authority.db,
                    authority._duty.context.view,
                    key,
                    "disable_project_agent",
                    request.url.path,
                    value,
                    produce,
                    validate_after_lock=authority.manage,
                )
                authority.manage()
            return result
        except (DutyPolicyError, InvocationError):
            fail(409)
