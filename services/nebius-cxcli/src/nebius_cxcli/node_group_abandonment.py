"""Recoverable abandonment with exact configuration and deletion authority."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .destroy_cloud import DestroyCloud
from .destroy_generation import _any_unknown, resources
from .destroy_resources import check_gpu, gpu_id, references
from .mk8s_node_group_migration import (
    MigrationConfigTransitionStore,
    archive_abandoned_node_group_migration,
    can_abandon_node_group_migration,
    checkpoint_abandonment,
    load_node_group_migration_receipt,
    node_group_migration_intent_from_payload,
    record_migration_creation_ownership,
)
from .node_group_operations import apply_saved_terraform_plan
from .operation_config_authority import assert_config_authority_current
from .project_bundle_transaction import ProjectBundleTransaction
from .render import project_generation_snapshot_sha256
from .terraform_backend import (
    TerraformBackendSettings,
    backend_settings_from_config,
    frozen_backend_settings,
)

_NODE_GROUP = "nebius_mk8s_v1_node_group"
_GPU_CLUSTER = "nebius_compute_v1_gpu_cluster"


def _managed(values: object) -> dict[str, dict[str, Any]]:
    if not isinstance(values, Mapping) or not isinstance(values.get("root_module"), Mapping):
        raise RuntimeError("Abandonment requires a complete Terraform resource inventory")
    try:
        rows = resources(values)
        result = {}
        for address, row in rows.items():
            if row.get("mode") == "data":
                continue
            identifier = row.get("values", {}).get("id")
            if row.get("mode") != "managed" or not isinstance(identifier, str) or not identifier:
                raise ValueError("unknown identity")
            if (
                not isinstance(address, str)
                or not address
                or not row.get("type")
                or row.get("deposed")
            ):
                raise ValueError("invalid resource")
            result[address] = {"type": row["type"], "id": identifier}
        return result
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise RuntimeError("Abandonment Terraform inventory is incomplete") from exc


def validate_abandonment_plan(
    plan: Mapping[str, Any], scope: Mapping[str, Any], *, final: bool = False
) -> None:
    """Admit only the frozen deletes, exact retained identities and ordinary data reads."""
    if plan.get("errored") or plan.get("complete") is False or plan.get("deferred_changes"):
        raise RuntimeError("Abandonment requires a complete Terraform plan")
    rows = plan.get("resource_changes")
    prior = plan.get("prior_state")
    if not isinstance(rows, list) or not isinstance(prior, Mapping):
        raise RuntimeError("Abandonment plan has no authoritative changes or prior state")
    retained, deletes = scope["retained"], scope["deletes"]
    before = _managed(prior.get("values"))
    after = _managed(plan.get("planned_values"))
    if after != retained or any(before.get(key) != value for key, value in retained.items()):
        raise RuntimeError("Abandonment plan changes retained resource identities")
    if any(key not in retained and deletes.get(key) != value for key, value in before.items()):
        raise RuntimeError("Abandonment plan contains an unapproved prior resource")
    seen = set()
    for row in rows:
        if not isinstance(row, Mapping) or not isinstance(row.get("change"), Mapping):
            raise RuntimeError("Abandonment plan contains an invalid resource change")
        address, change = row.get("address"), row["change"]
        if (
            not isinstance(address, str)
            or not address
            or address in seen
            or row.get("deposed")
            or row.get("previous_address")
            or change.get("importing")
        ):
            raise RuntimeError("Abandonment plan contains duplicate, moved or deposed resources")
        seen.add(address)
        actions = change.get("actions")
        if row.get("mode") == "data" and actions in (["read"], ["no-op"]):
            continue
        if row.get("mode") != "managed" or _any_unknown(change.get("after_unknown", {})):
            raise RuntimeError("Abandonment plan has unknown resource identities")
        if not isinstance(change.get("before"), Mapping):
            raise RuntimeError("Abandonment plan has an invalid resource preimage")
        identity = {"type": row.get("type"), "id": change["before"].get("id")}
        if (
            actions == ["no-op"]
            and identity == retained.get(address)
            and change.get("before") == change.get("after")
        ):
            continue
        if (
            not final
            and actions == ["delete"]
            and identity == deletes.get(address)
            and change.get("after") is None
        ):
            continue
        raise RuntimeError("Abandonment plan includes an unapproved resource action")
    if not set(before) <= seen:
        raise RuntimeError("Abandonment plan omits prior managed resources")
    drift = plan.get("resource_drift", [])
    if not isinstance(drift, list):
        raise RuntimeError("Abandonment plan has malformed refresh drift")
    for row in drift:
        if (
            not isinstance(row, Mapping)
            or not isinstance(row.get("change"), Mapping)
            or not isinstance(row["change"].get("before"), Mapping)
        ):
            raise RuntimeError("Abandonment plan has malformed refresh drift")
        change = row["change"]
        identity = {"type": row.get("type"), "id": change["before"].get("id")}
        if (
            not isinstance(row, Mapping)
            or row.get("previous_address")
            or row.get("deposed")
            or identity != deletes.get(row.get("address"))
            or change.get("actions") != ["delete"]
            or change.get("after") is not None
            or _any_unknown(change.get("after_unknown", {}))
        ):
            raise RuntimeError("Abandonment refuses unrelated Terraform refresh drift")


def rollback_payload(
    cli: Any, payload: Mapping[str, Any], intent: Any, created_gpu_key: str
) -> tuple[dict[str, Any], bool]:
    result = copy.deepcopy(dict(payload))
    inputs = cli._node_group_migration_source_inputs(result, instance_id=intent.instance_id)
    groups = inputs.get("node_groups")
    if not isinstance(groups, dict) or intent.source_key not in groups:
        raise RuntimeError("Source node group is missing from the migration configuration")
    replacement = groups.get(intent.replacement_key)
    changed = replacement is not None
    if replacement is not None:
        if (
            not isinstance(replacement, Mapping)
            or replacement.get("name") != intent.replacement_provider_name
        ):
            raise RuntimeError(
                "Configured node group is not the replacement this migration created"
            )
        del groups[intent.replacement_key]
        controls = inputs.get("soperator", {}).get("worker_node_groups", {})
        if isinstance(controls, dict):
            controls.pop(intent.replacement_key, None)
    if created_gpu_key and not any(
        isinstance(group, Mapping) and group.get("gpu_cluster_key") == created_gpu_key
        for group in groups.values()
    ):
        clusters = inputs.get("gpu_clusters", {})
        if isinstance(clusters, dict) and created_gpu_key in clusters:
            del clusters[created_gpu_key]
            changed = True
    return result, changed


def _metadata(resource: Mapping[str, Any], *, parent: str) -> Mapping[str, Any]:
    meta = resource.get("metadata")
    if not isinstance(meta, Mapping) or not meta.get("id") or meta.get("parent_id") != parent:
        raise RuntimeError("Migration provider identity or parent changed")
    return meta


def freeze_abandonment_scope(
    cli: Any,
    *,
    intent: Any,
    ownership: Mapping[str, Any],
    state: Mapping[str, Any],
    manifest: Mapping[str, Any],
    cloud: Any,
    rollback: Mapping[str, Any],
    changed: bool,
    config_path: Path,
    creation_started: bool,
    recorded_replacement_id: str,
) -> dict[str, Any]:
    managed = _managed(state.get("values"))
    rows = resources(state["values"])
    modules = {
        name
        for name, value in cli._generated_bundle_mk8s_module_index(manifest).items()
        if value[1] == intent.instance_id
    }
    groups = cloud.list("node_group", intent.cluster_id)
    source = [
        row
        for row in groups
        if _metadata(row, parent=intent.cluster_id).get("name") == intent.source_provider_name
    ]
    if len(source) != 1 or source[0]["metadata"]["id"] != ownership["sourceNodeGroupId"]:
        raise RuntimeError("Migration source node group identity changed")
    if (
        sum(
            row == {"type": _NODE_GROUP, "id": ownership["sourceNodeGroupId"]}
            for row in managed.values()
        )
        != 1
    ):
        raise RuntimeError("Migration source is not bound to exact Terraform state")
    replacement = [
        row for row in groups if row["metadata"].get("name") == intent.replacement_provider_name
    ]
    if len(replacement) > 1:
        raise RuntimeError("Replacement node group identity is ambiguous")
    deletes = {}
    for kind, key in (
        (_NODE_GROUP, intent.replacement_key),
        (_GPU_CLUSTER, ownership["createdGpuClusterKey"]),
    ):
        if not key:
            continue
        matches = [
            address
            for address, row in rows.items()
            if row.get("type") == kind
            and row.get("index") == key
            and any(address.startswith(f"module.{module}.") for module in modules)
        ]
        if len(matches) > 1:
            raise RuntimeError("Replacement Terraform identity is ambiguous")
        if matches:
            address = matches[0]
            identifier = managed[address]["id"]
            if kind == _NODE_GROUP:
                if recorded_replacement_id and identifier != recorded_replacement_id:
                    raise RuntimeError(
                        "Replacement Terraform identity differs from the migration receipt"
                    )
                if replacement and replacement[0]["metadata"]["id"] != identifier:
                    raise RuntimeError("Replacement provider identity differs from Terraform state")
                observed = cloud.get("node_group", identifier, absent_ok=True)
                if (
                    observed is not None
                    and _metadata(observed, parent=intent.cluster_id).get("name")
                    != intent.replacement_provider_name
                ):
                    raise RuntimeError("Replacement provider name changed")
            else:
                observed = cloud.get("gpu_cluster", identifier, absent_ok=True)
                if observed is not None:
                    _metadata(observed, parent=cloud.project_id)
                # A still-referenced GPU-cluster config is deliberately retained.
                inputs = cli._node_group_migration_source_inputs(
                    rollback, instance_id=intent.instance_id
                )
                if key in inputs.get("gpu_clusters", {}):
                    continue
            deletes[address] = managed[address]
        elif creation_started or (kind == _NODE_GROUP and replacement):
            raise RuntimeError(
                "Replacement creation is ambiguous; no Terraform identity authorizes deletion"
            )
    return {
        "clusterId": intent.cluster_id,
        "kubernetesUid": intent.kubernetes_uid,
        "sourceNodeGroupId": ownership["sourceNodeGroupId"],
        "replacementName": intent.replacement_provider_name,
        "deletes": deletes,
        "retained": {key: value for key, value in managed.items() if key not in deletes},
        "configurationChanged": changed,
        "rollbackConfigSha256": (
            "sha256:"
            + hashlib.sha256(cli.render_updated_source_payload(rollback).encode()).hexdigest()
            if changed
            else cli._sha256_file(config_path)
        ),
        "backend": dict(manifest["execution"]["backend"]),
    }


def verify_abandonment_cloud(scope: Mapping[str, Any], cloud: Any, *, absent: bool = False) -> None:
    cluster = cloud.get("cluster", scope["clusterId"])
    _metadata(cluster, parent=cloud.project_id)
    source = cloud.get("node_group", scope["sourceNodeGroupId"])
    _metadata(source, parent=scope["clusterId"])
    group_ids = {row["id"] for row in scope["deletes"].values() if row["type"] == _NODE_GROUP}
    groups = cloud.list("node_group", scope["clusterId"])
    for group in groups:
        meta = _metadata(group, parent=scope["clusterId"])
        if meta.get("name") == scope["replacementName"] and (absent or meta["id"] not in group_ids):
            raise RuntimeError("Replacement absence or identity is not proven")
    for row in scope["deletes"].values():
        kind = "node_group" if row["type"] == _NODE_GROUP else "gpu_cluster"
        observed = cloud.get(kind, row["id"], absent_ok=True)
        if observed is None:
            continue
        _metadata(observed, parent=scope["clusterId"] if kind == "node_group" else cloud.project_id)
        if absent:
            raise RuntimeError("Abandoned resource is still present")
        if kind == "gpu_cluster":
            instances = cloud.list("instance", cloud.project_id)
            allowed = set()
            for instance in instances:
                if references(instance, {row["id"]}):
                    meta = _metadata(instance, parent=cloud.project_id)
                    labels = meta.get("labels", {})
                    if (
                        labels.get("mk8s-cluster-id") != scope["clusterId"]
                        or labels.get("mk8s-node-group-id") not in group_ids
                    ):
                        raise RuntimeError("Migration GPU cluster has an unrelated consumer")
                    allowed.add(meta["id"])
            for other_cluster in cloud.list("cluster", cloud.project_id):
                parent = _metadata(other_cluster, parent=cloud.project_id)["id"]
                for group in cloud.list("node_group", parent):
                    meta = _metadata(group, parent=parent)
                    if gpu_id(group["spec"]["template"]) == row["id"] and (
                        parent != scope["clusterId"] or meta["id"] not in group_ids
                    ):
                        raise RuntimeError(
                            "Migration GPU cluster is referenced by another node group"
                        )
            check_gpu(cloud, row["id"], allowed)


def _configuration_authority(cli: Any, paths: Any, receipt: Any, intent: Any) -> None:
    transaction = ProjectBundleTransaction(paths.project_dir)
    if receipt.config_generations:
        transaction.recover_expected_generation(
            receipt.config_generations[-1].project_generation_sha256
        )
    assert_config_authority_current(
        receipt.config_generations,
        initial_config_sha256=intent.source_config_sha256,
        initial_project_snapshot_sha256=intent.source_project_snapshot_sha256,
        current_config_sha256=cli._sha256_file(paths.config_path),
        current_project_snapshot_sha256=project_generation_snapshot_sha256(paths),
        current_project_generation_sha256=(
            transaction.current_generation_sha256() if receipt.config_generations else None
        ),
    )


def _settle_planned_configuration(
    cli: Any, paths: Any, receipt_path: Path, receipt: Any, intent: Any, authority: Any
) -> None:
    if not receipt.config_generations or receipt.config_generations[-1].status != "planned":
        return
    transition = receipt.config_generations[-1]
    payload = cli._load_source_payload(paths.config_path)
    if cli._sha256_file(paths.config_path) == transition.from_config_sha256:
        if transition.stage == "replacement-configured":
            plan = cli._node_group_migration_plan_from_intent(intent, source_payload=payload)
            cli._node_group_migration_replacement_payload(
                payload, plan=plan, desired_node_count=intent.desired_node_count
            )
        elif transition.stage == "abandon-configured" and receipt.abandonment is not None:
            payload, _ = rollback_payload(
                cli, payload, intent, receipt.creation_ownership["createdGpuClusterKey"]
            )
        else:
            raise RuntimeError("Abandonment cannot recover this pending configuration stage")
    # The transaction owner settles an exact postimage without rebuilding, or
    # requires every generation/preimage digest to match before publishing.
    cli._commit_upgrade_source_payload(
        config_path=paths.config_path,
        payload=payload,
        transition_store=MigrationConfigTransitionStore(receipt_path, intent),
        transition_owner=transition.owner,
        transition_stage=transition.stage,
        assert_authority=authority,
    )


def abandon_node_group_migration(
    cli: Any,
    *,
    config_path: Path,
    paths: Any,
    receipt_path: Path,
    target_selector: str,
    node_group: str,
) -> None:
    receipt = load_node_group_migration_receipt(receipt_path)
    if receipt is None:
        raise RuntimeError("No unfinished node-group migration exists for this target")
    intent = node_group_migration_intent_from_payload(receipt.intent)
    if intent.target_selector != target_selector or intent.source_key != node_group:
        raise RuntimeError("Migration receipt belongs to another target or source")
    if receipt.status != "abandoned" and not can_abandon_node_group_migration(receipt):
        raise RuntimeError("This migration can only go forward; abandonment is no longer allowed")
    # Backend identity is invariant across this operation's configuration transitions.
    config = cli._load_source_payload(config_path)
    try:
        recorded_backend = (
            receipt.abandonment["scope"]["backend"]
            if receipt.abandonment
            else json.loads((paths.generated_dir / "manifest.json").read_text())["execution"][
                "backend"
            ]
        )
        backend = TerraformBackendSettings(**recorded_backend)
        if any(not isinstance(value, str) or not value for value in asdict(backend).values()):
            raise ValueError("incomplete backend")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeError("Migration has no valid recorded Terraform backend") from exc
    with (
        frozen_backend_settings(backend),
        cli._deployment_execution(
            config=config,
            paths=paths,
            target_ref=intent.instance_id,
            operation_id=intent.digest,
            bootstrap_backend=False,
        ) as owner,
        cli.SoperatorOperationLocalLock(paths.project_dir / ".nebius-cxcli" / "config.lock"),
        ExitStack() as stack,
    ):
        receipt = load_node_group_migration_receipt(receipt_path)
        if receipt is None or receipt.intent_sha256 != intent.digest:
            raise RuntimeError("Migration receipt changed while acquiring ownership")
        owner.assert_held()
        if receipt.status == "abandoned":
            archived = archive_abandoned_node_group_migration(receipt_path)
        else:
            _configuration_authority(cli, paths, receipt, intent)
            generated_config, paths, manifest = cli._load_deploy_context_readonly(config_path)
            if manifest["execution"]["backend"] != asdict(
                backend_settings_from_config(generated_config)
            ):
                raise RuntimeError("Migration backend differs from its recorded generation")
            target = cli._managed_mk8s_target_with_cluster_id(
                cli._resolve_managed_mk8s_upgrade_target(
                    manifest, target_instance_id=intent.instance_id
                ),
                cluster_id=intent.cluster_id,
            )
            kube_env = (
                cli._prepare_cluster_handoff_kube_env(
                    generated_config,
                    paths,
                    stack=stack,
                    target=target,
                    persist_local_kubeconfig=False,
                    set_current_context=False,
                )
                or {}
            )
            context = str(kube_env.get(cli.GRAFANA_TARGET_KUBE_CONTEXT_ENV) or "")
            if (
                not context
                or cli._read_kube_system_namespace_uid(kube_context=context, extra_env=kube_env)
                != intent.kubernetes_uid
            ):
                raise RuntimeError("Migration Kubernetes identity changed")
            lease = stack.enter_context(
                cli.SoperatorOperationLease(
                    kube_context=context,
                    cluster_id=intent.cluster_id,
                    operation_fingerprint=intent.digest,
                    extra_env=kube_env,
                )
            )

            def authority() -> None:
                owner.assert_held()
                lease.assert_held()
                current = load_node_group_migration_receipt(receipt_path)
                if current is None or current.intent_sha256 != intent.digest:
                    raise RuntimeError("Migration abandonment authority disappeared")
                _configuration_authority(cli, paths, current, intent)

            _settle_planned_configuration(cli, paths, receipt_path, receipt, intent, authority)
            receipt = load_node_group_migration_receipt(receipt_path)
            if receipt is None or receipt.intent_sha256 != intent.digest:
                raise RuntimeError("Migration abandonment authority disappeared")
            generated_config, paths, manifest = cli._load_deploy_context_readonly(config_path)
            cloud = DestroyCloud(
                backend_settings_from_config(generated_config).project_id, assert_held=authority
            )
            stack.callback(cloud.close)
            if receipt.abandonment is None:
                ownership = receipt.creation_ownership
                if ownership is None:
                    matches = [
                        g
                        for g in cloud.list("node_group", intent.cluster_id)
                        if _metadata(g, parent=intent.cluster_id).get("name")
                        == intent.source_provider_name
                    ]
                    if len(matches) != 1:
                        raise RuntimeError("Migration source identity is ambiguous")
                    ownership = record_migration_creation_ownership(
                        receipt_path,
                        intent,
                        source_id=matches[0]["metadata"]["id"],
                        created_gpu_cluster_key="",
                    )
                rollback, changed = rollback_payload(
                    cli,
                    cli._load_source_payload(config_path),
                    intent,
                    str(ownership["createdGpuClusterKey"]),
                )
                state = cli.terraform_show_json(
                    paths.infra_dir,
                    extra_env=cli._terraform_runtime_env(generated_config),
                    initialize=False,
                    quiet=True,
                )
                scope = freeze_abandonment_scope(
                    cli,
                    intent=intent,
                    ownership=ownership,
                    state=state,
                    manifest=manifest,
                    cloud=cloud,
                    rollback=rollback,
                    changed=changed,
                    config_path=config_path,
                    creation_started=receipt.phases[1].status != "pending",
                    recorded_replacement_id=str(
                        receipt.phases[2].evidence.get("replacementNodeGroupId") or ""
                    ),
                )
                verify_abandonment_cloud(scope, cloud)
                authority()
                receipt = checkpoint_abandonment(
                    receipt_path, intent, status="planned", scope=scope
                )
            abandonment = receipt.abandonment
            ownership = receipt.creation_ownership
            if abandonment is None or ownership is None:
                raise RuntimeError("Migration abandonment ownership is missing")
            scope = abandonment["scope"]
            if scope["backend"] != manifest["execution"]["backend"]:
                raise RuntimeError("Migration abandonment backend changed")
            if abandonment["status"] == "planned":
                rollback, _changed = rollback_payload(
                    cli,
                    cli._load_source_payload(config_path),
                    intent,
                    str(ownership["createdGpuClusterKey"]),
                )
                if scope["configurationChanged"]:
                    expected = (
                        "sha256:"
                        + hashlib.sha256(
                            cli.render_updated_source_payload(rollback).encode()
                        ).hexdigest()
                    )
                    if expected != scope["rollbackConfigSha256"]:
                        raise RuntimeError("Migration rollback configuration changed")
                    cli._commit_upgrade_source_payload(
                        config_path=config_path,
                        payload=rollback,
                        transition_store=MigrationConfigTransitionStore(receipt_path, intent),
                        transition_owner="migrate-node-group",
                        transition_stage="abandon-configured",
                        assert_authority=authority,
                    )
                authority()
                receipt = checkpoint_abandonment(
                    receipt_path, intent, status="generation-applied", scope=scope
                )
                abandonment = receipt.abandonment
                if abandonment is None:
                    raise RuntimeError("Migration abandonment checkpoint is missing")
            if abandonment["status"] in {"generation-applied", "deletion-running"}:
                authority()
                verify_abandonment_cloud(scope, cloud)
                generated_config, paths, manifest = cli._load_deploy_context_readonly(config_path)
                if cli._sha256_file(config_path) != scope["rollbackConfigSha256"]:
                    raise RuntimeError("Migration rollback publication is incomplete")
                checkpoint_abandonment(receipt_path, intent, status="deletion-running", scope=scope)

                def validate(plan: Mapping[str, Any]) -> None:
                    authority()
                    verify_abandonment_cloud(scope, cloud)
                    validate_abandonment_plan(plan, scope)

                apply_saved_terraform_plan(
                    cli,
                    generated_config,
                    paths,
                    manifest,
                    plan_prefix="abandon-node-group",
                    mysterybox_env=None,
                    validate_plan=validate,
                    assert_authority=authority,
                    apply=bool(scope["deletes"]),
                )
                verify_abandonment_cloud(scope, cloud, absent=True)
                receipt = checkpoint_abandonment(
                    receipt_path, intent, status="absence-verified", scope=scope
                )
            authority()
            verify_abandonment_cloud(scope, cloud, absent=True)
            generated_config, paths, manifest = cli._load_deploy_context_readonly(config_path)
            final_state = cli.terraform_show_json(
                paths.infra_dir,
                extra_env=cli._terraform_runtime_env(generated_config),
                initialize=False,
                quiet=True,
            )
            if _managed(final_state.get("values")) != scope["retained"]:
                raise RuntimeError(
                    "Migration abandonment did not preserve retained Terraform resources"
                )
            # A fresh saved no-op plan also checks drift, unknowns and retained identities.
            final_plan_sha256 = apply_saved_terraform_plan(
                cli,
                generated_config,
                paths,
                manifest,
                plan_prefix="abandon-verify",
                mysterybox_env=None,
                validate_plan=lambda plan: validate_abandonment_plan(plan, scope, final=True),
                assert_authority=authority,
                apply=False,
            )
            authority()
            verify_abandonment_cloud(scope, cloud, absent=True)
            checkpoint_abandonment(
                receipt_path,
                intent,
                status="complete",
                scope=scope,
                evidence={"finalPlanSha256": final_plan_sha256},
            )
            archived = archive_abandoned_node_group_migration(receipt_path)
    cli.console.print(
        f"[green]MK8s node-group migration abandoned[/green]. Receipt kept at {archived}",
        soft_wrap=True,
    )
