"""Pure Research journal proposals; durable effects and receipt custody stay external.

The caller supplies authenticated owner snapshots. A fingerprint checks their
correspondence, never their authority. No result permits dispatch, retry,
settlement, source verification, publication or remote cancellation.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone
from threading import Event
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, ValidationError, validators
from referencing import Registry

from ai_support.contracts import canonical_json, strict_json

_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_SCHEMA_BYTES = 1_493_392
_UINT = 9_007_199_254_740_991
_ENVELOPE_LIMIT = 262_144
_EVENT_LIMIT = 16_384
_FENCES = ("local_cancel", "authority_revoked", "material_steer", "deadline")
_STATES = ("prepared", "possibly_submitted", "unknown", "rejected", "report_returned")
_BindingValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: type(value) is int
    ),
)


@dataclass(frozen=True, slots=True, repr=False)
class ResearchIdentity:
    binding_json: bytes
    investigation_scope_id: str
    investigation_scope_sha256: str
    operation_id: str
    request_json: bytes
    integration_id: str
    policy_sha256: str
    action_proposal_sha256: str
    grant_id: str
    reservation_id: str
    deadline: datetime
    max_input_bytes: int
    max_output_bytes: int


@dataclass(frozen=True, slots=True, repr=False)
class ResearchReport:
    report_sha256: str
    report_byte_count: int
    identifiable_source_count: int
    structurally_complete: bool
    completion: str
    completion_receipt_sha256: str | None


@dataclass(frozen=True, slots=True, repr=False)
class ResearchUsageReceipt:
    receipt_ref: str
    protected_receipt_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class ResearchRejection:
    retry_class: str
    proof_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class AppliedResearchEvent:
    event_id: str
    event_sha256: str
    expected_revision: int
    resulting_revision: int


@dataclass(frozen=True, slots=True, repr=False)
class ResearchJournal:
    identity: ResearchIdentity
    identity_sha256: str
    request_sha256: str
    created_at: datetime
    revision: int
    state: str
    first_dispatch_at: datetime | None
    provider_job_id: str | None
    fence_reasons: tuple[str, ...]
    reports: tuple[ResearchReport, ...]
    usage_receipts: tuple[ResearchUsageReceipt, ...]
    rejection: ResearchRejection | None
    last_transition_at: datetime
    last_event: AppliedResearchEvent | None
    qualified_for_runtime: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True, repr=False)
class _EventFields:
    event_id: str
    operation_id: str
    identity_sha256: str
    expected_revision: int
    observation_sha256: str


@dataclass(frozen=True, slots=True, repr=False)
class MarkPossibleDispatch(_EventFields):
    kind: str = field(default="mark_possible_dispatch", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class PreSubmissionRejection(_EventFields):
    rejection: ResearchRejection
    kind: str = field(default="pre_submission_rejection", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class Pending(_EventFields):
    provider_job_id: str
    kind: str = field(default="pending", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class TransportLoss(_EventFields):
    kind: str = field(default="transport_loss", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class PublicationFence(_EventFields):
    reason: str
    kind: str = field(default="publication_fence", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class DeadlineReached(_EventFields):
    kind: str = field(default="deadline", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class ReportObserved(_EventFields):
    report: ResearchReport
    provider_job_id: str | None
    kind: str = field(default="report", init=False)


@dataclass(frozen=True, slots=True, repr=False)
class UsageObserved(_EventFields):
    usage: ResearchUsageReceipt
    kind: str = field(default="late_usage", init=False)


ResearchEvent = (
    MarkPossibleDispatch
    | PreSubmissionRejection
    | Pending
    | TransportLoss
    | PublicationFence
    | DeadlineReached
    | ReportObserved
    | UsageObserved
)
_EVENT_KINDS = {
    MarkPossibleDispatch: "mark_possible_dispatch",
    PreSubmissionRejection: "pre_submission_rejection",
    Pending: "pending",
    TransportLoss: "transport_loss",
    PublicationFence: "publication_fence",
    DeadlineReached: "deadline",
    ReportObserved: "report",
    UsageObserved: "late_usage",
}


@dataclass(frozen=True, slots=True, repr=False)
class ResearchTransition:
    journal: ResearchJournal
    disposition: str
    input_fingerprint: str
    journal_fingerprint: str
    evidence_state: str
    publication_fenced: bool
    reservation_disposition: str = field(default="hold_for_owner", init=False)
    qualified_for_runtime: bool = field(default=False, init=False)


_RECORD_TYPES = frozenset(
    (
        ResearchIdentity,
        ResearchReport,
        ResearchUsageReceipt,
        ResearchRejection,
        AppliedResearchEvent,
        ResearchJournal,
        *_EVENT_KINDS,
    )
)


def _fail(code):
    raise ValueError("research_state_" + code) from None


def _cancel(cancel_event):
    if type(cancel_event) is not Event:
        _fail("type")
    if Event.is_set(cancel_event):
        raise RuntimeError("research_state_cancelled") from None


def _exact(value, kind):
    if type(value) is not kind:
        _fail("type")
    if any(kind is record_type for record_type in _RECORD_TYPES):
        for declared in fields(kind):
            try:
                object.__getattribute__(value, declared.name)
            except AttributeError:
                _fail("type")


def _id(value, maximum=512):
    _exact(value, str)
    if not 1 <= len(value) <= maximum:
        _fail("bounds")
    try:
        value.encode("utf-8")
    except UnicodeError:
        _fail("bounds")


def _sha(value):
    _exact(value, str)
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        _fail("bounds")


def _uint(value, minimum=0, maximum=_UINT):
    _exact(value, int)
    if not minimum <= value <= maximum:
        _fail("bounds")


def _enum(value, choices):
    _exact(value, str)
    if value not in choices:
        _fail("bounds")


def _utc(value):
    _exact(value, datetime)
    zone_type = type(value.tzinfo)
    if zone_type is not timezone and zone_type is not ZoneInfo:
        _fail("time")
    if value.utcoffset() != timedelta(0):
        _fail("time")
    return (
        f"{value.year:04d}-{value.month:02d}-{value.day:02d}T"
        f"{value.hour:02d}:{value.minute:02d}:{value.second:02d}.{value.microsecond:06d}Z"
    )


def _bytes(value, maximum):
    _exact(value, bytes)
    if not 1 <= len(value) <= maximum:
        _fail("bounds")


def _walk(value, cancel_event):
    pending = [value]
    while pending:
        _cancel(cancel_event)
        item = pending.pop()
        yield item
        if type(item) is dict:
            pending.extend(item.values())
        elif type(item) is list:
            pending.extend(item)


def _schema(schema_bytes, cancel_event):
    _cancel(cancel_event)
    _exact(schema_bytes, bytes)
    if (
        len(schema_bytes) != _SCHEMA_BYTES
        or hashlib.sha256(schema_bytes).hexdigest() != _SCHEMA_SHA
    ):
        _fail("schema")
    # Only these pinned bytes reach json.loads; caller payloads use strict_json.
    schema = json.loads(schema_bytes)
    for item in _walk(schema, cancel_event):
        if type(item) is dict:
            for name in ("$ref", "$dynamicRef"):
                if name in item and not item[name].startswith("#/"):
                    _fail("schema")
    return _BindingValidator({**schema, "$ref": "#/$defs/Binding"}, registry=Registry())


def _json(content, maximum, cancel_event):
    _bytes(content, maximum)
    _cancel(cancel_event)
    try:
        value = strict_json(content, max_bytes=maximum, max_nodes=100_000)
    except (UnicodeError, json.JSONDecodeError):
        _fail("json")
    except RecursionError:
        _fail("bounds")
    except ValueError as error:
        if str(error) in ("JSON exceeds limit", "JSON structure exceeds limit"):
            _fail("bounds")
        if str(error) == "Unsupported canonical JSON":
            _fail("json" if isinstance(error.__cause__, UnicodeError) else "bounds")
        _fail("json")
    for _ in _walk(value, cancel_event):
        pass
    if canonical_json(value) != content:
        _fail("canonical")
    return value


def _byte_ref(value):
    return {"sha256": hashlib.sha256(value).hexdigest(), "byte_count": len(value)}


def _identity_value(identity):
    return {
        "binding_json": _byte_ref(identity.binding_json),
        "investigation_scope_id": identity.investigation_scope_id,
        "investigation_scope_sha256": identity.investigation_scope_sha256,
        "operation_id": identity.operation_id,
        "request_json": _byte_ref(identity.request_json),
        "integration_id": identity.integration_id,
        "policy_sha256": identity.policy_sha256,
        "action_proposal_sha256": identity.action_proposal_sha256,
        "grant_id": identity.grant_id,
        "reservation_id": identity.reservation_id,
        "deadline": _utc(identity.deadline),
        "max_input_bytes": identity.max_input_bytes,
        "max_output_bytes": identity.max_output_bytes,
    }


def _envelope(kind, value):
    return canonical_json({"version": 1, "kind": kind, "value": value})


def _fingerprint(kind, value):
    return hashlib.sha256(_envelope(kind, value)).hexdigest()


def _aggregate(kind, value, identity, code):
    if (
        len(_envelope(kind, value)) + len(identity.binding_json) + len(identity.request_json)
        > _ENVELOPE_LIMIT
    ):
        _fail(code)


def _identity(identity, validator, cancel_event):
    _exact(identity, ResearchIdentity)
    for value in (
        identity.investigation_scope_id,
        identity.operation_id,
        identity.integration_id,
        identity.grant_id,
        identity.reservation_id,
    ):
        _id(value)
    for value in (
        identity.investigation_scope_sha256,
        identity.policy_sha256,
        identity.action_proposal_sha256,
    ):
        _sha(value)
    _utc(identity.deadline)
    _uint(identity.max_input_bytes, 1, _ENVELOPE_LIMIT)
    _uint(identity.max_output_bytes, 1)
    _bytes(identity.binding_json, 16_384)
    _bytes(identity.request_json, identity.max_input_bytes)
    binding = _json(identity.binding_json, 16_384, cancel_event)
    try:
        validator.validate(binding)
    except ValidationError:
        _fail("schema")
    request = _json(identity.request_json, identity.max_input_bytes, cancel_event)
    if (
        type(request) is not dict
        or set(request) != {"input", "model"}
        or type(request["input"]) is not str
        or not request["input"]
        or request["model"] not in ("mini", "pro")
    ):
        _fail("schema")
    value = {"schema_sha256": _SCHEMA_SHA, **_identity_value(identity)}
    _aggregate("public-web-research-identity-v1", value, identity, "bounds")
    return _fingerprint("public-web-research-identity-v1", value)


def _report(report):
    _exact(report, ResearchReport)
    _sha(report.report_sha256)
    _uint(report.report_byte_count)
    _uint(report.identifiable_source_count)
    _exact(report.structurally_complete, bool)
    _enum(report.completion, ("confirmed", "not_confirmed"))
    if report.completion_receipt_sha256 is not None:
        _sha(report.completion_receipt_sha256)
    if (report.completion == "confirmed") != (report.completion_receipt_sha256 is not None):
        _fail("bounds")


def _report_value(report):
    return {
        "report_sha256": report.report_sha256,
        "report_byte_count": report.report_byte_count,
        "identifiable_source_count": report.identifiable_source_count,
        "structurally_complete": report.structurally_complete,
        "completion": report.completion,
        "completion_receipt_sha256": report.completion_receipt_sha256,
    }


def _usage(usage):
    _exact(usage, ResearchUsageReceipt)
    _id(usage.receipt_ref)
    _sha(usage.protected_receipt_sha256)


def _usage_value(usage):
    return {
        "receipt_ref": usage.receipt_ref,
        "protected_receipt_sha256": usage.protected_receipt_sha256,
    }


def _rejection(rejection):
    _exact(rejection, ResearchRejection)
    _enum(rejection.retry_class, ("permanent", "explicitly_replay_safe_transient"))
    _sha(rejection.proof_sha256)


def _rejection_value(rejection):
    return (
        None
        if rejection is None
        else {"retry_class": rejection.retry_class, "proof_sha256": rejection.proof_sha256}
    )


def _applied_value(applied):
    return (
        None
        if applied is None
        else {
            "event_id": applied.event_id,
            "event_sha256": applied.event_sha256,
            "expected_revision": applied.expected_revision,
            "resulting_revision": applied.resulting_revision,
        }
    )


def _journal_value(journal):
    return {
        "schema_sha256": _SCHEMA_SHA,
        "identity": _identity_value(journal.identity),
        "identity_sha256": journal.identity_sha256,
        "request_sha256": journal.request_sha256,
        "created_at": _utc(journal.created_at),
        "revision": journal.revision,
        "state": journal.state,
        "first_dispatch_at": None
        if journal.first_dispatch_at is None
        else _utc(journal.first_dispatch_at),
        "provider_job_id": journal.provider_job_id,
        "fence_reasons": list(journal.fence_reasons),
        "reports": [_report_value(report) for report in journal.reports],
        "usage_receipts": [_usage_value(usage) for usage in journal.usage_receipts],
        "rejection": _rejection_value(journal.rejection),
        "last_transition_at": _utc(journal.last_transition_at),
        "last_event": _applied_value(journal.last_event),
    }


def _journal(journal, validator, cancel_event):
    _exact(journal, ResearchJournal)
    identity_sha = _identity(journal.identity, validator, cancel_event)
    _sha(journal.identity_sha256)
    _sha(journal.request_sha256)
    _utc(journal.created_at)
    _utc(journal.last_transition_at)
    _uint(journal.revision)
    _enum(journal.state, _STATES)
    if journal.first_dispatch_at is not None:
        _utc(journal.first_dispatch_at)
    if journal.provider_job_id is not None:
        _id(journal.provider_job_id)
    for collection, maximum in (
        (journal.fence_reasons, 4),
        (journal.reports, 32),
        (journal.usage_receipts, 64),
    ):
        _exact(collection, tuple)
        if len(collection) > maximum:
            _fail("history_bounds")
    for reason in journal.fence_reasons:
        _cancel(cancel_event)
        _enum(reason, _FENCES)
    for report in journal.reports:
        _cancel(cancel_event)
        _report(report)
    for usage in journal.usage_receipts:
        _cancel(cancel_event)
        _usage(usage)
    if journal.rejection is not None:
        _rejection(journal.rejection)
    applied = journal.last_event
    if applied is not None:
        _exact(applied, AppliedResearchEvent)
        _id(applied.event_id, 128)
        _sha(applied.event_sha256)
        _uint(applied.expected_revision)
        _uint(applied.resulting_revision, 1)
    _exact(journal.qualified_for_runtime, bool)
    if (
        journal.identity_sha256 != identity_sha
        or journal.request_sha256 != hashlib.sha256(journal.identity.request_json).hexdigest()
    ):
        _fail("identity")
    if (
        journal.qualified_for_runtime
        or journal.created_at > journal.last_transition_at
        or journal.created_at >= journal.identity.deadline
    ):
        _fail("journal")
    if journal.first_dispatch_at is not None and not (
        journal.created_at <= journal.first_dispatch_at <= journal.last_transition_at
        and journal.first_dispatch_at < journal.identity.deadline
    ):
        _fail("journal")
    if (journal.revision == 0) != (applied is None):
        _fail("journal")
    if applied is not None and (
        applied.resulting_revision != journal.revision
        or applied.expected_revision + 1 != journal.revision
    ):
        _fail("journal")
    if journal.fence_reasons != tuple(
        reason for reason in _FENCES if reason in journal.fence_reasons
    ):
        _fail("journal")
    if ("deadline" in journal.fence_reasons) != (
        journal.last_transition_at >= journal.identity.deadline
    ):
        _fail("journal")
    if journal.revision == 0 and (
        journal.state != "prepared"
        or journal.created_at != journal.last_transition_at
        or journal.fence_reasons
        or journal.usage_receipts
    ):
        _fail("journal")
    if len(set(journal.reports)) != len(journal.reports) or len(set(journal.usage_receipts)) != len(
        journal.usage_receipts
    ):
        _fail("journal")
    report_counts, usage_pins = {}, {}
    for report in journal.reports:
        _cancel(cancel_event)
        if (
            report.report_sha256 in report_counts
            and report_counts[report.report_sha256] != report.report_byte_count
        ):
            _fail("journal")
        report_counts[report.report_sha256] = report.report_byte_count
    for usage in journal.usage_receipts:
        _cancel(cancel_event)
        if (
            usage.receipt_ref in usage_pins
            and usage_pins[usage.receipt_ref] != usage.protected_receipt_sha256
        ):
            _fail("journal")
        usage_pins[usage.receipt_ref] = usage.protected_receipt_sha256
    confirmed = any(report.completion == "confirmed" for report in journal.reports)
    if journal.state == "prepared" and (
        journal.first_dispatch_at is not None
        or journal.provider_job_id is not None
        or journal.reports
        or journal.rejection is not None
    ):
        _fail("journal")
    if journal.state in ("possibly_submitted", "unknown", "report_returned") and (
        journal.first_dispatch_at is None or journal.rejection is not None
    ):
        _fail("journal")
    if journal.state == "possibly_submitted" and (
        journal.reports or journal.provider_job_id is not None or journal.fence_reasons
    ):
        _fail("journal")
    if (journal.state == "report_returned") != confirmed:
        _fail("journal")
    if journal.state == "rejected" and (
        journal.rejection is None or journal.provider_job_id is not None or journal.reports
    ):
        _fail("journal")
    _aggregate(
        "public-web-research-journal-v1",
        _journal_value(journal),
        journal.identity,
        "history_bounds",
    )


def _event(event, cancel_event):
    event_type = type(event)
    kind = next((name for allowed, name in _EVENT_KINDS.items() if event_type is allowed), None)
    if kind is None:
        _fail("type")
    _exact(event, event_type)
    _id(event.event_id, 128)
    _id(event.operation_id)
    _sha(event.identity_sha256)
    _uint(event.expected_revision)
    _sha(event.observation_sha256)
    if type(event.kind) is not str or event.kind != kind:
        _fail("type")
    value = {
        "schema_sha256": _SCHEMA_SHA,
        "kind": kind,
        "event_id": event.event_id,
        "operation_id": event.operation_id,
        "identity_sha256": event.identity_sha256,
        "expected_revision": event.expected_revision,
        "observation_sha256": event.observation_sha256,
    }
    if type(event) is PreSubmissionRejection:
        _rejection(event.rejection)
        value["rejection"] = _rejection_value(event.rejection)
    elif type(event) is Pending:
        _id(event.provider_job_id)
        value["provider_job_id"] = event.provider_job_id
    elif type(event) is PublicationFence:
        _enum(event.reason, _FENCES[:-1])
        value["reason"] = event.reason
    elif type(event) is ReportObserved:
        _report(event.report)
        if event.provider_job_id is not None:
            _id(event.provider_job_id)
        value.update(report=_report_value(event.report), provider_job_id=event.provider_job_id)
    elif type(event) is UsageObserved:
        _usage(event.usage)
        value["usage"] = _usage_value(event.usage)
    encoded = _envelope("public-web-research-event-v1", value)
    if len(encoded) > _EVENT_LIMIT:
        _fail("bounds")
    _cancel(cancel_event)
    return hashlib.sha256(encoded).hexdigest()


def _fence(journal, reason):
    return replace(
        journal,
        fence_reasons=tuple(
            item for item in _FENCES if item == reason or item in journal.fence_reasons
        ),
        state="unknown" if journal.state == "possibly_submitted" else journal.state,
    )


def _bind_job(journal, job):
    if job is None:
        return journal
    if journal.provider_job_id is not None and journal.provider_job_id != job:
        _fail("observation_conflict")
    return replace(journal, provider_job_id=job)


def _reduce(journal, event, now, cancel_event):
    if now >= journal.identity.deadline:
        journal = _fence(journal, "deadline")
    kind = type(event)
    if kind is MarkPossibleDispatch:
        if journal.state != "prepared" or journal.fence_reasons:
            _fail("transition")
        return replace(journal, state="possibly_submitted", first_dispatch_at=now)
    if kind is PublicationFence:
        return _fence(journal, event.reason)
    if kind is DeadlineReached:
        return _fence(journal, "deadline")
    if kind is UsageObserved:
        for usage in journal.usage_receipts:
            _cancel(cancel_event)
            if usage.receipt_ref == event.usage.receipt_ref:
                if usage != event.usage:
                    _fail("observation_conflict")
                return journal
        if len(journal.usage_receipts) == 64:
            _fail("history_bounds")
        return replace(journal, usage_receipts=(*journal.usage_receipts, event.usage))
    if kind is PreSubmissionRejection:
        if journal.provider_job_id is not None or journal.reports:
            _fail("transition")
        if journal.rejection is not None and journal.rejection != event.rejection:
            _fail("observation_conflict")
        return replace(journal, state="rejected", rejection=event.rejection)
    if journal.first_dispatch_at is None or journal.rejection is not None:
        _fail("transition")
    if kind is Pending:
        journal = _bind_job(journal, event.provider_job_id)
    elif kind is ReportObserved:
        journal = _bind_job(journal, event.provider_job_id)
        for report in journal.reports:
            _cancel(cancel_event)
            if (
                report.report_sha256 == event.report.report_sha256
                and report.report_byte_count != event.report.report_byte_count
            ):
                _fail("observation_conflict")
        if event.report not in journal.reports:
            if len(journal.reports) == 32:
                _fail("history_bounds")
            journal = replace(journal, reports=(*journal.reports, event.report))
        if event.report.completion == "confirmed":
            return replace(journal, state="report_returned")
    return replace(
        journal, state="report_returned" if journal.state == "report_returned" else "unknown"
    )


def _transition(journal, disposition, input_fingerprint, cancel_event):
    evidence = "none"
    for report in journal.reports:
        _cancel(cancel_event)
        if (
            report.completion == "confirmed"
            and report.structurally_complete
            and 0 < report.report_byte_count <= journal.identity.max_output_bytes
            and report.identifiable_source_count > 0
        ):
            evidence = "unverified"
        elif evidence == "none":
            evidence = "unusable"
    result = ResearchTransition(
        journal,
        disposition,
        input_fingerprint,
        _fingerprint("public-web-research-journal-v1", _journal_value(journal)),
        evidence,
        bool(journal.fence_reasons),
    )
    _cancel(cancel_event)
    return result


def _prepare_research_journal(
    *, identity: ResearchIdentity, now: datetime, schema_bytes: bytes, cancel_event: Event
) -> ResearchJournal:
    validator = _schema(schema_bytes, cancel_event)
    identity_sha = _identity(identity, validator, cancel_event)
    _utc(now)
    if now >= identity.deadline:
        _fail("time")
    journal = ResearchJournal(
        identity,
        identity_sha,
        hashlib.sha256(identity.request_json).hexdigest(),
        now,
        0,
        "prepared",
        None,
        None,
        (),
        (),
        (),
        None,
        now,
        None,
    )
    _aggregate("public-web-research-journal-v1", _journal_value(journal), identity, "bounds")
    _cancel(cancel_event)
    return journal


def _advance_research(
    journal: ResearchJournal,
    event: ResearchEvent,
    *,
    now: datetime,
    schema_bytes: bytes,
    cancel_event: Event,
) -> ResearchTransition:
    validator = _schema(schema_bytes, cancel_event)
    _journal(journal, validator, cancel_event)
    _utc(now)
    event_sha = _event(event, cancel_event)
    if now < journal.last_transition_at:
        _fail("time")
    if type(event) is DeadlineReached and now < journal.identity.deadline:
        _fail("time")
    if (
        event.operation_id != journal.identity.operation_id
        or event.identity_sha256 != journal.identity_sha256
    ):
        _fail("identity")
    input_fingerprint = _fingerprint(
        "public-web-research-transition-input-v1",
        {
            "schema_sha256": _SCHEMA_SHA,
            "journal_fingerprint": _fingerprint(
                "public-web-research-journal-v1", _journal_value(journal)
            ),
            "event_fingerprint": event_sha,
            "now": _utc(now),
        },
    )
    if journal.last_event is not None and event.event_id == journal.last_event.event_id:
        if event_sha != journal.last_event.event_sha256:
            _fail("event_conflict")
        return _transition(journal, "replay", input_fingerprint, cancel_event)
    if event.expected_revision != journal.revision:
        return _transition(journal, "stale", input_fingerprint, cancel_event)
    if journal.revision == _UINT:
        _fail("overflow")
    candidate = _reduce(journal, event, now, cancel_event)
    candidate = replace(
        candidate,
        revision=journal.revision + 1,
        last_transition_at=now,
        last_event=AppliedResearchEvent(
            event.event_id, event_sha, journal.revision, journal.revision + 1
        ),
    )
    _aggregate(
        "public-web-research-journal-v1",
        _journal_value(candidate),
        candidate.identity,
        "history_bounds",
    )
    return _transition(candidate, "applied", input_fingerprint, cancel_event)
