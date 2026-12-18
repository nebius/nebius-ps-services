"""Check a registered diagnostic read against the supplied current owner limits."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime, timedelta

from ai_support.contracts import ContractRegistry, canonical_json, strict_json
from ai_support.diagnostic_observation import (
    ObservationBinding,
    ObservationInspection,
    _inspect_observation,
)
from ai_support.wire_time import instant_key

_REGISTRY = ContractRegistry()
_ERROR = "diagnostic_query_input"
_DIGEST = re.compile(r"[a-f0-9]{64}")
# The declared grafana-read-v1 subset in the observability contract.
_SIGNALS = {
    "query_prometheus": "metrics",
    "query_loki_logs": "logs",
    "search_tempo_traces": "traces",
    "get_tempo_trace": "traces",
}


@dataclass(frozen=True, slots=True, repr=False)
class QueryContext:
    tenant_id: str
    application_project_id: str
    principal_id: str
    task_id: str
    audience: str
    authorization_epoch: int
    recovery_generation: str


@dataclass(frozen=True, slots=True, repr=False)
class QueryBounds:
    """Conservative bounds established by the trusted template owner."""

    max_series: int
    max_result_bytes: int
    max_scanned_bytes: int
    max_query_cost_units: int


@dataclass(frozen=True, slots=True, repr=False)
class RegisteredQuery:
    source_id: str
    datasource_uid: str
    tool: str
    selector_policy_id: str
    observation: ObservationBinding
    step_seconds: int
    bounds: QueryBounds


@dataclass(frozen=True, slots=True, repr=False)
class DiagnosticGrant:
    """The gateway must authenticate the full context and registration outside this check."""

    context: QueryContext
    registered: RegisteredQuery
    profile_digest: str
    diagnostic_scope: str
    product_scopes: tuple[str, ...]
    product_uids: tuple[str, ...]
    issued_at: datetime
    expires_at: datetime
    active: bool


@dataclass(frozen=True, slots=True, repr=False)
class QueryDecision:
    code: str
    qualified_for_runtime: bool = field(default=False, init=False)


def _require(ok: bool) -> None:
    if not ok:
        raise ValueError(_ERROR)


def _text(value: str) -> None:
    _require(type(value) is str and 1 <= len(value) <= 512)
    try:
        value.encode()
    except UnicodeError:
        raise ValueError(_ERROR) from None


def _context(value: QueryContext) -> None:
    _require(type(value) is QueryContext)
    _require(type(value.authorization_epoch) is int and value.authorization_epoch >= 0)
    for item in (
        value.tenant_id,
        value.application_project_id,
        value.principal_id,
        value.task_id,
        value.audience,
        value.recovery_generation,
    ):
        _text(item)


def _query(value: RegisteredQuery) -> None:
    _require(type(value) is RegisteredQuery and type(value.bounds) is QueryBounds)
    _require(type(value.step_seconds) is int and value.step_seconds > 0)
    for key in fields(value.bounds):
        bound = getattr(value.bounds, key.name)
        _require(type(bound) is int and bound > 0)
    for ident in (value.source_id, value.datasource_uid, value.tool, value.selector_policy_id):
        _text(ident)
    obs = value.observation
    _require(type(obs) is ObservationBinding)
    for key in fields(obs):
        item = getattr(obs, key.name)
        if key.name == "configuration_digest" and item is None:
            continue
        _text(item)
    _require(_DIGEST.fullmatch(obs.query_digest) is not None)
    _require(
        obs.configuration_digest is None or _DIGEST.fullmatch(obs.configuration_digest) is not None
    )


def _profile(raw: bytes) -> dict:
    _require(type(raw) is bytes)
    try:
        result = strict_json(raw)
        _require(type(result) is dict and canonical_json(result) == raw)
        _REGISTRY.validate("IntegrationProfile", result)
        for key in ("max_entitlement_age_seconds", "max_concurrency", "deadline_seconds"):
            _require(type(result[key]) is int)
        for key, value in result.get("telemetry_query_policy", {}).items():
            if key.startswith(("max_", "min_")) or key == "deadline_seconds":
                _require(type(value) is int)
    except (ValueError, RecursionError):
        raise ValueError(_ERROR) from None
    return result


def _validate_grant(grant: DiagnosticGrant) -> None:
    _require(type(grant) is DiagnosticGrant and type(grant.active) is bool)
    _context(grant.context)
    _query(grant.registered)
    _text(grant.diagnostic_scope)
    _text(grant.profile_digest)
    for names in (grant.product_scopes, grant.product_uids):
        _require(type(names) is tuple and len(names) <= 100)
        for name in names:
            _text(name)
    for instant in (grant.issued_at, grant.expires_at):
        _require(type(instant) is datetime and instant.tzinfo is UTC and instant.fold == 0)


def _check_query(
    *,
    profile_bytes: bytes,
    context: QueryContext,
    query: RegisteredQuery,
    grant: DiagnosticGrant,
    started_at: datetime,
    now: datetime,
    in_flight: int,
) -> QueryDecision:
    """No query parsing, routing or admission side effects. A match does not reserve a slot."""
    _validate_grant(grant)
    _require(type(in_flight) is int and in_flight >= 0)
    _context(context)
    _query(query)
    for instant in (started_at, now):
        _require(type(instant) is datetime and instant.tzinfo is UTC and instant.fold == 0)
    profile = _profile(profile_bytes)
    if not (
        grant.active
        and grant.context == context
        and grant.profile_digest == hashlib.sha256(profile_bytes).hexdigest()
        and grant.issued_at <= started_at <= now < grant.expires_at
        and (now - grant.issued_at) // timedelta(seconds=1) < profile["max_entitlement_age_seconds"]
    ):
        return QueryDecision("access_denied")
    if query != grant.registered:
        return QueryDecision("query_changed")
    policy = profile.get("telemetry_query_policy")
    if (
        not policy
        or policy["query_profile_id"] != "grafana-read-v1"
        or "backend_profile_ids" in policy
    ):
        return QueryDecision("profile_denied")
    if grant.diagnostic_scope in grant.product_scopes or set(grant.product_uids).intersection(
        policy["datasource_uids"]
    ):
        return QueryDecision("product_scope")
    if not (
        set(profile["allowed_read_tools"]) <= _SIGNALS.keys()
        and query.tool in profile["allowed_read_tools"]
        and _SIGNALS[query.tool] == query.observation.signal
        and query.observation.signal in policy["signals"]
        and set(policy["source_ids"]) <= set(profile["source_allowlist"])
        and query.source_id in policy["source_ids"]
        and query.datasource_uid in policy["datasource_uids"]
        and query.selector_policy_id == policy["selector_policy_id"]
    ):
        return QueryDecision("source_denied")
    try:
        start = instant_key(query.observation.start)
        end = instant_key(query.observation.end)
    except ValueError:
        raise ValueError(_ERROR) from None
    elapsed_seconds = (now - started_at) // timedelta(seconds=1)
    if (
        not start < end <= (start[0] + policy["max_window_seconds"], start[1])
        or not policy["min_step_seconds"] <= query.step_seconds <= policy["max_window_seconds"]
        or not in_flight < policy["max_concurrency"] <= profile["max_concurrency"]
        or not elapsed_seconds < policy["deadline_seconds"] <= profile["deadline_seconds"]
        or any(getattr(query.bounds, k.name) > policy[k.name] for k in fields(query.bounds))
    ):
        return QueryDecision("limit")
    return QueryDecision("within_limits")


@dataclass(frozen=True, slots=True, repr=False)
class QueryUsage:
    """Trusted usage for the original query, including the encoded observation size."""

    grant: DiagnosticGrant
    started_at: datetime
    in_flight: int
    observation_digest: str
    series: int
    result_bytes: int
    scanned_bytes: int
    cost_units: int


def _inspect_query_result(
    *,
    profile_bytes: bytes,
    raw: bytes,
    usage: QueryUsage,
    observe: Callable[[], tuple[datetime, DiagnosticGrant] | None],
) -> ObservationInspection | None:
    """Require current permission before parsing and immediately before returning metadata."""
    _require(type(usage) is QueryUsage and type(usage.grant) is DiagnosticGrant)
    _require(type(raw) is bytes)
    for count in (usage.series, usage.result_bytes, usage.scanned_bytes, usage.cost_units):
        _require(type(count) is int and count >= 0)
    original = usage.grant
    _validate_grant(original)

    def authorized_at() -> datetime | None:
        sample = observe()
        if sample is None:
            return None
        now, current = sample
        decision = _check_query(
            profile_bytes=profile_bytes,
            context=original.context,
            query=original.registered,
            grant=current,
            started_at=usage.started_at,
            now=now,
            in_flight=usage.in_flight,
        )
        if decision.code != "within_limits" or current != original:
            return None
        return now

    before = authorized_at()
    if before is None:
        return None
    bounds = original.registered.bounds
    if (
        usage.series > bounds.max_series
        or not len(raw) == usage.result_bytes <= bounds.max_result_bytes
        or usage.scanned_bytes > bounds.max_scanned_bytes
        or usage.cost_units > bounds.max_query_cost_units
    ):
        return None
    inspected = _inspect_observation(
        raw, expected=original.registered.observation, expected_digest=usage.observation_digest
    )
    after = authorized_at()
    if after is None or after < before:
        return None
    return inspected
