"""Native service definitions and observations for one local WireGuard interface."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import plistlib
import re
import time
from pathlib import Path

from nacl.encoding import Base64Encoder
from nacl.public import PrivateKey

from .wireguard_device_profile import DeviceProfile
from .wireguard_local_host import LocalHost
from .wireguard_verification import resolve_addresses


def public_identity(profile: DeviceProfile) -> bytes:
    return bytes(
        PrivateKey(profile.private_key.encode(), encoder=Base64Encoder).public_key.encode(
            Base64Encoder
        )
    )


class DeviceService:
    def __init__(self, host: LocalHost, name: str):
        self.host = host
        self.name = name
        self.config = host.config / (name + ".conf")
        if host.mac:
            self.label = "com.nebius.cxcli.wireguard." + name
            self.unit = "system/" + self.label
            self.definition = Path("/Library/LaunchDaemons") / (self.label + ".plist")
        else:
            self.unit = "wg-quick@" + name + ".service"
            self.definition = (
                Path("/etc/systemd/system") / (self.unit + ".d") / "50-nebius-cxcli.conf"
            )

    def definition_bytes(self) -> bytes:
        if self.host.mac:
            return plistlib.dumps(
                {
                    "Label": self.label,
                    "ProgramArguments": [
                        str(self.host.mac_bin / "bash"),
                        str(self.host.mac_bin / "wg-quick"),
                        "up",
                        str(self.config),
                    ],
                    "RunAtLoad": True,
                    "KeepAlive": True,
                    "ThrottleInterval": 30,
                    "EnvironmentVariables": {
                        "PATH": self.host.env["PATH"],
                        "WG_QUICK_USERSPACE_IMPLEMENTATION": str(
                            self.host.mac_bin / "wireguard-go"
                        ),
                    },
                }
            )
        return (
            f"[Unit]\nStartLimitIntervalSec=0\n[Service]\nRestart=on-failure\n"
            f"RestartSec=30s\nTimeoutStartSec=60s\nEnvironment=PATH={self.host.env['PATH']}\n"
        ).encode()

    def mac_disabled(self):
        disabled = self.host.text(["launchctl", "print-disabled", "system"])
        return bool(re.search(rf'"{re.escape(self.label)}"\s*=>\s*(?:disabled|true)', disabled))

    def validate_handoff(self, directory: Path, definition: bytes):
        """Have the native parser check the candidate before stopping a live tunnel."""
        if self.host.mac:
            candidate = directory / self.definition.name
            check = ["/usr/bin/plutil", "-lint", "--", candidate]
        else:
            # Apply the per-instance overrides after the distribution's template,
            # in a separate search path that cannot activate a service.
            template = self.host.read(Path("/usr/lib/systemd/system/wg-quick@.service"))
            if template is None:
                raise RuntimeError("The distribution WireGuard service template is missing.")
            definition = template + b"\n" + definition
            candidate = directory / self.unit
            check = [self.host.tool("systemd-analyze"), "verify", "--man=no", candidate]
        self.host.write(candidate, definition)
        try:
            self.host.run(check)
        finally:
            self.host.run(["rm", "-f", candidate])

    def enabled(self):
        if self.host.mac:
            return self.host.exists(self.definition) and not self.mac_disabled()
        result = self.host.run(["systemctl", "is-enabled", self.unit], allowed=(0, 1, 3, 4))
        return result.stdout.strip() == b"enabled"

    def loaded(self):
        if self.host.mac:
            return (
                self.host.run(["launchctl", "print", self.unit], allowed=(0, 3, 113)).returncode
                == 0
            )
        return (
            self.host.run(
                ["systemctl", "is-active", "--quiet", self.unit], allowed=(0, 3, 4)
            ).returncode
            == 0
        )

    def apply(self):
        if self.host.mac:
            self.check_service_owner()
            self.host.run(["launchctl", "enable", self.unit])
            if not self.loaded():
                self.host.run(["launchctl", "bootstrap", "system", self.definition])
            elif not self.interface():
                self.host.run(["launchctl", "kickstart", self.unit])
        else:
            self.host.run(["systemctl", "daemon-reload"])
            self.check_service_owner()
            self.host.run(["systemctl", "enable", "--now", "--no-block", self.unit])

    def stop(self):
        if self.host.mac:
            if self.loaded():
                old = self.interface()
                mapping = Path("/private/var/run/wireguard") / (self.name + ".name")
                stamp = self.host.text(["stat", "-f", "%d:%i:%m", mapping]) if old else None
                self.host.run(["launchctl", "bootout", self.unit])
                if old and self.host.exists(mapping):
                    if self.host.text(["stat", "-f", "%d:%i:%m", mapping]) != stamp:
                        raise RuntimeError("WireGuard mapping changed during service shutdown.")
                    if old in self.host.text(["wg", "show", "interfaces"]).split():
                        if self.interface() != old:
                            raise RuntimeError(
                                "WireGuard interface changed during service shutdown."
                            )
                        self.quick("down", self.config)
                    elif not self.host.exists(mapping.parent / (old + ".sock")):
                        self.host.run(["rm", mapping])
                    else:
                        raise RuntimeError(
                            "WireGuard socket is still present after service shutdown."
                        )
        else:
            stopped = self.host.run(["systemctl", "stop", self.unit], allowed=(0, 1))
            if stopped.returncode and (self.interface() or self.loaded()):
                raise RuntimeError("systemd could not stop the WireGuard unit.")

    def disable(self):
        if self.host.mac:
            self.host.run(["launchctl", "disable", self.unit])
        else:
            self.host.run(["systemctl", "disable", self.unit])

    def interface(self, *, starting=False) -> str | None:
        interfaces = self.host.text(["wg", "show", "interfaces"]).split()
        if not self.host.mac:
            if self.name in interfaces:
                return self.name
            if not starting and Path("/sys/class/net", self.name).exists():
                raise RuntimeError("Another interface already owns this profile name.")
            return None
        mapping = Path("/private/var/run/wireguard") / (self.name + ".name")
        raw = self.host.read(mapping)
        if raw is None:
            return None
        actual = raw.decode("ascii").strip()
        if starting and (not actual or actual not in interfaces):
            return None
        if not re.fullmatch(r"utun[0-9]+", actual) or actual not in interfaces:
            raise RuntimeError("WireGuard has a stale or ambiguous utun mapping.")
        sock = mapping.parent / (actual + ".sock")
        if (
            self.host.run(["test", "-S", sock], allowed=(0, 1)).returncode
            or abs(
                int(self.host.text(["stat", "-f", "%m", mapping]))
                - int(self.host.text(["stat", "-f", "%m", sock]))
            )
            >= 2
        ):
            if starting:
                return None
            raise RuntimeError("WireGuard's utun socket does not match its profile mapping.")
        return actual

    def route_devices(self, profile):
        devices = []
        for cidr in profile.routes:
            network = ipaddress.ip_network(cidr)
            probe = network.network_address + (network.num_addresses > 2)
            if probe == ipaddress.ip_interface(profile.address).ip and network.num_addresses > 1:
                probe = network.broadcast_address
            if self.host.mac:
                result = self.host.run(["route", "-n", "get", str(probe)], allowed=(0, 1))
                match = re.search(rb"(?m)^\s*interface:\s*(\S+)", result.stdout)
                devices.append(match[1].decode() if match else None)
            else:
                result = self.host.run(
                    ["ip", "-j", "-4", "route", "get", str(probe)], allowed=(0, 2)
                )
                rows = json.loads(result.stdout) if result.returncode == 0 else []
                devices.append(rows[0].get("dev") if rows else None)
        return devices

    def foreign_route(self, profile, iface):
        """Check split routes across the routing tables, including nested prefixes."""
        requested = [ipaddress.IPv4Network(cidr) for cidr in profile.routes]
        if self.host.mac:
            rows = []
            tunnel_devices = set()
            for line in self.host.text(["netstat", "-rn", "-f", "inet"]).splitlines():
                fields = line.split()
                if len(fields) < 4:
                    continue
                dest, _, flags, dev = fields[:4]
                if re.fullmatch(r"(?:utun|tun|tap|ppp)\d+", dev):
                    tunnel_devices.add(dev)
                if not dest[0].isdigit() or "L" in flags or "W" in flags:
                    continue
                address, slash, mask = dest.partition("/")
                octets = address.split(".")
                prefix = mask if slash else str(8 * len(octets))
                expanded = ".".join(octets + ["0"] * (4 - len(octets)))
                rows.append((f"{expanded}/{prefix}", dev))
        else:
            links = json.loads(self.host.text(["ip", "-j", "-d", "link", "show"]))
            tunnel_devices = {
                link["ifname"]
                for link in links
                if link.get("linkinfo", {}).get("info_kind")
                in {"tun", "tap", "wireguard", "xfrm", "vti", "gre", "ipip"}
                or link.get("link_type") == "ppp"
            }
            routes = json.loads(self.host.text(["ip", "-j", "-4", "route", "show", "table", "all"]))
            rows = [
                (route["dst"], hop.get("dev"))
                for route in routes
                if route.get("table") not in ("local", 255)
                and route.get("dst") not in (None, "default")
                for hop in route.get("nexthops", [route])
            ]
        for dest, dev in rows:
            if dev == iface and iface is not None:
                continue
            existing = ipaddress.IPv4Network(dest, strict=False)
            if iface and dev == "lo0" and existing.with_prefixlen == profile.address:
                continue
            if existing.prefixlen and any(
                existing.subnet_of(wanted) or dev in tunnel_devices and wanted.subnet_of(existing)
                for wanted in requested
            ):
                return True
        return any(dev != iface and dev in tunnel_devices for dev in self.route_devices(profile))

    def check_service_owner(self, *, staged_reload=False):
        if self.host.mac:
            if self.loaded():
                details = self.host.text(["launchctl", "print", self.unit])
                if not re.search(rf"(?m)^\s*path = {re.escape(str(self.definition))}\s*$", details):
                    raise RuntimeError(
                        "An existing system job with this label has a different source."
                    )
        else:
            props = dict(
                line.split("=", 1)
                for line in self.host.text(
                    [
                        "systemctl",
                        "show",
                        "-p",
                        "LoadState,FragmentPath,DropInPaths,NeedDaemonReload",
                        self.unit,
                    ]
                ).splitlines()
            )
            vendor = Path("/usr/lib/systemd/system")
            fragment = Path(props.get("FragmentPath", ""))
            drops = [Path(v) for v in props.get("DropInPaths", "").split()]
            vendor_roots = (vendor, Path("/lib/systemd/system"))
            if (
                props.get("LoadState") != "loaded"
                or fragment.parent not in vendor_roots
                or fragment.resolve() != vendor / "wg-quick@.service"
                or any(
                    d != self.definition
                    and not (
                        any(d.is_relative_to(root) for root in vendor_roots)
                        and d.resolve().is_relative_to(vendor)
                    )
                    for d in drops
                )
            ):
                raise RuntimeError(
                    "Expected the distribution wg-quick service with no foreign local overrides."
                )
            if props.get("NeedDaemonReload") == "yes":
                if not staged_reload:
                    raise RuntimeError(
                        "The systemd definition changed. Inspect it before retrying."
                    )
                # Our staged drop-in can make the manager's view stale. Verify
                # the newly loaded definition before operating on the instance.
                self.host.run(["systemctl", "daemon-reload"])
                self.check_service_owner()

    def preflight(self, profile, iface):
        self.check_service_owner()
        if self.host.mac and profile.dns:
            active_resolvers = re.findall(
                r"(?m)^\s*if_index\s*:\s*\d+\s+\((utun\d+)\)", self.host.text(["scutil", "--dns"])
            )
            if any(other != iface for other in active_resolvers):
                raise RuntimeError(
                    "Another VPN is providing scoped DNS. Resolve DNS ownership before installing this profile."
                )
        identity = public_identity(profile).decode()
        routes = [ipaddress.ip_network(cidr) for cidr in profile.routes]
        for line in self.host.text(["wg", "show", "all", "public-key"]).splitlines():
            other, key = line.split()
            if other == iface:
                continue
            if key == identity:
                raise RuntimeError(
                    "This device profile is already live under another interface name."
                )
            if self.host.mac and profile.dns:
                raise RuntimeError(
                    "Cannot safely assign system DNS alongside another active WireGuard tunnel."
                )
            for peer in self.host.text(["wg", "show", other, "allowed-ips"]).splitlines():
                for value in peer.split()[1:]:
                    if value != "(none)" and any(
                        r.overlaps(ipaddress.ip_network(value)) for r in routes
                    ):
                        raise RuntimeError(
                            "Another active WireGuard tunnel claims a requested route."
                        )
        if self.foreign_route(profile, iface):
            raise RuntimeError("Another interface already claims a requested route or part of it.")

    def mac_dns(self):
        services = self.host.text(["networksetup", "-listallnetworkservices"]).splitlines()[1:]
        return {
            svc: (
                self.host.text(["networksetup", "-getdnsservers", svc]).splitlines(),
                self.host.text(["networksetup", "-getsearchdomains", svc]).splitlines(),
            )
            for item in services
            if (svc := item.removeprefix("*"))
        }

    def dns_matches(self, profile, iface):
        if self.host.mac:
            if not profile.dns:
                return True
            settings = self.mac_dns()
            return bool(settings) and all(
                tuple(servers) == profile.dns for servers, _ in settings.values()
            )
        return self.linux_dns_matches(profile.dns, iface)

    def resolved_dns_matches(self, expected: tuple[str, ...], iface: str) -> bool:
        active = self.host.run(
            ["systemctl", "is-active", "--quiet", "systemd-resolved"], allowed=(0, 3, 4)
        )
        if active.returncode:
            return not expected
        if not expected:
            # A new, unmanaged link can be absent from resolved. Read both
            # complete lists so a command failure cannot mean "no settings".
            link_settings = rf"(?m)^Link \d+ \({re.escape(iface)}\):[ \t]*\S"
            return not any(
                re.search(link_settings, self.host.text(["resolvectl", prop]))
                for prop in ("dns", "domain")
            )
        result = self.host.run(["resolvectl", "dns", iface], allowed=(0, 1))
        servers = tuple(result.stdout.decode().partition(":")[2].split())
        return result.returncode == 0 and servers == expected

    def linux_dns_matches(self, expected: tuple[str, ...], iface: str) -> bool:
        if expected:
            provider = self.host.text(["/bin/sh", "-c", "command -v resolvconf"])
            if Path(self.host.text(["readlink", "-f", provider])).name == "resolvectl":
                return self.resolved_dns_matches(expected, iface)
        elif not self.resolved_dns_matches((), iface):
            return False
        # wg-quick derives the optional record prefix from the first "name*"
        # entry in interface-order for a non-symlink resolvconf provider.
        prefixes = [""]
        order = Path("/etc/resolvconf/interface-order")
        if self.host.exists(order):
            rule = re.search(r"(?m)^[ \t]*([A-Za-z0-9-]+)\*[ \t]*$", self.host.text(["cat", order]))
            if rule:
                prefix = rule[1] + "."
                if not expected:
                    prefixes.append(prefix)
                elif self.host.run(["test", "-L", provider], allowed=(0, 1)).returncode == 1:
                    prefixes = [prefix]
        # Also detect a traditional tun record retained by an earlier provider.
        if not expected and "tun." not in prefixes:
            prefixes.append("tun.")
        # Classic resolvconf and openresolv retain per-interface nameserver records.
        for root in (Path("/run/resolvconf/interface"), Path("/run/resolvconf/interfaces")):
            for prefix in prefixes:
                path = root / (prefix + iface)
                if self.host.exists(path):
                    if not expected:
                        # wg-quick down with no DNS directive would leave even
                        # a search-only resolver record behind.
                        return False
                    raw = self.host.text(["cat", path])
                    return tuple(re.findall(r"(?m)^nameserver\s+(\S+)", raw)) == expected
        return not expected

    def recovery_state(self, profile, iface):
        devices = ["@this" if dev and dev == iface else dev for dev in self.route_devices(profile)]
        dns = self.mac_dns() if self.host.mac else self.host.text(["cat", "/etc/resolv.conf"])
        return hashlib.sha256(json.dumps([devices, dns], sort_keys=True).encode()).hexdigest()

    def endpoint_matches(self, profile, reported):
        fields = reported.split()
        if len(fields) != 2 or fields[0] != profile.peer:
            return False
        expected, _, port = profile.endpoint.rpartition(":")
        live, _, actual_port = fields[1].rpartition(":")
        if port != actual_port:
            return False
        try:
            candidates = [str(ipaddress.ip_address(expected.strip("[]")))]
        except ValueError:
            candidates = resolve_addresses(expected, int(port))
        return live.strip("[]") in candidates

    def matches(self, profile: DeviceProfile, iface: str) -> bool:
        def show(prop):
            return self.host.text(["wg", "show", iface, prop])

        if (
            show("public-key").encode() != public_identity(profile)
            or show("peers") != profile.peer
            or not self.endpoint_matches(profile, show("endpoints"))
            or show("preshared-keys").split() != [profile.peer, profile.psk]
        ):
            return False
        live = show("allowed-ips").split()
        if not live or live[0] != profile.peer or set(live[1:]) != set(profile.routes):
            return False
        keepalive = show("persistent-keepalive").split()
        if keepalive != [profile.peer, str(profile.keepalive) if profile.keepalive else "off"]:
            return False
        if self.host.mac:
            info = self.host.text(["ifconfig", iface])
            addr = profile.address.split("/")[0]
            correct = bool(
                re.search(rf"\binet {re.escape(addr)}\b", info)
                and re.search(rf"\bmtu {profile.mtu}\b", info)
            )
        else:
            rows = json.loads(self.host.text(["ip", "-j", "address", "show", "dev", iface]))
            correct = (
                len(rows) == 1
                and rows[0].get("mtu") == profile.mtu
                and any(
                    f"{a.get('local')}/{a.get('prefixlen')}" == profile.address
                    for a in rows[0]["addr_info"]
                )
            )
        return (
            correct
            and not self.foreign_route(profile, iface)
            and all(dev == iface for dev in self.route_devices(profile))
            and self.dns_matches(profile, iface)
        )

    def traffic(self, profile, iface):
        handshake = self.host.text(["wg", "show", iface, "latest-handshakes"]).split()
        transfer = self.host.text(["wg", "show", iface, "transfer"]).split()
        return (
            len(handshake) == 2
            and handshake[0] == profile.peer
            and 0 <= time.time() - int(handshake[1]) < 180
            and len(transfer) == 3
            and transfer[0] == profile.peer
            and min(map(int, transfer[1:])) > 0
        )

    def wait_live(self, profile):
        deadline = time.monotonic() + 12
        while True:
            iface = self.interface(starting=True)
            if iface and self.matches(profile, iface):
                return iface
            if time.monotonic() >= deadline:
                raise RuntimeError("Previous tunnel did not recover its routes and DNS.")
            time.sleep(0.2)

    def wait(self, profile):
        deadline = time.monotonic() + 20
        while True:
            iface = self.interface(starting=True)
            if iface and self.loaded() and self.enabled() and self.matches(profile, iface):
                return iface
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    "The local WireGuard service did not reach the requested profile and routes."
                )
            time.sleep(0.5)

    def manual_allowed(self, iface, profile):
        if self.host.mac:
            if not profile.dns:
                # Darwin wg-quick writes DNS to all network services and keeps
                # the original settings only in its running route monitor.
                settings = self.mac_dns()
                if not settings or any(
                    servers != [f"There aren't any DNS Servers set on {name}."]
                    for name, (servers, _) in settings.items()
                ):
                    raise RuntimeError(
                        "Cannot confirm that the manual tunnel has no DNS settings. "
                        "Stop it with its original profile before installing."
                    )
            # Identifiable system jobs must be stopped by their own manager.
            for plist in Path("/Library/LaunchDaemons").glob("*.plist"):
                if plist == self.definition:
                    continue  # The caller separately checks this job's receipt and loaded state.
                try:
                    data = plistlib.loads(plist.read_bytes())
                except (OSError, ValueError, plistlib.InvalidFileException):
                    raise RuntimeError(
                        "Cannot establish ownership of the existing VPN service."
                    ) from None
                args = data.get("ProgramArguments", [])
                if any("wg-quick" in str(v) for v in args) and any(
                    v == self.name or Path(str(v)).name == self.config.name for v in args
                ):
                    return False
        else:
            if not profile.dns and not self.linux_dns_matches((), iface):
                raise RuntimeError(
                    "Cannot confirm the manual tunnel has no per-interface DNS. "
                    "Supply its original profile before transferring it."
                )
            for manager in ("NetworkManager", "systemd-networkd"):
                if self.host.run(
                    ["systemctl", "is-active", "--quiet", manager], allowed=(0, 3, 4)
                ).returncode:
                    continue
                if manager == "NetworkManager":
                    state = self.host.text(
                        ["nmcli", "-g", "GENERAL.STATE", "device", "show", iface]
                    )
                    if "externally" not in state and not state.startswith("10 "):
                        return False
                else:
                    result = json.loads(
                        self.host.text(["networkctl", "--json=short", "status", iface])
                    )
                    if result.get("AdministrativeState") != "unmanaged":
                        return False
        return True

    def quick(self, action, path):
        prefix = (
            [str(self.host.mac_bin / "bash"), str(self.host.mac_bin / "wg-quick")]
            if self.host.mac
            else [self.host.tool("wg-quick")]
        )
        previous = self.interface() if self.host.mac and action == "down" else None
        self.host.run([*prefix, action, path], timeout=30)
        if previous:
            deadline = time.monotonic() + 10
            while previous in self.host.text(["ifconfig", "-l"]).split():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Darwin is still tearing down the previous tunnel.")
                time.sleep(0.2)
