"""Local package inspection; discovery aliases never relax backup ownership."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat

from plugin_native import InstallError, manifest, read_json, regular, safe_directory


def skill_directories(root, agent):
    value = manifest(root, agent)
    declared = value.get("skills")
    if declared is None:
        declared = []
    declared = [declared] if isinstance(declared, str) else declared
    if not isinstance(declared, list):
        raise InstallError("INVALID_PACKAGE", "Unsupported skill declaration")
    declared = list(declared)
    if (root / "skills").is_dir() and (agent == "claude" or not declared):
        declared.insert(0, "./skills")
    found = set()
    for relative in declared:
        if (not isinstance(relative, str) or not relative.startswith("./")
                or ".." in Path(relative).parts):
            raise InstallError("INVALID_PACKAGE", "Skill path escapes plugin root")
        path = root / relative
        safe_directory(path)
        if not path.is_dir() or not path.resolve().is_relative_to(root.resolve()):
            raise InstallError("INVALID_PACKAGE", "A declared skill path is missing or outside the plugin")
        candidates = [path] if (path / "SKILL.md").exists() else [p.parent for p in path.glob("*/SKILL.md")]
        for candidate in candidates:
            safe_directory(candidate)
            regular(candidate / "SKILL.md")
            found.add(candidate)
    return found


@dataclass(frozen=True)
class PackageSnapshot:
    root: Path
    payload_digest: str
    source_digest: str
    aliases: tuple


def required_resources(root, agent):
    """Inspect declared path/config resources without interpreting shell code."""
    value = manifest(root, agent)
    configurations = []
    for key in ("hooks", "mcpServers", "apps", "onboardingSkill"):
        items = value.get(key)
        items = items if isinstance(items, list) else [items]
        for item in items:
            if isinstance(item, str) and item.startswith("./"):
                path = root / item
                if ".." in Path(item).parts or not path.resolve().is_relative_to(root.resolve()):
                    raise InstallError("UNSAFE_PATH", "Required resource escapes plugin root")
                data = regular(path)  # Also rejects a discovery alias in any parent.
                if key != "onboardingSkill":
                    try:
                        configurations.append(json.loads(data))
                    except ValueError as exc:
                        raise InstallError("INVALID_PACKAGE", "Required component configuration is invalid") from exc
            elif isinstance(item, dict):
                configurations.append(item)
    defaults = []
    if agent == "claude" or value.get("hooks") is None:
        defaults.append("hooks/hooks.json")
    if agent == "claude" or value.get("mcpServers") is None:
        defaults.append("mcp.json" if agent == "codex" and (root / "plugin.json").exists() else ".mcp.json")
    for relative in defaults:
        if (root / relative).exists():
            configurations.append(read_json(root / relative))
    return configurations


def reject_alias_dependencies(root, aliases, configurations):
    roots = r"(?:\$\{(?:CLAUDE_)?PLUGIN_ROOT\}|" + re.escape(str(root)) + r"|\.)"
    paths = re.compile(roots + r"(/[^\s\"'`;|&]*)")
    alias_paths = {a[0] for a in aliases}
    def check_path(relative):
        traversed = []
        for part in relative.split("/"):
            if part in {"", "."}:
                continue
            if part == "..":
                if traversed:
                    traversed.pop()
            else:
                traversed.append(part)
            if "/".join(traversed) in alias_paths:
                raise InstallError("UNSAFE_PATH", "A required component depends on a repository discovery alias")
    def visit(value):
        if isinstance(value, dict):
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, str):
            candidates = [value]
            try:
                candidates.extend(shlex.split(value))
            except ValueError:
                pass  # The original literal is still inspected; nothing executes.
            for text in candidates:
                for match in paths.finditer(text):
                    check_path(match.group(1))
                for alias in alias_paths:
                    if re.search(r"(?<![\w./-])" + re.escape(alias) + r"(?=$|[/\s\"'])", text):
                        raise InstallError("UNSAFE_PATH", "A required component depends on a repository discovery alias")
    for configuration in configurations:
        visit(configuration)


def snapshot(root, agent, *, local=False):
    """Hash regular payload bytes; bind only validated local discovery aliases."""
    root = Path(root)
    safe_directory(root)
    if not root.is_dir():
        raise InstallError("MISSING_PACKAGE", "Package directory is unavailable")
    skills = {path.resolve() for path in skill_directories(root, agent)} if local else set()
    configurations = required_resources(root, agent) if local else []
    digest, aliases = hashlib.sha256(), []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(p in {".git", "__pycache__", ".venv", ".pytest_cache", ".ruff_cache"}
               for p in relative.parts):
            continue
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            parts = relative.parts
            if not (local and len(parts) == 3 and parts[0] in {".agents", ".claude"}
                    and parts[1] == "skills"):
                raise InstallError("UNSAFE_PATH", "Plugin contains a required or unsupported symlink")
            safe_directory(path.parent)
            if info.st_uid != os.getuid():
                raise InstallError("UNSAFE_PATH", "Discovery alias has unsafe ownership")
            target = os.readlink(path)
            try:
                resolved = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise InstallError("UNSAFE_PATH", "Discovery alias is broken or cyclic") from exc
            # Reject chained links and linked intermediate directories as well.
            lexical = Path(os.path.abspath(path.parent / target))
            safe_directory(lexical)
            if lexical != resolved or resolved not in skills or not resolved.is_relative_to(root.resolve()) or resolved.name != path.name:
                raise InstallError("UNSAFE_PATH", "Discovery alias must target a real packaged skill of the same name")
            after = path.lstat()
            def identity(s):
                return (s.st_dev, s.st_ino, s.st_mtime_ns, s.st_ctime_ns)
            if identity(info) != identity(after) or os.readlink(path) != target:
                raise InstallError("SOURCE_CHANGED", "Discovery alias changed during inspection")
            aliases.append((relative.as_posix(), target, *identity(info)))
        elif stat.S_ISDIR(info.st_mode):
            safe_directory(path)
        elif stat.S_ISREG(info.st_mode):
            digest.update(str(relative).encode() + b"\0" + str(info.st_mode & 0o111).encode()
                          + b"\0" + regular(path) + b"\0")
        else:
            raise InstallError("UNSAFE_PATH", "Plugin contains a special file")
    payload = digest.hexdigest()
    reject_alias_dependencies(root, aliases, configurations)
    source = hashlib.sha256((payload + json.dumps([a[:2] for a in aliases])).encode()).hexdigest() if aliases else payload
    return PackageSnapshot(root, payload, source, tuple(aliases))


def verify_source(expected, agent, *, local=False):
    try:
        current = snapshot(expected.root, agent, local=local)
    except (InstallError, OSError) as exc:
        raise InstallError("SOURCE_CHANGED", "Source became unsafe during native installation") from exc
    if current != expected:
        raise InstallError("SOURCE_CHANGED", "Source changed during native installation; reconcile the installed package")


def installed_snapshot(expected, installed, agent, *, local=False):
    # Claude 2.1.332 preserves links in cached copies; newer local loaders can
    # use the source. Both may retain only the reviewed relative alias mapping.
    in_place = local and agent == "claude" and Path(installed).resolve() == expected.root.resolve()
    observed = snapshot(installed, agent, local=local and agent == "claude")
    if observed.aliases and [a[:2] for a in observed.aliases] != [a[:2] for a in expected.aliases]:
        raise InstallError("INSTALL_MISMATCH", "Installed discovery aliases differ from reviewed source")
    if in_place:
        verify_source(expected, agent, local=True)
    return observed


def verify_installed(expected, installed, agent, *, local=False):
    observed = installed_snapshot(expected, installed, agent, local=local)
    if observed.payload_digest != expected.payload_digest:
        raise InstallError("INSTALL_MISMATCH", "Installed payload differs from reviewed source")
    return observed.payload_digest
