import hashlib
from types import SimpleNamespace

import pytest
from nebius.api.nebius.compute import v1 as compute
from tests import observed
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import repair_cloud
from nebius_vpngw.nebius import observations


def rule(
    *,
    access="ALLOW",
    protocol="ANY",
    ports=(),
    priority=500,
    kind="STATEFUL",
    source="192.0.2.0/24",
):
    return observed.security_rule(
        access=access,
        protocol=protocol,
        priority=priority,
        rule_type=kind,
        ingress_ports=tuple(ports),
        ingress_cidrs=(source,),
    )


def test_quarantine_narrows_existing_management_access_and_preserves_denies():
    values = (
        rule(),
        rule(access="DENY", source="192.0.2.42/32", priority=100),
        rule(protocol="UDP", ports=(500, 4500)),
        rule(protocol="TCP", ports=(443,)),
        observed.security_rule(
            access="ALLOW", protocol="ANY", ingress_ports=None, egress_cidrs=("0.0.0.0/0",)
        ),
    )
    result = repair_cloud.management_rules(values)
    assert len(result) == 2
    assert all(
        item["protocol"] == "TCP" and item["ingress"]["destination_ports"] == [22]
        for item in result
    )
    assert result[0]["ingress"]["source_cidrs"] == ["192.0.2.0/24"]
    assert result[1]["access"] == "DENY" and result[1]["priority"] == 100
    assert result[1]["ingress"]["source_cidrs"] == ["192.0.2.42/32"]
    assert values[0].protocol == "ANY"
    assert observed.message_of(values[0]).spec.protocol.name == "ANY"


def test_quarantine_does_not_broaden_stateless_ssh_policy():
    from nebius_vpngw.deploy.recovery import Invocation, RepairBlocked, advice

    with pytest.raises(RepairBlocked) as failure:
        repair_cloud.management_rules((rule(kind="STATELESS"),))
    recovery = advice(Invocation("apply", repair=True), failure.value)
    assert recovery.reason_code == "repair-quarantine-access-unproven"
    assert "stateless" in recovery.repair_prerequisite


@pytest.mark.parametrize("restore", [False, True])
def test_quarantine_membership_preserves_retained_compute_spec(restore):
    from dataclasses import asdict

    from nebius_vpngw.deploy.security_groups import capture
    from nebius_vpngw.nebius import prepared
    from nebius_vpngw.nebius.mutations import message_bytes

    def instance(groups):
        member = observed.instance_message(
            resource_version=7,
            state="STOPPED",
            user_data="fixture-payload",
            interfaces=(
                observed.nic(
                    public_allocation_id="public-1",
                    aliases=("shared-1",),
                    security_groups=groups,
                ),
            ),
        )
        # Preserve even fields outside the observation model.
        member.spec.__pb2_message__.MergeFromString(bytes.fromhex("a00607"))
        return member

    original, isolated = ("group-a", "group-b"), ("group-repair",)
    before, desired = (isolated, original) if restore else (original, isolated)
    member = instance(before)
    services = SimpleNamespace(
        vpc=SimpleNamespace(
            get_subnet=lambda **kw: observed.subnet(),
            get_security_group=lambda group_id, **kw: observed.security_group(id=group_id),
        )
    )
    name = member.metadata.name
    calls = []

    def update(label, request):
        calls.append(label)
        submitted = prepared.message(request)
        assert submitted.metadata.id == member.metadata.id
        assert int(submitted.metadata.resource_version) == 7
        assert message_bytes(submitted.spec) == message_bytes(instance(desired).spec)
        member.spec = submitted.spec

    cloud = repair_cloud.RetainedCloud.__new__(repair_cloud.RetainedCloud)
    cloud.bindings = {name: repair_cloud.retained_binding(observations.instance(member))}
    cloud.services = services
    cloud.owner = SimpleNamespace(
        services=services,
        get_instance=lambda identifier, **kw: observations.instance(member, **kw),
        settle=lambda: None,
        require_stopped=lambda identifier: calls.append("stopped"),
        mutate=update,
    )
    quarantine = repair_cloud.Quarantine.__new__(repair_cloud.Quarantine)
    quarantine.name, quarantine.cloud = name, cloud
    value = {
        "original": [
            asdict(nic) for nic in capture(services, observations.instance(instance(original)))
        ],
        "groups": {"eth0": isolated[0]},
    }
    quarantine._attach(value, restore=restore)
    expected = "quarantine-restore-" if restore else "quarantine-attach-"
    assert calls == ([] if restore else ["stopped"]) + [expected + name]


