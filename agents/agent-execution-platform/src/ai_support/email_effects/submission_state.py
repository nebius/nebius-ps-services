"""Pure SMTP journal proposals, never transport, durable CAS or retry authority.

The owner supplies an already bound proposal, persists each proposed revision,
and executes a command only after its journal CAS succeeds. Observations come
from that same fenced transport attempt. This module cannot authenticate those
claims or establish worker/socket quiescence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

_ERROR = "email_submission_state_invalid"
_TERMINAL = frozenset({"accepted_by_server", "rejected_before_acceptance", "outcome_unknown"})
_PHASES = frozenset(
    {
        "prepared",
        "connecting",
        "authenticating",
        "mail_pending",
        "rcpt_pending",
        "recipients_validated",
        "submission_started",
        "body_pending",
    }
)
_REPLY_EVENTS = frozenset(
    {
        "authenticated",
        "mail_reply",
        "recipient_reply",
        "data_ready",
        "final_data_reply",
        "quit_reply",
    }
)
_EVENTS = _REPLY_EVENTS | {
    "begin",
    "tls_verified",
    "begin_data",
    "transport_failed",
    "cancelled",
    "deadline",
}
_EXPECTED = {
    "prepared": "begin",
    "connecting": "tls_verified",
    "authenticating": "authenticated",
    "mail_pending": "mail_reply",
    "rcpt_pending": "recipient_reply",
    "recipients_validated": "begin_data",
    "submission_started": "data_ready",
    "body_pending": "final_data_reply",
}


@dataclass(frozen=True, slots=True, repr=False)
class RecipientState:
    digest: str
    reply: str


@dataclass(frozen=True, slots=True, repr=False)
class SmtpState:
    effect_id: str
    proposal_id: str
    attempt_id: str
    dispatch_generation: int
    journal_revision: int
    state: str
    recipients: tuple[RecipientState, ...]
    mail_accepted: bool
    next_recipient_index: int
    attempt_started_at: datetime | None
    phase_started_at: datetime | None
    phase_deadline: datetime | None
    final_reply_class: str | None


@dataclass(frozen=True, slots=True, repr=False)
class SmtpLimits:
    connection_seconds: int
    phase_seconds: int
    attempt_seconds: int


@dataclass(frozen=True, slots=True, repr=False)
class Observation:
    attempt_id: str
    dispatch_generation: int
    expected_journal_revision: int
    kind: str
    reply_code: int | None = None
    recipient_digest: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class SmtpTransition:
    code: str
    next_state: SmtpState | None
    next_command: str
    journal_before_command: bool
    may_retry: bool = False
    qualified_for_runtime: bool = False


def _require(condition):
    if not condition:
        raise ValueError(_ERROR) from None


def _identifier(value):
    _require(type(value) is str and 1 <= len(value) <= 512)
    try:
        value.encode("utf-8", "strict")
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _integer(value, minimum=0, maximum=None):
    _require(type(value) is int and value >= minimum)
    _require(maximum is None or value <= maximum)


def _digest(value):
    _require(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None)


def _choice(value, choices):
    _require(type(value) is str and value in choices)


def _utc(value):
    # Concrete stdlib timestamps only; user-defined datetime/tzinfo adapters may
    # round, mutate or execute arbitrary code during otherwise pure comparisons.
    _require(type(value) is datetime and type(value.tzinfo) in {timezone, ZoneInfo})
    try:
        _require(value.utcoffset() == timedelta(0))
        normalized = value.astimezone(UTC)
        epoch = datetime(1970, 1, 1, tzinfo=UTC)
        restored = (epoch + (normalized - epoch)).astimezone(value.tzinfo)
        _require(restored == value and restored.fold == value.fold)
        _require(normalized.replace(tzinfo=None) == value.replace(tzinfo=None))
    except (OverflowError, TypeError):
        raise ValueError(_ERROR) from None
    return normalized


def _after(value, seconds):
    try:
        return _utc(value) + timedelta(seconds=seconds)
    except OverflowError:
        raise ValueError(_ERROR) from None


def _phase_deadline(state, limits):
    seconds = limits.connection_seconds if state.state == "connecting" else limits.phase_seconds
    return min(
        _after(state.phase_started_at, seconds),
        _after(state.attempt_started_at, limits.attempt_seconds),
    )


def _validate_state(state, limits):
    _require(type(state) is SmtpState)
    for value in (state.effect_id, state.proposal_id, state.attempt_id):
        _identifier(value)
    _integer(state.dispatch_generation)
    _integer(state.journal_revision)
    _choice(state.state, _PHASES | _TERMINAL)
    _require(type(state.recipients) is tuple and 1 <= len(state.recipients) <= 100)
    for recipient in state.recipients:
        _require(type(recipient) is RecipientState)
        _digest(recipient.digest)
        _choice(recipient.reply, {"pending", "2xx", "4xx", "5xx"})
    _require(len({row.digest for row in state.recipients}) == len(state.recipients))
    _require(type(state.mail_accepted) is bool)
    _integer(state.next_recipient_index, maximum=len(state.recipients))
    for value in (state.attempt_started_at, state.phase_started_at, state.phase_deadline):
        if value is not None:
            _utc(value)
    if state.final_reply_class is not None:
        _choice(state.final_reply_class, {"2xx", "4xx", "5xx"})

    index = state.next_recipient_index
    replies = tuple(row.reply for row in state.recipients)
    _require(all(reply == "pending" for reply in replies[index:]))
    _require(all(reply != "pending" for reply in replies[:index]))
    if not state.mail_accepted:
        _require(index == 0)
    if state.state == "prepared":
        _require(not state.mail_accepted and index == 0)
        _require(state.attempt_started_at is state.phase_started_at is state.phase_deadline is None)
        _require(state.final_reply_class is None)
        return

    _require(state.phase_started_at is not None)
    if state.attempt_started_at is None:
        _require(state.state == "rejected_before_acceptance")
        _require(not state.mail_accepted and state.final_reply_class is None)
    else:
        _require(state.phase_started_at >= state.attempt_started_at)

    if state.state in _TERMINAL:
        _require(state.phase_deadline is None)
        if state.state == "rejected_before_acceptance":
            _require(state.final_reply_class != "2xx")
            _require(all(reply == "2xx" for reply in replies[: max(index - 1, 0)]))
            if index and replies[index - 1] != "2xx":
                _require(state.final_reply_class == replies[index - 1])
        else:
            _require(state.mail_accepted and index == len(replies))
            _require(all(reply == "2xx" for reply in replies))
            _require(
                state.final_reply_class == ("2xx" if state.state == "accepted_by_server" else None)
            )
        return

    _require(state.attempt_started_at is not None and state.phase_deadline is not None)
    _require(state.phase_started_at < state.phase_deadline)
    _require(state.phase_deadline == _phase_deadline(state, limits))
    _require(state.final_reply_class is None)
    _require(all(reply == "2xx" for reply in replies[:index]))
    if state.state in {"connecting", "authenticating", "mail_pending"}:
        _require(not state.mail_accepted and index == 0)
    elif state.state == "rcpt_pending":
        _require(state.mail_accepted and index < len(replies))
    else:
        _require(state.mail_accepted and index == len(replies))


def _validate(state, event, limits, now):
    _require(type(limits) is SmtpLimits)
    for value, maximum in (
        (limits.connection_seconds, 60),
        (limits.phase_seconds, 120),
        (limits.attempt_seconds, 600),
    ):
        _integer(value, 1, maximum)
    _validate_state(state, limits)
    _require(type(event) is Observation)
    _identifier(event.attempt_id)
    _integer(event.dispatch_generation)
    _integer(event.expected_journal_revision)
    _choice(event.kind, _EVENTS)
    if event.kind in _REPLY_EVENTS:
        _integer(event.reply_code, 200, 599)
    else:
        _require(event.reply_code is None)
    if event.kind == "recipient_reply":
        _digest(event.recipient_digest)
    else:
        _require(event.recipient_digest is None)
    _utc(now)


def _denied(code):
    return SmtpTransition(code, None, "none", False)


def _advance(state, limits, now, phase, command, code="transition", **changes):
    next_state = replace(
        state,
        state=phase,
        journal_revision=state.journal_revision + 1,
        phase_started_at=now,
        phase_deadline=None,
        **changes,
    )
    if phase not in _TERMINAL:
        next_state = replace(next_state, phase_deadline=_phase_deadline(next_state, limits))
    return SmtpTransition(code, next_state, command, command != "none")


def _interrupted(state, limits, now, reason):
    if state.state in {"submission_started", "body_pending"}:
        phase, code = "outcome_unknown", "outcome_unknown"
        # RSET can be interpreted as message content in uncertain DATA mode.
        # The owner closes the exact socket and proves quiescence separately.
        command = "none"
    else:
        phase = "rejected_before_acceptance"
        code = {
            "deadline": "deadline_before_data",
            "cancelled": "cancelled_before_data",
            "transport_failed": "transport_before_data",
        }[reason]
        # Pending TLS/SASL/MAIL/RCPT responses do not establish safe command
        # mode either. Only the completed recipient set is known idle here.
        command = "rset_close" if state.state == "recipients_validated" else "none"
    return _advance(state, limits, now, phase, command, code)


def _smtp_transition(state, event, *, limits, now):
    """Propose one fenced transition; commands require owner-persisted journal CAS.

    Duplicate/stale events never emit another command. A terminal outcome cannot
    be upgraded, demoted or retried here, even by later transport observations.
    """
    _validate(state, event, limits, now)
    if event.attempt_id != state.attempt_id:
        return _denied("stale_attempt")
    if event.dispatch_generation != state.dispatch_generation:
        return _denied("stale_generation")
    if event.expected_journal_revision != state.journal_revision:
        return _denied("stale_journal")
    if state.phase_started_at is not None and now < state.phase_started_at:
        return _denied("invalid_transition")
    if state.state in _TERMINAL:
        return SmtpTransition("terminal_unchanged", state, "none", False)
    if event.kind in {"cancelled", "transport_failed"}:
        return _interrupted(state, limits, now, event.kind)
    if event.kind == "deadline":
        if state.phase_deadline is None or now < state.phase_deadline:
            return _denied("invalid_transition")
        return _interrupted(state, limits, now, "deadline")
    if event.kind != _EXPECTED[state.state]:
        return _denied("invalid_transition")
    if (
        event.kind == "recipient_reply"
        and event.recipient_digest != state.recipients[state.next_recipient_index].digest
    ):
        return _denied("invalid_transition")
    if event.kind in _REPLY_EVENTS:
        reply_class = str(event.reply_code // 100) + "xx"
        if reply_class not in {"2xx", "4xx", "5xx"} and not (
            event.kind == "data_ready" and event.reply_code == 354
        ):
            return _denied("invalid_transition")
        if event.kind == "data_ready" and reply_class == "2xx":
            return _denied("invalid_transition")
    else:
        reply_class = None

    expired = state.phase_deadline is not None and now >= state.phase_deadline
    if event.kind == "final_data_reply":
        # A concrete final reply is known evidence even when received late. It
        # cannot undo an already persisted terminal outcome (handled above).
        accepted = reply_class == "2xx"
        return _advance(
            state,
            limits,
            now,
            "accepted_by_server" if accepted else "rejected_before_acceptance",
            "none" if expired else ("quit" if accepted else "rset_close"),
            "accepted" if accepted else "server_refused",
            final_reply_class=reply_class,
        )
    if expired:
        return _interrupted(state, limits, now, "deadline")
    if event.kind == "begin":
        return _advance(state, limits, now, "connecting", "connect", attempt_started_at=now)
    if event.kind == "tls_verified":
        return _advance(state, limits, now, "authenticating", "authenticate")
    if event.kind == "recipient_reply":
        index = state.next_recipient_index
        recipients = (
            state.recipients[:index]
            + (replace(state.recipients[index], reply=reply_class),)
            + state.recipients[index + 1 :]
        )
        changes = {"recipients": recipients, "next_recipient_index": index + 1}
        if reply_class != "2xx":
            return _advance(
                state,
                limits,
                now,
                "rejected_before_acceptance",
                "rset_close",
                "recipient_refused",
                final_reply_class=reply_class,
                **changes,
            )
        complete = index + 1 == len(recipients)
        return _advance(
            state,
            limits,
            now,
            "recipients_validated" if complete else "rcpt_pending",
            "none" if complete else "rcpt",
            **changes,
        )
    if reply_class in {"4xx", "5xx"}:
        return _advance(
            state,
            limits,
            now,
            "rejected_before_acceptance",
            "rset_close",
            "server_refused",
            final_reply_class=reply_class,
        )
    if event.kind == "authenticated":
        return _advance(state, limits, now, "mail_pending", "mail")
    if event.kind == "mail_reply":
        return _advance(state, limits, now, "rcpt_pending", "rcpt", mail_accepted=True)
    if event.kind == "begin_data":
        return _advance(state, limits, now, "submission_started", "data")
    if event.kind == "data_ready":
        return _advance(state, limits, now, "body_pending", "body")
    return _denied("invalid_transition")
