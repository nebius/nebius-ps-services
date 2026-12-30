"""Composed receipts use real local journals and generated Compute requests."""

import json
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from test_security_group_apply import cloud  # noqa: F401

from nebius_vpngw.apply_approval import digest
from nebius_vpngw.deploy import ha_command, ha_members
from nebius_vpngw.deploy import security_group_apply as sg
from nebius_vpngw.deploy.apply_command import CommandJournal
from nebius_vpngw.deploy.vm_ha_lifecycle import (
    VMHALifecycleStatus,
    vm_ha_passive_replacement_binding_key,
    vm_ha_passive_replacement_effect,
)


@pytest.fixture
def context(request, tmp_path):
    state, manager = request.getfixturevalue("cloud")
    parent = CommandJournal("project-a", "gateway-a", root=tmp_path / "parent")
    child = sg.AttachmentJournal("project-a", "gateway-a", root=tmp_path / "child")
    observed = sg.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    command = ha_command.create(
        parent,
        scope="a" * 64,
        artifact="f" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
        approval="c" * 64,
        runtime_scope="d" * 64,
        report={"kind": "apply-convergence"},
        attachment_plan=observed,
    )
    return state, manager, command, child, observed


def lifecycle(command, **changes):
    bindings = {
        "runtime-command-execution": command.execution_id,
        "runtime-command-approval": json.dumps(
            {
                "schema": "nebius-vpngw.apply-approval.v1",
                "approval": command.approval,
                "scope": command.intent["runtime_scope"],
            }
        ),
        "heartbeat-upgrade-artifact": command.plan.artifact_sha256,
    }
    bindings.update(changes)
    return NS(
        status=VMHALifecycleStatus.ACTIVE,
        project_id=command.plan.project_id,
        gateway_name=command.plan.gateway_name,
        members=(NS(compute_id="compute-a"),),
        transaction=NS(resource_bindings=bindings, pending_effect=None),
        record_sha256="e" * 64,
    )


def resume(command, **changes):
    return ha_command.resume(
        command.journal,
        **{
            "scope": "a" * 64,
            "artifact": "f" * 64,
            "action_scope": "b" * 64,
            "targets": ("compute-a",),
            **changes,
        },
    )


def test_prerequisites_survive_parent_publication_and_precede_runtime(context):
    _state, _manager, original, _child, _observed = context
    credentials = {"action": "create", "project_id": "project-a"}
    trust = {"targets": {"gateway-a-0": "gateway-a-0"}}
    command = ha_command.create(
        original.journal,
        scope="a" * 64,
        artifact="f" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
        approval="c" * 64,
        runtime_scope="d" * 64,
        report={"kind": "apply-convergence"},
        attachment_plan=None,
        credentials=credentials,
        node_ids=("node-a",),
        ssh=trust,
    )
    with command.journal:
        command.begin()
    before = command.journal.path.read_bytes()
    recovered = resume(command)
    assert recovered is not None
    assert recovered.runtime.targets == ("compute-a",)
    assert recovered.bindings["credentials"] == credentials
    assert recovered.bindings["ssh"] == trust
    assert ha_command.pending_prerequisites(command.journal)["bindings"] == recovered.bindings
    assert command.journal.path.read_bytes() == before
    with command.journal:
        recovered.begin()
        recovered.start_prerequisite("credentials")
        recovered.journal.verified("credentials", {"enrollment": "verified"})
        recovered.start_prerequisite("ssh")
        recovered.journal.verified("ssh", {"trust": "verified"})
        recovered.start_runtime()
        recovered.verify_runtime(lifecycle(recovered))
        recovered.journal.complete()
    assert command.journal.pending() is None


def test_runtime_cannot_start_before_credential_receipt(context):
    _state, _manager, original, _child, _observed = context
    command = ha_command.create(
        original.journal,
        scope="a" * 64,
        artifact="f" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
        approval="c" * 64,
        runtime_scope="d" * 64,
        report={"kind": "apply-convergence"},
        attachment_plan=None,
        credentials={"action": "create"},
        node_ids=("node-a",),
    )
    with command.journal:
        command.begin()
        before = command.journal.path.read_bytes()
        with pytest.raises(ValueError, match="Apply command journal is invalid"):
            command.start_runtime()
        assert command.journal.path.read_bytes() == before


