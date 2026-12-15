"""Bind a single reviewed Search or Extract request to its local budget and result.

The adapter supplies normalized arguments and authenticated dispatch/response
observations. It retains responsibility for disclosure, wire schema, DNS, redirects,
transport and containment. Nothing in this module sends a request or acquires a hold.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from ai_support.contracts import canonical_json, strict_json
from ai_support.domain_budgets.inputs import validated
from ai_support.public_web_admission import _timestamp, prepare_passive_read
from ai_support.public_web_research import PublicRelease, _text
from ai_support.public_web_results import WebBatch, assess_discovery, assess_extract
from ai_support.public_web_routing import EvidenceNeed, EvidenceRoute, choose_route


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _host(value: str, domains: list[str]) -> bool:
    # Match an explicit DNS name. Never treat IP syntax or local namespaces
    # as public destinations just because they occur in a policy.
    if type(value) is not str or value not in domains:
        return False
    labels = value.split(".")
    return (
        len(labels) > 1
        and len(value) <= 253
        and labels[-1] not in ("localhost", "local", "internal", "localdomain")
        and re.fullmatch("[a-z][a-z0-9-]*", labels[-1]) is not None
        and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
    )


def _url(value: str, domains: list[str]) -> None:
    # A strict comparison with the approved public host, not a network safety check.
    if type(value) is not str or any(
        c.isspace() or ord(c) < 32 or ord(c) == 127 or c in "\\#" for c in value
    ):
        raise ValueError
    match = re.fullmatch(r"https://([a-z0-9.-]+)(?:[/?].*)?", value)
    if match is None or not _host(match[1], domains):
        raise ValueError


def _arguments(route: EvidenceRoute, policy: dict[str, Any], raw: bytes) -> dict[str, Any]:
    if type(raw) is not bytes:
        raise ValueError
    data = strict_json(raw, max_bytes=policy["max_input_bytes"])
    if type(data) is not dict or canonical_json(data) != raw:
        raise ValueError
    limits = policy[route.step]
    if data["depth"] not in limits["depths"]:
        raise ValueError
    allowed = policy["domain_allowlist"]
    if route.step == "search":
        if data.keys() != {"query", "depth", "limit", "domains"}:
            raise ValueError
        query, limit, domains = data["query"], data["limit"], data["domains"]
        _text(query, policy["max_input_bytes"])
        if (
            type(limit) is not int
            or not 1 <= limit <= limits["max_results"]
            or type(domains) is not list
            or not 1 <= len(domains) <= len(allowed)
            or any(not _host(domain, allowed) for domain in domains)
            or len(set(domains)) != len(domains)
        ):
            raise ValueError
        targets = (query,)
    else:
        if (
            data.keys() != {"urls", "depth"}
            or type(data["urls"]) is not list
            or len(data["urls"]) != len(route.targets)
        ):
            raise ValueError
        for url in data["urls"]:
            _url(url, allowed)
        targets = tuple(data["urls"])
    if tuple(_digest(item.encode("utf-8")) for item in targets) != route.targets:
        raise ValueError
    return data


def _bind(
    admission: dict[str, Any],
    need: EvidenceNeed,
    arguments: bytes,
    release: PublicRelease,
    reservation: dict[str, Any],
) -> tuple[EvidenceRoute, dict[str, Any], str]:
    route = choose_route(need, admission=admission)
    if (
        route.step not in ("search", "extract")
        or type(route.tool_id) is not str
        or type(release) is not PublicRelease
        or release.authorized is not True
        or type(release.scope_sha256) is not str
        or release.scope_sha256 != route.scope_sha256
        or type(release.policy_sha256) is not str
        or release.policy_sha256 != route.policy_sha256
        or type(release.arguments_sha256) is not str
        or type(reservation) is not dict
        or not _timestamp(admission["now"])
        < _timestamp(reservation["deadline"])
        <= _timestamp(release.expires_at)
    ):
        raise ValueError
    _text(release.release_id)
    integration = admission["integration"]
    data = _arguments(route, integration["public_web_policy"], arguments)
    if _digest(arguments) != release.arguments_sha256:
        raise ValueError
    tool = next(row for row in admission["tools"] if row["tool_id"] == route.tool_id)
    request = {
        "scope": route.scope_sha256,
        "tool": tool,
        "integration": integration,
        "step": route.step,
        "reason": route.reason,
        "vendor": need.vendor,
        "organization": need.organization,
        "version": need.version,
        "arguments": release.arguments_sha256,
        "release": release.release_id,
        "expires_at": release.expires_at,
        "reservation": reservation,
    }
    return route, data, _digest(canonical_json(request))


def prepare_direct_read(
    *,
    admission: dict[str, Any],
    need: EvidenceNeed,
    arguments: bytes,
    release: PublicRelease,
    reservation: dict[str, Any],
    task_calls: int,
    tenant_in_flight: int,
    provider_in_flight: int,
) -> dict[str, Any]:
    """Return the priced request for the existing transaction owner."""
    try:
        if type(reservation) is not dict or "request_digest" in reservation:
            raise ValueError
        route, _, request = _bind(admission, need, arguments, release, reservation)
        return prepare_passive_read(
            admission=admission,
            tool=route.step,
            tool_id=admission["integration"]["public_web_policy"]["tool_bindings"][route.step],
            policy_sha256=release.policy_sha256,
            reservation={**reservation, "request_digest": request},
            task_calls=task_calls,
            tenant_in_flight=tenant_in_flight,
            provider_in_flight=provider_in_flight,
        )
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid direct read") from None


def assess_direct_read(
    *,
    admission: dict[str, Any],
    need: EvidenceNeed,
    arguments: bytes,
    release: PublicRelease,
    dispatch: dict[str, Any],
    response_to: str,
    output: bytes,
    truncated: bool,
) -> WebBatch:
    """Check original route facts against current eligibility and the exact attempt.

    Use the authenticated original budget request, never a new reservation or
    guessed counters. Late or refused content cannot settle the incurred charge.
    """
    try:
        request = validated(dispatch)
        amounts = request.pop("amounts")
        digest = request.pop("request_digest")
        route, data, expected = _bind(admission, need, arguments, release, request)
        policy = admission["integration"]["public_web_policy"]
        price = policy["pricing"]
        if (
            type(response_to) is not str
            or response_to != digest
            or digest != expected
            or amounts
            != {
                "tool_calls": 1,
                "tokens": 0,
                "model_calls": 0,
                "cost_microunits": price["direct_credit_ceilings"][route.step]
                * price["max_credit_price_microunits"],
            }
        ):
            raise ValueError
        common: dict[str, Any] = dict(
            admission=admission,
            tool_id=route.tool_id,
            policy_sha256=release.policy_sha256,
            output=output,
            truncated=truncated,
        )
        if route.step == "extract":
            return assess_extract(urls=data["urls"], **common)
        results = assess_discovery(tool="search", limit=data["limit"], **common)
        for source in results.sources:
            _url(source.url, data["domains"])
        return results
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError("Invalid direct result") from None
