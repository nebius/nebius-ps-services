"""Private fixed Helm subprocess custody; no ambient configuration or retry."""

from __future__ import annotations

import asyncio
import os
import signal
import stat
import subprocess
import tempfile
from pathlib import Path
from time import monotonic
from typing import BinaryIO


class FoundationProcessError(ValueError):
    """Content-free failure; custody stays with the retained process owner."""


class _Helm:
    def __init__(self, root: Path, authority=None):
        self.root = root
        self.authority = authority
        self.child: subprocess.Popen | None = None
        self.started = False
        self.spawn_failed = False
        self.commands: list[str] = []
        self._output: BinaryIO | None = None
        self.quiet = True

    def _group_present(self) -> bool:
        if self.child is None:
            return False
        self.child.poll()  # Reap the direct child before checking the retained group.
        try:
            os.killpg(self.child.pid, 0)
        except ProcessLookupError:
            return False
        return True

    async def stop(self) -> None:
        """Cleanup may outlive authority; it never authorizes another command."""
        if self.child is None:
            if self._output is not None:
                self._output.close()
                self._output = None
            return
        for sig, duration in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 3.0)):
            if not self._group_present():
                break
            os.killpg(self.child.pid, sig)
            until = monotonic() + duration
            while self._group_present() and monotonic() < until:
                await asyncio.sleep(0.025)
        self.quiet = not self._group_present()
        if not self.quiet:
            # In particular, retain all private credential files on this failure.
            raise FoundationProcessError("foundation_cleanup_unconfirmed")
        self.child.wait()
        if self._output is not None:
            self._output.close()
            self._output = None

    async def run(
        self, operation: str, args: tuple[str, ...], *, deadline: float, limit: int = 1024**2
    ) -> tuple[int, bytes]:
        expected = ("show-installed", "show-archive", "template", "install")
        if (
            len(self.commands) >= len(expected)
            or operation != expected[len(self.commands)]
            or not self.quiet
            or deadline <= monotonic()
        ):
            raise FoundationProcessError("foundation_process_order")
        environment = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.root),
            "TMPDIR": str(self.root),
            "HELM_CONFIG_HOME": str(self.root / "helm-config"),
            "HELM_CACHE_HOME": str(self.root / "helm-cache"),
            "HELM_DATA_HOME": str(self.root / "helm-data"),
            "HELM_PLUGINS": str(self.root / "no-plugins"),
            "HELM_DRIVER": "secret",
            "KUBECONFIG": str(self.root / "no-cluster"),
        }
        self._output = tempfile.TemporaryFile(dir=self.root)  # noqa: SIM115 - retained until group quiet
        self.commands.append(operation)
        try:
            if operation == "install":
                from ai_support.deployment_control.foundation_inputs import _Authority

                if type(self.authority) is not _Authority:
                    raise FoundationProcessError("foundation_authority_missing")
                self.authority.check()
            if monotonic() >= deadline:
                raise FoundationProcessError("foundation_process_limit")
            # Synchronous creation avoids an asynchronous spawn-to-owner handoff gap.
            self.child = None
            try:
                self.child = subprocess.Popen(
                    (str(self.root / "helm"), *args),
                    cwd=self.root,
                    env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=self._output,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            except OSError:
                self.spawn_failed = operation == "install"
                raise
            self.started = operation == "install" or self.started
            self.quiet = False
            while self.child.poll() is None:
                if monotonic() >= deadline or os.fstat(self._output.fileno()).st_size > limit:
                    raise FoundationProcessError("foundation_process_limit")
                await asyncio.sleep(0.025)
            code = self.child.returncode
            if self._group_present():
                raise FoundationProcessError("foundation_child_group_active")
            self.quiet = True
            self._output.seek(0)
            output = self._output.read(limit + 1)
            if len(output) > limit or monotonic() >= deadline:
                raise FoundationProcessError("foundation_process_limit")
            return code, output
        finally:
            # Retain the handle until the actual child and its group are absent.
            cleanup = asyncio.create_task(self.stop())
            cancelled = False
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    cancelled = True
            cleanup.result()
            if cancelled:
                raise asyncio.CancelledError


def _private_directory(root: Path) -> None:
    if not isinstance(root, Path) or not root.is_absolute():
        raise ValueError("foundation_private_directory")
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
        or root.resolve() != root
        or any(root.iterdir())
    ):
        raise ValueError("foundation_private_directory")


def _write(root: Path, name: str, content: bytes, mode: int = 0o400) -> Path:
    path = root / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    return path
