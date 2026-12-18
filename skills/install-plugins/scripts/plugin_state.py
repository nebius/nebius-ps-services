"""Coordinate an approved application's fixed local state protocol, never SQL."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
import tomllib

from plugin_native import InstallError, git_root, regular, safe_directory, selector
from plugin_payload import PackageSnapshot, verify_installed, verify_source

MESSAGES = {
    "APPLICATION_BUSY": "Let active calls finish. Check for other clients, workers and automatic restarts before retrying.",
    "APPLICATION_PENDING": "Resolve pending application operations before retrying.",
    "APPLICATION_NEWER": "The application state is newer. Use a matching package.",
    "APPLICATION_UNSAFE": "Inspect the application state with its read-only health command.",
    "APPLICATION_UNVERIFIED": "State is unverified. Check application health before retrying.",
    "APPLICATION_TRUST": "Application approval, source or declaration changed. Review local trust.",
}


def refused(code="APPLICATION_UNVERIFIED"):
    return InstallError(code, MESSAGES[code])


def unique_fields(pairs):
    """Reject conflicting evidence instead of accepting the last JSON field."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate application protocol field")
    return fields


def authorized(native, source, package, report):
    """Only user configuration can authorize code. A package declares data, never argv."""
    declaration = package / "plugin-state.json"
    if not declaration.exists() and not declaration.is_symlink():
        return None
    plugin = report["plugin"]
    selector(plugin)
    approval = native.home / "plugins/install-plugins/applications" / (plugin + ".json")
    config = native.home / "config.toml"
    if not approval.exists() or not config.exists():
        return False
    if (not source.is_absolute() or source != source.resolve(strict=True)
            or git_root(source) != source or not package.resolve().is_relative_to(source)
            or native.home.resolve().is_relative_to(source)):
        raise refused("APPLICATION_TRUST")
    for item in (approval, config):
        if item.lstat().st_uid != os.getuid() or (item == approval and item.lstat().st_mode & 0o077):
            raise refused("APPLICATION_TRUST")
    projects = tomllib.loads(regular(config).decode()).get("projects")
    project = projects.get(str(source)) if isinstance(projects, dict) else None
    if not isinstance(project, dict) or project.get("trust_level") != "trusted":
        return False
    try:
        policy = json.loads(regular(approval, 4096), object_pairs_hook=unique_fields)
        data = json.loads(regular(declaration, 4096), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as exc:
        raise refused("APPLICATION_TRUST") from exc
    if (not isinstance(policy, dict) or set(policy) != {"schema", "server", "plugin"}
            or policy["plugin"] != plugin
            or type(policy["schema"]) is not int or policy["schema"] != 1
            or policy["server"] not in report["mcp_servers"]
            or data != {"schema": 1, "server": policy["server"]} or type(data["schema"]) is not int):
        raise refused("APPLICATION_TRUST")
    return policy["server"]


def _run_phase(native, root, phase, before):
    script = root / "scripts/plugin_state.py"
    regular(script)
    env = {k: native.env[k] for k in ("HOME", "PATH", "LANG", "LC_ALL") if k in native.env}
    if not Path(env.get("HOME", "")).is_absolute() or not env.get("PATH"):
        raise refused()
    # Relative PATH entries must not resolve inside the repository or plugin cache.
    env["PATH"] = os.pathsep.join(
        entry for entry in env["PATH"].split(os.pathsep)
        if Path(entry).is_absolute() and not Path(entry).resolve().is_relative_to(root)
    )
    if not env["PATH"]:
        raise refused()
    # No shell, arbitrary environment passthrough, hook consent or raw diagnostics.
    argv = [sys.executable, "-I", "-B", str(script), phase]
    if before is not None:
        argv.append(json.dumps(before, separators=(",", ":")))
    return run_json_command(argv, root, env, timeout=120, max_bytes=1024)


def run_json_command(argv, root, env, *, timeout, max_bytes):
    """Read a bounded protocol reply and discard untrusted diagnostics."""
    with subprocess.Popen(argv, cwd=root,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=env, start_new_session=True) as child:
        try:
            deadline = time.monotonic() + timeout
            raw = bytearray()
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or not select.select([child.stdout], [], [], left)[0]:
                    raise TimeoutError
                data = os.read(child.stdout.fileno(), min(65536, max_bytes + 1 - len(raw)))
                if not data:
                    break
                raw.extend(data)
                if len(raw) > max_bytes:
                    raise refused()
            child.wait(timeout=max(0, deadline - time.monotonic()))
        except (InstallError, OSError, ValueError, subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    obj = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(obj, dict):
        raise refused()
    return child.returncode, obj


def invoke(native, root, phase, before=None):
    code, obj = _run_phase(native, root, phase, before)
    if not isinstance(obj.get("status"), str):
        raise refused()
    status = obj["status"]
    if code != 0:
        code = {"busy": "APPLICATION_BUSY", "pending": "APPLICATION_PENDING",
                "unsafe": "APPLICATION_UNSAFE", "newer": "APPLICATION_NEWER"}.get(status)
        raise refused(code or "APPLICATION_UNVERIFIED")
    old, new = obj.get("previous"), obj.get("expected")
    if (set(obj) != {"status", "previous", "expected"}
            or type(new) is not int or not 0 < new < 2**31
            or old is not None and (type(old) is not int or not 0 < old <= new)):
        raise refused()
    expected = ("absent" if old is None else "current" if old == new else
                "required" if phase == "preflight" else "upgraded")
    if status != expected:
        raise refused()
    return obj


@dataclass(frozen=True)
class StatePlan:
    source: Path
    expected: PackageSnapshot
    before: dict

    def verify(self, native, root, report):
        plugin, market = selector(report["plugin"])
        cache = native.home / "plugins/cache" / market / plugin
        safe_directory(root)
        server = authorized(native, self.source, self.expected.root, report)
        if (root.parent != cache or root.name != report["version"] or not root.is_absolute()
                or not server or self.before["status"] == "not_authorized"):
            raise refused("APPLICATION_TRUST")
        verify_source(self.expected, native.agent, local=True)
        verify_installed(self.expected, root, native.agent, local=True)
        return server

    def runtime_identity(self, native, root, report, server):
        if self.verify(native, root, report) != server:
            raise refused("APPLICATION_TRUST")
        code, obj = _run_phase(native, root, "runtime", None)
        if code or self.verify(native, root, report) != server:
            raise refused()
        return obj

    def complete(self, native, root, report):
        if self.before["status"] == "not_authorized":
            return self.before
        try:
            self.verify(native, root, report)
            result = invoke(native, root, "apply", self.before)
            verify_installed(self.expected, root, native.agent, local=True)
            if result["expected"] != self.before["expected"] or result["previous"] != self.before["previous"]:
                raise refused()
            return result
        except (InstallError, OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
            code = getattr(exc, "code", None)
            return {"status": "incomplete", "code": code if code in MESSAGES else "APPLICATION_UNVERIFIED"}


def prepare(native, source, expected, report):
    if native.agent != "codex" or expected is None:
        return None
    try:
        permission = authorized(native, source, expected.root, report)
        if permission is None:
            return None
        if not permission:
            return StatePlan(source, expected, {"status": "not_authorized"})
        verify_source(expected, native.agent, local=True)
        result = invoke(native, expected.root, "preflight")
        verify_source(expected, native.agent, local=True)
        return StatePlan(source, expected, result)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError) as exc:
        raise refused() from exc
