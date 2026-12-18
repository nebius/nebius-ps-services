"""Run one approved local application's fixed installer in an isolated interpreter."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from plugin_native import InstallError, Native, local_package, regular, selector
from plugin_payload import snapshot, verify_source
from plugin_state import authorized, refused, unique_fields


def select_application(inst, args, native):
    """Opt in by declaration, never by a filename supplied in package data."""
    if args.update:
        market = selector(args.update)[1]
        sources = [s for s in native.marketplaces() if s["name"] == market]
        if len(sources) != 1:
            return None
        root = inst.local_update_package(native, sources[0], args.update)
        if root is None or root != Path(sources[0]["marketplaceSource"]["source"]):
            return None
    else:
        root = inst.git_root(Path(args.local))
    marker = root / "plugin-handover.json"
    if not os.path.lexists(marker):
        return None
    local = inst.parser().parse_args(["--local", str(root), "--agent", "codex", "--pause-mcp"])
    source, data, entries, installed, _ = inst.local_preflight(local, native)
    if (root != source or len(entries) != 1 or local_package(source, entries[0]) != source
            or args.trust_and_enable_hooks):
        raise refused("APPLICATION_TRUST")
    plugin = entries[0]["name"] + "@" + data["name"]
    old = installed.get(plugin)
    if args.update and (args.update != plugin or not old):
        raise refused("APPLICATION_TRUST")
    if args.update and any(row["id"] != plugin for row in native.installed(data["name"])):
        raise InstallError("UPDATE_SCOPE", "A single application update cannot include other plugins")
    if old and old.get("enabled") is not True:
        raise refused("APPLICATION_TRUST")
    expected = snapshot(source, "codex", local=True)
    report = inst.component_report(native, plugin, source)
    server = authorized(native, source, source, report)
    declaration = json.loads(regular(marker, 4096), object_pairs_hook=unique_fields)
    if (not server or declaration != {"schema": 1, "server": server}
            or type(declaration["schema"]) is not int or report["hook_handlers"]
            or report["missing_mcp_dependencies"]):
        raise refused("APPLICATION_TRUST")
    regular(source / "scripts/plugin_state.py")
    verify_source(expected, "codex", local=True)
    return expected, plugin


def coordinate(inst, args, native):
    selection = select_application(inst, args, native)
    if selection is None:
        return None
    expected, plugin = selection
    root = expected.root
    env = {k: native.env[k] for k in (
        "HOME", "PATH", "LANG", "LC_ALL", "TMPDIR", "CODEX_HOME", "CLAUDE_CONFIG_DIR",
        "CODEX_THREAD_ID", "PLAYWRIGHT_BROWSERS_PATH", "UV_CACHE_DIR"
    ) if k in native.env}
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                  if Path(p).is_absolute() and not Path(p).resolve().is_relative_to(root))
    if not env["PATH"] or not Path(env.get("HOME", "")).is_absolute():
        raise refused("APPLICATION_TRUST")
    try:
        result = subprocess.run(
            [sys.executable, "-IB", str(Path(__file__).resolve()), plugin, expected.source_digest,
             "update" if args.update else "install"],
            cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=1200)
        if result.returncode or len(result.stdout) > 1024 * 1024:
            raise refused()
        output = json.loads(result.stdout, object_pairs_hook=unique_fields)
        if not isinstance(output, dict) or output.get("agent") != "codex" or output.get("action") != "install":
            raise refused()
        rows = output["results"]
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise refused()
        row, = [r for r in rows if r.get("status") != "skipped_remote"]
        if row.get("plugin") != plugin or row.get("status") not in ("installed", "unchanged", "failed"):
            raise refused()
        if row["status"] != "failed" and row.get("handover") != "activated":
            row["handover"] = "recovery_required"
        if args.update:
            output["action"] = "update"
        return output
    except (OSError, KeyError, TypeError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        raise refused() from exc


class Owner:
    """Retain the native result independently of the application's summary."""

    def __init__(self, inst, update):
        self.inst = inst
        self.update = update
        self.output = None

    def __getattr__(self, name):
        return getattr(self.inst, name)

    def run(self, args, native, *, handover=None):
        if (native.agent == "claude" and handover is None and args.agent == "claude"
                and args.local and Path(args.local) == Path.cwd() and not args.pause_mcp
                and not args.trust_and_enable_hooks):
            return self.inst.run(args, native)
        if self.output is not None or not args.pause_mcp or handover is None:
            raise refused("APPLICATION_TRUST")
        args.coordinated_update = self.update
        self.output = self.inst.run(args, native, handover=handover)
        return deepcopy(self.output)

    def application_row(self):
        if self.output is None:
            raise refused()
        row, = [r for r in self.output["results"] if r["status"] != "skipped_remote"]
        return row

    def recovery(self):
        """Keep native delivery, state and pause evidence while deferring reload."""
        row = self.application_row()
        row.update(handover="recovery_required", reload="deferred")
        for evidence in row.get("mcp_activation", {}).values():
            evidence["action"] = "check_application"
        return self.output

    def result(self, reported):
        row = self.application_row()
        extra, = [r for r in reported["results"] if r.get("plugin") == row["plugin"]]
        for key, allowed in {
            "server_stop": {"stopped"},
            "worker": {"restarted_verified", "idle", "unchanged", "previous_preserved", "recovery_required"},
            "claude": {"installed", "unchanged", "failed"},
        }.items():
            if extra.get(key) in allowed:
                row[key] = extra[key]
        if (extra.get("handover") == "recovery_required" or row.get("worker") == "recovery_required"
                or row.get("claude") == "failed"):
            return self.recovery()
        return self.output


def main():
    # Recheck authorization in the child. Only the frozen native owner is imported
    # before approval. The application calls run(..., handover=...) under its lock.
    import runpy
    import install_plugins as inst
    import plugin_shutdown

    plugin, digest, action = sys.argv[1:]
    selection = ["--update", plugin] if action == "update" else ["--local", "."]
    args = inst.parser().parse_args([*selection, "--agent", "codex", "--pause-mcp"])
    native = Native("codex")
    try:
        expected, selected = select_application(inst, args, native)
        if selected != plugin or expected.source_digest != digest or expected.root != Path.cwd():
            raise refused("APPLICATION_TRUST")
        owner = Owner(inst, args.update)
        with open(os.devnull, "w") as sink, redirect_stdout(sink):
            entry = runpy.run_path(str(expected.root / "scripts/plugin_state.py"))
            try:
                result = owner.result(entry["handover"](owner, plugin_shutdown.ProcessOps(), expected))
            except Exception:
                # The application can fail during compensation after run() returned.
                # Never expose its exception or repeat a completed operation.
                if owner.output is None:
                    raise
                result = owner.recovery()
    except (InstallError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        code = error.code if isinstance(error, InstallError) else "APPLICATION_UNVERIFIED"
        row = {"plugin": plugin, "status": "failed", "code": code}
        if isinstance(error, InstallError) and "mcp_pause" in error.details:
            row["mcp_pause"] = error.details["mcp_pause"]
        result = {"agent": "codex", "action": "install", "results": [row]}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
