"""Node-group operations that change Terraform outside deploy."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any

from .mk8s_node_group_migration import (
    archive_abandoned_node_group_migration,
    can_abandon_node_group_migration,
    load_node_group_migration_receipt,
    node_group_migration_intent_from_payload,
)


def apply_saved_terraform_plan(
    cli: Any,
    config: Any,
    paths: Any,
    manifest: Mapping[str, Any],
    *,
    plan_prefix: str,
    mysterybox_env: Mapping[str, str] | None,
) -> str:
    """Plan to a private file and apply exactly that plan; return its digest.

    Used by operations that change Terraform outside deploy. Applying the saved
    plan is what lets the apply guard prove that a WireGuard gateway in the same
    project is left unchanged.
    """
    from .wireguard_commands import retained_gateway_env

    # A WireGuard gateway in the same project stays untouched, but its module
    # still needs its journaled binding for Terraform to plan.
    runtime_env = retained_gateway_env(config, manifest, cli._terraform_runtime_env(config))
    if mysterybox_env:
        runtime_env.update(mysterybox_env)
    # Saved plans must live inside the rendered infra directory (terraform_ops
    # enforces it); use the same private runtime location as deploy.
    private_dir = paths.infra_dir / ".terraform" / "cxcli-plans"
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(private_dir, 0o700)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f"{plan_prefix}-",
        suffix=".tfplan",
        dir=private_dir,
    )
    os.close(descriptor)
    plan_path = Path(temporary_name)
    plan_path.unlink()
    try:
        cli.terraform_plan(
            paths.infra_dir,
            extra_env=runtime_env,
            quiet=True,
            plan_file=plan_path,
        )
        os.chmod(plan_path, 0o600)
        plan_sha256 = cli._sha256_file(plan_path)
        apply_kwargs: dict[str, Any] = {
            "initialize": False,
            "run_mk8s_preflight": False,
            "plan_file": plan_path,
            "expected_plan_sha256": plan_sha256,
        }
        status_watchers = cli._manifest_status_watchers(
            manifest
        ) or cli._enabled_status_watcher_specs(config)
        if status_watchers:
            apply_kwargs["status_watchers"] = status_watchers
        if mysterybox_env:
            apply_kwargs["extra_env"] = dict(mysterybox_env)
        cli._run_terraform_apply_with_status(config, paths, **apply_kwargs)
        return plan_sha256
    finally:
        with suppress(FileNotFoundError):
            plan_path.unlink()


def abandon_node_group_migration(
    cli: Any,
    *,
    config_path: Path,
    paths: Any,
    receipt_path: Path,
    target_selector: str,
    node_group: str,
) -> None:
    """Give up a migration that has not moved workloads and keep the source group."""

    with cli.SoperatorOperationLocalLock(paths.project_dir / ".nebius-cxcli" / "config.lock"):
        receipt = load_node_group_migration_receipt(receipt_path)
        if receipt is None:
            raise RuntimeError(
                f"No unfinished node-group migration exists for {target_selector} "
                f"node group {node_group!r}."
            )
        if receipt.status == "complete":
            raise RuntimeError("The node-group migration already completed; nothing to abandon.")
        intent = node_group_migration_intent_from_payload(receipt.intent)
        if intent.target_selector != target_selector or intent.source_key != node_group:
            raise RuntimeError(
                "The migration receipt belongs to a different target or source node group."
            )
        if not can_abandon_node_group_migration(receipt):
            raise RuntimeError(
                "This migration already started moving workloads and can only go forward. "
                "Rerun the same command with --execute --approve to finish it."
            )
        phases = {phase.name: phase.status for phase in receipt.phases}
        payload = cli._load_source_payload(config_path)
        inputs = cli._node_group_migration_source_inputs(payload, instance_id=intent.instance_id)
        groups = inputs.get("node_groups")
        if not isinstance(groups, dict) or intent.source_key not in groups:
            raise RuntimeError(
                f"Source node group {intent.source_key!r} is missing from the config; "
                "restore it before abandoning the migration."
            )
        replacement = groups.get(intent.replacement_key)
        removed = replacement is not None
        if removed:
            if not isinstance(replacement, Mapping) or (
                cli._non_empty_text(replacement.get("name")) != intent.replacement_provider_name
            ):
                raise RuntimeError(
                    f"Node group {intent.replacement_key!r} in the config is not the "
                    "replacement this migration created; it was left untouched."
                )
            del groups[intent.replacement_key]
            controls = inputs.get("soperator")
            worker_controls = (
                controls.get("worker_node_groups") if isinstance(controls, dict) else None
            )
            if isinstance(worker_controls, dict):
                worker_controls.pop(intent.replacement_key, None)
            gpu_clusters = inputs.get("gpu_clusters")
            created_cluster_key = str(
                (receipt.phases[0].evidence or {}).get("createdGpuClusterKey") or ""
            )
            if (
                created_cluster_key
                and created_cluster_key == intent.target_gpu_cluster_key
                and isinstance(gpu_clusters, dict)
                and not any(
                    isinstance(group, Mapping)
                    and str(group.get("gpu_cluster_key") or "") == created_cluster_key
                    for group in groups.values()
                )
            ):
                gpu_clusters.pop(created_cluster_key, None)
            cli._commit_upgrade_source_payload(config_path=config_path, payload=payload)
            cli.console.print(
                f"Removed replacement node group {intent.replacement_key!r} from {config_path}.",
                soft_wrap=True,
            )
        if phases.get("replacement-applied") != "pending":
            # The replacement may exist in the cloud; apply the restored config to remove it.
            try:
                cli._apply_node_group_migration_terraform_stage(
                    config_path=config_path,
                    title="Remove the abandoned replacement node group",
                )
            except Exception as exc:
                raise RuntimeError(
                    "The replacement node group is out of the config but could not be removed "
                    "from the cloud. Fix the cause and rerun the same --abandon --approve "
                    f"command; --execute is no longer possible for this migration. Cause: {exc}"
                ) from exc
        archived = archive_abandoned_node_group_migration(receipt_path)
    cli.console.print(
        f"[green]MK8s node-group migration abandoned[/green]: {intent.source_key} stays in "
        f"place. Receipt kept at {archived}",
        soft_wrap=True,
    )


def migration_command_placement_options(plan: Any) -> dict[str, Any]:
    """Return the placement options a printed migrate command needs to repeat a plan."""

    return {
        "to_gpu_cluster_key": (
            plan.target_gpu_cluster_key
            if plan.target_gpu_cluster_key != plan.gpu_cluster_key
            else ""
        ),
        "to_reservation_policy": plan.reservation_policy,
        "to_reservation_ids": tuple(plan.reservation_ids),
    }


def first_observed_identity_authority() -> Any:
    """Return a callback that holds the main workload to the identity first seen in this run.

    The placement reconcile reapplies the release already installed, so the first
    identity it observes is the one every later observation must match.
    """

    frozen: list[Any] = []

    def freeze(identity: Any) -> Any:
        if not frozen:
            frozen.append(identity)
        elif (
            replace(frozen[0], generation=1, observed_generation=1)
            == replace(identity, generation=1, observed_generation=1)
            and identity.generation > frozen[0].generation
        ):
            # The same object at a newer generation is still the same workload.
            frozen[0] = identity
        return frozen[0]

    return freeze
