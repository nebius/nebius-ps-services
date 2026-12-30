"""Reconcile one FRR observation using installed VPNGW and an offline Route service."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import grpc
from nebius.aio.channel import NoCredentials
from nebius.api.nebius.common import v1 as common
from nebius.api.nebius.vpc import v1 as vpc
from nebius.base.resolver import Constant
from nebius.sdk import SDK

from nebius_vpngw import ordinary_operations, ordinary_route_binding, routing_semantics
from nebius_vpngw.agent import ordinary_cloud_routes, ordinary_selection
from nebius_vpngw.agent.ordinary_route_authority import RouteAuthority
from nebius_vpngw.agent.vm_ha.store import atomic_write_json
from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy.ordinary_route_ownership import snapshot
from nebius_vpngw.deploy.ordinary_route_policy import Policy
from nebius_vpngw.nebius import sdk
from nebius_vpngw.nebius.client import CliProfile, NebiusClient

PREFIX = "192.168.1.0/24"
TABLE = "table"
ALLOCATION = "allocation"


def decode(message, encoded):
    raw = message().__pb2_message__
    raw.ParseFromString(bytes.fromhex(encoded))
    return raw


class RouteService(grpc.GenericRpcHandler):
    """Persist provider inventory and the per-key cache independently of the agent."""

    def __init__(self, path, before_accept):
        self.path, self.before_accept = path, before_accept
        self.route_lists = 0

    def read(self):
        if not self.path.exists():
            return {"keys": [], "effects": [], "operations": {}, "routes": {}}
        return json.loads(self.path.read_text())

    def service(self, details):
        request_type = {
            "/nebius.vpc.v1.RouteService/List": vpc.ListRoutesRequest,
            "/nebius.vpc.v1.RouteService/Create": vpc.CreateRouteRequest,
            "/nebius.vpc.v1.RouteService/Delete": vpc.DeleteRouteRequest,
            "/nebius.common.v1.OperationService/Get": common.GetOperationRequest,
            "/nebius.common.v1.OperationService/List": common.ListOperationsRequest,
        }[details.method]
        return grpc.unary_unary_rpc_method_handler(
            lambda request, context: self.call(
                details.method, request, context.invocation_metadata()
            ),
            request_deserializer=request_type().__pb2_message__.FromString,
            response_serializer=lambda reply: reply.SerializeToString(),
        )

    def call(self, method, request, metadata):
        state = self.read()
        if method == "/nebius.vpc.v1.RouteService/List":
            assert request.parent_id == TABLE and not request.page_token
            self.route_lists += 1
            routes = [decode(vpc.Route, item) for item in state["routes"].values()]
            return vpc.ListRoutesResponse(items=routes).__pb2_message__
        if method == "/nebius.common.v1.OperationService/Get":
            (operation,) = (
                row for row in state["operations"].values() if row["operation_id"] == request.id
            )
            return decode(common.Operation, operation["response"])
        if method == "/nebius.common.v1.OperationService/List":
            assert not request.page_token
            operations = [
                decode(common.Operation, row["response"])
                for row in state["operations"].values()
                if row["route_id"] == request.resource_id
            ]
            return common.ListOperationsResponse(operations=operations).__pb2_message__
        assert method in {
            "/nebius.vpc.v1.RouteService/Create",
            "/nebius.vpc.v1.RouteService/Delete",
        }, method
        (key,) = (value for name, value in metadata if name == "x-idempotency-key")
        kind = method.rsplit("/", 1)[1].lower()
        signature = hashlib.sha256(request.SerializeToString(deterministic=True)).hexdigest()
        state["keys"].append(key)
        atomic_write_json(self.path, state)
        self.before_accept(key, kind, signature)

        operations = state["operations"]
        if key in operations:
            cached = operations[key]
            assert (cached["kind"], cached["request_sha256"]) == (kind, signature)
            return decode(common.Operation, cached["response"])

        serial = len(operations) + 1
        routes = state["routes"]
        if kind == "create":
            assert request.metadata.parent_id == TABLE
            assert request.spec.destination.cidr == PREFIX and not routes
            route_id = f"route-{serial}"
            route = vpc.Route(
                metadata=common.ResourceMetadata(
                    id=route_id,
                    parent_id=request.metadata.parent_id,
                    name=request.metadata.name,
                    labels=dict(request.metadata.labels),
                    resource_version=1,
                ),
                spec=vpc.RouteSpec(request.spec),
            )
            routes[route_id] = route.__pb2_message__.SerializeToString().hex()
        else:
            route_id = request.id
            del routes[route_id]
        operation_id = f"operation-{serial}"
        operation = common.Operation(id=operation_id, resource_id=route_id).__pb2_message__
        operation.request.Pack(request)
        operation.status.code = 0
        operations[key] = {
            "kind": kind,
            "request_sha256": signature,
            "route_id": route_id,
            "operation_id": operation_id,
            "response": operation.SerializeToString().hex(),
        }
        state["effects"].append(key)
        atomic_write_json(self.path, state)
        return operation


@contextmanager
def local_provider(provider):
    """Keep SDK request construction, metadata and gRPC dispatch in the test."""
    with ThreadPoolExecutor(max_workers=1) as workers:
        server = grpc.server(workers)
        server.add_generic_rpc_handlers((provider,))
        port = server.add_insecure_port("127.0.0.1:0")
        assert port
        server.start()
        loop = asyncio.new_event_loop()

        def build(*, explicit_token):
            assert explicit_token is None
            return SDK(
                event_loop=loop,
                resolver=Constant(f"127.0.0.1:{port}"),
                options=[("nebius.insecure", True), ("grpc.enable_http_proxy", 0)],
                credentials=NoCredentials(),
            )

        try:
            with patch.object(sdk, "build_operator_sdk_client", build):
                yield
        finally:
            server.stop(0).wait(timeout=2)
            loop.close()


def initialize(config_path, binding_path, owner):
    value = ordinary_route_binding.read(binding_path)
    if value is not None:
        owner.require_runtime(value)
        return value

    atomic_write_json(config_path, {"gateway_group": {"name": "gateway", "instance_index": 0}})
    generation = hashlib.sha256(config_path.read_bytes()).hexdigest()
    credential_sha = "e" * 64
    value = {
        "schema": ordinary_route_binding.SCHEMA,
        "project": "project",
        "gateway": "gateway",
        "node": "gateway-0",
        "generation": generation,
        "gateway_subnet_name": "gateway-subnet",
        "infrastructure": {
            "project": "project",
            "network_id": "network",
            "network_spec_sha256": "b" * 64,
            "table_ids": [TABLE],
            "tables": {TABLE: {"default": False, "subnets": ["workload"], "spec_sha256": "c" * 64}},
            "targets": [{"subnet_id": "workload", "table_id": TABLE, "spec_sha256": "d" * 64}],
            "gateways": {
                "0": {
                    "name": "gateway-0",
                    "compute_id": "compute",
                    "nic": "eth0",
                    "subnet_id": "gateway-subnet",
                    "allocation_id": ALLOCATION,
                }
            },
            "excluded_prefixes": ["10.0.0.0/16"],
        },
        "policy": {
            "connections": [
                {
                    "name": "peer",
                    "mode": "bgp",
                    "instance_index": 0,
                    "peers": ["10.0.0.2"],
                    "prefixes": ["192.168.0.0/16"],
                    "max_prefixes": 10,
                }
            ],
            "excluded_prefixes": ["10.0.0.0/16"],
            "summarize": False,
        },
        "credentials": {
            "path": ordinary_route_binding.credential_path(
                generation=generation, node="gateway-0", sha256=credential_sha
            ),
            "sha256": credential_sha,
            "service_account": "sa",
            "authorized_key": "key",
        },
    }
    with ordinary_operations.mutation_lock():
        holder = "1" * 64
        owner.reserve(holder, digest(owner.snapshot()))
        owner.release(holder, value, None)
        atomic_write_json(binding_path, value)
    return value


class Discovery(ordinary_cloud_routes.RuntimeDiscovery):
    """Use the installed agent's FRR reader. Supply fixed cloud topology and tunnel health."""

    def __init__(self, client, value, prefix):
        self.client, self.value, self.prefix = client, value, prefix
        self.routes = ordinary_cloud_routes.RouteManager(value["project"])

    def cloud_routes(self):
        return self.client.vpc.list_routes_in(route_table_id=TABLE, retain_source=True)

    def observe(self):
        return {
            "infrastructure": self.value["infrastructure"],
            "allocations": {0: ALLOCATION},
            "routes": {TABLE: self.cloud_routes()},
            "policy": Policy.parse(self.value["policy"]),
            "active_tables": (TABLE,),
        }

    def encrypted(self, selected):
        assert set(selected) == (set() if self.prefix == "-" else {self.prefix})


