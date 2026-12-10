"""Node-group operations that change Terraform outside deploy."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any


def apply_saved_terraform_plan(
    cli: Any,
    config: Any,
    paths: Any,
    manifest: Mapping[str, Any],
    *,
    plan_prefix: str,
    mysterybox_env: Mapping[str, str] | None,
    validate_plan: Callable[[Mapping[str, Any]], None] | None = None,
    assert_authority: Callable[[], object] | None = None,
    apply: bool = True,
) -> str:
    """Plan to a private file and apply exactly that plan; return its digest.

    Used by operations that change Terraform outside deploy. Applying the saved
    plan is what lets the apply guard prove that a WireGuard gateway in the same
    project is left unchanged.
    """
    from .wireguard_commands import retained_gateway_env

    if assert_authority is not None:
        assert_authority()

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
        if validate_plan is not None:
            validate_plan(
                cli.terraform_show_json(
                    paths.infra_dir,
                    extra_env=runtime_env,
                    initialize=False,
                    quiet=True,
                    plan_file=plan_path,
                )
            )
        if not apply:
            if assert_authority is not None:
                assert_authority()
            return plan_sha256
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
        if assert_authority is not None:
            assert_authority()
            apply_kwargs["assert_authority"] = assert_authority
        cli._run_terraform_apply_with_status(config, paths, **apply_kwargs)
        if assert_authority is not None:
            assert_authority()
        return plan_sha256
    finally:
        with suppress(FileNotFoundError):
            plan_path.unlink()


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
