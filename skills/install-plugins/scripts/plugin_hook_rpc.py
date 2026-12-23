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
from plugin_state import unique_fields


class CodexHookRpc:
    """Use the native daemon when available; never start a thread or a turn."""

    def __init__(self, native, cwd, *, timeout=30, require_daemon=False, deadline=None,
                 popen=subprocess.Popen, runner=subprocess.run):
        self.native, self.cwd, self.timeout = native, cwd, timeout
        self.deadline = deadline
        self.popen, self.process, self.selector = popen, None, None
        self.pending, self.sequence = b"", 0
        self.runner, self.connection = runner, None
        self.require_daemon = require_daemon
        self.runtime = "fresh_server"

    def _remaining(self):
        if self.deadline is None:
            return self.timeout
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise InstallError("HOOK_TIMEOUT", "Native verification deadline elapsed")
        return min(self.timeout, left)

    def connect(self):
        try:
            result = self.runner(["codex", "app-server", "daemon", "version"],
                                 cwd=str(self.cwd), env=self.native.env, capture_output=True,
                                 text=True, timeout=self._remaining())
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
        self.connection = HookSocket(value.get("socketPath"), self._remaining())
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
        deadline = deadline if deadline is not None else time.monotonic() + self._remaining()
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
        return self._exchange(method, params)

    def daemon_pid(self):
        """Identify the peer of this authenticated local control connection."""
        import struct
        import sys
        if not self.require_daemon or self.runtime != "active_daemon" or not self.connection:
            return None
        sock = self.connection.socket
        if sys.platform == "darwin":
            # Darwin sys/un.h: SOL_LOCAL, LOCAL_PEERPID.
            return sock.getsockopt(0, 2)
        if sys.platform.startswith("linux") and hasattr(socket, "SO_PEERCRED"):
            pid, uid, _ = struct.unpack("iII", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            return pid if uid == os.getuid() else None
        return None

    def runtime_status(self, plugin, server):
        """Only the caller's already connected plugin, never unscoped MCP discovery."""
        thread = self.native.env.get("CODEX_THREAD_ID")
        if not self.require_daemon or self.runtime != "active_daemon" or not thread:
            raise InstallError("MCP_UNAVAILABLE", "A loaded calling thread is required")
        inventory = self._exchange("mcpServerStatus/list", {
            "threadId": thread, "serverName": server, "detail": "toolsAndAuthOnly",
        })
        rows = inventory.get("data") if isinstance(inventory, dict) else None
        if not isinstance(rows, list) or len(rows) != 1 or inventory.get("nextCursor") is not None:
            return None
        row = rows[0]
        if (not isinstance(row, dict) or row.get("name") != server or row.get("pluginId") != plugin
                or row.get("runtimeStatus") != "connected" or row.get("toolsError") is not None
                or row.get("httpOrigin") is not None or row.get("httpUrl") is not None
                or not isinstance(row.get("tools"), dict)):
            return None
        tool = row["tools"].get("runtime_status")
        annotations = tool.get("annotations") if isinstance(tool, dict) else None
        if (not isinstance(annotations, dict) or annotations.get("readOnlyHint") is not True
                or annotations.get("destructiveHint") is not False or annotations.get("openWorldHint") is not False):
            return None
        params = {"threadId": thread, "server": server, "tool": "runtime_status", "arguments": {}}
        if row.get("environmentId") is not None:
            if not isinstance(row["environmentId"], str) or not row["environmentId"]:
                return None
            params["environmentId"] = row["environmentId"]
        result = self._exchange("mcpServer/tool/call", params)
        if not isinstance(result, dict) or result.get("isError", False) is not False:
            return None
        content = result.get("structuredContent")
        if content is None:
            blocks = result.get("content")
            if not isinstance(blocks, list) or len(blocks) != 1:
                return None
            block = blocks[0]
            if (not isinstance(block, dict) or block.get("type") != "text"
                    or not isinstance(block.get("text"), str) or len(block["text"]) > 65536):
                return None
            content = json.loads(block["text"], object_pairs_hook=unique_fields)
        return content.get("result", content) if isinstance(content, dict) else None

    def _exchange(self, method, params):
        self.sequence += 1
        request_id = self.sequence
        deadline = time.monotonic() + self._remaining()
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
                value = json.loads(line, object_pairs_hook=unique_fields)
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
