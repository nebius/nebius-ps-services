#!/usr/bin/env python3
"""Bounded metadata inventory and exact plain-artifact removal. No native pruning.

The caller owns semantic eligibility and maintained owner-level quiescence.
Snapshots are preconditions, not authorization or proof that data is disposable.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time
import unicodedata

SCHEMA = "diskspace-artifact/v2"
MAX_ENTRIES = 200_000
MAX_SECONDS = 120
MAX_DEPTH = 64
TTL = 600
WARNING_BYTES = 50_000_000_000
SYSTEM = (
    "/System",
    "/Library",
    "/usr",
    "/bin",
    "/sbin",
    "/etc",
    "/var",
    "/private/var",
    "/dev",
    "/proc",
    "/sys",
    "/run",
    "/boot",
    "/opt",
)
RESERVED = {
    "current.md",
    ".git",
    ".env",
    "auth.json",
    "credentials",
    "credentials.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    ".git-credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
}


class Refusal(Exception):
    """A fixed, non-secret diagnostic; never implies permission to force."""


def inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def absolute(value: str) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or any(ord(c) < 32 for c in value)
        or any(p in {".", ".."} for p in value.split("/"))
    ):
        raise Refusal("invalid_absolute_path")
    return os.path.normpath("/" + value.lstrip("/"))


def identity(s: os.stat_result) -> list[int]:
    return [s.st_dev, s.st_ino, s.st_uid, s.st_mode]


def stamp(s: os.stat_result) -> list[int]:
    return identity(s) + [s.st_size, s.st_mtime_ns, s.st_ctime_ns]


def mount_unescape(value: str) -> str:
    value = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), value)
    return absolute(value)


def parse_mounts(text: str, platform: str) -> tuple[str, ...]:
    paths = []
    for line in text.splitlines():
        if platform.startswith("linux"):
            left, sep, right = line.partition(" - ")
            fields = left.split()
            if not sep or len(fields) < 6 or len(right.split()) < 3:
                raise Refusal("mount_visibility_unavailable")
            paths.append(mount_unescape(fields[4]))
        elif platform == "darwin":
            # Ambiguous names fail closed; do not guess mount boundaries.
            if line.count(" on ") != 1 or " (" not in line or not line.endswith(")"):
                raise Refusal("mount_visibility_unavailable")
            paths.append(mount_unescape(line.split(" on ", 1)[1].rsplit(" (", 1)[0]))
        else:
            raise Refusal("unsupported_platform")
    if not paths or "/" not in paths:
        raise Refusal("mount_visibility_unavailable")
    return tuple(sorted(set(paths)))


def mounts() -> tuple[str, ...]:
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/self/mountinfo", encoding="utf-8") as stream:
                text = stream.read(1_048_577)
        elif sys.platform == "darwin":
            result = subprocess.run(
                ["/sbin/mount"],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
                env={"LC_ALL": "C"},
            )
            text = result.stdout
        else:
            raise Refusal("unsupported_platform")
        if len(text) > 1_048_576:
            raise Refusal("mount_visibility_unavailable")
        return parse_mounts(text, sys.platform)
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        raise Refusal("mount_visibility_unavailable") from exc


def mount_guard(path: str, view: tuple[str, ...]) -> None:
    if any(inside(mount, path) for mount in view):
        raise Refusal("target_contains_mount")
    # Mount listings may use a different case or Unicode spelling. Inspect only
    # plausible aliases, so unrelated inaccessible mounts do not require reads.
    folded = unicodedata.normalize("NFC", path).casefold()
    aliases = [
        m for m in view if inside(unicodedata.normalize("NFC", m).casefold(), folded)
    ]
    if aliases:
        ancestry, exists = physical_ancestry(path)
        if exists and any(ancestry[-1] in physical_ancestry(m)[0] for m in aliases):
            raise Refusal("target_contains_mount")


@contextmanager
def directory(path: str):
    """Pin every ancestor with no-follow directory-relative opens."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise Refusal("descriptor_operations_unavailable")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in Path(absolute(path)).parts[1:]:
            new = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def selected_home(value: str) -> str:
    """Normalize suffix joins and refuse linked/ambiguous existing ancestors."""
    value = absolute(value)
    existing = Path(value)
    while not os.path.lexists(existing):
        existing = existing.parent
    try:
        with directory(str(existing)):
            pass
    except OSError as exc:
        raise Refusal("ambiguous_agent_home") from exc
    return value