@pytest.mark.parametrize("orphan_effect", [False, True, "retry"])
def test_partial_quarantine_cleanup_uses_exact_created_group_receipt(monkeypatch, orphan_effect):
    import nebius.api.nebius.vpc.v1 as api

    calls = []
    key = "node-a-0"
    records = {"group": {"label": "quarantine-group-" + key}}
    if orphan_effect is True:
        records["rule"] = {"label": "quarantine-rule-" + key + "-0"}
    if orphan_effect == "retry":
        records["rule"] = {"label": "quarantine-rule-" + key + "-0-repair-retry-1"}
    owner = SimpleNamespace(
        records=records,
        settle=lambda: calls.append("settle"),
        completed=lambda label: (
            "owned-group"
            if label == "quarantine-group-" + key
            else "owned-rule"
            if orphan_effect == "retry"
            else None
        ),
        mutate=lambda label, request: calls.append((label, request.resource_id)),
    )
    quarantine = repair_cloud.Quarantine.__new__(repair_cloud.Quarantine)
    quarantine.name = "node-a"
    quarantine.cloud = SimpleNamespace(owner=owner, services=cloud_client())
    quarantine.inspect = lambda: {
        "restored": True,
        "original": [{"name": "eth0"}],
        "groups": {"eth0": "owned-group"},
        "rules": {"eth0": [{}]} if orphan_effect == "retry" else {},
    }
    quarantine._attach = lambda value, **kwargs: calls.append("verify-original")
    monkeypatch.setattr(api, "SecurityGroupServiceClient", lambda sdk: SimpleNamespace(delete=None))
    monkeypatch.setattr(api, "SecurityRuleServiceClient", lambda sdk: SimpleNamespace(delete=None))
    if orphan_effect is True:
        with pytest.raises(RuntimeError, match="lacks its manifest"):
            quarantine.cleanup()
        assert calls == ["settle", "verify-original"]
    else:
        quarantine.cleanup()
        if orphan_effect == "retry":
            assert calls.pop(2) == ("quarantine-delete-rule-" + key + "-0", "owned-rule")
        assert calls == [
            "settle",
            "verify-original",
            ("quarantine-delete-group-" + key, "owned-group"),
        ]


@pytest.mark.parametrize("kind", ["rule", "group"])
@pytest.mark.parametrize("status", ["failed", "rejected"])
def test_quarantine_cleanup_never_treats_failed_creation_as_absence(monkeypatch, kind, status):
    calls = []
    label = "quarantine-" + kind + "-node-a-0" + ("-0" if kind == "rule" else "")
    quarantine = repair_cloud.Quarantine.__new__(repair_cloud.Quarantine)
    quarantine.name = "node-a"
    quarantine.cloud = SimpleNamespace(
        owner=SimpleNamespace(
            records={"attempt": {"label": label, "status": status}},
            settle=lambda: calls.append("settle"),
            completed=lambda _: None,
            mutate=lambda *_: pytest.fail("ambiguous creation must not authorize cleanup"),
        )
    )
    quarantine.inspect = lambda: {
        "restored": True,
        "original": [{"name": "eth0"}],
        "groups": {},
        "rules": {"eth0": [{}]} if kind == "rule" else {},
    }
    quarantine._attach = lambda *_a, **_k: calls.append("verify-original")
    with pytest.raises(RuntimeError, match=kind + " creation outcome is unproven"):
        quarantine.cleanup()
    assert calls == ["settle", "verify-original"]


