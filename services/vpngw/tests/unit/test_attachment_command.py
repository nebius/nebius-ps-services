from copy import deepcopy
from functools import partial
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_security_group_apply import cloud  # noqa: F401 -- shared generated-SDK fixture

from nebius_vpngw import apply_approval
from nebius_vpngw.deploy import (
    attachment_command,
    ordinary_apply,
    ordinary_command,
    ordinary_replan,
    security_group_apply,
)
from nebius_vpngw.deploy.apply_command import CommandJournal, ReplanReady
from nebius_vpngw.deploy.apply_plan import CommandPlan, Effect
from nebius_vpngw.deploy.ssh_policy import SSHTrustPolicy
from nebius_vpngw.nebius.mutations import message_bytes


@pytest.fixture
def context(request, tmp_path):
    state, manager = request.getfixturevalue("cloud")
    parent = CommandJournal("project-a", "gateway-a", root=tmp_path / "command")
    child = security_group_apply.AttachmentJournal(
        "project-a", "gateway-a", root=tmp_path / "child"
    )
    observed = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    return state, manager, parent, child, observed


def inspect(parent, observed, child=None, **changes):
    return attachment_command.inspect(
        parent,
        observed=observed,
        child=child,
        **{"scope": "a" * 64, "artifact": "f" * 64, **changes},
    )


def test_preview_is_pure_and_unchanged_has_no_command(context):
    _state, manager, parent, child, observed = context
    assert inspect(parent, observed).approval == security_group_apply.digest(
        {
            "scope": "a" * 64,
            "attachments": observed,
        }
    )
    unchanged = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-a",))
    assert inspect(parent, unchanged) is None
    assert not parent.root.exists() and not child.root.exists()


def test_completed_child_response_loss_finishes_parent_without_repeating_effects(context):
    state, manager, parent, child, observed = context
    command = inspect(parent, observed)
    with parent:
        command.begin()
    with child:
        child.begin(
            observed,
            scope=command.scope,
            approval=command.approval,
            operation_id=command.execution_id,
        )
        security_group_apply.update_member(manager, child, "gateway-a-0")
        child.state["transaction"].update(phase="complete", verified=["gateway-a-0"])
        child.save()
    before = child.path.read_bytes()
    current = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    command = inspect(parent, current, child.read_transaction())
    assert command.completed_child and command.resumed
    command.execute(
        manager,
        Mock(),
        {},
        (),
        child,
        verify_ha=Mock(side_effect=AssertionError("repeated mutation")),
    )
    assert child.path.read_bytes() == before
    assert state.effects == 1
    assert parent.pending() is None
    before = parent.path.read_bytes(), child.path.read_bytes()
    assert inspect(parent, current, child.read_transaction()) is None
    assert (parent.path.read_bytes(), child.path.read_bytes()) == before


def test_another_pending_command_cannot_authorize_attachment_only_apply(context):
    _state, _manager, parent, _child, observed = context
    with parent:
        parent.begin(
            CommandPlan(
                parent.project,
                parent.gateway,
                "a" * 64,
                "f" * 64,
                (Effect("ha", "ha-lifecycle", "apply", ("compute-a",), "b" * 64, "c" * 64, True),),
            )
        )
    before = parent.path.read_bytes()
    with pytest.raises(RuntimeError, match="does not authorize"):
        inspect(parent, observed)
    assert parent.path.read_bytes() == before


@pytest.mark.parametrize("drift", ["scope", "artifact", "member", "desired"])
def test_pending_attachment_scope_cannot_expand(context, drift):
    _state, _manager, parent, child, observed = context
    command = inspect(parent, observed)
    with parent:
        command.begin()
    with child:
        child.begin(
            observed,
            scope=command.scope,
            approval=command.approval,
            operation_id=command.execution_id,
        )
    changed = deepcopy(observed)
    options = {}
    if drift in {"scope", "artifact"}:
        options[drift] = "b" * 64
    elif drift == "member":
        changed["members"]["gateway-a-0"]["compute_id"] = "foreign-compute"
    else:
        changed["desired_ids"] = ["sg-other"]
    before = parent.path.read_bytes(), child.path.read_bytes()
    with pytest.raises(RuntimeError):
        inspect(parent, changed, child.read_transaction(), **options)
    assert (parent.path.read_bytes(), child.path.read_bytes()) == before


def test_desired_readback_does_not_complete_accepted_unsettled_child(context):
    state, manager, parent, child, observed = context
    command = inspect(parent, observed)
    with parent:
        command.begin()
        with child:
            child.begin(
                observed,
                scope=command.scope,
                approval=command.approval,
                operation_id=command.execution_id,
            )
            state.timeout = True
            with pytest.raises(TimeoutError):
                security_group_apply.update_member(manager, child, "gateway-a-0")
        current = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
        assert not security_group_apply.changed(current)
        with pytest.raises(RuntimeError, match="terminal child"):
            command.finish(child.read_transaction(), current)
    assert parent.pending() is not None
    assert next(iter(child.read_transaction()["operations"].values()))["status"] == "accepted"


