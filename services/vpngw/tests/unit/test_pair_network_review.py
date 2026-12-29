from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.vpc import v1 as vpc
from test_provisioning_composed import resource_plan
from test_provisioning_discovery import fixtures
from test_provisioning_journal import operation
from tests.sdk_boundary import cloud_client

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import network_preparation as owner
from nebius_vpngw.deploy import provisioning_execute
from nebius_vpngw.deploy.provisioning_journal import ProvisioningJournal
from nebius_vpngw.deploy.vm_manager import VMManager
from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message, message_digest


def test_inspection_freezes_network_and_public_only_without_effects(monkeypatch):
    manager, spec, _ = fixtures(monkeypatch)
    manager._preparation_instance_ids = Mock(return_value={0: None})
    manager._resolve_prepared_public_allocation = Mock(return_value=(None, {}))
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda _: object())
    review = owner.inspect(
        manager, cloud_client(), spec, configuration="a" * 64, artifact="b" * 64, profile="regional"
    )
    assert [r["type"] for r in review["plan"]["requests"]] == [
        "CreateRouteTableRequest",
        "CreateRouteRequest",
        "CreateSubnetRequest",
        "CreateAllocationRequest",
    ]
    assert review["endpoints"][0]["allocation"] == "@public:gateway-0"
    assert not review["plan"]["bootstraps"]


def fixture(monkeypatch, *, lost_reply=False):
    planned = resource_plan()
    planned["requests"] = [
        r for r in planned["requests"] if r["key"] in {"table", "egress", "subnet", "public"}
    ]
    planned["bootstraps"] = {}
    review = {
        "planner": "network-preparation",
        "kind": "network",
        "plan": planned,
        "profile": None,
        "subnet": "@subnet",
        "endpoints": [{"member": 0, "allocation": "@public", "address": None, "attachment": None}],
    }
    resources, accepted, submissions = {}, {}, []
    lost = False

    def service(kind, resource_type):
        def create(request, **options):
            nonlocal lost
            key, signature = options["metadata"], message_digest(request)
            submissions.append((kind, key, signature))
            if key in accepted:
                assert accepted[key][0] == signature
                return SimpleNamespace(wait=lambda: accepted[key][1])
            identifier = kind + "-" + request.metadata.name
            assert identifier not in resources
            metadata = clone_nebius_sdk_message(request.metadata)
            metadata.id, metadata.resource_version = identifier, 1
            resource = resource_type(metadata=metadata, spec=clone_nebius_sdk_message(request.spec))
            if kind == "allocation":
                resource.status.state = "ALLOCATED"
                resource.status.details.allocated_cidr = "192.0.2.17/32"
            resources[identifier] = (kind, resource)
            result = operation(identifier)
            accepted[key] = signature, result
            if kind == "subnet" and lost_reply and not lost:
                lost = True
                raise TimeoutError("reply lost after server creation")
            return SimpleNamespace(wait=lambda: result)

        return SimpleNamespace(
            create=create,
            get=lambda request, **kw: SimpleNamespace(wait=lambda: resources[request.id][1]),
        )

    for client, kind, resource_type in [
        ("RouteTableServiceClient", "table", vpc.RouteTable),
        ("RouteServiceClient", "route", vpc.Route),
        ("SubnetServiceClient", "subnet", vpc.Subnet),
        ("AllocationServiceClient", "allocation", vpc.Allocation),
    ]:
        monkeypatch.setattr(vpc, client, lambda _, k=kind, t=resource_type: service(k, t))
    monkeypatch.setattr(
        provisioning_execute,
        "inventory",
        lambda sdk, kind, parent: tuple(
            r
            for k, r in resources.values()
            if k == kind
            and (r.spec.network_id if kind == "subnet" else r.metadata.parent_id) == parent
        ),
    )
    return VMManager(project_id="project-a", region="eu-north1"), review, resources, submissions


@pytest.mark.parametrize("lost_reply", [False, True])
def test_native_network_receipts_reconcile_lost_reply_without_duplicate_resources(
    tmp_path, monkeypatch, lost_reply
):
    manager, review, resources, submissions = fixture(monkeypatch, lost_reply=lost_reply)
    kwargs = dict(root=tmp_path / "journal", approval=digest(review))
    if lost_reply:
        with pytest.raises(TimeoutError):
            owner.execute(manager, cloud_client(), review, **kwargs)
        assert len(resources) == 3
    result = owner.execute(manager, cloud_client(), review, **kwargs)
    assert result["addresses"] == [["192.0.2.17"]]
    before = len(submissions)
    assert owner.execute(manager, cloud_client(), review, **kwargs) == result
    assert len(submissions) == before == 4 + int(lost_reply)
    assert len(resources) == 4
    journal = ProvisioningJournal("project-a", "gateway", root=tmp_path / "journal").snapshot()
    assert journal["transaction"]["phase"] == "complete"
    assert len(journal["bindings"]) == 4


