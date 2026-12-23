"""Local-only device installation contract. All privileged operations use test doubles."""

import base64
import json
import os
import plistlib
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from nebius_cxcli import cli
from nebius_cxcli import wireguard_device_install as installer
from nebius_cxcli.wireguard_device_profile import parse_profile, read_profile
from nebius_cxcli.wireguard_device_service import DeviceService
from nebius_cxcli.wireguard_device_tools import bootstrap_macports
from nebius_cxcli.wireguard_local_host import LocalHost


def key():
    return base64.b64encode(os.urandom(32)).decode()


@pytest.fixture
def issued():
    return (
        f"[Interface]\nPrivateKey = {key()}\nAddress = 10.40.0.2/32\nMTU = 1380\n"
        f"[Peer]\nPublicKey = {key()}\nPresharedKey = {key()}\n"
        "Endpoint = vpn.example.org:51820\nAllowedIPs = 10.42.0.0/16,10.43.0.0/16\n"
    ).encode()


@pytest.mark.parametrize("optional", [False, True])
def test_profile_roundtrip(issued, optional):
    if optional:
        issued = (
            issued.replace(b"[Peer]", b"DNS = 10.42.0.1, 10.43.0.1\n[Peer]")
            + b"PersistentKeepalive = 25\n"
        )
    profile = parse_profile("wg-device", issued)
    assert parse_profile(profile.name, profile.encode()) == profile
    assert profile.dns == (("10.42.0.1", "10.43.0.1") if optional else ())
    assert profile.keepalive == (25 if optional else 0)
    assert profile.private_key not in repr(profile)


@pytest.mark.parametrize(
    "bad",
    [
        b"PreUp = false",
        b"postdown = false",
        b"SaveConfig = true",
        b"Table = auto",
        b"[Peer]",
        b"MTU = 1300",
        b"DNS = ::1",
        b"Unexpected = data",
    ],
)
def test_reject_fields_before_admin(issued, tmp_path, bad, monkeypatch):
    path = tmp_path / "device.conf"
    path.write_bytes(issued.replace(b"[Peer]", bad + b"\n[Peer]"))
    path.chmod(0o600)
    monkeypatch.setattr(
        LocalHost, "authorize", lambda *_: pytest.fail("elevation before validation")
    )
    with pytest.raises(RuntimeError, match="single-device") as error:
        installer.install_client(path, lambda _: False)
    assert issued.splitlines()[1].split(b" = ")[1].decode() not in str(error.value)


def test_profile_protection(issued, tmp_path):
    path = tmp_path / "device.conf"
    path.write_bytes(issued)
    path.chmod(0o644)
    with pytest.raises(RuntimeError, match="private regular"):
        read_profile(path)
    path.chmod(0o600)
    (tmp_path / "link.conf").symlink_to(path)
    with pytest.raises(RuntimeError, match="private regular"):
        read_profile(tmp_path / "link.conf")
    assert read_profile(path) == parse_profile("device", issued)
    with pytest.raises(RuntimeError, match="single-device"):
        parse_profile(
            "device", issued.replace(b"vpn.example.org", b"REPLACE_WITH_SERVER_PUBLIC_IP_OR_DNS")
        )


def test_real_command_independent_of_project_auth(monkeypatch):
    monkeypatch.setenv("NEBIUS_CXCLI_AUTH_MODE", "preconfigured-static")
    monkeypatch.setattr(installer, "install_client", lambda path, confirm: f"Installed {path.name}")
    runner = CliRunner()
    result = runner.invoke(cli.app, ["wireguard", "--install-client", "my-laptop.conf"])
    assert result.exit_code == 0 and "Installed my-laptop.conf" in result.output
    cloud = runner.invoke(cli.app, ["wireguard", "--gen-client-conf", "missing.yaml"])
    assert cloud.exit_code != 0 and "does not permit" in cloud.output
    for extra in (
        ["--credentials-file", "foo"],
        ["--persistent-keepalive", "0"],
        ["--force"],
        ["--verify-client", "foo"],
    ):
        rejected = runner.invoke(
            cli.app, ["wireguard", "--install-client", "my-laptop.conf", *extra]
        )
        assert rejected.exit_code != 0 and "Installed " not in rejected.output


