"""Stage 4a-i E6: exact reads of quota allowances and the route quota review.

Real SDK messages with a faked ``QuotaAllowanceServiceClient``. The matrix is
the live lab's shape: the tenant's us-central1 route table allowance had limit
60 and usage 17, and project allowances existed with no limit.
"""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

import grpc
import pytest
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.common.v1 import ResourceMetadata
from nebius.api.nebius.quotas import v1 as quotas
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import ordinary_route_quota
from nebius_vpngw.deploy.apply_diagnostics import first_failure
from nebius_vpngw.deploy.recovery import CAUSES, RouteConversionBlocked
from nebius_vpngw.nebius import quotas as nebius_quotas
from nebius_vpngw.nebius.errors import NebiusIdentityError, NebiusReadUnavailable

TENANT = "tenant-a"
PROJECT = "project-a"
REGION = "us-central1"
TABLES = nebius_quotas.ROUTE_TABLE_ALLOWANCE
ROUTES = nebius_quotas.ROUTE_ALLOWANCE
ACTIVE = quotas.QuotaAllowanceStatus.State.STATE_ACTIVE
UNSPECIFIED = quotas.QuotaAllowanceStatus.State.STATE_UNSPECIFIED


def status_error(code: grpc.StatusCode) -> RequestError:
    return RequestError(RequestStatusExtended(code, "message", [], "request", "trace", []))


def allowance(
    parent: str,
    name: str,
    *,
    limit: int | None,
    usage: int,
    state: Any = ACTIVE,
    region: str = REGION,
) -> quotas.QuotaAllowance:
    spec = quotas.QuotaAllowanceSpec(region=region)
    if limit is not None:
        spec.limit = limit
    return quotas.QuotaAllowance(
        metadata=ResourceMetadata(id=f"qa-{parent}-{name}", parent_id=parent, name=name),
        spec=spec,
        status=quotas.QuotaAllowanceStatus(usage=usage, state=state),
    )


class FakeQuotas:
    """``GetByName`` over a table of allowances; a value may be an exception to raise."""

    def __init__(self) -> None:
        self.table: dict[tuple[str, str], Any] = {}
        self.requests: list[tuple[str, str, str]] = []

    def set(self, parent: str, name: str, **kwargs: Any) -> None:
        self.table[(parent, name)] = allowance(parent, name, **kwargs)

    def fail(self, parent: str, name: str, code: grpc.StatusCode) -> None:
        self.table[(parent, name)] = status_error(code)

    def install(self, setattr_: Any) -> None:
        def get_by_name(request: Any, **_kwargs: Any) -> Any:
            self.requests.append((request.parent_id, request.name, request.region))
            found = self.table.get(
                (request.parent_id, request.name), status_error(grpc.StatusCode.NOT_FOUND)
            )

            def wait() -> Any:
                if isinstance(found, Exception):
                    raise found
                return found

            return NS(wait=wait)

        setattr_(quotas, "QuotaAllowanceServiceClient", lambda _sdk: NS(get_by_name=get_by_name))


@pytest.fixture
def fake(monkeypatch) -> FakeQuotas:
    quota = FakeQuotas()
    quota.install(monkeypatch.setattr)
    return quota


def plan(tables: int, routes: int) -> dict:
    requests = {f"table-{i}": {"type": "CreateRouteTableRequest"} for i in range(tables)}
    requests.update({f"route-{i}": {"type": "CreateRouteRequest"} for i in range(routes)})
    requests["attach"] = {"type": "UpdateSubnetRequest"}
    requests["retire"] = {"type": "DeleteRouteRequest", "request": {"id": "retired"}}
    return {"requests": requests}


def review(tables: int = 2, routes: int = 6, **kwargs: Any) -> Any:
    return ordinary_route_quota.review(
        plan(tables, routes),
        services=cloud_client(),
        tenant_id=TENANT,
        project_id=PROJECT,
        region=REGION,
        **kwargs,
    )


def lab_tenant(fake: FakeQuotas, *, tables: int = 17, routes: int = 40) -> None:
    fake.set(TENANT, TABLES, limit=60, usage=tables)
    fake.set(TENANT, ROUTES, limit=500, usage=routes)


# --- the read -------------------------------------------------------------------


