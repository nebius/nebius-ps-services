import ast

import pytest
import yaml

from nebius_vpngw.deploy.replacement_guard import GUARD, UNITS, render


def projection():
    return {
        "account": {
            "username": "operator",
            "home": "/home/operator",
            "uid": 1001,
            "gid": 1001,
            "group": "operator",
            "shell": "/bin/sh",
            "paths": ["/home/operator/.ssh/authorized_keys"],
        },
        "files": {
            "/home/operator/.ssh/authorized_keys": {
                "content": 'from="192.0.2.0/24" ssh-ed25519 customer-key\n',
                "uid": 1001,
                "gid": 1001,
                "mode": 0o600,
            }
        },
        "operators": {},
    }


def test_guard_precedes_packages_preserves_authorization_and_survives_reboot():
    base = yaml.safe_dump(
        {
            "users": [{"name": "ubuntu", "ssh_authorized_keys": ["removed-bootstrap-key"]}],
            "ssh_authorized_keys": ["removed-global-key"],
            "write_files": [],
            "packages": ["strongswan", "frr"],
            "runcmd": [
                ["systemctl", "start", "frr"],
                ["systemctl", "unmask", "frr.service"],
                ["systemctl", "enable", "nebius-vpngw-agent"],
                ["systemctl", "restart", "ssh"],
            ],
        }
    )
    result = render(base, operation="a" * 32, authorization=projection())
    assert "removed-bootstrap-key" not in result and "removed-global-key" not in result
    document = yaml.safe_load(result)
    assert document["bootcmd"][0][:2] == ["/usr/bin/python3", "-c"]
    boot = document["bootcmd"][0][2]
    ast.parse(boot)
    assert str(GUARD) in boot and "net.ipv4.ip_forward=0" in boot
    assert all(unit in boot for unit in UNITS)
    assert "ConditionPathExists=!" in boot
    assert ["systemctl", "start", "frr"] not in document["runcmd"]
    assert ["systemctl", "unmask", "frr.service"] in document["runcmd"]
    assert ["systemctl", "restart", "ssh"] in document["runcmd"]
    preserved = next(
        item for item in document["write_files"] if item["path"].endswith("/authorized_keys")
    )
    assert preserved["content"] == projection()["files"][preserved["path"]]["content"]
    assert preserved["owner"] == "operator:operator" and preserved["permissions"] == "0600"
    assert document["users"][0]["name"] == "operator"


@pytest.mark.parametrize(
    ("uid", "gid", "owner"),
    [(0, 0, "root:root"), (1001, 0, "operator:root"), (0, 1001, "root:operator")],
)
def test_guard_resolves_cloud_init_file_owners_by_name(uid, gid, owner):
    source = projection()
    path = source["account"]["paths"][0]
    source["files"][path].update(uid=uid, gid=gid)
    doc = yaml.safe_load(render("write_files: []", operation="a" * 32, authorization=source))
    entry = next(item for item in doc["write_files"] if item["path"] == path)
    assert entry["owner"] == owner


@pytest.mark.parametrize("field", ["uid", "gid"])
def test_guard_does_not_guess_unrelated_file_ownership(field):
    source = projection()
    source["files"][source["account"]["paths"][0]][field] = 1002
    with pytest.raises(ValueError, match="owner"):
        render("write_files: []", operation="a" * 32, authorization=source)


def test_foreign_authorization_path_cannot_be_restored():
    source = projection()
    source["files"]["/etc/sudoers"] = source["files"].pop("/home/operator/.ssh/authorized_keys")
    with pytest.raises(ValueError, match="outside"):
        render("write_files: []", operation="a" * 32, authorization=source)


def test_product_sysctl_never_transiently_enables_forwarding_during_preparation():
    document = yaml.safe_load(
        render(
            yaml.safe_dump(
                {
                    "write_files": [
                        {
                            "path": "/etc/sysctl.d/99-zzz-vpngw.conf",
                            "content": "net.ipv4.ip_forward = 1\nnet.ipv4.conf.all.forwarding=1\n",
                            "owner": "root:root",
                            "permissions": "0644",
                        }
                    ]
                }
            ),
            operation="a" * 64,
            authorization=projection(),
        )
    )
    entry = next(
        item for item in document["write_files"] if item["path"].endswith("/99-zzz-vpngw.conf")
    )
    assert "forward = 1" not in entry["content"] and "forwarding=1" not in entry["content"]
    assert "net.ipv4.ip_forward = 0" in entry["content"]
    assert document["users"][0]["shell"] == "/bin/sh"


@pytest.mark.parametrize("conflict", [None, "name", "gid"])
def test_guard_reproduces_primary_group_independent_of_user(conflict):
    from types import SimpleNamespace
    from unittest.mock import Mock

    source = projection()
    account = source["account"]
    account["group"] = "users"
    doc = yaml.safe_load(render("write_files: []", operation="a" * 32, authorization=source))
    assert doc["users"][0]["primary_group"] == "users"
    assert doc["write_files"][0]["owner"] == "operator:users"
    boot = doc["bootcmd"][0][2]
    script = "if True:\n" + boot[boot.index("    try: group=") :]
    group = SimpleNamespace(gr_name="other" if conflict == "name" else "users", gr_gid=1001)
    byname = SimpleNamespace(gr_gid=44 if conflict == "gid" else 1001, gr_name="users")
    user = SimpleNamespace(
        pw_uid=1001, pw_gid=1001, pw_dir=account["home"], pw_shell=account["shell"]
    )
    run = Mock(side_effect=AssertionError("must not change a conflicting group"))
    scope = dict(
        account=account,
        grp=SimpleNamespace(getgrgid=lambda gid: group, getgrnam=lambda name: byname),
        pwd=SimpleNamespace(getpwnam=lambda name: user),
        subprocess=SimpleNamespace(run=run),
    )
    if conflict:
        with pytest.raises(SystemExit, match="management group"):
            exec(script, scope)
    else:
        exec(script, scope)


@pytest.mark.parametrize("name", ["root", "", None, "users:root", "--help"])
def test_guard_rejects_unverified_group(name):
    source = projection()
    source["account"]["group"] = name
    with pytest.raises(ValueError, match="account"):
        render("write_files: []", operation="a" * 32, authorization=source)