def protected_location(value: str, kind: str) -> str:
    """Validate protection aliases too, without reading sensitive contents."""
    value = absolute(value)
    try:
        if kind == "directory":
            return selected_home(value)
        parent = str(Path(value).parent)
        selected_home(parent)
        if os.path.lexists(value):
            with directory(parent) as fd:
                observed = os.stat(Path(value).name, dir_fd=fd, follow_symlinks=False)
                if not stat.S_ISREG(observed.st_mode):
                    raise Refusal("ambiguous_protection_path")
    except (OSError, Refusal) as exc:
        raise Refusal("ambiguous_protection_path") from exc
    return value


def protection_context(extra: list[str]) -> dict:
    """Defaults stay protected when an override selects an additional location."""
    home = selected_home(str(Path.home()))
    trees = [
        home + "/" + p
        for p in (
            ".ssh",
            ".gnupg",
            ".aws",
            ".azure",
            ".kube",
            ".docker",
            ".agents",
            ".config",
            ".local/share",
            ".local/bin",
            ".local/lib",
            ".local/libexec",
            ".mozilla",
            "snap",
            ".var/app",
            ".vscode",
            ".terraform.d",
            ".cache/huggingface",
            ".cache/torch",
            ".npm/_npx",
            "Library/Keychains",
            "Library/Application Support",
            "Library/Preferences",
            "Library/Containers",
            "Library/Group Containers",
            "Library/Safari",
            "Library/Cookies",
            "Library/WebKit",
        )
    ]
    files = [
        home + "/" + p
        for p in (
            ".gitconfig",
            ".git-credentials",
            ".netrc",
            ".npmrc",
            ".pypirc",
            ".claude.json",
        )
    ]
    containers = [home + "/.local/state"]
    for key, dest in (
        ("XDG_CONFIG_HOME", trees),
        ("XDG_DATA_HOME", trees),
        ("XDG_STATE_HOME", containers),
        ("XDG_RUNTIME_DIR", trees),
        ("GNUPGHOME", trees),
        ("DOCKER_CONFIG", trees),
        ("DOCKER_CERT_PATH", trees),
        ("AZURE_CONFIG_DIR", trees),
        ("CLOUDSDK_CONFIG", trees),
        ("HF_HOME", trees),
        ("HF_HUB_CACHE", trees),
        ("HF_DATASETS_CACHE", trees),
        ("TORCH_HOME", trees),
    ):
        if os.environ.get(key):
            dest.append(os.environ[key])
    for key in (
        "AWS_SHARED_CREDENTIALS_FILE",
        "AWS_CONFIG_FILE",
        "GOOGLE_APPLICATION_CREDENTIALS",
    ):
        if os.environ.get(key):
            files.append(os.environ[key])
    files.extend(p for p in os.environ.get("KUBECONFIG", "").split(os.pathsep) if p)
    for env, default, children, leafs in (
        (
            "CODEX_HOME",
            ".codex",
            (
                "sessions",
                "archived_sessions",
                "memories",
                "memories_v2",
                "hooks",
                "skills",
                "plugins",
                "mcp",
                "vendor_imports",
            ),
            ("auth.json", "config.toml", "hooks.json"),
        ),
        (
            "CLAUDE_CONFIG_DIR",
            ".claude",
            ("projects", "skills", "plugins", "hooks", "mcp"),
            ("settings.json", "settings.local.json", ".credentials.json"),
        ),
    ):
        for root in {home + "/" + default, os.environ.get(env) or home + "/" + default}:
            root = selected_home(root)
            containers.append(root)
            trees.extend(root + "/" + child for child in children)
            files.extend(root + "/" + leaf for leaf in leafs)
    cache = selected_home(os.environ.get("XDG_CACHE_HOME") or home + "/.cache")
    # Standard model locations also follow a selected XDG cache root.
    trees.extend(cache + "/" + child for child in ("huggingface", "torch"))
    context = {
        "trees": sorted({protected_location(p, "directory") for p in trees}),
        "files": sorted({protected_location(p, "file") for p in files}),
        "containers": sorted({protected_location(p, "directory") for p in containers}),
        "raw_only": [protected_location(home + "/Library", "directory")],
        "cache_home": cache,
        "extra": sorted({absolute(p) for p in extra}),
    }
    for p in context["extra"]:
        # Explicit caller protections may name a directory, file or absent leaf.
        protected_location(p, "directory" if os.path.isdir(p) else "file")
    return context


