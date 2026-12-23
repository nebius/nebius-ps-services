"""Quota pre-check of the ordinary route plan (workstation planning only).

A plan creates private route tables (one per converted subnet) and the routes
they hold. Before the reviewed ``apply`` asks for approval, the tenant's quota
allowances (``vpc.routetable.count`` and ``vpc.route.count``, per region) and
the project's, when it sets its own, are read. If the plan's creations would
exceed either, the apply is refused with a typed cause before any effect. A
quota that cannot be read never refuses: the review says it is not readable.

Needed counts are the plan's peak: every ``CreateRouteTableRequest``, and the
``CreateRouteRequest`` records less the route deletions submitted before them
(a replacement's delete of its predecessor). Every other deletion, the
retirements from an emptied source included, runs after the creations, so it
never lowers the peak. This module is never imported by the agent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..nebius.quotas import (
    ROUTE_ALLOWANCE,
    ROUTE_TABLE_ALLOWANCE,
    QuotaReading,
)
from ..nebius.services import VpcAccess

# (plan request type, allowance name, review noun, typed cause)
_KINDS = (
    ("CreateRouteTableRequest", ROUTE_TABLE_ALLOWANCE, "route tables", "route-table-quota"),
    ("CreateRouteRequest", ROUTE_ALLOWANCE, "routes", "route-quota"),
)


@dataclass(frozen=True)
class QuotaItem:
    noun: str
    cause: str
    needed: int
    reading: QuotaReading

    def line(self) -> str:
        reading = self.reading
        if reading.tenant is None and reading.project is None:
            return f"{self.noun}: +{self.needed} (quota not readable)"
        parts = [
            f"{allowance.scope} quota {allowance.name} in {allowance.region}: "
            f"{allowance.usage} of {allowance.limit} used"
            for allowance in (reading.tenant, reading.project)
            if allowance is not None
        ]
        if reading.tenant is None:
            parts.insert(0, "tenant quota not readable")
        return f"{self.noun}: +{self.needed} ({'; '.join(parts)})"

    def refusal(self) -> str | None:
        """Why this need does not fit, else ``None``."""
        exceeded = self.reading.exceeded(self.needed)
        if exceeded is None:
            return None
        return (
            f"{self.noun}: {exceeded.usage} used + {self.needed} needed exceeds the "
            f"{exceeded.scope} limit of {exceeded.limit} ({exceeded.name} in {exceeded.region})"
        )


@dataclass(frozen=True)
class QuotaReview:
    items: tuple[QuotaItem, ...]

    def lines(self) -> tuple[str, ...]:
        return tuple(item.line() for item in self.items)

    def blocked(self) -> Any:
        """The typed refusal for the first need that does not fit, else ``None``."""
        from .recovery import RouteConversionBlocked

        for item in self.items:
            detail = item.refusal()
            if detail is not None:
                return RouteConversionBlocked(item.cause, detail)
        return None


def needed(plan: dict, operations: dict | None = None) -> dict[str, int]:
    """The peak of each request type that still has to be submitted.

    Follows the executor's submission order (``ordinary_route_execute``): a
    route deletion that runs before the creations (priority 1, a replacement
    freeing its destination) frees one route first, so routes needed is the
    creations less those deletions, never below zero. Route tables needed is
    the table creations. ``operations`` is a pending transaction's journal: a
    request that already has a receipt was submitted (the cloud usage reflects
    it, or its typed rejection reports it), so only requests with none count.
    """
    from .ordinary_route_execute import PRIORITIES, priority, replaced_routes

    submitted = {operation["label"] for operation in (operations or {}).values()}
    replacements = replaced_routes(plan)
    counts: dict[str, int] = {}
    freed = 0
    for label, record in plan["requests"].items():
        if label in submitted:
            continue
        if record["type"] == "DeleteRouteRequest":
            if priority(plan, label, replacements) < PRIORITIES["CreateRouteRequest"]:
                freed += 1
            continue
        counts[record["type"]] = counts.get(record["type"], 0) + 1
    if "CreateRouteRequest" in counts:
        counts["CreateRouteRequest"] = max(0, counts["CreateRouteRequest"] - freed)
    return counts


def review(
    plan: dict,
    *,
    services: VpcAccess,
    tenant_id: str,
    project_id: str,
    region: str,
    operations: dict | None = None,
) -> QuotaReview | None:
    """Read the quota for what ``plan`` creates; ``None`` when it creates nothing.

    No quota is read for a type the plan does not create.
    """
    counts = needed(plan, operations)
    items = tuple(
        QuotaItem(
            noun,
            cause,
            counts[request_type],
            services.vpc.read_quota(
                name=name, region=region, tenant_id=tenant_id, project_id=project_id
            ),
        )
        for request_type, name, noun, cause in _KINDS
        if counts.get(request_type)
    )
    return QuotaReview(items) if items else None
