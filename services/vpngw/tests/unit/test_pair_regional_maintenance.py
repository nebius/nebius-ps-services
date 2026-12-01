"""Native regional repair admission and interruption with generated pair intent.

The cloud/SSH boundaries are fixtures. No apply body, repair coordinator or journal
is replaced. Successful runtime reconstruction is covered by the repair/activation
suites; these tests qualify selection, confirmation, recovery and metadata independence.
"""

import hashlib
import json
import subprocess
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from nebius.api.nebius.compute import v1 as compute
from test_ordinary_apply import release_wheel as release_wheel
from tests.unit.test_pair_apply import prepared_pair
from typer.testing import CliRunner

from nebius_vpngw import cli, pair_config, repair_state, vm_ha_managed_credentials
from nebius_vpngw.config_loader import load_local_config, merge_with_peer_configs
from nebius_vpngw.deploy import ordinary_apply, release_policy, repair_apply
from nebius_vpngw.deploy.vm_ha_identity import (
    PROVISIONING_MARKER_PREFIX,
    render_provisioning_marker,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHAApplyLock


@pytest.fixture
def regional_io(tmp_path, monkeypatch, release_wheel):
    home = tmp_path / "operator"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    selections, reads = [], []
    configurations = {}
    cloud = {}

    class Manager:
        def __init__(self, *, project_id, **kwargs):
            selections.append(project_id)
            self.project_id = project_id
            self._management_key_path = None
            local = configurations[project_id]
            plan = merge_with_peer_configs(deepcopy(local), [])
            self.plan = plan
            self._vm_ha_ssh_preflight_snapshot = {}
            for item in plan.iter_instance_configs():
                name = item.hostname
                if name not in cloud:
                    cloud[name] = NS(
                        metadata=NS(id="vm-" + name, name=name, parent_id=project_id),
                        status=NS(state="RUNNING"),
                        spec=NS(
                            boot_disk=NS(existing_disk=NS(id="disk-" + name)),
                            cloud_init_user_data=(
                                PROVISIONING_MARKER_PREFIX
                                + render_provisioning_marker(
                                    plan.gateway_group, item.instance_index
                                )
                                if plan.vm_ha
                                else ""
                            ),
                            network_interfaces=[
                                NS(
                                    name="eth0",
                                    subnet_id="subnet-" + project_id,
                                    ip_address=NS(allocation_id="private-" + name),
                                    public_ip_address=NS(allocation_id="public-" + name),
                                )
                            ],
                        ),
                    )
                address = local["gateway_group"]["external_ips"][item.instance_index][0]
                self._vm_ha_ssh_preflight_snapshot[name] = cloud[name], address
            self._ordinary_ssh_preflight_snapshot = self._vm_ha_ssh_preflight_snapshot

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def _build_sdk_client(self, region):
            assert region == self.plan.gateway_group.region
            return NS(project=self.project_id)

        def _get_client(self):
            return None

        def discover_vm_ha_members(self, spec):
            assert spec.name == self.plan.gateway_group.name
            return {name: row[1] for name, row in self._vm_ha_ssh_preflight_snapshot.items()}

        discover_ordinary_gateway_members = discover_vm_ha_members

        def vm_ha_ssh_trust_bindings(self, spec, **kwargs):
            assert kwargs["retained_hosts"] == set(self._vm_ha_ssh_preflight_snapshot)
            return {name: lambda: None for name in kwargs["retained_hosts"]}

        ordinary_ssh_trust_bindings = vm_ha_ssh_trust_bindings

        def _vm_ha_ssh_member_signature(self, instance):
            name = instance.metadata.name
            return (
                instance.metadata.id,
                name,
                self.project_id,
                "1",
                self._vm_ha_ssh_preflight_snapshot[name][1],
                "bootstrap",
            )

        def _get_vm_by_id_for_vm_ha_preflight(self, sdk, identifier):
            values = [
                value
                for value, _ in self._vm_ha_ssh_preflight_snapshot.values()
                if value.metadata.id == identifier
            ]
            assert len(values) == 1
            reads.append(identifier)
            return values[0]

        def get_vm_public_ip(self, hostname):
            reads.append(hostname)
            return self._vm_ha_ssh_preflight_snapshot[hostname][1]

    class SSH:
        def __init__(self, *, ssh_policy=None):
            self._ssh_policy = ssh_policy
            self._wheel_path = release_wheel

        def _build_wheel(self, **kwargs):
            return self._wheel_path

        def resolve_vm_ha_agent_artifact(self):
            return NS(
                path=self._wheel_path,
                sha256=hashlib.sha256(self._wheel_path.read_bytes()).hexdigest(),
            )

    def remote(ssh, target, instance, local, request, **kwargs):
        assert local["project_id"] in configurations
        assert instance.hostname.startswith(local["gateway_group"]["name"] + "-")
        reads.append(instance.hostname)
        assert kwargs.get("bootstrap") is release_policy.Bootstrap
        return {"state": "present", "version": "0.6.1"}

    # The interrupted repair reaches the real cloud owner with exact admitted IDs.
    # This fixture fails before its first mutation; retries retain the real journal.
    def unavailable(sdk):
        def get(request, **kwargs):
            assert request.id.startswith("vm-regional-" + sdk.project[-1] + "-")
            reads.append(request.id)
            raise RuntimeError("fixture Compute read unavailable")

        return NS(get=get)

    monkeypatch.setattr(cli, "VMManager", Manager)
    monkeypatch.setattr(cli, "SSHPush", SSH)
    monkeypatch.setattr(repair_apply, "SSHPush", SSH)
    monkeypatch.setattr(cli, "_apply_operator_auth_token", lambda: "fixture")
    monkeypatch.setattr(cli, "_ensure_authentication", lambda **kwargs: "fixture")
    monkeypatch.setattr(repair_apply, "require_vm_ha_ssh_policy", lambda *args, **kwargs: NS())
    monkeypatch.setattr(ordinary_apply, "remote", remote)
    monkeypatch.setattr(ordinary_apply, "require_dependency_resolver", lambda: "fixture-resolver")
    monkeypatch.setattr(
        vm_ha_managed_credentials, "inspect_managed_vm_ha_credentials", lambda **kwargs: NS()
    )
    monkeypatch.setattr(compute, "InstanceServiceClient", unavailable)
    return NS(
        home=home,
        configurations=configurations,
        selections=selections,
        reads=reads,
        cloud=cloud,
        manager=Manager,
    )


@pytest.mark.parametrize("a,b", [(False, False), (False, True), (True, False), (True, True)])
@pytest.mark.parametrize("mode", ["static", "bgp"])
@pytest.mark.parametrize("side", ["a", "b"])
def test_regional_repair_uses_saved_yaml_without_pair_metadata_and_keeps_scope(
    tmp_path, monkeypatch, regional_io, a, b, mode, side
):
    path = prepared_pair(tmp_path, a, b, mode=mode)
    value, configs = pair_config.load(path, resolved=True)
    selected = path.parent / f"{side}.config.yaml"
    expected = [f"regional-{side}-{i}" for i in range(value["deployments"][side]["members"])]
    for config in configs.values():
        regional_io.configurations[config["project_id"]] = config
    for config in configs.values():
        regional_io.manager(project_id=config["project_id"])
    regional_io.selections.clear()
    peer = "b" if side == "a" else "a"
    peer_cloud = deepcopy(
        {
            name: value
            for name, value in regional_io.cloud.items()
            if name.startswith(f"regional-{peer}-")
        }
    )
    peer_journal = (
        regional_io.home
        / ".local/state/nebius-vpngw/repair"
        / f"project-{peer}"
        / f"regional-{peer}"
        / "recovery.json"
    )
    peer_journal.parent.mkdir(parents=True)
    peer_journal.write_bytes(b"retained peer fixture state")
    saved = {p: p.read_bytes() for p in path.parent.iterdir() if p.is_file()}
    # Neither standalone loading nor repair may consult unrelated pair metadata.
    removed = [path, path.parent / pair_config.ASSIGNMENTS]
    for p in removed:
        p.unlink()
    runner = CliRunner()
    args = ["apply", "--repair", "-c", str(selected), "--output-format", "json"]
    declined = runner.invoke(cli.app, args, input="n\n")
    assert declined.exit_code == 0, (declined.output, declined.exception)
    assert json.loads(declined.stdout)["cancelled"] is True
    root = (
        regional_io.home
        / ".local/state/nebius-vpngw/repair"
        / f"project-{side}"
        / f"regional-{side}"
    )
    assert not root.exists()
    confirmed = runner.invoke(cli.app, args, input="y\n")
    assert confirmed.exit_code == 1, (confirmed.output, confirmed.exception)
    report = json.loads(confirmed.stdout)
    assert report["outcome"] != "applied"
    assert "--repair" in report["recovery"]["resume_command"]
    journal = repair_state.Journal(root)
    first = journal.load()
    assert first is not None and first["phase"] == "confirmed"
    assert [target["name"] for target in first["intent"]["targets"]] == expected
    for target in first["intent"]["targets"]:
        assert target["compute"] == "vm-" + target["name"]
        assert target["disk"] == "disk-" + target["name"]
    retried = runner.invoke(cli.app, args, input="y\n")
    assert retried.exit_code == 1
    assert journal.load()["id"] == first["id"]

    def unavailable_trust(*args, **kwargs):
        raise RuntimeError("fixture host trust unavailable")

    monkeypatch.setattr(cli, "_existing_gateway_ssh_policy", unavailable_trust)
    monkeypatch.setattr(
        cli.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 1, "", "")
    )
    before_status = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    # Status remains observational even while the regional writer is held.
    with VMHAApplyLock(project_id=f"project-{side}", gateway_name=f"regional-{side}"):
        status = runner.invoke(cli.app, ["status", "-c", str(selected)])
    assert status.exit_code in (0, 1), (status.output, status.exception)
    if status.exit_code:
        assert isinstance(status.exception, cli._VMHAStatusSSHUnavailable)
    assert "unknown" in status.output.lower() or "unavailable" in status.output.lower()
    assert "deployment-writer-active" not in status.output
    assert before_status == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert all(project == f"project-{side}" for project in regional_io.selections)
    assert peer_cloud == {
        name: value
        for name, value in regional_io.cloud.items()
        if name.startswith(f"regional-{peer}-")
    }
    assert peer_journal.read_bytes() == b"retained peer fixture state"
    assert all(any(name in read for name in expected) for read in regional_io.reads)
    # The generated YAMLs, credentials and manifest are still usable by pair admission.
    for p in removed:
        p.write_bytes(saved[p])
        p.chmod(0o600)
    assert saved == {p: p.read_bytes() for p in saved}
    current_value, current_configs = pair_config.load(path, resolved=True)
    assert repair_state.digest(current_value) == repair_state.digest(value)
    assert repair_state.digest(current_configs) == repair_state.digest(configs)
    assert load_local_config(selected)["project_id"] == f"project-{side}"
    with VMHAApplyLock(project_id=f"project-{side}", gateway_name=f"regional-{side}"):
        pass
