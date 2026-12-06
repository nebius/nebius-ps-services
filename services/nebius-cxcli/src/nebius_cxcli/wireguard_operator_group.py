"""The --wireguard-operator-group option for create and component add."""

from __future__ import annotations

from typing import Any

from .component_instances import component_instance_id, component_type_id
from .soperator_config_materialization import _scope_rows

_WIREGUARD_OPERATOR_GROUP_OPTION = "--wireguard-operator-group"


def _apply_wireguard_operator_groups(
    *,
    payload: dict[str, Any],
    selected_infra: set[str],
    operator_groups: list[str] | None,
) -> None:
    """Set the operator group of newly selected WireGuard gateways from the command line.

    Members of that group can read the gateway's SSH login key, so the value is an
    exact IAM group ID that must exist in the configured tenant or project.
    """
    from . import cli

    option = _WIREGUARD_OPERATOR_GROUP_OPTION
    bare, scoped = cli._parse_vpc_id_overrides(raw_values=operator_groups, option_name=option)
    if not bare and not scoped:
        return
    # An empty selection means "every enabled row" to the selection helper. Here it
    # must mean "none", or adding an unrelated component would rewrite the group of
    # a gateway that already exists.
    rows = (
        {
            component_instance_id(row): row
            for row in cli._selected_infra_rows_for_vpc_override(
                payload=payload,
                selected_infra=selected_infra,
                component_ids=frozenset({"wireguard-gw"}),
            )
        }
        if selected_infra
        else {}
    )
    if not rows:
        raise RuntimeError(f"{option} applies only when a wireguard-gw component is selected.")
    scoped_form = f"{option} infra:wireguard-gw@<name>=<group-id>"
    assignments: dict[str, str] = {}
    for (component_id, instance_id), value in (
        {("wireguard-gw", None): bare[0]} if bare else scoped
    ).items():
        if component_id != "wireguard-gw":
            raise RuntimeError(f"{option} applies only to wireguard-gw; use '{scoped_form}'.")
        if instance_id is None:
            if len(rows) != 1:
                raise RuntimeError(
                    f"More than one WireGuard gateway is selected; use '{scoped_form}'."
                )
            instance_id = next(iter(rows))
        if instance_id not in rows:
            raise RuntimeError(
                f"{option} names WireGuard gateway '{instance_id}', which is not selected."
            )
        assignments[instance_id] = value

    from .wireguard_secret_api import wireguard_api

    nebius = payload.get("client_info", {}).get("nebius", {})
    with wireguard_api() as api:
        for group_id in sorted(set(assignments.values())):
            try:
                api.validate_group(
                    group_id, str(nebius.get("tenant_id", "")), str(nebius.get("project_id", ""))
                )
            except Exception as exc:
                raise RuntimeError(
                    f"{option} group '{group_id}' could not be confirmed as an IAM group of "
                    f"the configured tenant or project: {exc}"
                ) from exc
    # The selection helper returns normalised copies, so write to the source rows.
    for row in _scope_rows(payload, scope="infra"):
        if (
            isinstance(row, dict)
            and component_type_id(row) == "wireguard-gw"
            and component_instance_id(row) in assignments
        ):
            row.setdefault("access", {})["operator_group_id"] = assignments[
                component_instance_id(row)
            ]
