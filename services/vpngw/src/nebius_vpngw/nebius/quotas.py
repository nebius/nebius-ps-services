"""Exact reads of Nebius quota allowances.

Layering: like the rest of this package, this module imports only
``nebius_vpngw.nebius_pagination`` and its siblings, and builds SDK clients and
requests inside functions so tests can monkeypatch them. Quota is read for
workstation planning only (``WORKSTATION_READ``); the agent never calls it.

An allowance is one named limit per region under a parent (the tenant, and
optionally a project). ``read_allowance`` returns ``None`` only for a typed
``NOT_FOUND``; any other failure to read is ``NebiusReadUnavailable`` and a
result whose name, region or parent differs from the request is a
``NebiusIdentityError``. ``read_quota`` folds those into a ``QuotaReading``: a
quota that cannot be read is reported as not readable, never guessed, and the
caller decides what that means (the ordinary route preview never refuses on it).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .errors import NebiusIdentityError, NebiusReadUnavailable, nebius_request_error_code_is
from .policy import WORKSTATION_READ, ReadPolicy

ROUTE_TABLE_ALLOWANCE = "vpc.routetable.count"
ROUTE_ALLOWANCE = "vpc.route.count"

Scope = Literal["tenant", "project"]


@dataclass(frozen=True)
class Allowance:
    """One quota allowance: ``usage`` of ``limit`` units used in ``region``.

    ``limit`` is ``None`` when the allowance sets none. The tenant's allowance
    caps whenever it has a limit. The project's caps only when it also has a
    specified state: a project allowance with no limit is ``STATE_UNSPECIFIED``
    and means "no project cap".
    """

    scope: Scope
    name: str
    region: str
    limit: int | None
    usage: int
    state: str = ""

    @property
    def capped(self) -> bool:
        return self.limit is not None and (
            self.scope == "tenant" or self.state != "STATE_UNSPECIFIED"
        )

    def fits(self, needed: int) -> bool:
        return self.limit is None or self.usage + needed <= self.limit


@dataclass(frozen=True)
class QuotaReading:
    """What could be proven about one quota name in one region.

    ``tenant`` is the tenant allowance when it is readable and has a limit,
    else ``None`` with ``unreadable`` saying why: ``"not-found"`` (a typed
    NOT_FOUND), ``"no-limit"`` (the allowance has no limit), a SDK status code
    name such as ``"PERMISSION_DENIED"``, or ``"unreadable"`` for any other
    failure. ``project`` is the project's allowance only when it caps (a limit
    is set and its state is specified); every other project outcome is ignored.
    """

    name: str
    region: str
    tenant: Allowance | None
    project: Allowance | None
    unreadable: str | None = None

    def exceeded(self, needed: int) -> Allowance | None:
        """The first allowance that ``needed`` more units would exceed, else ``None``."""

        for allowance in (self.tenant, self.project):
            if allowance is not None and not allowance.fits(needed):
                return allowance
        return None


def _text(owner: Any, field: str) -> str:
    return str(getattr(owner, field, "") or "")


def read_allowance(
    sdk: Any,
    *,
    parent_id: str,
    name: str,
    region: str,
    scope: Scope,
    policy: ReadPolicy = WORKSTATION_READ,
) -> Allowance | None:
    """Read ``name`` in ``region`` under ``parent_id``; ``None`` only for a typed NOT_FOUND.

    The allowance is returned whenever it exists, a limitless one included, so a
    caller can say why it is not a cap (``Allowance.capped``). ``TimeoutError``
    (an expired caller deadline) propagates unwrapped, as in ``nebius.vpc``.
    """

    from nebius.api.nebius.quotas.v1 import GetByNameRequest, QuotaAllowanceServiceClient

    def read(kwargs: Any) -> Any:
        service = QuotaAllowanceServiceClient(sdk)
        request = GetByNameRequest(parent_id=parent_id, name=name, region=region)
        return service.get_by_name(request, **kwargs).wait()

    try:
        resource = policy.issue(read)
    except TimeoutError:
        raise
    except Exception as error:
        if nebius_request_error_code_is(error, "NOT_FOUND"):
            return None
        if policy.runner is not None:
            raise
        raise NebiusReadUnavailable("Quota allowance", cause=error) from error
    metadata = getattr(resource, "metadata", None)
    returned_parent = _text(metadata, "parent_id")
    if _text(metadata, "name") != name:
        raise NebiusIdentityError("Quota allowance", "name")
    if returned_parent and returned_parent != parent_id:
        raise NebiusIdentityError("Quota allowance", "parent")
    spec = getattr(resource, "spec", None)
    if _text(spec, "region") != region:
        raise NebiusIdentityError("Quota allowance", "region")
    status = getattr(resource, "status", None)
    limit = getattr(spec, "limit", None)
    if isinstance(limit, bool) or not isinstance(limit, int):
        limit = None
    usage = getattr(status, "usage", 0)
    state = str(getattr(getattr(status, "state", None), "name", "") or "")
    return Allowance(scope, name, region, limit, usage if isinstance(usage, int) else 0, state)


def read_quota(
    sdk: Any,
    *,
    name: str,
    region: str,
    tenant_id: str,
    project_id: str,
    policy: ReadPolicy = WORKSTATION_READ,
) -> QuotaReading:
    """Read the tenant and project allowances of ``name`` in ``region``.

    Never raises for an unreadable or absent allowance (``TimeoutError`` from a
    caller's own deadline still propagates). The tenant allowance is the cap that
    matters; the project's only counts when it sets its own.
    """

    if not tenant_id or not region:
        return QuotaReading(name, region, None, None, "no-scope")
    tenant: Allowance | None = None
    unreadable: str | None = None
    try:
        found = read_allowance(
            sdk, parent_id=tenant_id, name=name, region=region, scope="tenant", policy=policy
        )
    except NebiusReadUnavailable as error:
        unreadable = error.code or "unreadable"
    except NebiusIdentityError:
        unreadable = "unreadable"
    else:
        if found is None:
            unreadable = "not-found"
        elif not found.capped:
            unreadable = "no-limit"
        else:
            tenant = found
    project: Allowance | None = None
    if project_id:
        try:
            found = read_allowance(
                sdk,
                parent_id=project_id,
                name=name,
                region=region,
                scope="project",
                policy=policy,
            )
        except (NebiusReadUnavailable, NebiusIdentityError):
            found = None
        if found is not None and found.capped:
            project = found
    return QuotaReading(name, region, tenant, project, unreadable)
