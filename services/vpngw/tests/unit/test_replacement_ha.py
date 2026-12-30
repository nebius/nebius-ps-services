from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from nebius.api.nebius.compute.v1 import IPAlias
from test_replacement_ordinary import instance
from test_vm_ha_prepared_replacement import (
    active_state,
    membership_evidence,
    plan,
    replacement_member,
)
from tests.sdk_boundary import cloud_client

from nebius_vpngw.deploy import replacement_ha as ha
from nebius_vpngw.deploy.replacement_cloud import Cloud
from nebius_vpngw.deploy.replacement_ha_runtime import Runtime
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStore
from nebius_vpngw.nebius import observations


@pytest.mark.parametrize("locked", [True, False, None])
def test_replacement_status_binds_the_expected_apply_operation(monkeypatch, locked):
    obj = Runtime.__new__(Runtime)
    obj.operation = "e" * 64
    obj.ports = SimpleNamespace(
        access=Mock(return_value=(None, object())), instances={"gateway-0": object()}
    )
    obj.command = Mock(return_value={})
    validate = Mock()
    monkeypatch.setattr(ha.cli, "_validate_vm_ha_agent_status", validate)
    member = SimpleNamespace(compute_id="compute-0", instance_name="gateway-0")
    obj.status(member, object(), locked=locked)
    assert validate.call_args.kwargs["expected_apply_locked"] is locked
    assert validate.call_args.kwargs.get("expected_operation_id") == (
        obj.operation if locked is not None else None
    )


def test_policy_comparison_excludes_only_generation_metadata_and_runtime_binding():
    base = {
        "connections": [{"tunnels": [{"psk": "fixture-only", "remote_public_ip": "192.0.2.4"}]}],
        "vm_ha": {
            "cluster_id": "cluster",
            "node": {"node_id": "node"},
            "generation": {"generation_id": "old"},
            "readiness": {},
            "runtime_binding": {},
        },
    }
    changed = {
        **base,
        "vm_ha": {
            **base["vm_ha"],
            "generation": {"generation_id": "new"},
            "runtime_binding": {"nodes": [{"compute_id": "new"}]},
        },
    }
    assert ha.policy(base) == ha.policy(changed)
    changed["connections"] = [
        {"tunnels": [{"psk": "different-fixture", "remote_public_ip": "192.0.2.4"}]}
    ]
    assert ha.policy(base) != ha.policy(changed)
    changed = {**base, "vm_ha": {**base["vm_ha"], "node": {"node_id": "other-node"}}}
    assert ha.policy(base) != ha.policy(changed)


def test_cloud_source_digest_allows_only_exact_shared_alias_and_public_pin_changes():
    source = instance()
    before = ha.spec_digest(observations.instance(source), "shared")
    source.spec.network_interfaces[0].aliases = [IPAlias(allocation_id="shared")]
    assert ha.spec_digest(observations.instance(source), "shared") == before
    source.spec.network_interfaces[0].subnet_id = "foreign-subnet"
    assert ha.spec_digest(observations.instance(source), "shared") != before
    source.spec.network_interfaces[0].aliases = [IPAlias(allocation_id="foreign-alias")]
    with pytest.raises(RuntimeError, match="unrelated secondary"):
        ha.spec_digest(observations.instance(source), "shared")


def test_ha_replacement_rejects_incompatible_wheel_before_planning(tmp_path, monkeypatch):
    from nebius_vpngw.deploy import replacement_ordinary, vm_ha_package

    monkeypatch.setattr(replacement_ordinary, "resolve_ssh_client_auth", Mock())
    artifact = Mock(side_effect=vm_ha_package.VMHAAgentWheelMismatch("package owner"))
    monkeypatch.setattr(vm_ha_package, "artifact", artifact)
    ssh = Mock()
    ssh._build_wheel.return_value = tmp_path / "candidate.whl"
    with pytest.raises(vm_ha_package.VMHAAgentWheelMismatch, match="package owner"):
        ha.HAReplacement(
            Mock(),
            ssh,
            SimpleNamespace(vm_ha=object()),
            (SimpleNamespace(hostname="gateway-0", config_yaml="test config"),),
            {"gateway_group": {"vm_spec": {}}},
            config_path=tmp_path / "gateway.yaml",
        )
    artifact.assert_called_once_with(ssh._build_wheel.return_value, "test config")


