#!/usr/bin/env python3
"""Prepare repository plugin metadata. Private helper; inspection is the default."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import tomllib


class PackagingError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def safe(path):
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        sticky = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
        if (stat.S_ISLNK(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022 and not sticky):
            raise PackagingError("UNSAFE_PATH", "Metadata path has unsafe ownership, permissions or links")


def read(path):
    safe(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 2 * 1024 * 1024:
            raise PackagingError("UNSAFE_PATH", "Metadata must be a bounded regular file")
        data = stream.read(2 * 1024 * 1024 + 1)
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode, info.st_nlink)
        if identity(before) != identity(os.fstat(stream.fileno())) or identity(before) != identity(path.stat(follow_symlinks=False)):
            raise PackagingError("SOURCE_CHANGED", "Metadata changed during inspection")
        return data


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,127}", value):
        raise PackagingError("METADATA_CONFLICT", "Plugin and marketplace names must be valid identifiers")
    return value


def validate_manifest(value):
    for key in ("name", "version", "description", "license"):
        if key in value and (not isinstance(value[key], str) or not value[key].strip()):
            raise PackagingError("INVALID_METADATA", f"Manifest {key} must be a non-empty string")
    for key in ("author", "extensions"):
        if key in value and not isinstance(value[key], dict):
            raise PackagingError("INVALID_METADATA", f"Manifest {key} must be an object")
    if "name" in value:
        identifier(value["name"])
    if "skills" in value and value["skills"] is not None:
        entries = value["skills"] if isinstance(value["skills"], list) else [value["skills"]]
        if any(not isinstance(p, str) or not p.startswith("./") or ".." in Path(p).parts for p in entries):
            raise PackagingError("INVALID_METADATA", "Manifest skills must contain relative directory paths")


def skill_files(plan, package, declared):
    entries = declared if isinstance(declared, list) else [declared] if declared is not None else []
    found = set()
    for relative in entries:
        directory = package / relative
        safe(directory)
        if not directory.is_dir() or not directory.resolve().is_relative_to(package.resolve()):
            raise PackagingError("INVALID_METADATA", "Declared skill directory is missing or outside its package")
        candidates = [directory / "SKILL.md"] if (directory / "SKILL.md").exists() else directory.glob("*/SKILL.md")
        for skill in candidates:
            plan.bytes(skill)
            found.add(skill)
    return found


def require_shared_skill_selection(plan, package, declared):
    defaults = skill_files(plan, package, "./skills") if (package / "skills").is_dir() else set()
    selected = skill_files(plan, package, declared) if declared else defaults
    if defaults - selected:
        raise PackagingError("HOST_CONFIGURATION_REQUIRED", "Codex and Claude default skill discovery would differ; provide an explicit host mapping")


@dataclass
class Plan:
    root: Path
    before: dict = field(default_factory=dict)
    changes: dict = field(default_factory=dict)
    plugins: list = field(default_factory=list)

    def bytes(self, path):
        if path not in self.before:
            self.before[path] = read(path)
        return self.before[path]

    def document(self, path):
        raw = self.bytes(path)
        if raw is None:
            return None
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise PackagingError("INVALID_METADATA", "Plugin metadata is not valid JSON") from exc
        if not isinstance(value, dict):
            raise PackagingError("INVALID_METADATA", "Plugin metadata must be an object")
        return value

    def put(self, path, value):
        old = self.document(path)
        if old != value:
            self.changes[path] = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()

    def report(self, *, applied=False):
        action = ("updated" if any(self.before[p] is not None for p in self.changes) else "created") if self.changes else "unchanged"
        return {"status": action if applied or not self.changes else "planned",
                "action": action, "applied": applied, "plugins": self.plugins,
                "files": [str(p.relative_to(self.root)) for p in self.changes]}


def source_path(root, entry):
    source = entry.get("source")
    if isinstance(source, dict) and source.get("source") != "local":
        return None
    relative = source.get("path") if isinstance(source, dict) else source
    if not isinstance(relative, str) or not relative.startswith("./") or ".." in Path(relative).parts:
        raise PackagingError("METADATA_CONFLICT", "Local plugin source must stay within the repository")
    path = root / relative
    safe(path)
    if not path.is_dir() or not path.resolve().is_relative_to(root):
        raise PackagingError("UNSAFE_PATH", "Local plugin directory is missing or outside the repository")
    return path


def owner_name(plan, catalogs, manifests, supplied):
    if supplied and supplied.strip():
        return supplied.strip()
    names = set()
    for data, key in [(c, "owner") for c in catalogs if c] + [(m, "author") for m in manifests if m]:
        value = data.get(key)
        if isinstance(value, dict) and isinstance(value.get("name"), str) and value["name"].strip():
            names.add(value["name"].strip())
    if len(names) == 1:
        return names.pop()
    if len(names) > 1:
        raise PackagingError("OWNER_REQUIRED", "Conflicting owner metadata; supply the intended marketplace owner")
    raw = plan.bytes(plan.root / "pyproject.toml")
    if raw is not None:
        try:
            authors = tomllib.loads(raw.decode()).get("project", {}).get("authors", [])
            names = {a["name"].strip() for a in authors if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()}
        except (ValueError, UnicodeError, AttributeError, TypeError) as exc:
            raise PackagingError("INVALID_METADATA", "Cannot read repository author metadata") from exc
        if len(names) == 1:
            return names.pop()
    raise PackagingError("OWNER_REQUIRED", "Supply the marketplace owner's name; no unambiguous declared owner was found")


def inspect(repository, *, owner=None):
    root = Path(os.path.abspath(repository))
    safe(root)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                            env=env, capture_output=True, text=True, timeout=10, check=False)
    if result.returncode or Path(result.stdout.strip()).resolve() != root:
        raise PackagingError("REPOSITORY_SCOPE_REQUIRED", "Packaging requires an explicitly selected Git repository root")
    plan = Plan(root)
    locations = {"codex": root / ".agents/plugins/marketplace.json", "claude": root / ".claude-plugin/marketplace.json"}
    catalogs = {host: plan.document(path) for host, path in locations.items()}
    markets = {identifier(c.get("name")) for c in catalogs.values() if c is not None}
    if len(markets) > 1:
        raise PackagingError("METADATA_CONFLICT", "Host marketplace identities disagree")
    packages, host_entries = {}, {}
    for host, catalog in catalogs.items():
        entries = catalog.get("plugins") if catalog else []
        if not isinstance(entries, list):
            raise PackagingError("INVALID_METADATA", "Marketplace plugins must be an array")
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise PackagingError("INVALID_METADATA", "Marketplace entry must be an object")
            name = identifier(entry.get("name"))
            if name in seen:
                raise PackagingError("METADATA_CONFLICT", "Duplicate marketplace plugin identity")
            seen.add(name)
            package = source_path(root, entry)
            if package is None:
                if any(c is None for c in catalogs.values()):
                    raise PackagingError("HOST_CONFIGURATION_REQUIRED", "Provide the other host's marketplace mapping for remote entries")
                continue
            if name in packages and packages[name] != package:
                raise PackagingError("METADATA_CONFLICT", "Host plugin source paths disagree")
            if package in packages.values() and packages.get(name) != package:
                raise PackagingError("METADATA_CONFLICT", "A local package has multiple plugin identities")
            packages[name] = package
        host_entries[host] = entries
    if not packages and not any(host_entries.values()):
        root_manifests = [plan.document(root / p) for p in ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json")]
        names = {identifier(m["name"]) for m in root_manifests if m and "name" in m}
        if len(names) > 1:
            raise PackagingError("METADATA_CONFLICT", "Plugin manifest identities disagree")
        slug = re.sub(r"[^a-z0-9._-]+", "-", root.name.lower()).strip("-._")
        name = next(iter(names), slug)
        packages[identifier(name)] = root
    manifest_values = []
    for name, package in packages.items():
        paths = {"portable": package / "plugin.json", "codex": package / ".codex-plugin/plugin.json",
                 "claude": package / ".claude-plugin/plugin.json"}
        documents = {host: plan.document(path) for host, path in paths.items()}
        present = [m for m in documents.values() if m is not None]
        for document in present:
            validate_manifest(document)
            if document.get("name", name) != name:
                raise PackagingError("METADATA_CONFLICT", "Manifest identity differs from marketplace entry")
            skill_files(plan, package, document.get("skills"))
        versions = {m["version"] for m in present if isinstance(m.get("version"), str)}
        if len(versions) > 1:
            raise PackagingError("METADATA_CONFLICT", "Host plugin versions disagree")
        skills = package / "skills"
        standard = skills.is_dir() and any(skills.glob("*/SKILL.md"))
        flat = sorted(p.parent.relative_to(root).as_posix() for p in package.glob("*/SKILL.md"))
        if (package / "SKILL.md").exists():
            flat.insert(0, package.relative_to(root).as_posix())
        if not present and (not standard or flat):
            moves = "; ".join(f"{p} -> skills/{Path(p).name if p != '.' else name}" for p in flat)
            raise PackagingError("LAYOUT_REVIEW_REQUIRED", "Propose relocation and update references before packaging: " + (moves or "select the canonical skill tree"))
        if standard:
            safe(skills)
            for skill in skills.glob("*/SKILL.md"):
                plan.bytes(skill)
        base = next((m for m in documents.values() if m is not None), {})
        metadata = {k: base[k] for k in ("description", "version", "author", "license") if k in base}
        if not present:
            metadata.update(version="0.1.0", description=f"Skills for {name}")
        if documents["portable"] is None and documents["codex"] is None:
            if documents["claude"] is not None:
                # Existing Claude-format packages are also supported by Codex;
                # adding portable metadata would change discovery semantics.
                if not any(entry.get("name") == name for entry in host_entries["codex"]):
                    require_shared_skill_selection(plan, package, documents["claude"].get("skills"))
            else:
                plan.put(paths["portable"], {"$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json", "name": name, **metadata})
        if documents["claude"] is None:
            # Preserve declarations in every source manifest, including the
            # Codex overlay of a portable package. Cross-host translation needs
            # review even when the portable identity has no component fields.
            host_fields = ("hooks", "mcpServers", "apps", "extensions", "onboardingSkill")
            if any(m.get(k) for m in present for k in host_fields) or any((package / p).exists() for p in ("mcp.json", ".mcp.json", "hooks/hooks.json")):
                raise PackagingError("HOST_CONFIGURATION_REQUIRED", "Review host-specific component configuration before adding the Claude manifest")
            value = {"name": name, **metadata}
            # Portable packages always use skills/. Only native Codex metadata
            # selects custom directories; Claude adds its default to that list.
            if documents["portable"] is None and "skills" in base:
                value["skills"] = base["skills"]
            require_shared_skill_selection(plan, package, value.get("skills"))
            plan.put(paths["claude"], value)
        for host, document in documents.items():
            if document is not None and "name" not in document:
                plan.put(paths[host], {**document, "name": name})
        manifest_values.extend(present)
        plan.plugins.append(name)
    market = next(iter(markets), identifier(re.sub(r"[^a-z0-9._-]+", "-", root.name.lower()).strip("-._") + "-local"))
    for host, path in locations.items():
        catalog = catalogs[host] or {"name": market, "plugins": []}
        catalog = {**catalog, "plugins": list(catalog["plugins"])}
        if host == "claude" and not (isinstance(catalog.get("owner"), dict) and isinstance(catalog["owner"].get("name"), str) and catalog["owner"]["name"].strip()):
            catalog["owner"] = {**(catalog.get("owner") if isinstance(catalog.get("owner"), dict) else {}),
                                "name": owner_name(plan, list(catalogs.values()), manifest_values, owner)}
        existing = {e["name"] for e in catalog["plugins"]}
        for name, package in packages.items():
            if name in existing:
                continue
            relative = "./" if package == root else "./" + package.relative_to(root).as_posix()
            source = {"source": "local", "path": relative} if host == "codex" else relative
            catalog["plugins"].append({"name": name, "source": source})
        plan.put(path, catalog)
    return plan


def replace(path, data, expected, *, published=None):
    """Replace one verified preimage through a held, no-follow parent descriptor."""
    safe(path.parent)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temporary = None
    try:
        if read(path) != expected:
            raise PackagingError("SOURCE_CHANGED", "Metadata changed before replacement")
        info = os.fstat(directory)
        if info != path.parent.stat(follow_symlinks=False):
            raise PackagingError("SOURCE_CHANGED", "Metadata directory changed")
        fd, temporary = tempfile.mkstemp(prefix=".plugin-packaging-", dir=path.parent)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode) if expected is not None else 0o644)
        if read(path) != expected or os.fstat(directory).st_ino != path.parent.stat(follow_symlinks=False).st_ino:
            raise PackagingError("SOURCE_CHANGED", "Metadata changed before replacement")
        if expected is None:
            os.link(Path(temporary).name, path.name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            if published:
                published()
            os.unlink(Path(temporary).name, dir_fd=directory)
        else:
            os.replace(Path(temporary).name, path.name, src_dir_fd=directory, dst_dir_fd=directory)
            if published:
                published()
        temporary = None
        os.fsync(directory)
    finally:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        os.close(directory)


def apply(plan):
    written, directories = [], []
    def unchanged():
        for path, before in plan.before.items():
            expected = plan.changes[path] if path in written else before
            if read(path) != expected:
                raise PackagingError("SOURCE_CHANGED", "Repository metadata changed; inspect again")
    unchanged()
    try:
        for path, data in plan.changes.items():
            unchanged()
            missing = []
            parent = path.parent
            while not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for parent in reversed(missing):
                safe(parent.parent)
                parent.mkdir(mode=0o755)
                directories.append(parent)
            replace(path, data, plan.before[path], published=lambda: written.append(path))
        unchanged()
    except Exception:
        recovery = False
        for path in reversed(written):
            try:
                if read(path) != plan.changes[path]:
                    recovery = True
                    continue
                if plan.before[path] is None:
                    path.unlink()
                else:
                    replace(path, plan.before[path], plan.changes[path])
            except (OSError, PackagingError):
                recovery = True
        for directory in reversed(directories):
            try:
                directory.rmdir()
            except OSError:
                pass
        if recovery:
            raise PackagingError("RECOVERY_REQUIRED", "Concurrent edits preserved; inspect the reported metadata paths before retrying") from None
        raise
    return plan.report(applied=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("repository")
    parser.add_argument("--owner", help="Declared marketplace owner when absent from repository metadata")
    parser.add_argument("--apply", action="store_true", help="Apply a validated repository-wide plan")
    args = parser.parse_args()
    plan = None
    try:
        plan = inspect(args.repository, owner=args.owner)
        result = apply(plan) if args.apply else plan.report()
    except (PackagingError, OSError, ValueError, subprocess.SubprocessError) as exc:
        result = {"status": "blocked", "code": getattr(exc, "code", "PACKAGING_FAILED"),
                  "message": str(exc) if isinstance(exc, PackagingError) else "Cannot safely inspect or prepare repository metadata"}
        if plan is not None:
            result["files"] = plan.report()["files"]
    print(json.dumps(result, indent=2))
    return 1 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
