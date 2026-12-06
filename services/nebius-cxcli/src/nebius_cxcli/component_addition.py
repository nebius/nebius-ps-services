"""Add-only component workflow shared by create-file and component-add adapters."""

from __future__ import annotations

import copy
import stat
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import typer
import yaml
from rich.console import Console

from .component_defaults import materialize_shared_defaults
from .component_instances import component_instance_id, component_instance_label, component_type_id
from .components import ComponentEntry, ComponentScope
from .mk8s_gpu import (
    ensure_mk8s_gpu_app_rows,
    materialize_mk8s_gpu_app_values,
    resolve_mk8s_gpu_app_selection,
)
from .mysterybox_eso import EXTERNAL_SECRETS_APP_ID, normalize_mysterybox_eso_project_settings
from .nat_gateway import reject_noninteractive_nat_addition
from .observability import (
    materialize_observability_infra_values,
    resolve_observability_app_selection,
)
from .provider_options import ProviderOptionLookup
from .soperator_config_materialization import _SOPERATOR_APP_ID, _scope_rows
from .terminal_styles import warning_markup


@dataclass(frozen=True)
class ComponentAddTarget:
    scope: ComponentScope
    component_id: str
    requested_instance_id: str | None = None
    allocate_new_infra_instance_if_enabled: bool = False


def create_target_config_path(target_path: Path) -> Path | None:
    """Select file mode without allowing YAML typos or special files into creation."""
    target = target_path.expanduser()
    try:
        mode = target.stat().st_mode
    except FileNotFoundError as exc:
        if target.is_symlink() or target.suffix.lower() in {".yaml", ".yml"}:
            raise ValueError(
                f"Existing config file not found: {target}. "
                "Pass an existing config.yaml or a deployments-root directory."
            ) from exc
        return None
    if stat.S_ISDIR(mode):
        return None
    if not stat.S_ISREG(mode):
        raise ValueError(f"Expected a regular config.yaml file or deployments directory: {target}")
    resolved = target.resolve()
    if resolved.name != "config.yaml":
        raise ValueError(f"Existing configuration path must end with config.yaml: {target}")
    return resolved


def create_config_component_selectors(
    infra_values: list[str] | None,
    app_values: list[str] | None,
    *,
    entries_for_scope: Callable[[ComponentScope], tuple[ComponentEntry, ...]],
    split_values: Callable[[list[str] | None], list[str]],
    parse_selector: Callable[[str], tuple[ComponentScope | None, str]],
    resolve_ids: Callable[..., set[str]],
) -> list[str] | None:
    """Translate create's scoped selections without widening or reopening a scope."""
    if infra_values is None and app_values is None:
        return None
    selected: list[str] = []
    scoped_values: tuple[tuple[ComponentScope, list[str] | None], ...] = (
        ("infra", infra_values),
        ("apps", app_values),
    )
    for scope, values in scoped_values:
        if values is None:
            continue
        entries = tuple(
            entry
            for entry in entries_for_scope(scope)
            if entry.selectable and entry.id != _SOPERATOR_APP_ID
        )
        tokens = split_values(values)
        keywords = {"all", "none", "default", "defaults"}
        if len(tokens) == 1 and tokens[0].lower() in keywords:
            ids = resolve_ids(
                scope=scope,
                tokens=tokens,
                entries=entries,
                defaults={entry.id for entry in entries if entry.default_enabled},
            )
            selected.extend(f"{scope}:{entry.id}" for entry in entries if entry.id in ids)
            continue
        for token in tokens:
            explicit_scope, body = parse_selector(token)
            if explicit_scope is not None and explicit_scope != scope:
                raise ValueError(
                    f"Selector '{token}' conflicts with --{'app' if scope == 'apps' else 'infra'} scope"
                )
            component, separator, instance = body.partition("@")
            if component.lower() in keywords:
                raise ValueError(f"Selection keyword '{component}' must be used alone in its scope")
            ids = resolve_ids(
                scope=scope,
                tokens=[component],
                entries=entries,
                defaults=set(),
            )
            selected.extend(
                f"{scope}:{component_id}" + (f"@{instance}" if separator else "")
                for component_id in sorted(ids)
            )
    # The shared add workflow distinguishes explicit 'none' from omitted selectors.
    return selected or ["none"]


