"""Read the passive, single-device profile emitted by the gateway."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .wireguard_clients import _safe_client_config_filename

MAX_PROFILE = 65536
_HOST_LABEL = re.compile(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


@dataclass(frozen=True, repr=False)
class DeviceProfile:
    name: str
    address: str
    mtu: int
    routes: tuple[str, ...]
    dns: tuple[str, ...]
    peer: str
    endpoint: str
    keepalive: int
    private_key: str = field(repr=False)
    psk: str = field(repr=False)

    def encode(self) -> bytes:
        lines = [
            "[Interface]",
            f"PrivateKey = {self.private_key}",
            f"Address = {self.address}",
            f"MTU = {self.mtu}",
        ]
        if self.dns:
            lines.append("DNS = " + ", ".join(self.dns))
        lines.extend(
            [
                "",
                "[Peer]",
                f"PublicKey = {self.peer}",
                f"PresharedKey = {self.psk}",
                f"Endpoint = {self.endpoint}",
                "AllowedIPs = " + ", ".join(self.routes),
            ]
        )
        if self.keepalive:
            lines.append(f"PersistentKeepalive = {self.keepalive}")
        return ("\n".join(lines) + "\n").encode("ascii")


def _key(value: str) -> str:
    decoded = base64.b64decode(value, validate=True)
    if len(decoded) != 32 or not any(decoded) or base64.b64encode(decoded).decode() != value:
        raise ValueError
    return value


def _number(value: str, lo: int, hi: int) -> int:
    if not re.fullmatch(r"[0-9]{1,5}", value) or not lo <= int(value) <= hi:
        raise ValueError
    return int(value)


def _endpoint(value: str) -> str:
    host, sep, port = value.rpartition(":")
    if not sep or not 0 < len(host) <= 253:
        raise ValueError
    if host.startswith("[") and host.endswith("]"):
        host = f"[{ipaddress.IPv6Address(host[1:-1])}]"
        if "%" in host:
            raise ValueError
    elif not all(_HOST_LABEL.fullmatch(part) for part in host.removesuffix(".").split(".")):
        raise ValueError
    return f"{host}:{_number(port, 1, 65535)}"


def parse_profile(name: str, raw: bytes) -> DeviceProfile:
    _safe_client_config_filename(name)
    sections: dict[str, dict[str, str]] = {}
    allowed = {
        "Interface": {"Address", "MTU", "DNS", "PrivateKey"},
        "Peer": {"PublicKey", "PresharedKey", "AllowedIPs", "Endpoint", "PersistentKeepalive"},
    }
    try:
        if len(raw) > MAX_PROFILE:
            raise ValueError
        section = ""
        for line in raw.decode("ascii").splitlines():
            line = line.partition("#")[0].strip()
            if not line:
                continue
            if line in ("[Interface]", "[Peer]"):
                section = line[1:-1]
                if section in sections:
                    raise ValueError
                sections[section] = {}
                continue
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or key not in allowed[section] or key in sections[section]:
                raise ValueError
            sections[section][key] = value.strip()
        if list(sections) != ["Interface", "Peer"]:
            raise ValueError
        interface, peer = sections.values()
        address = ipaddress.IPv4Interface(interface["Address"])
        if address.network.prefixlen != 32:
            raise ValueError
        routes = tuple(str(ipaddress.IPv4Network(v.strip())) for v in peer["AllowedIPs"].split(","))
        dns = (
            tuple(str(ipaddress.IPv4Address(v.strip())) for v in interface["DNS"].split(","))
            if "DNS" in interface
            else ()
        )
        return DeviceProfile(
            name,
            str(address),
            _number(interface["MTU"], 1280, 1420),
            routes,
            dns,
            _key(peer["PublicKey"]),
            _endpoint(peer["Endpoint"]),
            _number(peer.get("PersistentKeepalive", "0"), 0, 65535),
            _key(interface["PrivateKey"]),
            _key(peer["PresharedKey"]),
        )
    except (UnicodeError, ValueError, KeyError, binascii.Error):
        raise RuntimeError(
            "Expected a complete cxcli-issued, single-device WireGuard profile with data-only fields."
        ) from None


def read_profile(path: Path) -> DeviceProfile:
    path = path.expanduser()
    if path.suffix != ".conf":
        raise ValueError("Supply the .conf file issued for this device.")
    _safe_client_config_filename(path.stem)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > MAX_PROFILE
            ):
                raise ValueError
            if sys.platform == "darwin":
                # macOS ACLs can grant access even when the POSIX mode is 0600.
                listing = subprocess.run(
                    ["/bin/ls", "-ilde", str(path.absolute())],
                    capture_output=True,
                    check=True,
                    timeout=5,
                    env={"LC_ALL": "C"},
                ).stdout
                if (
                    int(listing.split(maxsplit=1)[0]) != info.st_ino
                    or any(b" allow " in entry for entry in listing.splitlines()[1:])
                    or not os.path.samestat(info, path.lstat())
                ):
                    raise ValueError
            raw = handle.read(MAX_PROFILE + 1)
            if os.fstat(handle.fileno()).st_ctime_ns != info.st_ctime_ns:
                raise ValueError
    except (ValueError, OSError, subprocess.SubprocessError):
        raise RuntimeError("Supply an owned, private regular .conf file (chmod 600).") from None
    return parse_profile(path.stem, raw)