def test_composite_approval_and_terminal_response_loss_keep_execution_identity(context):
    state, manager, command, child, observed = context
    assert not command.journal.root.exists()
    with command.journal:
        command.begin()
        command.start_runtime()
        command.verify_runtime(lifecycle(command))
        command.journal.started("attachments")
        with child:
            child.begin(
                observed,
                scope="a" * 64,
                approval=command.approval,
                operation_id=command.execution_id,
            )
            sg.update_member(manager, child, "gateway-a-0")
            child.state["transaction"].update(phase="complete", verified=["gateway-a-0"])
            child.save()
    current = sg.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    recovered = resume(command)
    assert recovered.approval != digest({"scope": "a" * 64, "attachments": observed})
    before = child.path.read_bytes()
    recovered.execute_attachments(
        manager,
        Mock(),
        {},
        (),
        child,
        lifecycle=lifecycle(command),
        verify_ha=Mock(),
        observed=current,
    )
    assert state.effects == 1
    assert child.path.read_bytes() == before
    assert command.journal.pending() is None
    before = command.journal.path.read_bytes()
    assert resume(command) is None
    assert command.journal.path.read_bytes() == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", "0" * 64),
        ("artifact", "0" * 64),
        ("action_scope", "0" * 64),
        ("targets", ("foreign-compute",)),
    ],
)
def test_new_scope_cannot_inherit_pending_command(context, field, value):
    _state, _manager, command, _child, _observed = context
    with command.journal:
        command.begin()
    before = command.journal.path.read_bytes()
    with pytest.raises(RuntimeError):
        resume(command, **{field: value})
    assert command.journal.path.read_bytes() == before


@pytest.mark.parametrize(
    "mutation", ["execution", "artifact", "approval", "member", "pending", "status"]
)
def test_historical_or_nonterminal_lifecycle_cannot_settle_runtime(context, mutation):
    _state, _manager, command, _child, _observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
        observed = lifecycle(command)
        if mutation in {"execution", "artifact", "approval"}:
            key = {
                "execution": "runtime-command-execution",
                "artifact": "heartbeat-upgrade-artifact",
                "approval": "runtime-command-approval",
            }[mutation]
            observed.transaction.resource_bindings[key] = "0" * 64
        elif mutation == "member":
            observed.members[0].compute_id = "foreign-compute"
        elif mutation == "pending":
            observed.transaction.pending_effect = "some-effect"
        else:
            observed.status = VMHALifecycleStatus.ACTIVATING
        with pytest.raises(RuntimeError, match="terminal lifecycle"):
            command.verify_runtime(observed)
        assert command.journal.pending()["progress"]["runtime"] == "started"


