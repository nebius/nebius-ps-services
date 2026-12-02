"""Offline pair authoring; endpoints, tunnel identities and secrets are derived."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from rich.console import Console
from rich.table import Table

from . import pair_config
from .config_wizard import _base_candidate, _network_settings, _vm_settings
from .wizard_shared import CONTROL_HELP, Back, Prompter, WizardCancelled


def _profile(value: str) -> str:
    pair_config._profiles({"a": value or None, "b": None})
    return value


def run(
    console: Console,
    directory: Path,
    name: str,
    *,
    mode: str | None = None,
    profile_a: str | None = None,
    profile_b: str | None = None,
) -> dict:
    """Return the exact validated generation only after the combined review."""
    prompt = Prompter(console)
    console.print("Guided regional VPN pair configuration. " + CONTROL_HELP)
    console.print("Peer endpoints, ASNs, tunnels and inline PSKs are generated automatically.")
    shared = _base_candidate()
    configs: dict = {}
    profiles = {"a": profile_a, "b": profile_b}
    selected_mode = mode or "bgp"

    def defaults() -> None:
        nonlocal selected_mode
        console.rule("Shared deployment defaults")
        selected_mode = prompt.ask_choice(
            "Routing mode",
            ("bgp", "static"),
            default=selected_mode,
            help_text="One routing mode applies to both regions.",
        )
        shared["tenant_id"] = prompt.ask(
            "Shared tenant ID",
            default=str(shared.get("tenant_id", "")).replace("${TENANT_ID}", ""),
            help_text="Both regions inherit this tenant; each side can override it.",
        )
        profiles["default"] = (
            prompt.ask(
                "Shared CLI profile (optional)",
                default=profiles.get("default") or "",
                allow_empty=True,
                validator=_profile,
                help_text="Blank inherits current authentication. Each side can override it.",
            )
            or None
        )
        _vm_settings(shared, prompt)

    def side_phase(side: str) -> None:
        console.rule(f"Region {side.upper()}")
        config = deepcopy(configs.get(side, shared))
        config["tenant_id"] = shared["tenant_id"]
        if prompt.ask_bool(
            "Override shared deployment defaults",
            default=False,
            help_text="Customize tenant and VM/SSH settings for this region.",
        ):
            config["tenant_id"] = prompt.ask(
                "Tenant ID",
                default=config["tenant_id"],
                help_text="Tenant containing this region's project.",
            )
            _vm_settings(config, prompt)
        else:
            config["gateway_group"]["vm_spec"] = deepcopy(shared["gateway_group"]["vm_spec"])
        for key, label in (("project_id", "Project ID"), ("region_id", "Region ID")):
            old = str(config.get(key) or "")
            config[key] = prompt.ask(
                label,
                default="" if "${" in old else old,
                help_text=f"Exact {label.lower()} for region {side.upper()}.",
            )
        profiles[side] = (
            prompt.ask(
                "CLI profile (optional)",
                default=profiles[side] or profiles.get("default") or "",
                allow_empty=True,
                validator=_profile,
                help_text="Regional operator profile. Blank inherits current authentication.",
            )
            or None
        )
        topology = prompt.ask_choice(
            "Gateway topology",
            ("single", "ha"),
            default="ha"
            if (config["gateway_group"].get("vm_ha") or {}).get("enabled")
            else "single",
            help_text="single deploys one VM; ha explicitly enables two-member active/passive VM-HA.",
        )
        group = config["gateway_group"]
        group.update(
            name=f"{name}-{side}",
            region=config["region_id"],
            instance_count=2 if topology == "ha" else 1,
            vm_ha={"enabled": topology == "ha"},
        )
        if side not in configs:
            config["gateway"]["local_prefixes"] = [f"10.{10 if side == 'a' else 20}.0.0/16"]
            group["subnet"]["name"] = f"{name}-{side}-subnet"
        _network_settings(config, prompt)
        configs[side] = config

    phases = [defaults, lambda: side_phase("a"), lambda: side_phase("b")]
    index = 0
    while True:
        try:
            if index < len(phases):
                phases[index]()
                index += 1
                continue
            generation = pair_config.generation(
                name,
                configs["a"],
                configs["b"],
                mode=selected_mode,
                profile_a=profiles["a"],
                profile_b=profiles["b"],
            )
            table = Table(title="Pair configuration review")
            for column in (
                "Side",
                "Gateway",
                "Project / region",
                "Topology",
                "Workloads",
                "Destination",
            ):
                table.add_column(column)
            for side in pair_config.SIDES:
                config = generation["configs"][side]
                group = config["gateway_group"]
                table.add_row(
                    side.upper(),
                    group["name"],
                    config["project_id"] + " / " + config["region_id"],
                    "VM-HA (2 VMs)" if group["instance_count"] == 2 else "Single-VM",
                    ", ".join(config["gateway"]["local_prefixes"]),
                    str(directory / f"{side}.config.yaml"),
                )
            console.print(table)
            console.print(
                f"Routing: {selected_mode}; total VMs: "
                + str(
                    sum(
                        c["gateway_group"]["instance_count"] for c in generation["configs"].values()
                    )
                )
            )
            console.print(
                f"Manifest: {directory / pair_config.MANIFEST}; PSKs: generated inline (hidden)"
            )
            if not prompt.ask_bool(
                "Write both validated configurations",
                default=False,
                help_text="Confirm private files and recovery state in this directory.",
            ):
                raise WizardCancelled
            return generation
        except Back:
            index = max(0, index - 1)
        except ValueError as error:
            console.print(f"[red]{error}[/red]")
            index = min(index, len(phases) - 1)