def test_cloud_journal_inspection_does_not_write(tmp_path):
    journal = repair_cloud.CloudJournal(
        tmp_path / "repair",
        operation="a" * 32,
        intent={"project": "project-fixture", "fixture": True},
    )
    assert not journal.path.parent.exists()
    journal.save()
    assert (
        repair_cloud.CloudJournal(
            tmp_path / "repair",
            operation="a" * 32,
            intent={"project": "project-fixture", "fixture": True},
        ).state
        == journal.state
    )
    with pytest.raises(RuntimeError, match="another confirmed operation"):
        repair_cloud.CloudJournal(
            tmp_path / "repair",
            operation="a" * 32,
            intent={"project": "project-fixture", "fixture": False},
        )


def operation_inventory(monkeypatch, endpoint):
    service = SimpleNamespace(operation_service=endpoint)
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda sdk: service)
    return cloud_client().operations.for_resource("CreateInstanceRequest")


def test_resource_settlement_lists_every_page_and_does_not_require_old_success(monkeypatch):
    seen, waited = [], []

    class Endpoint:
        def list(self, request, **_kwargs):
            assert 1 <= request.page_size <= 999
            seen.append((request.resource_id, request.page_token))
            suffix = "2" if request.page_token else "1"
            return SimpleNamespace(
                operations=[
                    observed.operation_message(id="operation-" + suffix, resource_id="vm-a")
                ],
                next_page_token="second" if not request.page_token else "",
            )

        def get(self, request, **_kwargs):
            return SimpleNamespace(
                wait=lambda: SimpleNamespace(id=request.id, resource_id="vm-a", done=lambda: True)
            )

    monkeypatch.setattr(repair_cloud, "wait_vm_ha_operation", lambda value: waited.append(value.id))
    operations = operation_inventory(monkeypatch, Endpoint)
    assert repair_cloud.settle_resource(operations, "vm-a") == (
        "operation-1",
        "operation-2",
    )
    assert seen == [("vm-a", ""), ("vm-a", "second")]
    assert waited == ["operation-1", "operation-2"]


def test_foreign_operation_is_not_adopted_as_repair_history(monkeypatch):
    class Endpoint:
        def list(self, _request, **_kwargs):
            return SimpleNamespace(
                operations=[observed.operation_message(id="operation-1", resource_id="foreign-vm")],
                next_page_token="",
            )

    with pytest.raises(RuntimeError, match="ambiguous resource identity"):
        operations = operation_inventory(monkeypatch, Endpoint)
        repair_cloud.settle_resource(operations, "vm-a")


def test_repeated_power_cycles_use_fresh_provider_keys_on_unchanged_compute(tmp_path, monkeypatch):
    from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message

    member = observed.instance_message(
        id="compute-retained",
        parent_id="project-a",
        name="gateway-a-0",
        resource_version=7,
        state="STOPPED",
        interfaces=(observed.nic(public_allocation_id="public-a"),),
    )
    binding = repair_cloud.retained_binding(observations.instance(member))
    operation = "a" * 32
    intent = {"project": "project-a", "targets": [binding]}
    boot_protection = {
        "operation": operation,
        "guard": hashlib.sha256(repair_cloud.repair_guest.GUARD).hexdigest(),
        "compute": member.metadata.id,
        "binding": repair_cloud.storage.digest(binding),
        "boot": "retained-boot",
    }
    requests = []
    operations = {}

    def get(request, **_options):
        assert request.id == member.metadata.id
        return SimpleNamespace(wait=lambda: clone_nebius_sdk_message(member))

    def submit(request, **options):
        assert request.id == member.metadata.id
        key = dict(options["metadata"])["x-idempotency-key"]
        requests.append((type(request), key))
        if key not in operations:
            member.status.state = (
                "RUNNING" if isinstance(request, compute.StartInstanceRequest) else "STOPPED"
            )
            operations[key] = SimpleNamespace(
                id=f"operation-{len(operations) + 1}",
                resource_id=request.id,
                sync_wait=lambda **_options: None,
                done=lambda: True,
                successful=lambda: True,
            )
        return SimpleNamespace(wait=lambda: operations[key])

    def list_operations(request, **_options):
        assert request.resource_id == member.metadata.id
        return SimpleNamespace(
            wait=lambda: SimpleNamespace(
                operations=[
                    observed.operation_message(id=op.id, resource_id=op.resource_id, status_code=0)
                    for op in operations.values()
                ],
                next_page_token="",
            )
        )

    service = SimpleNamespace(
        get=get,
        start=submit,
        stop=submit,
        operation_service=lambda: SimpleNamespace(list=list_operations),
    )
    monkeypatch.setattr(compute, "InstanceServiceClient", lambda _: service)

    def reopen():
        journal = repair_cloud.CloudJournal(tmp_path, operation=operation, intent=intent)
        return repair_cloud.RetainedCloud(cloud_client(), journal, {member.metadata.name: binding})

    reopen().start_guarded(member.metadata.name, boot_protection=boot_protection)
    reopen().stop_all()
    reopen().start_guarded(member.metadata.name, boot_protection=boot_protection)
    reopen().stop_all()

    assert [kind for kind, _ in requests] == [
        compute.StartInstanceRequest,
        compute.StopInstanceRequest,
    ] * 2
    assert len({key for _, key in requests}) == len(operations) == 4
    assert member.metadata.resource_version == 7


