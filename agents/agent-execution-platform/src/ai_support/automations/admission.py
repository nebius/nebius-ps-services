"""Pure occurrence proposals over explicit scheduling and accounting attestations.

This module cannot authenticate its supplied owners or reserve any capacity.
An observation fingerprint and a positive proposal never grant runtime authority.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime
from typing import Any, Literal

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry

from ai_support.automations.calendar import (
    AutomationScope,
    CompiledTrigger,
    SlotWindow,
    _match_slot,
    _nominal_slot_key,
)
from ai_support.contracts import canonical_json, strict_json

_ERROR = "automation_admission_input"
_SCHEMA_SIZE = 1_493_392
_SCHEMA_SHA = "97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b"
_WIRE_LIMIT = 1_048_576
_AGGREGATE_LIMIT = 16 * _WIRE_LIMIT
_MAX_ROWS = 4096
_HEX = re.compile(r"[a-f0-9]{64}", re.ASCII)
_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.([0-9]+))?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})",
    re.ASCII,
)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_DEFINITIONS = (
    "AutomationRevision",
    "AutomationOccurrenceCandidate",
    "WorkAuthorization",
    "WorkAuthorizationState",
    "AutomationOccurrence",
)


def _strict_pattern(validator, pattern, value, schema):
    # JSON Schema's dollar anchor permits a terminal newline; SHA pins do not.
    if pattern in ("^[a-f0-9]{64}$", "^[0-9a-f]{64}$") and type(value) is str:
        if _HEX.fullmatch(value) is None:
            yield ValidationError("Invalid digest")
        return
    yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, value, schema)


_Validator = validators.extend(
    Draft202012Validator,
    validators={"pattern": _strict_pattern},
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _checker, value: type(value) is int
    ),
)

Code = Literal[
    "existing",
    "admit",
    "buffer",
    "already_buffered",
    "scope_mismatch",
    "binding_mismatch",
    "identity_mismatch",
    "snapshot_unavailable",
    "receipt_denied",
    "receipt_unavailable",
    "revision_changed",
    "generation_changed",
    "state_blocked",
    "authority_denied",
    "authority_unavailable",
    "expired",
    "future_slot",
    "catchup_expired",
    "missed_skipped",
    "missed_unknown",
    "not_latest",
    "period_changed",
    "ledger_incoherent",
    "occurrence_limit",
    "cost_limit",
    "action_limit",
    "overlap_skipped",
    "buffer_full",
    "calendar_invalid_window",
    "calendar_timezone_unavailable",
    "calendar_timezone_mismatch",
    "calendar_noncanonical_slot",
    "calendar_no_eligible_slot",
    "calendar_search_budget_exceeded",
]


def _invalid() -> None:
    raise ValueError(_ERROR)


def _id(value: object) -> None:
    if type(value) is not str or not 1 <= len(value) <= 512:
        _invalid()
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _sha(value: object) -> None:
    if type(value) is not str or _HEX.fullmatch(value) is None:
        _invalid()


def _int(value: object, minimum: int | None = 0) -> None:
    if type(value) is not int or (minimum is not None and value < minimum):
        _invalid()


def _utc(value: object) -> None:
    if type(value) is not datetime or value.tzinfo is not UTC or value.fold != 0:
        _invalid()


def _choice(value: object, choices: tuple[str, ...]) -> None:
    if type(value) is not str or value not in choices:
        _invalid()


@dataclass(frozen=True, slots=True, repr=False)
class AutomationRecord:
    definition: str
    body: bytes
    sha256: str

    def __post_init__(self) -> None:
        _record_shape(self)


@dataclass(frozen=True, slots=True, repr=False)
class DeliveryContext:
    clock_event_id: str
    candidate_sha256: str
    tenant_id: str
    application_project_id: str
    automation_id: str
    revision_sha256: str
    origin: Literal["scheduled", "catchup", "manual"]
    selected_at: datetime
    selection_evidence_ref: str
    selection_evidence_sha256: str
    latest_due_slot: datetime | None
    latest_due_complete: bool

    def __post_init__(self) -> None:
        _delivery_shape(self)


@dataclass(frozen=True, slots=True, repr=False)
class BufferedCandidate:
    nominal_slot_key: str
    delivery: DeliveryContext

    def __post_init__(self) -> None:
        _sha(self.nominal_slot_key)
        _delivery_shape(self.delivery)


@dataclass(frozen=True, slots=True, repr=False)
class UnsettledAutomationHold:
    reservation_id: str
    period_index: int
    cost_limit_microunits: int
    cost_charged_microunits: int
    actions_limit: int
    actions_charged: int
    state: Literal["held", "unknown"]

    def __post_init__(self) -> None:
        _hold_shape(self)


@dataclass(frozen=True, slots=True, repr=False)
class AutomationAdmissionSnapshot:
    snapshot_id: str
    snapshot_revision: int
    tenant_id: str
    application_project_id: str
    automation_id: str
    revision_sha256: str
    work_authorization_sha256: str
    authorization_state_sha256: str
    current_work_authorization_revision: int
    current_authorization_revision: int
    current_activation_generation: int
    evaluated_at: datetime
    owner_evidence_ref: str
    owner_evidence_sha256: str
    read_receipt: Literal["allowed", "denied", "unavailable"]
    launch_authority: Literal["allowed", "denied", "unavailable"]
    complete: bool
    prior_occurrence: AutomationRecord | None
    active_run_ids: tuple[str, ...]
    buffered: BufferedCandidate | None
    first_activation_period_anchor_at: datetime
    first_activation_period_seconds: int
    lifetime_admitted_runs: int
    current_period_index: int
    settled_current_cost_microunits: int
    settled_current_actions: int
    unsettled_holds: tuple[UnsettledAutomationHold, ...]
    root_envelope_digest: str
    root_cost_remaining_microunits: int
    proposed_run_cost_microunits: int
    root_deadline: datetime

    def __post_init__(self) -> None:
        _snapshot_shape(self)


@dataclass(frozen=True, slots=True, repr=False)
class AutomationAdmissionResult:
    code: Code
    action: Literal["existing", "admit", "buffer", "none"]
    nominal_slot_key: str | None
    period_index: int | None
    proposed_cost_microunits: int
    proposed_occurrence_increment: Literal[0, 1]
    proposed_action_increment: Literal[0]
    original_occurrence: AutomationRecord | None
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _record_shape(record: AutomationRecord) -> None:
    if type(record) is not AutomationRecord:
        _invalid()
    _choice(record.definition, _DEFINITIONS)
    if type(record.body) is not bytes or len(record.body) > _WIRE_LIMIT:
        _invalid()
    _sha(record.sha256)
    if hashlib.sha256(record.body).hexdigest() != record.sha256:
        _invalid()


def _delivery_shape(delivery: DeliveryContext) -> None:
    if type(delivery) is not DeliveryContext:
        _invalid()
    for value in (
        delivery.clock_event_id,
        delivery.tenant_id,
        delivery.application_project_id,
        delivery.automation_id,
        delivery.selection_evidence_ref,
    ):
        _id(value)
    for value in (
        delivery.candidate_sha256,
        delivery.revision_sha256,
        delivery.selection_evidence_sha256,
    ):
        _sha(value)
    _choice(delivery.origin, ("scheduled", "catchup", "manual"))
    _utc(delivery.selected_at)
    if type(delivery.latest_due_complete) is not bool:
        _invalid()
    if delivery.latest_due_slot is not None:
        _utc(delivery.latest_due_slot)
    if delivery.origin != "catchup":
        if delivery.latest_due_slot is not None or delivery.latest_due_complete:
            _invalid()
    elif delivery.latest_due_slot is not None and not delivery.latest_due_complete:
        _invalid()


def _hold_shape(hold: UnsettledAutomationHold) -> None:
    if type(hold) is not UnsettledAutomationHold:
        _invalid()
    _id(hold.reservation_id)
    _int(hold.period_index, None)
    for value in (
        hold.cost_limit_microunits,
        hold.cost_charged_microunits,
        hold.actions_limit,
        hold.actions_charged,
    ):
        _int(value)
    _choice(hold.state, ("held", "unknown"))
    if (
        hold.cost_charged_microunits > hold.cost_limit_microunits
        or hold.actions_charged > hold.actions_limit
    ):
        _invalid()


def _snapshot_shape(snapshot: AutomationAdmissionSnapshot) -> None:
    if type(snapshot) is not AutomationAdmissionSnapshot:
        _invalid()
    for value in (
        snapshot.snapshot_id,
        snapshot.tenant_id,
        snapshot.application_project_id,
        snapshot.automation_id,
        snapshot.owner_evidence_ref,
    ):
        _id(value)
    for value in (
        snapshot.revision_sha256,
        snapshot.work_authorization_sha256,
        snapshot.authorization_state_sha256,
        snapshot.owner_evidence_sha256,
        snapshot.root_envelope_digest,
    ):
        _sha(value)
    for value in (
        snapshot.snapshot_revision,
        snapshot.current_activation_generation,
        snapshot.lifetime_admitted_runs,
        snapshot.settled_current_cost_microunits,
        snapshot.settled_current_actions,
        snapshot.root_cost_remaining_microunits,
    ):
        _int(value)
    for value in (
        snapshot.current_work_authorization_revision,
        snapshot.current_authorization_revision,
        snapshot.first_activation_period_seconds,
        snapshot.proposed_run_cost_microunits,
    ):
        _int(value, 1)
    _int(snapshot.current_period_index, None)
    for value in (
        snapshot.evaluated_at,
        snapshot.first_activation_period_anchor_at,
        snapshot.root_deadline,
    ):
        _utc(value)
    for value in (snapshot.read_receipt, snapshot.launch_authority):
        _choice(value, ("allowed", "denied", "unavailable"))
    if type(snapshot.complete) is not bool:
        _invalid()
    if snapshot.prior_occurrence is not None:
        _record_shape(snapshot.prior_occurrence)
        if snapshot.prior_occurrence.definition != "AutomationOccurrence":
            _invalid()
    if snapshot.buffered is not None:
        if type(snapshot.buffered) is not BufferedCandidate:
            _invalid()
        _sha(snapshot.buffered.nominal_slot_key)
        _delivery_shape(snapshot.buffered.delivery)
    for rows in (snapshot.active_run_ids, snapshot.unsettled_holds):
        if type(rows) is not tuple or len(rows) > _MAX_ROWS:
            _invalid()
    seen = set()
    for value in snapshot.active_run_ids:
        _id(value)
        if value in seen:
            _invalid()
        seen.add(value)
    seen.clear()
    for hold in snapshot.unsettled_holds:
        _hold_shape(hold)
        if hold.reservation_id in seen:
            _invalid()
        seen.add(hold.reservation_id)


def _schema(schema_bytes: bytes) -> dict[str, Any]:
    if (
        type(schema_bytes) is not bytes
        or len(schema_bytes) != _SCHEMA_SIZE
        or hashlib.sha256(schema_bytes).hexdigest() != _SCHEMA_SHA
    ):
        _invalid()
    # This is one exact accepted schema, not an arbitrary larger wire record.
    return strict_json(schema_bytes, max_bytes=_SCHEMA_SIZE)


def _record(record: AutomationRecord, definition: str, schema: dict[str, Any]) -> dict[str, Any]:
    _record_shape(record)
    if record.definition != definition:
        _invalid()
    try:
        parsed = strict_json(record.body, max_bytes=_WIRE_LIMIT)
        if type(parsed) is not dict or canonical_json(parsed) != record.body:
            _invalid()
        _Validator(
            {**schema, "$ref": "#/$defs/" + definition},
            registry=Registry(),
            format_checker=FormatChecker(),
        ).validate(parsed)
    except (ValueError, UnicodeError, RecursionError, ValidationError):
        raise ValueError(_ERROR) from None
    return parsed


def _instant(value: str) -> datetime:
    match = _STAMP.fullmatch(value)
    if match is None or any(digit != "0" for digit in (match[1] or "")[6:]):
        _invalid()
    try:
        return datetime.fromisoformat(value.upper().replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError):
        raise ValueError(_ERROR) from None


def _ticks(value: datetime) -> int:
    delta = value - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _decimal(value: int) -> str:
    negative = value < 0
    value = abs(value)
    parts = []
    while value >= 1_000_000_000:
        value, remainder = divmod(value, 1_000_000_000)
        parts.append(f"{remainder:09d}")
    return ("-" if negative else "") + str(value) + "".join(reversed(parts))


def _project(value: Any) -> Any:
    if value is None or type(value) in (str, bool):
        return value
    if type(value) is int:
        return _decimal(value)
    if type(value) is datetime:
        return _decimal(_ticks(value))
    if type(value) is bytes:
        return {"sha256": hashlib.sha256(value).hexdigest(), "length": _decimal(len(value))}
    if type(value) is tuple:
        return [_project(item) for item in value]
    if type(value) is CompiledTrigger:
        zone = value.zone
        return {
            "trigger": _project(value.trigger),
            "canonical_trigger": _project(value.canonical_trigger),
            "trigger_digest": value.trigger_digest,
            "zone": None
            if zone is None
            else {
                "name": zone.name,
                "version": zone.version,
                "content_sha256": zone.content_sha256,
            },
        }
    result = {}
    for item in fields(value):
        if type(value) is AutomationAdmissionResult and item.name == "fingerprint":
            continue
        member = getattr(value, item.name)
        if type(value) is AutomationAdmissionSnapshot:
            if item.name == "active_run_ids":
                member = tuple(sorted(member, key=lambda name: name.encode("utf-8")))
            elif item.name == "unsettled_holds":
                member = tuple(sorted(member, key=lambda row: row.reservation_id.encode("utf-8")))
        result[item.name] = _project(member)
    return result


def _calendar_match(compiled: CompiledTrigger, window: SlotWindow, nominal: datetime):
    try:
        return _match_slot(compiled, window, nominal_at=nominal)
    except ValueError as error:
        if error.args != ("automation_calendar_input",):
            raise
        raise ValueError(_ERROR) from None


def _plan_automation_occurrence(
    revision: AutomationRecord,
    candidate: AutomationRecord,
    work_authorization: AutomationRecord,
    authorization_state: AutomationRecord,
    compiled: CompiledTrigger,
    delivery: DeliveryContext,
    snapshot: AutomationAdmissionSnapshot,
    *,
    schema_bytes: bytes,
    now: datetime,
) -> AutomationAdmissionResult:
    """Return a complete request-bound proposal, never a reservation or grant."""
    _utc(now)
    _delivery_shape(delivery)
    _snapshot_shape(snapshot)
    records = (revision, candidate, work_authorization, authorization_state)
    if snapshot.prior_occurrence is not None:
        records += (snapshot.prior_occurrence,)
    for record in records:
        _record_shape(record)
    if sum(len(record.body) for record in records) > _AGGREGATE_LIMIT:
        _invalid()
    schema = _schema(schema_bytes)
    rev = _record(revision, "AutomationRevision", schema)
    event = _record(candidate, "AutomationOccurrenceCandidate", schema)
    grant = _record(work_authorization, "WorkAuthorization", schema)
    state = _record(authorization_state, "WorkAuthorizationState", schema)
    prior = (
        None
        if snapshot.prior_occurrence is None
        else _record(snapshot.prior_occurrence, "AutomationOccurrence", schema)
    )
    slot = _instant(event["nominal_slot"])
    starts, ends, expires, anchor = (
        _instant(rev[name])
        for name in ("starts_at", "ends_at", "expires_at", "budget_period_anchor_at")
    )
    grant_expires, lease_expires = (
        _instant(grant["expires_at"]),
        _instant(state["lease_expires_at"]),
    )
    prior_slot = None if prior is None else _instant(prior["nominal_slot"])
    window = SlotWindow(starts, ends, expires, grant_expires)
    # Validate the entire imported compiled record before any ordinary denial.
    # Retain ordinary results until their ordered semantic stage; do not search.
    matched = _calendar_match(compiled, window, slot)
    latest_matched = (
        None
        if delivery.latest_due_slot is None
        else _calendar_match(compiled, window, delivery.latest_due_slot)
    )
    scope = AutomationScope(snapshot.tenant_id, snapshot.application_project_id)
    key = _nominal_slot_key(scope, snapshot.automation_id, slot)
    request = {
        name: _project(value)
        for name, value in (
            ("revision", revision),
            ("candidate", candidate),
            ("work_authorization", work_authorization),
            ("authorization_state", authorization_state),
            ("compiled", compiled),
            ("delivery", delivery),
            ("snapshot", snapshot),
            ("schema_bytes", schema_bytes),
            ("now", now),
        )
    }

    def result(
        code: Code,
        *,
        action: Literal["existing", "admit", "buffer", "none"] = "none",
        nominal: str | None = None,
        period: int | None = None,
        cost: int = 0,
        increment: Literal[0, 1] = 0,
        original: AutomationRecord | None = None,
    ) -> AutomationAdmissionResult:
        proposal = AutomationAdmissionResult(
            code, action, nominal, period, cost, increment, 0, original, ""
        )
        payload = {
            "version": 2,
            "kind": "automation-admission-proposal-v2",
            "value": {"request": request, "result": _project(proposal)},
        }
        return replace(proposal, fingerprint=hashlib.sha256(canonical_json(payload)).hexdigest())

    # 1. Bind the immutable original event, not today's revision/authority pins.
    if any(
        rev[name] != getattr(delivery, name) or rev[name] != getattr(snapshot, name)
        for name in ("tenant_id", "application_project_id", "automation_id")
    ):
        return result("scope_mismatch")
    if (
        delivery.clock_event_id != event["clock_event_id"]
        or delivery.candidate_sha256 != candidate.sha256
        or delivery.revision_sha256 != revision.sha256
        or event["automation_revision"] != rev["revision"]
        or delivery.selected_at > now
        or slot > delivery.selected_at
        or (
            delivery.latest_due_slot is not None and delivery.latest_due_slot > delivery.selected_at
        )
    ):
        return result("binding_mismatch")

    # 2. Current receipt-read permission may return the untouched old receipt.
    if snapshot.evaluated_at != now or not snapshot.complete:
        return result("snapshot_unavailable")
    if prior is not None and (
        any(
            prior[name] != rev[name]
            for name in ("tenant_id", "application_project_id", "automation_id")
        )
        or prior_slot != slot
        or prior["nominal_slot_key"] != key
    ):
        return result("identity_mismatch")
    if snapshot.read_receipt == "denied":
        return result("receipt_denied")
    if snapshot.read_receipt == "unavailable":
        return result("receipt_unavailable")
    if prior is not None:
        return result(
            "existing", action="existing", nominal=key, original=snapshot.prior_occurrence
        )

    # 3. Only current active revision and exact current grant bindings admit work.
    if revision.sha256 != snapshot.revision_sha256:
        return result("revision_changed")
    if event["activation_generation"] != rev["activation_generation"] or (
        event["activation_generation"] != snapshot.current_activation_generation
    ):
        return result("generation_changed")
    if rev["state"] != "active" or grant["state"] != "active" or state["state"] != "authorized":
        return result("state_blocked")
    if (
        work_authorization.sha256 != snapshot.work_authorization_sha256
        or authorization_state.sha256 != snapshot.authorization_state_sha256
    ):
        return result("binding_mismatch")
    if any(grant[name] != rev[name] for name in ("tenant_id", "application_project_id")):
        return result("scope_mismatch")
    if any(grant[name] != rev[name] for name in ("cloud_workspace_id", "work_authorization_id")):
        return result("binding_mismatch")
    if (
        grant["revision"] != snapshot.current_work_authorization_revision
        or grant["authorization_revision"] != snapshot.current_authorization_revision
    ):
        return result("revision_changed")
    if (
        compiled.canonical_trigger != canonical_json(rev["trigger"])
        or event["trigger_digest"] != compiled.trigger_digest
    ):
        return result("binding_mismatch")
    if snapshot.launch_authority == "denied":
        return result("authority_denied")
    if snapshot.launch_authority == "unavailable":
        return result("authority_unavailable")
    if now >= min(grant_expires, lease_expires, ends, expires, snapshot.root_deadline):
        return result("expired")

    # 4. Calendar ownership and the actual-admission finite age bound are shared
    # by scheduled, catchup and manual delivery alike.
    if matched.code != "ok":
        return result("calendar_" + matched.code)
    age = _ticks(now) - _ticks(slot)
    if age < 0:
        return result("future_slot")
    if age > rev["catchup_seconds"] * 1_000_000:
        return result("catchup_expired")

    # 5. Delayed transport cannot rewrite the scheduling owner's origin.
    if delivery.origin == "catchup":
        if rev["missed_policy"] == "skip":
            return result("missed_skipped")
        if not delivery.latest_due_complete or delivery.latest_due_slot is None:
            return result("missed_unknown")
        assert latest_matched is not None
        if latest_matched.code != "ok":
            return result("calendar_" + latest_matched.code)
        if slot != delivery.latest_due_slot:
            return result("not_latest")

    # 6. The immutable first activation period controls now-based accounting.
    if (
        anchor != snapshot.first_activation_period_anchor_at
        or rev["budget_period_seconds"] != snapshot.first_activation_period_seconds
    ):
        return result("period_changed")
    period = (_ticks(now) - _ticks(anchor)) // (rev["budget_period_seconds"] * 1_000_000)
    if period != snapshot.current_period_index:
        return result("period_changed")
    used_cost, used_actions = (
        snapshot.settled_current_cost_microunits,
        snapshot.settled_current_actions,
    )
    for hold in snapshot.unsettled_holds:
        if hold.period_index > period:
            return result("ledger_incoherent")
        used_cost += hold.cost_limit_microunits
        used_actions += hold.actions_limit
        if hold.period_index < period:
            used_cost -= hold.cost_charged_microunits
            used_actions -= hold.actions_charged

    # 7. The original root envelope is an owner attestation, not a new grant.
    if snapshot.lifetime_admitted_runs >= rev["max_occurrences"]:
        return result("occurrence_limit")
    cost = snapshot.proposed_run_cost_microunits
    if (
        used_cost + cost > rev["max_period_cost_microunits"]
        or cost > snapshot.root_cost_remaining_microunits
        or cost > grant["max_cost_microunits"]
    ):
        return result("cost_limit")
    if used_actions > rev["max_period_actions"]:
        return result("action_limit")

    # 8. Retain the first buffered candidate. Buffering reserves no capacity.
    buffered = snapshot.buffered
    if snapshot.active_run_ids and rev["overlap_policy"] == "skip":
        return result("overlap_skipped")
    if buffered is not None:
        # A nominal key spans revisions. Only the original delivery may drain this buffer.
        if (
            buffered.nominal_slot_key != key
            or buffered.delivery != delivery
            or rev["overlap_policy"] != "buffer_one"
        ):
            return result("buffer_full")
        if snapshot.active_run_ids:
            return result("already_buffered")
    elif snapshot.active_run_ids:
        return result("buffer", action="buffer", nominal=key, period=period)
    return result("admit", action="admit", nominal=key, period=period, cost=cost, increment=1)