def check_result(journal, provider, previous, prefix, routes):
    state = provider.read()
    inventory, transaction = journal.inventory(), journal.transaction()
    keys, operations = state["keys"], state["operations"]
    accepted = state["effects"]
    assert list(dict.fromkeys(keys)) == accepted and set(accepted) == set(operations)
    receipts = [operations[key] for key in accepted]
    route_ids = sorted(route.id for route in routes)
    assert route_ids == sorted(state["routes"]) == sorted(inventory)
    assert len(routes) == int(prefix != "-")
    if transaction is not None:
        assert transaction["phase"] == "complete"
        ((key, record),) = transaction["operations"].items()
        receipt = operations[key]
        assert record["status"] == "settled" and "failure" not in record
        assert record["submission_count"] == keys.count(key)
        assert record["cloud_operation_id"] == receipt["operation_id"]
        assert record["resource_id"] == receipt["route_id"]
        assert record["request_sha256"] == receipt["request_sha256"]
        assert transaction["verified"] == [record["label"]]
        if previous and previous["phase"] == "pending":
            (pending_key,) = previous["operations"]
            assert key == pending_key and transaction["approval"] == previous["approval"]
            assert keys[-2:] == [key, key]
        if routes:
            (route,) = routes
            assert receipt["kind"] == "create" and route.id == receipt["route_id"]
            assert route.destination == prefix and route.next_hop.allocation_id == ALLOCATION
            assert inventory[route.id] == {
                "snapshot": snapshot(route),
                "instance_index": 0,
                "creation_operation": receipt["operation_id"],
                "request_sha256": receipt["request_sha256"],
            }
        else:
            assert receipt["kind"] == "delete" and receipt["route_id"] not in route_ids
    else:
        assert not (keys or receipts or routes or inventory)

    return {
        "keys": keys,
        "effects": [row["kind"] for row in receipts],
        "routes": route_ids,
        "inventory": sorted(inventory),
        "approval": transaction["approval"] if transaction else None,
        "receipts": [
            {"key": key, **{k: v for k, v in operations[key].items() if k != "response"}}
            for key in accepted
        ],
    }