def test_new_repair_cannot_reuse_previous_completed_child_after_parent_begin_loss(context):
    state, manager, parent, child, observed = context
    first = inspect(parent, observed)
    with parent:
        first.begin()
        with child:
            child.begin(
                observed,
                scope=first.scope,
                approval=first.approval,
                operation_id=first.execution_id,
            )
            security_group_apply.update_member(manager, child, "gateway-a-0")
            child.state["transaction"].update(phase="complete", verified=["gateway-a-0"])
            child.save()
        first.finish(
            child.read_transaction(),
            security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",)),
        )
    from nebius.api.nebius.compute.v1 import SecurityGroup

    # Independent external drift creates a new repair, not a retry of the first.
    state.instance.spec.network_interfaces[0].security_groups = [SecurityGroup(id="sg-a")]
    state.instance.metadata.resource_version += 1
    current = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
    second = inspect(parent, current, child.read_transaction())
    with parent:
        second.begin()  # Process stops before the new child starts.
    resumed = inspect(parent, current, child.read_transaction())
    assert resumed.resumed
    assert not resumed.completed_child
    with parent:
        resumed.begin()
        assert resumed.execution_id != first.execution_id
        with child:
            child.begin(
                current,
                scope=resumed.scope,
                approval=resumed.approval,
                operation_id=resumed.execution_id,
            )
            security_group_apply.update_member(manager, child, "gateway-a-0")
            child.state["transaction"].update(phase="complete", verified=["gateway-a-0"])
            child.save()
        final = security_group_apply.inspect_plan(manager, ("gateway-a-0",), ("sg-b",))
        resumed.finish(child.read_transaction(), final)
    assert state.effects == 2
    before = parent.path.read_bytes(), child.path.read_bytes()
    assert inspect(parent, final, child.read_transaction()) is None
    assert (parent.path.read_bytes(), child.path.read_bytes()) == before


@pytest.fixture
def retained_apply(context, tmp_path, monkeypatch):
    """Run the ordinary apply journals and Compute owner with an offline guest boundary."""
    state, manager, parent, child, _ = context
    name = "gateway-a-0"
    targets = manager.inspect_ordinary_targets((name,))
    instances = (SimpleNamespace(hostname=name, vm_ha_node=None),)
    pins = tmp_path / "known_hosts"
    pins.write_bytes(b"retained gateway host pin")
    policy = SSHTrustPolicy(pins, sha256(pins.read_bytes()).hexdigest())
    ssh = SimpleNamespace(_ssh_policy=policy)
    installed = sha256(b"installed wheel").hexdigest()
    guest_completion = None
    config_digest = apply_approval.digest({"retained": name})
    monkeypatch.setattr(
        security_group_apply,
        "guest_identity",
        lambda *_: {"boot": "guest-boot", "config": config_digest, "binding": None},
    )

    def prepare(wheel, groups):
        artifact = sha256(wheel).hexdigest()
        local = {"security_groups": list(groups)}
        journal = CommandJournal(parent.project, parent.gateway, root=parent.root)
        attachment = security_group_apply.AttachmentJournal(
            child.project, child.gateway, root=child.root
        )
        pinned = ordinary_command.package_manifests(
            journal, local=local, targets=targets, artifact=artifact
        )
        if pinned:
            assert pinned[name]["wheel_sha256"] == artifact
        guest = SimpleNamespace(
            noop=artifact == installed,
            manifest=pinned.get(name, {"wheel_sha256": artifact, "config_sha256": config_digest}),
            observation={"boot_id": "guest-boot", "runtime_pending": None},
        )
        observed = security_group_apply.inspect_plan(manager, (name,), groups)
        pending = attachment.pending()
        scope = apply_approval.digest(
            {"desired": local, "artifact": artifact, "project": parent.project}
        )
        if pending:
            observed = security_group_apply.resume_plan(observed, pending, scope=scope)
        command = ordinary_command.inspect(
            journal,
            local=local,
            targets=targets,
            plans={name: guest},
            attachments=observed,
            attachment_pending=pending,
            attachment_completed=attachment.read_transaction(),
            artifact_sha256=artifact,
        )

        def execute():
            nonlocal installed, guest_completion
            with journal:
                command.begin()
                guest_key = ordinary_command.guest_key(name)
                if not guest.noop:
                    journal.started(guest_key)
                    installed = artifact
                    guest_completion = {
                        "approval": apply_approval.bind(command.approval, command.plan.mapping()),
                        "manifest": apply_approval.manifest_identity(guest.manifest),
                    }
                    journal.verified(guest_key, guest_completion)
                journal.started("attachments")
                execution = journal.state["transaction"]["execution_id"]
                security_group_apply.execute(
                    manager,
                    ssh,
                    observed,
                    local,
                    instances,
                    attachment,
                    scope=scope,
                    approval=command.approval,
                    operation_id=execution,
                    command_journal=journal,
                    refresh_ssh_policy=lambda: policy,
                )
                journal.verified("attachments", {"approval": command.approval})
                journal.complete()
            return execution

        return command, execute

    for kind in ("Enrollment", "Route", "Trust", "Provisioning", "Replacement"):
        owner = kind + "Journal"
        monkeypatch.setattr(
            ordinary_replan, owner, partial(getattr(ordinary_replan, owner), root=tmp_path / kind)
        )
    monkeypatch.setattr(
        ordinary_replan,
        "AttachmentJournal",
        partial(security_group_apply.AttachmentJournal, root=child.root),
    )
    monkeypatch.setattr(
        ordinary_replan,
        "Handoff",
        lambda *_: SimpleNamespace(inspect=lambda: {"authority": None, "journal": None}),
    )
    monkeypatch.setattr(
        ordinary_apply,
        "remote",
        lambda *_: {
            "observation": {"boot_id": "guest-boot", "runtime_completion": guest_completion}
        },
    )

    def replacement(wheel, groups):
        local = {"security_groups": list(groups)}
        return ordinary_replan.inspect(
            CommandJournal(parent.project, parent.gateway, root=parent.root),
            ssh=ssh,
            instances=instances,
            local=local,
            targets=targets,
            artifact=sha256(wheel).hexdigest(),
            attachment_factory=lambda _: {
                "manager": manager,
                "ssh": ssh,
                "instances": instances,
                "local": local,
                "targets": targets,
                "refresh_ssh_policy": lambda: policy,
            },
        )

    return state, parent, child, prepare, replacement