@dataclass(frozen=True)
class ComponentAdditionServices:
    """Invocation-bound wizard and I/O services supplied by the composition root."""

    active_chart_count: Callable[..., int]
    align_new_infra_instance_ids_with_resource_names: Callable[..., dict[str, str]]
    app_chart_identities_with_non_catalog_versions: Callable[..., set[tuple[str, str]]]
    app_selection_without_cluster_target_issue: Callable[..., str | None]
    append_component_instance_row: Callable[..., dict[str, Any]]
    apply_app_release_overrides: Callable[..., None]
    apply_vpc_id_overrides: Callable[..., None]
    apply_wireguard_operator_groups: Callable[..., None]
    apply_vpc_ref_overrides: Callable[..., None]
    config_uses_private_cluster_handoff: Callable[..., bool]
    dependency_seed_payload: Callable[..., dict[str, Any] | None]
    dynamic_enabled_app_chart_rows: Callable[..., list[dict[str, Any]]]
    enabled_app_ids_for_new_rows: Callable[..., set[str]]
    enabled_app_instance_labels: Callable[..., tuple[str, ...]]
    enabled_app_row_identities_after_single_target_bindings: Callable[..., set[tuple[str, str]]]
    enabled_component_add_label: Callable[..., str | None]
    enabled_ids_from_runtime_payload: Callable[..., set[str]]
    ensure_nfs_csi_app_dependency_selection: Callable[..., tuple[set[str], tuple[str, ...]]]
    ensure_payload_contains_component_rows: Callable[..., None]
    exit_with_error: Callable[..., None]
    filter_runtime_payload_for_selected_components: Callable[..., dict[str, Any]]
    identity_values_from_payload: Callable[..., tuple[str, str, str, str, str | None]]
    load_config_payload: Callable[..., dict[str, Any]]
    load_context_readonly: Callable[..., tuple]
    materialize_mk8s_image_defaults: Callable[..., None]
    materialize_planned_vpc_binding_tokens: Callable[..., None]
    materialize_single_target_app_bindings: Callable[..., bool]
    materialize_singleton_provider_defaults: Callable[..., None]
    materialize_vm_image_defaults: Callable[..., None]
    new_enabled_app_instance_labels: Callable[..., tuple[str, ...]]
    normalize_component_dependencies: Callable[..., tuple[set[str], set[str]]]
    parse_component_value_overrides: Callable[..., dict[str, str]]
    payload_has_soperator_lifecycle: Callable[..., bool]
    print_component_edit_config_only_note: Callable[..., None]
    print_component_edit_next_steps: Callable[..., None]
    print_incomplete_wizard_no_write_warning: Callable[..., None]
    print_nfs_csi_app_dependency_adjustment: Callable[..., None]
    private_cluster_handoff_note: Callable[..., str]
    prompt_component_scope_selection: Callable[..., set[str]]
    prompt_infra_add_resource_names: Callable[..., list[ComponentAddTarget] | None]
    prune_mk8s_node_group_defaults_without_soperator: Callable[..., None]
    prune_redundant_app_chart_default_values: Callable[..., None]
    raise_if_soperator_production_service_layout_invalid: Callable[..., None]
    read_config_payload: Callable[..., dict[str, Any]]
    refresh_soperator_registration_fingerprints: Callable[..., None]
    remove_skipped_component_add_infra_rows: Callable[..., tuple[list[str], list[str]]]
    require_component_config_option: Callable[..., Path]
    require_generic_selection_excludes_soperator: Callable[..., None]
    require_vpc_networking_for_noninteractive: Callable[..., None]
    resolve_component_add_targets: Callable[..., list[ComponentAddTarget]]
    run_component_field_wizard: Callable[..., tuple[str, bool]]
    seed_infra_project_scope_defaults: Callable[..., None]
    seed_infra_shared_admin_ssh_public_key: Callable[..., None]
    selection_change_issues: Callable[..., list[str]]
    split_multi_value_tokens: Callable[..., list[str]]
    starter_component_payload: Callable[..., dict[str, Any]]
    target_aware_added_app_labels: Callable[..., list[str]]
    validate_component_sources_or_raise: Callable[..., None]
    validate_final_enabled_app_sources_or_raise: Callable[..., set[str]]
    validate_requested_app_chart_versions_or_raise: Callable[..., None]
    validate_tenant_project_ids_or_prompt: Callable[..., tuple[str, str]]
    with_infra_provider_groups: Callable[..., tuple[ComponentEntry, ...]]
    wizard_continue_phase: Callable[..., object]
    wizard_followup_required_field_issues: Callable[..., list[str]]
    write_runtime_payload_config: Callable[..., bool]
    wizard_back_requested: type[Exception]
    wizard_quit_requested: type[Exception]
    console: Console
    component_entries: Callable[[ComponentScope], tuple[ComponentEntry, ...]]
    provider_lookup: Callable[[], ProviderOptionLookup]
    materialize_compute_boot_disk_defaults: Callable[..., bool]


