#!/usr/bin/env python3
"""Private Implement CLI and native Codex advisory lifecycle hook."""
from __future__ import annotations

import sys
import json

# BEGIN shared runtime bootstrap
def _load_skill_support(group, anchor_file, declared_path, *, source_only=False):
    import hashlib as _hashlib
    import os as _os
    from pathlib import Path as _Path
    import stat as _stat
    import sys as _sys
    from types import ModuleType as _ModuleType

    def read_source(path):
        path = _Path(_os.path.abspath(path))
        for part in (*reversed(path.parents), path):
            metadata = part.lstat()
            if _stat.S_ISLNK(metadata.st_mode):
                if metadata.st_uid != 0 or part == path:
                    raise ImportError("shared runtime path contains an unsafe symlink")
                metadata = part.stat()
            if part != path:
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if (not _stat.S_ISDIR(metadata.st_mode) or metadata.st_uid not in {0, _os.getuid()}
                        or metadata.st_mode & 0o022 and not sticky):
                    raise ImportError("unsafe shared runtime ancestry")
        path = path.resolve(strict=True)
        descriptor = _os.open(path.anchor, _os.O_RDONLY | _os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                child = _os.open(part, _os.O_RDONLY | _os.O_DIRECTORY | _os.O_NOFOLLOW, dir_fd=descriptor)
                _os.close(descriptor)
                descriptor = child
                metadata = _os.fstat(descriptor)
                sticky = metadata.st_uid == 0 and metadata.st_mode & _stat.S_ISVTX
                if metadata.st_uid not in {0, _os.getuid()} or metadata.st_mode & 0o022 and not sticky:
                    raise ImportError("unsafe shared runtime ancestry")
            child = _os.open(path.name, _os.O_RDONLY | _os.O_NOFOLLOW | _os.O_NONBLOCK, dir_fd=descriptor)
            try:
                before = _os.fstat(child)
                if (not _stat.S_ISREG(before.st_mode) or before.st_uid != _os.getuid()
                        or before.st_mode & 0o022 or before.st_nlink != 1 or before.st_size > 1048576):
                    raise ImportError("unsafe shared runtime source")
                data = bytearray()
                while chunk := _os.read(child, min(65536, 1048577 - len(data))):
                    data.extend(chunk)
                    if len(data) > 1048576:
                        raise ImportError("shared runtime source exceeds size limit")
                after = _os.fstat(child)
                bound = _os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
                def identity(value):
                    return (value.st_dev, value.st_ino, value.st_mode, value.st_uid,
                            value.st_nlink, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
                if identity(before) != identity(after) or identity(after) != identity(bound):
                    raise ImportError("shared runtime source changed while reading")
                return bytes(data), identity(after)
            finally:
                _os.close(child)
        finally:
            _os.close(descriptor)

    anchor = _Path(_os.path.abspath(anchor_file))
    declared_paths = (declared_path,) if isinstance(declared_path, str) else declared_path
    candidates = []
    for declared in declared_paths:
        relative = _Path(declared)
        if tuple(anchor.parts[-len(relative.parts):]) == relative.parts:
            catalog = anchor.parents[len(relative.parts) - 1]
            candidates.append(("catalog", catalog, catalog / "global-context-management/scripts"))
    if not source_only:
        flat = anchor.parent.parent if anchor.parent.name == "lib" else anchor.parent
        candidates.append(("flat", flat, flat))
        agent = "codex" if _os.environ.get("CODEX_THREAD_ID") else _os.environ.get("SKILLS_AGENT", "codex")
        if agent not in {"codex", "claude"}:
            raise ImportError("SKILLS_AGENT must be codex or claude")
        key, default = ("CODEX_HOME", ".codex") if agent == "codex" else ("CLAUDE_CONFIG_DIR", ".claude")
        home = _Path(_os.environ.get(key, str(_Path.home() / default))).expanduser()
        if not home.is_absolute():
            raise ImportError("shared runtime home must be absolute")
        candidates.append(("flat", home / "hooks", home / "hooks"))
    for kind, root, support in candidates:
        loader_path = support / "trusted_runtime.py"
        if not loader_path.exists() and not loader_path.is_symlink():
            if ((kind == "catalog" and (support.exists() or support.is_symlink()))
                    or any((support / name).exists() or (support / name).is_symlink()
                           for name in ("agent_runtime.py", "hook_runtime.py", "task_state_permissions.py"))):
                raise ImportError("incomplete shared runtime bundle; reinstall current support")
            continue
        data, identity = read_source(loader_path)
        digest = _hashlib.sha256(data).hexdigest()
        cache_name = "_skills_trusted_runtime"
        loader = _sys.modules.get(cache_name)
        provenance = (str(loader_path), identity, digest)
        if cache_name in _sys.modules:
            if (type(loader) is not _ModuleType or getattr(loader, "_bootstrap_provenance", None) != provenance):
                raise ImportError("conflicting shared runtime loader")
        else:
            loader = _ModuleType(cache_name)
            loader.__file__ = str(loader_path)
            exec(compile(data, str(loader_path), "exec"), loader.__dict__)
            loader._bootstrap_provenance = provenance
            loader._read_source = read_source
            _sys.modules[cache_name] = loader
        return loader.load_support(group, anchor=(kind, root), source_only=source_only)
    raise ImportError("Shared skill runtime unavailable; install the complete current skill support")
# END shared runtime bootstrap


def native_stop():
    from pathlib import Path

    anchor = "implement/assets/hooks/implement_dispatch_heartbeat.py"
    projector = _load_skill_support("projector", __file__, anchor, source_only=True)
    runtime = projector["agent_runtime"]
    root = runtime.validate_plugin_root(Path(__file__).resolve().parents[3], "codex")
    directory = projector["hook_runtime"].plugin_runtime(root, "codex", "stop_lifecycle_arbiter.py")
    arbiter = _load_skill_support("stop-arbiter", __file__, anchor, source_only=True)["stop_lifecycle_arbiter"]
    raw = sys.stdin.buffer.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("native Stop input exceeds limit")
    payload = runtime.normalize_payload(json.loads(raw), "codex")
    if payload.get("hook_event_name") != "Stop":
        raise ValueError("native Stop event required")
    decision, settle = {}, None
    try:
        owner = _load_skill_support("implement-heartbeat", __file__, anchor, source_only=True)["implement_heartbeat_state"]
        store = owner.arbiter_store(__file__, payload)
        if store is not None:
            observation, decision = store.stop_review(continued=payload.get("stop_hook_active") is True)
            if observation is not None:
                def settle(outcome):
                    try:
                        return store.finish_stop(observation, outcome, local_terminal=outcome is decision)
                    except (ValueError, OSError):
                        warning = "Implement Stop finalization is unconfirmed. Reconcile the saved state on resumption."
                        if outcome.get("continue") is False:
                            return {**outcome, "systemMessage": " ".join(filter(None, (outcome.get("systemMessage"), warning)))}
                        return {"continue": False, "stopReason": warning}
    except (ImportError, ValueError, OSError):
        decision = {"continue": False, "stopReason": "Implement Stop state is unavailable. Preserve work for reconciliation."}
    print(json.dumps(arbiter.evaluate(payload, directory, implement_decision=decision, settle=settle)))
    return 0


def main():
    try:
        if sys.argv[1:] == ["--native-stop"]:
            return native_stop()
        support = _load_skill_support(
            "implement-heartbeat", __file__,
            "implement/assets/hooks/implement_dispatch_heartbeat.py",
        )
        runtime = support["implement_heartbeat_state"]
        return runtime.run_cli(sys.argv[1:], __file__) if len(sys.argv) > 1 else runtime.run_hook(__file__)
    except (ImportError, OSError, ValueError):
        if sys.argv[1:] == ["--native-stop"]:
            print(json.dumps({"continue": False, "stopReason": "The native Stop arbiter is unavailable. Review installation."}))
            return 0
        if len(sys.argv) > 1:
            print("Implement heartbeat unavailable; reconcile installed runtime and identity.", file=sys.stderr)
            return 1
        print(json.dumps({"systemMessage": "Implement heartbeat runtime unavailable; lifecycle invalidation is unconfirmed."}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
