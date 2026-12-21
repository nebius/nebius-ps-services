"""Acquire distro or MacPorts WireGuard tools without installing a user login job."""

from __future__ import annotations

import os
import platform
import re
import shutil
from pathlib import Path

from .wireguard_local_host import SYSTEM_PATH, LocalHost, trusted_executable, trusted_file

# https://github.com/macports/macports-base/releases/download/v2.12.7/MacPorts-2.12.7.chk.txt
_MACPORTS = {
    "14": ("Sonoma", "6e6e8a96f051035b34bf5e4c48f889370056f6139f05029dbc20bedfd1b65c4a"),
    "15": ("Sequoia", "87b2e87ed7adc4aca947b42eb7ff991614cc0edfccb486237f2bbc75f28aae63"),
    "26": ("Tahoe", "588f14ccd3c6199559a070a80e6cddd6871721a08cc434775bf54378fd667910"),
    "27": ("GoldenGate", "e81cc182808a7c94f72a2121c7c7cabc9f135b88b9a88d477635f0912826da7e"),
}


def bootstrap_macports(host: LocalHost):
    major = platform.mac_ver()[0].split(".")[0]
    if major not in _MACPORTS:
        raise RuntimeError("This macOS release needs an administrator-installed MacPorts runtime.")
    family, digest = _MACPORTS[major]
    filename = f"MacPorts-2.12.7-{major}-{family}.pkg"
    url = "https://github.com/macports/macports-base/releases/download/v2.12.7/" + filename
    # All verification and installation use the same file inside a root-owned directory.
    temp = Path(host.text(["/usr/bin/mktemp", "-d", "/private/var/tmp/cxcli-macports.XXXXXXXX"]))
    pkg = temp / filename
    try:
        host.run(
            [
                "/usr/bin/curl",
                "-q",
                "--fail",
                "--location",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--max-filesize",
                "16777216",
                "--output",
                pkg,
                url,
            ],
            timeout=180,
        )
        if host.text(["/usr/bin/shasum", "-a", "256", pkg]).split()[0] != digest:
            raise RuntimeError("MacPorts installer failed the release checksum check.")
        signature = host.text(["/usr/sbin/pkgutil", "--check-signature", pkg])
        if not re.search(
            r"(?m)^\s*1\. Developer ID Installer: Joshua Root \(QTA3A3B7F3\)\s*$", signature
        ):
            raise RuntimeError("Unexpected MacPorts installer signer.")
        host.run(["/usr/sbin/spctl", "--assess", "--type", "install", pkg])
        host.run(["/usr/sbin/installer", "-pkg", pkg, "-target", "/"], timeout=600)
    finally:
        host.run(["/bin/rm", "-f", pkg])
        host.run(["/bin/rmdir", temp])


def check_macos_libraries(executables: list[Path]) -> None:
    """Inspect binaries as data before a privileged boot job can load their libraries."""
    # macholib is Darwin-only and does not ship typing metadata.
    from macholib.mach_o import (  # type: ignore[import-not-found,import-untyped]
        LC_DYLD_ENVIRONMENT,
        LC_LAZY_LOAD_DYLIB,
        LC_LOAD_DYLINKER,
    )
    from macholib.MachO import MachO, lc_str_value  # type: ignore[import-not-found,import-untyped]

    pending = list(executables)
    checked: set[Path] = set()
    while pending:
        binary = pending.pop()
        if binary in checked:
            continue
        checked.add(binary)
        try:
            headers = MachO(str(binary)).headers
            for header in headers:
                libraries = [name for _, _, name in header.walkRelocatables()]
                for command in header.commands:
                    kind, value, _ = command
                    if kind.cmd == LC_DYLD_ENVIRONMENT:
                        raise ValueError
                    if kind.cmd in (LC_LOAD_DYLINKER, LC_LAZY_LOAD_DYLIB):
                        libraries.append(lc_str_value(value.name, command).decode())
                for name in libraries:
                    path = Path(name)
                    # System libraries can exist only in the sealed dyld shared cache.
                    if not path.is_absolute() or ".." in path.parts:
                        raise ValueError
                    if path.is_relative_to("/usr/lib") or path.is_relative_to("/System/Library"):
                        continue
                    pending.append(trusted_file(path, True))
        except (OSError, ValueError, TypeError) as error:
            raise RuntimeError(
                f"Cannot verify the boot-time libraries for {binary.name}."
            ) from error


def use_mac_runtime(host, directory):
    paths = [directory / name for name in ("bash", "wg", "wg-quick", "wireguard-go")]
    if not all(path.is_file() for path in paths):
        return False
    binaries = [trusted_executable(path, True) for path in paths]
    check_macos_libraries(
        [
            path
            for path, original in zip(binaries, paths, strict=True)
            if original.name != "wg-quick"
        ]
    )
    # Direct invocation uses this Bash even on machines whose system Bash is 3.x.
    if host.run(
        [directory / "bash", "--noprofile", "--norc", "-c", "(( BASH_VERSINFO[0] >= 4 ))"],
        allowed=(0, 1),
    ).returncode:
        return False
    host.mac_bin = directory
    host.path = f"{SYSTEM_PATH}:{directory}"
    host.env["PATH"] = host.path
    return True


