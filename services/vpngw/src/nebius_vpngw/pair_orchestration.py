"""Two-command pair journey over exact regional preparation and deployment owners."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from contextlib import ExitStack
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import pair_apply, pair_config, pair_control
from .agent.vm_ha.store import atomic_write_json
from .apply_approval import digest
from .deploy.agent_artifact import _read as read_artifact
from .deploy.network_preparation import NetworkDrift
from .deploy.operator_keys import protected_directory, publish_new, read_private_file
from .deploy.recovery import RegionalFailure
from .deploy.replacement import metadata_only
from .deploy.vm_ha_lifecycle import VMHAApplyLock, VMHAApplyLockBusy

STATE_LIMIT = 16 * 1024 * 1024


def bind_endpoints(path: Path, manifest: dict) -> None:
    """Publish reciprocal endpoints while excluding both regional writers."""
    identities = sorted(
        (record["project"], record["gateway"], side)
        for side, record in manifest["deployments"].items()
    )
    with ExitStack() as writers:
        for project, gateway, side in identities:
            try:
                writers.enter_context(VMHAApplyLock(project_id=project, gateway_name=gateway))
            except VMHAApplyLockBusy as error:
                raise RegionalFailure(
                    side, {"recovery": {"reason_code": "deployment-writer-active"}}
                ) from error
        current, _ = pair_config.load(path)
        if current != manifest:
            raise ValueError("Pair manifest changed during writer acquisition")
        pair_config.bind_endpoints(path)


def _invoke(value: dict, path: Path, side: str, artifact: Path, *, request=None) -> dict:
    env = pair_apply.environment(value, side)
    env["VPNGW_AGENT_WHEEL"] = str(artifact)
    args = pair_apply.command()
    pass_fds: tuple[int, ...] = ()
    if request is not None:
        env[pair_control.ENV] = "1"
        if request.get("lock_fd") is not None:
            pass_fds = (request["lock_fd"],)
    else:
        args += [
            "apply",
            "--local-config-file",
            str(path.parent / value["deployments"][side]["config"]),
            "--dry-run",
            "--output-format",
            "json",
        ]
    completed = subprocess.run(
        args,
        env=env,
        input=json.dumps(request) if request else "",
        capture_output=True,
        text=True,
        timeout=1800,
        pass_fds=pass_fds,
    )
    try:
        result = json.loads(completed.stdout)
        if not isinstance(result, dict):
            raise ValueError
        metadata_only(result)
    except (ValueError, TypeError):
        raise RuntimeError(
            f"Region {side.upper()} returned no valid structured plan; rerun pair apply"
        ) from None
    if result.get("error") == "network-drift":
        raise NetworkDrift("Network predecessors changed")
    if completed.returncode:
        raise RegionalFailure(side, result)
    return result["result"] if request else result


def _network(value, configs, path, side, artifact, action, lock_fd=None, record=None):
    request = {
        "action": action,
        "manifest": str(path),
        "side": side,
        "identity": value["identity"],
        "profile": value["operator_profiles"][side],
        "artifact": hashlib.sha256(read_artifact(artifact)).hexdigest(),
        "lock_fd": lock_fd,
        "parent": os.getpid(),
    }
    if record is not None:
        request.update(
            review=record["review"],
            approval=record["approval"],
            before_endpoints=record["before_endpoints"],
        )
    return _invoke(value, path, side, artifact, request=request)


def deployment_plans(value: dict, path: Path, artifact: Path) -> dict:
    result = {}
    _, configs = pair_config.load(path, resolved=True)
    for side in pair_config.SIDES:
        report = _invoke(value, path, side, artifact)
        review = report.get("review")
        if not isinstance(review, dict) or review.get("planner") not in {
            "ordinary-command",
            "ha-convergence",
        }:
            raise RuntimeError(f"Region {side.upper()} has no structured deployment review")
        if review.get("digest") != report.get("approval"):
            raise RuntimeError("Regional approval differs from its structured review")
        if review.get("digest") is None and report.get("outcome") != "unchanged":
            raise RuntimeError(
                f"Region {side.upper()} has no approved effects or verified unchanged plan"
            )
        config = configs[side]
        vm = config["gateway_group"]["vm_spec"]
        review["resources"] = {
            "platform": vm.get("platform"),
            "preset": vm.get("preset"),
            "disk_gb": vm.get("disk_gb"),
            "local_prefixes": config["gateway"]["local_prefixes"],
            "remote_prefixes": config["connections"][0]["remote_prefixes"],
        }
        result[side] = review
    return result


def _same_authority(prior: dict, current: dict) -> bool:
    return bool(prior) and all(
        review["digest"] is None
        or all(prior.get(side, {}).get(key) == review[key] for key in ("planner", "kind", "digest"))
        for side, review in current.items()
    )


def review_table(value: dict, plans: dict, *, network: bool) -> None:
    table = Table(title="Network preparation review" if network else "Regional deployment review")
    for column in ("Side", "Gateway / region", "Resources and effects"):
        table.add_column(column)
    for side in pair_config.SIDES:
        record = value["deployments"][side]
        review = plans[side]
        if network:
            from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]

            from .deploy.provisioning_plan import Request

            effects = [
                "Network(s): "
                + ", ".join(
                    identifier
                    for identifier, observed in review["plan"]["observed"].items()
                    if observed["kind"] == "network"
                )
            ]
            for frozen in review["plan"]["requests"]:
                recipe = Request.parse(frozen)
                effects.append(
                    recipe.type
                    + " "
                    + json.dumps(MessageToDict(recipe.template().__pb2_message__), sort_keys=True)
                )
            effects += [
                f"Endpoint {e['member']}: {e['allocation']} ({e['address'] or 'automatic address'})"
                for e in review["endpoints"]
            ]
        elif review["planner"] == "ordinary-command":
            effects = [
                f"{e['action']} {e['key']} via {e['owner']} ({', '.join(e['targets'])})"
                for e in review["plan"].get("effects", [])
            ]
            if review["kind"] == "settlement":
                effects = [
                    "Settle submitted predecessor operations and retire obsolete pending intent"
                ]
        else:
            ha = review["plan"]
            effects = list((ha.get("approval") or {}).get("effects", []))
            if ha.get("impact"):
                effects.append(ha["impact"]["summary"])
        if not network and review.get("resources"):
            resources = review["resources"]
            effects.insert(
                0,
                f"{resources['platform']} / {resources['preset']}; disk {resources['disk_gb']} GB per VM",
            )
            effects.append(
                "Workload routes: "
                + ", ".join(resources["local_prefixes"])
                + " <-> "
                + ", ".join(resources["remote_prefixes"])
            )
        table.add_row(
            side.upper(),
            record["gateway"] + " / " + record["region"],
            f"{record['members']} VM(s)\n" + "\n".join(effects or ["Verify unchanged deployment"]),
        )
    Console().print(table)


def _confirm(label: str) -> bool:
    try:
        return typer.confirm(label, default=False)
    except (typer.Abort, EOFError, KeyboardInterrupt):
        return False


def run(path: Path, *, prepare_only=False, approvals=None, timeout=1800) -> dict:
    approvals = approvals or {"a": None, "b": None}
    with pair_apply.writer(path) as lock_fd:
        value, configs = pair_config.load(path)
        selected = pair_apply.artifact()
        artifact_bytes = read_artifact(selected)
        artifact_hash = hashlib.sha256(artifact_bytes).hexdigest()
        pinned = path.parent / ".pair-artifacts" / artifact_hash / selected.name
        protected_directory(pinned.parent)
        try:
            pinned_bytes = read_artifact(pinned)
        except FileNotFoundError:
            publish_new(pinned, artifact_bytes)
            pinned_bytes = read_artifact(pinned)
        if hashlib.sha256(pinned_bytes).hexdigest() != artifact_hash:
            raise RuntimeError("Pair artifact changed while being pinned")
        identity = {
            "pair": value["identity"],
            "profiles": value["operator_profiles"],
            "artifact": artifact_hash,
        }
        state_path = path.parent / ".pair-orchestration.json"
        raw = read_private_file(state_path, required=False, max_bytes=STATE_LIMIT)
        saved = json.loads(raw) if raw else None
        was_deploying = bool(saved and saved.get("deployment_pending"))
        state: dict = (
            saved
            if saved and saved["identity"] == identity
            else {
                "schema": "nebius-vpngw.pair-orchestration.v1",
                "identity": identity,
                "phase": "network",
                "network": {},
                "deployment": {},
            }
        )
        if saved and saved["identity"] != identity and saved["phase"] != "complete":
            raise RuntimeError("Pending pair requires its original package artifact and profiles")

        def save():
            metadata_only(state)
            serialized = json.dumps(state, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
            if len(serialized.encode()) > STATE_LIMIT:
                raise ValueError("Pair review exceeds the private recovery record size limit")
            atomic_write_json(state_path, state)

        # Reconcile a lost network reply through its original journal before new planning.
        for side, record in state["network"].items():
            if not record["complete"]:
                try:
                    _network(value, configs, path, side, pinned, "network-execute", lock_fd, record)
                    record["complete"] = True
                    save()
                except NetworkDrift:
                    record["settled"] = True
                    save()
        for _ in range(3):
            value, configs = pair_config.load(path)
            plans = {
                side: _network(value, configs, path, side, pinned, "network-inspect")
                for side in pair_config.SIDES
            }
            review_table(value, plans, network=True)
            changes = any(p["plan"]["requests"] for p in plans.values())
            if changes and not _confirm("Prepare the reviewed networking in both regions?"):
                return {"phase": "cancelled", "at": "network"}
            state["phase"] = "network"
            state["network"] = {
                side: {
                    "review": plans[side],
                    "approval": digest(plans[side]),
                    "complete": False,
                    "before_endpoints": configs[side]["gateway_group"]["external_ips"],
                }
                for side in pair_config.SIDES
            }
            save()
            try:
                for side in pair_config.SIDES:
                    _network(
                        value,
                        configs,
                        path,
                        side,
                        pinned,
                        "network-execute",
                        lock_fd,
                        state["network"][side],
                    )
                    state["network"][side]["complete"] = True
                    save()
            except NetworkDrift:
                continue
            break
        else:
            raise RuntimeError("Networking kept changing during review; rerun pair apply")
        bind_endpoints(path, value)
        state["phase"] = "network-ready"
        save()
        if prepare_only:
            return {"phase": "network-ready"}
        for _ in range(3):
            plans = deployment_plans(value, path, pinned)
            review_table(value, plans, network=False)
            prior = state["deployment"]
            _, current_configs = pair_config.load(path, resolved=True)
            configuration_binding = {
                side: digest(config) for side, config in current_configs.items()
            }
            exact_resume = (
                _same_authority(prior, plans)
                and was_deploying
                and state.get("deployment_configurations") == configuration_binding
            )
            typed = {
                side: (
                    {k: review[k] for k in ("planner", "kind", "digest")}
                    if review["digest"]
                    else None
                )
                for side, review in plans.items()
            }
            explicit = any(approvals.values())
            if explicit and any(
                approvals.get(side) != plans[side]["digest"] for side in pair_config.SIDES
            ):
                raise ValueError(
                    "Supplied regional approval differs from the current reviewed plan"
                )
            if (
                any(typed.values())
                and not exact_resume
                and not explicit
                and not _confirm("Deploy both exact reviewed regional plans?")
            ):
                return {"phase": "cancelled", "at": "deployment"}
            state.update(
                phase="deploying",
                deployment=plans,
                deployment_configurations=configuration_binding,
                deployment_pending=True,
            )
            save()
            try:
                result = pair_apply.apply(
                    path,
                    approvals=typed,
                    timeout=timeout,
                    lock_fd=lock_fd,
                    selected_artifact=pinned,
                )
            except RegionalFailure as failure:
                try:
                    fresh = deployment_plans(value, path, pinned)
                    same_authority = _same_authority(plans, fresh)
                except Exception:
                    # Reinspection may justify a new review only when it succeeds.
                    # Preserve the known child failure when observation is unavailable.
                    raise failure from None
                if same_authority:
                    raise
                approvals = {"a": None, "b": None}
                continue
            state["phase"] = "complete"
            state["deployment_pending"] = False
            save()
            return result
        raise RuntimeError(
            "Deployment effects kept changing; rerun pair apply to review current plans"
        )


def summary(path: Path, result: dict) -> None:
    value, _ = pair_config.load(path)
    table = Table(title="Pair result")
    for column in (
        "Side",
        "Gateway",
        "Region",
        "Topology",
        "Tunnel / routing readiness",
        "Configuration",
    ):
        table.add_column(column)
    for side, record in value["deployments"].items():
        child = result.get("children", {}).get(side, {})
        readiness = child.get("readiness", {}).get("connection", "not verified")
        table.add_row(
            side.upper(),
            record["gateway"],
            record["region"],
            "VM-HA" if record["members"] == 2 else "Single-VM",
            readiness,
            str(path.parent / record["config"]),
        )
    Console().print(table)
    typer.echo("Workload traffic: not tested.")
    if result["phase"] != "complete":
        typer.echo(f"Phase: {result['phase']}. Resume: nebius-vpngw pair apply {path}")
