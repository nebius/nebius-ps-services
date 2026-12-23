"""Coordinate a single approved MCP server with the running Codex daemon."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time

import plugin_hook_rpc
from plugin_migration import atomic
from plugin_native import InstallError, name, regular, safe_directory, selector
from plugin_state import authorized, prepare, refused, unique_fields
from plugin_payload import verify_source

ERRORS = (InstallError, OSError, ValueError, RecursionError, subprocess.SubprocessError)


def blocked():
    return InstallError("MCP_PAUSE_UNVERIFIED",
                        "Cannot verify the selected MCP server, daemon or setting. No shutdown attempted.")


def server_table(config, plugin, server):
    """Retain the difference between an absent table and an absent override."""
    value = config
    for key in ("plugins", plugin, "mcp_servers", server):
        if not isinstance(value, dict):
            raise blocked()
        if key not in value:
            return None
        value = value[key]
    if not isinstance(value, dict) or ("enabled" in value and type(value["enabled"]) is not bool):
        raise blocked()
    return value


class Pause:
    def __init__(self, native, source, plugin, server, path):
        # The native API uses dotted key paths. Never interpret data as extra components.
        if any("." in part for part in (*selector(plugin), name(server))):
            raise blocked()
        self.native, self.source = native, source
        self.plugin, self.server, self.path = plugin, server, path
        self.target = native.home / "config.toml"
        self.key = f"plugins.{plugin}.mcp_servers.{server}.enabled"
        self.identity = {"plugin": plugin, "server": server,
                         "source": hashlib.sha256(os.fsencode(source)).hexdigest()}
        self.pending = False
        self.waiting = False
        self.record = None
        self.delivery = False
        self.owned = False
        self.prior = None
        self.created = False

    def read(self, rpc):
        obj = rpc.request("config/read", {"includeLayers": True, "cwd": str(self.source)})
        if not isinstance(obj, dict) or not isinstance(obj.get("layers"), list):
            raise blocked()
        users = [row for row in obj["layers"] if isinstance(row, dict)
                 and isinstance(row.get("name"), dict) and row["name"].get("type") == "user"
                 and row["name"].get("profile") is None and row["name"].get("file") == str(self.target)]
        if len(users) != 1 or not isinstance(users[0].get("version"), str) or not users[0]["version"]:
            raise blocked()
        table = server_table(users[0].get("config"), self.plugin, self.server)
        prior = (table or {}).get("enabled")
        effective = (server_table(obj.get("config"), self.plugin, self.server) or {}).get("enabled")
        if effective is not prior:
            raise blocked()
        return prior, users[0]["version"], table

    def write(self, rpc, version, value, *, remove_table=False):
        key = self.key.removesuffix(".enabled") if remove_table else self.key
        reply = rpc.request("config/batchWrite", {
            "edits": [{"keyPath": key, "mergeStrategy": "replace", "value": value}],
            "filePath": str(self.target), "expectedVersion": version, "reloadUserConfig": True,
        })
        if (not isinstance(reply, dict) or reply.get("status") != "ok"
                or reply.get("filePath") != str(self.target) or self.read(rpc)[0] is not value):
            raise blocked()

    def connect(self):
        return plugin_hook_rpc.CodexHookRpc(self.native, self.source, require_daemon=True)

    def refresh(self, rpc):
        if rpc.request("config/mcpServer/reload", None) != {}:
            raise blocked()

    def checkpoint(self, phase):
        raw = json.dumps(dict(self.identity, prior=self.prior, created=self.created, phase=phase)).encode()
        atomic(self.path, raw, self.record)
        self.record = raw

    def begin(self, recovery):
        self.pending = recovery
        with self.connect() as rpc:
            current, version, table = self.read(rpc)
            if recovery:
                raw = regular(self.path, 4096)
                info = self.path.lstat()
                saved = json.loads(raw, object_pairs_hook=unique_fields)
                if (info.st_uid != os.getuid() or info.st_mode & 0o077 or not isinstance(saved, dict)
                        or "prior" not in saved or saved["prior"] is not True and saved["prior"] is not None
                        or type(saved.get("created")) is not bool
                        or saved.get("phase") not in ("pausing", "paused", "waiting", "restoring")
                        or saved != dict(self.identity, prior=saved["prior"], created=saved["created"], phase=saved["phase"])):
                    raise blocked()
                self.prior, self.created = saved["prior"], saved["created"]
                if current is not False:
                    if current is not self.prior or saved["phase"] in ("paused", "waiting"):
                        raise blocked()
                    # The host committed restoration but its reply or refresh
                    # was lost, or interruption preceded the first write.
                    self.refresh(rpc)
                    if regular(self.path, 4096) != raw:
                        raise blocked()
                    self.path.unlink()
                    return False
                if saved["phase"] == "pausing":
                    # An unconfirmed edit may belong to a competing writer.
                    raise blocked()
                self.record = raw
                self.delivery = saved["phase"] != "waiting"
                if not self.delivery:
                    self.checkpoint("paused")  # Consume the single deferral before any replacement.
            else:
                if current is False:
                    raise blocked()  # Never take ownership of a user's disabled setting.
                self.prior, self.created = current, table is None
                self.checkpoint("pausing")
                self.write(rpc, version, False)
                self.owned = True
                self.checkpoint("paused")
            self.owned = True
            self.refresh(rpc)
            return True

    def check(self):
        with self.connect() as rpc:
            if self.read(rpc)[0] is not False or regular(self.path, 4096) != self.record:
                raise blocked()

    def finish(self, compatible):
        status = {"server": self.server, "status": "recovery_required"}
        if self.waiting:
            status["status"] = "waiting_for_idle"
        elif self.record is None:
            if not self.pending:
                status["status"] = "not_paused"
        elif not self.delivery or compatible:
            try:
                with self.connect() as rpc:
                    current, version, table = self.read(rpc)
                    if regular(self.path, 4096) != self.record:
                        raise blocked()
                    if current is False and self.owned:
                        self.checkpoint("restoring")
                        # Delete only a table we introduced and only while it
                        # still contains exactly our one version-checked edit.
                        self.write(rpc, version, self.prior,
                                   remove_table=self.created and table == {"enabled": False})
                    elif self.owned or current is not self.prior:
                        raise blocked()
                    if self.owned:
                        self.refresh(rpc)
                    if self.read(rpc)[0] is not self.prior or regular(self.path, 4096) != self.record:
                        raise blocked()
                    self.path.unlink()
                status["status"] = "restored" if self.owned else "not_paused"
            except ERRORS:
                pass  # Preserve the original outcome and private recovery information.
        return status


class McpPauses:
    """Keep the pause through verified package delivery and application apply."""

    def __init__(self, native, requested):
        self.native, self.requested = native, requested
        self.handover = None
        self.active = {}
        self.results = []

    def __enter__(self):
        return self

    def record_path(self, plugin):
        directory = self.native.home / "plugins/install-plugins/pauses"
        safe_directory(directory)
        return directory / (plugin + ".json")

    def require_clear(self, plugin=None):
        if self.native.agent != "codex":
            return
        if plugin is None:
            # Shutdown affects every consumer of this daemon, across marketplaces.
            directory = self.native.home / "plugins/install-plugins/pauses"
            safe_directory(directory)
            pending = directory.exists() and any(p.suffix == ".json" for p in directory.iterdir())
        else:
            path = self.record_path(plugin)
            pending = path.exists() or path.is_symlink()
        if pending:
            raise InstallError("MCP_PAUSE_PENDING", "Resolve the interrupted pause with --pause-mcp before proceeding.")

    def prepare(self, source, expected, report, installed, inspect_installed):
        plugin = report["plugin"]
        if self.native.agent != "codex":
            return None

        def drain(*, retained=False):
            # Explicit in-process capability. No package or argument names executable code.
            binding = self.handover
            if binding is None:
                return

            def verify():
                if (binding.source != source or binding.plugin != plugin
                        or binding.digest != expected.source_digest
                        or not binding.server or authorized(self.native, source, expected.root, report) != binding.server):
                    raise refused("APPLICATION_TRUST")
                verify_source(expected, self.native.agent, local=True)
                if plugin in self.active:
                    self.active[plugin].check()

            verify()
            if retained and hasattr(binding, "stop_retained_server"):
                # Only after the native grace period, before the last release check.
                pause = self.active[plugin]
                with pause.connect() as rpc:
                    if pause.read(rpc)[0] is not False:
                        raise blocked()
                    peer = rpc.daemon_pid()
                    if type(peer) is int and peer > 1:
                        binding.stop_retained_server(peer, verify)
                verify()
            ready = binding.drain()
            verify()
            if ready is not True:
                raise refused("APPLICATION_BUSY")

        def recheck():
            plan = prepare(self.native, source, expected, report)
            if self.handover is not None and (not plan or plan.before["status"] == "not_authorized"):
                raise refused("APPLICATION_TRUST")
            return plan

        path = self.record_path(plugin)
        recovery = path.exists() or path.is_symlink()
        if recovery and not self.requested:
            raise InstallError("MCP_PAUSE_PENDING", "Inspect the interrupted pause and retry with --pause-mcp.")
        if not recovery:
            try:
                plan = prepare(self.native, source, expected, report)
                if self.handover is None:
                    return plan
                drain()
                return recheck()
            except InstallError as exc:
                if exc.code != "APPLICATION_BUSY":
                    raise
                if not self.requested or not installed:
                    if self.handover is None:
                        raise
                    drain()
                    return recheck()
        server = authorized(self.native, source, expected.root, report)
        if not server:
            raise refused("APPLICATION_TRUST")
        if not installed or installed.get("enabled") is not True:
            raise blocked()
        if server not in inspect_installed()["mcp_servers"]:
            raise blocked()
        safe_directory(path.parent)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        pause = Pause(self.native, source, plugin, server, path)
        self.active[plugin] = pause
        try:
            paused = pause.begin(recovery)
        except ERRORS as exc:
            raise blocked() from exc
        if not paused:
            del self.active[plugin]
            drain()
            return recheck()
        # A configuration refresh only queues work. Only the application can
        # establish quiescence. Never retry an ambiguous or unsafe result.
        for delay in (0, 0.25, 0.75, 1.5):
            if delay:
                time.sleep(delay)
            try:
                drain(retained=delay == 1.5)
                plan = prepare(self.native, source, expected, report)
            except InstallError as exc:
                if exc.code != "APPLICATION_BUSY":
                    raise
                continue
            if not plan or plan.before["status"] == "not_authorized":
                raise refused("APPLICATION_TRUST")
            return plan
        if not recovery and self.native.env.get("CODEX_THREAD_ID"):
            # A loaded thread can retain its connection until its turn ends.
            # No detached retry. A fresh invocation rechecks trust and release.
            pause.check()
            pause.checkpoint("waiting")
            pause.waiting = True
        raise refused("APPLICATION_BUSY")

    def delivery(self, plugin):
        if plugin in self.active:
            pause = self.active[plugin]
            try:
                pause.check()
            except ERRORS as exc:
                raise blocked() from exc
            pause.delivery = True

    def __exit__(self, typ, error, tb):
        rows = {item["plugin"]: item for item in self.results}
        for plugin, pause in self.active.items():
            row = rows.get(plugin)
            state = (row or {}).get("application_state", {}).get("status")
            result = pause.finish(state in {"absent", "current", "upgraded"})
            if row is not None:
                row["mcp_pause"] = result
            elif isinstance(error, InstallError):
                error.details["mcp_pause"] = result
