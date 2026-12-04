"""Reconcile exact local SDLC hooks only during explicit sdlc-start removal.

No workflow state is interpreted, retired or deleted. Shared hook payloads stay
installed. Exclusive removal requires retirement of any retained authority.
The caller must coordinate quiescent hook consumers and installer/update owners.
Per-effect preimage checks detect observed drift; they are not an OS atomic CAS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import tempfile

PAYLOADS = frozenset(
    {
        "pre_tool_use_sdlc_policy.py",
        "session_start_local_workflow.py",
        "stop_sdlc_continue.py",
    }
)


def regular(path: Path) -> bytes:
    def identity(value):
        return (
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_uid,
            value.st_nlink,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    before = path.lstat()
    if (
        not stat.S_ISREG(before.st_mode)
        or before.st_uid != os.getuid()
        or before.st_nlink != 1
        or before.st_mode & 0o022
        or before.st_size > 4 * 1024 * 1024
    ):
        raise ValueError("SDLC removal requires unchanged owned regular files")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        if identity(os.fstat(stream.fileno())) != identity(before):
            raise ValueError("SDLC removal input changed before reading")
        data = stream.read(4 * 1024 * 1024 + 1)
        after = os.fstat(stream.fileno())
    if identity(before) != identity(after) or identity(before) != identity(
        path.lstat()
    ):
        raise ValueError("SDLC removal input changed during inspection")
    return data


def directory(path: Path) -> None:
    if path != path.resolve() or not path.is_dir():
        raise ValueError("SDLC removal requires physical directories")
    metadata = path.stat()
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o022:
        raise ValueError("SDLC removal directory ownership is unsafe")


def no_retained_authority(home: Path) -> None:
    # These are all state roots used by sdlc_state and local_workflow_context,
    # including the migrated Implement root. Never treat a missing database or
    # active pointer inside a retained root as proof that it is quiescent.
    for name in ("sdlc-runs", "implement", "local-workflows"):
        path = home / name
        if not path.exists() and not path.is_symlink():
            continue
        directory(path)
        if next(path.iterdir(), None) is not None:
            raise ValueError(
                "retained workflow authority requires its existing owner's retirement: "
                + name
            )


def managed_entry(
    entry: dict, event: str, home: Path, agent: str, payloads=PAYLOADS,
) -> str | None:
    text = json.dumps(entry, sort_keys=True)
    mentions = {name for name in payloads if name in text}
    if not mentions:
        return None
    if (
        len(mentions) != 1
        or not isinstance(entry, dict)
        or set(entry) - {"matcher", "hooks"}
    ):
        raise ValueError(
            "mixed or unknown SDLC hook registration requires manual owner review"
        )
    name = next(iter(mentions))
    expected_event = {
        "pre_tool_use_sdlc_policy.py": {"PreToolUse"},
        "session_start_local_workflow.py": {
            "SessionStart",
            "UserPromptSubmit",
            "PreToolUse",
        },
        "stop_sdlc_continue.py": {"Stop"},
    }
    matcher = (
        "Bash|apply_patch|Edit|Write|mcp__.*|Skill"
        if name == "pre_tool_use_sdlc_policy.py"
        else None
    )
    if event not in expected_event[name] or entry.get("matcher") != matcher:
        raise ValueError("SDLC registration does not match its exact event scope")
    handlers = entry.get("hooks")
    if (
        not isinstance(handlers, list)
        or len(handlers) != 1
        or not isinstance(handlers[0], dict)
    ):
        raise ValueError("mixed SDLC registration cannot be removed")
    handler = dict(handlers[0])
    command = handler.pop("command", None)
    expected = {
        "type": "command",
        "timeout": 10 if name == "session_start_local_workflow.py" else 30,
    }
    if handler != expected or not isinstance(command, str):
        raise ValueError("custom SDLC hook metadata cannot be removed")
    tokens = shlex.split(command)
    adapter = [
        "python3",
        str(home / "hooks/hook_runtime.py"),
        "--agent",
        agent,
        "--hook",
        name,
    ]
    direct = ["SKILLS_AGENT=" + agent, "python3", str(home / "hooks" / name)]
    variable = (
        "${CODEX_HOME:-$HOME/.codex}"
        if agent == "codex"
        else "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
    )
    if tokens not in (
        adapter,
        direct,
        ["SKILLS_AGENT=" + agent, "python3", variable + "/hooks/" + name],
    ):
        raise ValueError("custom SDLC hook command cannot be removed")
    return name


def atomic(path: Path, data: bytes, expected: bytes) -> None:
    mode = stat.S_IMODE(path.stat().st_mode)
    descriptor, name = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, mode)
        if regular(path) != expected:
            raise ValueError("SDLC removal publication preimage changed")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def shared_payloads(source: Path) -> set[str]:
    """Retained source owners prevent removal; names alone never grant deletion."""
    shared: set[str] = set()
    if not source.exists():
        return shared
    directory(source)
    for owner in source.iterdir():
        if owner.name.startswith("sdlc-") or not (owner / "SKILL.md").is_file():
            continue
        directory(owner)
        regular(owner / "SKILL.md")
        for name in PAYLOADS:
            payload = owner / "assets/hooks" / name
            if payload.exists() or payload.is_symlink():
                for parent in (owner / "assets", owner / "assets/hooks"):
                    directory(parent)
                regular(payload)
                shared.add(name)
    return shared


def remove(home: Path, source: Path, destination: Path, agent: str) -> dict:
    for root in (home, destination, home / "hooks", home / ".install-hooks-state"):
        if root.exists() or root.is_symlink():
            directory(root)
    shared = shared_payloads(source)
    candidates = PAYLOADS - shared
    if not candidates:
        return {
            "removed_entries": 0,
            "removed_payloads": [],
            "preserved_shared_payloads": sorted(shared),
        }
    no_retained_authority(home)
    target = destination / "sdlc-start"
    watched: dict[Path, bytes] = {}
    if target.exists() or target.is_symlink():
        directory(target)
        marker = target / ".install-source-id"
        watched[marker] = regular(marker)
        if watched[marker].decode().strip() != "local:" + str(source):
            raise ValueError(
                "SDLC skill removal needs the exact source-owned installation"
            )
    settings = home / ("hooks.json" if agent == "codex" else "settings.json")
    value = {"hooks": {}}
    if settings.exists() or settings.is_symlink():
        watched[settings] = regular(settings)
        value = json.loads(watched[settings])
    hooks = value.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError("invalid hook settings")
    kept = {}
    registered: set[str] = set()
    removed_entries = 0
    for event, entries in hooks.items():
        if not isinstance(entries, list):
            raise ValueError("invalid hook event registrations")
        kept[event] = []
        for entry in entries:
            name = managed_entry(entry, event, home, agent, candidates)
            if name:
                registered.add(name)
                removed_entries += 1
            else:
                kept[event].append(entry)
    present = {
        name
        for name in candidates
        if (home / "hooks" / name).exists() or (home / "hooks" / name).is_symlink()
    }
    provenance = home / ".install-hooks-state/hook-files.tsv"
    if (
        not present
        and not registered
        and not provenance.exists()
        and not provenance.is_symlink()
    ):
        return {"removed_entries": 0, "removed_payloads": []}
    watched[provenance] = regular(provenance)
    rows = watched[provenance].decode().splitlines()
    expected_owner = "local:" + str(source / "sdlc-start/assets/hooks")
    eligible = set()
    absent = set()
    recorded = {row.split("\t", 1)[0] for row in rows} & candidates
    for name in present | registered | recorded:
        matching = [row.split("\t") for row in rows if row.split("\t", 1)[0] == name]
        if len(matching) != 1 or len(matching[0]) != 5:
            raise ValueError("missing or ambiguous SDLC hook provenance")
        _, owner, relative, source_sha, target_sha = matching[0]
        if (
            owner != expected_owner
            or relative != name
            or source_sha != target_sha
            or len(target_sha) != 64
            or any(character not in "0123456789abcdef" for character in target_sha)
        ):
            raise ValueError(
                "SDLC hook payload has changed or belongs to another source"
            )
        path = home / "hooks" / name
        if name not in present and name not in registered:
            # Reconcile only exact owned metadata of an already-unregistered,
            # absent payload (including an interrupted prior removal). This
            # grants no authority and never accepts a missing registered hook.
            absent.add(name)
        else:
            watched[path] = regular(path)
            if hashlib.sha256(watched[path]).hexdigest() != target_sha:
                raise ValueError("SDLC hook payload changed before removal")
        eligible.add(name)
    if not eligible:
        return {"removed_entries": 0, "removed_payloads": []}
    # Recheck all inputs and complete authority-root emptiness before any effect.
    no_retained_authority(home)
    for path, data in watched.items():
        if regular(path) != data:
            raise ValueError("SDLC removal preimage changed")
    if any(
        (home / "hooks" / name).exists() or (home / "hooks" / name).is_symlink()
        for name in absent
    ):
        raise ValueError("previously absent SDLC payload appeared during removal")
    if removed_entries:
        updated_settings = (
            json.dumps({**value, "hooks": kept}, indent=2) + "\n"
        ).encode()
        atomic(
            settings,
            updated_settings,
            watched[settings],
        )
        watched[settings] = updated_settings
    for name in sorted(eligible - absent):
        no_retained_authority(home)
        for watched_path in (settings, provenance, home / "hooks" / name):
            if (
                watched_path in watched
                and regular(watched_path) != watched[watched_path]
            ):
                raise ValueError("SDLC removal preimage changed before payload unlink")
        (home / "hooks" / name).unlink()
    remaining = [row for row in rows if row.split("\t", 1)[0] not in eligible]
    no_retained_authority(home)
    if settings in watched and regular(settings) != watched[settings]:
        raise ValueError("SDLC removal settings changed before provenance publication")
    if any(
        (home / "hooks" / name).exists() or (home / "hooks" / name).is_symlink()
        for name in eligible
    ):
        raise ValueError("SDLC payload appeared before provenance publication")
    atomic(
        provenance,
        ("\n".join(remaining) + ("\n" if remaining else "")).encode(),
        watched[provenance],
    )
    return {
        "removed_entries": removed_entries,
        "removed_payloads": sorted(eligible - absent),
        "reconciled_absent_payloads": sorted(absent),
        "preserved_shared_payloads": sorted(shared),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--agent", choices=("codex", "claude"), required=True)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                remove(
                    args.home.absolute(),
                    args.source.absolute(),
                    args.destination.absolute(),
                    args.agent,
                )
            )
        )
    except (OSError, ValueError, TypeError, AttributeError) as error:
        print("SDLC removal refused: " + str(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