class ComponentAdditionWorkflow:
    def __init__(self, services: Callable[[], ComponentAdditionServices]) -> None:
        self._services = services

    def __call__(
        self,
        *,
        component_ids: list[str] | None = None,
        config_path: Path | None = None,
        no_interactive: bool = False,
        app_namespace_opt: list[str] | None = None,
        app_releasename_opt: list[str] | None = None,
        app_version_opt: list[str] | None = None,
        network_ids_opt: list[str] | None = None,
        subnet_ids_opt: list[str] | None = None,
        network_refs_opt: list[str] | None = None,
        subnet_refs_opt: list[str] | None = None,
        wireguard_operator_groups_opt: list[str] | None = None,
        validate_sources: bool = True,
        identity_assertions: Mapping[str, str | None] | None = None,
    ) -> None:
        """Add components through one shared wizard and configuration publication path."""
        services = self._services()
        try:
            services.require_generic_selection_excludes_soperator(
                component_ids,
                command="component add",
            )
            config_path = services.require_component_config_option(config_path)
            source_preimage = config_path.resolve().read_bytes()
            payload = services.read_config_payload(config_path.resolve())
            if identity_assertions:
                saved_identity = dict(
                    zip(
                        ("client_name", "tenant_id", "project_id", "region_id", "email"),
                        services.identity_values_from_payload(payload),
                        strict=True,
                    )
                )
                for field, supplied in identity_assertions.items():
                    if supplied is not None and supplied.strip() != saved_identity[field]:
                        option = "--" + field.replace("_", "-")
                        raise ValueError(
                            f"{option} conflicts with the existing config.yaml identity; "
                            "omit it or supply the saved value. No configuration was changed."
                        )
            ordinary_selection = services.payload_has_soperator_lifecycle(payload)
            _config, _paths = services.load_context_readonly(config_path)
            if not ordinary_selection:
                payload = services.load_config_payload(config_path.resolve())
            if validate_sources:
                services.validate_component_sources_or_raise(selected_app_ids=set())
            interactive_mode = not no_interactive
            client_name, tenant_id, project_id, region_id, email = (
                services.identity_values_from_payload(payload)
            )
            app_namespace_overrides = services.parse_component_value_overrides(
                raw_values=app_namespace_opt,
                option_name="--app-namespace",
            )
            app_releasename_overrides = services.parse_component_value_overrides(
                raw_values=app_releasename_opt,
                option_name="--app-releasename",
            )
            app_version_overrides = services.parse_component_value_overrides(
                raw_values=app_version_opt,
                option_name="--app-version",
            )
            provider_lookup = services.provider_lookup()
            provider_lookup.configure_vpc_identity(_paths)
            provider_scope_validated = False

            def _ensure_provider_scope_validated() -> None:
                nonlocal tenant_id, project_id, provider_scope_validated
                if provider_scope_validated:
                    return
                if interactive_mode:
                    services.console.print(
                        "[dim]Validating Nebius tenant/project scope before "
                        "provider-backed field prompts...[/dim]"
                    )
                tenant_id, project_id = services.validate_tenant_project_ids_or_prompt(
                    tenant_id=tenant_id,
                    project_id=project_id,
                    interactive=False,
                    provider_lookup=provider_lookup,
                )
                provider_scope_validated = True

            infra_entries = services.with_infra_provider_groups(services.component_entries("infra"))
            app_entries = tuple(
                entry
                for entry in services.component_entries("apps")
                if entry.id != _SOPERATOR_APP_ID
            )
            enabled_infra = services.enabled_ids_from_runtime_payload(
                payload=payload, entries=infra_entries
            )
            enabled_apps = services.enabled_ids_from_runtime_payload(
                payload=payload, entries=app_entries
            )
            initially_enabled_app_rows = (
                services.enabled_app_row_identities_after_single_target_bindings(payload)
            )
            existing_grafana_targets = frozenset(
                target for component, target in initially_enabled_app_rows if component == "grafana"
            )
            source_validated_app_ids: set[str] = set()

            raw_tokens = services.split_multi_value_tokens(component_ids)
            if not raw_tokens and interactive_mode:
                requested_infra: set[str] = set()
                requested_apps: set[str] = set()
                while True:
                    try:
                        requested_infra = services.prompt_component_scope_selection(
                            action="add",
                            scope="infra",
                            entries=infra_entries,
                            defaults=requested_infra,
                        )
                    except (services.wizard_back_requested, services.wizard_quit_requested):
                        services.console.print("No component changes applied.")
                        return
                    try:
                        requested_apps = services.prompt_component_scope_selection(
                            action="add",
                            scope="apps",
                            entries=app_entries,
                            defaults=requested_apps,
                        )
                    except services.wizard_back_requested:
                        continue
                    except services.wizard_quit_requested:
                        services.console.print("No component changes applied.")
                        return
                    app_target_issue = services.app_selection_without_cluster_target_issue(
                        selected_infra=set(enabled_infra) | requested_infra,
                        selected_apps=set(enabled_apps) | requested_apps,
                        infra_entries=infra_entries,
                    )
                    if app_target_issue:
                        services.console.print(
                            f"{warning_markup('Invalid app selection:')} {app_target_issue}"
                        )
                        continue
                    break
                add_targets = [
                    *(
                        ComponentAddTarget(
                            scope="infra",
                            component_id=component_id,
                            allocate_new_infra_instance_if_enabled=True,
                        )
                        for component_id in sorted(requested_infra)
                    ),
                    *(
                        ComponentAddTarget(scope="apps", component_id=component_id)
                        for component_id in sorted(requested_apps)
                    ),
                ]
            elif not raw_tokens and not interactive_mode:
                raise RuntimeError(
                    "Specify at least one component id, or omit --no-interactive to choose components interactively."
                )
            else:
                add_targets = services.resolve_component_add_targets(
                    tokens=raw_tokens,
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                )

            if not add_targets:
                services.console.print("No components selected for add.")
                return

            requested_infra_types = {
                target.component_id for target in add_targets if target.scope == "infra"
            }
            requested_apps_types = {
                target.component_id for target in add_targets if target.scope == "apps"
            }
            selected_infra_raw = set(enabled_infra) | requested_infra_types
            selected_apps_raw = set(enabled_apps) | requested_apps_types
            app_target_issue = services.app_selection_without_cluster_target_issue(
                selected_infra=selected_infra_raw,
                selected_apps=selected_apps_raw,
                infra_entries=infra_entries,
            )
            if app_target_issue:
                raise RuntimeError(app_target_issue)
            dependency_seed_payload = services.dependency_seed_payload(
                client_name=client_name,
                tenant_id=tenant_id,
                project_id=project_id,
                region_id=region_id,
                email=email,
                selected_infra=selected_infra_raw,
                selected_apps=selected_apps_raw,
                infra_entries=infra_entries,
                app_entries=app_entries,
                existing_payload=payload,
                merge_existing=True,
                app_version_overrides=app_version_overrides,
            )
            dependency_resolution_started = time.monotonic()
            app_chart_dependency_payload = dependency_seed_payload if requested_apps_types else None
            selected_infra, selected_apps = services.normalize_component_dependencies(
                selected_infra=selected_infra_raw,
                selected_apps=selected_apps_raw,
                infra_entries=infra_entries,
                app_entries=app_entries,
                payload_for_app_chart_deps=app_chart_dependency_payload,
            )
            dependency_resolution_elapsed = time.monotonic() - dependency_resolution_started
            if dependency_resolution_elapsed >= 1:
                services.console.print(
                    "[dim]App dependency resolution finished in "
                    f"{dependency_resolution_elapsed:.1f}s[/dim]"
                )

            auto_added_infra_types = (selected_infra - enabled_infra) - requested_infra_types
            auto_added_apps_types = (selected_apps - enabled_apps) - requested_apps_types
            apps_to_validate = (selected_apps - enabled_apps) | requested_apps_types
            if validate_sources and apps_to_validate:
                services.validate_component_sources_or_raise(
                    selected_app_ids=apps_to_validate,
                    include_infra=False,
                )
                source_validated_app_ids.update(apps_to_validate)
            add_targets.extend(
                ComponentAddTarget(scope="infra", component_id=component_id)
                for component_id in sorted(auto_added_infra_types)
            )
            add_targets.extend(
                ComponentAddTarget(scope="apps", component_id=component_id)
                for component_id in sorted(auto_added_apps_types)
            )

            confirmed_infra_resource_names: set[tuple[str, str]] = set()
            if interactive_mode:
                resolved_add_targets = services.prompt_infra_add_resource_names(
                    payload=payload,
                    add_targets=add_targets,
                    infra_entries=infra_entries,
                    confirmed_resource_names=confirmed_infra_resource_names,
                )
                if resolved_add_targets is None:
                    services.console.print("No component changes applied.")
                    return
                add_targets = resolved_add_targets

            if interactive_mode and not services.wizard_continue_phase(
                "Add selected components to config.yaml now?",
                default=True,
            ):
                services.console.print("No component changes applied.")
                return

            next_payload = copy.deepcopy(payload)
            _scope_rows(next_payload, scope="infra")
            _scope_rows(next_payload, scope="apps")

            added_infra_instances: list[str] = []
            added_apps_instances: list[str] = []
            added_apps_selectors: list[str] = []
            added_infra_labels: list[str] = []
            added_apps_labels: list[str] = []
            added_app_rows: list[dict[str, Any]] = []
            skipped_add_labels: list[str] = []
            infra_lookup = {entry.id: entry for entry in infra_entries}
            app_lookup = {entry.id: entry for entry in app_entries}
            for target in add_targets:
                entry = (
                    infra_lookup.get(target.component_id)
                    if target.scope == "infra"
                    else app_lookup.get(target.component_id)
                )
                if entry is None:
                    raise RuntimeError(
                        f"Component '{target.component_id}' is no longer available in the active catalog."
                    )
                existing_label = services.enabled_component_add_label(
                    payload=next_payload,
                    entry=entry,
                    requested_instance_id=target.requested_instance_id,
                    allow_unassigned_app_target=interactive_mode,
                )
                if (
                    existing_label
                    and target.scope == "infra"
                    and target.requested_instance_id is None
                    and target.allocate_new_infra_instance_if_enabled
                    and interactive_mode
                ):
                    existing_label = None
                if existing_label:
                    if existing_label not in skipped_add_labels:
                        skipped_add_labels.append(existing_label)
                    continue
                row = services.append_component_instance_row(
                    payload=next_payload,
                    entry=entry,
                    requested_instance_id=target.requested_instance_id,
                    allow_unassigned_app_target=interactive_mode,
                )
                instance_id = component_instance_id(row)
                if target.scope == "infra":
                    added_infra_instances.append(instance_id)
                    added_infra_labels.append(component_instance_label(entry.id, instance_id))
                else:
                    added_apps_instances.append(instance_id)
                    added_app_rows.append(row)
                    app_label = component_instance_label(entry.id, instance_id)
                    added_apps_selectors.append(app_label)
                    added_apps_labels.append(app_label)
            if not added_infra_instances and not added_apps_instances:
                services.console.print(f"Config up-to-date: {config_path.resolve()}")
                if skipped_add_labels:
                    services.console.print(
                        f"{warning_markup('Skipped already-enabled components:')} "
                        + ", ".join(skipped_add_labels)
                    )
                services.print_component_edit_config_only_note()
                services.print_component_edit_next_steps(config_path)
                return

            services.materialize_single_target_app_bindings(next_payload)
            services.raise_if_soperator_production_service_layout_invalid(next_payload)
            _ensure_provider_scope_validated()
            services.seed_infra_project_scope_defaults(
                payload=next_payload,
                infra_entries=infra_entries,
            )
            services.seed_infra_shared_admin_ssh_public_key(
                payload=next_payload,
                infra_entries=infra_entries,
            )
            materialize_shared_defaults(
                payload=next_payload,
                infra_entries=infra_entries,
                app_entries=app_entries,
            )
            services.apply_vpc_ref_overrides(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                network_refs=network_refs_opt,
                subnet_refs=subnet_refs_opt,
            )
            services.apply_vpc_id_overrides(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                network_ids=network_ids_opt,
                subnet_ids=subnet_ids_opt,
            )
            services.apply_wireguard_operator_groups(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                operator_groups=wireguard_operator_groups_opt,
            )
            wizard_completed = True
            if not interactive_mode:
                from .project_creation import seed_headless_mk8s_system_node_groups

                seed_headless_mk8s_system_node_groups(
                    next_payload,
                    infra_entries=infra_entries,
                    instance_ids=set(added_infra_instances),
                )
            services.materialize_singleton_provider_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_mk8s_image_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_vm_image_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_compute_boot_disk_defaults(
                next_payload,
                provider_lookup=provider_lookup,
            )
            from .wireguard_dependencies import materialize_wireguard_dependencies

            dependencies = materialize_wireguard_dependencies(
                next_payload, selected_instances=set(added_infra_instances)
            )
            from .tailscale_dependencies import materialize as materialize_tailscale

            dependencies += materialize_tailscale(
                next_payload, selected_instances=set(added_infra_instances)
            )
            for dependency in dependencies:
                added_infra_instances.append(dependency)
                added_infra_labels.append(f"mysterybox@{dependency}")
            normalize_mysterybox_eso_project_settings(next_payload)
            config_yaml_override = yaml.safe_dump(next_payload, sort_keys=False)
            wizard_added_eso_labels: tuple[str, ...] = ()
            if interactive_mode:
                skipped_components: set[tuple[ComponentScope, str, str]] = set()
                before_wizard_app_labels = set(services.enabled_app_instance_labels(next_payload))
                config_yaml_override, wizard_completed = services.run_component_field_wizard(
                    config_yaml=config_yaml_override,
                    selected_infra=set(added_infra_instances),
                    selected_apps=set(added_apps_selectors),
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                    provider_lookup=provider_lookup,
                    skipped_components=skipped_components,
                    prompt_app_version_before_app_config=True,
                    existing_grafana_targets=existing_grafana_targets,
                    new_mk8s_target_refs=frozenset(added_infra_instances),
                    confirmed_infra_resource_names=frozenset(confirmed_infra_resource_names),
                )
                parsed_override = yaml.safe_load(config_yaml_override) or {}
                if not isinstance(parsed_override, dict):
                    raise RuntimeError("Updated config payload must be a mapping")
                known_infra = {
                    component_instance_id(r)
                    for r in next_payload.get("infra", {}).get("components", [])
                }
                next_payload = parsed_override
                for new_row in next_payload.get("infra", {}).get("components", []):
                    identity = component_instance_id(new_row)
                    if component_type_id(new_row) == "mysterybox" and identity not in known_infra:
                        added_infra_instances.append(identity)
                        added_infra_labels.append(f"mysterybox@{identity}")
                wizard_added_eso_labels = services.new_enabled_app_instance_labels(
                    next_payload,
                    before_labels=before_wizard_app_labels,
                    app_ids=(EXTERNAL_SECRETS_APP_ID,),
                )
                for label in wizard_added_eso_labels:
                    if label not in added_apps_labels:
                        added_apps_labels.append(label)
                services.materialize_planned_vpc_binding_tokens(next_payload)
                skipped_infra_labels, skipped_infra_app_labels = (
                    services.remove_skipped_component_add_infra_rows(
                        payload=next_payload,
                        skipped_components=skipped_components,
                        added_infra_labels=added_infra_labels,
                        infra_entries=infra_entries,
                    )
                )
                if skipped_infra_labels:
                    skipped_infra_label_set = set(skipped_infra_labels)
                    skipped_infra_app_label_set = set(skipped_infra_app_labels)
                    services.console.print(
                        f"{warning_markup('Skipped newly added infra components:')} "
                        + ", ".join(skipped_infra_labels)
                    )
                    added_infra_labels = [
                        label
                        for label in added_infra_labels
                        if label not in skipped_infra_label_set
                    ]
                    added_infra_instances = [
                        component_instance_id(row)
                        for row in next_payload.get("infra", {}).get("components", [])
                        if isinstance(row, dict)
                        and component_instance_label(
                            component_type_id(row), component_instance_id(row)
                        )
                        in set(added_infra_labels)
                    ]
                    if skipped_infra_app_label_set:
                        added_apps_selectors = [
                            label
                            for label in added_apps_selectors
                            if label not in skipped_infra_app_label_set
                        ]
                        added_apps_labels = [
                            label
                            for label in added_apps_labels
                            if label not in skipped_infra_app_label_set
                        ]
                        added_app_rows = [
                            row
                            for row in added_app_rows
                            if component_instance_label(
                                component_type_id(row), component_instance_id(row)
                            )
                            not in skipped_infra_app_label_set
                        ]
                        added_apps_instances = [
                            component_instance_id(row) for row in added_app_rows
                        ]
                    if not added_infra_instances and not added_apps_selectors:
                        services.console.print("No component changes applied.")
                        return
                selected_infra = services.enabled_ids_from_runtime_payload(
                    payload=next_payload,
                    entries=infra_entries,
                )
                selected_apps = services.enabled_ids_from_runtime_payload(
                    payload=next_payload,
                    entries=app_entries,
                )

            from .grafana_install import initialize_selected_grafana

            if initialize_selected_grafana(next_payload, existing_targets=existing_grafana_targets):
                selected_apps = services.enabled_ids_from_runtime_payload(
                    payload=next_payload, entries=app_entries
                )

            from .wireguard_dependencies import materialize_wireguard_dependencies

            dependencies = materialize_wireguard_dependencies(
                next_payload, selected_instances=set(added_infra_instances)
            )
            from .tailscale_dependencies import materialize as materialize_tailscale

            dependencies += materialize_tailscale(
                next_payload, selected_instances=set(added_infra_instances)
            )
            for dependency in dependencies:
                added_infra_instances.append(dependency)
                added_infra_labels.append(f"mysterybox@{dependency}")
            normalize_mysterybox_eso_project_settings(next_payload)
            services.materialize_mk8s_image_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_vm_image_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_singleton_provider_defaults(
                payload=next_payload,
                selected_infra=set(added_infra_instances),
                infra_entries=infra_entries,
                provider_lookup=provider_lookup,
            )
            services.materialize_planned_vpc_binding_tokens(next_payload)
            services.materialize_compute_boot_disk_defaults(
                next_payload,
                provider_lookup=provider_lookup,
            )
            if not interactive_mode:
                services.require_vpc_networking_for_noninteractive(
                    payload=next_payload,
                    selected_infra=set(added_infra_instances),
                    infra_entries=infra_entries,
                    provider_lookup=provider_lookup,
                )
                reject_noninteractive_nat_addition(next_payload, added_infra_instances)
            gpu_app_selection = resolve_mk8s_gpu_app_selection(
                next_payload,
                selected_app_ids=selected_apps,
                app_entries=app_entries,
            )
            if gpu_app_selection.issues:
                raise RuntimeError(
                    "MK8s GPU app defaults are incomplete:\n  - "
                    + "\n  - ".join(gpu_app_selection.issues)
                )
            before_gpu_app_labels = set(services.enabled_app_instance_labels(next_payload))
            if gpu_app_selection.auto_enabled_app_ids:
                selected_apps = set(gpu_app_selection.selected_app_ids)
                (
                    identity_client_name,
                    identity_tenant_id,
                    identity_project_id,
                    identity_region_id,
                    identity_email,
                ) = services.identity_values_from_payload(next_payload)
                auto_enabled_seed = services.starter_component_payload(
                    client_name=identity_client_name,
                    tenant_id=identity_tenant_id,
                    project_id=identity_project_id,
                    region_id=identity_region_id,
                    email=identity_email,
                    selected_infra=selected_infra,
                    selected_apps=selected_apps,
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                )
                services.ensure_payload_contains_component_rows(
                    payload=next_payload,
                    seed_payload=auto_enabled_seed,
                )
                next_payload = services.filter_runtime_payload_for_selected_components(
                    payload=next_payload,
                    selected_infra=selected_infra,
                    selected_apps=selected_apps,
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                )
                services.console.print(
                    f"{warning_markup('Adjusted component selection:')} enabling "
                    + ", ".join(f"'apps:{item}'" for item in gpu_app_selection.auto_enabled_app_ids)
                    + " because the selected MK8s GPU configuration requires them."
                )
            before_gpu_app_instances = {
                component_instance_id(row)
                for row in next_payload.get("apps", {}).get("charts", [])
                if isinstance(row, dict)
            }
            if ensure_mk8s_gpu_app_rows(next_payload, app_entries=app_entries):
                selected_apps = services.enabled_ids_from_runtime_payload(
                    payload=next_payload,
                    entries=app_entries,
                )
                for row in next_payload.get("apps", {}).get("charts", []):
                    if not isinstance(row, dict):
                        continue
                    instance_id = component_instance_id(row)
                    if instance_id in before_gpu_app_instances:
                        continue
                    label = component_instance_label(component_type_id(row), instance_id)
                    if label not in added_apps_labels:
                        added_apps_labels.append(label)
            for label in services.new_enabled_app_instance_labels(
                next_payload,
                before_labels=before_gpu_app_labels,
                app_ids=gpu_app_selection.auto_enabled_app_ids,
            ):
                if "@" in label:
                    with suppress(ValueError):
                        added_apps_labels.remove(label.split("@", maxsplit=1)[0])
                if label not in added_apps_labels:
                    added_apps_labels.append(label)
            observability_selection = resolve_observability_app_selection(
                next_payload,
                selected_app_ids=selected_apps,
                app_entries=app_entries,
            )
            if observability_selection.issues:
                raise RuntimeError(
                    "Observability app defaults are incomplete:\n  - "
                    + "\n  - ".join(observability_selection.issues)
                )
            before_observability_app_labels = set(
                services.enabled_app_instance_labels(next_payload)
            )
            if observability_selection.auto_enabled_app_ids:
                selected_apps = set(observability_selection.selected_app_ids)
                (
                    identity_client_name,
                    identity_tenant_id,
                    identity_project_id,
                    identity_region_id,
                    identity_email,
                ) = services.identity_values_from_payload(next_payload)
                auto_enabled_seed = services.starter_component_payload(
                    client_name=identity_client_name,
                    tenant_id=identity_tenant_id,
                    project_id=identity_project_id,
                    region_id=identity_region_id,
                    email=identity_email,
                    selected_infra=selected_infra,
                    selected_apps=selected_apps,
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                )
                services.ensure_payload_contains_component_rows(
                    payload=next_payload,
                    seed_payload=auto_enabled_seed,
                )
                next_payload = services.filter_runtime_payload_for_selected_components(
                    payload=next_payload,
                    selected_infra=selected_infra,
                    selected_apps=selected_apps,
                    infra_entries=infra_entries,
                    app_entries=app_entries,
                )
                services.console.print(
                    f"{warning_markup('Adjusted component selection:')} enabling "
                    + ", ".join(
                        f"'apps:{item}'" for item in observability_selection.auto_enabled_app_ids
                    )
                    + " because the selected observability configuration requires them."
                )
            for label in services.new_enabled_app_instance_labels(
                next_payload,
                before_labels=before_observability_app_labels,
                app_ids=observability_selection.auto_enabled_app_ids,
            ):
                if "@" in label:
                    with suppress(ValueError):
                        added_apps_labels.remove(label.split("@", maxsplit=1)[0])
                if label not in added_apps_labels:
                    added_apps_labels.append(label)
            infra_renames = services.align_new_infra_instance_ids_with_resource_names(
                next_payload,
                selected_instance_ids=set(added_infra_instances),
            )
            if infra_renames:
                added_infra_instances = [
                    infra_renames.get(instance_id, instance_id)
                    for instance_id in added_infra_instances
                ]
                added_infra_labels = [
                    component_instance_label(component_type_id(row), component_instance_id(row))
                    for row in next_payload.get("infra", {}).get("components", [])
                    if isinstance(row, dict) and component_instance_id(row) in added_infra_instances
                ]
            services.materialize_single_target_app_bindings(next_payload)
            services.materialize_compute_boot_disk_defaults(
                next_payload,
                provider_lookup=provider_lookup,
            )
            normalize_mysterybox_eso_project_settings(next_payload)
            selected_apps, nfs_csi_app_labels = services.ensure_nfs_csi_app_dependency_selection(
                next_payload,
                selected_apps=selected_apps,
                app_entries=app_entries,
            )
            for label in nfs_csi_app_labels:
                if label not in added_apps_labels:
                    added_apps_labels.append(label)
            services.print_nfs_csi_app_dependency_adjustment(nfs_csi_app_labels)
            materialize_mk8s_gpu_app_values(next_payload)
            materialize_observability_infra_values(next_payload)
            services.prune_mk8s_node_group_defaults_without_soperator(
                next_payload,
                infra_entries=infra_entries,
            )
            services.refresh_soperator_registration_fingerprints(next_payload)

            add_required_field_issues = (
                services.wizard_followup_required_field_issues(
                    payload=next_payload,
                    infra_entries=infra_entries,
                )
                if interactive_mode and not wizard_completed
                else []
            )
            if add_required_field_issues:
                services.print_incomplete_wizard_no_write_warning(
                    issues=add_required_field_issues,
                    message="No config.yaml changes were written.",
                    preserved_path=config_path.resolve(),
                )
                raise typer.Exit(code=1)

            selection_issues = services.selection_change_issues(
                next_payload,
                include_app_chart_dependencies=bool(requested_apps_types),
            )
            if selection_issues:
                raise RuntimeError(
                    "Component add would leave config.yaml with unresolved dependencies:\n  - "
                    + "\n  - ".join(selection_issues)
                )
            services.prune_redundant_app_chart_default_values(
                payload=next_payload,
                app_entries=app_entries,
            )
            services.refresh_soperator_registration_fingerprints(next_payload)
            newly_enabled_app_identities = {
                (
                    component_type_id(row),
                    component_instance_id(row),
                )
                for row in services.dynamic_enabled_app_chart_rows(next_payload)
                if (
                    component_type_id(row),
                    component_instance_id(row),
                )
                not in initially_enabled_app_rows
            }
            newly_enabled_app_ids = {
                app_id for app_id, _instance_id in newly_enabled_app_identities
            }
            services.apply_app_release_overrides(
                payload=next_payload,
                selected_apps=newly_enabled_app_ids,
                selected_app_identities=newly_enabled_app_identities,
                namespace_overrides=app_namespace_overrides,
                release_name_overrides=app_releasename_overrides,
                version_overrides=app_version_overrides,
            )
            if validate_sources:
                final_app_ids_to_validate = services.enabled_app_ids_for_new_rows(
                    payload=next_payload,
                    previous_identities=initially_enabled_app_rows,
                )
                selected_apps = services.validate_final_enabled_app_sources_or_raise(
                    payload=next_payload,
                    app_entries=app_entries,
                    already_validated_app_ids=source_validated_app_ids,
                    candidate_app_ids=final_app_ids_to_validate,
                )
                requested_version_app_identities = {
                    identity
                    for identity in newly_enabled_app_identities
                    if identity[0] in set(app_version_overrides)
                }
                requested_version_app_identities.update(
                    services.app_chart_identities_with_non_catalog_versions(
                        payload=next_payload,
                        app_entries=app_entries,
                    )
                    & newly_enabled_app_identities
                )
                services.validate_requested_app_chart_versions_or_raise(
                    payload=next_payload,
                    candidate_app_identities=requested_version_app_identities,
                )

            wrote_config = services.write_runtime_payload_config(
                config_path.resolve(),
                next_payload,
                ordinary_apps_only=services.payload_has_soperator_lifecycle(payload),
                observability_target_refs=frozenset(
                    target for app_id, target in newly_enabled_app_identities if app_id == "grafana"
                ),
                expected_bytes=source_preimage
                if services.payload_has_soperator_lifecycle(payload)
                else None,
            )
            if wrote_config:
                services.console.print(f"Updated: {config_path.resolve()}")
            else:
                services.console.print(f"Config up-to-date: {config_path.resolve()}")
            if not interactive_mode and added_infra_labels:
                services.console.print("Added infra components: " + ", ".join(added_infra_labels))
            if added_apps_labels and (not interactive_mode or wizard_added_eso_labels):
                services.console.print(
                    "Added apps components: "
                    + ", ".join(
                        services.target_aware_added_app_labels(next_payload, added_apps_labels)
                    )
                )
            if skipped_add_labels:
                services.console.print(
                    f"{warning_markup('Skipped already-enabled components:')} "
                    + ", ".join(skipped_add_labels)
                )
            if services.active_chart_count(
                next_payload
            ) > 0 and services.config_uses_private_cluster_handoff(next_payload):
                services.console.print(
                    f"[yellow]NOTE:[/yellow] {services.private_cluster_handoff_note()}"
                )
            services.print_component_edit_config_only_note()
            services.print_component_edit_next_steps(config_path)
        except typer.Exit:
            raise
        except (KeyboardInterrupt, EOFError, typer.Abort):
            services.console.print("[yellow]Cancelled by user[/yellow].")
            raise typer.Exit(code=130) from None
        except Exception as exc:  # pragma: no cover - CLI surface
            services.exit_with_error(exc)
