"""Isolated bounded cloud/SSH readers with projected and redacted NDJSON output."""

from __future__ import annotations

import contextlib
import hashlib
import ipaddress
import json
import logging
import os
import re
import stat
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from functools import partial
from pathlib import Path
from typing import Any

import yaml

from .diagnostics import CollectionFailure, clean_progress, failure
from .probe import read_regular
from .projection import MAX_BYTES, project, safe_identifier
from .redaction import redact_text

_STAGE = "discovery"
_ATTEMPTED = False


def progress(stage: str, state: str = "started") -> None:
    global _STAGE
    _STAGE = stage
    print(json.dumps({"kind": "progress", "stage": stage, "state": state}), flush=True)


def guest_failure_code(stderr: bytes, began: bool) -> str:
    detail = stderr.decode("utf-8", errors="replace").lower()
    if not began:
        if "python3" in detail and any(
            marker in detail for marker in ("not found", "no such file")
        ):
            return "python-unavailable"
        if "sudo" in detail:
            return "sudo-denied"
    return "probe-failed"


def scope(
    path: Path,
    project_id: str | None = None,
    region: str | None = None,
    *,
    raw: bytes | None = None,
) -> dict[str, Any]:
    try:
        config = yaml.safe_load(read_regular(path) if raw is None else raw)
    except yaml.YAMLError:
        raise ValueError("invalid-data") from None
    if not isinstance(config, dict) or not isinstance(config.get("gateway_group"), dict):
        raise ValueError("invalid-data")
    group = config["gateway_group"]

    def expand(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        return re.sub(
            r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}",
            lambda match: os.environ.get(match[1], match[0]),
            value,
        )

    for key in ("tenant_id", "project_id", "region_id"):
        if key in config:
            config[key] = expand(config[key])
    for key in ("name", "region"):
        if key in group:
            group[key] = expand(group[key])
    count_value = expand(group.get("instance_count"))
    if isinstance(count_value, str) and count_value.isdecimal():
        group["instance_count"] = int(count_value)
    if isinstance(group.get("external_ips"), list):
        group["external_ips"] = [
            [expand(address) for address in row] if isinstance(row, list) else row
            for row in group["external_ips"]
        ]
    vm = group.get("vm_spec")
    if isinstance(vm, dict):
        for key in (
            "ssh_username",
            "ssh_public_key",
            "ssh_public_key_path",
            "ssh_private_key_path",
        ):
            if key in vm:
                vm[key] = expand(vm[key])
    ha = group.get("vm_ha")
    if isinstance(ha, dict) and "cluster_id" in ha:
        ha["cluster_id"] = expand(ha["cluster_id"])
    count = group.get("instance_count")
    if type(count) is not int or not 1 <= count <= 10 or not safe_identifier(group.get("name")):
        raise ValueError("invalid-data")
    # Avoid path traversal in scoped local state, without expanding secret placeholders.
    for value in (group["name"], project_id or config.get("project_id", "")):
        if not safe_identifier(value) or any(part in value for part in ("/", "..", ":")):
            raise ValueError("invalid-data")
    config["project_id"] = project_id or config.get("project_id")
    group["region"] = region or group.get("region") or config.get("region_id")
    return config


def emit(name: str, value: Any, outcome: str = "ok") -> None:
    omissions = [0]
    limits = [0]
    data = project(value, omitted=omissions, limited=limits)
    if outcome == "ok" and limits[0]:
        outcome = "source-limit"
    elif outcome == "ok" and value and not data and omissions[0]:
        outcome = "partial"
    print(
        json.dumps(
            {
                "probe": name,
                "data": data,
                "outcome": outcome,
                "observed_at": time.time(),
                "omitted_fields": omissions[0],
                "truncated_fields": limits[0],
            }
        ),
        flush=True,
    )


