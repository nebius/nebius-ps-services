"""Execute the actual rendered installer against bounded guest command fixtures."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


@pytest.fixture
def bootstrap(tmp_path):
    terraform = shutil.which("terraform")
    if not terraform:
        pytest.skip("Terraform is required to render the real guest template")
    template = (
        Path(__file__).resolve().parents[3] / "platform-infra/modules/tailscale-gw/cloud-init.tftpl"
    )
    values = {
        "ssh_user": "ubuntu",
        "ssh_key": "ssh-ed25519 fixture",
        "host_keys": {},
        "version": "1.104.4",
        "helper": "fixture",
        "member_config": "{}",
    }
    expression = f"templatefile({json.dumps(str(template))}, {json.dumps(values)})"
    rendered = subprocess.run(
        [terraform, "console"],
        cwd=tmp_path,
        input=expression + "\n",
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    ).stdout
    # Terraform console uses a heredoc for a multiline string.
    if rendered.startswith("<<"):
        rendered = "\n".join(rendered.splitlines()[1:-1])
    else:
        rendered = json.loads(rendered)
    files = {item["path"]: item["content"] for item in yaml.safe_load(rendered)["write_files"]}
    config = tmp_path / "forwarding.conf"
    config.write_text(files["/etc/sysctl.d/90-cxcli-tailscale.conf"])
    os_release = tmp_path / "os-release"
    os_release.write_text("ID=ubuntu\nVERSION_CODENAME=noble\n")
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"runtime": False, "forwarding": 0, "ipv6": 0, "valid": True, "events": []})
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    fake = (
        f"#!{sys.executable}\n"
        + """import json,os,sys
from pathlib import Path
p=Path(os.environ['GUEST_STATE']); s=json.loads(p.read_text()); name=Path(sys.argv[0]).name; args=sys.argv[1:]; rc=0
s['events'].append([name,*args])
if name=='install':
 assert args==['-d','-m','0755','/run/sshd']
 s['runtime']=True
elif name=='sshd':
 rc=0 if s['runtime'] and s['valid'] else 255
elif name=='sysctl':
 if args==['--system']:
  s['forwarding']=0; s['ipv6']=1
 else:
  assert args[0]=='-p' and Path(args[1]).read_text()=='net.ipv4.ip_forward=1\\nnet.ipv6.conf.all.forwarding=1\\n'
  s['forwarding']=1; s['ipv6']=1
elif name=='systemctl' and args==['restart','ssh']:
 s['runtime']=True
 rc=0 if s['valid'] else 255
p.write_text(json.dumps(s)); sys.exit(rc)
"""
    )
    for name in (
        "curl",
        "sha256sum",
        "apt-get",
        "apt-mark",
        "iptables",
        "ip6tables",
        "sysctl",
        "systemctl",
        "sshd",
        "install",
    ):
        executable = binary / name
        executable.write_text(fake)
        executable.chmod(0o700)
    installer = files["/usr/local/sbin/cxcli-tailscale-install"]
    # Redirect fixture filesystem writes while retaining the rendered shell control flow.
    installer = installer.replace("/etc/os-release", str(os_release)).replace(
        "/etc/sysctl.d/90-cxcli-tailscale.conf", str(config)
    )
    installer = installer.replace(
        "/etc/apt/sources.list.d/tailscale.list", str(tmp_path / "tailscale.list")
    )
    environment = {**os.environ, "PATH": str(binary), "GUEST_STATE": str(state)}
    return installer, files, environment, state, binary, config


@pytest.mark.parametrize("runtime_exists", [False, True])
def test_bootstrap_handles_socket_ssh_and_conflicting_image_defaults(bootstrap, runtime_exists):
    installer, _, env, state, _, _ = bootstrap
    before = json.loads(state.read_text())
    before["runtime"] = runtime_exists
    state.write_text(json.dumps(before))
    result = subprocess.run(
        ["/bin/sh"], input=installer, text=True, capture_output=True, env=env, timeout=10
    )
    assert result.returncode == 0, result.stderr
    observed = json.loads(state.read_text())
    assert observed["forwarding"] == observed["ipv6"] == 1
    assert ["sysctl", "--system"] not in observed["events"]
    assert ["systemctl", "restart", "ssh"] in observed["events"]


def test_invalid_ssh_config_stops_before_restart(bootstrap):
    installer, _, env, state, _, _ = bootstrap
    before = json.loads(state.read_text())
    before.update(runtime=True, valid=False)
    state.write_text(json.dumps(before))
    result = subprocess.run(
        ["/bin/sh"], input=installer, text=True, capture_output=True, env=env, timeout=10
    )
    assert result.returncode != 0
    assert ["systemctl", "restart", "ssh"] not in json.loads(state.read_text())["events"]


def test_service_start_restores_forwarding_after_image_boot_defaults(bootstrap):
    _, files, env, state, binary, config = bootstrap
    dropin = files["/etc/systemd/system/tailscaled.service.d/20-cxcli-forwarding.conf"]
    for _ in range(2):
        before = json.loads(state.read_text())
        before.update(forwarding=0, ipv6=0)
        state.write_text(json.dumps(before))
        for line in dropin.splitlines():
            if line.startswith("ExecStartPre="):
                args = shlex.split(line.removeprefix("ExecStartPre="))
                args[0] = str(binary / Path(args[0]).name)
                args = [
                    str(config) if a == "/etc/sysctl.d/90-cxcli-tailscale.conf" else a for a in args
                ]
                subprocess.run(args, env=env, check=True, capture_output=True, timeout=10)
        observed = json.loads(state.read_text())
        assert observed["forwarding"] == observed["ipv6"] == 1
