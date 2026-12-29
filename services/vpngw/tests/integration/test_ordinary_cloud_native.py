"""Installed ordinary route writer over real FRR and a durable, offline VPC fake."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path

import pytest
from packaging.version import Version

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("VPNGW_ISOLATED_SYSTEMD_TEST") != "1",
        reason="requires the disposable cloud-route systemd fixture",
    ),
]

PREFIX = "192.168.1.0/24"
PYTHON = "/opt/vpngw-test/bin/python3"
DRIVER = "/workspace/tests/systemd/ordinary_cloud_driver.py"


def run(*argv, expected=0):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=45)
    assert result.returncode == expected, (argv, result.stdout, result.stderr)
    return result.stdout


def vty(node, *commands):
    return run(
        "vtysh", "-N", node, "-d", "bgpd", *(part for cmd in commands for part in ("-c", cmd))
    )


@pytest.fixture
def speakers(tmp_path):
    """Use separate BGP RIBs, with no Zebra, kernel route programming or IPsec."""
    assert Path("/proc/1/comm").read_text().strip() == "systemd"
    assert Path("/.dockerenv").exists() and os.geteuid() == 0
    with ExitStack() as cleanup:
        run("ip", "link", "add", "gw", "type", "veth", "peer", "name", "peer")
        for node, local, remote in (("gw", 1, 2), ("peer", 2, 1)):
            run("ip", "netns", "add", node)
            cleanup.callback(run, "ip", "netns", "del", node)
            run("ip", "link", "set", node, "netns", node)
            run("ip", "-n", node, "addr", "add", f"10.0.0.{local}/30", "dev", node)
            for device in ("lo", node):
                run("ip", "-n", node, "link", "set", device, "up")
            config = tmp_path / f"{node}.conf"
            config.write_text(
                f"router bgp 6500{local}\n"
                f" bgp router-id 10.0.0.{local}\n"
                " no bgp ebgp-requires-policy\n"
                " no bgp network import-check\n"
                f" neighbor 10.0.0.{remote} remote-as 6500{remote}\n"
                f" neighbor 10.0.0.{remote} ebgp-multihop 2\n"
                f" neighbor 10.0.0.{remote} timers connect 1\n"
            )
            # The daemon keeps its output descriptors open after the parent exits.
            # Inherit pytest's file descriptors rather than waiting for a pipe EOF.
            subprocess.run(
                [
                    "ip",
                    "netns",
                    "exec",
                    node,
                    "/usr/lib/frr/bgpd",
                    "-S",
                    "-Z",
                    "-n",
                    "-N",
                    node,
                    "-f",
                    config,
                    "-d",
                ],
                check=True,
                timeout=15,
            )
            directory = Path("/run/frr") / node
            cleanup.callback(run, "kill", (directory / "bgpd.pid").read_text().strip())
        yield


def announcement(present):
    """Only an established session with a complete RIB can prove withdrawal."""
    vty(
        "peer",
        "configure terminal",
        "router bgp 65002",
        "address-family ipv4 unicast",
        ("" if present else "no ") + "network " + PREFIX,
    )
    deadline = time.monotonic() + 30
    while True:
        summary = json.loads(vty("gw", "show bgp summary json"))["ipv4Unicast"]
        if summary["peers"]["10.0.0.2"]["state"] == "Established":
            routes = json.loads(vty("gw", "show bgp ipv4 unicast json"))["routes"]
            if set(routes) == ({PREFIX} if present else set()):
                return next(iter(routes), "-")
        assert time.monotonic() < deadline, (present, summary)
        time.sleep(0.2)


def install(role):
    (wheel,) = Path(f"/route-{role}").glob("*.whl")
    run(PYTHON, "-I", "-m", "pip", "install", "--no-index", "--no-deps", "--force-reinstall", wheel)
    version = run(
        PYTHON, "-I", "-c", "from importlib.metadata import version; print(version('nebius-vpngw'))"
    ).strip()
    assert Version(version) == Version(wheel.name.split("-")[1])
    return {"version": version, "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest()}


@pytest.fixture
def lifecycle(tmp_path, record_property):
    """Keep attempted keys even if a stale receipt prevents terminal verification."""
    evidence = {"wheels": []}
    yield evidence
    provider = tmp_path / "agent/provider.json"
    if provider.exists():
        observed = json.loads(provider.read_text())
        evidence["attempted_keys"] = observed["keys"]
        evidence["accepted_keys"] = observed["effects"]
    record_property("cloud_route_lifecycle", json.dumps(evidence))


def test_ordinary_cloud_route_lifecycle(speakers, tmp_path, lifecycle):
    state = tmp_path / "agent"
    state.mkdir(mode=0o700)
    driver = (
        "systemd-run",
        "--quiet",
        "--wait",
        "--pipe",
        "--collect",
        PYTHON,
        "-I",
        DRIVER,
        state,
    )
    upgrade = Path("/route-predecessor").exists()
    wheels = lifecycle["wheels"]
    wheels.append(install("predecessor" if upgrade else "candidate"))
    learned = announcement(True)
    run(*driver, learned, "--interrupt", expected=73)
    if upgrade:
        wheels.append(install("candidate"))
        assert Version(wheels[0]["version"]) < Version(wheels[1]["version"])
    first = lifecycle["first"] = json.loads(run(*driver, learned))
    assert first["effects"] == ["create"]
    assert len(first["keys"]) == 2 and first["keys"][0] == first["keys"][1]
    assert first["inventory"] == first["routes"] and len(first["routes"]) == 1
    removed = lifecycle["withdrawn"] = json.loads(run(*driver, announcement(False)))
    assert removed["effects"] == ["create", "delete"]
    assert removed["inventory"] == removed["routes"] == []
    restored = lifecycle["restored"] = json.loads(run(*driver, announcement(True)))
    assert restored["effects"] == ["create", "delete", "create"]
    assert len(restored["keys"]) == 4 and len(set(restored["keys"])) == 3
    assert restored["inventory"] == restored["routes"] and len(restored["routes"]) == 1
    assert first["routes"] != restored["routes"]
    assert first["approval"] != restored["approval"]
    steady = json.loads(run(*driver, learned))
    assert steady["keys"] == restored["keys"]
    assert steady["inventory"] == steady["routes"] == restored["routes"]
