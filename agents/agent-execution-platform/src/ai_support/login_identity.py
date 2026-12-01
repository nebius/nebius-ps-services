"""Exact external identities inside an already established tenant transaction.

This leaf neither authenticates provider claims nor grants access. The caller
owns verification, transaction lifetime and any subsequent session issuance.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from psycopg import Connection, Error
from psycopg.pq import TransactionStatus


class LoginContractError(ValueError):
    """A static, nonsecret identity-contract failure."""


@dataclass(frozen=True, slots=True, repr=False)
class ExternalIdentity:
    tenant_id: str
    identity_provider_id: str
    issuer: str
    subject: str

    def __post_init__(self) -> None:
        for value in (self.tenant_id, self.identity_provider_id, self.issuer, self.subject):
            if not isinstance(value, str) or not value:
                raise LoginContractError("Identity components must be nonempty strings")


@dataclass(frozen=True, slots=True, repr=False)
class IdentityResult:
    principal_id: str
    access_state: str
    authorization_revision: int

    def __post_init__(self) -> None:
        if not isinstance(self.principal_id, str) or not self.principal_id:
            raise LoginContractError("Invalid principal identity")
        if self.access_state not in ("awaiting_assignment", "active", "suspended"):
            raise LoginContractError("Invalid principal state")
        if (
            not isinstance(self.authorization_revision, int)
            or isinstance(self.authorization_revision, bool)
            or self.authorization_revision < 0
        ):
            raise LoginContractError("Invalid authorization revision")


def _require_scope(db: Connection, identity: ExternalIdentity) -> None:
    if not isinstance(identity, ExternalIdentity):
        raise LoginContractError("An exact external identity is required")
    if db.info.transaction_status != TransactionStatus.INTRANS:
        raise LoginContractError("An existing tenant transaction is required")
    row = db.execute(
        "SELECT current_setting('aep.tenant_id', true), current_setting('aep.principal_id', true)"
    ).fetchone()
    if row is None or row[0] != identity.tenant_id or not row[1]:
        raise LoginContractError("Caller tenant scope does not match")


def _result(row: tuple[object, ...] | None) -> IdentityResult:
    if row is None or len(row) != 3:
        raise LoginContractError("Identity was not resolved")
    principal_id, access_state, revision = row
    if (
        not isinstance(principal_id, str)
        or not isinstance(access_state, str)
        or not isinstance(revision, int)
        or isinstance(revision, bool)
    ):
        raise LoginContractError("Invalid stored identity")
    return IdentityResult(principal_id, access_state, revision)


def resolve_login_identity(
    db: Connection,
    *,
    identity: ExternalIdentity,
    display_name: str,
    email: str | None,
) -> IdentityResult:
    """Create or resolve one exact identity, updating display metadata only."""
    if not isinstance(display_name, str) or (email is not None and not isinstance(email, str)):
        raise LoginContractError("Invalid identity display metadata")
    try:
        _require_scope(db, identity)
        # The unique four-part key arbitrates concurrent callbacks atomically.
        # Conflict updates deliberately leave lifecycle and authority untouched.
        row = db.execute(
            "INSERT INTO aep.principals "
            "(tenant_id,principal_id,identity_provider_id,issuer,subject,email,"
            "display_name,access_state,authorization_revision) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,'awaiting_assignment',0) "
            "ON CONFLICT (tenant_id,identity_provider_id,issuer,subject) DO UPDATE "
            "SET email=EXCLUDED.email, display_name=EXCLUDED.display_name "
            "RETURNING principal_id,access_state,authorization_revision",
            (
                identity.tenant_id,
                uuid4().hex,
                identity.identity_provider_id,
                identity.issuer,
                identity.subject,
                "" if email is None else email,
                display_name,
            ),
        ).fetchone()
    except Error:
        raise LoginContractError("Identity resolution failed") from None
    return _result(row)


def require_same_identity(
    db: Connection, *, identity: ExternalIdentity, expected_principal_id: str
) -> IdentityResult:
    """Read an exact server-bound principal without JIT insertion or updates."""
    if not isinstance(expected_principal_id, str) or not expected_principal_id:
        raise LoginContractError("A server-bound principal is required")
    try:
        _require_scope(db, identity)
        row = db.execute(
            "SELECT principal_id,access_state,authorization_revision FROM aep.principals "
            "WHERE tenant_id=%s AND identity_provider_id=%s AND issuer=%s AND subject=%s "
            "AND principal_id=%s",
            (
                identity.tenant_id,
                identity.identity_provider_id,
                identity.issuer,
                identity.subject,
                expected_principal_id,
            ),
        ).fetchone()
    except Error:
        raise LoginContractError("Identity lookup failed") from None
    result = _result(row)
    if result.access_state == "suspended":
        raise LoginContractError("Identity is suspended")
    return result