def test_attachment_cycle_uses_new_keys_for_same_compute_and_security_group(retained_apply):
    state, _, _, prepare, _ = retained_apply
    approvals = []
    executions = []
    for groups in (("sg-a", "sg-b"), ("sg-a",), ("sg-a", "sg-b")):
        command, execute = prepare(b"installed wheel", groups)
        assert [effect.key for effect in command.plan.effects] == ["attachments"]
        approvals.append(command.approval)
        executions.append(execute())
        assert [
            group.id for group in state.instance.spec.network_interfaces[0].security_groups
        ] == list(groups)
    requests, keys = zip(*state.requests, strict=True)
    assert approvals[0] == approvals[2]
    assert len(set(executions)) == len(set(keys)) == state.effects == 3
    assert {request.metadata.id for request in requests} == {"compute-a"}
    assert message_bytes(requests[0].spec) == message_bytes(requests[2].spec)


@pytest.mark.parametrize("failure", ["lose_receipt", "timeout"])
def test_retained_upgrades_keep_pending_write_identity_across_wheel_change(retained_apply, failure):
    state, parent, child, prepare, replacement = retained_apply
    first, execute_first = prepare(b"wheel v2", ("sg-a", "sg-b"))
    effects = ["ordinary-runtime", "security-groups"]
    assert [effect.owner for effect in first.plan.effects] == effects
    first_execution = execute_first()

    second, execute_second = prepare(b"wheel v3", ("sg-a",))
    assert [effect.owner for effect in second.plan.effects] == effects
    setattr(state, failure, True)
    with pytest.raises(TimeoutError):
        execute_second()
    original = parent.pending()
    ((pending_key, pending_receipt),) = child.pending()["operations"].items()
    request, sent_key = state.requests[-1]
    assert pending_key == sent_key
    assert original["execution_id"] != first_execution
    assert pending_receipt["status"] == ("intent" if failure == "lose_receipt" else "accepted")

    before = (parent.path.read_bytes(), child.path.read_bytes())
    with pytest.raises(RuntimeError, match="Pending ordinary apply requires its original"):
        prepare(b"wheel v4", ("sg-a",))
    settlement = replacement(b"wheel v4", ("sg-a", "sg-b"))
    assert settlement.pending_attachments is not None
    assert (parent.path.read_bytes(), child.path.read_bytes()) == before
    assert len(state.requests) == 2

    state.timeout = False
    with pytest.raises(ReplanReady):
        settlement.retire(replacement(b"wheel v4", ("sg-a", "sg-b")))
    assert parent.pending()["execution_id"] == original["execution_id"]
    assert child.read_transaction() is None
    if failure == "lose_receipt":
        retried, retry_key = state.requests[-1]
        assert len(state.requests) == 3 and retry_key == sent_key
        assert message_bytes(retried) == message_bytes(request)
        assert state.lookups == []
    else:
        assert len(state.requests) == 2
        assert state.lookups == [pending_receipt["cloud_operation_id"]]
    assert state.effects == 2

    retirement = replacement(b"wheel v4", ("sg-a", "sg-b"))
    retirement.retire(replacement(b"wheel v4", ("sg-a", "sg-b")))
    assert parent.pending() is None
    third, execute_third = prepare(b"wheel v4", ("sg-a", "sg-b"))
    assert [effect.owner for effect in third.plan.effects] == effects
    third_execution = execute_third()
    assert len({first_execution, original["execution_id"], third_execution}) == 3
    assert len({key for _, key in state.requests}) == state.effects == 3
    assert {request.metadata.id for request, _ in state.requests} == {"compute-a"}
    assert not prepare(b"wheel v4", ("sg-a", "sg-b"))[0].plan.effects
