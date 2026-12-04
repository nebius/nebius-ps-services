"""The part of a VM-HA cloud observation that an approval binds.

Until both writers stop, the live owner adds and removes its BGP-kind routes in
its bound route tables as advertisements change, each under a new route id, and
every such create or delete also advances the shared allocation's revision. An
operator cannot review that churn: a BGP approval binds the peers and the
destination policy, not the destinations learned under it. If an approval bound
the churn, a single BGP flap between ``apply --dry-run`` and ``apply`` would
make it stale.

So the view an approval binds leaves out the same churn that resume admission
(``ha_enforced_resume``) and cutover verification (``ha_enforced_tables``)
tolerate, keyed on the observed route targets:

- each route row of the live owner's BGP routes: BGP-kind authority labels for
  an observed route target's table, this cluster and the shared allocation,
  with that allocation as next hop;
- the shared allocation's ``resource_revision``. Its identity, owner and
  presence stay bound, and HA table resume still refuses a revision that
  goes backward (``ha_enforced_resume.revision_advanced``);
- in an HA route table plan, the same routes' source snapshots and copy
  requests (``plan_without_owner_bgp``).

The view also leaves out the rows of retained route tables: tables the ACTIVE
lifecycle still binds but the current scope no longer selects. Review reads them
only to prove that no managed route lingers before a route-scope removal; apply
rereads them, proves it again and then drops them (``cli._vm_ha_apply_observation``),
as no other observation reads them.

Every other leaf stays bound exactly. The view is used by the migration and
recovery approvals, the missing standby replacement approval and automatic
upgrade admission. Other VM-HA authority (failed-passive replacement,
corrective release, predecessor settlement) still binds the full observation.
Only approvals use the view: the apply still freezes and executes the plan it
observes, and the observation it stores, binds and guards on is unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..schema import VMHARouteTarget


def without_retained_rows(observation: Mapping[str, Any]) -> dict[str, Any]:
    """A copy of ``observation`` without the rows of retained route tables.

    Every route row belongs to an observed target's table or to a retained table
    (``vm_manager._vm_ha_retained_route_rows``), so this equals the observation
    taken without retained tables.
    """
    view = deepcopy(dict(observation))
    routes, targets = view.get("routes"), view.get("route_targets")
    if isinstance(routes, list) and isinstance(targets, list):
        tables = {VMHARouteTarget.model_validate(raw).route_table_id for raw in targets}
        view["routes"] = [
            row
            for row in routes
            if not isinstance(row, dict) or str(row.get("route_table_id")) in tables
        ]
    return view


def approval_view(observation: Mapping[str, Any], *, cluster_id: str) -> dict[str, Any]:
    """A copy of ``observation`` less the live owner's route churn and retained tables."""
    view = without_retained_rows(observation)
    shared = view.get("shared_allocation")
    allocation = ""
    if isinstance(shared, dict):
        shared.pop("resource_revision", None)
        if shared.get("present"):
            allocation = str(shared.get("allocation_id") or "")
    routes, targets = view.get("routes"), view.get("route_targets")
    if allocation and isinstance(routes, list) and isinstance(targets, list) and targets:
        from .route_manager import NebiusSDKRouteBackend
        from .vm_ha_routes import ManagedRouteKind

        owner: dict[str, list[dict[str, str]]] = {}
        for raw in targets:
            target = VMHARouteTarget.model_validate(raw)
            owner.setdefault(target.route_table_id, []).append(
                NebiusSDKRouteBackend._authority_labels(
                    cluster_id=cluster_id,
                    allocation_id=allocation,
                    route_target=target,
                    route_kind=ManagedRouteKind.BGP,
                )
            )
        view["routes"] = [
            row
            for row in routes
            if not (
                isinstance(row, dict)
                and row.get("allocation_id") == allocation
                and row.get("authority_labels") in owner.get(str(row.get("route_table_id")), [])
            )
        ]
    # The observation carries the plan as its canonical JSON text.
    plan = view.get("enforced_table_plan")
    if isinstance(plan, str):
        parsed = json.loads(plan)
        if isinstance(parsed, dict):
            from .ha_enforced_tables import plan_without_owner_bgp

            view["enforced_table_plan"] = json.dumps(
                plan_without_owner_bgp(parsed), sort_keys=True, separators=(",", ":")
            )
    return view