def state_journal(base):
    mapping = plan(base)
    mapping["ha"] = {
        "lifecycle": base.to_dict(),
        "current_members": [item.to_dict() for item in base.members],
    }
    return SimpleNamespace(state={"transaction": {"plan": mapping, "results": {}}}, save=Mock())


def ports(path):
    obj = ha.HAReplacement.__new__(ha.HAReplacement)
    obj.store = VMHALifecycleStore(path)
    obj.state = None
    return obj


def completed_journal(base=None, *, legacy=False):
    base = base or active_state()
    journal = state_journal(base)
    if base.transaction.approval_kind == ha.lifecycle.KIND:
        journal.state["transaction"]["plan"]["operation_id"] = base.record_sha256
    state = ha.lifecycle.start(
        base,
        journal.state["transaction"]["plan"],
        current_members=base.members,
        desired_digest=journal.state["transaction"]["plan"]["configuration_sha256"],
    )
    if legacy:
        # Older v4 releases persisted only the immediately preceding membership.
        bindings = dict(state.transaction.resource_bindings)
        bindings.pop(ha.lifecycle.PRIMARY_ORIGIN)
        state = replace(
            state, transaction=replace(state.transaction, resource_bindings=tuple(bindings.items()))
        )
    chain = [state.to_dict()]
    owner, old = sorted(state.members, key=lambda item: not item.alias_allocation_ids)

    def ordered(*members):
        return tuple(sorted(members, key=lambda item: item.instance_index))

    candidate = replacement_member(old)
    state = ha.lifecycle.advance(
        state,
        members=ordered(owner, candidate),
        evidence=membership_evidence(old, candidate, owner),
    )
    chain.append(state.to_dict())
    former = replace(owner, alias_allocation_ids=(), compute_revision="15")
    candidate = replace(candidate, alias_allocation_ids=("shared",), compute_revision="16")
    state = ha.lifecycle.advance(
        state,
        members=ordered(former, candidate),
        evidence={
            "kind": "promotion",
            "owner_compute_id": candidate.compute_id,
            "canonical_promotion_sha256": "8" * 64,
        },
    )
    chain.append(state.to_dict())
    replacement = replacement_member(former)
    state = ha.lifecycle.advance(
        state,
        members=ordered(replacement, candidate),
        evidence=membership_evidence(former, replacement, candidate),
    )
    chain.append(state.to_dict())
    state = ha.lifecycle.advance(
        state,
        members=state.members,
        evidence={
            "kind": "complete",
            "verified_member_ids": sorted(member.compute_id for member in state.members),
        },
    )
    chain.append(state.to_dict())
    journal.state["bindings"] = {
        m.instance_name: {
            "compute_id": m.compute_id,
            "disk_id": m.disk_id,
            "operation_id": state.transaction.operation_id,
        }
        for m in state.members
    }
    journal.state["transaction"].update(phase="complete", results={"ha-lifecycle": chain})
    return journal, state


@pytest.mark.parametrize("existing", [False, True])
def test_completed_ha_resume_loads_state_before_proof_and_only_then_restores_sidecar(
    tmp_path, monkeypatch, existing
):
    journal, expected = completed_journal()
    target = ports(tmp_path / "gateway.yaml")
    if existing:
        target._lifecycle(journal)
        target.state = None  # A subsequent CLI process starts without in-memory state.
    write = Mock(wraps=target.store.write_verified)
    monkeypatch.setattr(target.store, "write_verified", write)

    def verify(obj, checkpoint):
        assert obj.state == expected
        write.assert_not_called()
        return {"verified": True}

    monkeypatch.setattr(ha.OrdinaryReplacement, "terminal_receipt", verify)
    assert target.terminal_receipt(journal) == {"verified": True}
    assert write.call_count == (0 if existing else 5)
    journal.save.assert_not_called()
    write.reset_mock()
    assert target.terminal_receipt(journal) == {"verified": True}
    write.assert_not_called()


def test_completed_ha_failed_terminal_proof_never_publishes_lifecycle(tmp_path, monkeypatch):
    journal, _ = completed_journal()
    target = ports(tmp_path / "gateway.yaml")
    write = Mock(wraps=target.store.write_verified)
    monkeypatch.setattr(target.store, "write_verified", write)
    monkeypatch.setattr(
        ha.OrdinaryReplacement,
        "terminal_receipt",
        Mock(side_effect=RuntimeError("service unknown")),
    )
    with pytest.raises(RuntimeError, match="service unknown"):
        target.terminal_receipt(journal)
    write.assert_not_called()
    journal.save.assert_not_called()