@pytest.mark.parametrize(
    "drift",
    [
        None,
        "timeout",
        "approval",
        "no-approvals",
        "retired",
        "missing-effect",
        "foreign",
        "gap",
        "role",
    ],
)
@pytest.mark.parametrize("kind", ["provisioning", "migration"])
def test_provisioning_completes_only_for_exact_failed_passive_successors(context, drift, kind):
    _, _, original, _, _ = context
    nodes = tuple(
        NS(
            instance_name=f"gateway-a-{i}",
            node_id=f"node-{i}",
            instance_index=i,
            role=role,
            compute_id=None,
            disk_id=None,
            network_interface_name="eth0",
            network_interface_subnet_id="subnet-a",
            binding_complete=True,
        )
        for i, role in enumerate(("active", "passive"))
    )
    created = {node.instance_name for node in nodes}
    if kind == "migration":
        nodes[0].compute_id, nodes[0].disk_id = "vm-0", "disk-0"
        created.remove(nodes[0].instance_name)
    members = ha_members.intent(nodes, created=created)
    command = ha_command.create(
        original.journal,
        scope="a" * 64,
        artifact="f" * 64,
        action_scope="b" * 64,
        targets=ha_members.targets(members),
        approval="c" * 64,
        runtime_scope="d" * 64,
        report={"kind": kind},
        attachment_plan=None,
        members=members,
        artifact_key="heartbeat-initial-artifact",
    )
    with command.journal:
        command.begin()
        command.start_runtime()
    command = resume(command, targets=ha_members.targets(members))
    assert command is not None
    with command.journal:
        command.begin()
        state = lifecycle(command)
        state.record_version = 4
        state.members = nodes
        tx = state.transaction
        tx.accepted_cloud_operation_id = tx.observation_guard = None
        tx.approval_digest = "c" * 64
        raw = tx.resource_bindings
        raw["heartbeat-initial-artifact"] = raw.pop("heartbeat-upgrade-artifact")
        effects = []
        for i, node in enumerate(nodes):
            name = node.instance_name
            raw[f"compute:{name}"] = node.compute_id = f"vm-{i}"
            raw[f"disk:{name}"] = node.disk_id = f"disk-{i}"
            if name in created:
                effects.extend([f"provision-{name}-boot-disk", f"provision-{name}-compute"])
        target = nodes[0] if drift == "role" else nodes[1]
        name = target.instance_name
        for cycle in (1, 3 if drift == "gap" else 2):
            effects.append(f"verify-{cycle}-bootstrap-timeout-{name}")
            for action in (
                "intent",
                "delete-compute",
                "delete-boot-disk",
                "create-boot-disk",
                "create-compute",
            ):
                effects.append(vm_ha_passive_replacement_effect(name, cycle, action))
            fields = {
                "approval": str(cycle) * 64,
                "retired-compute": target.compute_id,
                "retired-disk": target.disk_id,
                "compute": f"new-vm-{cycle}",
                "disk": f"new-disk-{cycle}",
            }
            for kind, value in fields.items():
                raw[vm_ha_passive_replacement_binding_key(kind, name, cycle)] = value
            target.compute_id, target.disk_id = fields["compute"], fields["disk"]
        if drift == "timeout":
            effects.remove(f"verify-1-bootstrap-timeout-{name}")
        elif drift == "approval":
            raw[vm_ha_passive_replacement_binding_key("approval", name, 1)] = tx.approval_digest
        elif drift == "no-approvals":
            for cycle in (1, 2):
                del raw[vm_ha_passive_replacement_binding_key("approval", name, cycle)]
        elif drift == "retired":
            raw[vm_ha_passive_replacement_binding_key("retired-disk", name, 2)] = "foreign"
        elif drift == "missing-effect":
            effects.pop()
        elif drift == "foreign":
            target.compute_id = "foreign"
        tx.completed_effects = tuple(effects)
        assert not ha_members.verify_lineage(state, members)  # No extra replan authority.
        if drift:
            with pytest.raises(RuntimeError, match="terminal lifecycle"):
                command.verify_runtime(state)
            assert command.journal.pending()["progress"]["runtime"] == "started"
        else:
            command.verify_runtime(state)
    if not drift:
        _check_passive_attachments(state, context, command)