def test_launch_daemon_definition():
    host = LocalHost("Darwin")
    host.env["PATH"] = host.path
    service = DeviceService(host, "my-laptop")
    job = plistlib.loads(service.definition_bytes())
    assert job["RunAtLoad"] and job["KeepAlive"] and job["ThrottleInterval"] > 0
    assert job["ProgramArguments"] == [
        "/opt/local/bin/bash",
        "/opt/local/bin/wg-quick",
        "up",
        "/private/etc/wireguard/my-laptop.conf",
    ]
    assert "/opt/homebrew" not in job["EnvironmentVariables"]["PATH"]


@pytest.mark.parametrize("tamper", ["digest", "signer", "gatekeeper", None])
def test_bootstrap_authenticates_before_install(monkeypatch, tamper):
    from nebius_cxcli.wireguard_device_tools import _MACPORTS

    monkeypatch.setattr("platform.mac_ver", lambda: ("15.6", (), ""))
    host = Mock()

    def query(args):
        if "mktemp" in args[0]:
            return "/private/var/tmp/testpkg"
        if "shasum" in args[0]:
            return "incorrect pkg" if tamper == "digest" else _MACPORTS["15"][1] + " pkg"
        return "1. Developer ID Installer: " + (
            "other" if tamper == "signer" else "Joshua Root (QTA3A3B7F3)"
        )

    host.text.side_effect = query

    def run(args, **kwargs):
        if "spctl" in args[0] and tamper == "gatekeeper":
            raise RuntimeError("Gatekeeper rejected")

    host.run.side_effect = run
    if tamper:
        with pytest.raises(RuntimeError):
            bootstrap_macports(host)
    else:
        bootstrap_macports(host)
    commands = [c.args[0][0] for c in host.run.call_args_list]
    assert ("/usr/sbin/installer" in commands) is (not tamper)
    if not tamper:
        assert commands.index("/usr/sbin/spctl") < commands.index("/usr/sbin/installer")


@pytest.fixture
def transaction(issued, tmp_path):
    host = Mock(spec=LocalHost)
    host.mac = False
    host.config = tmp_path / "etc"
    host.state = tmp_path / "state"
    host.directory.side_effect = lambda p: p.mkdir(parents=True, exist_ok=True)
    host.read.side_effect = lambda p, **kw: p.read_bytes() if p.exists() else None

    def write(p, data, **kw):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    host.write.side_effect = write
    host.exists.side_effect = lambda p: p.exists()

    def run(args, **kw):
        if args[0] == "rm":
            args[-1].unlink(missing_ok=True)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    host.run.side_effect = run
    profile = parse_profile("device", issued)
    install = installer.Installation(host, profile)
    service = Mock(spec=DeviceService)
    install.service = service
    service.name = profile.name
    service.config = host.config / "device.conf"
    service.definition = tmp_path / "units" / "device"
    service.unit = "wg-quick@device.service"
    service.definition_bytes.return_value = b"definition"
    service.recovery_state.return_value = "previous routing and DNS"
    service.enabled.return_value = False
    service.loaded.return_value = False
    service.interface.return_value = None
    service.traffic.return_value = False
    service.matches.return_value = True
    service.wait.return_value = "device"
    service.manual_allowed.return_value = True
    return install, service


def test_install_healthy_repeat_skips_restart(transaction):
    install, service = transaction
    assert install.apply(lambda q: pytest.fail(q)) == ("Installed", False)
    assert service.config.read_bytes() == install.profile.encode()
    assert not install.pending.exists()
    service.enabled.return_value = True
    service.loaded.return_value = True
    service.interface.return_value = "device"
    install.host.write(install.manual, install.profile.encode())
    assert install.apply(lambda q: pytest.fail(q)) == ("Already configured", False)
    assert not install.manual.exists()
    assert service.apply.call_count == 1 and not service.stop.called


