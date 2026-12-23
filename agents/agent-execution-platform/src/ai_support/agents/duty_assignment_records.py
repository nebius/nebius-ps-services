"""SQL-only assignment participant inside the existing rank-one authority owner."""

from dataclasses import asdict, dataclass
from datetime import datetime

from psycopg.types.json import Jsonb

from ai_support._protected_key import check_cancelled
from ai_support.agents import duty_assignments as wire
from ai_support.agents.duty_policy import DutyPolicyError, require, sha
from ai_support.agents.duty_policy_records import DutyPolicyAuthority, read_current_duty_policy
from ai_support.contracts import canonical_json, strict_json
from ai_support.db.binding import check_identity
from ai_support.domain import fail, identifier

_ISSUER = object()
_KEYS = {
    "schema_version",
    "receipt",
    "session_original",
    "server_contract_identity",
    "recovery_generation",
    "tenant_authorization_revision",
    "project_authorization_revision",
    "database_binding_sha256",
    "policy_original_sha256",
}


class AssignmentRestartRequired(DutyPolicyError):
    """Membership changed; abort the enclosing transaction and rediscover at rank one."""


def _fresh(authority, *, write=False):
    require(type(authority) is DutyPolicyAuthority)
    now = authority.fresh(write=write)
    check_identity(authority.db, authority.domain.pool.binding, "runtime")
    check_cancelled(authority.cancel_event)
    return now


def _head(authority, root_id, *, lock=None):
    return authority.db.execute(
        "SELECT assignment_id,assignment_revision FROM aep.duty_assignment_heads "
        "WHERE tenant_id=%s AND application_project_id=%s AND root_agent_definition_id=%s"
        + (" FOR " + lock if lock else ""),
        (authority.tenant, authority.project, root_id),
    ).fetchone()


def _lock_assignment(authority, root_id, *, write):
    scope = canonical_json(
        ["mandatory-duty-assignment", authority.tenant, authority.project, root_id]
    ).decode()
    function = "pg_advisory_xact_lock" if write else "pg_advisory_xact_lock_shared"
    authority.db.execute(f"SELECT {function}(hashtextextended(%s,0))", (scope,))
    _fresh(authority, write=write)
    head = _head(authority, root_id, lock="UPDATE" if write else "SHARE")
    _fresh(authority, write=write)
    return head


def _agents(authority, refs, *, current):
    """Complete immutable membership is known before taking any rank-five lock."""
    identities = [wire.identifier(ref["agent_definition_id"]) for ref in refs]
    require(len(identities) == 3 and len(set(identities)) == 3)
    for identity in sorted(
        identities,
        key=lambda item: (authority.tenant.encode(), authority.project.encode(), item.encode()),
    ):
        row = authority.db.execute(
            "SELECT revision FROM aep.agent_definition_heads WHERE tenant_id=%s AND application_project_id=%s AND agent_definition_id=%s FOR SHARE",
            (authority.tenant, authority.project, identity),
        ).fetchone()
        _fresh(authority)
        if row is None:
            fail(404)
    return _read_agents(authority, refs, current=current)


def _read_agents(authority, refs, *, current):
    result = []
    for index, ref in enumerate(refs):
        row = authority.db.execute(
            "SELECT h.revision,h.state,d.candidate_digest,d.created_by,d.settings,p.access_state "
            "FROM aep.agent_definition_heads h JOIN aep.agent_definitions d "
            "USING(tenant_id,application_project_id,agent_definition_id) "
            "JOIN aep.principals p ON p.tenant_id=d.tenant_id AND p.principal_id=d.created_by "
            "WHERE h.tenant_id=%s AND h.application_project_id=%s AND h.agent_definition_id=%s AND d.revision=%s",
            (authority.tenant, authority.project, ref["agent_definition_id"], ref["revision"]),
        ).fetchone()
        require(row is not None)
        head, state, stored_digest, author, settings, access = row
        require(state != "disabled" and access == "active")
        require(stored_digest == ref["candidate_digest"] == sha(canonical_json(settings)))
        if current or index == 0:
            require(head == ref["revision"])
        if "author_principal_id" in ref:
            require(author == ref["author_principal_id"])
        result.append({**ref, "author_principal_id": author})
    require(
        result[0]["author_principal_id"]
        not in {
            result[1]["author_principal_id"],
            result[2]["author_principal_id"],
        }
    )
    return result