def _check_passive_attachments(state, context, command):
    from nebius_vpngw.deploy.apply_diagnostics import VerifiedRuntimeDrift

    _, manager, _, child, observed = context
    active, passive = state.members
    template = deepcopy(observed["members"]["gateway-a-0"])
    template["desired"] = deepcopy(template["before"])
    frozen = {
        "desired_ids": ["sg-a"],
        "members": {
            active.instance_name: {**deepcopy(template), "compute_id": active.compute_id},
            passive.instance_name: {**deepcopy(template), "compute_id": "new-vm-1"},
        },
    }
    current = deepcopy(frozen)
    current["members"][passive.instance_name]["compute_id"] = passive.compute_id

    def verify(plan, observation, approval="2" * 64, name=passive.instance_name):
        def inspect(actual_manager, names, ids):
            assert actual_manager is manager
            assert set(names) == {active.instance_name, passive.instance_name}
            assert ids == ("sg-a",)
            return deepcopy(observation)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sg, "inspect_plan", inspect)
            ha_members.require_provisioning_attachments(manager, plan, state, (name, approval))

    original = deepcopy(frozen)
    verify(frozen, current)
    assert frozen == original
    verify(current, current)
    partial = deepcopy(frozen)
    del partial["members"][passive.instance_name]
    verify(partial, current)

    with pytest.raises(RuntimeError, match="approved passive"):
        verify(frozen, current, approval="1" * 64)
    with pytest.raises(RuntimeError, match="approved passive"):
        verify(frozen, current, name=active.instance_name)
    invalid_reads = []
    for member in (active, passive):
        foreign = deepcopy(current)
        foreign["members"][member.instance_name]["compute_id"] = "foreign"
        with pytest.raises(RuntimeError, match="foreign Compute"):
            verify(frozen, foreign)
        missing = deepcopy(current)
        del missing["members"][member.instance_name]
        with pytest.raises(RuntimeError, match="inventory"):
            verify(frozen, missing)
        invalid_reads.extend((missing, foreign))
    stale = deepcopy(frozen)
    stale["members"][passive.instance_name]["compute_id"] = "vm-1"
    with pytest.raises(RuntimeError, match="drifted"):
        verify(stale, current)
    for key in ("explicit_ids", "effective_ids", "subnet_id", "network_id", "name"):
        drift = deepcopy(current)
        nic = drift["members"][passive.instance_name]
        nic["before"][0][key] = ["foreign"] if key.endswith("_ids") else "foreign"
        with pytest.raises(RuntimeError, match="membership"):
            verify(frozen, drift)
        nic["desired"] = deepcopy(nic["before"])
        with pytest.raises(RuntimeError, match="drifted"):
            verify(frozen, drift)
        with pytest.raises(RuntimeError, match="drifted"):
            verify(partial, drift)
    extra = deepcopy(current)
    attachment = extra["members"][passive.instance_name]
    attachment["before"].append({**attachment["before"][0], "name": "eth1"})
    attachment["desired"] = deepcopy(attachment["before"])
    with pytest.raises(RuntimeError, match="drifted"):
        verify(partial, extra)

    def settle(observation):
        recovered = resume(command, targets=command.runtime.targets)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sg, "inspect_plan", lambda *_: deepcopy(observation))
            recovered.execute_attachments(
                manager, Mock(), {}, (), child, lifecycle=state, verify_ha=Mock(), observed=current
            )

    changed = deepcopy(current)
    changed["members"][passive.instance_name]["before"][0]["explicit_ids"] = []
    with pytest.raises(VerifiedRuntimeDrift):
        command.attachment_plan(changed, None)
    for final_read in (*invalid_reads, changed, extra):
        with pytest.raises(RuntimeError):
            settle(final_read)
        assert command.journal.pending()["progress"]["runtime"] == "verified"
    settle(current)
    assert command.journal.pending() is None


def test_uncertain_attachment_is_not_settled_by_desired_readback(context):
    state, manager, command, child, observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
        command.verify_runtime(lifecycle(command))
        command.journal.started("attachments")
        with child:
            child.begin(
                observed,
                scope="a" * 64,
                approval=command.approval,
                operation_id=command.execution_id,
            )
            state.timeout = True
            with pytest.raises(TimeoutError):
                sg.update_member(manager, child, "gateway-a-0")
        current = sg.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
        assert not sg.changed(current)
        with pytest.raises(RuntimeError, match="terminal attachment"):
            command.finish_attachments(child.read_transaction(), current)
        assert command.journal.pending() is not None
        foreign = deepcopy(child.read_transaction())
        foreign["operation_id"] = "0" * 32
        with pytest.raises(RuntimeError, match="another HA command"):
            command.attachment_plan(current, foreign)


def test_verified_runtime_never_admits_new_runtime_drift(context):
    from nebius_vpngw.deploy.recovery import Invocation, advice

    _state, _manager, command, _child, _observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
        command.verify_runtime(lifecycle(command))
    with pytest.raises(RuntimeError, match="separately reviewed") as caught:
        ha_command.require_runtime_scope(resume(command), command.intent["runtime_scope"])
    invocation = Invocation(command="apply")
    for report in (
        advice(invocation, caught.value),
        advice(invocation, codes=("predicate-verified-ha-runtime-drift",)),
    ):
        assert report.reason_code == "verified-ha-runtime-drift"
        assert "apply --repair" in report.next_action
    assert command.journal.pending()["progress"]["runtime"] == "verified"