def test_decline_and_concurrent_owner_change_preserve_live_tunnel(transaction):
    install, service = transaction
    service.interface.return_value = "device"
    with pytest.raises(RuntimeError, match="cancelled"):
        install.apply(lambda _: False)

    def handoff(_):
        service.loaded.return_value = True
        return True

    with pytest.raises(RuntimeError, match="manager changed"):
        install.apply(handoff)
    assert not service.stop.called and not service.quick.called and not install.pending.exists()


def test_same_name_foreign_identity_is_preserved(transaction):
    install, service = transaction
    before = replace(install.profile, peer=key()).encode()
    install.host.write(service.config, before)
    with pytest.raises(RuntimeError, match="different device or peer"):
        install.apply(lambda _: True)
    assert service.config.read_bytes() == before
    assert not service.apply.called


def test_invalid_staged_service_preserves_manual_tunnel(transaction):
    install, service = transaction
    service.interface.return_value = "device"
    service.validate_handoff.side_effect = RuntimeError("native validation failed")
    with pytest.raises(RuntimeError, match="native validation"):
        install.apply(lambda _: True)
    service.quick.assert_not_called()
    service.stop.assert_not_called()
    assert not install.pending.exists()


def test_install_failure_undoes_only_its_files(transaction):
    install, service = transaction
    service.apply.side_effect = RuntimeError("simulated service refusal")
    with pytest.raises(RuntimeError, match="Previous local state restored"):
        install.apply(lambda _: True)
    assert not any(
        p.exists() for p in (service.config, service.definition, install.receipt, install.pending)
    )


def test_retry_rejects_intervening_file_edit(transaction):
    install, service = transaction

    def interrupted():
        service.config.write_bytes(b"administrator edit")
        raise KeyboardInterrupt

    service.apply.side_effect = interrupted
    with pytest.raises(RuntimeError, match="intervening edit"):
        install.apply(lambda _: True)
    with pytest.raises(RuntimeError, match="intervening edit"):
        install.apply(lambda _: True)
    assert service.config.read_bytes() == b"administrator edit"
    assert json.loads(install.pending.read_bytes())["phase"] == "activating"


def test_recovery_preserves_replacement_service_and_journal(transaction):
    install, service = transaction
    service.apply.side_effect = RuntimeError("start failed")
    service.check_service_owner.side_effect = RuntimeError("foreign service")
    with pytest.raises(RuntimeError, match="Recovery incomplete: foreign service"):
        install.apply(lambda _: True)
    journal = install.pending.read_bytes()
    with pytest.raises(RuntimeError, match="foreign service"):
        install.apply(lambda _: True)
    assert install.pending.read_bytes() == journal
    service.stop.assert_not_called()
    service.quick.assert_not_called()
    service.disable.assert_not_called()


def test_recovery_rechecks_effective_service_after_staged_reload():
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    props = "LoadState=loaded\nFragmentPath=/usr/lib/systemd/system/wg-quick@.service\n"
    host.text.side_effect = [
        props + "NeedDaemonReload=yes\nDropInPaths=",
        props + "NeedDaemonReload=no\nDropInPaths=/etc/systemd/system/foreign.conf",
    ]
    with pytest.raises(RuntimeError, match="foreign local overrides"):
        DeviceService(host, "device").check_service_owner(staged_reload=True)
    host.run.assert_called_once_with(["systemctl", "daemon-reload"])


def test_mac_restores_running_job_with_disabled_boot_override(transaction):
    install, service = transaction
    host = install.host
    host.mac = True
    service.unit = "system/com.nebius.cxcli.wireguard.device"
    profile = install.profile.encode()
    host.write(service.config, profile)
    host.write(service.definition, b"original job")
    live, disabled = False, True
    service.mac_disabled.side_effect = lambda: disabled
    service.loaded.side_effect = lambda: live
    service.interface.side_effect = lambda: "utun5" if live else None
    actions = []

    def run(args, **kwargs):
        nonlocal live, disabled
        if args[0] == "launchctl":
            actions.append(args[1])
            if args[1] == "bootstrap":
                assert not disabled
                live = True
            else:
                disabled = args[1] == "disable"
        return subprocess.CompletedProcess(args, 0, b"", b"")

    host.run.side_effect = run
    install.rollback(
        {
            "config": installer.pack(profile),
            "definition": installer.pack(b"original job"),
            "receipt": None,
            "candidate": installer.digest(profile),
            "service": "candidate",
            "manual": False,
            "loaded": True,
            "enabled": False,
            "mac_disabled": True,
            "live": True,
            "baseline": service.recovery_state.return_value,
            "phase": "activating",
        }
    )
    assert actions == ["enable", "bootstrap", "disable"]
    assert live and disabled


