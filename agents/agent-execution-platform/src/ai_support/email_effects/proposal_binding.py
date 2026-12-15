"""Pure request-time binding of frozen MIME and trusted email-owner snapshots.

No transport, authorization authentication, quota reservation or byte rewriting
occurs here. A bound result is never an effect or reusable delivery capability.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import errors, policy
from email._header_value_parser import get_addr_spec
from email.feedparser import BufferedSubFile, BytesFeedParser, NeedMoreData
from typing import Any

from ai_support.contracts import canonical_json

_ERROR = "Invalid email proposal input"
_HEX = re.compile(r"[a-f0-9]{64}")
_EXPIRY = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:[Zz]|\+00:00)"
)
_HEADER_NAME = re.compile(r"[!-9;-~]+")
_MAX_BYTES = 26_214_400
_MAX_HEADERS = 65_536
_MAX_PARTS = 256
_MAX_DEPTH = 16
_POLICY = policy.SMTPUTF8.clone(raise_on_defect=False)


def _invalid() -> None:
    raise ValueError(_ERROR)


def _text(value: Any, limit: int = 512) -> None:
    if type(value) is not str or not 1 <= len(value) <= limit:
        _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _digest(value: Any) -> None:
    if type(value) is not str or _HEX.fullmatch(value) is None:
        _invalid()


def _integer(value: Any, minimum: int, maximum: int | None = None) -> None:
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        _invalid()


def _instant(value: Any) -> None:
    # Exact UTC datetime, without a caller-controlled tzinfo adapter.
    if type(value) is not datetime or value.tzinfo is not UTC or value.fold != 0:
        _invalid()


def _expiry(value: Any) -> datetime:
    _text(value)
    if _EXPIRY.fullmatch(value) is None:
        _invalid()
    try:
        result = datetime.fromisoformat(value[:-1] + "Z" if value.endswith("z") else value)
    except ValueError:
        raise ValueError(_ERROR) from None
    _instant(result)
    return result


def _address(value: Any) -> None:
    _text(value, 254)
    if value != value.strip() or any(ord(char) < 32 or ord(char) == 127 for char in value):
        _invalid()
    try:
        parsed, rest = get_addr_spec(value)
        if (
            rest
            or not parsed.local_part
            or not parsed.domain
            or any(type(item) is not errors.NonASCIILocalPartDefect for item in parsed.all_defects)
        ):
            _invalid()
    except (ValueError, IndexError, errors.MessageError):
        raise ValueError(_ERROR) from None


@dataclass(frozen=True, slots=True, repr=False)
class Envelope:
    mail_from: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    bcc: tuple[str, ...]

    def __post_init__(self) -> None:
        _validate_envelope(self)


def _validate_envelope(envelope: Envelope) -> None:
    if type(envelope) is not Envelope:
        _invalid()
    _address(envelope.mail_from)
    for role, minimum in ((envelope.to, 1), (envelope.cc, 0), (envelope.bcc, 0)):
        if type(role) is not tuple or not minimum <= len(role) <= 100:
            _invalid()
        for address in role:
            _address(address)
        if len(set(role)) != len(role):
            _invalid()


@dataclass(frozen=True, slots=True, repr=False)
class EmailProposal:
    tenant_id: str
    application_project_id: str
    proposal_id: str
    connection_id: str
    connection_revision: int
    profile_digest: str
    mime_artifact_id: str
    mime_sha256: str
    envelope: Envelope
    envelope_digest: str
    sender_policy_digest: str
    disclosure_evidence_ids: tuple[str, ...]
    action_template_id: str
    expires_at: str

    def __post_init__(self) -> None:
        _validate_proposal(self)


def _validate_proposal(proposal: EmailProposal) -> None:
    if type(proposal) is not EmailProposal:
        _invalid()
    for value in (
        proposal.tenant_id,
        proposal.application_project_id,
        proposal.proposal_id,
        proposal.connection_id,
        proposal.mime_artifact_id,
        proposal.action_template_id,
    ):
        _text(value)
    _integer(proposal.connection_revision, 1, 2_147_483_647)
    for value in (
        proposal.profile_digest,
        proposal.mime_sha256,
        proposal.envelope_digest,
        proposal.sender_policy_digest,
    ):
        _digest(value)
    _validate_envelope(proposal.envelope)
    if (
        type(proposal.disclosure_evidence_ids) is not tuple
        or len(proposal.disclosure_evidence_ids) > 100
    ):
        _invalid()
    for value in proposal.disclosure_evidence_ids:
        _text(value)
    _expiry(proposal.expires_at)


@dataclass(frozen=True, slots=True, repr=False)
class ApprovalPins:
    proposal_sha256: str
    credential_generation: int | None
    recipient_policy_digest: str
    template_digest: str
    disclosure_digest: str
    authority_id: str
    authority_revision: int
    expires_at: datetime

    def __post_init__(self) -> None:
        _validate_approval(self)


def _credential(value: Any) -> None:
    if value is not None:
        _integer(value, 1)


def _validate_approval(approved: ApprovalPins) -> None:
    if type(approved) is not ApprovalPins:
        _invalid()
    for value in (
        approved.proposal_sha256,
        approved.recipient_policy_digest,
        approved.template_digest,
        approved.disclosure_digest,
    ):
        _digest(value)
    _credential(approved.credential_generation)
    _text(approved.authority_id)
    _integer(approved.authority_revision, 1)
    _instant(approved.expires_at)


@dataclass(frozen=True, slots=True, repr=False)
class RecipientDecision:
    address_digest: str
    decision_id: str
    policy_digest: str
    outcome: str

    def __post_init__(self) -> None:
        _validate_decision(self)


def _validate_decision(decision: RecipientDecision) -> None:
    if type(decision) is not RecipientDecision:
        _invalid()
    _digest(decision.address_digest)
    _text(decision.decision_id)
    _digest(decision.policy_digest)
    if type(decision.outcome) is not str or decision.outcome not in (
        "allowed",
        "denied",
        "unavailable",
    ):
        _invalid()


@dataclass(frozen=True, slots=True, repr=False)
class CurrentEmailPins:
    tenant_id: str
    application_project_id: str
    connection_id: str
    connection_revision: int
    profile_digest: str
    credential_generation: int | None
    sender_policy_digest: str
    recipient_policy_digest: str
    action_template_id: str
    template_digest: str
    disclosure_digest: str
    authority_id: str
    authority_revision: int
    authority_state: str
    expires_at: datetime
    recipient_decisions: tuple[RecipientDecision, ...]

    def __post_init__(self) -> None:
        _validate_current(self)


def _validate_current(current: CurrentEmailPins) -> None:
    if type(current) is not CurrentEmailPins:
        _invalid()
    for value in (
        current.tenant_id,
        current.application_project_id,
        current.connection_id,
        current.action_template_id,
        current.authority_id,
    ):
        _text(value)
    _integer(current.connection_revision, 1, 2_147_483_647)
    _credential(current.credential_generation)
    for value in (
        current.profile_digest,
        current.sender_policy_digest,
        current.recipient_policy_digest,
        current.template_digest,
        current.disclosure_digest,
    ):
        _digest(value)
    _integer(current.authority_revision, 1)
    if type(current.authority_state) is not str or current.authority_state not in (
        "active",
        "expired",
        "revoked",
        "exhausted",
        "unavailable",
    ):
        _invalid()
    _instant(current.expires_at)
    if type(current.recipient_decisions) is not tuple or len(current.recipient_decisions) > 100:
        _invalid()
    for decision in current.recipient_decisions:
        _validate_decision(decision)


@dataclass(frozen=True, slots=True, repr=False)
class EmailLimits:
    max_message_bytes: int
    max_recipients: int
    smtp_utf8: bool
    header_from: str
    reply_to: str | None
    envelope_from: str

    def __post_init__(self) -> None:
        _validate_limits(self)


def _validate_limits(limits: EmailLimits) -> None:
    if type(limits) is not EmailLimits:
        _invalid()
    _integer(limits.max_message_bytes, 1, _MAX_BYTES)
    _integer(limits.max_recipients, 1, 100)
    if type(limits.smtp_utf8) is not bool:
        _invalid()
    _address(limits.header_from)
    _address(limits.envelope_from)
    if limits.reply_to is not None:
        _address(limits.reply_to)


@dataclass(frozen=True, slots=True, repr=False)
class EmailBindingResult:
    code: str
    proposal_sha256: str | None
    mime_sha256: str | None
    envelope_digest: str | None
    recipient_digests: tuple[str, ...]
    byte_count: int
    qualified_for_runtime: bool = field(default=False, init=False)


def _denied(code: str) -> EmailBindingResult:
    return EmailBindingResult(code, None, None, None, (), 0)


def _envelope_projection(envelope: Envelope) -> dict[str, Any]:
    return {
        "mail_from": envelope.mail_from,
        "to": list(envelope.to),
        "cc": list(envelope.cc),
        "bcc": list(envelope.bcc),
    }


def _proposal_projection(proposal: EmailProposal) -> dict[str, Any]:
    return {
        "tenant_id": proposal.tenant_id,
        "application_project_id": proposal.application_project_id,
        "proposal_id": proposal.proposal_id,
        "connection_id": proposal.connection_id,
        "connection_revision": proposal.connection_revision,
        "profile_digest": proposal.profile_digest,
        "mime_artifact_id": proposal.mime_artifact_id,
        "mime_sha256": proposal.mime_sha256,
        "envelope": _envelope_projection(proposal.envelope),
        "envelope_digest": proposal.envelope_digest,
        "sender_policy_digest": proposal.sender_policy_digest,
        "disclosure_evidence_ids": list(proposal.disclosure_evidence_ids),
        "action_template_id": proposal.action_template_id,
        "expires_at": proposal.expires_at,
    }


def _sha(value: dict[str, Any]) -> str:
    try:
        return hashlib.sha256(canonical_json(value)).hexdigest()
    except (ValueError, TypeError, UnicodeError):
        raise ValueError(_ERROR) from None


def _recipient_digest(proposal: EmailProposal, address: str) -> str:
    return _sha(
        {
            "version": 1,
            "kind": "email-recipient-v1",
            "value": {
                "tenant_id": proposal.tenant_id,
                "application_project_id": proposal.application_project_id,
                "address": address,
            },
        }
    )


class _MimeFailure(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class _BoundaryInput(BufferedSubFile):
    """Retain one existing line reference before stdlib discards a separator."""

    def __init__(self):
        super().__init__()
        self.last_line = ""

    def readline(self):
        line = super().readline()
        if line is not NeedMoreData:
            # Delivery-status header blocks use a virtual EOF: their separator
            # remains queued. Observe it without consuming or rewriting it.
            self.last_line = self._lines[0] if line == "" and self._lines else line
        return line


class _BoundedParser(BytesFeedParser):
    """Guard stdlib construction, not only a walk after parsing a deep input."""

    def __init__(self, smtp_utf8: bool):
        super().__init__(policy=_POLICY)
        self._input = _BoundaryInput()
        self._parts_seen = 0
        self._header_bytes = 0
        self._smtp_utf8 = smtp_utf8

    def _new_message(self):
        if self._parts_seen >= _MAX_PARTS or len(self._msgstack) >= _MAX_DEPTH:
            raise _MimeFailure("invalid_mime")
        self._parts_seen += 1
        super()._new_message()

    def _parse_headers(self, lines):
        # The header list excludes the actual blank separator. A later CRLF
        # pair in the body cannot validate that discarded root/nested boundary.
        if self._input.last_line in ("\n", "\r"):
            raise _MimeFailure("header_injection")
        decoded = []
        have_field = False
        self._header_bytes += 2  # The terminating CRLF belongs to the header block.
        if self._header_bytes > _MAX_HEADERS:
            raise _MimeFailure("invalid_mime")
        for line in lines:
            raw = line.encode("ascii", errors="surrogateescape")
            self._header_bytes += len(raw)
            if self._header_bytes > _MAX_HEADERS:
                raise _MimeFailure("invalid_mime")
            if not raw.endswith(b"\r\n"):
                raise _MimeFailure("header_injection")
            body = raw[:-2]
            if any(byte < 32 and byte != 9 or byte == 127 for byte in body):
                raise _MimeFailure("header_injection")
            if body[:1] in (b" ", b"\t"):
                if not have_field:
                    raise _MimeFailure("header_injection")
            else:
                name, separator, _value = body.partition(b":")
                if (
                    not separator
                    or not name.isascii()
                    or _HEADER_NAME.fullmatch(name.decode("ascii")) is None
                ):
                    raise _MimeFailure("header_injection")
                if name.lower() in (b"bcc", b"resent-bcc"):
                    raise _MimeFailure("bcc_header")
                have_field = True
            try:
                text = raw.decode("utf-8", errors="strict")
            except UnicodeError:
                raise _MimeFailure("invalid_mime") from None
            if not raw.isascii() and not self._smtp_utf8:
                raise _MimeFailure("smtputf8_required")
            # Decode only the parser's interpretation. Frozen bytes are neither
            # replaced nor serialized, and hashes always use the original MIME.
            decoded.append(text)
        super()._parse_headers(decoded)


def _defects(items, smtp_utf8: bool) -> bool:
    return any(not (smtp_utf8 and type(item) is errors.NonASCIILocalPartDefect) for item in items)


def _sender_code(message, limits: EmailLimits) -> str | None:
    if message.get_all("Resent-From") or message.get_all("Resent-Sender"):
        return "sender_changed"
    for name, expected, required in (
        ("From", limits.header_from, True),
        ("Reply-To", limits.reply_to, limits.reply_to is not None),
        ("Sender", limits.header_from, False),
    ):
        fields = message.get_all(name, [])
        if (required and len(fields) != 1) or len(fields) > 1 or (expected is None and fields):
            return "sender_changed"
        if fields:
            header = fields[0]
            if len(header.addresses) != 1:
                return "sender_changed"
            trusted, _rest = get_addr_spec(expected)
            actual = header.addresses[0]
            # Compare mailbox components, preserving case. RFC quoting and a
            # display name do not change the mailbox or any approved wire bytes.
            if (actual.username, actual.domain) != (trusted.local_part, trusted.domain):
                return "sender_changed"
            if any(group.display_name is not None for group in header.groups):
                return "sender_changed"
    return None


def _mime_code(mime: bytes, limits: EmailLimits) -> str | None:
    try:
        if b"\r\n\r\n" not in mime:
            return "header_injection" if b"\n\n" in mime or b"\r\r" in mime else "invalid_mime"
        parser = _BoundedParser(limits.smtp_utf8)
        # Bounded chunks avoid an unnecessary second complete text copy.
        for offset in range(0, len(mime), 8192):
            parser.feed(mime[offset : offset + 8192])
        message = parser.close()
        for part in message.walk():
            for name, header in part.items():
                maximum = _POLICY.header_max_count(name)
                if maximum is not None and len(part.get_all(name, [])) > maximum:
                    return "invalid_mime"
                if _defects(header.defects, limits.smtp_utf8):
                    return "invalid_mime"
            if not part.is_multipart():
                part.get_payload(decode=True)  # Also surfaces transfer-decoding defects.
            if _defects(part.defects, limits.smtp_utf8):
                return "invalid_mime"
        return _sender_code(message, limits)
    except _MimeFailure as exc:
        return exc.code
    except (ValueError, TypeError, IndexError, UnicodeError, RecursionError, errors.MessageError):
        return "invalid_mime"


def _bind_email_proposal(
    proposal: EmailProposal,
    *,
    mime: bytes,
    approved: ApprovalPins,
    current: CurrentEmailPins,
    limits: EmailLimits,
    now: datetime,
) -> EmailBindingResult:
    """Bind exact content and every current pin, without issuing authority."""
    _validate_proposal(proposal)
    _validate_approval(approved)
    _validate_current(current)
    _validate_limits(limits)
    _instant(now)
    if type(mime) is not bytes:
        _invalid()

    if (proposal.tenant_id, proposal.application_project_id) != (
        current.tenant_id,
        current.application_project_id,
    ):
        return _denied("scope_mismatch")
    proposal_digest = _sha(_proposal_projection(proposal))
    if proposal_digest != approved.proposal_sha256:
        return _denied("proposal_changed")
    if len(mime) > limits.max_message_bytes:
        return _denied("message_too_big")
    mime_digest = hashlib.sha256(mime).hexdigest()
    if mime_digest != proposal.mime_sha256:
        return _denied("mime_changed")
    envelope_digest = _sha(_envelope_projection(proposal.envelope))
    if envelope_digest != proposal.envelope_digest:
        return _denied("envelope_changed")
    if (proposal.connection_id, proposal.connection_revision, proposal.profile_digest) != (
        current.connection_id,
        current.connection_revision,
        current.profile_digest,
    ):
        return _denied("profile_changed")
    if approved.credential_generation != current.credential_generation:
        return _denied("credential_changed")
    if (
        proposal.sender_policy_digest != current.sender_policy_digest
        or approved.recipient_policy_digest != current.recipient_policy_digest
        or proposal.action_template_id != current.action_template_id
        or approved.template_digest != current.template_digest
    ):
        return _denied("policy_changed")
    if approved.disclosure_digest != current.disclosure_digest:
        return _denied("disclosure_changed")
    if (approved.authority_id, approved.authority_revision) != (
        current.authority_id,
        current.authority_revision,
    ):
        return _denied("authority_changed")
    if current.authority_state == "revoked":
        return _denied("authority_revoked")
    if current.authority_state in ("unavailable", "exhausted"):
        return _denied("authority_unavailable")
    if current.authority_state == "expired" or now >= min(
        _expiry(proposal.expires_at), approved.expires_at, current.expires_at
    ):
        return _denied("expired")
    if proposal.envelope.mail_from != limits.envelope_from:
        return _denied("sender_changed")
    recipients = tuple(
        dict.fromkeys((*proposal.envelope.to, *proposal.envelope.cc, *proposal.envelope.bcc))
    )
    if len(recipients) > limits.max_recipients:
        return _denied("recipient_limit")
    digests = tuple(_recipient_digest(proposal, address) for address in recipients)
    decisions = {item.address_digest: item for item in current.recipient_decisions}
    if len(decisions) != len(current.recipient_decisions) or set(decisions) != set(digests):
        return _denied("recipient_unavailable")
    if any(item.policy_digest != current.recipient_policy_digest for item in decisions.values()):
        return _denied("policy_changed")
    if any(item.outcome == "denied" for item in decisions.values()):
        return _denied("recipient_denied")
    if any(item.outcome == "unavailable" for item in decisions.values()):
        return _denied("recipient_unavailable")
    if not limits.smtp_utf8 and any(
        not address.isascii() for address in (proposal.envelope.mail_from, *recipients)
    ):
        return _denied("smtputf8_required")
    code = _mime_code(mime, limits)
    if code is not None:
        return _denied(code)
    return EmailBindingResult(
        "bound", proposal_digest, mime_digest, envelope_digest, digests, len(mime)
    )
