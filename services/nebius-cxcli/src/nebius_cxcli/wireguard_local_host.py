"""Minimal native administrator operations for the device installer."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
from contextlib import contextmanager
from functools import cache
from pathlib import Path

SYSTEM_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"


class LocalHost:
    def __init__(self, system: str):
        self.mac = system == "Darwin"
        self.mac_bin = Path("/opt/local/bin")
        trusted_file.cache_clear()
        self.path = SYSTEM_PATH + (":/opt/local/bin:/opt/local/sbin" if self.mac else "")
        self.env = {
            "PATH": SYSTEM_PATH,
            "LC_ALL": "C",
            "HOME": "/var/root" if self.mac else "/root",
        }
        self.config = Path("/private/etc/wireguard" if self.mac else "/etc/wireguard")
        self.state = self.config / ".nebius-cxcli"

    def authorize(self):
        if not os.geteuid():
            return
        # Some sudo policies grant individual commands without a password while
        # still requiring a terminal for "sudo -v".
        if (
            subprocess.run(
                ["/usr/bin/sudo", "-n", "--", "/usr/bin/true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        ):
            return
        if subprocess.run(["/usr/bin/sudo", "-v"], check=False).returncode:
            raise RuntimeError("Administrator access is required to install the device profile.")

    def run(self, args, *, data=None, allowed=(0,), timeout=20):
        # Never interpolate profile data in a command or include native diagnostics in errors.
        command = [str(arg) for arg in args]
        prefix = ["/usr/bin/sudo", "-n", "--"] if os.geteuid() else []
        try:
            result = subprocess.run(
                [
                    *prefix,
                    "/usr/bin/env",
                    "-i",
                    *(f"{k}={v}" for k, v in self.env.items()),
                    *command,
                ],
                input=data if data is not None else b"",
                capture_output=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError(
                f"{Path(command[0]).name} could not complete within its time limit."
            ) from None
        if result.returncode not in allowed:
            raise RuntimeError(f"{Path(command[0]).name} failed (exit {result.returncode}).")
        return result

    def text(self, args):
        return self.run(args).stdout.decode().strip()

    def exists(self, path):
        # A broken symlink also occupies its path.
        return (
            self.run(
                ["/bin/sh", "-c", 'test -e "$1" || test -L "$1"', "sh", path], allowed=(0, 1)
            ).returncode
            == 0
        )

    def check_node(self, path, *, directory=False, private=False):
        """Inspect as administrator so protected configuration directories can be traversed."""
        path = Path(path)
        test = 'test ! -L "$1" && test -d "$1"' if directory else 'test ! -L "$1" && test -f "$1"'
        self.run(["/bin/sh", "-c", test, "sh", path])
        args = ["stat", "-f", "%u:%Lp"] if self.mac else ["stat", "-c", "%u:%a"]
        uid, mode = self.text([*args, path]).split(":")
        if uid != "0" or int(mode, 8) & (0o077 if private else 0o022):
            raise RuntimeError(f"Expected an administrator-controlled path: {path}")
        if self.mac:
            acl = self.text(["/bin/ls", "-lde", path]).splitlines()[1:]
            if any(
                " allow " in line
                and (
                    private
                    or re.search(r"write|append|delete|add_file|add_subdirectory|chown", line)
                )
                for line in acl
            ):
                raise RuntimeError(
                    f"An ACL allows changes to an administrator-controlled path: {path}"
                )

    def directory(self, path):
        path = Path(path)
        # Callers provide canonical paths below protected system directories.
        for node in [*reversed(path.parents), path]:
            if not self.exists(node):
                self.run(["mkdir", "-m", "0700", node])
            self.check_node(node, directory=True)

    def read(self, path, *, private=False):
        if not self.exists(path):
            return None
        self.check_node(path, private=private)
        if (
            int(self.text(["stat", "-f", "%z", path] if self.mac else ["stat", "-c", "%s", path]))
            > 256 * 1024
        ):
            raise RuntimeError("Unexpected oversized WireGuard installation file.")
        return self.run(["cat", path]).stdout

    def write(self, path, data, *, mode="0600"):
        self.directory(path.parent)
        if self.exists(path):
            self.check_node(path)
        # mktemp creates an exclusive root-owned file in the already protected directory.
        temp = self.text(["mktemp", str(path.parent / ".cxcli-wg.XXXXXXXX")])
        try:
            self.check_node(temp, private=True)
            self.run(["/bin/sh", "-c", 'cat > "$1"', "sh", temp], data=data)
            self.run(["chmod", mode, temp])
            self.run(["mv", "-f", temp, path])
        finally:
            self.run(["rm", "-f", temp])

    @contextmanager
    def lock(self):
        import fcntl

        base = Path("/private/etc" if self.mac else "/run")
        target = base / "nebius-cxcli-wireguard.lock"
        self.check_node(base, directory=True)
        self.run(
            [
                "/bin/sh",
                "-c",
                'umask 022; set -C; if test ! -e "$1"; then : > "$1" || test -f "$1"; fi',
                "sh",
                target,
            ]
        )
        self.check_node(target)
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("Another local WireGuard installation is in progress.") from None
            yield
        finally:
            os.close(fd)

    def tool(self, name):
        path = shutil.which(name, path=self.path)
        if not path:
            raise RuntimeError(f"Required system tool is unavailable: {name}")
        return str(trusted_executable(Path(path), self.mac))


@cache
def trusted_file(path: Path, mac: bool) -> Path:
    """Resolve each link from a protected directory. Cache only for this installer invocation."""
    if not path.is_absolute():
        raise RuntimeError("Expected an absolute system path.")
    links = 0

    def check(candidate: Path) -> Path:
        nonlocal links
        if candidate == candidate.parent:
            return candidate
        parent = check(candidate.parent)
        if candidate.name == "..":
            return parent.parent
        entry = parent / candidate.name
        info = entry.lstat()
        if stat.S_ISLNK(info.st_mode):
            links += 1
            if links > 40:
                raise RuntimeError(f"Too many symbolic links in {path}.")
            return check(parent / os.readlink(entry))
        if info.st_uid or info.st_mode & 0o022:
            raise RuntimeError(f"Unsafe executable search path: {entry}")
        if mac:
            acl = subprocess.run(
                ["/bin/ls", "-lde", entry],
                capture_output=True,
                check=True,
                timeout=5,
                env={"LC_ALL": "C", "PATH": SYSTEM_PATH},
            ).stdout.decode()
            if any(
                " allow " in line
                and re.search(r"write|append|delete|add_file|add_subdirectory|chown", line)
                for line in acl.splitlines()[1:]
            ):
                raise RuntimeError(f"Unsafe executable ACL: {entry}")
        return entry

    actual = check(path)
    if not actual.is_file():
        raise RuntimeError(f"Expected a trusted file: {path}")
    return actual


def trusted_executable(path: Path, mac: bool) -> Path:
    actual = trusted_file(path, mac)
    if not os.access(actual, os.X_OK):
        raise RuntimeError(f"Expected a trusted executable: {path}")
    return actual