@pytest.mark.parametrize(
    "conflict", ["server", "domain", "classic-record", "prefixed-record", None]
)
def test_manual_handoff_requires_matching_linux_dns(issued, conflict):
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    host.exists.side_effect = lambda path: (
        conflict == "classic-record"
        and path.name == "device"
        or conflict == "prefixed-record"
        and path.name in {"interface-order", "vpn.device"}
    )

    def text(args):
        if args[0] == "resolvectl":
            value = {
                "dns": "192.0.2.53" if conflict == "server" else "",
                "domain": "example.org" if conflict == "domain" else "",
            }[args[1]]
            return f"Global:\nLink 7 (device): {value}\nLink 8 (wlan): 192.0.2.99"
        return "# resolver preference\nvpn*\ntun*"

    host.text.side_effect = text

    def run(args, **kwargs):
        if args[0] == "systemctl":
            return subprocess.CompletedProcess(args, 0 if args[-1] == "systemd-resolved" else 3)
        value = {
            "dns": b"192.0.2.53" if conflict == "server" else b"",
            "domain": b"example.org" if conflict == "domain" else b"",
        }[args[1]]
        return subprocess.CompletedProcess(args, 0, b"Link 7 (device): " + value)

    host.run.side_effect = run
    profile = parse_profile("device", issued)
    service = DeviceService(host, "device")
    assert service.dns_matches(profile, "device") == (conflict is None)
    if conflict:
        with pytest.raises(RuntimeError, match="per-interface DNS"):
            service.manual_allowed("device", profile)
    else:
        assert service.manual_allowed("device", profile)


@pytest.mark.parametrize("mac", [False, True])
@pytest.mark.parametrize("owner", ["vpn-parent", "nested", "unrelated", "this"])
def test_route_table_conflicts_outside_single_probe(issued, mac, owner, monkeypatch):
    host = Mock()
    host.mac = mac
    host.config = Path("/etc/wireguard")
    nested = owner in {"nested", "this"}
    network = (
        "10.42.12.0/24" if nested else "10.0.0.0/8" if owner == "vpn-parent" else "192.0.2.0/24"
    )
    this = "utun8" if mac else "device"
    dev = this if owner == "this" else "utun3" if mac else "corporate-vpn"
    service = DeviceService(host, "device")
    monkeypatch.setattr(service, "route_devices", lambda _: [this, this])
    if mac:
        host.text.return_value = f"default 192.0.2.1 UGSc en0\n{network} link#5 USc {dev}"
    else:
        host.text.side_effect = [
            json.dumps([{"ifname": dev, "linkinfo": {"info_kind": "tun"}}]),
            json.dumps([{"dst": network, "dev": dev, "table": 52}]),
        ]
    assert service.foreign_route(parse_profile("device", issued), this) == (
        owner in {"vpn-parent", "nested"}
    )


def test_mac_manual_dns_free_handoff_refuses_existing_dns(issued, monkeypatch):
    host = Mock()
    host.mac = True
    host.config = Path("/etc/wireguard")
    service = DeviceService(host, "device")
    monkeypatch.setattr(service, "mac_dns", lambda: {"Wi-Fi": (["192.0.2.53"], [])})
    with pytest.raises(RuntimeError, match="original profile"):
        service.manual_allowed("utun7", parse_profile("device", issued))