def _policy_pin(authority, policy):
    row = authority.db.execute(
        "SELECT original_bytes,original_sha256 FROM aep.duty_policy_originals "
        "WHERE tenant_id=%s AND application_project_id=%s AND publication_id=%s AND head_revision=1",
        (authority.tenant, authority.project, policy["publication_id"]),
    ).fetchone()
    require(row is not None and sha(bytes(row[0])) == row[1])
    return row[1]


def _original(authority, root_id, head):
    row = authority.db.execute(
        "SELECT original_bytes,original_sha256,record FROM aep.duty_assignment_originals "
        "WHERE tenant_id=%s AND application_project_id=%s AND root_agent_definition_id=%s AND assignment_id=%s AND assignment_revision=%s",
        (authority.tenant, authority.project, root_id, *head),
    ).fetchone()
    require(row is not None)
    raw, digest, record = bytes(row[0]), row[1], row[2]
    require(0 < len(raw) <= 65536 and sha(raw) == digest)
    value = strict_json(raw, max_bytes=65536, max_nodes=512)
    require(
        type(value) is dict
        and set(value) == _KEYS
        and value == record
        and canonical_json(value) == raw
    )
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    response = value["receipt"]
    wire.receipt(response)
    authority.domain.registry.validate("MandatoryDutyAssignmentReceipt", response)
    require((response["assignment_id"], response["assignment_revision"]) == head)
    require(
        (
            response["tenant_id"],
            response["application_project_id"],
            response["root"]["agent_definition_id"],
        )
        == (authority.tenant, authority.project, root_id)
    )
    for key in ("tenant_authorization_revision", "project_authorization_revision"):
        wire.revision(value[key], minimum=0)
    require(canonical_json(value["server_contract_identity"]) == authority.identity_bytes)
    require(value["database_binding_sha256"] == sha(canonical_json(authority.domain.pool.binding)))
    require(value["recovery_generation"] == authority.domain.recovery.recovery_generation)
    session = value["session_original"]
    require(
        type(session) is dict
        and set(session) == set(asdict(authority.context.authority.current_session))
    )
    require(
        session["principal_id"] == response["publisher_principal_id"]
        and session["tenant_id"] == authority.tenant
    )
    require(session["recovery_generation"] == value["recovery_generation"])
    wire.revision(session["provider_revision"], minimum=0)
    wire.revision(session["authorization_revision"], minimum=0)
    retained = authority.db.execute(
        "SELECT s.principal_id,s.identity_provider_id,s.provider_revision,s.expires_at,p.issuer,p.subject "
        "FROM aep.sessions s JOIN aep.principals p USING(tenant_id,principal_id) "
        "WHERE s.tenant_id=%s AND s.session_hash=%s",
        (authority.tenant, session["session_id"]),
    ).fetchone()
    require(
        retained
        == (
            session["principal_id"],
            session["provider_id"],
            session["provider_revision"],
            datetime.fromisoformat(session["expires_at"]),
            session["issuer"],
            session["subject"],
        )
    )
    return value


@dataclass(frozen=True, slots=True, init=False, repr=False)
class CurrentDutyAssignment:
    """Immutable transaction-bound authored facts, without execution authority."""

    original_bytes: bytes
    authority: DutyPolicyAuthority

    def __init__(self, issuer, raw, authority):
        require(issuer is _ISSUER)
        object.__setattr__(self, "original_bytes", raw)
        object.__setattr__(self, "authority", authority)

    def __reduce__(self):
        raise TypeError("Current assignment facts are not serializable")

    def recheck(self):
        response = strict_json(self.original_bytes)
        _fresh(self.authority)
        refs = [response[key] for key in ("root", "reviewer", "verifier")]
        _read_agents(self.authority, refs, current=False)
        policy = strict_json(read_current_duty_policy(self.authority).original_bytes)
        require(
            response["policy_publication_id"] == policy["publication_id"]
            and response["policy_sha256"] == policy["policy_sha256"]
        )
        require(
            _head(self.authority, response["root"]["agent_definition_id"])
            == (response["assignment_id"], response["assignment_revision"])
        )
        _fresh(self.authority)
        return self