@pytest.mark.parametrize("publication_loss", [False, True])
def test_reviewed_successor_archives_exact_parent_and_resumes_publication_loss(
    context, monkeypatch, publication_loss
):
    _state, _manager, command, child, observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
    original = command.journal.path.read_bytes()
    old_execution = command.journal.pending()["execution_id"]
    failed = lifecycle(command)
    failed.status = VMHALifecycleStatus.ACTIVATING
    failed.transaction.accepted_cloud_operation_id = None
    proposal = ha_command.reviewed_successor(
        command.journal.snapshot(),
        lifecycle=failed,
        kind="corrective-release",
        old_scope="a" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
        attachment_child=None,
    )
    successor = ha_command.create(
        command.journal,
        scope="0" * 64,
        artifact="1" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
        approval="2" * 64,
        runtime_scope="3" * 64,
        report={"kind": "corrective-release"},
        attachment_plan=observed,
        successor=proposal,
    )
    save = command.journal.save

    def lose_response():
        save()
        raise TimeoutError("published successor")

    with command.journal:
        if publication_loss:
            with monkeypatch.context() as patcher:
                patcher.setattr(command.journal, "save", lose_response)
                with pytest.raises(TimeoutError):
                    successor.begin()
        else:
            successor.begin()
    assert (
        command.journal.root / "history" / (proposal["predecessor"] + ".json")
    ).read_bytes() == original
    selected = ha_command.resume(
        command.journal,
        scope="0" * 64,
        artifact="1" * 64,
        action_scope="b" * 64,
        targets=("compute-a",),
    )
    before = command.journal.path.read_bytes()
    with command.journal:
        selected.begin()
        assert selected.execution_id != old_execution
    assert command.journal.path.read_bytes() == before


def test_reviewed_successor_refuses_uncertain_attachment_operation(context):
    state, manager, command, child, observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
    with child:
        child.begin(
            observed, scope="a" * 64, approval=command.approval, operation_id=command.execution_id
        )
        state.timeout = True
        with pytest.raises(TimeoutError):
            sg.update_member(manager, child, "gateway-a-0")
    failed = lifecycle(command)
    failed.status = VMHALifecycleStatus.ACTIVATING
    failed.transaction.accepted_cloud_operation_id = None
    before = command.journal.path.read_bytes(), child.path.read_bytes()
    with pytest.raises(RuntimeError, match="Settle pending attachment"):
        ha_command.reviewed_successor(
            command.journal.snapshot(),
            lifecycle=failed,
            kind="corrective-release",
            old_scope="a" * 64,
            action_scope="b" * 64,
            targets=("compute-a",),
            attachment_child=child.read_transaction(),
        )
    assert (command.journal.path.read_bytes(), child.path.read_bytes()) == before


def test_composite_prerequisite_uses_public_approval_from_real_command(context):
    from nebius_vpngw.deploy.ha_composite import prerequisite_matches

    _state, _manager, command, _child, _observed = context
    with command.journal:
        command.begin()
    checkpoint = command.journal.snapshot()
    assert checkpoint["transaction"]["approval"] != command.approval
    assert prerequisite_matches(checkpoint, {"prerequisite": command.approval})
    assert not prerequisite_matches(
        checkpoint, {"prerequisite": checkpoint["transaction"]["approval"]}
    )


def test_second_interrupted_successor_preserves_every_artifact_and_execution(context):
    _state, _manager, command, _child, _observed = context
    with command.journal:
        command.begin()
        command.start_runtime()
    executions = {command.execution_id}
    for revision in ("1", "2"):
        previous = command.journal.snapshot()
        original = command.journal.path.read_bytes()
        failed = lifecycle(command)
        failed.status = VMHALifecycleStatus.ACTIVATING
        failed.transaction.accepted_cloud_operation_id = None
        proposal = ha_command.reviewed_successor(
            previous,
            lifecycle=failed,
            kind="corrective-release",
            old_scope=command.plan.configuration_sha256,
            action_scope="b" * 64,
            targets=("compute-a",),
            attachment_child=None,
        )
        next_command = ha_command.create(
            command.journal,
            scope=digest(["scope", revision]),
            artifact=revision * 64,
            action_scope="b" * 64,
            targets=("compute-a",),
            approval=digest(["approval", revision]),
            runtime_scope=digest(["runtime", revision]),
            report={"kind": "corrective-release"},
            attachment_plan=None,
            successor=proposal,
        )
        with next_command.journal:
            next_command.begin()
            next_command.start_runtime()
        assert (
            command.journal.root / "history" / (digest(previous) + ".json")
        ).read_bytes() == original
        assert previous["transaction"]["plan"]["artifact_sha256"] == command.plan.artifact_sha256
        assert next_command.execution_id not in executions
        executions.add(next_command.execution_id)
        command = next_command
    assert len(executions) == 3
