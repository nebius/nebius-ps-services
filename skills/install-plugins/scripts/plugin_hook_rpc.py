"""Bounded, local Codex configuration RPC; never starts a thread or a turn."""
from __future__ import annotations

import json
import os
import selectors
import select
import subprocess
import socket
import time

from plugin_native import InstallError
from plugin_hook_socket import HookSocket


class CodexHookRpc:
    """Use the native daemon when available; never start a thread or a turn."""

    def __init__(self, native, cwd, *, timeout=30, require_daemon=False, popen=subprocess.Popen, runner=subprocess.run):
        self.native, self.cwd, self.timeout = native, cwd, timeout
        self.popen, self.process, self.selector = popen, None, None
        self.pending, self.sequence = b"", 0
        self.runner, self.connection = runner, None
        self.require_daemon = require_daemon
        self.runtime = "fresh_server"

    def connect(self):
        try:
            result = self.runner(["codex", "app-server", "daemon", "version"],
                                 cwd=str(self.cwd), env=self.native.env, capture_output=True,
                                 text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise InstallError("HOOK_TIMEOUT", "Native daemon inspection timed out") from exc
        if result.returncode:
            if self.require_daemon or self.native.env.get("CODEX_THREAD_ID"):
                raise InstallError("HOOK_DAEMON_UNAVAILABLE", "The active Codex daemon could not be verified")
            # An external invocation can persist approval for future sessions.
            # Never describe this separate server as refreshing a live runtime.
            self.process = self.popen(
                ["codex", "app-server", "--listen", "stdio://"],
                cwd=str(self.cwd), env=self.native.env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
            )
            os.set_blocking(self.process.stdin.fileno(), False)
            os.set_blocking(self.process.stdout.fileno(), False)
            self.selector = selectors.DefaultSelector()
            self.selector.register(self.process.stdout, selectors.EVENT_READ)
            return
        if len(result.stdout) > 16384:
            raise InstallError("HOOK_PROTOCOL", "Native daemon identity exceeds its bound")
        value = json.loads(result.stdout)
        if not isinstance(value, dict) or value.get("status") != "running":
            raise InstallError("HOOK_DAEMON_IDENTITY", "Native daemon identity is unavailable")
        self.connection = HookSocket(value.get("socketPath"), self.timeout)
        self.runtime = "active_daemon"

    def __enter__(self):
        try:
            self.connect()
            response = self.request("initialize", {
                "clientInfo": {"name": "install_plugins", "version": "1"},
                "capabilities": {"experimentalApi": True},
            })
            if not isinstance(response, dict):
                raise InstallError("HOOK_PROTOCOL", "Native hook protocol is unavailable")
            self.send({"method": "initialized"})
            thread = self.native.env.get("CODEX_THREAD_ID")
            if thread:
                # A daemon from another selected home cannot refresh this task.
                observed = self.request("hooks/list", {"threadId": thread})
                rows = observed.get("data") if isinstance(observed, dict) else None
                if (not isinstance(rows, list) or len(rows) != 1
                        or not isinstance(rows[0], dict) or rows[0].get("errors")
                        or rows[0].get("warnings") or not isinstance(rows[0].get("hooks"), list)):
                    raise InstallError("HOOK_DAEMON_IDENTITY", "Current task is not loaded by the selected daemon")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def send(self, value, deadline=None):
        deadline = deadline if deadline is not None else time.monotonic() + self.timeout
        payload = (json.dumps(value) + "\n").encode()
        if len(payload) > 8 * 1024 * 1024:
            raise InstallError("HOOK_PROTOCOL", "Native hook request exceeds its bound")
        offset = 0
        try:
            if self.connection:
                self.connection.send(payload, deadline)
                return
            while offset < len(payload):
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([], [self.process.stdin], [], remaining)[1]:
                    raise InstallError("HOOK_TIMEOUT", "Native hook request timed out; inspect state before retrying")
                try:
                    written = os.write(self.process.stdin.fileno(), payload[offset:offset + 65536])
                except BlockingIOError:
                    continue
                if not written:
                    raise InstallError("HOOK_TRANSPORT", "Native hook connection closed")
                offset += written
        except socket.timeout as exc:
            raise InstallError("HOOK_TIMEOUT", "Native hook request timed out; inspect state before retrying") from exc
        except (OSError, ValueError) as exc:
            raise InstallError("HOOK_TRANSPORT", "Native hook connection closed") from exc

    def request(self, method, params):
        if method == "config/mcpServer/reload":
            if not self.require_daemon or self.runtime != "active_daemon" or params is not None:
                raise InstallError("MCP_PAUSE_UNVERIFIED", "MCP refresh requires the selected running daemon")
        elif method not in {"initialize", "hooks/list", "skills/list", "config/read",
                          "configRequirements/read", "config/batchWrite"}:
            raise InstallError("HOOK_PROTOCOL", "Unsupported hook operation")
        self.sequence += 1
        request_id = self.sequence
        deadline = time.monotonic() + self.timeout
        self.send({"id": request_id, "method": method, "params": params}, deadline)
        total, messages = 0, 0
        while time.monotonic() < deadline:
            if self.connection:
                try:
                    line = self.connection.receive(deadline)
                except socket.timeout as exc:
                    raise InstallError("HOOK_TIMEOUT", "Native hook operation timed out; inspect state before retrying") from exc
                except OSError as exc:
                    raise InstallError("HOOK_TRANSPORT", "Native hook connection closed") from exc
                total += len(line)
                if total > 8 * 1024 * 1024:
                    raise InstallError("HOOK_PROTOCOL", "Native hook response exceeds its bound")
            elif b"\n" not in self.pending:
                if not self.selector.select(max(0, deadline - time.monotonic())):
                    break
                try:
                    chunk = os.read(self.process.stdout.fileno(), 65536)
                except BlockingIOError:
                    continue
                if not chunk:
                    raise InstallError("HOOK_TRANSPORT", "Native hook connection closed")
                total += len(chunk)
                self.pending += chunk
                if total > 8 * 1024 * 1024:
                    raise InstallError("HOOK_PROTOCOL", "Native hook response exceeds its bound")
                continue
            else:
                line, self.pending = self.pending.split(b"\n", 1)
            messages += 1
            if messages > 1024:
                raise InstallError("HOOK_PROTOCOL", "Native hook message count exceeds its bound")
            try:
                value = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise InstallError("HOOK_PROTOCOL", "Invalid native hook response") from exc
            if not isinstance(value, dict):
                raise InstallError("HOOK_PROTOCOL", "Invalid native hook response")
            if value.get("id") != request_id:
                if "id" in value:
                    raise InstallError("HOOK_PROTOCOL", "Unexpected native request or response")
                continue
            if "error" in value:
                raise InstallError("HOOK_NATIVE_REJECTED", "Native host rejected the hook operation; no automatic retry")
            if "result" not in value:
                raise InstallError("HOOK_PROTOCOL", "Native hook response has no result")
            return value["result"]
        raise InstallError("HOOK_TIMEOUT", "Native hook operation timed out; inspect state before retrying")

    def __exit__(self, *_):
        if self.connection:
            self.connection.close()
        if self.selector:
            self.selector.close()
        if self.process:
            if self.process.stdin:
                try:
                    self.process.stdin.close()
                except OSError:
                    pass  # A broken pipe must not prevent owned-child reaping.
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    self.process.terminate()
                except ProcessLookupError:
                    pass
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
            if self.process.stdout:
                self.process.stdout.close()