@pytest.mark.parametrize(
    "symlink,record,matches",
    [
        (True, "vpn.device", False),
        (True, "device", True),
        (False, "device", False),
        (False, "vpn.device", True),
    ],
)
def test_classic_dns_checks_only_the_record_selected_by_wg_quick(symlink, record, matches):
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    host.exists.side_effect = lambda path: path.name in {"interface-order", record}
    provider = "/usr/sbin/resolvconf"

    def text(args):
        if args[0] == "/bin/sh":
            return provider
        if args[0] == "readlink":
            return "/usr/bin/openresolv"
        return "vpn*\ntun*" if args[1].name == "interface-order" else "nameserver 192.0.2.53"

    host.text.side_effect = text
    host.run.return_value.returncode = 0 if symlink else 1
    assert DeviceService(host, "device").linux_dns_matches(("192.0.2.53",), "device") == matches
    host.run.assert_called_once_with(["test", "-L", provider], allowed=(0, 1))


def test_resolved_provider_ignores_stale_classic_records():
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    host.text.side_effect = ["/usr/sbin/resolvconf", "/usr/bin/resolvectl"]
    host.run.side_effect = [
        subprocess.CompletedProcess([], 0),
        subprocess.CompletedProcess([], 0, b"Link 7 (device): 192.0.2.1"),
    ]
    assert not DeviceService(host, "device").linux_dns_matches(("192.0.2.53",), "device")
    host.exists.assert_not_called()


def test_foreign_systemd_definition_refused(issued):
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    host.text.return_value = "LoadState=loaded\nFragmentPath=/etc/systemd/system/other.service\nDropInPaths=\nNeedDaemonReload=no"
    service = DeviceService(host, "device")
    with pytest.raises(RuntimeError, match="foreign local overrides"):
        service.preflight(parse_profile("device", issued), None)


def test_same_key_under_other_name_is_refused(issued):
    profile = parse_profile("renamed", issued)
    from nebius_cxcli.wireguard_device_service import public_identity

    host = Mock()
    host.mac = True
    host.config = Path("/private/etc/wireguard")
    host.run.return_value.returncode = 113
    host.text.return_value = "utun7 " + public_identity(profile).decode()
    with pytest.raises(RuntimeError, match="another interface name"):
        DeviceService(host, "renamed").preflight(profile, None)


def test_interrupted_healthy_install_finishes_without_disconnecting(transaction, monkeypatch):
    install, service = transaction

    def interrupted():
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(install, "finish", interrupted)
        with pytest.raises(KeyboardInterrupt):
            install.apply(lambda _: True)
    service.loaded.return_value = service.enabled.return_value = True
    service.interface.return_value = "device"
    assert install.apply(lambda _: False) == ("Recovered installation", False)
    assert service.apply.call_count == 1 and not service.stop.called
    assert not install.pending.exists()


@pytest.mark.parametrize(
    "prop,value",
    [
        ("endpoints", "192.0.2.1:1"),
        ("persistent-keepalive", "off"),
        ("allowed-ips", "172.16.0.0/12"),
    ],
)
def test_verify_rejects_wrong_live_settings(issued, prop, value):
    from nebius_cxcli.wireguard_device_service import public_identity

    profile = replace(parse_profile("device", issued), endpoint="192.0.2.1:51820", keepalive=25)
    host = Mock()
    host.mac = False
    host.config = Path("/etc/wireguard")
    live = {
        "public-key": public_identity(profile).decode(),
        "peers": profile.peer,
        "preshared-keys": f"{profile.peer} {profile.psk}",
        "endpoints": f"{profile.peer} {profile.endpoint}",
        "allowed-ips": f"{profile.peer} {' '.join(profile.routes)}",
        "persistent-keepalive": f"{profile.peer} 25",
    }
    live[prop] = f"{profile.peer} {value}"
    host.text.side_effect = lambda args: live[args[-1]]
    assert not DeviceService(host, "device").matches(profile, "device")


