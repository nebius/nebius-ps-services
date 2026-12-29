"""Exercise the HA CLI adapter with pinned transport replaced at its boundary."""

from __future__ import annotations

import base64
import json
import subprocess
from types import SimpleNamespace

import pytest
import yaml

from nebius_vpngw import cli
from nebius_vpngw.agent.vm_ha.tunnels import CAPABILITY, EXCLUSIVE_BGP_CAPABILITY, SCHEMA
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus


@pytest.fixture
def command_context(monkeypatch, tmp_path):
    authority = {
        "cluster": "cluster",
        "owner": "owner",
        "allocation": "allocation",
        "epoch": "epoch",
        "incarnation": 1,
        "generation": "a" * 64,
    }
    members = [
        SimpleNamespace(
            node_id=node,
            name=node,
            condition="exact",
            record={
                "controller_capabilities": [CAPABILITY, EXCLUSIVE_BGP_CAPABILITY],
                "apply_locked": False,
                "observed_owner_node_id": "owner",
                "data_plane_mode": "active",
                "cluster_id": authority["cluster"],
                "allocation_id": authority["allocation"],
                "ownership_epoch": authority["epoch"],
                "generation_id": authority["generation"],
                "route_reconciliation": {"ownership_incarnation": 1},
            },
        )
        for node in ("owner", "standby")
    ]
    inspection = SimpleNamespace(
        project_id="project",
        gateway_name="gateway",
        ssh_context=object(),
        targets={m.name: m.name for m in members},
        snapshot=SimpleNamespace(
            lifecycle_state=SimpleNamespace(status=VMHALifecycleStatus.ACTIVE, transaction=None),
            authority=SimpleNamespace(condition="exact", owner_node_id="owner"),
            members=members,
        ),
        plan=SimpleNamespace(
            iter_instance_configs=lambda: [
                SimpleNamespace(
                    vm_ha_node=SimpleNamespace(node_id="owner"),
                    config_yaml=yaml.safe_dump(
                        {
                            "connections": [
                                {
                                    "name": "site",
                                    "routing_mode": "bgp",
                                    "tunnels": [{"name": "preferred"}, {"name": "backup"}],
                                }
                            ]
                        }
                    ),
                )
            ]
        ),
    )
    context = SimpleNamespace(
        inspection=inspection,
        authority=authority,
        calls=[],
        requests=[],
        installed_capabilities={
            name: [CAPABILITY, EXCLUSIVE_BGP_CAPABILITY] for name in ("owner", "standby")
        },
        verb="failover",
        late=False,
        submit_timeout=False,
        poll_timeout=False,
        statuses=[
            {
                "schema": SCHEMA,
                "authority": dict(authority),
                "operation": {"id": "operation", "phase": "succeeded"},
            }
        ],
        path=tmp_path / "config.yaml",
    )
    clock = [0.0]
    monkeypatch.setattr(cli, "_inspect_vm_ha_command_status", lambda *a, **k: inspection)
    monkeypatch.setattr(cli, "_status_ssh_target_command", lambda *a, target, **k: ["ssh", target])
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    def run(argv, **kwargs):
        context.calls.append(argv)
        command = argv[-1]
        if command.endswith("--agent-capabilities"):
            result = {"features": context.installed_capabilities[argv[1]]}
        elif "--vm-ha-tunnel-request " in command:
            request = json.loads(base64.b64decode(command.split()[-1]))
            assert argv[1] == "owner"
            assert request == {"authority": authority, "verb": context.verb, "target": "backup"}
            context.requests.append(request)
            if context.submit_timeout:
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            result = {"operation_id": "operation"}
        else:
            assert command.endswith("--vm-ha-tunnel-status") and argv[1] == "owner"
            if context.poll_timeout:
                clock[0] += kwargs["timeout"]
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            if context.late and len(context.statuses) == 1:
                clock[0] += context.late
            result = context.statuses.pop(0) if len(context.statuses) > 1 else context.statuses[0]
        return SimpleNamespace(returncode=0, stdout=json.dumps(result))

    monkeypatch.setattr(cli.subprocess, "run", run)
    return context