def test_the_read_asks_for_the_tenant_and_the_project_allowance_by_name_and_region(fake):
    lab_tenant(fake)
    fake.set(PROJECT, TABLES, limit=None, usage=3, state=UNSPECIFIED)

    reading = nebius_quotas.read_quota(
        object(), name=TABLES, region=REGION, tenant_id=TENANT, project_id=PROJECT
    )

    assert fake.requests == [(TENANT, TABLES, REGION), (PROJECT, TABLES, REGION)]
    assert reading.tenant == nebius_quotas.Allowance(
        "tenant", TABLES, REGION, 60, 17, "STATE_ACTIVE"
    )
    assert reading.project is None and reading.unreadable is None


@pytest.mark.parametrize(
    "mistake",
    [
        {"name": "vpc.subnet.count"},
        {"region": "eu-north1"},
        {"parent": "tenant-b"},
        {"parent": ""},
        {"id": ""},
    ],
)
def test_an_allowance_with_another_identity_is_not_trusted(fake, mistake):
    wrong = allowance(
        mistake.get("parent", TENANT),
        mistake.get("name", TABLES),
        limit=60,
        usage=1,
        region=mistake.get("region", REGION),
    )
    if "id" in mistake:
        wrong.metadata.id = mistake["id"]
    fake.table[(TENANT, TABLES)] = wrong

    with pytest.raises(NebiusIdentityError):
        nebius_quotas.read_allowance(
            object(), parent_id=TENANT, name=TABLES, region=REGION, scope="tenant"
        )
    reading = nebius_quotas.read_quota(
        object(), name=TABLES, region=REGION, tenant_id=TENANT, project_id=""
    )
    assert reading.tenant is None and reading.unreadable == "unreadable"


def test_only_a_typed_not_found_is_absent(fake):
    # Typed NOT_FOUND: absent. Every other failure is "could not be read".
    assert (
        nebius_quotas.read_allowance(
            object(), parent_id=TENANT, name=TABLES, region=REGION, scope="tenant"
        )
        is None
    )
    fake.table[(TENANT, TABLES)] = RuntimeError("NOT_FOUND by message only")
    with pytest.raises(NebiusReadUnavailable):
        nebius_quotas.read_allowance(
            object(), parent_id=TENANT, name=TABLES, region=REGION, scope="tenant"
        )
    fake.fail(TENANT, TABLES, grpc.StatusCode.PERMISSION_DENIED)
    with pytest.raises(NebiusReadUnavailable) as raised:
        nebius_quotas.read_allowance(
            object(), parent_id=TENANT, name=TABLES, region=REGION, scope="tenant"
        )
    assert raised.value.code == "PERMISSION_DENIED"


# --- the matrix -------------------------------------------------------------------


def test_a_plan_that_fits_is_not_refused_and_the_review_shows_the_quota(fake):
    lab_tenant(fake)

    quota = review()

    assert quota is not None and quota.blocked() is None
    assert quota.lines() == (
        "route tables: +2 (tenant quota vpc.routetable.count in us-central1: 17 of 60 used)",
        "routes: +6 (tenant quota vpc.route.count in us-central1: 40 of 500 used)",
    )


def test_the_exact_limit_still_fits_and_one_more_does_not(fake):
    fake.set(TENANT, TABLES, limit=19, usage=17)
    fake.set(TENANT, ROUTES, limit=500, usage=0)
    assert review(tables=2).blocked() is None
    assert review(tables=3).blocked() is not None


def test_more_route_tables_than_the_tenant_allows_is_refused_with_its_cause(fake):
    lab_tenant(fake, tables=59)

    refusal = review(tables=2).blocked()

    assert isinstance(refusal, RouteConversionBlocked)
    assert first_failure(refusal).predicate == "route-table-quota"
    assert first_failure(refusal).phase == "planning"
    assert "59 used + 2 needed exceeds the tenant limit of 60" in str(refusal)


def test_more_routes_than_the_tenant_allows_is_refused_with_its_cause(fake):
    lab_tenant(fake, routes=498)

    refusal = review(tables=2, routes=6).blocked()

    assert isinstance(refusal, RouteConversionBlocked)
    assert first_failure(refusal).predicate == "route-quota"
    assert "498 used + 6 needed exceeds the tenant limit of 500" in str(refusal)