def context_digest(context: dict) -> str:
    return hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest()


def physical_ancestry(path: str) -> tuple[list[tuple[int, int]], bool]:
    """No-follow identities catch case/Unicode aliases on any filesystem.

    Missing protection suffixes still protect their existing ancestors. No
    name folding is used: distinct names on case-sensitive filesystems stay
    distinct. Symlinks or unobservable ancestors refuse the check.
    """
    parts = Path(absolute(path)).parts[1:]
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    chain = [(os.fstat(fd).st_dev, os.fstat(fd).st_ino)]
    try:
        for index, name in enumerate(parts):
            try:
                observed = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return chain, False
            if stat.S_ISLNK(observed.st_mode):
                raise Refusal("ambiguous_protection_path")
            chain.append((observed.st_dev, observed.st_ino))
            if index < len(parts) - 1 or stat.S_ISDIR(observed.st_mode):
                child = os.open(name, flags, dir_fd=fd)
                os.close(fd)
                fd = child
                if (os.fstat(fd).st_dev, os.fstat(fd).st_ino) != chain[-1]:
                    raise Refusal("tree_changed")
        return chain, True
    finally:
        os.close(fd)


def protected_guard(path: str, protected: list[str]) -> None:
    if any(inside(path, p) or inside(p, path) for p in protected):
        raise Refusal("protected_path")
    ancestry, exists = physical_ancestry(path)
    for p in protected:
        other, other_exists = physical_ancestry(p)
        if (other_exists and other[-1] in ancestry) or (
            exists and ancestry[-1] in other
        ):
            raise Refusal("protected_path")


def container_guard(path: str, roots: list[str]) -> None:
    if any(inside(root, path) for root in roots):
        raise Refusal("protected_container_root")
    ancestry, exists = physical_ancestry(path)
    if exists and any(ancestry[-1] in physical_ancestry(root)[0] for root in roots):
        raise Refusal("protected_container_root")


def path_guard(scope: str, target: str, context: dict) -> None:
    home = str(Path.home())
    temp = os.path.realpath("/tmp")
    if os.geteuid() == 0:
        raise Refusal("root_execution_forbidden")
    if scope in {"/", home, temp} or target == scope or not inside(target, scope):
        raise Refusal("invalid_artifact_scope")
    if not (inside(scope, home) or inside(scope, temp)):
        raise Refusal("outside_user_storage")
    if any(inside(target, p) for p in SYSTEM):
        raise Refusal("system_storage_forbidden")
    protected_guard(
        target,
        context["trees"] + context["files"] + context["raw_only"] + context["extra"],
    )
    container_guard(target, context["containers"])
    # Git-owned paths must go through their owner, including plain subdirectories.
    for ancestor in (Path(target), *Path(target).parents):
        if os.path.lexists(ancestor / ".git"):
            raise Refusal("git_owner_required")
    with directory(scope) as fd:
        s = os.fstat(fd)
        if s.st_uid != os.geteuid() or s.st_mode & 0o022:
            raise Refusal("unsafe_scope_owner_or_mode")