def test_terminal_runtime_observation_does_not_add_a_post_completion_member_record(monkeypatch):
    from copy import deepcopy

    from nebius_vpngw.deploy import replacement_ha_runtime

    journal, _ = completed_journal()
    journal.state["transaction"].update(member=2, approval="a" * 64)
    before = deepcopy(journal.state)
    monkeypatch.setattr(replacement_ha_runtime.VMHAAgentArtifact, "from_wheel", Mock())
    Runtime(SimpleNamespace(wheel=object()), journal)
    assert journal.state == before
    journal.save.assert_not_called()


def test_ha_lifecycle_write_ahead_recovers_after_store_failure_and_on_new_operator(
    tmp_path, monkeypatch
):
    base = active_state()
    journal = state_journal(base)
    first = ports(tmp_path / "original.yaml")
    first.store.write_verified(base)
    first._lifecycle(journal)
    owner, old = first.state.members
    candidate = replacement_member(old)
    real_write = first.store.write_verified
    monkeypatch.setattr(
        first.store, "write_verified", Mock(side_effect=OSError("simulated disk interruption"))
    )
    with pytest.raises(OSError):
        first.transition(
            journal,
            revision=2,
            members=(owner, candidate),
            evidence=membership_evidence(old, candidate, owner),
        )
    assert len(journal.state["transaction"]["results"]["ha-lifecycle"]) == 2
    monkeypatch.setattr(first.store, "write_verified", real_write)
    first._lifecycle(journal)
    assert first.state.transaction.revision == 2
    second = ports(tmp_path / "new-operator.yaml")
    second._lifecycle(journal)
    assert second.state == first.state
    assert (
        second.store.read(
            expected_project_id=base.project_id, expected_gateway_name=base.gateway_name
        )
        == first.state
    )


def test_local_foreign_lifecycle_is_never_overwritten_by_bundle(tmp_path):
    base = active_state()
    journal = state_journal(base)
    target = ports(tmp_path / "gateway.yaml")
    foreign = replace(
        base, transaction=replace(base.transaction, operation_id="different-existing-operation")
    )
    target.store.write_verified(foreign)
    with pytest.raises(RuntimeError, match="differs"):
        target._lifecycle(journal)
    assert (
        target.store.read(
            expected_project_id=base.project_id, expected_gateway_name=base.gateway_name
        )
        == foreign
    )


def test_failed_pair_fence_cannot_stop_or_retire_source(monkeypatch):
    obj = ha.HAReplacement.__new__(ha.HAReplacement)
    obj.services = cloud_client()
    obj._prepared = Mock(return_value={})
    cloud = Mock(spec=Cloud)
    cloud.completed.return_value = None
    monkeypatch.setattr(ha, "Cloud", lambda *a, **kw: cloud)
    runtime = Mock(spec=Runtime)
    runtime.fence_sources.side_effect = RuntimeError("owner writer did not quiesce")
    monkeypatch.setattr(ha, "Runtime", lambda *args: runtime)
    base = active_state()
    journal = state_journal(base)
    journal.state["transaction"]["member"] = 0
    journal.project = base.project_id
    journal.state["transaction"]["plan"]["routes"] = []
    with pytest.raises(RuntimeError, match="quiesce"):
        obj.execute(journal, step="stop-old", effect_id="effect")
    cloud.stop.assert_not_called()
    cloud.retire.assert_not_called()


def test_source_locks_are_nonowner_first_and_reproved_on_retry():
    base = active_state()
    owner, standby = base.members
    events = []
    ssh = SimpleNamespace(
        install_vm_ha_apply_lock=lambda address, cfg, local, **kw: (
            events.append(("lock", cfg.hostname)) or SimpleNamespace()
        ),
        stop_vm_ha_mutation_services=lambda address, logical, local: events.append(
            ("drain", logical)
        ),
    )
    from nebius_vpngw.deploy.ssh_push import VMHAApplyLockReceipt

    ssh.install_vm_ha_apply_lock = lambda address, cfg, local, **kw: (
        events.append(("lock", cfg.hostname))
        or VMHAApplyLockReceipt("cluster", cfg.hostname, "b" * 64, "a" * 64, "c" * 64)
    )
    obj = Runtime.__new__(Runtime)
    obj.record = {}
    obj.operation = "a" * 64
    obj.journal = SimpleNamespace(save=Mock())
    obj.ports = SimpleNamespace(
        members=lambda *a, **kw: base.members,
        runtime_binding=lambda *a, **kw: object(),
        owner=lambda members: owner,
        access=lambda compute, name: (None, SimpleNamespace(address=name)),
        ssh=ssh,
        instances={
            item.instance_name: SimpleNamespace(hostname=item.instance_name)
            for item in base.members
        },
        local={},
    )
    obj.fence_sources()
    assert events == [
        ("lock", standby.instance_name),
        ("drain", standby.instance_name),
        ("lock", owner.instance_name),
        ("drain", owner.instance_name),
    ]
    events.clear()
    obj.fence_sources()
    assert events == [("drain", standby.instance_name), ("drain", owner.instance_name)]