def macports_launcher(host: LocalHost, prefix: Path) -> Path:
    """Verify the installed system package and its Tcl runtime before using port."""
    port = trusted_executable(prefix / "bin/port", True)
    if "org.macports.MacPorts" not in host.text(["/usr/sbin/pkgutil", "--file-info", port]).split():
        raise RuntimeError("The existing port launcher has no MacPorts system package receipt.")
    with port.open("rb") as stream:
        shebang = stream.readline(256).strip()
    if not re.fullmatch(rb"#!/opt/local/libexec/macports/bin/tclsh[0-9.]+", shebang):
        raise RuntimeError("The installed MacPorts launcher has an unrecognized interpreter.")
    interpreter = trusted_executable(Path(os.fsdecode(shebang[2:])), True)
    check_macos_libraries([interpreter])
    # Tcl loads scripts and extensions from its base installation. Refuse
    # customized writable or linked trees before invoking its package manager.
    for root in (
        prefix / "libexec/macports",
        prefix / "etc/macports",
        prefix / "var/macports/registry",
    ):
        for ancestor in [*reversed(root.parents), root]:
            host.check_node(ancestor, directory=True)
        unsafe = host.text(
            [
                "/usr/bin/find",
                "-x",
                root,
                "(",
                "!",
                "-user",
                "root",
                "-o",
                "-perm",
                "+0022",
                "-o",
                "-acl",
                "-o",
                "-type",
                "l",
                ")",
                "-print",
                "-quit",
            ]
        )
        if unsafe:
            raise RuntimeError(
                f"The existing MacPorts installation needs administrator review at {root}."
            )
    return port


def mac_tools(host: LocalHost):
    # Keep even package installer subprocesses away from an untrusted /opt/local.
    host.env["PATH"] = SYSTEM_PATH
    prefix = Path("/opt/local")
    for ancestor in (
        Path("/opt"),
        prefix,
        prefix / "bin",
        prefix / "sbin",
        prefix / "etc",
        prefix / "etc/macports",
    ):
        if os.path.lexists(ancestor):
            host.check_node(ancestor, directory=True)
    if use_mac_runtime(host, prefix / "bin"):
        return
    # A common user-owned Homebrew prefix is never executed by the boot service.
    # Fully administrator-controlled standalone toolchains can be reused.
    for directory in (Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
        try:
            if use_mac_runtime(host, directory):
                return
        except (OSError, RuntimeError):
            continue
    port = prefix / "bin/port"
    if not port.exists():
        if prefix.exists():
            raise RuntimeError(
                "Existing /opt/local has no trusted MacPorts installation. Check it before retrying."
            )
        bootstrap_macports(host)
    executable = macports_launcher(host, prefix)
    try:
        host.run([executable, "-b", "install", "wireguard-tools"], timeout=900)
    except RuntimeError:
        raise RuntimeError(
            "MacPorts could not install prebuilt wireguard-tools. Check MacPorts binary availability for this macOS release and retry."
        ) from None
    if not use_mac_runtime(host, prefix / "bin"):
        raise RuntimeError(
            "MacPorts did not provide a complete WireGuard runtime with Bash 4 or later."
        )


def linux_tools(host: LocalHost, dns: bool):
    if not Path("/run/systemd/system").is_dir():
        raise RuntimeError("WireGuard boot installation requires Linux running systemd.")
    if not all(shutil.which(x, path=host.path) for x in ("wg", "wg-quick", "ip")):
        distro = platform.freedesktop_os_release()["ID"]
        if distro in ("debian", "ubuntu"):
            host.run([host.tool("apt-get"), "update"], timeout=300)
            install = ["apt-get", "-y", "--no-remove", "install", "wireguard-tools", "iproute2"]
        elif distro == "fedora":
            install = ["dnf", "install", "-y", "wireguard-tools", "iproute"]
        elif distro == "arch":
            install = ["pacman", "-S", "--needed", "--noconfirm", "wireguard-tools", "iproute2"]
        elif distro.startswith("opensuse"):
            install = ["zypper", "--non-interactive", "install", "wireguard-tools", "iproute2"]
        else:
            raise RuntimeError(
                "Install this distribution's wireguard-tools and iproute2 packages, then retry on systemd."
            )
        host.run([host.tool(install[0]), *install[1:]], timeout=600)
    for tool in ("wg", "wg-quick", "ip", "systemctl"):
        host.tool(tool)
    if dns and not shutil.which("resolvconf", path=host.path):
        if (
            not shutil.which("resolvectl", path=host.path)
            or host.run(
                ["systemctl", "is-active", "--quiet", "systemd-resolved"], allowed=(0, 3, 4)
            ).returncode
        ):
            raise RuntimeError(
                "This profile specifies DNS. Install a resolvconf provider compatible with the current resolver, then retry."
            )
        # resolvectl selects its documented resolvconf interface by argv[0].
        directory = host.state / "bin"
        host.directory(directory)
        link = directory / "resolvconf"
        target = host.tool("resolvectl")
        if not host.exists(link):
            host.run(["ln", "-s", target, link])
        if host.text(["readlink", link]) != target:
            raise RuntimeError("Unexpected managed resolvconf target.")
        host.env["PATH"] = f"{directory}:{host.path}"
    elif dns:
        resolver = host.tool("resolvconf")
        if Path(resolver).name == "resolvectl":
            if host.run(
                ["systemctl", "is-active", "--quiet", "systemd-resolved"], allowed=(0, 3, 4)
            ).returncode:
                raise RuntimeError(
                    "The configured resolvconf provider requires an active systemd-resolved service."
                )
        else:
            host.run([resolver, "-l"])