def test_route_tables_are_reported_before_routes_when_both_exceed(fake):
    fake.set(TENANT, TABLES, limit=10, usage=10)
    fake.set(TENANT, ROUTES, limit=10, usage=10)

    assert first_failure(review().blocked()).predicate == "route-table-quota"


def test_a_project_allowance_with_a_limit_can_refuse_what_the_tenant_allows(fake):
    lab_tenant(fake)
    fake.set(PROJECT, TABLES, limit=18, usage=17)
    fake.set(PROJECT, ROUTES, limit=500, usage=0)

    quota = review()

    refusal = quota.blocked()
    assert first_failure(refusal).predicate == "route-table-quota"
    assert "project limit of 18" in str(refusal)
    assert quota.lines()[0] == (
        "route tables: +2 (tenant quota vpc.routetable.count in us-central1: 17 of 60 used; "
        "project quota vpc.routetable.count in us-central1: 17 of 18 used)"
    )


@pytest.mark.parametrize("project", ["unset-limit", "absent", "unreadable"])
def test_a_project_allowance_without_a_cap_is_ignored(fake, project):
    lab_tenant(fake)
    if project == "unset-limit":
        # The live lab's shape: the project allowance exists, with no limit and
        # an unspecified state, whatever its usage.
        fake.set(PROJECT, TABLES, limit=None, usage=99, state=UNSPECIFIED)
        fake.set(PROJECT, ROUTES, limit=None, usage=99, state=UNSPECIFIED)
    elif project == "unreadable":
        fake.fail(PROJECT, TABLES, grpc.StatusCode.PERMISSION_DENIED)
        fake.fail(PROJECT, ROUTES, grpc.StatusCode.UNAVAILABLE)

    quota = review()

    assert quota.blocked() is None
    assert "project" not in "".join(quota.lines())


@pytest.mark.parametrize(
    "failure",
    [grpc.StatusCode.PERMISSION_DENIED, grpc.StatusCode.NOT_FOUND, grpc.StatusCode.UNAVAILABLE],
)
def test_an_unreadable_tenant_allowance_never_refuses_and_the_review_says_so(fake, failure):
    fake.fail(TENANT, TABLES, failure)
    fake.fail(TENANT, ROUTES, failure)

    quota = review()

    assert quota.blocked() is None
    assert quota.lines() == (
        "route tables: +2 (quota not readable)",
        "routes: +6 (quota not readable)",
    )


def test_a_tenant_allowance_without_a_limit_is_not_readable(fake):
    fake.set(TENANT, TABLES, limit=None, usage=17)
    fake.set(TENANT, ROUTES, limit=500, usage=1)

    quota = review()

    assert quota.blocked() is None
    assert quota.lines()[0] == "route tables: +2 (quota not readable)"
    assert (
        nebius_quotas.read_quota(
            object(), name=TABLES, region=REGION, tenant_id=TENANT, project_id=""
        ).unreadable
        == "no-limit"
    )


def test_an_unreadable_tenant_still_honours_a_readable_project_cap(fake):
    fake.fail(TENANT, TABLES, grpc.StatusCode.PERMISSION_DENIED)
    fake.set(PROJECT, TABLES, limit=17, usage=17)
    fake.set(TENANT, ROUTES, limit=500, usage=1)

    quota = review()

    assert first_failure(quota.blocked()).predicate == "route-table-quota"
    assert quota.lines()[0] == (
        "route tables: +2 (tenant quota not readable; project quota vpc.routetable.count "
        "in us-central1: 17 of 17 used)"
    )


@pytest.mark.parametrize("scope", [{"tenant_id": ""}, {"region": ""}])
def test_a_missing_tenant_or_region_reads_nothing(fake, scope):
    lab_tenant(fake)
    kwargs = {"tenant_id": TENANT, "project_id": PROJECT, "region": REGION, **scope}

    quota = ordinary_route_quota.review(plan(2, 6), services=cloud_client(), **kwargs)

    assert fake.requests == []
    assert quota.blocked() is None
    assert quota.lines()[0].endswith("(quota not readable)")


# --- what is needed ----------------------------------------------------------------