def read_current_duty_assignment(authority, root_id):
    """Discover, lock and reread. Changed membership requires a fresh transaction."""
    wire.identifier(root_id)
    _fresh(authority)
    provisional = _head(authority, root_id)
    if provisional is None:
        fail(404)
    original = _original(authority, root_id, provisional)
    response = original["receipt"]
    refs = [response[key] for key in ("root", "reviewer", "verifier")]
    _agents(authority, refs, current=False)
    policy = strict_json(read_current_duty_policy(authority).original_bytes)
    head = _lock_assignment(authority, root_id, write=False)
    if head != provisional:
        raise AssignmentRestartRequired(
            "Assignment membership changed; restart enclosing transaction"
        )
    require(_original(authority, root_id, head) == original)
    require(
        response["policy_publication_id"] == policy["publication_id"]
        and response["policy_sha256"] == policy["policy_sha256"]
    )
    require(original["policy_original_sha256"] == _policy_pin(authority, policy))
    result = CurrentDutyAssignment(_ISSUER, wire.receipt(response), authority)
    result.recheck()
    return result


def publish_assignment(authority, root_id, value):
    value = wire.command(root_id, value)
    _fresh(authority, write=True)
    refs = [
        {
            "agent_definition_id": root_id,
            "revision": value["root_revision"],
            "candidate_digest": value["root_candidate_digest"],
        },
        value["reviewer"],
        value["verifier"],
    ]
    selected = _agents(authority, refs, current=True)
    policy = strict_json(read_current_duty_policy(authority).original_bytes)
    require(
        (
            value["expected_policy_publication_id"],
            value["expected_policy_head_revision"],
            value["expected_policy_sha256"],
        )
        == (policy["publication_id"], policy["head_revision"], policy["policy_sha256"])
    )
    head = _lock_assignment(authority, root_id, write=True)
    expected = value["expected_assignment_revision"]
    require((0 if head is None else head[1]) == expected and expected < wire.MAX_REVISION)
    selected = _read_agents(authority, refs, current=True)
    current = authority.context.authority
    now = _fresh(authority, write=True)
    response = {
        "assignment_id": identifier(),
        "tenant_id": authority.tenant,
        "application_project_id": authority.project,
        "assignment_revision": expected + 1,
        **dict(zip(("root", "reviewer", "verifier"), selected, strict=True)),
        "policy_publication_id": policy["publication_id"],
        "policy_head_revision": policy["head_revision"],
        "policy_sha256": policy["policy_sha256"],
        "publisher_principal_id": current.current_session.principal_id,
        "recorded_at": now.isoformat(),
        "state": "assigned_intent",
    }
    wire.receipt(response)
    authority.domain.registry.validate("MandatoryDutyAssignmentReceipt", response)
    session = asdict(current.current_session)
    session["expires_at"] = session["expires_at"].isoformat()
    original = {
        "schema_version": 1,
        "receipt": response,
        "session_original": session,
        "server_contract_identity": strict_json(authority.identity_bytes),
        "recovery_generation": current.current_session.recovery_generation,
        "tenant_authorization_revision": current.tenant_authorization_revision,
        "project_authorization_revision": current.project_authorization_revision,
        "database_binding_sha256": sha(canonical_json(authority.domain.pool.binding)),
        "policy_original_sha256": _policy_pin(authority, policy),
    }
    raw = canonical_json(original)
    require(len(raw) <= 65536)
    inserted = authority.db.execute(
        "INSERT INTO aep.duty_assignment_originals(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision,original_bytes,original_sha256,record) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            authority.tenant,
            authority.project,
            root_id,
            response["assignment_id"],
            expected + 1,
            raw,
            sha(raw),
            Jsonb(original),
        ),
    )
    require(inserted.rowcount == 1)
    if head is None:
        changed = authority.db.execute(
            "INSERT INTO aep.duty_assignment_heads(tenant_id,application_project_id,root_agent_definition_id,assignment_id,assignment_revision) VALUES(%s,%s,%s,%s,1)",
            (authority.tenant, authority.project, root_id, response["assignment_id"]),
        )
    else:
        changed = authority.db.execute(
            "UPDATE aep.duty_assignment_heads SET assignment_id=%s,assignment_revision=%s WHERE tenant_id=%s AND application_project_id=%s AND root_agent_definition_id=%s AND assignment_id=%s AND assignment_revision=%s",
            (
                response["assignment_id"],
                expected + 1,
                authority.tenant,
                authority.project,
                root_id,
                *head,
            ),
        )
    require(changed.rowcount == 1)
    _read_agents(authority, refs, current=True)
    read_current_duty_policy(authority)
    _fresh(authority, write=True)
    return response