def selected_artifact() -> None:
    """Inspect exact provenance inside the parent's cancellable probe budget."""
    from packaging.utils import parse_wheel_filename

    from ..deploy.ssh_push import SSHPush

    progress("artifact")
    wheel, source = SSHPush().select_vm_ha_agent_wheel()
    _name, version, _build, _tags = parse_wheel_filename(wheel.name)
    descriptor = os.open(wheel, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > 128 * MAX_BYTES:
            raise CollectionFailure("source-limit")
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            while chunk := stream.read(65536):
                digest.update(chunk)
        after = os.fstat(descriptor)
        changed = (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size)
        emit(
            "selected-artifact",
            {
                "artifact_sha256": digest.hexdigest(),
                "version": str(version),
                "source_kind": source,
            },
            "changed" if changed else "ok",
        )
        progress("artifact", "completed")
    finally:
        os.close(descriptor)


def cloud(
    config: dict[str, Any],
    operations: list[str] | None = None,
    resources: dict[str, Any] | None = None,
) -> None:
    from google.protobuf.json_format import MessageToDict  # type: ignore[import-untyped]
    from nebius.api.nebius.common.v1 import GetByNameRequest, GetOperationRequest
    from nebius.api.nebius.compute.v1 import InstanceServiceClient
    from nebius.api.nebius.vpc.v1 import (
        AllocationServiceClient,
        GetAllocationRequest,
        GetSecurityGroupRequest,
        ListRoutesRequest,
        ListSecurityRulesRequest,
        RouteServiceClient,
        SecurityGroupServiceClient,
        SecurityRuleServiceClient,
    )

    from ..deploy.security_groups import capture
    from ..deploy.vm_ha_cloud import read_vm_ha_cloud, vm_ha_observation_budget
    from ..nebius.errors import nebius_request_error_code_is
    from ..nebius.policy import ReadPolicy
    from ..nebius.vpc import Scope, get_network, get_route_table, get_subnet
    from ..nebius_auth import build_operator_sdk_client

    deadline = time.monotonic() + 27
    sdk = build_operator_sdk_client(explicit_token=os.environ.get("NEBIUS_IAM_TOKEN"))
    seen: set[tuple[str, str]] = set()
    probe_counts: dict[str, int] = {}

    def next_probe(kind: str) -> str:
        index = probe_counts.get(kind, 0)
        probe_counts[kind] = index + 1
        return f"cloud/{kind}/{index}"

    def request_timeout(seconds: float) -> Callable[[], float]:
        request_deadline = min(deadline, time.monotonic() + seconds)
        return lambda: request_deadline - time.monotonic()

    def read(service: Any, method: str, request: Any, *, seconds: float = 27) -> Any:
        return read_vm_ha_cloud(
            lambda kwargs: getattr(service, method)(request, **kwargs).wait(),
            timeout_provider=request_timeout(seconds),
        )

    # The VPC single-object reads go through the nebius package with the same
    # per-read deadline and retry runner as read(); ``.wait()`` runs inside it.
    vpc_policy = ReadPolicy(
        runner=lambda call: read_vm_ha_cloud(call, timeout_provider=request_timeout(27))
    )
    vpc_readers: dict[str, Callable[[str], Any]] = {
        "subnet": lambda identifier: get_subnet(sdk, subnet_id=identifier, policy=vpc_policy),
        "route-table": lambda identifier: get_route_table(
            sdk, route_table_id=identifier, policy=vpc_policy
        ),
        "network": lambda identifier: get_network(sdk, network_id=identifier, policy=vpc_policy),
    }

    def export(name: str, value: Any) -> dict[str, Any]:
        raw = MessageToDict(value.__pb2_message__, preserving_proto_field_name=True)
        if name.startswith("cloud/allocation/"):
            status = raw.get("status", {})
            details = status.pop("details", {})
            status["allocation_details"] = {
                key: details[key]
                for key in ("allocated_cidr", "pool_id", "subnet_id")
                if key in details
            }
        emit(name, raw)
        return raw

    def fetch_related(
        kind: str, identifier: str, fetch: Callable[[], Any]
    ) -> tuple[str, Any, bool] | None:
        """Read one object by id, once, without emitting it.

        Returns ``(probe, object, other_project)``; ``object`` is ``None`` for
        any failure. ``other_project`` is true when the cloud returned the
        exact object with another parent project, or denied reading it
        (``PERMISSION_DENIED``): an identity that can read the gateway project
        can read every subnet there, so a denied subnet belongs to another
        project. ``None`` when the id is empty or was already read.
        """
        if not identifier or (kind, identifier) in seen:
            return None
        seen.add((kind, identifier))
        probe = "cloud/" + kind + "/" + str(len(seen))
        try:
            result = fetch()
        except Exception as error:
            return probe, None, nebius_request_error_code_is(error, "PERMISSION_DENIED")
        try:
            if result.metadata.id != identifier:
                return probe, None, False
            if not Scope(config["project_id"]).owns(result):
                return probe, None, True
        except Exception:
            return probe, None, False
        return probe, result, False

    def emit_related(fetched: tuple[str, Any, bool] | None, outcome: str = "unavailable") -> Any:
        """Export a fetched object; a failed read is ``outcome`` evidence with no data."""
        if fetched is None:
            return None
        probe, result, _ = fetched
        if result is not None:
            try:
                export(probe, result)
                return result
            except Exception:
                pass
        emit(probe, {}, outcome)
        return None

    def export_related(kind: str, identifier: str, fetch: Callable[[], Any]) -> Any:
        """Export one object by id, once; any failure is the same ``unavailable`` evidence."""
        return emit_related(fetch_related(kind, identifier, fetch))

    def related(kind: str, identifier: str, service: Any, request_type: Any) -> Any:
        return export_related(
            kind, identifier, lambda: read(service(sdk), "get", request_type(id=identifier))
        )

    def related_vpc(kind: str, identifier: str) -> Any:
        return export_related(kind, identifier, lambda: vpc_readers[kind](identifier))

    try:
        instances = []
        group = config["gateway_group"]
        for index in range(group["instance_count"]):
            name = f"{group['name']}-{index}"
            try:
                instance = read(
                    InstanceServiceClient(sdk),
                    "get_by_name",
                    GetByNameRequest(parent_id=config["project_id"], name=name),
                    seconds=5,
                )
                if (
                    instance.metadata.parent_id != config["project_id"]
                    or instance.metadata.name != name
                ):
                    raise ValueError("invalid-data")
                export(f"cloud/instance/{index}", instance)
                addresses = [
                    nic.public_ip_address.address
                    for nic in instance.status.network_interfaces
                    if nic.public_ip_address.address
                ]
                if addresses:
                    emit(
                        f"target/{index}",
                        {"hostname": name, "address": str(ipaddress.ip_interface(addresses[0]).ip)},
                    )
                instances.append((index, instance))
            except Exception:
                emit(f"cloud/instance/{index}", {}, "unavailable")
        recorded = resources or {}
        related(
            "allocation",
            recorded.get("allocation_id", ""),
            AllocationServiceClient,
            GetAllocationRequest,
        )
        for index, target in enumerate(recorded.get("route_targets", [])[:32]):
            # REQ-048: the gateway-owned table's subnet list proves the target,
            # as the VM-HA controller's verify_target does. A workload subnet
            # of another project is never exported; once its gateway-owned
            # table lists it, that is by design (``not-applicable``), not a
            # failed read, and the routes of its table are exported. Both
            # objects are read before either is emitted, so the subnet's
            # evidence keeps its place ahead of the table's.
            subnet_id = target["workload_subnet_id"]
            table_id = target["route_table_id"]
            fetched_subnet = fetch_related(
                "subnet", subnet_id, partial(vpc_readers["subnet"], subnet_id)
            )
            fetched_table = fetch_related(
                "route-table", table_id, partial(vpc_readers["route-table"], table_id)
            )
            listed = (
                fetched_table is not None
                and fetched_table[1] is not None
                and fetched_table[1].metadata.parent_id == config["project_id"]
                and fetched_table[1].spec.network_id == target["network_id"]
                and subnet_id in fetched_table[1].status.assignment.subnets
            )
            other_project = fetched_subnet is not None and fetched_subnet[2]
            subnet = emit_related(
                fetched_subnet, "not-applicable" if other_project and listed else "unavailable"
            )
            table = emit_related(fetched_table)
            if table is None:
                continue
            if (
                table.metadata.parent_id != config["project_id"]
                or table.spec.network_id != target["network_id"]
                or (subnet is not None and subnet.spec.network_id != target["network_id"])
            ):
                emit(f"cloud/workload-routes/{index}", {}, "invalid-data")
                continue
            if target["workload_subnet_id"] not in table.status.assignment.subnets:
                changed = {"route_table_id": target["route_table_id"]}
                if subnet is not None:
                    changed["observed_route_table_id"] = (
                        subnet.status.route_table.id or subnet.spec.route_table_id
                    )
                emit(f"cloud/workload-routes/{index}", changed, "changed")
                continue
            try:
                page = read(
                    RouteServiceClient(sdk),
                    "list",
                    ListRoutesRequest(parent_id=target["route_table_id"], page_size=1000),
                )
                export(f"cloud/workload-routes/{index}", page)
                if page.next_page_token:
                    emit(next_probe("routes-limit"), {}, "source-limit")
            except Exception:
                emit(f"cloud/workload-routes/{index}", {}, "unavailable")
        for index, identifier in enumerate((operations or [])[:16]):
            observed = False
            for service in (InstanceServiceClient, AllocationServiceClient):
                try:
                    operation = read(
                        service(sdk).operation_service(), "get", GetOperationRequest(id=identifier)
                    )
                    if operation.id != identifier:
                        raise ValueError("invalid-data")
                    status = operation.status()
                    emit(
                        f"cloud/operation/{index}",
                        {
                            "operation_id": identifier,
                            "done": operation.done(),
                            "failure_code": status.code.value[0] if status else None,
                        },
                    )
                    observed = True
                    break
                except Exception:
                    pass
            if not observed:
                emit(f"cloud/operation/{index}", {"operation_id": identifier}, "unavailable")
        for index, instance in instances:
            try:
                for nic in instance.spec.network_interfaces:
                    subnet = related_vpc("subnet", nic.subnet_id)
                    if subnet:
                        related_vpc("network", subnet.spec.network_id)
                        table = subnet.status.route_table.id or subnet.spec.route_table_id
                        if table:
                            probe_name = next_probe("routes")
                            try:
                                page = read(
                                    RouteServiceClient(sdk),
                                    "list",
                                    ListRoutesRequest(parent_id=table, page_size=1000),
                                )
                                export(probe_name, page)
                                if page.next_page_token:
                                    emit(next_probe("routes-limit"), {}, "source-limit")
                            except Exception:
                                emit(probe_name, {}, "unavailable")
                for nic in instance.status.network_interfaces:
                    for allocation in (nic.public_ip_address, nic.ip_address):
                        related(
                            "allocation",
                            allocation.allocation_id,
                            AllocationServiceClient,
                            GetAllocationRequest,
                        )
                try:
                    with vm_ha_observation_budget(seconds=max(0.01, deadline - time.monotonic())):
                        attachments = capture(sdk, instance)
                    emit(f"cloud/attachments/{index}", [asdict(item) for item in attachments])
                    for attachment in attachments:
                        for identifier in attachment.effective_ids:
                            related(
                                "security-group",
                                identifier,
                                SecurityGroupServiceClient,
                                GetSecurityGroupRequest,
                            )
                            rules = read(
                                SecurityRuleServiceClient(sdk),
                                "list",
                                ListSecurityRulesRequest(parent_id=identifier, page_size=1000),
                            )
                            export(next_probe("security-rules"), rules)
                            if rules.next_page_token:
                                emit(next_probe("security-rules-limit"), {}, "source-limit")
                except Exception:
                    emit(next_probe("auxiliary"), {}, "unavailable")
            except Exception:
                emit(next_probe("auxiliary"), {}, "unavailable")
    finally:
        sdk.sync_close()


def standalone_source() -> str:
    """One source assembly path for installed wheels and frozen binaries."""
    import ast

    folder = Path(__file__).parent
    assembled = []
    for name in ("redaction.py", "projection.py", "probe.py"):
        source = (folder / name).read_text()
        lines = source.splitlines(keepends=True)
        remove: set[int] = set()
        for node in ast.parse(source).body:
            if isinstance(node, ast.ImportFrom) and (node.module == "__future__" or node.level):
                if node.level and (
                    node.level != 1 or node.module not in {"projection", "redaction"}
                ):
                    raise ValueError("Unsupported standalone probe dependency")
                remove.update(range(node.lineno - 1, node.end_lineno or node.lineno))
        assembled.append("".join(line for index, line in enumerate(lines) if index not in remove))
    return "from __future__ import annotations\n" + "\n".join(assembled)


def remote(config: dict[str, Any], request: dict[str, Any]) -> None:
    import paramiko  # type: ignore[import-untyped]

    from ..deploy.ssh_client_auth import (
        OPERATOR_IDENTITY,
        configured_ssh_client_auth,
        normalize_ssh_access,
        select_operator_identity,
    )
    from ..deploy.ssh_policy import (
        KNOWN_HOSTS_ENV,
        VMHASSHTrustScope,
        configure_paramiko_host_verification,
        managed_ssh_trust_available,
        require_vm_ha_ssh_policy,
    )

    global _ATTEMPTED
    progress("trust")
    group = config["gateway_group"]
    ha = group.get("vm_ha") or {}
    trust = VMHASSHTrustScope(
        tenant_id=str(config.get("tenant_id") or ""),
        project_id=config["project_id"],
        region_id=str(group.get("region") or ""),
        gateway_name=group["name"],
        cluster_id=str(ha.get("cluster_id") or "") if ha.get("enabled") is True else "ordinary-v1",
    )
    targets = request["targets"]
    hostname = request["hostname"]
    target = str(ipaddress.ip_address(targets[hostname]))
    policy = None
    if (
        ha.get("enabled") is True
        or KNOWN_HOSTS_ENV in os.environ
        or (all(trust.values()) and managed_ssh_trust_available(trust))
    ):
        pairs = (
            tuple(
                (
                    f"{group['name']}-{i}",
                    targets.get(f"{group['name']}-{i}", f"{group['name']}-{i}"),
                )
                for i in range(group["instance_count"])
            )
            if KNOWN_HOSTS_ENV not in os.environ
            else ((hostname, target),)
        )
        policy = require_vm_ha_ssh_policy(pairs, enrollment_hosts=set(), trust_scope=trust)
    progress("trust", "completed")
    progress("identity")
    if request.get("identity"):
        OPERATOR_IDENTITY.set(select_operator_identity(Path(request["identity"])))
    vm = normalize_ssh_access(group.get("vm_spec") or {})
    auth = configured_ssh_client_auth(vm)
    emit(
        "access",
        {
            "ssh_identity_source": auth.source if auth is not None else "library-default",
            "ssh_trust_source": "explicit-known-hosts"
            if KNOWN_HOSTS_ENV in os.environ
            else "managed-pins"
            if policy is not None
            else "system-known-hosts",
        },
    )
    client = paramiko.SSHClient()
    configure_paramiko_host_verification(
        client, paramiko, policy=policy, hostname=hostname, transport_host=target
    )
    stderr = bytearray()
    exit_code = None
    try:
        progress("identity", "completed")
        progress("connect")
        _ATTEMPTED = True
        client.connect(
            hostname=target,
            username=vm.get("ssh_username") or os.environ.get("VPNGW_SSH_USER", "ubuntu"),
            timeout=15,
            auth_timeout=15,
            banner_timeout=15,
            **(auth.paramiko_connect_kwargs() if auth is not None else {}),
        )
        progress("connect", "completed")
        emit(
            "network/operator-ssh",
            {
                "local_port": 22,
                "direction": "operator-to-gateway",
                "assessment": "authenticated",
                "source": "collector-ssh",
            },
        )
        progress("sudo")
        payload = {"since": request["since"], "until": request["until"], "budget": 180}
        script = (
            standalone_source()
            + '\nprint(json.dumps({"kind": "progress", "stage": "startup", "state": "completed"}), flush=True)\ncollect_probe('
            + repr(payload)
            + ", emit=lambda record: print(json.dumps(record), flush=True))\n"
        )
        transport = client.get_transport()
        if transport is None:
            raise RuntimeError("ssh-transport")
        channel = transport.open_session(timeout=15)
        channel.settimeout(15)
        channel.exec_command("sudo -n /usr/bin/python3 -I -")
        try:
            channel.sendall(script.encode())
            channel.shutdown_write()
        except OSError as error:
            # A rejected sudo/Python command can close stdin during upload.
            # Preserve only already-buffered stderr, under fixed read/byte caps.
            channel.settimeout(0.2)
            with contextlib.suppress(OSError):
                for _ in range(MAX_BYTES // 65536):
                    if not channel.recv_stderr_ready():
                        break
                    chunk = channel.recv_stderr(65536)
                    if not chunk:
                        break
                    stderr.extend(chunk[: max(0, MAX_BYTES - len(stderr))])
            if isinstance(error, TimeoutError):
                raise
            if stderr:
                raise CollectionFailure(guest_failure_code(bytes(stderr), False)) from None
            raise
        deadline = time.monotonic() + 190
        buffer = bytearray()
        received = 0
        began = False
        channel.settimeout(0.2)
        while True:
            if time.monotonic() >= deadline:
                raise TimeoutError("timeout")
            if channel.recv_stderr_ready():
                chunk = channel.recv_stderr(65536)
                stderr.extend(chunk[: max(0, MAX_BYTES - len(stderr))])
            try:
                chunk = channel.recv(65536)
            except TimeoutError:
                continue
            if not chunk:
                break
            if chunk:
                received += len(chunk)
                buffer.extend(chunk)
                if len(buffer) > 4 * MAX_BYTES or received > 32 * MAX_BYTES:
                    raise CollectionFailure("source-limit")
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    record = json.loads(line)
                    if record.get("kind") == "progress":
                        event = clean_progress(record)
                        if event:
                            began = True
                            progress("startup", "completed")
                            progress("collect")
                    else:
                        # Parent re-projects fields and re-redacts every text source.
                        print(json.dumps(record), flush=True)
            if channel.recv_stderr_ready():
                chunk = channel.recv_stderr(65536)
                stderr.extend(chunk[: max(0, MAX_BYTES - len(stderr))])
            time.sleep(0.01)
        while channel.recv_stderr_ready():
            chunk = channel.recv_stderr(65536)
            stderr.extend(chunk[: max(0, MAX_BYTES - len(stderr))])
        while not channel.exit_status_ready():
            if time.monotonic() >= deadline:
                raise TimeoutError("timeout")
            time.sleep(0.01)
        exit_code = channel.recv_exit_status()
        if exit_code != 0:
            raise CollectionFailure(guest_failure_code(bytes(stderr), began))
        if not began:
            raise CollectionFailure("invalid-output")
        if buffer:
            raise CollectionFailure("invalid-output")
        progress("collect", "completed")
    finally:
        client.close()
        if stderr:
            print(
                json.dumps(
                    {
                        "probe": "startup",
                        "data": {},
                        "outcome": "partial"
                        if exit_code is None
                        else "ok"
                        if exit_code == 0
                        else "unavailable",
                        "text": {
                            "stderr": redact_text(
                                stderr.decode("utf-8", errors="replace"),
                                complete=exit_code is not None and len(stderr) < MAX_BYTES,
                            )
                        },
                    }
                ),
                flush=True,
            )


def main() -> None:
    request = json.loads(sys.stdin.buffer.read(MAX_BYTES))
    logging.disable(logging.CRITICAL)
    try:
        with open(os.devnull, "w") as sink, contextlib.redirect_stderr(sink):
            if request["action"] == "artifact":
                selected_artifact()
                return
            config = scope(Path(request["config"]), request.get("project"), request.get("region"))
            if request["action"] == "cloud":
                cloud(config, request.get("operations"), request.get("resources"))
            elif request["action"] == "remote":
                remote(config, request)
            else:
                raise ValueError("invalid-data")
    except Exception as error:
        detail = failure(error, _STAGE, _ATTEMPTED)
        print(
            json.dumps(
                {"kind": "progress", "stage": detail["stage"], "state": "failed", "failure": detail}
            ),
            flush=True,
        )
        print(
            json.dumps(
                {
                    "probe": "worker",
                    "data": {},
                    "failure": detail,
                    "outcome": "timeout" if detail["code"] == "timeout" else "unavailable",
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