def check_cache_path(path: str, protected: list[str]) -> dict:
    """Read-only native-path preflight, deliberately not an eligibility decision."""
    path = absolute(path)
    context = protection_context(protected)
    home = selected_home(str(Path.home()))
    temp = os.path.realpath("/tmp")
    if os.geteuid() == 0:
        raise Refusal("root_execution_forbidden")
    if path in {home, temp} or not (inside(path, home) or inside(path, temp)):
        raise Refusal("outside_user_storage")
    if any(inside(path, p) for p in SYSTEM):
        raise Refusal("system_storage_forbidden")
    protected_guard(path, context["trees"] + context["files"] + context["extra"])
    protected_guard(path, context["containers"])
    for ancestor in (Path(path), *Path(path).parents):
        if os.path.lexists(ancestor / ".git"):
            raise Refusal("git_owner_required")
    view = mounts()
    mount_guard(path, view)
    with directory(path) as fd:
        observed = os.fstat(fd)
        if observed.st_uid != os.geteuid() or observed.st_mode & 0o022:
            raise Refusal("unsafe_cache_owner_or_mode")
    if mounts() != view or context_digest(
        protection_context(protected)
    ) != context_digest(context):
        raise Refusal("protection_or_mounts_changed")
    return {
        "status": "path_preconditions_pass",
        "path": path,
        "protection_sha256": context_digest(context),
        "note": "Not eligibility or authority; verify the complete native effect set and quiescence.",
    }


def safe_entry(name: str, s: os.stat_result) -> None:
    name = unicodedata.normalize("NFC", name).casefold()
    if (
        name in RESERVED
        or name.startswith(".env.")
        or name.endswith((".lock", ".pem", ".key"))
    ):
        raise Refusal("protected_entry")
    if s.st_uid != os.geteuid():
        raise Refusal("foreign_owner")
    if not (
        stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode)
    ):
        raise Refusal("special_file")
    if not stat.S_ISLNK(s.st_mode) and s.st_mode & 0o022:
        raise Refusal("shared_writable_entry")


def snapshot(target: str) -> dict:
    """Complete bounded metadata snapshot; no file contents or links are read."""
    rows = {}
    deadline = time.monotonic() + MAX_SECONDS

    def visit(fd: int, rel: str, depth: int):
        if depth > MAX_DEPTH:
            raise Refusal("scan_limit")
        before = os.fstat(fd)
        safe_entry(Path(target).name if rel == "." else rel.rsplit("/", 1)[-1], before)
        rows[rel] = stamp(before)
        for name in sorted(os.listdir(fd)):
            if len(rows) >= MAX_ENTRIES or time.monotonic() > deadline:
                raise Refusal("scan_limit")
            s = os.stat(name, dir_fd=fd, follow_symlinks=False)
            safe_entry(name, s)
            child = name if rel == "." else rel + "/" + name
            if stat.S_ISDIR(s.st_mode):
                flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                sub = os.open(name, flags, dir_fd=fd)
                try:
                    if stamp(os.fstat(sub)) != stamp(s):
                        raise Refusal("tree_changed")
                    visit(sub, child, depth + 1)
                finally:
                    os.close(sub)
            else:
                rows[child] = stamp(s)
        if stamp(os.fstat(fd)) != stamp(before):
            raise Refusal("tree_changed")

    with directory(target) as fd:
        visit(fd, ".", 0)
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    return {"fingerprint": digest, "rows": rows}


def prepare(scope: str, target: str, protected: list[str]) -> dict:
    scope, target = absolute(scope), absolute(target)
    protected = sorted(set(absolute(p) for p in protected))
    context = protection_context(protected)
    path_guard(scope, target, context)
    view = mounts()
    mount_guard(target, view)
    snap = snapshot(target)
    if mounts() != view:
        raise Refusal("mounts_changed")
    if context_digest(protection_context(protected)) != context_digest(context):
        raise Refusal("protection_changed")
    return {
        "schema": SCHEMA,
        "scope": scope,
        "target": target,
        "protected": protected,
        "protection_sha256": context_digest(context),
        "uid": os.geteuid(),
        "prepared_at": time.time(),
        "identity": snap["rows"]["."][:4],
        "fingerprint": snap["fingerprint"],
        "mounts_sha256": hashlib.sha256(repr(view).encode()).hexdigest(),
        "entries": len(snap["rows"]),
    }


