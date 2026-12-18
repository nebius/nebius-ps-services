"""Small native host adapters. Never execute marketplace instructions in a shell."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from urllib.parse import urlsplit


class InstallError(Exception):
    def __init__(self, code, message, *, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def regular(path: Path, limit=8 * 1024 * 1024) -> bytes:
    """Read private/source metadata without symlinks, hardlinks or races."""
    for parent in (path, *path.parents):
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode):
            if info.st_uid != 0 or parent == path:
                raise InstallError("UNSAFE_PATH", "User-controlled symlink in installation input")
            info = parent.stat()
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022 and not sticky:
            raise InstallError("UNSAFE_PATH", "Installation input has unsafe ownership or permissions")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise InstallError("UNSAFE_PATH", "Installation input must be a bounded regular file")
        data = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        bound = path.lstat()
        def identity(s):
            return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if len(data) > limit or identity(before) != identity(after) or identity(after) != identity(bound):
            raise InstallError("SOURCE_CHANGED", "Installation input changed during inspection")
    return data


def read_json(path):
    try:
        return json.loads(regular(path))
    except (OSError, ValueError) as exc:
        raise InstallError("INVALID_METADATA", "Required native or package metadata is unavailable") from exc


def safe_directory(path):
    for part in (path, *path.parents):
        if not part.exists() and not part.is_symlink():
            continue
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode):
            if info.st_uid != 0:
                raise InstallError("UNSAFE_PATH", "Installation directory contains a user-controlled symlink")
            info = part.stat()
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022 and not sticky:
            raise InstallError("UNSAFE_PATH", "Unsafe installation directory")


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value):
        raise InstallError("INVALID_SELECTOR", "Invalid plugin or marketplace name")
    return value


def selector(value):
    parts = value.split("@")
    if len(parts) != 2:
        raise InstallError("INVALID_SELECTOR", "Use plugin@marketplace")
    return tuple(name(p) for p in parts)


def remote_source(value, ref=None):
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
        if value.startswith((".", "-")) or value.split("/")[1] in {".", ".."}:
            raise InstallError("INVALID_SOURCE", "Use a GitHub owner/repo or a remote Git URL")
        result = value
    elif value.startswith("git@") and re.fullmatch(r"git@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+", value):
        result = value
    else:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"https", "ssh"} or not parsed.hostname or not parsed.path.strip("/")
                or parsed.password is not None or parsed.query or parsed.fragment
                or re.search(r"[\s\x00-\x1f\x7f]", value)
                or parsed.scheme == "https" and parsed.username is not None):
            raise InstallError("INVALID_SOURCE", "Use a credential-free HTTPS/SSH Git URL or owner/repo")
        result = value
    if ref is not None and (not ref or ref.startswith("-") or re.search(r"[\s~^:?*\[\\\x00-\x1f\x7f]", ref)
                            or ".." in ref or "@{" in ref or ref.endswith(".") or ref == "@"
                            or any(not part or part.startswith(".") or part.endswith(".lock") for part in ref.split("/"))):
        raise InstallError("INVALID_REF", "Invalid Git ref")
    return result


def git_root(path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                                env=env, capture_output=True, text=True, timeout=10, check=True)
        return Path(result.stdout.strip()).resolve(strict=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError("NOT_A_REPOSITORY", "--local requires a Git checkout with a marketplace") from exc


def catalog(root, agent):
    locations = ([".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json"]
                 if agent == "codex" else [".claude-plugin/marketplace.json"])
    path = next((root / p for p in locations if (root / p).exists()), None)
    if path is None:
        raise InstallError("MISSING_MARKETPLACE", "No native marketplace catalog at the repository root; run $skills:align-skill on this repository to prepare packaging")
    data = read_json(path)
    if not isinstance(data, dict):
        raise InstallError("INVALID_CATALOG", "Marketplace must be an object")
    name(data.get("name"))
    entries = data.get("plugins")
    if not isinstance(entries, list):
        raise InstallError("INVALID_CATALOG", "Marketplace plugins must be a list")
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("policy", {}), dict):
            raise InstallError("INVALID_CATALOG", "Marketplace entries and policies must be objects")
        item = name(entry.get("name"))
        if item in seen:
            raise InstallError("INVALID_CATALOG", "Duplicate marketplace plugin name")
        seen.add(item)
    return data


def local_package(root, entry):
    source = entry.get("source")
    if isinstance(source, str):
        relative = source
    elif isinstance(source, dict) and source.get("source") == "local":
        relative = source.get("path")
    else:
        return None  # Native manager resolves Git/registry package sources.
    if not isinstance(relative, str) or not relative.startswith("./") or ".." in Path(relative).parts:
        raise InstallError("INVALID_SOURCE", "Local plugin paths must stay inside their marketplace")
    path = root / relative
    if not path.resolve(strict=True).is_relative_to(root.resolve()):
        raise InstallError("INVALID_SOURCE", "Plugin source escapes marketplace")
    return path


def manifest(root, agent):
    portable = root / "plugin.json"
    if portable.exists() and agent == "codex":
        data = read_json(portable)
        if not isinstance(data, dict) or not isinstance(data.get("extensions", {}), dict):
            raise InstallError("INVALID_PACKAGE", "Plugin manifest and extensions must be objects")
        overlay = {}
        if agent == "codex":
            extensions = data.get("extensions", {})
            if "com.openai" in extensions:
                overlay = extensions["com.openai"]
            elif (root / ".codex-plugin/plugin.json").exists():
                overlay = read_json(root / ".codex-plugin/plugin.json")
        if not isinstance(overlay, dict):
            raise InstallError("INVALID_PACKAGE", "Plugin host extension must be an object")
        # Portable identity and fixed skills/MCP paths remain canonical. The
        # selected overlay supplies only host-specific settings, never identity.
        host_fields = {"hooks", "apps", "interface", "onboardingSkill"}
        portable = {key: value for key, value in data.items() if key not in {"skills", "mcpServers", *host_fields}}
        return {**portable, **{key: value for key, value in overlay.items() if key in host_fields}}
    path = root / f".{agent}-plugin/plugin.json"
    if agent == "codex" and not path.exists():
        path = root / ".claude-plugin/plugin.json"
    data = read_json(path)
    if not isinstance(data, dict):
        raise InstallError("INVALID_PACKAGE", "Plugin manifest must be an object")
    return data


def fingerprint(root):
    safe_directory(root)
    if not root.is_dir():
        raise InstallError("MISSING_PACKAGE", "Package directory is unavailable")
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if any(p in {".git", "__pycache__", ".venv", ".pytest_cache", ".ruff_cache"}
               for p in path.relative_to(root).parts):
            continue
        if path.is_symlink():
            raise InstallError("UNSAFE_PATH", "Plugin contains a symlink")
        if path.is_dir():
            safe_directory(path)
        elif path.is_file():
            mode = path.stat().st_mode & 0o111
            digest.update(str(path.relative_to(root)).encode() + b"\0" + str(mode).encode()
                          + b"\0" + regular(path) + b"\0")
        else:
            raise InstallError("UNSAFE_PATH", "Plugin contains a special file")
    return digest.hexdigest()


class Native:
    def __init__(self, agent, *, env=None, runner=subprocess.run):
        self.agent = agent
        self.env = dict(os.environ if env is None else env)
        self.runner = runner
        key = "CODEX_HOME" if agent == "codex" else "CLAUDE_CONFIG_DIR"
        self.home = Path(self.env.get(key, str(Path(self.env.get("HOME", str(Path.home()))) / (".codex" if agent == "codex" else ".claude"))))
        if not self.home.is_absolute():
            raise InstallError("INVALID_HOME", "Native agent home must be an absolute path")
        self.env[key] = str(self.home)

    def call(self, *args):
        if self.runner is subprocess.run and shutil.which(self.agent, path=self.env.get("PATH")) is None:
            raise InstallError("MISSING_HOST", f"Install the {self.agent} CLI before managing plugins")
        try:
            result = self.runner([self.agent, "plugin", *args, "--json"], env=self.env,
                                 capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as exc:
            raise InstallError("NATIVE_TIMEOUT", "Native operation timed out; inspect state before retrying") from exc
        except OSError as exc:
            raise InstallError("NATIVE_UNAVAILABLE", "Native plugin manager could not start") from exc
        # Some Claude commands print progress before a final JSON line.
        try:
            try:
                value = json.loads(result.stdout)
            except ValueError:
                value = json.loads(result.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise InstallError("NATIVE_RESPONSE", "Native manager returned no supported JSON result") from exc
        if result.returncode or isinstance(value, dict) and value.get("outcome") not in {None, "ok"}:
            raise InstallError("NATIVE_ACTION_REQUIRED", "Native operation needs review or failed; inspect it in the host before retrying")
        return value

    def installed(self, marketplace=None):
        if marketplace is not None:
            name(marketplace)
        # Codex's unscoped list also fetches the global catalog, even without
        # --available. Selected lifecycle actions must not depend on that service.
        args = ["list"]
        if marketplace is not None and self.agent == "codex":
            args += ["--marketplace", marketplace]
        data = self.call(*args)
        rows = data.get("installed") if self.agent == "codex" and isinstance(data, dict) else data if self.agent == "claude" else None
        if not isinstance(rows, list):
            raise InstallError("NATIVE_RESPONSE", "Unsupported native plugin inventory")
        output = []
        for raw in rows:
            if not isinstance(raw, dict) or not isinstance(raw.get("pluginId", raw.get("id")), str):
                raise InstallError("NATIVE_RESPONSE", "Malformed native plugin inventory")
            item = dict(raw)
            item["id"] = item.get("pluginId", item.get("id"))
            _, market = selector(item["id"])
            if marketplace is None or market == marketplace:
                output.append(item)
        return output

    def marketplaces(self):
        data = self.call("marketplace", "list")
        rows = data.get("marketplaces") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise InstallError("NATIVE_RESPONSE", "Unsupported marketplace inventory")
        if any(not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in rows):
            raise InstallError("NATIVE_RESPONSE", "Malformed marketplace inventory")
        return rows

    def add_marketplace(self, source, ref=None):
        args = ["marketplace", "add", source]
        if ref:
            if self.agent == "codex":
                args += ["--ref", ref]
            else:
                if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source):
                    source = "https://github.com/" + source + ".git"
                args[-1] = source + "#" + ref
        result = self.call(*args)
        if not isinstance(result, dict):
            raise InstallError("NATIVE_RESPONSE", "Unsupported marketplace registration response")
        marketplace = result.get("marketplaceName", result.get("marketplace"))
        name(marketplace)
        root = result.get("installedRoot")
        if root is None:
            matches = [v for v in self.marketplaces() if v.get("name") == marketplace]
            if len(matches) != 1:
                raise InstallError("NATIVE_RESPONSE", "Cannot resolve the registered marketplace root")
            root = matches[0].get("root", matches[0].get("installLocation"))
        if not isinstance(root, str) or not Path(root).is_absolute():
            raise InstallError("NATIVE_RESPONSE", "Native marketplace has no absolute source root")
        return marketplace, Path(root).resolve(strict=True)

    def install(self, plugin_id, *, refresh=False):
        if refresh and self.agent == "claude":
            # Versioned local packages can remain cached at the same version.
            # Native removal with keep-data followed by installation refreshes
            # that exact plugin without editing host-owned cache files.
            self.remove(plugin_id)
        args = ["add" if self.agent == "codex" else "install", plugin_id]
        if self.agent == "claude":
            args += ["--scope", "user"]
        result = self.call(*args)
        if not isinstance(result, dict):
            raise InstallError("NATIVE_RESPONSE", "Unsupported plugin installation response")
        if self.agent == "codex":
            root = result.get("installedPath")
        else:
            matches = [v for v in self.installed(selector(plugin_id)[1]) if v["id"] == plugin_id and v.get("scope") == "user"]
            root = matches[0].get("installPath") if len(matches) == 1 else None
        if not isinstance(root, str) or not Path(root).is_absolute():
            raise InstallError("NATIVE_RESPONSE", "Native manager did not identify the installed package")
        return Path(root)

    def remove(self, plugin_id):
        args = ["remove" if self.agent == "codex" else "uninstall", plugin_id]
        if self.agent == "claude":
            args += ["--scope", "user", "--keep-data"]
        return self.call(*args)

    def hooks(self, plugin_id, root, count, *, enable=False, expected_digest=None):
        from plugin_hooks import hook_report
        return hook_report(self, plugin_id, root, count, enable=enable, expected_digest=expected_digest)