def test_pending_power_transition_blocks_another_effect_for_same_member():
    cloud = repair_cloud.RetainedCloud.__new__(repair_cloud.RetainedCloud)
    cloud.owner = SimpleNamespace(
        records={"pending": {"label": "repair-stop-node-a-1", "status": "accepted"}}
    )
    with pytest.raises(RuntimeError, match="still settling"):
        cloud.transition_label("repair-stop", "node-a")
    assert cloud.transition_label("repair-stop", "node-b").endswith("-1")


def test_resource_settlement_reuses_listed_terminal_status_without_get(monkeypatch):
    gets, waited, progress = [], [], []

    class Endpoint:
        def list(self, _request, **_kwargs):
            return SimpleNamespace(
                operations=[
                    observed.operation_message(
                        id="operation-done", resource_id="vm-a", status_code=0
                    ),
                    observed.operation_message(id="operation-pending", resource_id="vm-a"),
                ],
                next_page_token="",
            )

        def get(self, request, **_kwargs):
            gets.append(request.id)
            return SimpleNamespace(
                wait=lambda: SimpleNamespace(id=request.id, resource_id="vm-a", done=lambda: True)
            )

    monkeypatch.setattr(repair_cloud, "wait_vm_ha_operation", lambda value: waited.append(value.id))
    operations = operation_inventory(monkeypatch, Endpoint)
    assert repair_cloud.settle_resource(operations, "vm-a", progress=progress.append) == (
        "operation-done",
        "operation-pending",
    )
    assert gets == ["operation-pending"]
    assert waited == ["operation-pending"]
    assert progress and "pending operation 1 of 1" in progress[0]


def test_resource_settlement_still_blocks_on_unsettled_pending_operation(monkeypatch):
    class Endpoint:
        def list(self, _request, **_kwargs):
            return SimpleNamespace(
                operations=[observed.operation_message(id="operation-stuck", resource_id="vm-a")],
                next_page_token="",
            )

        def get(self, request, **_kwargs):
            return SimpleNamespace(
                wait=lambda: SimpleNamespace(id=request.id, resource_id="vm-a", done=lambda: False)
            )

    monkeypatch.setattr(repair_cloud, "wait_vm_ha_operation", lambda _value: None)
    with pytest.raises(RuntimeError, match="remains unsettled"):
        operations = operation_inventory(monkeypatch, Endpoint)
        repair_cloud.settle_resource(operations, "vm-a")


def test_stop_order_covers_exact_members_and_accepts_owner_last_order():
    cloud = repair_cloud.RetainedCloud.__new__(repair_cloud.RetainedCloud)
    cloud.bindings = {"gw-0": {}, "gw-1": {}}
    assert cloud.stop_order(["gw-1", "gw-0"]) == ["gw-1", "gw-0"]
    assert cloud.stop_order(None) == ["gw-0", "gw-1"]
    with pytest.raises(RuntimeError, match="exactly the retained members"):
        cloud.stop_order(["gw-0"])


