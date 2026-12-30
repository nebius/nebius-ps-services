"""Private, profile-isolated regional inspection and network preparation adapter."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
from copy import deepcopy
from pathlib import Path

from . import pair_config
from .apply_approval import digest
from .deploy.operator_keys import read_private_file
from .deploy.recovery import WriterBusy
from .deploy.vm_ha_lifecycle import VMHAApplyLock, VMHAApplyLockBusy

ENV = "VPNGW_PAIR_CONTROL"


def network(request: dict) -> dict:
    if request["action"] == "network-inspect":
        return _network(request)
    path = Path(request["manifest"])
    inherited = os.fstat(request["lock_fd"])
    lock = (path.parent / ".pair.lock").stat()
    if (inherited.st_dev, inherited.st_ino) != (lock.st_dev, lock.st_ino):
        raise RuntimeError("Network preparation lost pair writer exclusion")
    manifest, configs = pair_config.load(path)
    config = configs[request["side"]]
    identity = (config["project_id"], config["gateway_group"]["name"])
    writer = VMHAApplyLock(project_id=identity[0], gateway_name=identity[1])
    try:
        writer.__enter__()
    except VMHAApplyLockBusy as error:
        raise WriterBusy() from error
    try:
        config_path = path.parent / manifest["deployments"][request["side"]]["config"]
        source = read_private_file(config_path)
        # Reload and derive every execution input only after acquiring exclusion.
        return _network(request, locked_identity=identity, source=source)
    finally:
        writer.__exit__(None, None, None)


def _network(
    request: dict, *, locked_identity: tuple[str, str] | None = None, source: bytes | None = None
) -> dict:
    from . import cli
    from .deploy import network_preparation as owner

    path = Path(request["manifest"])
    manifest, configs = pair_config.load(path)
    side = request["side"]
    config = configs[side]
    config_path = path.parent / manifest["deployments"][side]["config"]
    if locked_identity is not None and (
        (config["project_id"], config["gateway_group"]["name"]) != locked_identity
        or read_private_file(config_path) != source
    ):
        raise ValueError("Network configuration changed during writer acquisition")
    if (
        manifest["identity"] != request["identity"]
        or manifest["operator_profiles"][side] != request["profile"]
    ):
        raise ValueError("Pair network context changed")
    if request["profile"] is not None and (
        os.environ.get("NEBIUS_PROFILE") != request["profile"] or "NEBIUS_IAM_TOKEN" in os.environ
    ):
        raise ValueError("Pair network profile changed")
    if (
        hashlib.sha256(Path(os.environ["VPNGW_AGENT_WHEEL"]).read_bytes()).hexdigest()
        != request["artifact"]
    ):
        raise ValueError("Pair network artifact changed")
    group = config["gateway_group"]
    name, count, vm_spec, matrix = cli._validate_network_preparation_gateway_group(group)
    spec = cli.GatewayGroupSpec(
        additional_workload_project_ids=tuple(group.get("additional_workload_project_ids") or ()),
        name=name,
        instance_count=count,
        region=config["region_id"],
        external_ips=matrix,
        subnet=group.get("subnet") or {},
        vm_spec=vm_spec,
        network_id=group.get("network_id"),
    )
    manager = cli.VMManager(
        project_id=config["project_id"],
        region=config["region_id"],
        tenant_id=config["tenant_id"],
        region_id=config["region_id"],
        auth_token=cli._ensure_authentication(required=True, show_progress=False),
    )
    try:
        services = manager._get_client()
        if services is None:
            raise RuntimeError("Network inspection requires the configured SDK")
        if request["action"] == "network-inspect":
            return owner.inspect(
                manager,
                services,
                spec,
                configuration=digest(config),
                artifact=request["artifact"],
                profile=request["profile"],
            )
        if locked_identity is None or source is None:
            raise RuntimeError("Network execution requires regional writer exclusion")
        review = request["review"]
        if (
            review["profile"] != request["profile"]
            or review["plan"]["artifact_sha256"] != request["artifact"]
            or review["plan"]["project_id"] != config["project_id"]
            or review["plan"]["gateway_name"] != name
        ):
            raise ValueError("Network execution scope changed")
        # After a lost YAML-publication reply only exact assigned endpoints may differ.
        normalized = deepcopy(config)
        normalized["gateway_group"]["external_ips"] = request["before_endpoints"]
        if digest(normalized) != review["plan"]["configuration_sha256"]:
            raise ValueError("Network configuration changed after review")
        journal_root = path.parent / ".pair-network" / side / digest(review)
        endpoints_changed = group["external_ips"] != request["before_endpoints"]
        if endpoints_changed:
            from .deploy.provisioning_journal import ProvisioningJournal

            journal = ProvisioningJournal(config["project_id"], name, root=journal_root)
            retained = journal.snapshot()
            if (
                not retained
                or not retained["transaction"]
                or retained["transaction"]["phase"] != "complete"
                or retained["transaction"]["approval"] != request["approval"]
                or matrix != owner.verify(manager, services, review, retained["bindings"])
            ):
                raise ValueError("Network endpoints changed before execution")

        def guard():
            if (
                os.getppid() != request["parent"]
                or read_private_file(config_path) != source
                or hashlib.sha256(Path(os.environ["VPNGW_AGENT_WHEEL"]).read_bytes()).hexdigest()
                != request["artifact"]
            ):
                raise RuntimeError("Network source or artifact changed during execution")

        guard()
        result = owner.execute(
            manager,
            services,
            review,
            root=journal_root,
            approval=request["approval"],
            guard=guard,
            settle_only=request["action"] == "network-settle",
        )
        if request["action"] == "network-settle":
            return result
        addresses = result["addresses"]
        if endpoints_changed and matrix != addresses:
            raise ValueError("Network endpoint publication changed")
        if matrix != addresses:
            if read_private_file(config_path) != source:
                raise ValueError("Configuration changed during network preparation")
            snapshot = cli._read_regular_file_snapshot(config_path)
            if snapshot is None or snapshot[0] != source:
                raise ValueError("Configuration changed during network preparation")
            cli._update_external_ips_in_yaml(
                config_path,
                addresses,
                expected_fingerprint=snapshot[1],
                source_text=source.decode(),
            )
        return result
    finally:
        manager.close()


def main() -> None:
    from .deploy.network_preparation import NetworkDrift

    try:
        request = json.load(sys.stdin)
        if request.get("action") not in {"network-inspect", "network-execute", "network-settle"}:
            raise ValueError("Unsupported pair control operation")
        with contextlib.redirect_stdout(sys.stderr):
            result = network(request)
        print(json.dumps({"result": result}, sort_keys=True))
    except NetworkDrift:
        print(json.dumps({"error": "network-drift"}))
        raise SystemExit(2) from None
    except Exception as error:
        from .deploy.recovery import Invocation, advice

        # Raw SDK/parser errors may contain credential or config values.
        recovery = advice(Invocation("prep-network"), error)
        print(
            json.dumps(
                {
                    "error": "network-operation-failed",
                    "recovery": {
                        "reason_code": recovery.reason_code,
                        "cause_code": recovery.cause_code,
                    },
                }
            )
        )
        raise SystemExit(1) from None
