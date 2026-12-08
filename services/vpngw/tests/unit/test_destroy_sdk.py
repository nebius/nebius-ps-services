"""Compare full destroy entrypoint traces at the generated SDK boundary."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace as NS

import pytest
from grpc import StatusCode
from nebius.aio.service_error import RequestError, RequestStatusExtended
from nebius.api.nebius.compute import v1 as compute
from nebius.api.nebius.vpc import v1 as vpc

from nebius_vpngw.deploy.destroy import DestroyFailure, DestroyReceiptStore, execute_destroy
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius import sdk
from nebius_vpngw.nebius.identities import OperationIdentityError
from nebius_vpngw.nebius.mutations import message_bytes


def _resource(identifier, name, *, parent="project-a", **fields):
    return NS(metadata=NS(id=identifier, name=name, parent_id=parent, resource_version=1), **fields)


def _missing():
    return RequestError(RequestStatusExtended(StatusCode.NOT_FOUND, "missing", [], "", "", []))


class _CloudOperation:
    def __init__(self, identifier, *, service, resource, receipt, events, interrupt_wait):
        self.id = identifier
        self._service = service
        self._resource = resource
        self._receipt = receipt
        self._events = events
        self._interrupt_wait = interrupt_wait
        self.settled = False
        self.succeeded = False

    def done(self):
        return self.settled

    def successful(self):
        assert self.settled
        return self.succeeded

    def sync_wait(self, **options):
        receipt = self._receipt.read()
        assert receipt.accepted_cloud_operation_id == self.id
        self._events.append(("wait", self._service.kind, self.id, self.settled, options))
        if self._interrupt_wait:
            self._interrupt_wait = False
            raise TimeoutError("lost terminal wait")
        if not self.settled:
            del self._service.resources[self._resource]
            self.settled = self.succeeded = True


class _Service:
    def __init__(self, kind, items, events, receipt, *, interrupt_wait=False):
        self.kind = kind
        self.resources = {item.metadata.id: item for item in items}
        self._events = events
        self._receipt = receipt
        self._interrupt_wait = interrupt_wait
        self.operations = {}
        self.wrong_operation_id = False

    def _trace(self, method, request, options):
        self._events.append((self.kind, method, message_bytes(request).hex(), options))

    def get(self, request, **options):
        self._trace("get", request, options)
        if request.id not in self.resources:
            raise _missing()
        return NS(wait=lambda: self.resources[request.id])

    def get_by_name(self, request, **options):
        self._trace("get_by_name", request, options)
        for item in self.resources.values():
            if (item.metadata.name, item.metadata.parent_id) == (request.name, request.parent_id):
                return NS(wait=lambda item=item: item)
        raise _missing()

    def list(self, request, **options):
        self._trace("list", request, options)
        items = [
            item for item in self.resources.values() if item.metadata.parent_id == request.parent_id
        ]
        return NS(wait=lambda: NS(items=items, next_page_token=""))

    def list_by_network(self, request, **options):
        self._trace("list_by_network", request, options)
        assert not self.resources
        return NS(wait=lambda: NS(items=[], next_page_token=""))

    def delete(self, request, **options):
        self._trace("delete", request, options)
        identifier = f"operation-{self.kind}-{len(self.operations) + 1}"
        operation = _CloudOperation(
            identifier,
            service=self,
            resource=request.id,
            receipt=self._receipt,
            events=self._events,
            interrupt_wait=self._interrupt_wait,
        )
        self.operations[identifier] = operation
        self._interrupt_wait = False
        return NS(wait=lambda: operation)

    def operation_service(self):
        def get(request, **options):
            self._trace("get_operation", request, options)
            operation = self.operations[request.id]
            if self.wrong_operation_id:
                return NS(wait=lambda: NS(id="unrelated-operation"))
            return NS(wait=lambda: operation)

        return NS(get=get)


def _install_sdk_doubles(monkeypatch, events, receipt, *, interrupt_wait):
    compute_instance = _resource(
        "compute-0",
        "gateway-0",
        status=NS(state="RUNNING"),
        spec=NS(
            boot_disk=NS(existing_disk=NS(id="disk-0")),
            network_interfaces=[
                NS(
                    name="eth0",
                    ip_address=NS(allocation_id="private"),
                    public_ip_address=NS(allocation_id="public"),
                )
            ],
        ),
    )
    disk = _resource("disk-0", "gateway-0-boot")
    allocations = (
        _resource(
            "private",
            "gateway-0-eth0-private-ip",
            spec=NS(ipv4_private=object(), ipv4_public=None),
            status=NS(state="ALLOCATED"),
        ),
        _resource(
            "public",
            "gateway-0-eth0-public-ip",
            spec=NS(ipv4_private=None, ipv4_public=object()),
            status=NS(state="ALLOCATED"),
        ),
    )
    route = _resource(
        "route",
        "vpngw-remote",
        parent="table",
        spec=NS(next_hop=NS(allocation=NS(id="private"))),
    )
    table = _resource(
        "table", "routes", spec=NS(network_id="network"), status=NS(assignment=NS(subnets=[]))
    )
    network = _resource("network", "vpc", status=NS(default_route_table_id="table"))
    resources = (
        (compute, "InstanceServiceClient", "compute", (compute_instance,)),
        (compute, "DiskServiceClient", "disk", (disk,)),
        (vpc, "AllocationServiceClient", "allocation", allocations),
        (vpc, "RouteServiceClient", "route", (route,)),
        (vpc, "RouteTableServiceClient", "table", (table,)),
        (vpc, "NetworkServiceClient", "network", (network,)),
        (vpc, "SubnetServiceClient", "subnet", ()),
    )
    services = {}
    for module, constructor, kind, items in resources:
        service = _Service(
            kind, items, events, receipt, interrupt_wait=interrupt_wait and kind == "compute"
        )
        services[kind] = service
        monkeypatch.setattr(module, constructor, lambda _sdk, service=service: service)
    monkeypatch.setattr(sdk, "build_operator_sdk_client", lambda **_: NS(sync_close=lambda: None))
    return services


@pytest.mark.parametrize("scenario", ["fresh", "pending", "failed", "mismatch"])
def test_destroy_cloud_and_durable_receipt_trace(scenario, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    config_path = tmp_path / "gateway.config.yaml"
    store = DestroyReceiptStore(config_path)
    events = []
    services = _install_sdk_doubles(monkeypatch, events, store, interrupt_wait=scenario != "fresh")
    write_verified = DestroyReceiptStore.write_verified

    def observe_persisted_write(receipt_store, receipt, *, predecessor_sha256):
        write_verified(receipt_store, receipt, predecessor_sha256=predecessor_sha256)
        events.append(("receipt", receipt_store.path.read_bytes().hex()))

    monkeypatch.setattr(DestroyReceiptStore, "write_verified", observe_persisted_write)

    def run():
        with VMManager("project-a", "eu-north1") as manager:
            return execute_destroy(
                config_path=config_path,
                config_digest="a" * 64,
                spec=NS(name="gateway", vm_ha=None, instance_count=1, vm_spec={"num_nics": 1}),
                project_id="project-a",
                vm_manager=manager,
            )

    instance = services["compute"]
    if scenario != "fresh":
        with pytest.raises(DestroyFailure, match="postcondition"):
            run()
        interrupted = store.read()
        accepted_id = interrupted.accepted_cloud_operation_id
        assert accepted_id == "operation-compute-1"
        original = instance.operations[accepted_id]
        assert not original.done()
        if scenario == "failed":
            original.settled = True
        elif scenario == "mismatch":
            instance.wrong_operation_id = True

    if scenario == "mismatch":
        with pytest.raises(DestroyFailure, match="operation identity changed") as caught:
            run()
        assert isinstance(caught.value.__cause__, OperationIdentityError)
        assert store.read() == interrupted
    else:
        result = run()
        assert result.deleted_compute == result.deleted_disks == 1
        assert result.deleted_routes == result.deleted_allocations == 1
        terminal = store.read()
        assert terminal.terminal
        assert list(services["allocation"].resources) == ["public"]
        assert list(services["table"].resources) == ["table"]
        if scenario == "failed":
            assert terminal.failed_operations == (
                (interrupted.pending_effect, "compute", accepted_id),
            )

    lookups = [event for event in events if event[1] == "get_operation"]
    if scenario == "fresh":
        assert lookups == []
    else:
        assert len(lookups) == 1 and lookups[0][0] == "compute"

    deletes = [event for event in events if event[1] == "delete"]
    if scenario == "mismatch":
        assert [event[0] for event in deletes] == ["compute"]
    elif scenario == "failed":
        assert [event[0] for event in deletes] == [
            "compute",
            "compute",
            "route",
            "disk",
            "allocation",
        ]
        assert deletes[0][2] == deletes[1][2]
        assert deletes[0][3]["metadata"] != deletes[1][3]["metadata"]
    else:
        assert [event[0] for event in deletes] == ["compute", "route", "disk", "allocation"]

    # The 02b854f2 baseline hashes cover ordered RPC request bytes and options, each
    # bounded wait, and each verified on-disk destroy receipt in sequence.
    baseline_traces = {
        "fresh": "1b18bcd6a4b167f686ec9c1d43f67205a7f3b638d19fd6fa8e7e1b8688df85ac",
        "pending": "3e0cd1b29687997d121fa28f970bcfedbfb5cdf24c80dc7978cf214e05e8e4b9",
        "failed": "1d0317636ede602e67063782e9de55e44c6a5c3a032bb7d385a693d081f76f49",
        "mismatch": "42c6287a68a370917460c455c0eb4d13bd6913baa01f92b93803ccf0a305c025",
    }
    digest = hashlib.sha256(json.dumps(events, sort_keys=True).encode()).hexdigest()
    assert digest == baseline_traces[scenario]
