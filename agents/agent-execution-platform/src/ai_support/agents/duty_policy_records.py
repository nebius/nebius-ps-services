"""Original policy custody and SQL-only current facts inside genuine authority."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from threading import Event

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from ai_support._protected_key import check_cancelled
from ai_support.agents.duty_policy import catalog_identity, load_duty_policy, require, sha
from ai_support.contracts import canonical_json, strict_json
from ai_support.domain import CurrentAuthorityError, Domain, SessionContext, fail, identifier

_ISSUER = object()
_ORIGINAL_KEYS = {
    "schema_version",
    "receipt",
    "policy_raw_sha256",
    "catalog_raw_sha256",
    "catalog_canonical_sha256",
    "server_contract_identity",
    "session_original",
    "recovery_generation",
    "tenant_authorization_revision",
    "project_authorization_revision",
}


@dataclass(frozen=True, slots=True, init=False, repr=False)
class DutyPolicyAuthority:
    """Private transaction-bound authority; a public DTO cannot construct it."""

    domain: Domain
    context: SessionContext
    transaction_id: str
    cancel_event: Event
    identity_bytes: bytes

    def __init__(self, issuer, domain, context, transaction_id, cancel_event):
        require(issuer is _ISSUER)
        for key, value in (
            ("domain", domain),
            ("context", context),
            ("transaction_id", transaction_id),
            ("cancel_event", cancel_event),
            ("identity_bytes", canonical_json(domain.identity)),
        ):
            object.__setattr__(self, key, value)

    def __reduce__(self):
        raise TypeError("Transaction authority is not serializable")

    @property
    def db(self):
        return self.context.db

    @property
    def tenant(self):
        return self.context.authority.current_session.tenant_id

    @property
    def project(self):
        return self.context.authority.application_project_id

    def fresh(self, *, write=False):
        check_cancelled(self.cancel_event)
        require(self.db.info.transaction_status == TransactionStatus.INTRANS)
        row = self.db.execute(
            "SELECT pg_current_xact_id()::text,current_setting('aep.tenant_id',true),current_setting('aep.project_id',true),current_setting('aep.principal_id',true)"
        ).fetchone()
        original = self.context.authority
        require(
            row
            == (
                self.transaction_id,
                self.tenant,
                self.project,
                original.current_session.principal_id,
            )
        )
        require(canonical_json(self.domain.identity) == self.identity_bytes)
        try:
            current = self.domain.current_project_authority(
                self.db,
                self.tenant,
                original.current_session.session_id,
                self.project,
                content=True,
            )
        except CurrentAuthorityError as error:
            fail(error.status)
        require(current == original)
        if "project.agents.read" not in current.project_permissions or (
            write and "tenant.agent.manage" not in current.governance_permissions
        ):
            fail(403)
        require(
            current.current_session.recovery_generation == self.domain.recovery.recovery_generation
        )
        check_cancelled(self.cancel_event)
        return self.db.execute("SELECT clock_timestamp()").fetchone()[0]


def duty_policy_authority(domain, context, *, cancel_event):
    """Mint at authority rank 1, before agent/policy/assignment/defaults locks.

    The enclosing authenticated Domain context owns the connection and commit.
    Reload every current grant rather than accepting a session-view projection.
    """
    require(
        type(domain) is Domain and type(context) is SessionContext and type(cancel_event) is Event
    )
    db, original = context.db, context.authority
    require(db.info.transaction_status == TransactionStatus.INTRANS)
    require(
        type(original.application_project_id) is str
        and 0 < len(original.application_project_id) <= 512
    )
    current = original.current_session
    # Domain already holds tenant and session guards. Complete provider,
    # principal and project guards before the caller takes later resources.
    for table, key, identity in (
        ("identity_providers", "identity_provider_id", current.provider_id),
        ("principals", "principal_id", current.principal_id),
        ("access_projects", "application_project_id", original.application_project_id),
    ):
        row = db.execute(
            f"SELECT {key} FROM aep.{table} WHERE tenant_id=%s AND {key}=%s FOR SHARE",
            (current.tenant_id, identity),
        ).fetchone()
        require(row is not None)
    authority = DutyPolicyAuthority(
        _ISSUER,
        domain,
        context,
        db.execute("SELECT pg_current_xact_id()::text").fetchone()[0],
        cancel_event,
    )
    authority.fresh()
    return authority


def _lock(authority, *, write):
    require(type(authority) is DutyPolicyAuthority)
    authority.fresh(write=write)
    scope = canonical_json(
        [
            "mandatory-duty-policy",
            authority.tenant,
            authority.project,
            "mandatory-duty-assignment-v1",
        ]
    ).decode()
    function = "pg_advisory_xact_lock" if write else "pg_advisory_xact_lock_shared"
    authority.db.execute(f"SELECT {function}(hashtextextended(%s,0))", (scope,))
    authority.fresh(write=write)
    head = authority.db.execute(
        "SELECT publication_id,head_revision,state FROM aep.duty_policy_heads WHERE tenant_id=%s AND application_project_id=%s AND policy_id='mandatory-duty-assignment-v1' "
        + ("FOR UPDATE" if write else "FOR SHARE"),
        (authority.tenant, authority.project),
    ).fetchone()
    authority.fresh(write=write)
    return head


def _original(authority, publication_id, revision):
    row = authority.db.execute(
        "SELECT original_bytes,original_sha256,record,policy_bytes,policy_sha256,publisher_principal_id,session_hash,recorded_at,state FROM aep.duty_policy_originals WHERE tenant_id=%s AND application_project_id=%s AND publication_id=%s AND head_revision=%s",
        (authority.tenant, authority.project, publication_id, revision),
    ).fetchone()
    require(row is not None)
    raw, digest, record, policy_bytes, policy_digest, publisher, session_id, recorded, state = row
    raw, policy_bytes = bytes(raw), bytes(policy_bytes)
    require(0 < len(raw) <= 65536 and sha(raw) == digest)
    value = strict_json(raw, max_bytes=65536, max_nodes=512)
    require(
        type(value) is dict
        and set(value) == _ORIGINAL_KEYS
        and value == record
        and canonical_json(value) == raw
    )
    require(type(value["schema_version"]) is int and value["schema_version"] == 1)
    receipt = value["receipt"]
    authority.domain.registry.validate("PolicyPublicationReceipt", receipt)
    require(
        receipt["tenant_id"] == authority.tenant
        and receipt["application_project_id"] == authority.project
    )
    require(
        receipt["publication_id"] == publication_id
        and type(receipt["head_revision"]) is int
        and receipt["head_revision"] == revision
    )
    require(receipt["state_at_commit"] == state == ("published" if revision == 1 else "withdrawn"))
    require(
        receipt["publisher_principal_id"] == publisher
        and datetime.fromisoformat(receipt["recorded_at"]) == recorded
    )
    require(
        receipt["policy_id"] == "mandatory-duty-assignment-v1"
        and type(receipt["policy_revision"]) is int
        and receipt["policy_revision"] == 1
    )
    require(sha(policy_bytes) == policy_digest == receipt["policy_sha256"])
    session = value["session_original"]
    require(
        type(session) is dict
        and set(session) == set(asdict(authority.context.authority.current_session))
    )
    require(
        session["session_id"] == session_id
        and session["principal_id"] == publisher
        and session["tenant_id"] == authority.tenant
    )
    require(session["recovery_generation"] == value["recovery_generation"])
    retained = authority.db.execute(
        "SELECT principal_id,identity_provider_id,provider_revision,expires_at FROM aep.sessions WHERE tenant_id=%s AND session_hash=%s",
        (authority.tenant, session_id),
    ).fetchone()
    require(
        retained
        == (
            publisher,
            session["provider_id"],
            session["provider_revision"],
            datetime.fromisoformat(session["expires_at"]),
        )
    )
    for key in ("tenant_authorization_revision", "project_authorization_revision"):
        require(type(value[key]) is int and 0 <= value[key] <= 2**53 - 1)
    return value, policy_bytes


def _correspondence(authority, original, policy_bytes):
    policy = load_duty_policy()
    catalog_raw, catalog_canonical = catalog_identity()
    require(policy_bytes == policy.canonical and original["policy_raw_sha256"] == policy.raw_sha256)
    require(
        original["catalog_raw_sha256"] == catalog_raw
        and original["catalog_canonical_sha256"] == catalog_canonical
    )
    require(canonical_json(original["server_contract_identity"]) == authority.identity_bytes)
    require(original["recovery_generation"] == authority.domain.recovery.recovery_generation)
    require(authority.domain.identity["mandatory_duty_policy_sha256"] == policy.canonical_sha256)


def _read(authority, head):
    if head is None:
        fail(404)
    publication_id, revision, state = head
    require(type(revision) is int and (revision, state) in {(1, "published"), (2, "withdrawn")})
    original, policy_bytes = _original(authority, publication_id, 1)
    _correspondence(authority, original, policy_bytes)
    if revision == 2:
        withdrawal, withdrawn_policy = _original(authority, publication_id, 2)
        _correspondence(authority, withdrawal, withdrawn_policy)
    return original["receipt"]


@dataclass(frozen=True, slots=True, init=False, repr=False)
class CurrentDutyPolicy:
    """Transaction-bound current facts, never an execution/assignment grant."""

    original_bytes: bytes
    authority: DutyPolicyAuthority

    def __init__(self, issuer, original_bytes, authority):
        require(issuer is _ISSUER)
        object.__setattr__(self, "original_bytes", original_bytes)
        object.__setattr__(self, "authority", authority)

    def __reduce__(self):
        raise TypeError("Current policy facts are not serializable")

    def recheck(self):
        self.authority.fresh()
        return read_current_duty_policy(self.authority)


def read_current_duty_policy(authority) -> CurrentDutyPolicy:
    """Hold a compatible rank-5 policy lock through the enclosing commit.

    Caller must acquire its complete agent-head set first. This participant
    creates no connection, transaction, receipt, approval or commit.
    """
    head = _lock(authority, write=False)
    original = _read(authority, head)
    if head[1:] != (1, "published"):
        fail(409)
    result = CurrentDutyPolicy(_ISSUER, canonical_json(original), authority)
    authority.fresh()
    return result


def policy_view(authority):
    head = _lock(authority, write=False)
    original = _read(authority, head)
    now = authority.fresh()
    return {
        "original": original,
        "head_revision": head[1],
        "current_state": head[2],
        "observed_at": now.isoformat(),
    }


def publish_or_withdraw(authority, value):
    """One actual command transition; ordinary retry ownership stays with Domain."""
    policy = load_duty_policy()
    require(authority.domain.identity["mandatory_duty_policy_sha256"] == policy.canonical_sha256)
    if value["expected_policy_sha256"] != policy.canonical_sha256:
        fail(409)
    head = _lock(authority, write=True)
    if value["action"] == "publish":
        if head is not None:
            fail(409)
        publication_id, revision, state = identifier(), 1, "published"
    else:
        if head is None or head[1:] != (1, "published"):
            fail(409)
        _read(authority, head)
        publication_id, revision, state = head[0], 2, "withdrawn"
    now = authority.fresh(write=True)
    current = authority.context.authority
    receipt = {
        "publication_id": publication_id,
        "tenant_id": authority.tenant,
        "application_project_id": authority.project,
        "policy_id": policy.policy_id,
        "policy_revision": policy.revision,
        "policy_sha256": policy.canonical_sha256,
        "head_revision": revision,
        "state_at_commit": state,
        "publisher_principal_id": current.current_session.principal_id,
        "recorded_at": now.isoformat(),
    }
    authority.domain.registry.validate("PolicyPublicationReceipt", receipt)
    session_original = asdict(current.current_session)
    session_original["expires_at"] = current.current_session.expires_at.isoformat()
    catalog_raw, catalog_canonical = catalog_identity()
    original = {
        "schema_version": 1,
        "receipt": receipt,
        "policy_raw_sha256": policy.raw_sha256,
        "catalog_raw_sha256": catalog_raw,
        "catalog_canonical_sha256": catalog_canonical,
        "server_contract_identity": strict_json(authority.identity_bytes),
        "session_original": session_original,
        "recovery_generation": current.current_session.recovery_generation,
        "tenant_authorization_revision": current.tenant_authorization_revision,
        "project_authorization_revision": current.project_authorization_revision,
    }
    raw = canonical_json(original)
    require(len(raw) <= 65536)
    authority.fresh(write=True)
    inserted = authority.db.execute(
        "INSERT INTO aep.duty_policy_originals(tenant_id,application_project_id,policy_id,publication_id,head_revision,state,publisher_principal_id,session_hash,policy_bytes,policy_sha256,original_bytes,original_sha256,record,recorded_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            authority.tenant,
            authority.project,
            policy.policy_id,
            publication_id,
            revision,
            state,
            current.current_session.principal_id,
            current.current_session.session_id,
            policy.canonical,
            policy.canonical_sha256,
            raw,
            sha(raw),
            Jsonb(original),
            now,
        ),
    )
    require(inserted.rowcount == 1)
    if revision == 1:
        transitioned = authority.db.execute(
            "INSERT INTO aep.duty_policy_heads(tenant_id,application_project_id,policy_id,publication_id,head_revision,state) VALUES (%s,%s,%s,%s,1,'published')",
            (authority.tenant, authority.project, policy.policy_id, publication_id),
        )
    else:
        transitioned = authority.db.execute(
            "UPDATE aep.duty_policy_heads SET head_revision=2,state='withdrawn' WHERE tenant_id=%s AND application_project_id=%s AND policy_id=%s AND publication_id=%s AND head_revision=1",
            (authority.tenant, authority.project, policy.policy_id, publication_id),
        )
    require(transitioned.rowcount == 1)
    authority.fresh(write=True)
    return receipt