def _member(identifier: str, aliases: tuple[str, ...]) -> compute.Instance:
    from nebius.api.nebius.common.v1 import ResourceMetadata

    instance = compute.Instance(
        metadata=ResourceMetadata(
            id="compute-" + identifier, parent_id="project-a", name=identifier, resource_version=7
        ),
        spec=compute.InstanceSpec(
            network_interfaces=[
                compute.NetworkInterfaceSpec(
                    name="eth0",
                    subnet_id="subnet-a",
                    aliases=[compute.IPAlias(allocation_id=item) for item in aliases],
                )
            ]
        ),
    )
    # An unobserved spec field must survive the owner transfer untouched.
    instance.spec.__pb2_message__.MergeFromString(bytes.fromhex("a00607"))
    return instance


def _legacy_alias_update(instance: compute.Instance, desired: list[str]) -> bytes:
    """The request the former Cloud.update edit built for an owner transfer."""
    from nebius_vpngw.nebius.compute_requests import UPDATE_INSTANCE, aliases
    from nebius_vpngw.nebius.mutations import clone_nebius_sdk_message, message_bytes

    metadata = clone_nebius_sdk_message(instance.metadata)
    spec = clone_nebius_sdk_message(instance.spec)
    interfaces = list(spec.network_interfaces)
    for candidate in interfaces:
        if candidate.name == "eth0":
            candidate.aliases = aliases(desired)
    spec.network_interfaces = interfaces
    return message_bytes(UPDATE_INSTANCE.new_request(metadata=metadata, spec=spec))


def test_owner_transfer_submits_exact_alias_updates_in_detach_then_attach_order(monkeypatch):
    import base64

    from nebius_vpngw.deploy import vm_ha_cloud

    members = {
        name: _member(name, aliases)
        for name, aliases in (("gw-0", ()), ("gw-1", ("allocation-a",)))
    }
    submitted = []
    owners = iter(
        [
            vm_ha_cloud.AllocationOwner("compute-gw-1", "eth0"),
            vm_ha_cloud.AllocationOwner("compute-gw-0", "eth0"),
        ]
    )
    cloud = repair_cloud.RetainedCloud.__new__(repair_cloud.RetainedCloud)
    cloud.bindings = {name: {"compute": "compute-" + name} for name in members}
    cloud.owner = SimpleNamespace(
        require_stopped=lambda identifier: None,
        mutate=lambda label, request: submitted.append((label, request)),
        services=SimpleNamespace(
            operations=SimpleNamespace(for_resource=lambda name: None),
            vpc=SimpleNamespace(get_allocation=lambda **kwargs: object()),
        ),
    )
    monkeypatch.setattr(cloud, "settle", lambda: {}, raising=False)
    monkeypatch.setattr(
        cloud,
        "require",
        lambda name, retain_source=False: observations.instance(
            members[name], retain_source=retain_source
        ),
        raising=False,
    )
    monkeypatch.setattr(repair_cloud, "settle_resource", lambda *args: None)
    monkeypatch.setattr(
        vm_ha_cloud,
        "allocation_observation",
        lambda identifier, allocation: SimpleNamespace(owner=next(owners)),
    )
    cloud.select_owner(allocation_id="allocation-a", name="gw-0", nic_name="eth0")
    assert [label for label, _ in submitted] == [
        "repair-owner-detach-gw-1-eth0",
        "repair-owner-attach-gw-0-eth0",
    ]
    assert [request.request_type for _, request in submitted] == ["UpdateInstanceRequest"] * 2
    assert base64.b64decode(submitted[0][1].protobuf) == _legacy_alias_update(members["gw-1"], [])
    assert base64.b64decode(submitted[1][1].protobuf) == _legacy_alias_update(
        members["gw-0"], ["allocation-a"]
    )