def test_activation_binds_owner_package_to_fenced_operation(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from dataclasses import asdict

    from nebius_vpngw.deploy.ssh_push import SSHPush

    base = active_state()
    owner, peer = base.members
    host = owner.instance_name
    runtime = Runtime.__new__(Runtime)
    runtime.index = 0
    runtime.operation = "a" * 64
    runtime.tx = {"plan": {"operation_id": "b" * 32}, "approval": "c" * 64}
    runtime.artifact = SimpleNamespace(sha256="d" * 64)
    runtime.journal = SimpleNamespace(root=tmp_path)
    binding = SimpleNamespace(cluster_id=base.cluster_id, generation_id="e" * 64)
    expected = dict(
        cluster_id=binding.cluster_id,
        node_id=owner.node_id,
        generation_id=binding.generation_id,
        operation_id=runtime.operation,
    )
    _, lock = SSHPush._vm_ha_apply_lock_payload(**expected)
    runtime.record = {"locks": {host: asdict(lock)}}
    runtime.config = Mock(
        return_value={
            "config": {"vm_ha": {"runtime_binding": {"nodes": [{"compute_id": owner.compute_id}]}}}
        }
    )
    ssh = Mock()
    ssh.ensure_vm_ha_agent_package.side_effect = RuntimeError("package boundary")
    runtime.ports = SimpleNamespace(
        members=lambda *a, **kw: base.members,
        runtime_binding=lambda *a, **kw: binding,
        owner=lambda members: owner,
        access=lambda compute, name: (None, SimpleNamespace(address=name)),
        instances={
            m.instance_name: SimpleNamespace(hostname=m.instance_name, vm_ha_node=m)
            for m in (owner, peer)
        },
        local={},
        ssh=ssh,
    )
    monkeypatch.setattr(runtime, "_package_scope", lambda: nullcontext("budget"))
    with pytest.raises(RuntimeError, match="package boundary"):
        runtime.activate()
    ssh.ensure_vm_ha_agent_package.assert_called_once_with(
        host,
        runtime.ports.instances[host],
        {},
        artifact=runtime.artifact,
        recovery="budget",
        checkpoint_conversion={**expected, "host_id": host},
    )
    ssh.clear_vm_ha_apply_lock.assert_not_called()
    runtime.record["locks"][host]["operation_id"] = "f" * 64
    with pytest.raises(RuntimeError, match="owner apply lock"):
        runtime.activate()
    assert ssh.ensure_vm_ha_agent_package.call_count == 1


def test_package_budget_survives_both_swaps_and_portable_resume(tmp_path):
    from nebius_vpngw.deploy.activation_recovery import Diagnosis, DiagnosticFailure
    from nebius_vpngw.deploy.package_reservation import SCOPE, admit, read
    from nebius_vpngw.deploy.replacement import Journal, Member, Plan, digest

    mapping = plan(active_state())
    approved = Plan(**{**mapping, "members": tuple(Member(**m) for m in mapping["members"])})

    def journal(folder):
        return Journal(approved.project_id, approved.gateway_name, root=tmp_path / folder)

    def runtime(j):
        obj = Runtime.__new__(Runtime)
        obj.journal = j
        obj.tx = j.state["transaction"]
        obj.index = obj.tx["member"]
        obj.operation = digest([obj.tx["approval"], obj.index, "ha-pair-apply"])
        obj.artifact = SimpleNamespace(sha256=approved.artifact_sha256)
        return obj

    with journal("first") as j:
        j.start(approved, digest(mapping))
        with runtime(j)._package_scope() as recovery:
            first = SCOPE.get()
            request = {
                "action": "prepare-guarded",
                "package": {"host": "owner", "predecessor": {"version": "old"}},
                "expected": None,
            }
            saved = admit(request, "5" * 64)
            recovery.initial("packages-owner", state="started")
            recovery.initial("packages-owner", state="verified")
            for num in (1, 2, 3):
                attempt = recovery.reserve("packages-owner", Diagnosis("packages", str(num) * 64))
                recovery.transition(recovery.transition(attempt, "dispatched"), "failed")
        with runtime(j)._package_scope():
            assert SCOPE.get() == first
        with journal("handoff") as imported:
            imported.import_bundle(j.bundle)
            with runtime(imported)._package_scope():
                assert read(*SCOPE.get(), "owner") == saved
                from nebius_vpngw.deploy.apply_diagnostics import PackageReservationConflict

                request["package"]["predecessor"]["version"] = "new"
                with pytest.raises(PackageReservationConflict):
                    admit(request, "5" * 64)
        j.state["transaction"]["member"] += 1
        j.save()
        bundle = j.bundle
        history = j.state["transaction"]["results"]["ha-package-recovery"]
        latest = history[-1]
        rollback = dict(latest["attempts"][-1], state="dispatched")
        for invalid in (
            history[0],
            dict(latest, initial={}),
            dict(latest, attempts=latest["attempts"][:-1] + [rollback]),
        ):
            history.append(invalid)
            with pytest.raises(ValueError, match="checkpoint structure"):
                j.validate(j.state)
            history.pop()
        del j.state["transaction"]["results"]["ha-package-recovery"]
        with pytest.raises(ValueError, match="checkpoint structure"):
            j.validate(j.state)
    assert SCOPE.get() is None
    for folder in ("first", "second"):
        with journal(folder) as j:
            j.import_bundle(bundle)
            with runtime(j)._package_scope() as resumed:
                assert SCOPE.get()[1:] != first[1:]
                assert read(*SCOPE.get(), "owner") is None
                assert len(resumed.history()) == 3
                with pytest.raises(DiagnosticFailure, match="exhausted"):
                    resumed.reserve("packages-owner", Diagnosis("packages", "4" * 64))
            assert SCOPE.get() is None


@pytest.fixture
def activated_pair(monkeypatch):
    from dataclasses import asdict

    from nebius_vpngw.deploy import replacement_ha_runtime as runtime_module
    from nebius_vpngw.deploy.ssh_push import VMHAApplyLockReceipt

    base = active_state()
    owner, candidate = base.members
    obj = Runtime.__new__(Runtime)
    obj.index = 0
    obj.operation = "c" * 64
    obj.record = {
        "owner-staged": True,
        "candidate-guard-released": True,
        "owner-adoption": True,
        "activated:" + owner.instance_name: True,
        "activated:" + candidate.instance_name: True,
        "mtls-finalized": True,
        "policy-verified": True,
        "locks": {},
    }
    for member in base.members:
        obj.record["locks"][member.instance_name] = asdict(
            VMHAApplyLockReceipt(base.cluster_id, member.node_id, "b" * 64, "c" * 64, "d" * 64)
        )
    obj.journal = SimpleNamespace(save=Mock())
    binding = SimpleNamespace(generation_id="b" * 64)
    ssh = Mock()
    ports = SimpleNamespace(
        members=lambda *a, **kw: base.members,
        runtime_binding=lambda *a, **kw: binding,
        owner=lambda members: owner,
        access=lambda compute, name: (None, SimpleNamespace(address=name)),
        ssh=ssh,
        instances={
            item.instance_name: SimpleNamespace(hostname=item.instance_name)
            for item in base.members
        },
        local={},
        require_owner=Mock(),
    )
    obj.ports = ports
    obj.artifact = SimpleNamespace(sha256="e" * 64)
    from nebius_vpngw.deploy.replacement import digest

    for member in base.members:
        obj.record["runtime-released:" + member.instance_name] = digest(
            [obj.operation, member.compute_id, obj.artifact.sha256]
        )
    obj.status = Mock(return_value={"apply_locked": False})
    obj.wait = Mock(return_value={})
    mtls = Mock(return_value=SimpleNamespace(operation_id=None))
    monkeypatch.setattr(runtime_module.cli, "_prepare_vm_ha_managed_mtls", mtls)
    return obj, base, owner, candidate


def test_activation_retry_after_unlock_does_not_restart_or_relock_pair(activated_pair):
    obj, base, owner, candidate = activated_pair
    ports, ssh = obj.ports, obj.ports.ssh
    assert obj.activate()["compute_id"] == candidate.compute_id
    ssh.clear_vm_ha_apply_lock.assert_not_called()
    ssh.install_vm_ha_apply_lock.assert_not_called()
    ssh.push_config_and_reload.assert_not_called()
    assert ports.require_owner.call_count == 2
    assert obj.wait.call_count == 2
    assert all(obj.record["unlocked:" + member.instance_name] for member in base.members)


def test_release_runtime_before_unlock_and_retry_on_incomplete_receipt(activated_pair, monkeypatch):
    from nebius_vpngw.deploy import ordinary_apply

    obj, base, owner, candidate = activated_pair
    del obj.record["mtls-finalized"]
    for member in base.members:
        del obj.record["runtime-released:" + member.instance_name]
    finalized = Mock()
    monkeypatch.setattr(ha.cli, "_finalize_vm_ha_managed_mtls", finalized)
    release = Mock(side_effect=[{"status": "released"}, {"status": "pending"}])
    monkeypatch.setattr(ordinary_apply, "remote", release)
    obj.status.return_value = {"apply_locked": True}
    with pytest.raises(RuntimeError, match="runtime release"):
        obj.activate()
    obj.ports.ssh.clear_vm_ha_apply_lock.assert_not_called()
    finalized.assert_not_called()
    assert "mtls-finalized" not in obj.record
    assert all(call.kwargs["locked"] for call in obj.wait.call_args_list)
    release.side_effect = None
    release.return_value = {"status": "released"}
    assert obj.activate()["compute_id"] == candidate.compute_id
    assert [call.args[1] for call in release.call_args_list] == [
        owner.instance_name,
        candidate.instance_name,
        candidate.instance_name,
    ]
    assert all(
        call.args[4] == {"action": "release-runtime", "artifact": obj.artifact.sha256}
        for call in release.call_args_list
    )
    finalized.assert_called_once()
    assert obj.ports.ssh.clear_vm_ha_apply_lock.call_count == len(base.members)


@pytest.mark.parametrize("receipt", [False, None, "other"])
def test_wrong_runtime_release_receipt_cannot_unlock(activated_pair, monkeypatch, receipt):
    from nebius_vpngw.deploy import ordinary_apply

    obj, _, owner, _ = activated_pair
    del obj.record["mtls-finalized"]
    obj.record["runtime-released:" + owner.instance_name] = receipt
    release = Mock(return_value={"status": "released"})
    monkeypatch.setattr(ordinary_apply, "remote", release)
    monkeypatch.setattr(ha.cli, "_finalize_vm_ha_managed_mtls", Mock())
    with pytest.raises(RuntimeError, match="release receipt"):
        obj.activate()
    release.assert_not_called()
    obj.ports.ssh.clear_vm_ha_apply_lock.assert_not_called()


def test_activation_never_unlocks_candidate_before_owner_is_proven(activated_pair):
    obj, _, owner, candidate = activated_pair
    ssh = obj.ports.ssh
    obj.status = Mock(return_value={"apply_locked": True})
    obj.wait = Mock(side_effect=RuntimeError("route receipt not proven"))
    with pytest.raises(RuntimeError, match="route receipt"):
        obj.activate()
    assert ssh.clear_vm_ha_apply_lock.call_count == 1
    assert ssh.clear_vm_ha_apply_lock.call_args.args[0] == owner.instance_name
    assert "unlocked:" + candidate.instance_name not in obj.record


@pytest.fixture
def final_pair(activated_pair, monkeypatch):
    """Both new guests are locked. Only the promoted first candidate has the alias."""
    from nebius_vpngw.deploy import ordinary_apply, replacement_ha_runtime

    runtime, _, owner, standby = activated_pair
    runtime.index = 1
    runtime.artifact = SimpleNamespace(sha256="a" * 64)
    del runtime.record["mtls-finalized"]
    for item in (owner, standby):
        del runtime.record["runtime-released:" + item.instance_name]
    runtime.status.return_value = {"apply_locked": True}
    runtime.tx = {
        "approval": "c" * 64,
        "operations": {},
        "member": 1,
        "plan": {
            "operation_id": "b" * 64,
            "members": [{"logical_name": m.instance_name} for m in (owner, standby)],
            "vm_ha": True,
        },
        "results": {
            "0:prepare": {"compute_id": owner.compute_id},
            "1:prepare": {"compute_id": standby.compute_id},
        },
    }
    runtime.journal.state = {"transaction": runtime.tx}
    runtime.ports.services = cloud_client()
    monkeypatch.setattr(ordinary_apply, "remote", Mock(return_value={"status": "released"}))
    monkeypatch.setattr(replacement_ha_runtime.cli, "_finalize_vm_ha_managed_mtls", Mock())
    instances = {}
    writes = []
    settled = {}
    for member in (owner, standby):
        vm = instance()
        vm.metadata.id = member.compute_id
        vm.metadata.name = member.instance_name
        vm.metadata.resource_version = int(member.compute_revision)
        vm.metadata.labels = Cloud(None, runtime.journal).labels(member.instance_name, "committed")
        instances[member.compute_id] = vm
    instances[owner.compute_id].spec.network_interfaces[0].aliases = [
        IPAlias(allocation_id="shared")
    ]

    def mutate(cloud, label, request):
        assert request.request_type == "UpdateInstanceRequest"
        vm = instances[request.resource_id]
        assert request.facts.resource_version == vm.metadata.resource_version
        assert label == "complete-candidate"
        assert cloud.member_index == (0 if vm.metadata.id == owner.compute_id else 1)
        writes.append((vm.metadata.id, runtime.ports.ssh.clear_vm_ha_apply_lock.call_count))
        vm.metadata.name = request.name
        vm.metadata.labels = dict(request.facts.labels)
        vm.metadata.resource_version += 1
        settled[cloud.member_index, label] = vm.metadata.id

    monkeypatch.setattr(
        Cloud,
        "get_instance",
        lambda self, identifier, **kwargs: observations.instance(instances[identifier], **kwargs),
    )
    monkeypatch.setattr(
        Cloud, "completed", lambda self, label: settled.get((self.member_index, label))
    )
    monkeypatch.setattr(Cloud, "mutate", mutate)
    runtime.ports.owner = lambda members: replace(
        owner, compute_revision=str(instances[owner.compute_id].metadata.resource_version)
    )
    return runtime, owner, standby, instances, writes


def test_promoted_owner_publication_precedes_unlock_and_finish_only_updates_standby(final_pair):
    from nebius_vpngw.deploy.replacement_binding import ReplacementPending, admit

    runtime, owner, standby, instances, writes = final_pair
    runtime.activate()
    assert writes == [(owner.compute_id, 0)]
    with pytest.raises(ReplacementPending):
        admit(observations.instance(instances[standby.compute_id]), standby.instance_name)
    # Final publication uses the original per-member receipt even on a retry.
    target = ha.HAReplacement.__new__(ha.HAReplacement)
    target.services = runtime.ports.services
    target._serving = Mock()
    target._verify_access = lambda journal, index: (
        None,
        SimpleNamespace(
            hostname=(owner, standby)[index].instance_name,
            compute_id=(owner, standby)[index].compute_id,
        ),
        {},
    )
    target.request = Mock()
    for _ in range(2):
        ha.OrdinaryReplacement.finish(target, runtime.journal)
    assert writes == [(owner.compute_id, 0), (standby.compute_id, 2)]
    for member in (owner, standby):
        admit(observations.instance(instances[member.compute_id]), member.instance_name)


@pytest.mark.parametrize("index", [0, 1])
def test_finish_never_updates_an_unlocked_ha_owner(final_pair, index):
    runtime, owner, standby, instances, writes = final_pair
    member = (owner, standby)[index]
    instances[member.compute_id].spec.network_interfaces[0].aliases = [
        IPAlias(allocation_id="shared")
    ]
    cloud = Cloud(None, runtime.journal, member_index=index)
    with pytest.raises(RuntimeError, match="owner"):
        cloud.rename(
            member.compute_id,
            member.instance_name,
            logical=member.instance_name,
            role="active",
            label="complete-candidate",
        )
    assert writes == []


def test_locked_owner_publication_rechecks_epoch_and_resumes_without_another_write(
    final_pair, monkeypatch
):
    runtime, owner, _, instances, writes = final_pair
    ssh = runtime.ports.ssh
    monkeypatch.setattr(ha.cli, "_vm_ha_mtls_agent_evidence_matches", lambda *_: True)
    old_epoch = owner.compute_revision
    stale = True

    def wait(member, binding, predicate, *, locked):
        if not locked:
            return {}
        ssh.clear_vm_ha_apply_lock.assert_not_called()
        observed = {
            "data_plane_mode": "passive",
            "heartbeat": {"peer_v6_fresh": True},
            "observed_owner_node_id": owner.node_id,
            "ownership_re_read_exact": True,
            "ownership_epoch": old_epoch
            if stale
            else str(instances[member.compute_id].metadata.resource_version),
        }
        if not predicate(observed):
            raise RuntimeError("stale epoch")
        return observed

    runtime.wait.side_effect = wait
    with pytest.raises(RuntimeError, match="stale epoch"):
        runtime.activate()
    assert writes == [(owner.compute_id, 0)]
    ssh.clear_vm_ha_apply_lock.assert_not_called()
    stale = False
    runtime.activate()
    assert writes == [(owner.compute_id, 0)]
    assert ssh.clear_vm_ha_apply_lock.call_count == 2


@pytest.mark.parametrize("drift", ["lock", "owner", "revision", "binding", "peer"])
def test_locked_publication_rejects_drift_before_writing(final_pair, drift):
    runtime, owner, standby, instances, writes = final_pair
    if drift == "lock":
        runtime.wait.side_effect = [{}, RuntimeError("wrong lock")]
    elif drift == "owner":
        runtime.tx["results"]["0:prepare"]["compute_id"] = "other"
    elif drift == "revision":
        runtime.ports.require_owner.side_effect = lambda *_: setattr(
            instances[owner.compute_id].metadata, "resource_version", 99
        )
    else:
        member = owner if drift == "binding" else standby
        instances[member.compute_id].metadata.labels = {}
    with pytest.raises(RuntimeError, match="lock|promotion|revision|binding|publication"):
        runtime.activate()
    assert writes == []
    runtime.ports.ssh.clear_vm_ha_apply_lock.assert_not_called()


def test_settled_publication_must_belong_to_the_same_compute(final_pair, monkeypatch):
    runtime, owner, standby, _, writes = final_pair
    monkeypatch.setattr(Cloud, "completed", lambda self, label: standby.compute_id)
    cloud = Cloud(None, runtime.journal, member_index=0)
    with pytest.raises(RuntimeError, match="different Compute"):
        cloud.rename(
            owner.compute_id,
            owner.instance_name,
            logical=owner.instance_name,
            role="active",
            label="complete-candidate",
        )
    assert not writes


@pytest.mark.parametrize("drift", ["release", "epoch", "owner", "label"])
def test_interrupted_finalization_reproves_owner_before_unlock(final_pair, drift):
    runtime, owner, _, instances, writes = final_pair
    runtime.status.side_effect = RuntimeError("crash after finalization")
    with pytest.raises(RuntimeError, match="crash"):
        runtime.activate()
    assert runtime.record["mtls-finalized"] is True
    runtime.status.side_effect = None
    if drift == "release":
        del runtime.record["runtime-released:" + owner.instance_name]
    elif drift == "epoch":
        instances[owner.compute_id].metadata.resource_version += 1
    elif drift == "label":
        instances[owner.compute_id].metadata.labels = {}
    else:
        runtime.tx["results"]["0:prepare"]["compute_id"] = "another"
    with pytest.raises(RuntimeError, match="receipt|publication|promotion"):
        runtime.activate()
    assert writes == [(owner.compute_id, 0)]
    runtime.ports.ssh.clear_vm_ha_apply_lock.assert_not_called()


def test_partial_release_cannot_replace_the_observed_publication_epoch(final_pair, monkeypatch):
    from nebius_vpngw.deploy import ordinary_apply

    runtime, owner, _, instances, writes = final_pair
    remote = Mock(side_effect=[{"status": "released"}, {"status": "pending"}])
    monkeypatch.setattr(ordinary_apply, "remote", remote)
    with pytest.raises(RuntimeError, match="runtime release"):
        runtime.activate()
    original = runtime.record["published-owner-revision"]
    instances[owner.compute_id].metadata.resource_version += 1
    remote.side_effect = None
    remote.return_value = {"status": "released"}
    with pytest.raises(RuntimeError, match="publication revision"):
        runtime.activate()
    assert runtime.record["published-owner-revision"] == original
    assert writes == [(owner.compute_id, 0)]
    assert remote.call_count == 2
    runtime.ports.ssh.clear_vm_ha_apply_lock.assert_not_called()