def validate_evidence(evidence: dict) -> None:
    # Attestation is caller-owned evidence, never machine-proven authority.
    required = {"classification", "owner", "disposition", "dependencies", "quiescence"}
    if (
        not isinstance(evidence, dict)
        or set(evidence) != required
        or evidence["classification"] != "AUTO_ELIGIBLE"
        or any(
            not isinstance(evidence[k], str) or not 12 <= len(evidence[k]) <= 2000
            for k in required - {"classification"}
        )
    ):
        raise Refusal("semantic_evidence_required")


def retire(plan: dict, evidence: dict) -> dict:
    validate_evidence(evidence)
    if (
        not isinstance(plan, dict)
        or plan.get("schema") != SCHEMA
        or plan.get("uid") != os.geteuid()
        or not isinstance(plan.get("prepared_at"), (int, float))
        or not 0 <= time.time() - plan["prepared_at"] <= TTL
    ):
        raise Refusal("invalid_or_expired_snapshot")
    scope, target = absolute(plan["scope"]), absolute(plan["target"])
    protected = [absolute(p) for p in plan["protected"]]
    context = protection_context(protected)
    if context_digest(context) != plan.get("protection_sha256"):
        raise Refusal("protection_changed")
    path_guard(scope, target, context)
    view = mounts()
    mount_guard(target, view)
    if hashlib.sha256(repr(view).encode()).hexdigest() != plan["mounts_sha256"]:
        raise Refusal("mounts_changed")
    snap = snapshot(target)
    if (
        snap["fingerprint"] != plan["fingerprint"]
        or snap["rows"]["."][:4] != plan["identity"]
    ):
        raise Refusal("tree_changed")
    removed = 0
    pending_effect = False

    def mutate(operation, name, parent):
        nonlocal removed, pending_effect
        if context_digest(protection_context(protected)) != plan["protection_sha256"]:
            raise Refusal("protection_changed")
        pending_effect = True
        operation(name, dir_fd=parent)
        removed += 1
        pending_effect = False

    def remove(parent: int, name: str, rel: str):
        if mounts() != view:
            raise Refusal("mounts_changed")
        expected = snap["rows"][rel]
        observed = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if stamp(observed) != expected:
            raise Refusal("tree_changed")
        if stat.S_ISDIR(observed.st_mode):
            fd = os.open(
                name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            try:
                if stamp(os.fstat(fd)) != expected:
                    raise Refusal("tree_changed")
                for child in sorted(os.listdir(fd)):
                    child_rel = child if rel == "." else rel + "/" + child
                    if child_rel not in snap["rows"]:
                        raise Refusal("tree_changed")
                    remove(fd, child, child_rel)
                # Our own deletions change directory timestamps. Identity must persist.
                if (
                    identity(os.stat(name, dir_fd=parent, follow_symlinks=False))
                    != expected[:4]
                    or os.listdir(fd)
                    or mounts() != view
                ):
                    raise Refusal("tree_changed")
                mutate(os.rmdir, name, parent)
            finally:
                os.close(fd)
        else:
            mutate(os.unlink, name, parent)

    try:
        with directory(str(Path(target).parent)) as parent:
            remove(parent, Path(target).name, ".")
    except (OSError, Refusal, KeyboardInterrupt) as exc:
        return {
            "status": "partial" if removed or pending_effect else "refused",
            "removed_entries": removed,
            "effects_uncertain": pending_effect,
            "reason": (
                "cancelled"
                if isinstance(exc, KeyboardInterrupt)
                else str(exc)
                if isinstance(exc, Refusal)
                else "filesystem_error"
            ),
            "next_action": "Re-inspect; do not retry the old snapshot.",
        }
    return {"status": "removed", "removed_entries": removed, "target": target}


def space(path: str) -> dict:
    s = os.statvfs(absolute(path))
    return {
        "path": path,
        "available_bytes": s.f_bavail * s.f_frsize,
        "free_bytes": s.f_bfree * s.f_frsize,
        "total_bytes": s.f_blocks * s.f_frsize,
        "available_inodes": s.f_favail,
        "total_inodes": s.f_files,
        "low_space": s.f_bavail * s.f_frsize < WARNING_BYTES,
        "inode_exhaustion": s.f_files > 0 and s.f_favail == 0,
    }


def inventory(path: str, top: int = 10) -> dict:
    path = absolute(path)
    if not 1 <= top <= 100:
        raise Refusal("invalid_top")
    start = time.monotonic()
    groups, seen, count, incomplete = {}, set(), 0, False
    view = mounts()

    def visit(fd: int, rel: str, depth: int):
        nonlocal count, incomplete
        if depth > MAX_DEPTH:
            incomplete = True
            return
        for name in os.listdir(fd):
            if count >= MAX_ENTRIES or time.monotonic() - start > MAX_SECONDS:
                incomplete = True
                return
            count += 1
            child = name if not rel else rel + "/" + name
            group = child.split("/", 1)[0]
            row = groups.setdefault(group, {"allocated_bytes": 0, "logical_bytes": 0})
            try:
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                key = (s.st_dev, s.st_ino)
                if key not in seen:
                    seen.add(key)
                    row["allocated_bytes"] += s.st_blocks * 512
                    row["logical_bytes"] += s.st_size
                if stat.S_ISDIR(s.st_mode):
                    if path.rstrip("/") + "/" + child in view:
                        incomplete = True
                        continue
                    sub = os.open(
                        name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                    )
                    try:
                        visit(sub, child, depth + 1)
                    finally:
                        os.close(sub)
            except OSError:
                incomplete = True

    with directory(path) as fd:
        visit(fd, "", 0)
    if mounts() != view:
        incomplete = True
    rows = [{"path": path.rstrip("/") + "/" + k, **v} for k, v in groups.items()]
    rows.sort(key=lambda r: r["allocated_bytes"], reverse=True)
    return {
        "status": "partial" if incomplete else "complete",
        "entries": count,
        "ranking": rows[:top],
        "note": "Allocation estimates are not reclaimable-space guarantees.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("space", "inventory"):
        p = commands.add_parser(name)
        p.add_argument("path")
        if name == "inventory":
            p.add_argument("--top", type=int, default=10)
    p = commands.add_parser(
        "check-cache-path", help="Read-only native path preconditions; not eligibility"
    )
    p.add_argument("path")
    p.add_argument("--protect", action="append", default=[])
    p = commands.add_parser(
        "prepare", help="Metadata snapshot only; not eligibility or approval"
    )
    p.add_argument("--scope", required=True)
    p.add_argument("--target", required=True)
    p.add_argument("--protect", action="append", default=[])
    commands.add_parser(
        "retire",
        help="Remove one eligible artifact from snapshot/evidence JSON on stdin",
    )
    args = parser.parse_args()
    dispatched = False
    result = None
    try:
        if args.command == "space":
            result = space(args.path)
        elif args.command == "inventory":
            result = inventory(args.path, args.top)
        elif args.command == "check-cache-path":
            result = check_cache_path(args.path, args.protect)
        elif args.command == "prepare":
            result = prepare(args.scope, args.target, args.protect)
        else:
            raw = sys.stdin.read(65_537)
            if len(raw) > 65_536:
                raise Refusal("input_limit")
            request = json.loads(raw)

            def cancel(_signum, _frame):
                raise KeyboardInterrupt

            previous = signal.signal(signal.SIGTERM, cancel)
            try:
                dispatched = True
                result = retire(request["snapshot"], request["evidence"])
            finally:
                signal.signal(signal.SIGTERM, previous)
        print(json.dumps(result, sort_keys=True))
        return 2 if result.get("status") in {"partial", "refused"} else 0
    except KeyboardInterrupt:
        if result is not None:
            print(json.dumps(result, sort_keys=True))
        else:
            print(
                json.dumps(
                    {
                        "status": "partial" if dispatched else "refused",
                        "reason": "cancelled",
                        "effects_uncertain": dispatched,
                        "next_action": "Re-inspect before retrying.",
                    }
                )
            )
        return 2
    except (Refusal, OSError, ValueError, KeyError, TypeError) as exc:
        print(
            json.dumps(
                {
                    "status": "refused",
                    "reason": str(exc)
                    if isinstance(exc, Refusal)
                    else "invalid_input_or_filesystem_visibility",
                }
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