def test_dns_observation_on_mac_includes_all_network_services(issued):
    profile = replace(parse_profile("device", issued), dns=("192.0.2.1",))
    host = Mock()
    host.mac = True
    host.config = Path("/private/etc/wireguard")
    answers = {
        "-listallnetworkservices": "Header\nWi-Fi\n*Ethernet",
        "-getdnsservers": "192.0.2.1",
        "-getsearchdomains": "Empty",
    }
    host.text.side_effect = lambda cmd: answers[cmd[1]]
    service = DeviceService(host, "device")
    assert service.dns_matches(profile, "utun7")
    host.text.side_effect = lambda cmd: (
        "192.0.2.20" if cmd[1:] == ["-getdnsservers", "Ethernet"] else answers[cmd[1]]
    )
    assert not service.dns_matches(profile, "utun7")


def test_mac_logical_mapping_distinguishes_startup_and_live_collision():
    host = Mock()
    host.mac = True
    host.config = Path("/private/etc/wireguard")
    service = DeviceService(host, "device")
    host.read.return_value = b"utun9\n"
    host.text.return_value = "utun1 utun2"
    assert service.interface(starting=True) is None
    with pytest.raises(RuntimeError, match="ambiguous utun"):
        service.interface()


def test_mac_refuses_permissive_acl_on_source(issued, tmp_path):
    if sys.platform != "darwin":
        pytest.skip("Darwin ACL")
    path = tmp_path / "device.conf"
    path.write_bytes(issued)
    path.chmod(0o600)
    subprocess.run(["/bin/chmod", "+a", "everyone allow read", path], check=True)
    with pytest.raises(RuntimeError, match="private regular"):
        read_profile(path)


def test_linux_writer_lock_contention(tmp_path, monkeypatch):
    import fcntl

    import nebius_cxcli.wireguard_local_host as module

    host = LocalHost("Linux")
    monkeypatch.setattr(module, "Path", lambda _: tmp_path)
    target = tmp_path / "nebius-cxcli-wireguard.lock"
    target.touch()
    monkeypatch.setattr(host, "check_node", lambda *a, **kw: None)
    monkeypatch.setattr(host, "run", lambda *a, **kw: None)
    with target.open("rb") as prior:
        fcntl.flock(prior, fcntl.LOCK_EX)
        with pytest.raises(RuntimeError, match="in progress"), host.lock():
            pytest.fail("competing writer admitted")


def test_authorization_uses_existing_passwordless_sudo(monkeypatch):
    host = LocalHost("Linux")
    monkeypatch.setattr(os, "geteuid", lambda: 501)
    run = Mock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr(subprocess, "run", run)
    host.authorize()
    assert run.call_args.args[0] == ["/usr/bin/sudo", "-n", "--", "/usr/bin/true"]
    assert run.call_count == 1


@pytest.mark.skipif(sys.platform != "darwin", reason="Darwin binary format")
def test_boot_libraries_are_inspected_before_execution(monkeypatch):
    from macholib import MachO

    from nebius_cxcli.wireguard_device_tools import check_macos_libraries

    check_macos_libraries([Path("/bin/bash")])
    header = Mock()
    header.walkRelocatables.return_value = [(1, "load_dylib", "@rpath/unknown.dylib")]
    header.commands = []
    monkeypatch.setattr(MachO, "MachO", lambda path: Mock(headers=[header]))
    with pytest.raises(RuntimeError, match="boot-time libraries"):
        check_macos_libraries([Path("/bin/bash")])


def test_existing_macports_requires_system_receipt_and_protected_runtime(tmp_path, monkeypatch):
    from nebius_cxcli import wireguard_device_tools as tools

    port = tmp_path / "bin" / "port"
    port.parent.mkdir()
    port.write_bytes(b"#!/opt/local/libexec/macports/bin/tclsh8.6\n")
    monkeypatch.setattr(tools, "trusted_executable", lambda p, _: p)
    monkeypatch.setattr(tools, "check_macos_libraries", lambda _: None)
    host = Mock()
    host.text.return_value = "volume: /"
    with pytest.raises(RuntimeError, match="package receipt"):
        tools.macports_launcher(host, tmp_path)
    host.text.side_effect = ["pkgid: org.macports.MacPorts", "unexpected writable file"]
    with pytest.raises(RuntimeError, match="administrator review"):
        tools.macports_launcher(host, tmp_path)
    host.run.assert_not_called()
