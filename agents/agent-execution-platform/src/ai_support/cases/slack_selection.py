"""Private record checks for a pending new DM. No event verification or admission.

The owner must load the protected inbox, link, issue time and fresh SQL facts in
one transaction. These checks cannot authenticate a caller, reserve a project,
authorize a source, or consume a receipt.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from psycopg import Connection

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.domain import CurrentProjectAuthority, Domain
from ai_support.human_lease_records import HumanLeaseError, HumanLeaseSqlSnapshot, _original
from ai_support.human_leases import _clock, read_identity_snapshot
from ai_support.login_freshness import CurrentSession

from .contracts import CaseIntakeError, _digest, _instant, _integer, _require, _schema, _text

_LIFETIME = timedelta(minutes=5)
_VIEW = ("selection_id", "revision", "state", "application_project_id", "expires_at")


def _decode(name: str, raw: bytes) -> dict:
    _require(type(raw) is bytes)
    try:
        value = strict_json(raw, max_bytes=65536, max_nodes=32)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise CaseIntakeError("Invalid selection record") from None
    return _schema(name, value)


def _timestamp(value: object) -> datetime:
    try:
        # Schema validation allows finer precision than the database clock.
        # Never truncate a later verification into an earlier observation.
        wire = _text(value)
        _require(re.search(r"\.\d{7}", wire) is None)
        parsed = datetime.fromisoformat(wire)
        _require(parsed.tzinfo is not None)
        return parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        raise CaseIntakeError("Invalid selection timestamp") from None


@dataclass(frozen=True, slots=True, repr=False)
class PendingDirectMessage:
    """Join keys from the verified inbox owner, including its protected message digest."""

    tenant_id: str
    installation_id: str
    channel_user_id: str
    channel_id: str
    provider_event_id: str
    message_digest: str

    def __post_init__(self) -> None:
        for value in (
            self.tenant_id,
            self.installation_id,
            self.channel_user_id,
            self.channel_id,
            self.provider_event_id,
        ):
            _text(value)
        _digest(self.message_digest)


@dataclass(frozen=True, slots=True, repr=False)
class SelectionContext:
    """One observation. Reacquire link, lease and time for each read or proposed change."""

    pending: PendingDirectMessage
    link: bytes
    lease: HumanLeaseSqlSnapshot
    issued_at: datetime
    now: datetime

    @classmethod
    def observe(
        cls,
        db: Connection,
        domain: Domain,
        pending: PendingDirectMessage,
        link: bytes,
        lease_id: str,
        *,
        issued_at: datetime | None = None,
    ) -> SelectionContext:
        """Read the lease under the existing tenant guard and sample time after waits."""
        lease = read_identity_snapshot(db, domain, lease_id=lease_id)
        now = _clock(db)
        return cls(pending, link, lease, now if issued_at is None else issued_at, now)

    def _binding(self, actor: CurrentProjectAuthority | None = None) -> dict:
        _require(type(self.pending) is PendingDirectMessage)
        now = _instant(self.now)
        issued = _instant(self.issued_at)
        try:
            expires = issued + _LIFETIME
        except OverflowError:
            raise CaseIntakeError("Invalid selection timestamp") from None
        _require(issued <= now < expires)
        link = _decode("HumanChannelLink", self.link)
        _integer(link["revision"], minimum=0)
        _require(
            link["state"] == "active"
            and link["tenant_id"] == self.pending.tenant_id
            and link["installation_id"] == self.pending.installation_id
            and link["channel_user_id"] == self.pending.channel_user_id
            and _timestamp(link["verified_at"]) <= issued
            and now < _timestamp(link["expires_at"])
        )
        user = _text(link["user_id"])
        lease = self.lease
        _require(
            type(lease) is HumanLeaseSqlSnapshot
            and lease.sql_status == "current"
            and lease.principal_access_state == "active"
            and lease.provider_state == "active"
        )
        try:
            original, start, end = _original(lease.original_bytes, ContractRegistry())
        except HumanLeaseError:
            raise CaseIntakeError("Invalid selection identity") from None
        _require(
            original["tenant_id"] == self.pending.tenant_id
            and original["user_id"] == user
            and start <= lease.observed_at <= now < end
            and lease.minimum_authorization_revision is not None
            and lease.current_principal_authorization_revision is not None
            and lease.minimum_authorization_revision
            <= original["authorization_revision"]
            <= lease.current_principal_authorization_revision
            and original["provider_revision"] == lease.current_provider_revision
            and original["recovery_generation"] == lease.current_recovery_generation
        )
        if actor is not None:
            _require(type(actor) is CurrentProjectAuthority and actor.access_state == "active")
            current = actor.current_session
            _require(
                type(current) is CurrentSession
                and current.tenant_id == self.pending.tenant_id
                and current.principal_id == user
                and current.provider_id == original["identity_provider_id"]
                and current.provider_revision == lease.current_provider_revision
                and current.authorization_revision == lease.current_principal_authorization_revision
                and current.recovery_generation == lease.current_recovery_generation
                and now < current.expires_at
            )
        return {
            **asdict(self.pending),
            "user_id": user,
            "expires_at": expires.isoformat().replace("+00:00", "Z"),
        }

    def issue(self) -> bytes:
        """Prepare one immutable pending row before delivery of its private link."""
        _require(self.issued_at == self.now)
        value = {
            **self._binding(),
            "selection_id": secrets.token_hex(32),
            "revision": 1,
            "state": "awaiting_selection",
            "application_project_id": None,
        }
        return canonical_json(_schema("SlackProjectSelection", value))

    def _read(self, raw: bytes, selection_id: str, actor: CurrentProjectAuthority) -> dict:
        _require(type(actor) is CurrentProjectAuthority)
        binding = self._binding(actor)
        row = _decode("SlackProjectSelection", raw)
        _require(row["selection_id"] == _digest(selection_id))
        _require(all(row[k] == v for k, v in binding.items()))
        _integer(row["revision"])
        if row["state"] == "selected":
            self._project(actor, row["application_project_id"])
        else:
            _require(row["state"] == "awaiting_selection" and row["application_project_id"] is None)
        return row

    @staticmethod
    def _project(actor: CurrentProjectAuthority, project: str) -> None:
        _require(
            _text(project) == actor.application_project_id
            and project in actor.visible_projects
            and "chat.use" in actor.project_permissions
        )

    def view(self, raw: bytes, selection_id: str, actor: CurrentProjectAuthority) -> bytes:
        row = self._read(raw, selection_id, actor)
        return canonical_json(_schema("SlackProjectSelectionView", {k: row[k] for k in _VIEW}))

    def propose(
        self, raw: bytes, selection_id: str, actor: CurrentProjectAuthority, command: bytes
    ) -> bytes:
        """Return a proposed successor. The transaction owner still owes policy, CAS and outbox."""
        row = self._read(raw, selection_id, actor)
        _require(row["state"] == "awaiting_selection")
        choice = _decode("SlackProjectSelectionCommand", command)
        _require(_integer(choice["expected_revision"]) == row["revision"])
        project = choice["application_project_id"]
        self._project(actor, project)
        row.update(
            state="selected", application_project_id=project, revision=_integer(row["revision"] + 1)
        )
        return canonical_json(_schema("SlackProjectSelection", row))

    def replay(
        self,
        original: bytes,
        selection_id: str,
        actor: CurrentProjectAuthority,
        command: bytes,
        committed: bytes,
    ) -> bytes:
        """After receipt-key lookup, compare the entire proposed result without writing."""
        _require(type(committed) is bytes)
        _require(self.propose(original, selection_id, actor, command) == committed)
        return self.view(committed, selection_id, actor)
