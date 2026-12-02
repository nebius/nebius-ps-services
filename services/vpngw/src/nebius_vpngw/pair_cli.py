"""Additive regional-pair commands; ordinary deployment owners do the work."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
from pathlib import Path

import typer
import yaml

from . import pair_apply, pair_config
from .config_loader import load_local_config
from .wizard_shared import WizardCancelled, WizardInterrupted

EXAMPLES = {
    ("pair",): (
        "nebius-vpngw pair create-config --name regional",
        "nebius-vpngw pair apply regional/pair.json",
        "nebius-vpngw pair status regional/pair.json",
    ),
    ("pair", "create-config"): ("nebius-vpngw pair create-config --name regional",),
    ("pair", "apply"): ("nebius-vpngw pair apply regional/pair.json",),
    ("pair", "status"): ("nebius-vpngw pair status regional/pair.json",),
}


def _examples(*path: str) -> str:
    return "Examples:\n\n" + "\n\n".join("  " + value for value in EXAMPLES[path])


app = typer.Typer(
    help=(
        "Create, deploy and inspect a reciprocal regional VPN pair.\n\n"
        "Creation writes a.config.yaml, b.config.yaml and the JSON manifest pair.json "
        "in ./NAME/ by default. Keep the directory and its private recovery files together. "
        "Pair apply and status take pair.json.\n\n"
        "After successful pair deployment, use apply, apply --repair or status with "
        "-c NAME/a.config.yaml (or b.config.yaml) to maintain one region, with separately "
        "selected authentication. Use pair apply for initial deployment and interrupted "
        "pair recovery. Overlapping local writers fail fast; standalone commands do not "
        "update saved pair intent."
    ),
    no_args_is_help=True,
    epilog=_examples("pair"),
)


def _run(manifest: dict, path: Path, side: str, command: str, *options: str) -> None:
    selected = path.parent / manifest["deployments"][side]["config"]
    typer.echo(f"Region {side}: {manifest['deployments'][side]['region']}")
    result = subprocess.run(
        [*pair_apply.command(), command, "--local-config-file", str(selected), *options],
        env=pair_apply.environment(manifest, side),
        timeout=1800,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"Regional {command} failed for side {side}")


def _observe_both(
    manifest: dict, path: Path, sides: list[str], command: str, *options: str
) -> None:
    failed = []
    for side in sides:
        try:
            _run(manifest, path, side, command, *options)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            failed.append(side)
            typer.echo(f"Region {side}: {command} unavailable; readiness unknown", err=True)
    if failed:
        raise typer.Exit(1)


@app.command("create-config", epilog=_examples("pair", "create-config"))
def create_config(
    directory: Path | None = typer.Argument(
        None, help="Private output directory (default: ./NAME/)"
    ),
    left: Path | None = typer.Option(
        None,
        exists=True,
        readable=True,
        help="Side A seed; requires --right",
    ),
    right: Path | None = typer.Option(
        None,
        exists=True,
        readable=True,
        help="Side B seed; requires --left",
    ),
    name: str = typer.Option(..., help="Pair name; gateway names become NAME-a and NAME-b"),
    mode: str | None = typer.Option(None, help="Connection routing: bgp (default) or static"),
    profile_a: str | None = typer.Option(None, help="Side A operator CLI profile"),
    profile_b: str | None = typer.Option(None, help="Side B operator CLI profile"),
    interactive: bool | None = typer.Option(
        None,
        "--interactive/--no-interactive",
        help="Force wizard or require two seed files",
    ),
) -> None:
    """Guide both regions offline, or generate deterministically from two seeds.

    Writes a.config.yaml and b.config.yaml plus the JSON manifest pair.json in
    ./NAME/ by default, or DIRECTORY when supplied. Keep the private recovery files.
    Pass pair.json to pair apply/status; the YAMLs describe the individual regions.

    Names, ASNs, tunnels and inline PSKs are automatic. Pair apply prepares endpoints.
    After successful pair deployment, use apply, apply --repair or status with
    -c NAME/a.config.yaml (or b.config.yaml) and separately selected regional authentication.
    These commands maintain only that region, including both local members for VM-HA.
    Use pair apply for initial deployment and interrupted pair recovery. Changing
    generated intent can invalidate pair apply/status; standalone commands do not update
    the manifest. Overlapping writers in the same local lock domain fail fast.
    """
    result: Path | None
    if (left is None) != (right is None):
        raise typer.BadParameter("Supply both --left and --right, or neither for the wizard")
    if left is not None and interactive:
        raise typer.BadParameter("Do not combine seed files with --interactive")
    try:
        pair_config.validate_name(name)
        if mode is not None and mode not in {"static", "bgp"}:
            raise ValueError("Pair mode must be static or bgp")
        directory = (directory or Path(name)).expanduser().absolute()
        if left is not None and right is not None:
            seeds = [
                load_local_config(path, allow_missing_placeholders=True, validate_schema=False)
                for path in (left, right)
            ]
            result = pair_config.create(
                directory,
                name,
                *seeds,
                mode=mode or "bgp",
                profile_a=profile_a,
                profile_b=profile_b,
            )
        else:
            result = pair_config.resume(
                directory, name, mode=mode, profile_a=profile_a, profile_b=profile_b
            )
            if result is None:
                if interactive is False or (
                    interactive is None and not (sys.stdin.isatty() and sys.stdout.isatty())
                ):
                    raise typer.BadParameter(
                        "Headless creation requires --left and --right; use --interactive for the wizard"
                    )
                from rich.console import Console

                from .pair_wizard import run

                generation = run(
                    Console(), directory, name, mode=mode, profile_a=profile_a, profile_b=profile_b
                )
                result = pair_config.publish(directory, generation)
    except WizardCancelled:
        typer.echo("Pair configuration cancelled; no configurations written.")
        return
    except WizardInterrupted:
        typer.echo("Input ended; pair configuration was not published.", err=True)
        raise typer.Exit(1) from None
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
        # Neither parser diagnostics nor unexpected seed values may expose PSKs.
        raise typer.BadParameter(
            "Pair inputs are not a valid configuration, or the output path is unsafe or changed. "
            "Check both seeds and use a new private directory for changed intent."
        ) from None
    typer.echo(f"Pair manifest: {result}")
    typer.echo(f"Next: nebius-vpngw pair apply {result}")


@app.command("apply", epilog=_examples("pair", "apply"))
def apply(
    manifest: Path = typer.Argument(
        ...,
        exists=True,
        readable=True,
        help="Generated pair.json JSON manifest referencing both YAMLs",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview both regional child plans without mutation"
    ),
    repair: bool = typer.Option(
        False,
        "--repair",
        help="Confirm full reconstruction on both retained regional gateway deployments",
    ),
    prepare_network: bool = typer.Option(
        False,
        "--prepare-network",
        help="Prepare both regional networks and bind reciprocal endpoints, then stop before deployment",
    ),
    approve_a: str | None = typer.Option(
        None, help="Exact side A approval digest from its current preview"
    ),
    approve_b: str | None = typer.Option(
        None, help="Exact side B approval digest from its current preview"
    ),
    timeout: int = typer.Option(
        1800, min=300, max=7200, help="Bound for the paired deployment, in seconds"
    ),
) -> None:
    """Preview, deploy or resume both regions through their ordinary apply owners.

    Reads pair.json and its two regional YAMLs. Network preparation resolves peer
    endpoints before deployment; --prepare-network stops after this preparation.
    Both regions prepare before owner unlock; both unlock before convergence waits.
    A failed invocation retains each child's original journal and exact approval.
    Use this command for initial deployment and interrupted pair recovery.
    Network writes and endpoint binding share the regional apply/repair writer locks.
    If another local writer is active, let it finish and retry this command.
    After a completed pair deployment, maintain one region using its unchanged YAML:
    apply -c NAME/a.config.yaml, apply --repair -c NAME/a.config.yaml or status -c NAME/a.config.yaml.
    """
    manifest = manifest.expanduser().absolute()
    if repair and (dry_run or prepare_network or approve_a is not None or approve_b is not None):
        raise typer.BadParameter(
            "--repair is a separate confirmed operation; do not combine it with dry-run, network preparation or disruption approval"
        )
    if prepare_network and (dry_run or approve_a is not None or approve_b is not None):
        raise typer.BadParameter("Network preparation is a separate resumable phase")
    if not dry_run and not repair:
        from . import pair_orchestration

        try:
            result = pair_orchestration.run(
                manifest,
                prepare_only=prepare_network,
                approvals={"a": approve_a, "b": approve_b},
                timeout=timeout,
            )
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            from .deploy.apply_diagnostics import DiagnosticFailure

            with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
                pair_orchestration.summary(manifest, {"phase": "stopped"})
            if isinstance(error, DiagnosticFailure):
                raise
            typer.echo("Pair apply stopped; resources and recovery state are retained.", err=True)
            typer.echo(f"Resume: nebius-vpngw pair apply {manifest}", err=True)
            raise typer.Exit(1) from None
        pair_orchestration.summary(manifest, result)
        return
    value, configs = pair_config.load(manifest)
    unresolved = any(
        "${" in tunnel["remote_public_ip"]
        for config in configs.values()
        for connection in config["connections"]
        for tunnel in connection["tunnels"]
    )
    if unresolved:
        if dry_run:
            typer.echo(
                json.dumps(
                    {
                        "phase": "network-preparation-required",
                        "deployments": value["deployments"],
                        "next": "pair apply MANIFEST",
                    },
                    sort_keys=True,
                )
            )
            return
        raise typer.BadParameter(
            "Prepare both networks first with pair apply MANIFEST --prepare-network"
        )
    pair_config.load(manifest, resolved=True)
    if dry_run:
        _observe_both(value, manifest, list(pair_config.SIDES), "apply", "--dry-run")
        return
    result = pair_apply.apply(
        manifest, approvals={"a": None, "b": None}, timeout=timeout, repair=repair
    )
    if result["phase"] == "cancelled":
        typer.echo("Repair cancelled; no gateway state was changed.")
        return
    typer.echo(
        json.dumps(
            {
                "phase": result["phase"],
                "regions": {
                    side: {"apply": child["result"], "readiness": child["readiness"]}
                    for side, child in result["children"].items()
                },
            },
            sort_keys=True,
        )
    )


@app.command("status", epilog=_examples("pair", "status"))
def status(
    manifest: Path = typer.Argument(
        ...,
        exists=True,
        readable=True,
        help="Generated pair.json JSON manifest referencing both YAMLs",
    ),
) -> None:
    """Report each deployment and connection through read-only regional status.

    Reads pair.json and validates both regional YAMLs against saved pair intent.
    Unresolved endpoints are reported without preparing them. After binding,
    ordinary status -c NAME/a.config.yaml inspects one region using its selected
    authentication rather than the profile saved in pair.json.
    """
    manifest = manifest.expanduser().absolute()
    value, configs = pair_config.load(manifest)
    resolved = []
    for side in pair_config.SIDES:
        if any(
            "${" in tunnel["remote_public_ip"]
            for connection in configs[side]["connections"]
            for tunnel in connection["tunnels"]
        ):
            typer.echo(f"Region {side}: endpoints not bound; connection readiness unknown")
        else:
            resolved.append(side)
    _observe_both(value, manifest, resolved, "status")