def test_only_what_the_plan_creates_is_read_and_counted(fake):
    lab_tenant(fake)

    quota = review(tables=0, routes=3)

    assert [item.noun for item in quota.items] == ["routes"]
    assert [request[1] for request in fake.requests] == [ROUTES, ROUTES]
    assert (
        ordinary_route_quota.review(
            plan(0, 0), services=cloud_client(), tenant_id=TENANT, project_id=PROJECT, region=REGION
        )
        is None
    )


def test_a_resumed_plan_counts_only_requests_without_a_receipt(fake):
    lab_tenant(fake)
    operations = {"key-1": {"label": "table-0"}, "key-2": {"label": "route-0"}}

    quota = review(tables=2, routes=6, operations=operations)

    assert [(item.noun, item.needed) for item in quota.items] == [
        ("route tables", 1),
        ("routes", 5),
    ]


def test_a_replacement_delete_frees_its_route_before_the_create(fake):
    # A next-hop change of one owned route: the executor deletes the old route
    # (priority 1) before it creates its successor, so the peak is unchanged.
    fake.set(TENANT, ROUTES, limit=100, usage=100)
    plan = {
        "requests": {
            "retire-r1": {"type": "DeleteRouteRequest", "request": {"id": "r1"}},
            "create-r1": {"type": "CreateRouteRequest", "replaces": "r1"},
        }
    }

    assert ordinary_route_quota.needed(plan) == {"CreateRouteRequest": 0}
    assert (
        ordinary_route_quota.review(
            plan, services=cloud_client(), tenant_id=TENANT, project_id=PROJECT, region=REGION
        )
        is None
    )

    # One more creation than the replacement frees does not fit.
    plan["requests"]["create-r2"] = {"type": "CreateRouteRequest", "replaces": None}
    quota = ordinary_route_quota.review(
        plan, services=cloud_client(), tenant_id=TENANT, project_id=PROJECT, region=REGION
    )
    assert [(item.noun, item.needed) for item in quota.items] == [("routes", 1)]
    assert first_failure(quota.blocked()).predicate == "route-quota"


def test_deletes_after_the_creates_never_lower_the_peak():
    # Ordinary retirements (priority 3) and emptied-source retirements
    # (priority 5) run after every creation: they free nothing for it.
    plan = {
        "requests": {
            "table": {"type": "CreateRouteTableRequest"},
            "create": {"type": "CreateRouteRequest", "replaces": None},
            "retire": {"type": "DeleteRouteRequest", "request": {"id": "r1"}},
            "emptied": {
                "type": "DeleteRouteRequest",
                "reason": "conversion-source-emptied",
                "request": {"id": "r2"},
            },
            "attach": {"type": "UpdateSubnetRequest"},
        }
    }
    assert ordinary_route_quota.needed(plan) == {
        "CreateRouteTableRequest": 1,
        "CreateRouteRequest": 1,
        "UpdateSubnetRequest": 1,
    }
    # A replacement delete already submitted is in the usage: it frees nothing more.
    plan["requests"]["retire"] = {"type": "DeleteRouteRequest", "request": {"id": "r1"}}
    plan["requests"]["create"]["replaces"] = "r1"
    assert (
        ordinary_route_quota.needed(plan, {"key": {"label": "retire"}})["CreateRouteRequest"] == 1
    )
    assert ordinary_route_quota.needed(plan)["CreateRouteRequest"] == 0


def test_every_typed_cause_has_corrective_actions():
    for code in (
        "route-table-quota",
        "route-quota",
        "subnet-update-permission",
        "private-copy-incomplete",
    ):
        reason, action, prerequisite = CAUSES[code]
        assert reason and action and prerequisite
    assert "pre-create" in CAUSES["route-table-quota"][1]
    assert "local_prefixes" in CAUSES["route-table-quota"][1]
    assert "Raise" in CAUSES["route-quota"][1]
    # RESOURCE_EXHAUSTED during execution may be a rate limit, not the quota.
    for code in ("route-table-quota", "route-quota"):
        assert "quota or rate limit" in CAUSES[code][0]
        assert "wait and rerun apply" in CAUSES[code][1]
    assert "Rerun apply" in CAUSES["private-copy-incomplete"][1]
    with pytest.raises(ValueError):
        RouteConversionBlocked("route-quota-typo")
