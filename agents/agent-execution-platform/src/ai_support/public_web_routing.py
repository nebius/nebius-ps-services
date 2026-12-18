"""Select a single next evidence step from controller-owned observations.

Target digests refer to exact approved discovery queries or original URLs, not
provider arguments. This decision does not authorize disclosure or execution.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ai_support.public_web_admission import admit
from ai_support.public_web_research import ResearchScope


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class EvidenceNeed:
    """One remaining gap. Attempt history includes uncertain outcomes."""

    scope: ResearchScope
    local: str
    organization: str
    vendor: str
    version: str
    query_sha256: str | None
    urls_sha256: tuple[str, ...]
    attempted: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EvidenceRoute:
    scope_sha256: str = field(repr=False)
    version: str
    step: str
    reason: str
    targets: tuple[str, ...] = field(default=(), repr=False)
    tool_id: str | None = field(default=None, repr=False)
    policy_sha256: str | None = field(default=None, repr=False)
    qualified_for_runtime: bool = field(default=False, init=False)


_LOCAL = ("pending", "denied", "gap", "sufficient")
_SOURCE = (*_LOCAL, "irrelevant", "unavailable", "failed")
_DIGEST = re.compile("[0-9a-f]{64}")


def _targets(values: tuple[str, ...], limit: int) -> None:
    if (
        type(values) is not tuple
        or len(values) > limit
        or any(type(value) is not str or not _DIGEST.fullmatch(value) for value in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError


def _select(need: EvidenceNeed, admission: dict[str, Any]) -> EvidenceRoute:
    if (
        type(need) is not EvidenceNeed
        or type(need.scope) is not ResearchScope
        or type(admission) is not dict
    ):
        raise ValueError
    scope = need.scope.digest()
    for value, choices in (
        (need.local, _LOCAL),
        (need.organization, (*_SOURCE, "resolved")),
        (need.vendor, _SOURCE),
        (need.version, ("matched", "not-applicable", "mismatch", "unknown")),
    ):
        if type(value) is not str or value not in choices:
            raise ValueError
    _targets(need.attempted, 4096)
    _targets(need.urls_sha256, 20)
    query = () if need.query_sha256 is None else (need.query_sha256,)
    _targets(query, 1)
    decision = admit(**admission)
    states = (need.local, need.organization, need.vendor)

    def outcome(step: str, reason: str) -> EvidenceRoute:
        return EvidenceRoute(scope, need.version, step, reason)

    if "denied" in states:
        return outcome("stop", "denied")
    if "sufficient" in states:
        if need.version in ("unknown", "mismatch"):
            raise ValueError
        return outcome("stop", "sufficient")
    if need.local == "pending":
        return outcome("local", "check-local")
    if need.organization == "pending":
        return outcome("internal", "missing-context")
    if need.organization not in ("irrelevant", "resolved"):
        return outcome("stop", "missing-context")
    if need.vendor == "pending":
        return outcome("vendor", "documentation")

    # Never replace a missing or repeated original with a new discovery call.
    selected = need.urls_sha256 or query
    if not selected:
        return outcome("stop", "missing-target")
    attempted = set(need.attempted)
    remaining = tuple(target for target in selected if target not in attempted)
    if not remaining:
        return outcome("stop", "already-attempted")
    tool = "extract" if need.urls_sha256 else "search"
    binding = decision["tool_bindings"].get(tool)
    if binding is None:
        return outcome("stop", "missing-coverage")
    if tool == "extract":
        if len(remaining) > admission["integration"]["public_web_policy"]["extract"]["max_urls"]:
            raise ValueError
        reason = "known-url"
    else:
        reason = "public-question" if need.vendor == "irrelevant" else "vendor-" + need.vendor
    return EvidenceRoute(
        scope, need.version, tool, reason, remaining, binding, admission["current"]["policy_sha256"]
    )


def choose_route(need: EvidenceNeed, *, admission: dict[str, Any]) -> EvidenceRoute:
    """Propose one step. Only the eligibility owner supplies current bindings."""
    try:
        return _select(need, admission)
    except (TypeError, ValueError, KeyError, RecursionError, OverflowError):
        raise ValueError("Invalid evidence route") from None