@pytest.mark.parametrize("state", ["CREATING", "ALLOCATED"])
@pytest.mark.parametrize("delay", [2, 4])
def test_prepare_waits_for_the_created_public_address_without_resubmission(
    tmp_path, monkeypatch, state, delay
):
    manager, review, resources, submissions = fixture(monkeypatch)
    service = vpc.AllocationServiceClient(object())
    original = service.get
    reads = 0

    def delayed(request, **kwargs):
        nonlocal reads
        reads += 1
        value = clone_nebius_sdk_message(original(request, **kwargs).wait())
        if reads <= delay:
            value.status.state = state
            value.status.details.allocated_cidr = ""
        return SimpleNamespace(wait=lambda: value)

    service.get = delayed
    monkeypatch.setattr(vpc, "AllocationServiceClient", lambda _: service)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    kwargs = dict(root=tmp_path / "journal", approval=digest(review))
    if delay == 4:
        with pytest.raises(TimeoutError, match="not ready"):
            owner.execute(manager, cloud_client(), review, **kwargs)
        assert reads == 4
        assert len(submissions) == 4
    result = owner.execute(manager, cloud_client(), review, **kwargs)
    assert result["addresses"] == [["192.0.2.17"]]
    assert [kind for kind, *_ in submissions].count("allocation") == 1


def test_changed_source_guard_stops_before_cloud_effects(tmp_path, monkeypatch):
    manager, review, resources, _ = fixture(monkeypatch)

    def guard():
        raise RuntimeError("source changed")

    with pytest.raises(RuntimeError):
        owner.execute(
            manager,
            cloud_client(),
            review,
            root=tmp_path / "journal",
            approval=digest(review),
            guard=guard,
        )
    assert not resources


def test_approval_drift_has_no_effects(tmp_path, monkeypatch):
    manager, review, resources, _ = fixture(monkeypatch)
    with pytest.raises(ValueError, match="approval differs"):
        owner.execute(manager, cloud_client(), review, root=tmp_path / "journal", approval="c" * 64)
    assert not resources and not (tmp_path / "journal").exists()


@pytest.mark.parametrize("ha", [False, True])
def test_native_adapter_accepts_unallocated_endpoint_rows(tmp_path, monkeypatch, ha):
    import hashlib
    import os

    from tests.unit.test_pair_config import seed

    from nebius_vpngw import cli, pair_apply, pair_config, pair_control

    path = pair_config.create(
        tmp_path / "private", "regional", seed("a", ha), seed("b", ha), mode="bgp"
    )
    manifest, configs = pair_config.load(path)
    artifact = tmp_path / "candidate.whl"
    artifact.write_bytes(b"fixture artifact")
    artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()
    monkeypatch.setenv("VPNGW_AGENT_WHEEL", str(artifact))
    manager = Mock()
    monkeypatch.setattr(cli, "VMManager", Mock(return_value=manager))
    monkeypatch.setattr(cli, "_ensure_authentication", lambda **kw: "fixture")
    addresses = [[f"192.0.2.{10 + i}"] for i in range(2 if ha else 1)]
    review = {
        "profile": None,
        "plan": {
            "artifact_sha256": artifact_hash,
            "project_id": configs["a"]["project_id"],
            "gateway_name": configs["a"]["gateway_group"]["name"],
            "configuration_sha256": digest(configs["a"]),
        },
    }
    execute = Mock(return_value={"addresses": addresses})
    monkeypatch.setattr(owner, "execute", execute)
    with pair_apply.writer(path) as lock_fd:
        result = pair_control.network(
            {
                "manifest": str(path),
                "side": "a",
                "identity": manifest["identity"],
                "profile": None,
                "artifact": artifact_hash,
                "action": "network-execute",
                "lock_fd": lock_fd,
                "parent": os.getppid(),
                "review": review,
                "approval": digest(review),
                "before_endpoints": [],
            }
        )
    assert result["addresses"] == addresses
    assert pair_config.load(path)[1]["a"]["gateway_group"]["external_ips"] == addresses
    execute.assert_called_once()
    manager.close.assert_called_once()