@pytest.mark.parametrize("source", ["reported", "installed"])
def test_tunnel_command_rejects_missing_member_capability_before_submission(
    command_context, source, capsys
):
    context = command_context
    if source == "reported":
        context.inspection.snapshot.members[1].record["controller_capabilities"] = []
    else:
        context.installed_capabilities["standby"] = []
    with pytest.raises(RuntimeError, match="capability"):
        cli._ha_tunnel_command(context.path, "failover", "backup")
    assert context.requests == []
    if source == "installed":
        assert [call[1] for call in context.calls] == ["owner", "standby"]
    assert "Tunnel failover verified" not in capsys.readouterr().out


def test_tunnel_command_rejects_standby_target_before_submission(command_context):
    with pytest.raises(ValueError, match="not on the current owner"):
        cli._ha_tunnel_command(command_context.path, "failover", "standby-tunnel")
    assert command_context.requests == []


@pytest.mark.parametrize(
    ("outcome", "message"),
    [("authority", "authority changed"), ("superseded", "superseded"), ("failed", "target-failed")],
)
def test_tunnel_command_never_reports_unverified_completion(
    command_context, outcome, message, capsys
):
    context = command_context
    status = context.statuses[0]
    if outcome == "authority":
        status["authority"]["incarnation"] += 1
    elif outcome == "superseded":
        status["operation"]["id"] = "different-operation"
    else:
        status["operation"].update(phase="failed", result="target-failed")
    with pytest.raises(RuntimeError, match=message):
        cli._ha_tunnel_command(context.path, "failover", "backup")
    assert len(context.requests) == 1
    assert "Tunnel failover verified" not in capsys.readouterr().out


@pytest.mark.parametrize("boundary", ["submit", "poll"])
def test_tunnel_command_timeout_does_not_cancel_or_resubmit(command_context, boundary, capsys):
    context = command_context
    setattr(context, f"{boundary}_timeout", True)
    with pytest.raises(RuntimeError, match="outstanding"):
        cli._ha_tunnel_command(context.path, "failover", "backup")
    assert len(context.requests) == 1
    assert all("cancel" not in call[-1] for call in context.calls)
    assert "Tunnel failover verified" not in capsys.readouterr().out


def test_tunnel_command_waits_for_mailbox_admission_then_exact_success(command_context, capsys):
    context = command_context
    context.statuses.insert(0, {"pending_request": {"id": "operation", "result": "outstanding"}})
    cli._ha_tunnel_command(context.path, "failover", "backup")
    assert len(context.requests) == 1
    assert "Tunnel failover verified" in capsys.readouterr().out


@pytest.mark.parametrize(
    "case",
    [
        "exact",
        "old-incarnation",
        "foreign-cluster",
        "missing-receipt",
        "malformed-receipt",
        "malformed-authority",
        "boolean-incarnation",
    ],
)
def test_tunnel_status_requires_complete_current_authority(command_context, monkeypatch, case):
    import io

    from rich.console import Console
    from tests.unit.test_ha_tunnel_selection import config

    context = command_context
    owner = context.inspection.snapshot.members[0]
    owner.record.update(node_id="owner", route_reconciliation={"ownership_incarnation": 2})
    authority = {**context.authority, "incarnation": 2}
    if case == "old-incarnation":
        authority["incarnation"] = 1
    elif case == "foreign-cluster":
        authority["cluster"] = "other-cluster"
    elif case == "missing-receipt":
        owner.record.pop("route_reconciliation")
    elif case == "malformed-receipt":
        owner.record["route_reconciliation"] = {"ownership_incarnation": "2"}
    elif case == "malformed-authority":
        authority = []
    elif case == "boolean-incarnation":
        authority["incarnation"] = True
    state = {
        "schema": SCHEMA,
        "authority": authority,
        "selected": {"site": "backup"},
        "health": {"site": "healthy"},
        "operation": {"connection": "site", "result": "verified"},
    }
    monkeypatch.setattr(
        cli.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=json.dumps(state)),
    )
    plan = SimpleNamespace(
        iter_instance_configs=lambda: [
            SimpleNamespace(
                hostname="owner",
                config_yaml=yaml.safe_dump(config("bgp")),
            )
        ]
    )
    output = io.StringIO()
    cli._render_ha_tunnel_selection(
        Console(file=output, color_system=None, width=200),
        context.inspection.snapshot,
        plan,
        context.inspection.ssh_context,
        context.inspection.targets,
    )
    rendered = output.getvalue()
    if case == "exact":
        assert all(word in rendered for word in ("backup", "healthy", "verified"))
        assert "unavailable" not in rendered
    else:
        assert "HA tunnel selection is unavailable" in rendered
        assert "verified" not in rendered and "healthy" not in rendered


