"""Manual BGP failback restores normal policy before route coverage (#335).

The controller, native effects, observer, FRR renderer and destination-protection
ledger are the product components. FRR, strongSwan, the kernel and the remote
peer are fixtures: a small world reads the actual rendered ``frr.conf`` on each
reload and answers the exact native commands the product issues.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace

import pytest
import yaml
from tests.unit.test_ha_tunnel_selection import AUTH, config

from nebius_vpngw import cli
from nebius_vpngw.agent import frr_renderer
from nebius_vpngw.agent.vm_ha import tunnel_runtime
from nebius_vpngw.agent.vm_ha.forwarding import SCHEMA as PROTECTION_SCHEMA
from nebius_vpngw.agent.vm_ha.runtime import CommandResult
from nebius_vpngw.agent.vm_ha.tunnel_requests import read_request, submit_request, tunnel_status
from nebius_vpngw.agent.vm_ha.tunnel_runtime import ControllerTunnelRuntime, NativeTunnelEffects
from nebius_vpngw.agent.vm_ha.tunnels import (
    CAPABILITY,
    EXCLUSIVE_BGP_CAPABILITY,
    Health,
    OrdinaryAuthority,
    TunnelController,
    read_state,
)
from nebius_vpngw.deploy.vm_ha_lifecycle import VMHALifecycleStatus
from nebius_vpngw.ha_tunnel_policy import PREFERENCE_CAPABILITY, connection_policies
from nebius_vpngw.ipsec_observation import Inventory
from nebius_vpngw.ipsec_observation import command as inventory_command

LOCAL = "10.9.0.0/16"
REQUIRED = "10.1.0.0/16"
OPTIONAL = "10.2.0.0/16"
UNRELATED = "10.3.0.0/16"
LOCAL_HOST = "198.51.100.10"
ORDINARY = OrdinaryAuthority("boot-a", "a" * 64)
TERMINAL = {"succeeded", "failed"}
NEIGHBOR = re.compile(r"^\s*neighbor (\S+) route-map (\S+) (in|out)$")
EXPORT_MAP = re.compile(r"^route-map (ADVERTISE-ACTIVE|ADVERTISE-PASSIVE) permit 10$")


class Interrupted(BaseException):
    """A process stop between a native effect and the next durable save."""


class PairWorld:
    """FRR, kernel and remote-peer fixture for every configured BGP path.

    ``remote`` is the remote peer's export behavior per local path: ``steady``
    always advertises, ``waiting`` advertises only while it receives this
    gateway's local prefixes on that path, and ``withheld`` never advertises.
    Remote reactions apply on ``converge``. A local soft reload changes only
    this gateway's installed policy and exports.
    """

    def __init__(self, cfg, conf):
        self.conf = conf
        self.policies = connection_policies(cfg)
        self.policy = self.policies[0]
        self.paths = []
        self.owner = {}
        for policy in self.policies:
            for path in policy.paths:
                self.paths.append(path)
                self.owner[path.name] = policy.name
        self.now = 100.0
        self.sessions = {path.name: "Established" for path in self.paths}
        self.ipsec = {path.name: True for path in self.paths}
        self.remote = {path.name: "steady" for path in self.paths}
        self.offers: dict[str, set[str]] = {path.name: set() for path in self.paths}
        self.remote_prefixes = {policy.name: set(policy.destinations) for policy in self.policies}
        # Installed FRR policy per path: (local preference, exported, MED).
        self.installed: dict[str, tuple[int, bool, int | None]] = {}
        self.uninstalled: set[str] = set()
        self.unavailable: set[tuple[str, ...]] = set()
        # Received path entries per (path, prefix) that replace {"valid": true}.
        self.path_entries: dict[tuple[str, str], list[dict]] = {}
        self.reloads = 0
        self.soft_clears: list[str] = []
        # FRR running configuration. A reload applies the rendered file but,
        # like ``vtysh -b``, keeps route-maps that the new file no longer defines.
        self.running = ""
        self.ignore_reload = False
        self.running_edits: list[tuple[str, str]] = []
        self.running_transform: Callable[[str], str] | None = None
        # Advertised MED per path when the adj-RIB-out differs from policy.
        self.advertised_metric: dict[str, int] = {}

    def load(self) -> None:
        """Apply the rendered file to the running configuration, then install it."""
        if not self.ignore_reload:
            rendered = self.conf.read_text()
            for old, new in self.running_edits:
                rendered = rendered.replace(old, new)
            if self.running_transform is not None:
                rendered = self.running_transform(rendered)
            retained = [
                block
                for block in route_map_blocks(self.running)
                if block.splitlines()[0] not in rendered.splitlines()
            ]
            self.running = rendered + "".join(retained)
        self.install()
        self.reloads += 1

    def install(self) -> None:
        """Derive installed per-path policy only from the running configuration."""
        lines = self.running.splitlines()
        metrics = {}
        for index, line in enumerate(lines):
            match = EXPORT_MAP.match(line)
            if match:
                metrics[match.group(1)] = next(
                    int(item.split()[-1])
                    for item in lines[index:]
                    if item.startswith(" set metric")
                )
        # Only IPv4 unicast bindings carry this gateway's IPv4 routes.
        bindings: dict[str, dict[str, str]] = {}
        ipv4 = False
        for line in lines:
            if line.strip().startswith("address-family "):
                ipv4 = line.strip() == "address-family ipv4 unicast"
            elif line.strip() == "exit-address-family":
                ipv4 = False
            match = NEIGHBOR.match(line)
            if ipv4 and match:
                bindings.setdefault(match.group(1), {})[match.group(3)] = match.group(2)
        self.installed = {}
        for path in self.paths:
            binding = bindings.get(path.peer, {})
            # Without a map, FRR keeps default preference and exports unchanged.
            inbound = binding.get("in", "SET-LOCAL-PREF-100")
            outbound = binding.get("out")
            exported = outbound != "ADVERTISE-NONE"
            self.installed[path.name] = (
                int(inbound.rsplit("-", 1)[-1]),
                exported,
                metrics.get(outbound) if exported else None,
            )

    def exports(self, name: str) -> frozenset[str]:
        if self.sessions[name] != "Established" or not self.installed[name][1]:
            return frozenset()
        return frozenset({LOCAL})

    def converge(self) -> None:
        """Let the remote peer react to this gateway's current exports."""
        for path in self.paths:
            mode = self.remote[path.name]
            offered = self.remote_prefixes[self.owner[path.name]]
            if mode == "waiting" and not self.exports(path.name):
                offered = set()
            self.offers[path.name] = set() if mode == "withheld" else set(offered)

    def received(self, name: str) -> set[str]:
        if self.sessions[name] != "Established":
            return set()
        return self.offers[name] & self.remote_prefixes[self.owner[name]]

    def fib(self) -> list[dict]:
        routes = []
        for policy in self.policies:
            for prefix in sorted(self.remote_prefixes[policy.name] - self.uninstalled):
                candidates = [p for p in policy.paths if prefix in self.received(p.name)]
                if not candidates:
                    continue
                best = max(candidates, key=lambda p: self.installed[p.name][0])
                routes.append(
                    {"dst": prefix, "dev": best.interface, "gateway": best.peer, "protocol": "bgp"}
                )
        return routes

    def selected_path(self, prefix: str = REQUIRED) -> str | None:
        route = next((r for r in self.fib() if r["dst"] == prefix), None)
        if route is None:
            return None
        return next(p.name for p in self.paths if p.interface == route["dev"])

    def _ipsec_evidence(self) -> dict[str, str]:
        events, states, rules, links = [], [], [], []
        for index, path in enumerate(self.paths, 1):
            if not self.ipsec[path.name]:
                continue
            remote = path.outer_pair[1]
            spi_in, spi_out = f"{index * 2 - 1:08x}", f"{index * 2:08x}"
            if_id = f"0x{path.if_id:x}"
            events.append(
                {
                    path.name: {
                        "uniqueid": str(index),
                        "state": "ESTABLISHED",
                        "local-host": LOCAL_HOST,
                        "remote-host": remote,
                        "local-id": LOCAL_HOST,
                        "remote-id": remote,
                        "child-sas": {
                            f"{path.name}-1": {
                                "name": path.name,
                                "state": "INSTALLED",
                                "protocol": "ESP",
                                "if-id-in": f"{path.if_id:08x}",
                                "if-id-out": f"{path.if_id:08x}",
                                "reqid": str(index),
                                "spi-in": spi_in,
                                "spi-out": spi_out,
                                "local-ts": ["0.0.0.0/0"],
                                "remote-ts": ["0.0.0.0/0"],
                            }
                        },
                    }
                }
            )
            for spi, src, dst in ((spi_in, remote, LOCAL_HOST), (spi_out, LOCAL_HOST, remote)):
                states.append(
                    f"src {src} dst {dst}\n proto esp spi 0x{spi} reqid {index} "
                    f"mode tunnel\n if_id {if_id}\n"
                )
            for direction, src, dst in (
                ("out", LOCAL_HOST, remote),
                ("in", remote, LOCAL_HOST),
                ("fwd", remote, LOCAL_HOST),
            ):
                rules.append(
                    f"src 0.0.0.0/0 dst 0.0.0.0/0\n dir {direction}\n tmpl src {src} dst {dst} "
                    f"proto esp reqid {index} mode tunnel\n if_id {if_id}\n"
                )
            links.append(
                {
                    "ifname": path.interface,
                    "flags": ["UP"],
                    "linkinfo": {"info_kind": "xfrm", "info_data": {"if_id": path.if_id}},
                }
            )
        return {
            "sas": Inventory.from_events(events).json(),
            "states": "".join(states),
            "policies": "".join(rules),
            "links": json.dumps(links),
        }

    def respond(self, argv: tuple[str, ...]) -> str:
        if argv in self.unavailable:
            raise RuntimeError("fixture observation unavailable")
        evidence = self._ipsec_evidence()
        native = {
            inventory_command(): evidence["sas"],
            ("ip", "-j", "xfrm", "state"): evidence["states"],
            ("ip", "-j", "xfrm", "policy"): evidence["policies"],
            ("ip", "-d", "-j", "link", "show", "type", "xfrm"): evidence["links"],
        }
        if argv in native:
            return native[argv]
        if argv[:6] == ("ip", "-j", "-4", "route", "show", "table"):
            return json.dumps(self.fib())
        if argv == ("vtysh", "-b"):
            self.load()
            return ""
        command = argv[2] if argv[:2] == ("vtysh", "-c") else ""
        if command == "show running-config":
            return self.running
        if command == "show bgp summary json":
            peers = {p.peer: {"state": self.sessions[p.name]} for p in self.paths}
            return json.dumps({"ipv4Unicast": {"peers": peers}})
        for path in self.paths:
            if command == f"clear bgp ipv4 unicast {path.peer} soft":
                self.soft_clears.append(path.name)
                return ""
            if command == f"show bgp ipv4 unicast neighbors {path.peer} routes json":
                routes = {}
                for prefix in sorted(self.received(path.name)):
                    routes[prefix] = [{"valid": True}]
                for (name, prefix), entries in self.path_entries.items():
                    if name == path.name:
                        routes[prefix] = entries
                return json.dumps({"routes": routes})
            if command == f"show bgp ipv4 unicast neighbors {path.peer} advertised-routes json":
                exported = sorted(self.exports(path.name))
                metric = self.advertised_metric.get(path.name, self.installed[path.name][2])
                return json.dumps(
                    {
                        "totalPrefixCounter": len(exported),
                        "advertisedRoutes": {p: {"metric": metric} for p in exported},
                    }
                )
        raise AssertionError(f"unexpected native command {argv}")

    def command(self, argv, timeout) -> CommandResult:
        assert timeout > 0
        return CommandResult(0, self.respond(tuple(argv)))


