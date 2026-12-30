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
from tests import observed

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
    compute_instance = observed.instance_message(
        id="compute-0",
        name="gateway-0",
        parent_id="project-a",
        boot_disk_id="disk-0",
        interfaces=(observed.nic(allocation_id="private", public_allocation_id="public"),),
    )
    disk = observed.disk_message(id="disk-0", name="gateway-0-boot", parent_id="project-a")
    allocations = (
        observed.allocation_message(
            id="private",
            name="gateway-0-eth0-private-ip",
            parent_id="project-a",
            family="ipv4_private",
        ),
        observed.allocation_message(
            id="public",
            name="gateway-0-eth0-public-ip",
            parent_id="project-a",
            family="ipv4_public",
        ),
    )
    route = observed.route_message(
        id="route", name="vpngw-remote", parent_id="table", allocation_id="private", state=None
    )
    table = observed.route_table_message(
        id="table", name="routes", parent_id="project-a", network_id="network", state=None
    )
    network = observed.network_message(
        id="network", name="vpc", parent_id="project-a", default_route_table_id="table"
    )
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

    # Compared with 02b854f2, the three completing paths add five Compute List
    # reads to rule out a replacement under another name after GetByName misses.
    # Compare with the original byte trace after accounting for the new
    # dispatch key and its effect on every subsequent predecessor digest.
    # Independently check the actual chain and each submitted key first.
    predecessor = baseline_parent = key = None
    baseline_events = []
    for event in events:
        if event[0] == "receipt":
            raw = bytes.fromhex(event[1])
            record = json.loads(raw)
            assert record["predecessor_sha256"] == predecessor
            predecessor = hashlib.sha256(raw.removesuffix(b"\n")).hexdigest()
            key = record.pop("dispatch_key", None)
            assert (key is not None) == (record["pending_effect"] is not None)
            record["predecessor_sha256"] = baseline_parent
            payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
            baseline_parent = hashlib.sha256(payload).hexdigest()
            event = ("receipt", (payload + b"\n").hex())
        elif event[1] == "delete":
            assert key and event[3]["metadata"] == (("x-idempotency-key", key),)
        baseline_events.append(event)

    baseline_traces = {
        "fresh": "34db029aee3c26b87ba82fe4301b92c3ebfaf0ae32f3f0f58981ac09233378c1",
        "pending": "c4c9be91e6da30fe85e12663d9b6a26e7c9aea2b3a86fa0534d084c2e89823ad",
        "failed": "9f5869c2bd1b91a1324331857c01860d2113cac30a19514563d86f0e117653b9",
        "mismatch": "42c6287a68a370917460c455c0eb4d13bd6913baa01f92b93803ccf0a305c025",
    }
    digest = hashlib.sha256(json.dumps(baseline_events, sort_keys=True).encode()).hexdigest()
    assert digest == baseline_traces[scenario]