@pytest.mark.parametrize("missing", ["installed", "reported"])
def test_named_bgp_requires_exclusive_capability_on_both_members(command_context, missing):
    context = command_context
    if missing == "installed":
        context.installed_capabilities["standby"] = [CAPABILITY]
    else:
        context.inspection.snapshot.members[1].record["controller_capabilities"] = [CAPABILITY]
    with pytest.raises(RuntimeError, match="exclusive BGP capability"):
        cli._ha_tunnel_command(context.path, "failover", "preferred")
    assert not context.requests


@pytest.mark.parametrize("missing", ["installed", "reported"])
def test_bgp_preference_needs_both_members_before_mailbox(command_context, missing):
    from nebius_vpngw.ha_tunnel_policy import PREFERENCE_CAPABILITY

    ctx = command_context
    for member in ctx.inspection.snapshot.members:
        if missing != "installed" or member.node_id != "standby":
            ctx.installed_capabilities[member.node_id].append(PREFERENCE_CAPABILITY)
        if missing != "reported" or member.node_id != "standby":
            member.record["controller_capabilities"].append(PREFERENCE_CAPABILITY)
    with pytest.raises(RuntimeError, match="preference support"):
        cli._ha_tunnel_command(ctx.path, "prefer", "backup")
    assert ctx.requests == []


@pytest.mark.parametrize(
    "args",
    [[], ["--reset", "backup"], ["--connection", "site", "backup"], ["--connection", "site"]],
)
def test_invalid_preference_combination_never_loads_config(args, monkeypatch):
    from typer.testing import CliRunner

    monkeypatch.setattr(
        cli, "_resolve_local_config", lambda *a, **kw: pytest.fail("unexpected load")
    )
    assert CliRunner().invoke(cli.app, ["prefer", "tunnel", *args]).exit_code == 2


def test_preference_status_shows_intent_without_fabricating_a_route(monkeypatch):
    import io

    from rich.console import Console
    from rich.table import Table
    from tests.unit.test_ha_tunnel_selection import config

    out = io.StringIO()
    state = {
        "authority": {"boot_id": "test"},
        "preferences": {"site": "backup"},
        "selected": {"site": "preferred"},
        "preference_operation": {
            "connection": "site",
            "id": "pref-id",
            "phase": "succeeded",
            "result": "verified",
        },
    }
    monkeypatch.setattr(
        cli.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1)
    )
    cli._render_tunnel_selection_table(
        Console(file=out, width=180), Table(), config("bgp"), state, []
    )
    assert "configured preferred, runtime backup, exclusive preferred" in out.getvalue()
    assert "pref-id succeeded" in out.getvalue()
    assert "forwarding path unknown" in out.getvalue()


def test_preference_poll_rejects_an_earlier_exclusive_success():
    with pytest.raises(RuntimeError, match="superseded"):
        cli._tunnel_operation({"operation": {"id": "old", "phase": "succeeded"}}, "prefer")


def test_ordinary_reset_counts_every_connection_across_instances():
    def instance(*sites):
        cfg = {
            "connections": [
                {
                    "name": site,
                    "routing_mode": "bgp",
                    "tunnels": [{"name": site + "-one"}, {"name": site + "-two"}],
                }
                for site in sites
            ]
        }
        return SimpleNamespace(config_yaml=yaml.safe_dump(cfg), external_ip=None)

    plan = SimpleNamespace(per_instance=[instance("west", "east"), instance("north")])
    with pytest.raises(RuntimeError, match="--reset --connection"):
        cli._ordinary_tunnel_command({}, plan, "reset", None)