def route_map_blocks(text: str) -> list[str]:
    """Split route-map definitions, each with its indented clauses."""
    blocks: list[list[str]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("route-map "):
            current = [line]
            blocks.append(current)
        elif current is not None and line.startswith(" "):
            current.append(line)
        else:
            current = None
    return ["\n".join(block) + "\n" for block in blocks]


def unrelated_connection(cfg) -> dict:
    other = deepcopy(cfg["connections"][0])
    other.update(name="other", remote_prefixes=[UNRELATED])
    for index, tunnel in enumerate(other["tunnels"], 3):
        tunnel.update(
            name=f"other-{tunnel['name']}",
            remote_public_ip=f"192.0.2.{index}",
            inner_remote_ip=f"169.254.{index}.2",
            inner_local_ip=f"169.254.{index}.1",
            inner_cidr=f"169.254.{index}.0/30",
        )
    return other


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """Build one gateway whose normal policy is installed and converged."""
    conf = tmp_path / "frr.conf"
    conf.write_text("")
    monkeypatch.setattr(frr_renderer, "FRR_CONF", conf)
    monkeypatch.setattr(frr_renderer, "DAEMONS_FILE", tmp_path / "daemons")
    monkeypatch.setattr(tunnel_runtime, "FRR_CONF", conf)

    def build(topology="vm-ha", *, role=None, advertise=True, dynamic=False, unrelated=False):
        cfg = config("bgp")
        cfg["gateway"]["local_prefixes"] = [LOCAL]
        if topology == "single":
            cfg.pop("vm_ha")
        elif role is not None:
            cfg["vm_ha"]["node"]["role"] = role
        cfg["connections"][0]["bgp"] = {
            "remote_asn": 65002,
            "advertise_local_prefixes": advertise,
        }
        if dynamic:
            cfg["connections"][0]["remote_prefixes"] = []
        if unrelated:
            cfg["connections"].append(unrelated_connection(cfg))
        world = PairWorld(cfg, conf)
        authority = ORDINARY if topology == "single" else AUTH
        effects = NativeTunnelEffects(
            cfg,
            tmp_path,
            lambda current: current == authority,
            active_revalidate=lambda current: current == authority,
            routing_lock=tmp_path / "routes.lock",
            clock=lambda: world.now,
            command_runner=world.command,
        )
        state = tmp_path / "tunnel-selection.json"

        def selector():
            return TunnelController(cfg, state, effects, monotonic=lambda: world.now)

        normal = selector()
        normal.bind(authority)
        rendered: dict = {}
        with contextlib.redirect_stdout(io.StringIO()):
            frr_renderer.FRRRenderer().render_and_apply(
                tunnel_runtime.effective_config(cfg, normal.state, authority),
                rendered_files=rendered,
            )
        conf.write_text(rendered[conf])
        world.load()
        world.converge()
        return world, effects, selector, authority, state

    return build


def drive(world, selector, authority, *, until=None, steps=8):
    """Run a fresh controller per pass, as the agent does, then let peers react."""
    controller = selector()
    for _ in range(steps):
        world.now += 1
        controller = selector()
        controller.tick(authority, world.now)
        world.converge()
        operation = controller.state["operation"]
        if until is not None and operation and operation["phase"] in until:
            break
    return controller


def exclusive_override(world, selector, authority, connection="site", target="backup"):
    """Establish an actual verified exclusive override."""
    selector().request("failover", target, authority, world.now)
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert controller.state["selected"][connection] == target
    preferred = next(p.name for p in world.paths if world.owner[p.name] == connection)
    assert world.installed[preferred][1] is False
    assert world.installed[target][:2] == (200, True)
    return controller


def failback(world, selector, authority, *, target="preferred", steps=8):
    operation_id = selector().request("failback", target, authority, world.now)
    controller = drive(world, selector, authority, until=TERMINAL, steps=steps)
    assert controller.state["operation"]["id"] == operation_id
    return controller, controller.state["operation"]


def admit(state, prefixes):
    """Seed previously admitted BGP destinations into the protection ledger."""
    ledger = state.with_name("destination-protection.json")
    ledger.write_text(
        json.dumps(
            {
                "schema": PROTECTION_SCHEMA,
                "cluster": "cluster",
                "admitted": {prefix: "site" for prefix in prefixes},
            }
        )
    )
    ledger.chmod(0o600)
    return ledger


NORMAL_POLICY = {"preferred": (200, True, 0), "backup": (100, True, 100)}


@pytest.mark.parametrize("topology", ["vm-ha", "single"])
def test_failback_restores_advertisements_while_peer_waits_for_them(pair, topology):
    """Reviewer reproduction: the peer returns routes only after exports return."""
    world, _, selector, authority, state = pair(topology)
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    # The override withdrew local prefixes from the preferred peer, so the peer
    # withholds the required routes there. Traffic uses the backup path.
    assert world.received("preferred") == set()
    assert world.selected_path() == "backup"
    started = world.now

    controller, operation = failback(world, selector, authority)

    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert operation["verb"] == operation["requested_verb"] == "failback"
    assert world.now - started < 29
    assert controller.state["selected"] == {}
    assert controller.state["reasons"] == {"site": "failback"}
    assert world.installed == NORMAL_POLICY
    # Native BGP returns forwarding to the preferred path once the peer answers.
    assert world.received("preferred") == {REQUIRED}
    assert world.selected_path() == "preferred"
    assert set(world.soft_clears) == {"preferred", "backup"}
    assert read_state(state) == controller.state


def test_failback_succeeds_over_backup_while_preferred_lacks_coverage(pair):
    world, effects, selector, authority, _ = pair()
    world.remote["preferred"] = "withheld"
    exclusive_override(world, selector, authority)
    controller, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert world.installed == NORMAL_POLICY
    # Restored policy and backup reachability; preferred convergence is separate.
    assert world.selected_path() == "backup"
    assert effects.candidate(world.policy, "preferred") is Health.DOWN

    # Later preferred recovery returns forwarding natively without a command.
    world.remote["preferred"] = "steady"
    world.converge()
    assert world.selected_path() == "preferred"
    after = drive(world, selector, authority, steps=3)
    assert after.state["operation"] == operation
    assert after.state["selected"] == {}
    assert after.state["health"] == {"site": Health.HEALTHY.value}


@pytest.mark.parametrize("topology", ["vm-ha", "single"])
def test_failback_accepts_backup_convergence_after_attempt_deadline(pair, topology):
    world, _, selector, authority, state = pair(topology)
    world.remote["preferred"] = "withheld"
    exclusive_override(world, selector, authority)
    world.remote["backup"] = "withheld"
    world.converge()
    reloads = world.reloads
    selector().request("failback", "preferred", authority, world.now)
    request = read_state(state)["operation"]

    # Advertisements return immediately, but neither peer supplies routes
    # until after the exclusive target's shorter attempt window.
    drive(world, selector, authority, steps=1)
    assert world.installed == NORMAL_POLICY
    world.now = request["attempt_deadline"]
    selector().tick(authority, world.now)
    assert world.selected_path() is None
    world.remote["backup"] = "steady"
    world.converge()
    controller = drive(world, selector, authority, until=TERMINAL)

    operation = controller.state["operation"]
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert operation["successes"] == 2
    assert operation["id"] == request["id"]
    assert world.now < operation["deadline"] == request["deadline"]
    assert world.selected_path() == "backup"
    assert world.reloads == reloads + 1


def test_failback_one_healthy_sample_before_expiry_cannot_prove_success(pair):
    world, _, selector, authority, state = pair()
    exclusive_override(world, selector, authority)
    world.uninstalled.add(REQUIRED)
    selector().request("failback", "preferred", authority, world.now)
    deadline = read_state(state)["operation"]["deadline"]
    drive(world, selector, authority, steps=1)
    world.now = deadline - 3
    selector().tick(authority, world.now)
    world.uninstalled.clear()
    controller = drive(world, selector, authority, steps=1)
    assert controller.state["operation"]["successes"] == 1
    assert controller.state["operation"]["verb"] == "failback"

    world.now = deadline
    selector().tick(authority, world.now)
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert operation["deadline"] == deadline
    assert (operation["phase"], operation["result"]) == ("failed", "normal-policy-restored")


def test_failback_with_both_paths_healthy_selects_preferred(pair):
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    controller, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert world.installed == NORMAL_POLICY
    # As in the native FRR probe, the unbound deny-all map remains defined.
    assert "route-map ADVERTISE-NONE deny 10" in world.running.splitlines()
    assert world.selected_path() == "preferred"


@pytest.mark.parametrize("failure", ["session", "ipsec"])
def test_failback_admits_confirmed_down_preferred_with_viable_backup(pair, failure):
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    # FRR reports the lost preferred session in a confirmed-down FSM state.
    world.sessions["preferred"] = "Idle" if failure == "session" else "Active"
    world.ipsec["preferred"] = failure == "session"
    world.converge()
    controller, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert controller.state["selected"] == {}
    assert world.installed == NORMAL_POLICY
    assert world.selected_path() == "backup"


def test_failback_with_both_paths_down_never_reports_success(pair):
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    for name in ("preferred", "backup"):
        world.sessions[name] = "Idle"
    world.converge()
    controller, operation = failback(world, selector, authority, steps=40)
    assert operation["phase"] != "succeeded"
    assert operation["result"] in {"outstanding", "target-failed-restoring-policy"}
    # The exclusive override is still released; normal policy is installed.
    assert controller.state["selected"] == {}
    assert world.installed == NORMAL_POLICY

    # Coverage returning later cannot relabel the timed-out request as success.
    for name in ("preferred", "backup"):
        world.sessions[name] = "Established"
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert (operation["phase"], operation["result"]) == ("failed", "normal-policy-restored")


def test_failback_missing_required_route_cannot_succeed(pair):
    world, _, selector, authority, _ = pair()
    world.remote["preferred"] = "withheld"
    exclusive_override(world, selector, authority)
    world.remote["backup"] = "withheld"
    world.converge()
    controller, operation = failback(world, selector, authority, steps=35)
    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    assert controller.state["selected"] == {}


@pytest.mark.parametrize(
    "unavailable",
    [
        {("vtysh", "-c", "show bgp summary json")},
        {
            ("vtysh", "-c", f"show bgp ipv4 unicast neighbors 169.254.{index}.2 routes json")
            for index in (1, 2)
        },
        {("vtysh", "-c", "show bgp ipv4 unicast neighbors 169.254.1.2 advertised-routes json")},
        {("ip", "-j", "-4", "route", "show", "table", "main")},
        {("ip", "-j", "xfrm", "policy")},
        {("vtysh", "-c", "show running-config")},
    ],
    ids=["summary", "received", "exports", "fib", "xfrm", "running"],
)
def test_failback_unknown_observations_fail_closed(pair, unavailable):
    world, _, selector, authority, _ = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    selector().request("failback", "preferred", authority, world.now)
    world.unavailable |= unavailable
    controller = drive(world, selector, authority, steps=40)
    operation = controller.state["operation"]
    assert world.installed == NORMAL_POLICY
    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"


def test_withdrawn_dynamic_route_does_not_fence_existing_override(pair, monkeypatch):
    world, effects, selector, authority, state = pair(dynamic=True)
    admit(state, {OPTIONAL})
    world.remote_prefixes["site"] = {OPTIONAL}
    world.converge()
    exclusive_override(world, selector, authority)
    world.remote_prefixes["site"] = set()
    world.converge()
    selector().prepare_bgp_resume(authority, world.now, revalidate=lambda: True)
    assert read_state(state)["selected"] == {"site": "backup"}
    runtime = ControllerTunnelRuntime.__new__(ControllerTunnelRuntime)
    runtime.cfg, runtime.state_dir, runtime.effects = effects.cfg, state.parent, effects
    plane = SimpleNamespace(mode=lambda: tunnel_runtime.DataPlaneMode.PASSIVE)
    runtime.ports = SimpleNamespace(data_plane=plane)
    monkeypatch.setattr(
        tunnel_runtime, "_selection_context", lambda *_: (read_state(state), authority)
    )
    assert runtime.bgp_overrides_ready()
    with pytest.raises(RuntimeError, match="coverage"):
        selector().request("failover", "preferred", authority, world.now)
    world.unavailable.add(("vtysh", "-c", "show bgp summary json"))
    assert not runtime.bgp_overrides_ready()


def test_failback_empty_dynamic_inventory_does_not_prove_reachability(pair):
    world, effects, selector, authority, state = pair(dynamic=True)
    admit(state, {OPTIONAL})
    world.remote_prefixes["site"] = {OPTIONAL}
    world.converge()
    exclusive_override(world, selector, authority)
    # The optional dynamic route is legitimately withdrawn on every path.
    world.remote_prefixes["site"] = set()
    world.converge()
    controller, operation = failback(world, selector, authority, steps=40)
    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    assert controller.state["selected"] == {}
    # Ordinary health reporting outside a failback keeps its existing meaning.
    assert effects.verify(world.policy, None) is Health.HEALTHY


def test_failback_ignores_legitimately_withdrawn_optional_prefix(pair):
    world, _, selector, authority, state = pair()
    ledger = admit(state, {OPTIONAL})
    world.remote_prefixes["site"] = {REQUIRED, OPTIONAL}
    world.remote["preferred"] = "waiting"
    world.converge()
    exclusive_override(world, selector, authority)
    world.remote_prefixes["site"] = {REQUIRED}
    world.converge()
    protected = ledger.read_bytes()
    _, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    # Withdrawal leaves plaintext-drop protection for the admitted prefix intact.
    assert ledger.read_bytes() == protected


def test_failback_requires_currently_received_admitted_prefix(pair):
    world, _, selector, authority, state = pair()
    admit(state, {OPTIONAL})
    world.remote_prefixes["site"] = {REQUIRED, OPTIONAL}
    world.remote["preferred"] = "waiting"
    world.converge()
    exclusive_override(world, selector, authority)
    # Still received through the backup, but its kernel route is missing.
    world.uninstalled = {OPTIONAL}
    assert world.received("backup") == {REQUIRED, OPTIONAL}
    controller, operation = failback(world, selector, authority, steps=35)
    assert operation["phase"] != "succeeded"
    assert controller.state["selected"] == {}


def test_failback_preserves_member_med_offsets(pair):
    world, _, selector, authority, _ = pair(role="passive")
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    _, operation = failback(world, selector, authority)
    assert operation["result"] == "verified"
    assert world.installed == {"preferred": (200, True, 1000), "backup": (100, True, 1100)}


def test_failback_preserves_advertise_local_prefixes_false(pair):
    world, _, selector, authority, _ = pair(advertise=False)
    selector().request("failover", "backup", authority, world.now)
    drive(world, selector, authority, until=TERMINAL)
    assert selector().state["selected"] == {"site": "backup"}
    _, operation = failback(world, selector, authority)
    assert operation["result"] == "verified"
    assert world.installed == {"preferred": (200, False, None), "backup": (100, False, None)}
    assert world.exports("preferred") == world.exports("backup") == frozenset()


def test_repeated_failback_against_normal_policy_changes_nothing(pair):
    world, _, selector, authority, _ = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    _, first = failback(world, selector, authority)
    assert first["result"] == "verified"
    reloads, clears = world.reloads, list(world.soft_clears)

    # Preferred becomes unavailable; repeated failback verifies the backup only.
    world.sessions["preferred"] = "Idle"
    world.converge()
    _, operation = failback(world, selector, authority)
    assert operation["id"] != first["id"]
    assert operation["phase"] == "succeeded"
    assert operation["result"] == "verified"
    assert world.reloads == reloads
    assert world.soft_clears == clears


def test_outstanding_failback_request_is_idempotent(pair):
    world, _, selector, authority, _ = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    first = selector().request("failback", "preferred", authority, world.now)
    assert selector().request("failback", None, authority, world.now + 1) == first
    assert selector().request("failback", "preferred", authority, world.now + 1) == first
    with pytest.raises(RuntimeError, match="outstanding"):
        selector().request("failover", "backup", authority, world.now + 1)


@pytest.mark.parametrize("target", ["backup", "missing"])
def test_failback_names_only_the_configured_preferred_target(pair, target):
    world, _, selector, authority, state = pair()
    exclusive_override(world, selector, authority)
    before = state.read_bytes()
    with pytest.raises(ValueError, match="name one eligible tunnel"):
        selector().request("failback", target, authority, world.now)
    assert state.read_bytes() == before


def test_failback_rejects_stale_authority_before_intent(pair):
    world, _, selector, authority, state = pair()
    exclusive_override(world, selector, authority)
    before = state.read_bytes()
    with pytest.raises(RuntimeError, match="authority is not current"):
        selector().request("failback", "preferred", replace(authority, incarnation=2), world.now)
    assert state.read_bytes() == before


def test_manual_failover_still_requires_target_health(pair):
    world, _, selector, authority, state = pair()
    world.sessions["backup"] = "Idle"
    before = state.read_bytes()
    with pytest.raises(RuntimeError, match="manual BGP target health is not proven"):
        selector().request("failover", "backup", authority, world.now)
    assert state.read_bytes() == before


@pytest.mark.parametrize("boundary", ["admitted", "reloaded"])
def test_interrupted_failback_resumes_under_original_deadline(pair, boundary):
    world, effects, selector, authority, state = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    operation_id = selector().request("failback", "preferred", authority, world.now)
    admitted = read_state(state)["operation"]
    if boundary == "reloaded":
        activate = effects.activate

        def interrupted(*args):
            activate(*args)
            raise Interrupted

        effects.activate = interrupted
        world.now += 1
        with pytest.raises(Interrupted):
            selector().tick(authority, world.now)
        effects.activate = activate
        saved = read_state(state)
        # The release intent was durable before the reload; the phase was not.
        assert saved["selected"] == {}
        assert saved["operation"]["phase"] == "activate"
        assert world.installed == NORMAL_POLICY
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert operation["id"] == operation_id
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")
    assert (operation["deadline"], operation["attempt_deadline"]) == (
        admitted["deadline"],
        admitted["attempt_deadline"],
    )
    assert world.now < admitted["deadline"]


def test_failback_resumed_after_deadline_reports_restoration_failure(pair):
    world, _, selector, authority, state = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    selector().request("failback", "preferred", authority, world.now)
    deadline = read_state(state)["operation"]["deadline"]
    world.now = deadline + 1
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert (operation["phase"], operation["result"]) == ("failed", "normal-policy-restored")
    assert operation["requested_verb"] == "failback"
    assert operation["deadline"] == deadline
    assert world.installed == NORMAL_POLICY


def test_fenced_resume_releases_failback_override_and_discards_samples(pair):
    world, effects, selector, authority, state = pair()
    world.remote["preferred"] = "waiting"
    exclusive_override(world, selector, authority)
    selector().request("failback", "preferred", authority, world.now)
    # A restart before activation, after one sample in a previous fenced pass.
    controller = selector()
    controller.state["operation"]["successes"] = 1
    controller._save()
    before = deepcopy(controller.state["operation"])
    reloads = world.reloads
    controller.prepare_bgp_resume(authority, world.now, revalidate=lambda: True)
    saved = read_state(state)
    assert saved["selected"] == {}
    assert saved["reasons"] == {"site": "restart-policy-restoration"}
    assert saved["operation"] == {**before, "successes": 0}
    # Preparation only changes desired policy; activation owns native effects.
    assert world.reloads == reloads
    assert world.installed["preferred"][1] is False
    controller = drive(world, selector, authority, until=TERMINAL)
    assert controller.state["operation"]["result"] == "verified"
    assert world.installed == NORMAL_POLICY


def test_failback_changes_only_its_connection(pair):
    world, _, selector, authority, state = pair(unrelated=True)
    exclusive_override(world, selector, authority, "other", "other-backup")
    exclusive_override(world, selector, authority)
    unrelated = {name: world.installed[name] for name in ("other-preferred", "other-backup")}
    routes = [route for route in world.fib() if route["dst"] == UNRELATED]
    clears = len(world.soft_clears)

    controller, operation = failback(world, selector, authority)

    assert (operation["connection"], operation["result"]) == ("site", "verified")
    assert controller.state["selected"] == {"other": "other-backup"}
    assert {name: world.installed[name] for name in unrelated} == unrelated
    assert [route for route in world.fib() if route["dst"] == UNRELATED] == routes
    assert set(world.soft_clears[clears:]) == {"preferred", "backup"}


def test_failback_expired_by_loss_episode_preserves_failure_after_restoration(pair):
    """Episode expiry after the deadline cannot relabel failback as success."""
    world, _, selector, authority, state = pair()
    exclusive_override(world, selector, authority)
    for name in ("preferred", "backup"):
        world.sessions[name] = "Idle"
    world.converge()
    world.now += 1
    selector().request("failback", "preferred", authority, world.now)
    deadline = read_state(state)["operation"]["deadline"]
    for now in (world.now + 1, deadline + 2):
        world.now = now
        selector().tick(authority, world.now)
        world.converge()
    for name in ("preferred", "backup"):
        world.sessions[name] = "Established"
    world.converge()
    controller = drive(world, selector, authority, until=TERMINAL)
    operation = controller.state["operation"]
    assert (operation["phase"], operation["result"]) == ("failed", "normal-policy-restored")
    assert operation["requested_verb"] == "failback"
    assert controller.state["selected"] == {}
    assert world.installed == NORMAL_POLICY


def test_failback_exhausted_episode_cannot_certify_empty_dynamic_inventory(pair):
    """An earlier loss episode cannot bypass the empty-destination guard."""
    world, _, selector, authority, state = pair(dynamic=True)
    admit(state, {OPTIONAL})
    world.remote_prefixes["site"] = {OPTIONAL}
    world.converge()
    # A brief loss opens an episode before the override exists.
    for name in ("preferred", "backup"):
        world.sessions[name] = "Idle"
    drive(world, selector, authority, steps=1)
    episode = read_state(state)["episode"]
    assert episode is not None
    for name in ("preferred", "backup"):
        world.sessions[name] = "Established"
    world.converge()
    exclusive_override(world, selector, authority)
    world.remote_prefixes["site"] = set()
    for name in ("preferred", "backup"):
        world.sessions[name] = "Idle"
    world.converge()
    selector().request("failback", "preferred", authority, world.now)
    assert read_state(state)["operation"]["deadline"] > episode["deadline"]

    # Uninterrupted passes: the episode expires first, then sessions return.
    while world.now < episode["deadline"] + 1:
        drive(world, selector, authority, steps=1)
    for name in ("preferred", "backup"):
        world.sessions[name] = "Established"
    world.converge()
    controller = drive(world, selector, authority, until=TERMINAL, steps=40)

    operation = controller.state["operation"]
    assert operation["requested_verb"] == "failback"
    assert (operation["phase"], operation["result"]) == ("failed", "normal-policy-restored")
    assert controller.state["selected"] == {}


def mailbox_ready(effects, authority):
    """Bind the installed member identity that the request mailbox checks."""
    effects.cfg["vm_ha"].update(
        node={"node_id": authority.owner},
        runtime_binding={"shared_allocation_id": authority.allocation},
        generation={"generation_id": authority.generation},
    )
    return effects.cfg


def agent_pass(world, selector, authority, state_dir):
    """One running-agent pass: admit any mailbox request, then tick."""
    runtime = object.__new__(ControllerTunnelRuntime)
    runtime.state_dir = state_dir
    runtime.clock = lambda: world.now
    world.now += 1
    controller = selector()
    runtime._consume_request(controller, authority)
    controller.tick(authority, world.now)
    world.converge()
    return controller


def submit(cfg, world, selector, authority, state_dir, verb, target):
    payload = {"authority": asdict(authority), "verb": verb, "target": target}
    receipt = submit_request(cfg, state_dir, payload, now=world.now)
    for _ in range(8):
        operation = read_state(state_dir / "tunnel-selection.json")["operation"]
        if operation and operation["id"] == receipt["operation_id"]:
            if operation["phase"] in TERMINAL:
                break
        agent_pass(world, selector, authority, state_dir)
    return receipt, read_state(state_dir / "tunnel-selection.json")["operation"]


def lose_required_route(world, selector, authority, state_dir):
    world.uninstalled = {REQUIRED}
    for _ in range(4):
        agent_pass(world, selector, authority, state_dir)
    assert read_state(state_dir / "tunnel-selection.json")["health"] == {"site": "down"}


@pytest.mark.parametrize("mailbox", [False, True])
def test_ambiguous_unnamed_retry_cannot_claim_pending_failback(pair, mailbox):
    world, effects, selector, authority, state = pair(unrelated=True)
    cfg = mailbox_ready(effects, authority)
    pending = selector().request("failback", "preferred", authority, world.now)
    with pytest.raises(RuntimeError, match="outstanding"):
        if mailbox:
            payload = {"authority": asdict(authority), "verb": "failback", "target": None}
            submit_request(cfg, state.parent, payload, now=world.now)
        else:
            selector().request("failback", None, authority, world.now)
    assert read_state(state)["operation"]["id"] == pending


def test_repeated_mailbox_failback_verifies_current_reachability(pair):
    """A completed failback is not reused as proof for a later request."""
    world, effects, selector, authority, state = pair()
    cfg = mailbox_ready(effects, authority)
    _, failover = submit(cfg, world, selector, authority, state.parent, "failover", "backup")
    assert failover["result"] == "verified"
    first, verified = submit(cfg, world, selector, authority, state.parent, "failback", "preferred")
    assert (verified["id"], verified["result"]) == (first["operation_id"], "verified")
    lose_required_route(world, selector, authority, state.parent)

    payload = {"authority": asdict(authority), "verb": "failback", "target": "preferred"}
    retry = submit_request(cfg, state.parent, payload, now=world.now)
    assert retry["result"] == "outstanding"
    assert retry["operation_id"] != first["operation_id"]
    # Outstanding requests still deduplicate before the agent admits them.
    assert submit_request(cfg, state.parent, payload, now=world.now) == retry
    assert read_request(state.parent)["id"] == retry["operation_id"]
    for _ in range(35):
        controller = agent_pass(world, selector, authority, state.parent)
        if controller.state["operation"]["phase"] in TERMINAL:
            break
    operation = controller.state["operation"]
    assert operation["id"] == retry["operation_id"]
    assert operation["phase"] == "failed"
    assert operation["result"] != "verified"


def test_repeated_cli_failback_reports_current_failure(pair, monkeypatch, capsys):
    """The public HA command cannot print a previous verification."""
    world, effects, selector, authority, state = pair()
    cfg = mailbox_ready(effects, authority)
    state_dir = state.parent
    record = {
        "controller_capabilities": [CAPABILITY, EXCLUSIVE_BGP_CAPABILITY, PREFERENCE_CAPABILITY],
        "apply_locked": False,
        "observed_owner_node_id": authority.owner,
        "data_plane_mode": "active",
        "cluster_id": authority.cluster,
        "allocation_id": authority.allocation,
        "ownership_epoch": authority.epoch,
        "generation_id": authority.generation,
        "route_reconciliation": {"ownership_incarnation": authority.incarnation},
        "transfer_inhibition_operation_id": None,
    }
    members = [
        SimpleNamespace(node_id=node, name=node, condition="exact", record=dict(record))
        for node in (authority.owner, "node-b")
    ]
    inspection = SimpleNamespace(
        project_id="project",
        gateway_name="gateway",
        ssh_context=object(),
        targets={member.name: member.name for member in members},
        snapshot=SimpleNamespace(
            lifecycle_state=SimpleNamespace(status=VMHALifecycleStatus.ACTIVE, transaction=None),
            authority=SimpleNamespace(condition="exact", owner_node_id=authority.owner),
            members=members,
        ),
        plan=SimpleNamespace(
            iter_instance_configs=lambda: [
                SimpleNamespace(
                    vm_ha_node=SimpleNamespace(node_id=authority.owner),
                    config_yaml=yaml.safe_dump(cfg),
                )
            ]
        ),
    )
    clock = [0.0]
    submitted = []
    monkeypatch.setattr(cli, "_inspect_vm_ha_command_status", lambda *a, **k: inspection)
    monkeypatch.setattr(cli, "_status_ssh_target_command", lambda *a, target, **k: ["ssh", target])
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cli.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    def owner_transport(argv, **_kwargs):
        """The owner's agent entrypoints, with the running agent advancing between polls."""
        command = argv[-1]
        if command.endswith("--agent-capabilities"):
            result = {"features": [CAPABILITY, EXCLUSIVE_BGP_CAPABILITY, PREFERENCE_CAPABILITY]}
        elif "--vm-ha-tunnel-request " in command:
            assert argv[1] == authority.owner
            payload = json.loads(base64.b64decode(command.split()[-1]))
            result = submit_request(cfg, state_dir, payload, now=world.now)
            submitted.append(result)
        elif command == "ip -j -4 route show table all":
            result = world.fib()
        else:
            assert command.endswith("--vm-ha-tunnel-status")
            agent_pass(world, selector, authority, state_dir)
            result = tunnel_status(state_dir)
        return SimpleNamespace(returncode=0, stdout=json.dumps(result))

    monkeypatch.setattr(cli.subprocess, "run", owner_transport)
    path = state_dir / "config.yaml"
    cli._ha_tunnel_command(path, "failover", "backup")
    cli._ha_tunnel_command(path, "failback", "preferred")
    output = capsys.readouterr().out
    assert "Tunnel failback verified" in output
    assert "normal policy" in output
    assert f"{REQUIRED} via {world.selected_path()}" in output
    cli._ha_tunnel_command(path, "prefer", "backup")
    assert "Tunnel prefer verified" in capsys.readouterr().out
    assert world.selected_path() == "backup"
    cli._ha_tunnel_command(path, "reset", "site")
    assert "Tunnel reset verified" in capsys.readouterr().out
    assert world.selected_path() == "preferred"
    lose_required_route(world, selector, authority, state_dir)

    with pytest.raises(RuntimeError, match="HA tunnel operation"):
        cli._ha_tunnel_command(path, "failback", "preferred")
    assert "Tunnel failback verified" not in capsys.readouterr().out
    assert submitted[-1]["operation_id"] != submitted[-2]["operation_id"]
    assert submitted[-1]["result"] == "outstanding"


@pytest.mark.parametrize(
    "entry",
    [{"valid": False}, {}, {"valid": 1}, {"valid": "true"}],
    ids=["invalid", "unflagged", "numeric", "string"],
)
def test_failback_requires_valid_received_path_for_required_route(pair, entry):
    """A retained FIB route needs a valid received path on its next hop."""
    world, effects, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    world.sessions["preferred"] = "Idle"
    world.path_entries[("backup", REQUIRED)] = [entry]
    world.converge()
    assert world.selected_path() == "backup"

    controller, operation = failback(world, selector, authority, steps=35)

    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    assert controller.state["selected"] == {}
    assert world.installed == NORMAL_POLICY
    assert effects.verify(world.policy, None) is not Health.HEALTHY


@pytest.mark.parametrize("flags", [["dead"], ["linkdown"], "linkdown", [1]])
def test_failback_rejects_unusable_kernel_route(pair, monkeypatch, flags):
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    original = world.fib
    monkeypatch.setattr(world, "fib", lambda: [dict(row, flags=flags) for row in original()])
    _, operation = failback(world, selector, authority, steps=35)
    assert operation["phase"] != "succeeded"


def test_failback_ignores_invalid_paths_for_unrequired_prefixes(pair):
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    world.sessions["preferred"] = "Idle"
    world.path_entries[("backup", UNRELATED)] = [{}]
    world.converge()
    _, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")


def test_failback_requires_installed_normal_policy_while_preferred_is_down(pair):
    """An acknowledged reload must install normal policy, even on a down peer."""
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    exclusive = dict(world.installed)
    world.sessions["preferred"] = "Idle"
    world.ignore_reload = True
    world.converge()

    controller, operation = failback(world, selector, authority, steps=35)

    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    assert controller.state["selected"] == {}
    assert world.installed == exclusive


@pytest.mark.parametrize("drift", ["configured", "advertised", "repeated"])
def test_failback_requires_installed_import_and_export_med(pair, drift):
    """Verification compares installed preference and MED with normal policy."""
    world, _, selector, authority, _ = pair()
    exclusive_override(world, selector, authority)
    if drift == "configured":
        world.running_edits = [(" set metric 100", " set metric 7")]
    elif drift == "advertised":
        world.advertised_metric["backup"] = 7
    else:
        _, first = failback(world, selector, authority)
        assert first["result"] == "verified"
        reloads = world.reloads
        # Installed import preference drifts; repeated failback does not reload.
        world.running = world.running.replace(
            "neighbor 169.254.2.2 route-map SET-LOCAL-PREF-100 in",
            "neighbor 169.254.2.2 route-map SET-LOCAL-PREF-200 in",
        )
        world.install()
    assert world.sessions == {"preferred": "Established", "backup": "Established"}

    _, operation = failback(world, selector, authority, steps=35)

    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    if drift == "repeated":
        assert operation["phase"] == "failed"
        assert world.reloads == reloads


def add_prefix_list_out(running: str) -> str:
    """An outbound deny-all prefix-list attached to the preferred neighbor."""
    running = running.replace(
        "router bgp ", "ip prefix-list BLOCK seq 5 deny 0.0.0.0/0 le 32\nrouter bgp ", 1
    )
    return running.replace(
        "  neighbor 169.254.1.2 activate\n",
        "  neighbor 169.254.1.2 prefix-list BLOCK out\n  neighbor 169.254.1.2 activate\n",
    )


def widen_advertised_list(running: str) -> str:
    """An additional permitted prefix in the list the export maps match."""
    return running.replace(
        f"ip prefix-list ADVERTISE-LOCAL seq 10 permit {LOCAL}\n",
        f"ip prefix-list ADVERTISE-LOCAL seq 10 permit {LOCAL}\n"
        "ip prefix-list ADVERTISE-LOCAL seq 20 permit 0.0.0.0/0 le 32\n",
    )


def deny_preferred_imports(running: str) -> str:
    """A deny rule replacing the preferred peer's inbound permit."""
    return running.replace(
        "ip prefix-list ALLOW-FROM-169-254-1-2 seq 10 permit",
        "ip prefix-list ALLOW-FROM-169-254-1-2 seq 10 deny",
    )


def call_deny_all(running: str) -> str:
    """A call clause in the bound export map to a deny-all map."""
    running = running.replace(
        "route-map ADVERTISE-ACTIVE permit 10\n",
        "route-map ADVERTISE-ACTIVE permit 10\n call BLOCK\n",
    )
    return running.replace("router bgp ", "route-map BLOCK deny 10\nrouter bgp ", 1)


def move_export_to_ipv6(running: str) -> str:
    """The preferred outbound binding moved from IPv4 unicast to IPv6 unicast."""
    binding = "  neighbor 169.254.1.2 route-map ADVERTISE-ACTIVE out\n"
    assert binding in running
    running = running.replace(binding, "")
    return running.replace(
        " exit-address-family\n",
        " exit-address-family\n address-family ipv6 unicast\n" + binding + " exit-address-family\n",
        1,
    )


def unrelated_policy(running: str) -> str:
    """Unbound maps, unused lists and another address family do not affect IPv4."""
    running = running.replace(
        "router bgp ",
        "ip prefix-list SPARE seq 5 deny 0.0.0.0/0 le 32\n"
        "route-map SPARE deny 10\n match ip address prefix-list SPARE\n"
        "router bgp ",
        1,
    )
    return running.replace(
        " exit-address-family\n",
        " exit-address-family\n address-family ipv6 unicast\n"
        "  neighbor 169.254.1.2 activate\n"
        "  neighbor 169.254.1.2 route-map SPARE out\n"
        " exit-address-family\n",
        1,
    )


BYPASSES = {
    "shutdown": lambda running: running.replace(
        " neighbor 169.254.1.2 timers ",
        " neighbor 169.254.1.2 shutdown\n neighbor 169.254.1.2 timers ",
    ),
    "prefix-list-out": add_prefix_list_out,
    "advertised-list": widen_advertised_list,
    "inbound-deny": deny_preferred_imports,
    "call-deny": call_deny_all,
    "ipv6-binding": move_export_to_ipv6,
}
SHARED_BYPASSES = ("shutdown", "prefix-list-out", "advertised-list", "inbound-deny")


def drift_cases():
    for name in BYPASSES:
        for timing in ("initial", "repeated"):
            yield pytest.param(name, "vm-ha", timing, id=f"{name}-vm-ha-{timing}")
            if name in SHARED_BYPASSES:
                yield pytest.param(name, "single", timing, id=f"{name}-single-{timing}")


def preferred_down_failback(pair, topology):
    world, effects, selector, authority, state = pair(topology)
    exclusive_override(world, selector, authority)
    world.sessions["preferred"] = "Idle"
    world.converge()
    assert world.selected_path() == "backup"
    return world, effects, selector, authority, state


@pytest.mark.parametrize("drift,topology,timing", list(drift_cases()))
def test_failback_rejects_effective_ipv4_policy_bypass_on_down_peer(pair, drift, topology, timing):
    """Effective IPv4 filters, lists and clauses are part of installed policy."""
    world, _, selector, authority, _ = preferred_down_failback(pair, topology)
    change = BYPASSES[drift]
    if timing == "initial":
        world.running_transform = change
    else:
        _, first = failback(world, selector, authority)
        assert (first["phase"], first["result"]) == ("succeeded", "verified")
        reloads = world.reloads
        assert change(world.running) != world.running
        world.running = change(world.running)
        world.install()

    controller, operation = failback(world, selector, authority, steps=35)

    assert operation["phase"] != "succeeded"
    assert operation["result"] != "verified"
    assert controller.state["selected"] == {}
    if timing == "repeated":
        assert (operation["phase"], operation["result"]) == (
            "failed",
            "unchanged-path-unverified",
        )
        assert world.reloads == reloads


@pytest.mark.parametrize("timing", ["initial", "repeated"])
def test_failback_tolerates_unrelated_unbound_policy(pair, timing):
    world, _, selector, authority, _ = preferred_down_failback(pair, "vm-ha")
    if timing == "initial":
        world.running_transform = unrelated_policy
    else:
        failback(world, selector, authority)
        world.running = unrelated_policy(world.running)
        world.install()
    _, operation = failback(world, selector, authority)
    assert (operation["phase"], operation["result"]) == ("succeeded", "verified")


@pytest.mark.parametrize("topology", ["vm-ha", "single"])
@pytest.mark.parametrize("advertise", [True, False])
def test_exclusive_named_bgp_paths_and_retries(pair, topology, advertise):
    world, _, selector, authority, _ = pair(topology, advertise=advertise, unrelated=True)
    unrelated = {k: v for k, v in world.installed.items() if k.startswith("other-")}
    for target, other in (("preferred", "backup"), ("backup", "preferred")):
        first = selector().request("failover", target, authority, world.now)
        operation = drive(world, selector, authority, until=TERMINAL).state["operation"]
        assert operation["result"] == "verified"
        assert world.selected_path() == target
        assert world.installed[target] == (200, advertise, 0 if advertise else None)
        assert world.installed[other] == (100, False, None)
        assert {k: world.installed[k] for k in unrelated} == unrelated
        before = world.reloads, tuple(world.soft_clears)
        second = selector().request("failover", target, authority, world.now)
        assert second != first
        op = drive(world, selector, authority, steps=1).state["operation"]
        assert (op["phase"], op["successes"]) == ("verify-unchanged", 1)
        assert drive(world, selector, authority, steps=1).state["operation"]["result"] == "verified"
        assert (world.reloads, tuple(world.soft_clears)) == before
    controller, op = failback(world, selector, authority)
    assert op["result"] == "verified" and controller.state["selected"] == {}
    assert world.installed["backup"] == (100, advertise, 100 if advertise else None)


@pytest.mark.parametrize("topology", ["single", "vm-ha"])
@pytest.mark.parametrize("fault", ["running", "med", "wrong-fib", "unknown"])
def test_exclusive_repeat_rechecks_live_evidence_without_writes(pair, topology, fault):
    world, _, selector, authority, _ = pair(topology)
    exclusive_override(world, selector, authority)
    writes = world.reloads
    selector().request("failover", "backup", authority, world.now)
    drive(world, selector, authority, steps=1)
    if fault == "running":
        world.running = world.running.replace(
            "set local-preference 200", "set local-preference 150"
        )
    elif fault == "med":
        world.advertised_metric["backup"] = 100
    elif fault == "wrong-fib":
        world.installed["preferred"] = (300, False, None)
    else:
        world.unavailable.add(("vtysh", "-c", "show running-config"))
    controller = drive(world, selector, authority, steps=1)
    assert controller.state["operation"]["successes"] == 0
    assert controller.state["operation"]["phase"] != "succeeded"
    assert world.reloads == writes


@pytest.mark.parametrize(
    "target,unrelated", [("preferred", False), ("backup", True), ("backup", False)]
)
@pytest.mark.parametrize("mailbox", [False, True])
def test_exclusive_pending_unnamed_uses_original_alternatives(pair, mailbox, target, unrelated):
    world, effects, selector, authority, state = pair(unrelated=unrelated)
    cfg = mailbox_ready(effects, authority)
    pending = selector().request("failover", target, authority, world.now)
    deadline = read_state(state)["operation"]["deadline"]

    def retry():
        if mailbox:
            payload = {"authority": asdict(authority), "verb": "failover", "target": None}
            return submit_request(cfg, state.parent, payload, now=world.now)["operation_id"]
        return selector().request("failover", None, authority, world.now)

    for activated in (False, True):
        if activated:
            drive(world, selector, authority, steps=1)
        if target == "backup" and not unrelated:
            assert retry() == pending
        else:
            with pytest.raises(RuntimeError, match="outstanding"):
                retry()
        assert read_state(state)["operation"]["deadline"] == deadline
    if target == "backup" and not unrelated:
        done = drive(world, selector, authority, until=TERMINAL)
        assert done.state["operation"]["phase"] == "succeeded"
        assert retry() == pending
        assert selector().state["selected"] == {"site": "backup"}


def test_exclusive_mailbox_repeat_never_reports_cached_success(pair):
    world, effects, selector, authority, state = pair()
    cfg = mailbox_ready(effects, authority)
    first, op = submit(cfg, world, selector, authority, state.parent, "failover", "backup")
    assert op["result"] == "verified"
    world.uninstalled = {REQUIRED}
    retry, op = submit(cfg, world, selector, authority, state.parent, "failover", "backup")
    assert retry["operation_id"] != first["operation_id"]
    assert op["id"] == retry["operation_id"] and op["phase"] == "failed"


def test_exclusive_ordinary_unnamed_retry_retains_target(pair):
    world, _, selector, authority, _ = pair("single")
    original = selector().request("failover", None, authority, world.now)
    assert drive(world, selector, authority, until=TERMINAL).state["selected"] == {"site": "backup"}
    assert selector().request("failover", None, authority, world.now) == original


def test_exclusive_empty_dynamic_coverage_cannot_drain(pair):
    world, _, selector, authority, _ = pair(dynamic=True)
    with pytest.raises(RuntimeError, match="coverage"):
        selector().request("failover", "preferred", authority, world.now)
    assert selector().state["selected"] == {}


def rank(world, selector, authority, target="backup", *, reset=False):
    identity = selector().request("reset" if reset else "prefer", target, authority, world.now)
    for _ in range(6):
        world.now += 1
        controller = selector()
        controller.tick(authority, world.now)
        world.converge()
        record = controller.preference.record
        assert record["operation"]["id"] == identity
        if record["operation"]["phase"] in TERMINAL:
            break
    assert record["operation"]["result"] == "verified"
    return record["committed"]


@pytest.mark.parametrize(
    ("topology", "role", "offset"),
    [
        ("single", None, 0),
        ("vm-ha", "active", 0),
        ("vm-ha", "passive", 1000),
    ],
)
@pytest.mark.parametrize("advertise", [True, False])
def test_preference_retains_permitted_exports_and_native_fallback(
    pair, topology, role, offset, advertise
):
    world, effects, selector, auth, path = pair(
        topology, role=role, advertise=advertise, unrelated=True
    )
    before = path.read_bytes()
    unrelated = world.installed["other-preferred"], world.installed["other-backup"]
    assert rank(world, selector, auth) == {"site": "backup"}
    assert path.read_bytes() == before
    assert world.installed["preferred"] == (100, advertise, 100 + offset if advertise else None)
    assert world.installed["backup"] == (200, advertise, offset if advertise else None)
    assert world.selected_path() == "backup"
    assert world.soft_clears == ["preferred", "backup"]
    assert unrelated == (world.installed["other-preferred"], world.installed["other-backup"])
    writes = world.reloads
    assert rank(world, selector, auth) == {"site": "backup"}
    assert world.reloads == writes
    world.sessions["backup"] = "Idle"
    assert world.selected_path() == "preferred"
    drive(world, selector, auth, steps=2)
    assert selector().preference.record["committed"] == {"site": "backup"}
    world.sessions["backup"] = "Established"
    world.converge()
    assert world.selected_path() == "backup"
    assert world.reloads == writes
    with pytest.raises(ValueError, match="connection"):
        selector().request("reset", None, auth, world.now)
    assert rank(world, selector, auth, "site", reset=True) == {}
    assert world.selected_path() == "preferred"
    assert world.installed["preferred"][0] == 200
    assert rank(world, selector, auth, "preferred") == {"site": "preferred"}


@pytest.mark.parametrize("target", [None, "preferred"])
@pytest.mark.parametrize("release", [None, "preferred", "automatic"])
def test_exclusive_overrides_and_releases_to_retained_preference(pair, target, release):
    world, _, selector, auth, _ = pair()
    rank(world, selector, auth)
    selector().request("failover", target, auth, world.now)
    controller = drive(world, selector, auth, until=TERMINAL)
    assert controller.state["selected"] == {"site": "preferred"}
    assert world.exports("preferred") == {LOCAL} and not world.exports("backup")
    for verb, path in (("prefer", "backup"), ("reset", None)):
        with pytest.raises(RuntimeError, match="exclusive"):
            selector().request(verb, path, auth, world.now)
    if release == "automatic":
        world.remote["preferred"] = "withheld"
        world.converge()
    else:
        selector().request("failback", release, auth, world.now)
    controller = drive(world, selector, auth)
    assert controller.state["selected"] == {}
    assert world.selected_path() == "backup"
    assert world.exports("preferred") == world.exports("backup") == {LOCAL}
    assert rank(world, selector, auth, None, reset=True) == {}


@pytest.mark.parametrize("failure", ["withheld", "stale", "static", "missing", "unavailable"])
def test_preference_fails_before_effects(pair, failure):
    world, effects, selector, auth, path = pair()
    if failure == "withheld":
        world.remote["backup"] = "withheld"
        world.converge()
    elif failure == "stale":
        auth = replace(auth, incarnation=auth.incarnation + 1)
    elif failure == "static":
        effects.cfg["connections"][0]["routing_mode"] = "static"
    elif failure == "unavailable":
        effects.active_revalidate = lambda _: False
    before = world.reloads
    with pytest.raises((RuntimeError, ValueError)):
        selector().request("prefer", None if failure == "missing" else "backup", auth, world.now)
    assert not (path.parent / "tunnel-preference.json").exists()
    assert world.reloads == before


def test_preference_outstanding_id_survives_mailbox_handoff_and_restart(pair):
    from nebius_vpngw.agent.vm_ha.tunnel_requests import write_request
    from nebius_vpngw.agent.vm_ha.tunnels import require_tunnel_quiescent

    world, effects, selector, auth, state = pair()
    cfg = mailbox_ready(effects, auth)
    directory = state.parent
    exclusive_override(world, selector, auth)
    failback(world, selector, auth)
    old = read_state(state)["operation"]
    request = dict(authority=asdict(auth), verb="prefer", target="backup")
    accepted = submit_request(cfg, directory, request, now=world.now)
    queued = read_request(directory)
    assert queued["id"] == accepted["operation_id"] != old["id"]
    assert tunnel_status(directory)["pending_request"] == queued
    controller = agent_pass(world, selector, auth, directory)
    op = controller.preference.record["operation"]
    assert read_request(directory) is None
    assert op["id"] == accepted["operation_id"] and op["deadline"] <= queued["expires"]
    assert submit_request(cfg, directory, request, now=world.now) == accepted
    with pytest.raises(RuntimeError, match="outstanding"):
        require_tunnel_quiescent(directory)
    for verb in ("failover", "reset"):
        with pytest.raises(RuntimeError, match="outstanding"):
            submit_request(cfg, directory, {**request, "verb": verb, "target": None}, now=world.now)
    write_request(directory, queued)
    agent_pass(world, selector, auth, directory)
    assert read_request(directory) is None
    assert tunnel_status(directory)["preference_operation"]["successes"] == 1
    resumed = selector()
    resumed.bgp_confirmation_gap = True
    resumed.tick(auth, world.now + 1)
    assert resumed.preference.record["operation"]["successes"] == 1
    resumed.tick(auth, world.now + 2)
    status = tunnel_status(directory)
    assert status["preferences"] == {"site": "backup"}
    assert status["operation"] == old
    assert status["preference_operation"]["phase"] == "succeeded"
    assert status["preference_operation"]["id"] == accepted["operation_id"]
    assert status["preference_operation"]["deadline"] == op["deadline"]
    require_tunnel_quiescent(directory)


def test_preference_expiry_requires_verified_restoration(pair):
    world, effects, selector, auth, _ = pair()
    rank(world, selector, auth)
    identity = selector().request("prefer", "preferred", auth, world.now)
    world.advertised_metric["preferred"] = 5
    controller = drive(world, selector, auth, steps=4)
    assert controller.preference.record["operation"]["successes"] == 0
    assert selector().request("prefer", "preferred", auth, world.now) == identity
    with pytest.raises(RuntimeError, match="outstanding"):
        selector().request("failover", "backup", auth, world.now)
    world.now += 61
    controller = drive(world, selector, auth, steps=3)
    assert controller.preference.record["operation"]["phase"] == "verify-restore"
    assert world.selected_path() == "backup"
    world.advertised_metric.clear()
    controller = drive(world, selector, auth, steps=2)
    assert controller.preference.record["operation"]["phase"] == "failed"
    assert controller.preference.record["committed"] == {"site": "backup"}


@pytest.mark.parametrize("change", ["generation", "incarnation", "epoch", "boot"])
def test_runtime_preference_is_bound_to_authority(pair, change):
    world, effects, selector, auth, state = pair("single" if change == "boot" else "vm-ha")
    rank(world, selector, auth)

    def effective(a):
        return tunnel_runtime.effective_config(effects.cfg, read_state(state), a, state.parent)[
            "_bgp_preferences"
        ]

    assert effective(auth) == {"site": "backup"}
    newer = replace(
        auth,
        **{
            ("boot_id" if change == "boot" else change): (
                2 if change == "incarnation" else "b" * 64
            )
        },
    )
    assert effective(newer) == {}
    selector().tick(newer, world.now)
    assert effective(auth) == {"site": "backup"}
    effects.revalidate = lambda value: value == newer
    selector().bind(newer)
    assert effective(auth) == effective(newer) == {}


def test_corrupt_or_foreign_preference_blocks_replay(pair):
    from nebius_vpngw.agent.vm_ha.store import CorruptStateError, _envelope, atomic_write_json
    from nebius_vpngw.agent.vm_ha.tunnel_preference import NAME

    world, effects, selector, auth, state = pair()
    rank(world, selector, auth)
    record = selector().preference.record
    path = state.parent / NAME
    path.write_text("{}")
    with pytest.raises(CorruptStateError):
        selector()
    record["committed"]["site"] = record["operation"]["target"] = "foreign"
    atomic_write_json(path, _envelope(record))
    with pytest.raises(CorruptStateError):
        selector().bind(auth)


@pytest.mark.parametrize("topology", ["single", "vm-ha"])
@pytest.mark.parametrize("point", ["before", "loaded", "soft", "commit"])
def test_interrupted_preference_resumes_without_repeating_verified_effects(
    pair, monkeypatch, topology, point
):
    world, effects, selector, auth, _ = pair(topology)
    request = selector()
    op_id = request.request("prefer", "backup", auth, world.now)
    deadline = request.preference.record["operation"]["deadline"]
    writes = world.reloads

    class Interrupted(BaseException):
        pass

    def interrupted(argv, timeout):
        result = world.command(argv, timeout)
        if point == "loaded" and argv == ("vtysh", "-b"):
            raise Interrupted
        if point == "soft" and argv[0] == "vtysh" and argv[-1].endswith(" soft"):
            raise Interrupted
        return result

    if point in {"loaded", "soft"}:
        with monkeypatch.context() as patch:
            patch.setattr(effects, "command_runner", interrupted)
            with pytest.raises(Interrupted):
                request.tick(auth, world.now)
        world.converge()
        assert world.selected_path() == "backup"
    elif point == "commit":
        drive(world, selector, auth, steps=2)
        controller = selector()
        assert controller.preference.record["operation"]["successes"] == 1

        def crash_before_commit():
            assert controller.preference.record["operation"]["phase"] == "succeeded"
            raise Interrupted

        monkeypatch.setattr(controller.preference, "_save", crash_before_commit)
        with pytest.raises(Interrupted):
            controller.tick(auth, world.now + 1)
        world.now += 1
    resumed = selector()
    assert resumed.preference.record["committed"] == {}
    resumed.bgp_confirmation_gap = True
    resumed.tick(auth, world.now + 1)
    world.now += 1
    world.converge()
    op = selector().preference.record["operation"]
    assert op["phase"] == "verify" and op["successes"] <= 1
    assert op["id"] == op_id and op["deadline"] == deadline
    assert world.reloads == writes + 1
    completed = drive(world, selector, auth, steps=2)
    assert completed.preference.record["operation"]["result"] == "verified"
    assert completed.preference.record["committed"] == {"site": "backup"}
    assert world.reloads == writes + 1
    assert rank(world, selector, auth, None, reset=True) == {}


def test_unknown_preference_evidence_and_interrupted_restore_never_certify(pair):
    world, effects, selector, auth, _ = pair()
    identity = selector().request("prefer", "backup", auth, world.now)
    first = drive(world, selector, auth, steps=2)
    assert first.preference.record["operation"]["successes"] == 1
    world.unavailable.add(("vtysh", "-c", "show running-config"))
    assert drive(world, selector, auth, steps=2).preference.record["operation"]["successes"] == 0
    world.now += 61
    world.unavailable.add(("vtysh", "-b"))
    blocked = drive(world, selector, auth, steps=2)
    assert blocked.preference.record["operation"]["phase"] == "restore"
    assert world.selected_path() == "backup"
    assert selector().request("prefer", "backup", auth, world.now) == identity
    with pytest.raises(RuntimeError, match="outstanding"):
        selector().request("reset", None, auth, world.now)
    world.unavailable.remove(("vtysh", "-b"))
    blocked = drive(world, selector, auth, steps=3)
    assert blocked.preference.record["operation"]["phase"] == "verify-restore"
    assert world.selected_path() == "preferred"
    world.unavailable.clear()
    recovered = drive(world, selector, auth, steps=2)
    assert recovered.preference.record["operation"]["result"] == "previous-policy-restored"
    assert recovered.preference.record["committed"] == {}


def test_ha_preference_verifies_on_two_distant_controller_passes(pair):
    world, effects, selector, auth, state = pair()
    cfg = mailbox_ready(effects, auth)
    submitted = world.now
    request = dict(authority=asdict(auth), verb="prefer", target="backup")
    accepted = submit_request(cfg, state.parent, request, now=submitted)
    world.now = submitted + 8
    controller = agent_pass(world, selector, auth, state.parent)
    op = controller.preference.record["operation"]
    assert op["deadline"] == submitted + 30
    assert op["phase"] == "verify"
    writes = world.reloads
    # The first native report came 28 seconds after enqueue on a live owner.
    world.now = submitted + 28
    selector().tick(auth, world.now)
    assert selector().preference.record["operation"]["successes"] == 1
    assert submit_request(cfg, state.parent, request, now=world.now) == accepted
    world.now = submitted + 37
    selector().tick(auth, world.now)
    finished = selector().preference.record["operation"]
    assert finished["id"] == accepted["operation_id"]
    assert finished["deadline"] == op["deadline"]
    assert finished["phase"] == "succeeded"
    assert world.reloads == writes


@pytest.mark.parametrize("topology", ["single", "vm-ha"])
def test_preference_cannot_activate_after_original_mutation_budget(pair, topology):
    world, _, selector, auth, _ = pair(topology)
    identity = selector().request("prefer", "backup", auth, world.now)
    writes = world.reloads
    world.now += 30
    controller = selector()
    controller.bgp_confirmation_gap = True
    controller.tick(auth, world.now)
    op = controller.preference.record["operation"]
    assert op["id"] == identity and op["phase"] == "verify-restore"
    assert world.reloads == writes and world.selected_path() == "preferred"


@pytest.mark.parametrize(("topology", "cutoff"), [("single", 29), ("vm-ha", 59)])
def test_preference_verification_budget_never_renews(pair, topology, cutoff):
    world, _, selector, auth, _ = pair(topology)
    original = world.now
    op_id = selector().request("prefer", "backup", auth, original)
    drive(world, selector, auth, steps=1)
    resumed = selector()
    resumed.bgp_confirmation_gap = True
    resumed.tick(auth, original + cutoff - 1)
    op = resumed.preference.record["operation"]
    assert op["successes"] == 1
    assert op["deadline"] == original + 29
    assert selector().request("prefer", "backup", auth, original + cutoff - 1) == op_id
    late = selector()
    late.tick(auth, original + cutoff)
    assert late.preference.record["operation"]["phase"] == "verify-restore"
    assert late.preference.record["committed"] == {}