def run(state_dir, prefix, interrupt):
    config, binding = state_dir / "config.json", state_dir / "binding.json"
    owner = RouteAuthority(state_dir / "runtime")
    output = ordinary_cloud_routes._output

    def gateway_vtysh(argv):
        assert argv[0] == "vtysh"
        return output(["vtysh", "-N", "gw", "-d", "bgpd", *argv[1:]])

    protection = SimpleNamespace(verify=lambda: None, admit=lambda _prefixes: None)
    with (
        patch.object(ordinary_cloud_routes, "_output", gateway_vtysh),
        patch.multiple(
            ordinary_operations,
            ROUTING_LOCK=state_dir / "routing.lock",
            JOURNAL=state_dir / "guest-operation.json",
        ),
        patch.object(ordinary_selection, "STATE_DIR", state_dir),
        patch.object(routing_semantics, "require", side_effect=lambda **kw: digest(kw)),
        patch.object(ordinary_cloud_routes.OrdinaryCloudRoutes, "_credentials"),
        patch.object(
            ordinary_cloud_routes.ordinary, "destination_protection", return_value=protection
        ),
    ):
        value = initialize(config, binding, owner)
        journal = owner.journal(value)
        previous = journal.transaction()
        resumed = previous["operations"] if previous and previous["phase"] == "pending" else {}

        def before_accept(key, kind, signature):
            pending = journal.transaction()
            assert pending["phase"] == "pending"
            record = pending["operations"][key]
            assert record["request_type"] == f"{kind.title()}RouteRequest"
            assert record["request_sha256"] == signature and record["status"] == "intent"
            assert record["cloud_operation_id"] is None and record["resource_id"] is None
            count_this_run = provider.read()["keys"].count(key) - before["keys"].count(key)
            assert record["submission_count"] == count_this_run + resumed.get(key, {}).get(
                "submission_count", 0
            )
            if interrupt:
                assert kind == "create" and record["submission_count"] == 1
                assert key not in provider.read()["operations"]
                os._exit(73)

        provider = RouteService(state_dir / "provider.json", before_accept)
        before = provider.read()

        runtime = ordinary_cloud_routes.OrdinaryCloudRoutes(
            config_path=config,
            binding_path=binding,
            root=owner.root,
            client_factory=lambda _credential: NebiusClient.open(CliProfile()),
            discovery_factory=lambda client, value, _cfg, _journal: Discovery(
                client, value, prefix
            ),
        )
        with local_provider(provider):
            try:
                withdraw = prefix == "-" and bool(before["routes"])
                for sample in range(3 if prefix == "-" else 1):
                    reads = provider.route_lists
                    result = runtime.step()
                    assert result["cloud_routes"] == "verified" and provider.route_lists > reads
                    if withdraw and sample < 2:
                        assert provider.read() == before, (
                            "Route withdrawn before three absence samples"
                        )
                assert not interrupt, "No create RPC reached the interruption boundary"
                routes = Discovery(runtime.client, value, prefix).cloud_routes()
                report = check_result(journal, provider, previous, prefix, routes)
                effects = report["receipts"][len(before["effects"]) :]
                if withdraw:
                    (deleted,) = effects
                    assert deleted["kind"] == "delete" and deleted["route_id"] in before["routes"]
                elif prefix != "-" and not before["routes"]:
                    (created,) = effects
                    assert created["kind"] == "create"
                    for key in before["effects"]:
                        old = before["operations"][key]
                        if old["kind"] == "create":
                            assert old["request_sha256"] == created["request_sha256"]
                            assert key != created["key"]
                            assert old["operation_id"] != created["operation_id"]
                            assert old["route_id"] != created["route_id"]
                else:
                    assert not effects and report["keys"] == before["keys"]
                return report
            finally:
                runtime.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state_directory", type=Path)
    parser.add_argument("learned_prefix", choices=(PREFIX, "-"))
    parser.add_argument("--interrupt", action="store_true")
    args = parser.parse_args()
    directory = args.state_directory
    if (
        not directory.is_absolute()
        or not directory.is_dir()
        or stat.S_IMODE(directory.stat().st_mode) != 0o700
    ):
        parser.error("state_directory must be an existing absolute directory with mode 0700")
    if args.interrupt and args.learned_prefix == "-":
        parser.error("--interrupt requires a learned prefix")
    print(json.dumps(run(directory, args.learned_prefix, args.interrupt), sort_keys=True))


if __name__ == "__main__":
    main()
