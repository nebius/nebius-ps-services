"""Soperator create and deploy helpers that the command module wires in."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
import yaml
from rich.markup import escape

from .component_instances import INSTANCE_ID_PATTERN, normalize_component_token
from .mk8s_upgrade import MK8S_COMPONENT_ID
from .soperator_config_materialization import _scope_rows
from .terminal_styles import warning_markup


def _soperator_cluster_name_option(value: str | None) -> str | None:
    if value is None:
        return None
    name = normalize_component_token(value)
    if not INSTANCE_ID_PATTERN.fullmatch(name):
        raise typer.BadParameter(
            "use 1-63 lowercase letters, digits or hyphens, starting and ending with a "
            "letter or digit",
            param_hint="--cluster-name",
        )
    return name


def _name_new_soperator_cluster(payload: dict[str, Any], cluster_name: str) -> None:
    """Give the new Soperator cluster an operator-chosen name and realign every reference.

    The instance ID must equal the cluster name, and apps, Soperator values and
    shared filesystems are all keyed by it, so the wizard's rename path is reused.
    """
    from . import cli

    for row in _scope_rows(payload, scope="infra"):
        if isinstance(row, dict) and row.get("id") == MK8S_COMPONENT_ID and row.get("enabled"):
            row.setdefault("inputs", {}).setdefault("cluster", {})["cluster_name"] = cluster_name
    renames = cli._align_new_infra_instance_ids_with_resource_names(payload)
    if renames:
        cli._materialize_single_target_app_bindings(payload)
        cli._retarget_soperator_sfs_profile_defaults(payload, target_renames=renames)


def _warn_regenerated_soperator_node_group_fields(config_path: Path) -> None:
    """Tell the operator which authored node-group fields the Soperator profile replaces."""
    from . import cli
    from .soperator_config_materialization import soperator_regenerated_node_group_notices

    try:
        payload = cli._read_config_payload(config_path)
    except (OSError, RuntimeError, ValueError, yaml.YAMLError):
        return  # The command's own config load reports an unreadable source.
    for notice in soperator_regenerated_node_group_notices(payload):
        cli.console.print(f"{warning_markup('Warning:')} {escape(notice)}")


def _bind_chart_to_release_repository(chart: dict[str, Any], frozen: Any) -> None:
    """Point the Soperator chart row at the target release's own official repository.

    The repository belongs to the release and can move between releases; source
    validation rejects a row that still names the previous release's repository.
    """
    chart["repo"] = frozen.snapshot.chart_oci_url("umbrella")