@pytest.mark.parametrize("outcome", ["verified", "poll", "stale", "late", "submit"])
def test_single_preference_waits_for_its_own_result(command_context, monkeypatch, outcome, capsys):
    ctx = command_context
    (instance,) = ctx.inspection.plan.iter_instance_configs()
    instance.hostname = "gateway"
    instance.external_ip = "203.0.113.10"
    plan = SimpleNamespace(per_instance=[instance])
    monkeypatch.setattr(cli, "_existing_gateway_ssh_policy", lambda *a: object())
    monkeypatch.setattr(cli, "_gateway_ssh_client_auth", lambda *a: None)
    monkeypatch.setattr(cli, "_build_ssh_base_cmd", lambda *a, **kw: ["ssh"])
    monkeypatch.setattr(cli, "_bgp_forwarding_lines", lambda *a: [])
    attempts = []

    def run(argv, **kw):
        cmd = argv[-1]
        if cmd.endswith("--agent-capabilities"):
            return SimpleNamespace(
                returncode=0, stdout=json.dumps({"features": ["bgp-tunnel-preference-v1"]})
            )
        submitting = "--ordinary-tunnel-request " in cmd
        if submitting:
            attempts.append(json.loads(base64.b64decode(cmd.split()[-1])))
            if outcome == "submit":
                raise subprocess.TimeoutExpired(argv, 15)
        else:
            assert cmd.endswith("--ordinary-tunnel-status")
            if outcome == "poll":
                cli.time.sleep(kw["timeout"])
                raise subprocess.TimeoutExpired(argv, kw["timeout"])
            if outcome == "late":
                cli.time.sleep(46)
        value = {
            "authority": {"boot_id": "a" if submitting or outcome != "stale" else "b"},
            "operation": {"id": "old", "phase": "succeeded"},
            "preference_operation": {
                "id": "new",
                "verb": "prefer",
                "phase": "activate" if submitting else "succeeded",
            },
        }
        return SimpleNamespace(returncode=0, stdout=json.dumps(value))

    monkeypatch.setattr(cli.subprocess, "run", run)
    if outcome == "verified":
        cli._ordinary_tunnel_command({}, plan, "prefer", "backup")
        assert "Tunnel prefer verified" in capsys.readouterr().out
    else:
        expected = "authority changed" if outcome == "stale" else "outstanding"
        with pytest.raises(RuntimeError, match=expected):
            cli._ordinary_tunnel_command({}, plan, "prefer", "backup")
        assert "verified" not in capsys.readouterr().out
    assert (
        len(attempts) == 1 and attempts[0]["target"] == "backup" and attempts[0]["verb"] == "prefer"
    )


@pytest.mark.parametrize("outcome", ["verified", "delayed", "poll", "stale", "late", "submit"])
def test_ha_preference_polls_the_admitted_mailbox_id(command_context, monkeypatch, outcome, capsys):
    from nebius_vpngw.ha_tunnel_policy import PREFERENCE_CAPABILITY

    ctx = command_context
    for member in ctx.inspection.snapshot.members:
        ctx.installed_capabilities[member.node_id].append(PREFERENCE_CAPABILITY)
        member.record["controller_capabilities"].append(PREFERENCE_CAPABILITY)
    ctx.verb = "prefer"
    ctx.poll_timeout = outcome == "poll"
    ctx.submit_timeout = outcome == "submit"
    ctx.late = {"late": 76, "delayed": 50}.get(outcome, 0)
    ctx.statuses[0].update(
        operation={"id": "old", "phase": "succeeded"},
        preference_operation={"id": "operation", "phase": "succeeded", "verb": "prefer"},
    )
    if outcome == "stale":
        ctx.statuses[0]["authority"]["incarnation"] += 1
    ctx.statuses.insert(0, {"pending_request": {"id": "operation", "result": "outstanding"}})
    monkeypatch.setattr(cli, "_bgp_forwarding_lines", lambda *a: [])
    if outcome in {"verified", "delayed"}:
        cli._ha_tunnel_command(ctx.path, "prefer", "backup")
        assert "Tunnel prefer verified" in capsys.readouterr().out
    else:
        expected = "authority changed" if outcome == "stale" else "outstanding"
        with pytest.raises(RuntimeError, match=expected):
            cli._ha_tunnel_command(ctx.path, "prefer", "backup")
        assert "verified" not in capsys.readouterr().out
    assert len(ctx.requests) == 1
