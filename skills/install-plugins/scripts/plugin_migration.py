"""Reversible migration of this repository's owned copies, never a general purge."""
from __future__ import annotations

import hashlib
import ctypes
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tomllib
import uuid

from plugin_native import InstallError, fingerprint, regular, read_json, safe_directory
from plugin_source import canonical_source, safe_identity_path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def restore_absent(backup, target):
    """Atomically restore a file or directory without replacing a new writer."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rename = getattr(libc, "renamex_np", None)
        arguments = (os.fsencode(backup), os.fsencode(target), 0x4)  # RENAME_EXCL
        signature = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    elif sys.platform.startswith("linux"):
        rename = getattr(libc, "renameat2", None)
        # Both paths are absolute; the directory descriptors are ignored.
        arguments = (-100, os.fsencode(backup), -100, os.fsencode(target), 1)  # RENAME_NOREPLACE
        signature = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    else:
        rename = None
    if rename is None:
        raise InstallError("RECOVERY_REQUIRED", "Atomic no-replace restoration is unavailable; backup retained")
    rename.argtypes, rename.restype = signature, ctypes.c_int
    if rename(*arguments) != 0:
        raise InstallError("RECOVERY_REQUIRED", "Migration destination changed or cannot be restored; backup retained")


def atomic(path, data, expected):
    safe_directory(path.parent)
    if (regular(path) if path.exists() else None) != expected:
        raise InstallError("PREIMAGE_CHANGED", "Migration target changed; preserve the backup and inspect")
    temporary = path.with_name("." + path.name + "." + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if (regular(path) if path.exists() else None) != expected:
            raise InstallError("PREIMAGE_CHANGED", "Migration target changed before publication")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def git_identity(path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    def git(*args):
        result = subprocess.run(["git", "-C", str(path), *args], env=env,
                                capture_output=True, text=True, timeout=10, check=True)
        return result.stdout.strip()
    try:
        root = Path(git("rev-parse", "--show-toplevel")).resolve()
        common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
        origin = git("remote", "get-url", "origin").removesuffix(".git").removeprefix("https://github.com/").removeprefix("git@github.com:")
        return common, origin, str(path.resolve().relative_to(root))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def source_owned(marker, incoming):
    if marker.startswith("local:"):
        prior = Path(marker[6:])
        if (prior / "SKILL.md").is_file():
            prior = prior.parent
        try:
            return safe_identity_path(prior) == canonical_source(incoming.resolve(strict=True))
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
    if marker.startswith("github:"):
        repository, separator, scope = marker[7:].partition(":")
        repository = repository.split("@", 1)[0]
        current = git_identity(incoming)
        return bool(separator and current and current[1] == repository and current[2] == scope.strip("/"))
    return False


def process_column(column):
    """Keep the complete final ps field, including executable-path spaces."""
    try:
        output = subprocess.run(["ps", "-ww", "-axo", f"pid=,{column}="], capture_output=True,
                                text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise InstallError("QUIESCENCE_UNKNOWN", "Cannot establish native consumer quiescence") from exc
    rows = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        fields = line.lstrip().split(None, 1)
        if (len(fields) != 2 or not fields[1].strip() or not fields[0].isascii()
                or not fields[0].isdecimal() or int(fields[0]) <= 0):
            raise InstallError("QUIESCENCE_UNKNOWN", "Cannot parse native process identities safely")
        pid = int(fields[0])
        if pid in rows:
            raise InstallError("QUIESCENCE_UNKNOWN", "Native process identities are ambiguous")
        rows[pid] = fields[1]
    if not rows:
        raise InstallError("QUIESCENCE_UNKNOWN", "Native process observation is empty")
    return rows


def is_native_host(pid, executable, agent):
    executable = Path(executable).name.lower()
    if sys.platform == "linux" and executable == (agent + "-app-server")[:15]:
        # Linux comm can truncate task names to 15 bytes. Resolve only this
        # ambiguous host candidate; never recover a name by splitting argv.
        try:
            executable = Path(os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")).name.lower()
        except FileNotFoundError:
            return False  # The process exited between observations.
        except OSError as exc:
            raise InstallError("QUIESCENCE_UNKNOWN", "Cannot resolve a truncated native executable name") from exc
    return executable in {agent, agent + "-app-server"}


def require_quiescence(agent, paths=()):
    """Do not replace code while native consumers may still hold it."""
    executables = process_column("comm")
    arguments = process_column("args")
    matches = {}
    for pid, executable in executables.items():
        if pid != os.getpid() and is_native_host(pid, executable, agent):
            matches[pid] = "native_host"
    for pid, command in arguments.items():
        if pid != os.getpid() and any(str(path) in command for path in paths):
            matches.setdefault(pid, "copied_runtime")
    if matches:
        # Processes may appear/exit between observations. Retain their union,
        # rather than dropping an earlier blocker absent from the later table.
        blockers = [{"pid": pid, "reason": matches[pid]} for pid in sorted(matches)[:20]]
        raise InstallError(
            "QUIESCENCE_REQUIRED",
            "Migration found matching processes. Close the listed host sessions, then rerun the source helper in an external terminal.",
            details={"detection": "conservative_process_match", "blockers": blockers,
                     "blocker_count": len(matches), "blockers_truncated": len(matches) > len(blockers)})


def command_hook(command, home, agent):
    words = shlex.split(command)
    words = [w.replace("${CODEX_HOME:-$HOME/.codex}", str(home)) for w in words]
    if words[:1] == ["SKILLS_AGENT=codex"]:
        words = words[1:]
    if len(words) == 3 and words[1] == "-B":
        words = [words[0], words[2]]
    if len(words) == 2 and words[0] == "python3":
        path = Path(words[1])
        if path.parent == home / "hooks":
            return path.name
    if (len(words) == 6 and words[:2] == ["python3", str(home / "hooks/hook_runtime.py")]
            and words[2:5] == ["--agent", agent, "--hook"] and Path(words[5]).name == words[5]):
        return words[5]
    return None


def signature(event, entry, handler, home, agent):
    metadata = dict(handler)
    metadata["command"] = command_hook(handler.get("command", ""), home, agent)
    if agent == "claude":
        metadata.pop("statusMessage", None)
        metadata.pop("additionalContextLimit", None)
    return json.dumps([event, {k: v for k, v in entry.items() if k != "hooks"}, metadata], sort_keys=True)


def reviewed_registrations(package, home, agent):
    result = set()
    for template in package.glob("*/assets/hooks.json.template"):
        data = json.loads(regular(template))
        for event, entries in data["hooks"].items():
            for entry in entries:
                for handler in entry["hooks"]:
                    result.add(signature(event, entry, handler, home, agent))
    return result


def copied_hook_proof(owner, relative, source_sha, skills, package):
    """Bind expired temporary-clone provenance to still-owned copied source bytes."""
    if not owner.startswith("local:") or Path(relative).is_absolute() or ".." in Path(relative).parts:
        return False
    source_root = Path(owner[6:])
    candidates = []
    for skill in package.glob("*/SKILL.md"):
        for suffix in (Path(skill.parent.name) / "assets/hooks", Path(skill.parent.name) / "scripts", Path(".")):
            if suffix == Path("."):
                if source_root.name == package.name:
                    candidates.append(skills / relative)
            elif tuple(source_root.parts[-len(suffix.parts):]) == suffix.parts:
                candidates.append(skills / suffix / relative)
    for candidate in candidates:
        try:
            skill = skills / candidate.relative_to(skills).parts[0]
            marker = regular(skill / ".install-source-id").decode().strip()
            if source_owned(marker, package) and digest(regular(candidate)) == source_sha:
                return True
        except (OSError, ValueError, InstallError):
            continue
    return False


class Migration:
    def __init__(self, native, package, *, quiescence=require_quiescence):
        self.native, self.package, self.quiescence = native, package, quiescence
        self.moves = []
        self.settings = None
        self.before = self.after = None
        self.backup = None
        self.applied = False
        self.metadata = []
        self.source_digest = None

    def quiet(self):
        self.quiescence(self.native.agent, [p for p, _ in self.moves])

    def inspect(self, *, check_quiescence=True):
        home = self.native.home
        if self.native.agent == "codex" and (home / "config.toml").exists():
            config = tomllib.loads(regular(home / "config.toml").decode())
            hooks = config.get("hooks", {})
            if not isinstance(hooks, dict) or not isinstance(hooks.get("state", {}), dict):
                raise InstallError("INVALID_METADATA", "Codex hook configuration has an unsupported shape")
            # Native enablement/trust overrides are metadata, not registrations.
            # Preserve them verbatim; only the host may approve new hook hashes.
            if any(key != "state" and value for key, value in hooks.items()):
                raise InstallError("INLINE_HOOKS", "Reconcile legacy inline hooks before native plugin migration")
        skills = (Path(self.native.env.get("HOME", str(Path.home()))) / ".agents/skills"
                  if self.native.agent == "codex" else home / "skills")
        markers = {}
        for source in sorted(self.package.glob("*/SKILL.md")):
            target = skills / source.parent.name
            if not target.exists() and not target.is_symlink():
                continue
            marker = target / ".install-source-id"
            if target.is_symlink() or not marker.is_file() or not source_owned(regular(marker).decode().strip(), self.package):
                raise InstallError("FOREIGN_COPY", "An unmanaged or differently owned skill conflicts with native migration")
            self.moves.append((target, fingerprint(target)))
            markers.setdefault(regular(marker).decode().strip(), set()).add(target.name)
        for marker, names in markers.items():
            path = skills / ".install-skills-state" / (digest(marker.encode()) + ".skills")
            if path.exists():
                before = regular(path)
                after = "".join(line + "\n" for line in before.decode().splitlines() if line not in names).encode()
                self.metadata.append((path, before, after, path.stat().st_mode & 0o777))
        proof = home / ".install-hooks-state/hook-files.tsv"
        owned_hooks = {}
        if proof.exists():
            seen = set()
            proof_before = regular(proof)
            retained_proof = []
            for line in proof_before.decode().splitlines():
                fields = line.split("\t")
                if len(fields) != 5 or fields[0] in seen:
                    raise InstallError("INVALID_PROVENANCE", "Hook provenance is malformed or duplicated")
                relative, owner, source, _source_sha, installed_sha = fields
                seen.add(relative)
                if Path(relative).is_absolute() or ".." in Path(relative).parts:
                    raise InstallError("INVALID_PROVENANCE", "Hook provenance escapes its owned directory")
                owner_root = owner.removeprefix("local:")
                if owner.startswith("local:") and owner_root.endswith("/assets/hooks"):
                    owner_root = str(Path(owner_root).parents[1])
                    if (Path(owner_root) / "SKILL.md").is_file():
                        owner_root = str(Path(owner_root).parent)
                if not (source_owned("local:" + owner_root if owner.startswith("local:") else owner, self.package)
                        or copied_hook_proof(owner, source, _source_sha, skills, self.package)):
                    retained_proof.append(line)
                    continue
                target = home / "hooks" / relative
                if target.exists():
                    content = regular(target)
                    if digest(content) != installed_sha:
                        raise InstallError("MODIFIED_HOOK", "An owned hook changed since installation; preserve and reconcile it")
                    owned_hooks[str(target)] = target
                    self.moves.append((target, digest(content)))
            proof_after = "".join(line + "\n" for line in retained_proof).encode()
            if proof_after != proof_before:
                self.metadata.append((proof, proof_before, proof_after, proof.stat().st_mode & 0o777))
        settings = home / ("hooks.json" if self.native.agent == "codex" else "settings.json")
        if settings.exists():
            before = regular(settings)
            value = json.loads(before)
            changed = False
            reviewed = reviewed_registrations(self.package, home, self.native.agent)
            known = {json.loads(s)[2]["command"] for s in reviewed}
            for event, entries in value.get("hooks", {}).items():
                retained = []
                for entry in entries:
                    selected = []
                    for handler in entry.get("hooks", []):
                        hook_name = command_hook(handler.get("command", ""), home, self.native.agent)
                        if hook_name in known and str(home / "hooks" / hook_name) not in owned_hooks:
                            raise InstallError("FOREIGN_REGISTRATION", "Existing hook registration lacks verified installer provenance")
                        words = shlex.split(handler.get("command", ""))
                        expanded = [w.replace("${CODEX_HOME:-$HOME/.codex}", str(home)) for w in words]
                        targets = [w for w in expanded if w in owned_hooks]
                        if targets:
                            # Exact standard commands only. A mixed/custom command
                            # cannot acquire ownership by mentioning an owned path.
                            executable = expanded[1:] if expanded[:1] == ["SKILLS_AGENT=codex"] else expanded
                            direct = (len(executable) in {2, 3} and executable[0] == "python3"
                                      and executable[-1] in owned_hooks
                                      and (len(executable) == 2 or executable[1] == "-B"))
                            adapted = (len(executable) == 6 and executable[:2] == ["python3", str(home / "hooks/hook_runtime.py")]
                                       and executable[2:5] == ["--agent", self.native.agent, "--hook"]
                                       and str(home / "hooks" / executable[5]) in owned_hooks)
                            if not direct and not adapted:
                                raise InstallError("CUSTOM_REGISTRATION", "A custom registration references owned runtime; reconcile it explicitly")
                            if signature(event, entry, handler, home, self.native.agent) not in reviewed:
                                raise InstallError("CUSTOM_REGISTRATION", "An owned hook registration has customized event or policy metadata")
                            selected.append(handler)
                        elif any(str(home / "hooks") in w for w in expanded):
                            # Unrelated handlers stay, but shared support cannot be
                            # retired while their dependency closure is unknown.
                            if self.moves:
                                raise InstallError("SHARED_RUNTIME", "Unrelated hooks still use this runtime directory")
                    if selected:
                        if len(selected) != len(entry.get("hooks", [])):
                            raise InstallError("CUSTOM_REGISTRATION", "Mixed owned and unrelated hook registration")
                        changed = True
                    else:
                        retained.append(entry)
                value["hooks"][event] = retained
            if changed:
                self.settings, self.before = settings, before
                self.after = (json.dumps(value, indent=2) + "\n").encode()
        if check_quiescence and (self.moves or self.settings or self.metadata):
            self.quiet()
        return bool(self.moves or self.settings or self.metadata)

    def journal(self, status):
        value = {"version": 1, "status": status, "plugin": "skills@nebius-ps-services",
                 "agent": self.native.agent, "home": str(self.native.home),
                 "source_digest": self.source_digest,
                 "moves": [{"path": str(p), "sha256": h, "backup": str(i)} for i, (p, h) in enumerate(self.moves)],
                 "settings": str(self.settings) if self.settings else None,
                 "before": digest(self.before) if self.before is not None else None,
                 "after": digest(self.after) if self.after is not None else None,
                 "settings_mode": getattr(self, "settings_mode", None),
                 "metadata": [{"path": str(p), "before": digest(b), "after": digest(a), "mode": mode}
                              for p, b, a, mode in self.metadata]}
        path = self.backup / "journal.json"
        atomic(path, (json.dumps(value, indent=2) + "\n").encode(), regular(path) if path.exists() else None)

    def apply(self):
        if not self.moves and not self.settings and not self.metadata:
            return
        self.quiet()
        self.source_digest = fingerprint(self.package)
        base = self.native.home / "plugins/install-plugins/backups"
        safe_directory(base)
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.backup = base / uuid.uuid4().hex
        self.backup.mkdir(mode=0o700)
        if self.before is not None:
            self.settings_mode = self.settings.stat().st_mode & 0o777
            atomic(self.backup / "settings.before", self.before, None)
            atomic(self.backup / "settings.after", self.after, None)
        for i, (_, before, after, _) in enumerate(self.metadata):
            atomic(self.backup / f"metadata-{i}.before", before, None)
            atomic(self.backup / f"metadata-{i}.after", after, None)
        self.journal("prepared")
        for path, expected in self.moves:
            observed = fingerprint(path) if path.is_dir() else digest(regular(path))
            if observed != expected:
                raise InstallError("PREIMAGE_CHANGED", "Copied runtime changed before migration")
        self.applied = True
        try:
            if self.settings:
                atomic(self.settings, self.after, self.before)
            for index, (path, expected) in enumerate(self.moves):
                observed = fingerprint(path) if path.is_dir() else digest(regular(path))
                if observed != expected:
                    raise InstallError("PREIMAGE_CHANGED", "Copied runtime changed during migration")
                path.rename(self.backup / str(index))
            for path, before, after, _ in self.metadata:
                atomic(path, after, before)
            self.journal("awaiting-native-install")
        except BaseException:
            self.rollback()
            raise

    def rollback(self):
        if not self.applied:
            return
        for index, (path, expected) in enumerate(self.moves):
            backup = self.backup / str(index)
            if backup.exists():
                observed = fingerprint(backup) if backup.is_dir() else digest(regular(backup))
                if path.exists() or path.is_symlink() or observed != expected:
                    raise InstallError("RECOVERY_REQUIRED", "Migration preimages changed; retained backups need reconciliation")
            elif not path.exists() or (fingerprint(path) if path.is_dir() else digest(regular(path))) != expected:
                raise InstallError("RECOVERY_REQUIRED", "A migration preimage is missing or changed")
        if self.settings and regular(self.settings) not in (self.before, self.after):
            raise InstallError("RECOVERY_REQUIRED", "Settings changed after migration; retained backup was not overwritten")
        for path, before, after, _ in self.metadata:
            if regular(path) not in (before, after):
                raise InstallError("RECOVERY_REQUIRED", "Provenance changed after migration; backup retained")
        for index, (path, _) in reversed(list(enumerate(self.moves))):
            backup = self.backup / str(index)
            if backup.exists():
                restore_absent(backup, path)
        if self.settings and regular(self.settings) == self.after:
            atomic(self.settings, self.before, self.after)
            self.settings.chmod(self.settings_mode)
        for path, before, after, mode in self.metadata:
            if regular(path) == after:
                atomic(path, before, after)
                path.chmod(mode)
        self.journal("rolled-back")
        self.applied = False

    def finish(self):
        if self.backup:
            self.journal("complete")


def pending_journal(path):
    """Reject malformed recovery inputs before checking or moving any preimage."""
    data = read_json(path)
    error = InstallError("RECOVERY_REQUIRED", "Migration journal is incomplete or invalid; preserve backups")
    if not isinstance(data, dict):
        raise error
    if data.get("status") in ("complete", "rolled-back"):
        return None
    if (data.get("status") not in ("prepared", "awaiting-native-install")
            or not isinstance(data.get("source_digest"), str)
            or not isinstance(data.get("moves"), list) or not isinstance(data.get("metadata"), list)
            or "settings" not in data):
        raise error

    def valid_mode(mode):
        return type(mode) is int and 0 <= mode <= 0o777

    def strings(row, *keys):
        return isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k] for k in keys)

    if (any(not strings(row, "path", "sha256", "backup") for row in data["moves"])
            or any(not strings(row, "path", "before", "after") or not valid_mode(row.get("mode"))
                   for row in data["metadata"])
            or data["settings"] is not None and (not strings(data, "settings", "before", "after")
                                                 or not valid_mode(data.get("settings_mode")))):
        raise error
    return data


def recover_pending(native):
    """Restore interrupted preimages only after proving native absence and quiescence.

    A present native package requires explicit reconciliation. Never infer that
    a timed-out native writer finished, nor remove a package to make recovery pass.
    """
    base = native.home / "plugins/install-plugins/backups"
    safe_directory(base)
    skills = (Path(native.env.get("HOME", str(Path.home()))) / ".agents/skills"
              if native.agent == "codex" else native.home / "skills")
    for journal in sorted(base.glob("*/journal.json")):
        data = pending_journal(journal)
        if data is None:
            continue
        if (data.get("version") != 1 or data.get("agent") != native.agent
                or data.get("home") != str(native.home) or data.get("plugin") != "skills@nebius-ps-services"):
            raise InstallError("RECOVERY_REQUIRED", "Migration journal identity cannot be verified")
        if any(row["id"] == data["plugin"] for row in native.installed("nebius-ps-services")):
            raise InstallError("RECOVERY_REQUIRED", "Interrupted migration has a native installation; reconcile it before retrying")
        transaction = Migration(native, None)
        transaction.backup = journal.parent
        transaction.source_digest = data["source_digest"]
        for i, row in enumerate(data["moves"]):
            path = Path(row["path"])
            if (not path.is_absolute() or ".." in path.parts
                    or row["backup"] != str(i)
                    or not (path.parent == skills or path.is_relative_to(native.home / "hooks"))):
                raise InstallError("RECOVERY_REQUIRED", "Migration journal contains an invalid target")
            safe_directory(path.parent)
            transaction.moves.append((path, row["sha256"]))
        if data["settings"]:
            path = native.home / ("hooks.json" if native.agent == "codex" else "settings.json")
            if data["settings"] != str(path):
                raise InstallError("RECOVERY_REQUIRED", "Migration settings target differs from this host")
            transaction.settings = path
            transaction.settings_mode = data["settings_mode"]
            transaction.before = regular(journal.parent / "settings.before")
            transaction.after = regular(journal.parent / "settings.after")
            if digest(transaction.before) != data["before"] or digest(transaction.after) != data["after"]:
                raise InstallError("RECOVERY_REQUIRED", "Migration settings backup changed")
        for i, row in enumerate(data["metadata"]):
            path = Path(row["path"])
            if not (path == native.home / ".install-hooks-state/hook-files.tsv"
                    or path.parent == skills / ".install-skills-state"):
                raise InstallError("RECOVERY_REQUIRED", "Migration provenance target is invalid")
            before = regular(journal.parent / f"metadata-{i}.before")
            after = regular(journal.parent / f"metadata-{i}.after")
            if digest(before) != row["before"] or digest(after) != row["after"]:
                raise InstallError("RECOVERY_REQUIRED", "Migration provenance backup changed")
            transaction.metadata.append((path, before, after, row["mode"]))
        transaction.quiet()
        transaction.applied = True
        transaction.rollback()
