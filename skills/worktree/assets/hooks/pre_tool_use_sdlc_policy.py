#!/usr/bin/env python3
"""Shared Worktree PreToolUse guard for commit records and workflow policy."""

from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import sys
from typing import Any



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
_load_skill_support('sdlc-hook-state', __file__, 'worktree/assets/hooks/pre_tool_use_sdlc_policy.py')

from lib.sdlc_policy import (  # noqa: E402 — verified bootstrap precedes runtime imports
    allow,
    checkpoint_write_targets,
    secret_finding,
    dangerous_shell_reason,
    deny,
    extract_apply_patch_targets,
    extract_obvious_command_paths,
    extract_mcp_paths,
    git_policy_reason,
    local_shell_effect_projection,
    local_shell_words,
    mcp_policy_reason,
    spec_warning_or_denial,
    validate_write_targets,
)
from lib.local_workflow_context import (  # noqa: E402 — verified bootstrap precedes runtime imports
    LocalContext,
    LocalContextError,
    lookup as local_context,
    review_read_path,
    write_target_reason,
)
from lib.sdlc_state import (  # noqa: E402 — verified bootstrap precedes runtime imports
    append_jsonl,
    load_active_state,
    now_iso,
    resolve_path,
)


WRITE_COMMANDS = {"rm", "mv", "cp", "rsync", "chmod", "chown", "mkdir", "touch", "tee"}


def _tool_text(tool_input: Any) -> str:
    if isinstance(tool_input, dict):
        command = tool_input.get("command")
        if isinstance(command, str):
            return command
    try:
        return json.dumps(tool_input, sort_keys=True)
    except TypeError:
        return str(tool_input)


def _command_starts_with_write(command: str) -> bool:
    first = command.strip().split(maxsplit=1)[0] if command.strip() else ""
    return first in WRITE_COMMANDS or ">" in command or ">>" in command


def _log_event(
    payload: dict[str, Any], decision: dict[str, Any], reason: str | None, active,
    screening: dict[str, Any] | None = None,
) -> None:
    cwd = payload.get("cwd") or "."
    if active is None:
        return
    event = {
        "event": "PreToolUse",
        "tool_name": payload.get("tool_name"),
        "tool_use_id": payload.get("tool_use_id"),
        "turn_id": payload.get("turn_id"),
        "cwd": cwd,
        "decision": "deny" if reason else ("context" if decision else "allow"),
        "reason": reason,
        "project_id": active.project_id,
        "run_id": active.run_id,
        "created_at": now_iso(),
    }
    if screening is not None:
        event["screening"] = screening
    append_jsonl(active.history_dir / "hook-events.jsonl", event)


def _deny(payload: dict[str, Any], reason: str, *, active,
          screening: dict[str, Any] | None = None) -> dict[str, Any]:
    decision = deny(reason)
    _log_event(payload, decision, reason, active, screening)
    return decision


def _allow(
    payload: dict[str, Any], decision: dict[str, Any] | None = None, *, active
) -> dict[str, Any]:
    result = decision if decision is not None else allow()
    _log_event(payload, result, None, active)
    return result


def _literal_branch_queries(command, tokens):
    # shlex drops quotes and escapes. A quoted ";" is an argument, not
    # the boundary of a read. Require a literal command for each query.
    queries = re.findall(
        r"(?:^|;|&&|\|\|?)[ \t]*git[ \t]+branch[ \t]+--show-current[ \t]*(?=$|;|&&|\|\|?)",
        command, re.MULTILINE,
    )
    return len(queries) == tokens.count("--show-current") == command.count("--show-current")


def _literal_worktree_lists(command, tokens):
    # Keep quoted or escaped punctuation from becoming a command boundary.
    unquoted = re.sub(r"'[^']*'|\"(?:[^\"\\]|\\[\s\S])*\"|`(?:[^`\\]|\\[\s\S])*`|\\[\s\S]", "\0", command)
    queries = re.findall(
        r"(?:^|;|&&|\|\|?)[ \t]*git[ \t]+worktree[ \t]+list"
        r"(?:[ \t]+(?:-v|--porcelain(?:[ \t]+-z)?))?[ \t]*(?=$|;|&&|\|\|?)",
        unquoted, re.MULTILINE,
    )
    return len(queries) == sum(tokens[index:index + 3] == ["git", "worktree", "list"] for index in range(len(tokens)))


def _local_shell_reason(
    context: LocalContext, command: str, cwd: Path, *, primary_lead: bool = False,
) -> str | None:
    """Retain literal shell guards without invoking a legacy workflow/Git owner."""
    danger = dangerous_shell_reason(command)
    if danger:
        return danger
    try:
        effects = local_shell_effect_projection(command)
        tokens, python_literals = local_shell_words(effects)
    except ValueError:
        return "Local workflow shell input must be unambiguous."
    git_reads = {"--version", "--exec-path", "status", "diff", "log", "show", "ls-files", "ls-tree", "rev-parse", "grep", "blame", "check-ignore", "help"}
    literal_branches = "--show-current" in tokens and _literal_branch_queries(effects, tokens)
    literal_worktrees = "worktree" in tokens and _literal_worktree_lists(effects, tokens)
    separators = {";", "\n", "&&", "||", "|"}
    for index, token in enumerate(tokens):
        if Path(token).name == "git":
            tail = tokens[index + 1:]
            while tail:
                if tail[0] in {"-C", "-c", "--git-dir", "--work-tree"}:
                    if len(tail) < 2:
                        return "Local workflow Git options require explicit arguments."
                    tail = tail[2:]
                elif tail[0] in {"--no-pager", "--no-optional-locks"}:
                    tail = tail[1:]
                else:
                    break
            if tail and (tail[0] in {",", "(", ")", "]"}
                         or (index != 0 and re.fullmatch(
                             r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(tokens[0]).name))):
                return ("Ambiguous inline Git reference; use a direct literal inspection command. "
                        "For executable discovery use /usr/bin/which git, then a separate "
                        "git --exec-path query; capture each tool result.")
            if tail and tail[0] == "--exec-path" and len(tail) > 1 and tail[1] not in {
                    ";", "\n", "&&", "||", "|", "&"}:
                return "Git --exec-path inspection takes no path assignment or subcommand."
            if tail[:2] == ["branch", "--show-current"]:
                # Only the entire direct query is a read. Keep scanning the
                # original tokens for other commands and write destinations.
                if (not literal_branches or token != "git" or index in python_literals
                        or (index and tokens[index - 1] not in separators)
                        or tokens[index + 1:index + 3] != tail[:2]
                        or (len(tail) > 2 and tail[2] not in separators)):
                    return "Git branch inspection requires the exact git branch --show-current query."
                continue
            if tail[:2] == ["worktree", "list"] and literal_worktrees:
                end = next((offset for offset, word in enumerate(tail) if word in separators), len(tail))
                if (token == "git" and index not in python_literals and (not index or tokens[index - 1] in separators)
                        and tokens[index + 1:index + 1 + end] == tail[:end]
                        and tail[2:end] in ([], ["-v"], ["--porcelain"], ["--porcelain", "-z"])):
                    continue
            if tail and tail[0] not in git_reads:
                if not primary_lead:
                    return "Local workflow Git mutations and publication belong to the runner."
                # The existing Git guard expects a direct literal invocation.
                # Do not let -C/-c or a wrapper change the repository it checks.
                if index != 0 or token != "git" or tokens[1:] != tail or tail[0].startswith("-"):
                    return "Lead Git mutations require a direct git command in the selected cwd."
                reason = git_policy_reason(command, cwd, None)
                if reason:
                    return reason
        if Path(token).name == "gh" and any(word.lower() in {
            "create", "merge", "approve", "delete", "edit", "run", "dispatch", "upload", "clone", "fork", "post", "put", "patch"
        } for word in tokens[index + 1:]):
            if not primary_lead:
                return "Local workflow context does not authorize remote publication."
            if index != 0 or token != "gh":
                return "Lead remote publication requires a direct gh command in the selected cwd."
            reason = git_policy_reason(command, cwd, None)
            if reason:
                return reason
    if context.role in {"worker", "resolver"} and re.search(
        r"\b(?:workflow_intake|workflow_dispatch|workflow_local)\.py\b|"
        r"\bwrite_(?:text|bytes)\s*\(|\b(?:remove|unlink|rmdir|rename|replace|chmod|chown)\s*\(|"
        r"\bopen\s*\([^\n]*?,\s*['\"][wax]", effects
    ):
        return "Local workers must use scoped file tools for explicit mutations, not workflow owners or inline writers."
    targets = []
    for index, token in enumerate(tokens[:-1]):
        if index not in python_literals and ">" in token and set(token) <= set("<>&"):
            destination = tokens[index + 1]
            if "&" in token and destination.isdigit():
                continue
            if destination != "/dev/null":
                targets.append(destination)
    segments: list[list[str]] = [[]]
    for index, token in enumerate(tokens):
        if index not in python_literals and token in {";", "&&", "||", "|", "\n"}:
            segments.append([])
        else:
            segments[-1].append(token)
    for segment in segments:
        while segment and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", segment[0]) or segment[0] in {"command", "env"}):
            segment = segment[1:]
        if not segment:
            continue
        executable = Path(segment[0]).name
        if executable == "sudo":
            return "Blocked: privileged execution is outside the hook policy."
        if executable == "cd" and context.role in {"worker", "resolver"}:
            if len([part for part in segments if part]) != 1 or targets:
                return "Local worker compound directory changes cannot grant write scope."
            if len(segment) != 2 or not resolve_path(segment[1], cwd).is_relative_to(context.task_root):
                return "Local worker execution must stay in its assigned checkout."
        if executable in {"sed", "perl"} and any(arg.startswith(("-i", "-pi")) for arg in segment[1:]):
            return "Use scoped file tools for inline file mutations."
        if executable not in WRITE_COMMANDS | {"unlink", "rmdir", "truncate"}:
            continue
        operands = [arg for arg in segment[1:] if not arg.startswith("-")]
        if executable in {"chmod", "chown"}:
            operands = operands[1:]
        if executable in {"cp", "rsync"}:
            operands = operands[-1:]
        if not operands or any(arg.startswith("--") and "=" in arg for arg in segment):
            return "Local workflow shell writes require explicit simple destinations."
        targets.extend(operands)
    if targets:
        if any(any(char in target for char in "$`*?[]{}") or target in {"(", ")"} for target in targets):
            return "Dynamic shell write targets cannot grant local task scope."
        return write_target_reason(context, [resolve_path(target, cwd) for target in targets])
    return None


REVIEW_OUTPUT_BYTES = 1024 * 1024
REVIEW_SCAN_BYTES = 16 * 1024 * 1024


def _review_projection(path: Path, first: int, count: int, *, tail: bool = False,
                       scan_budget: int = REVIEW_SCAN_BYTES) -> tuple[int, int]:
    """Measure a bounded line projection without returning or executing file content."""
    directory = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                    or before.st_nlink != 1 or before.st_size > scan_budget):
                raise LocalContextError("review projection requires a bounded regular input")
            selected: deque[int] = deque(maxlen=count)
            scanned = line_number = 0
            while tail or line_number < first + count - 1:
                line = stream.readline(min(REVIEW_OUTPUT_BYTES, scan_budget - scanned) + 1)
                if not line:
                    break
                scanned += len(line)
                line_number += 1
                if scanned > scan_budget or len(line) > REVIEW_OUTPUT_BYTES:
                    raise LocalContextError("review projection exceeds its scan or line bound")
                if tail or line_number >= first:
                    selected.append(len(line))
            after = os.fstat(stream.fileno())
            bound = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            def identity(info):
                return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
                        info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if identity(before) != identity(after) or identity(after) != identity(bound):
                raise LocalContextError("review projection input changed during observation")
            # Reserve bounded per-line decoration for native Read line numbers.
            # sed and native Read may scan beyond the printed range. Charge the
            # entire stable file even when this observation stops at its prefix.
            return sum(selected) + 32 * len(selected), before.st_size
    finally:
        os.close(directory)


def _local_review_shell_reason(context: LocalContext, command: str, cwd: Path) -> str | None:
    """Small literal inspection grammar; no interpreters, checks, or shell composition."""
    denied = "Local review permits only bounded literal file inspection commands."
    if len(command) > 8192 or any(char in command for char in "$`;|&<>()\n\r\0"):
        return denied
    try:
        words = shlex.split(command)
    except ValueError:
        return denied
    if words == ["pwd"]:
        return None
    if not words:
        return denied
    executable, arguments = words[0], words[1:]
    directories = False
    projection = None
    if executable == "cat":
        paths = arguments[1:] if arguments[:1] == ["--"] else arguments
    elif executable in {"head", "tail"}:
        count = 10
        if arguments[:1] == ["-n"]:
            if len(arguments) < 3 or not re.fullmatch(r"[1-9][0-9]{0,2}", arguments[1]) or int(arguments[1]) > 200:
                return denied
            count = int(arguments[1])
            arguments = arguments[2:]
        paths = arguments[1:] if arguments[:1] == ["--"] else arguments
        projection = (1, count, executable == "tail")
    elif executable == "sed" or (executable == "/usr/bin/sed" and _heartbeat_literal_inspection(command, words, cwd)):
        if len(arguments) != 3 or arguments[0] != "-n":
            return denied
        match = re.fullmatch(r"([1-9][0-9]{0,5})(?:,([1-9][0-9]{0,5}))?p", arguments[1])
        if not match:
            return denied
        first, last = int(match[1]), int(match[2] or match[1])
        if not first <= last < first + 200:
            return denied
        paths = arguments[2:]
        projection = (first, last - first + 1, False)
    elif executable == "rg":
        flags = {"-n", "--line-number", "-F", "--fixed-strings", "-i", "--ignore-case", "-s", "--case-sensitive", "-w", "--word-regexp", "-x", "--line-regexp"}
        bounded = False
        while arguments and arguments[0].startswith("-"):
            option = arguments.pop(0)
            if option == "--":
                break
            if option in flags:
                continue
            if option == "--files":
                directories = True
                continue
            if option in {"-m", "--max-count"} and arguments:
                count = arguments.pop(0)
                if not re.fullmatch(r"[1-9][0-9]{0,2}", count) or int(count) > 200:
                    return denied
                bounded = True
                continue
            return denied
        if not directories:
            if not bounded or not arguments or len(arguments[0]) > 512:
                return denied
            arguments = arguments[1:]
        paths = arguments
    else:
        return denied
    if not paths or len(paths) > 16:
        return denied
    total = scanned = 0
    for target in paths:
        if target.startswith("-") or any(char in target for char in "*?[]{}"):
            return denied
        try:
            resolved = review_read_path(context, target, cwd, directory=directories)
            if directories and resolved.is_dir():
                continue
            if not resolved.is_file():
                return denied
            if projection is not None:
                first, count, from_end = projection
                size, consumed = _review_projection(resolved, first, count, tail=from_end,
                                                    scan_budget=REVIEW_SCAN_BYTES - scanned)
                scanned += consumed
                total += size + len(os.fsencode(target)) + 32
            else:
                total += resolved.stat().st_size
        except (OSError, LocalContextError):
            return denied
        if total > REVIEW_OUTPUT_BYTES:
            return "Local review size exceeds its bound; use explicit Read offset/limit or a smaller sed/head/tail range."
    return None


def _unresolvable_string_search_patterns(tree):
    """Recognize bounded search positions; resolvable paths are always screened."""
    import ast
    nodes = list(ast.walk(tree))
    stores, shadowed = {}, set()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            stores[node.id] = stores.get(node.id, 0) + 1
        elif isinstance(node, ast.arg):
            shadowed.add(node.arg)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            shadowed.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            shadowed.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            shadowed.update(alias.asname or alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            shadowed.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            shadowed.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            shadowed.add(node.rest)
    strings = {
        node.targets[0].id for node in tree.body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and isinstance(node.targets[0], ast.Name)
        and stores.get(node.targets[0].id) == 1 and node.targets[0].id not in shadowed
        and isinstance(node.value, ast.Constant) and type(node.value.value) is str
    }
    namespace_access = {"eval", "exec", "globals", "locals", "vars", "getattr",
                        "setattr", "__dict__", "__builtins__"}
    if any((isinstance(node, ast.Name) and node.id in namespace_access)
           or (isinstance(node, ast.Attribute) and node.attr in namespace_access)
           or (isinstance(node, ast.ImportFrom)
               and any(alias.name in namespace_access | {"*"} for alias in node.names))
           for node in nodes):
        strings.clear()
    patterns = set()
    for node in nodes:
        if (not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute)
                or len(node.args) != 1 or node.keywords):
            continue
        receiver, pattern = node.func.value, node.args[0]
        if node.func.attr in {"startswith", "endswith"}:
            values = pattern.elts if isinstance(pattern, ast.Tuple) else [pattern]
            if values and all(isinstance(value, ast.Constant) and type(value.value) is str
                              for value in values):
                patterns.update(id(value) for value in values)
            continue
        if node.func.attr != "count":
            continue
        literal_receiver = isinstance(receiver, ast.Constant) and type(receiver.value) is str
        named_receiver = isinstance(receiver, ast.Name) and receiver.id in strings
        if ((literal_receiver or named_receiver) and isinstance(pattern, ast.Constant)
                and type(pattern.value) is str):
            patterns.add(id(pattern))
    return patterns


def _commit_record_write_reason(command, cwd):
    """Protect explicit shell targets; this is not an arbitrary-code sandbox."""
    from agent_runtime import agent_home
    import ast
    try:
        effects = local_shell_effect_projection(command, commit_records=True)
    except ValueError:
        return "Blocked: cat heredoc must be bounded, unambiguous and closed."
    try:
        words = shlex.split(effects)
    except ValueError:
        if effects != command:
            return "Blocked: shell syntax after a literal file write must be unambiguous."
        return None  # The ordinary shell classifier retains ambiguity handling.
    mutation = re.search(r">|\b(?:write_text|write_bytes|unlink|remove|rmdir|rename|replace|chmod|chown)\b|\bopen\s*\([^\n]*,\s*['\"][wax]", effects)
    mutation = mutation or any(Path(word).name in WRITE_COMMANDS | {"unlink", "rmdir", "truncate", "tee"} for word in words)
    if not mutation:
        return None
    try:
        paths = extract_obvious_command_paths(effects, cwd)
    except ValueError:
        paths = []
    for index, word in enumerate(words[:-1]):
        if word == "-c":
            try:
                tree = ast.parse(words[index + 1])
            except (SyntaxError, ValueError):
                continue
            patterns = _unresolvable_string_search_patterns(tree)
            for node in ast.walk(tree):
                if (not isinstance(node, ast.Constant) or not isinstance(node.value, str)
                        or not node.value.startswith(("/", "~", "./", "../"))):
                    continue
                candidate = Path(node.value)
                try:
                    candidate = candidate.expanduser()
                except RuntimeError:
                    if id(node) in patterns:
                        continue
                    raise
                # Receiver inference never exempts a resolvable protected path.
                paths.append(resolve_path(candidate, cwd))
    protected = agent_home() / "commit-transactions"
    if any(path.is_relative_to(protected) or path.resolve().is_relative_to(protected) for path in paths):
        return "Commit control records are writable only by their canonical transaction owner."
    return None


def _checkpoint_invocation_projection(payload, command, cwd):
    """Exclude proven checkpoint data from helper guards, not from safety checks."""
    if not ("implement_dispatch_heartbeat" in command
            or ("implement-" in command and "commit_transaction" in command)):
        return command, ()
    if (any(payload.get(key) for key in ("agent_id", "is_subagent", "subagent_id", "parent_thread_id", "parent_session_id"))
            or str(payload.get("agent_type") or "root").lower() not in {"root", "primary"}
            or str(payload.get("role") or "root").lower() not in {"root", "primary"}):
        return command, ()
    try:
        # Trust the interpreter already running this verified hook, not a PATH
        # name or another executable with a Python-looking basename. /bin/cat
        # is the fixed OS binary; neither command needs shell alias resolution.
        python = Path(sys.executable).resolve(strict=True)
        for executable, owners in ((python, {0, os.getuid()}), (Path("/bin/cat"), {0})):
            info = executable.stat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid not in owners
                    or info.st_mode & 0o022 or not info.st_mode & 0o111):
                return command, ()
        targets = checkpoint_write_targets(command, python_executable=str(python))
    except (OSError, ValueError):
        return command, ()
    if targets is None:
        return command, ()
    from agent_runtime import native_session_id
    if native_session_id() and native_session_id() != payload.get("session_id"):
        return command, ()
    try:
        support = _load_skill_support(
            'global-context', __file__, 'worktree/assets/hooks/pre_tool_use_sdlc_policy.py',
        )
        state = support["global_context_state"]
        # These owner functions derive a path only. Never prepare/create/chmod
        # state from PreToolUse, or take a target from the command as authority.
        expected = state.state_file_for_payload(state.resolve_root(str(cwd)), payload)
        if expected is None or targets != (str(expected),) or expected.resolve() != expected:
            return command, ()
        info = expected.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            return command, ()
        return "checkpoint-data", (expected,)
    except (OSError, ValueError, ImportError):
        return command, ()


def _implement_literal_search(command):
    """Recognize one bounded system grep; quoted names are data, not calls.

    This only excludes a proven inspection from the invocation guard. The
    original command still traverses scope, secret and dangerous-shell checks.
    """
    if len(command) > 8192:
        return False
    match = re.fullmatch(
        r"/usr/bin/grep -n -m ([1-9][0-9]{0,2}) -E '[^'\r\n\0]*' -- '([^'\r\n\0]+)'",
        command,
    )
    if match is None or int(match[1]) > 200:
        return False
    try:
        executable = Path("/usr/bin/grep").resolve(strict=True)
        info = executable.stat()
        target = Path(match[2])
        source = target.lstat()
        return (
            stat.S_ISREG(info.st_mode) and info.st_uid == 0
            and not info.st_mode & 0o022 and bool(info.st_mode & 0o111)
            and target.is_absolute() and target.resolve(strict=True) == target
            and stat.S_ISREG(source.st_mode) and source.st_size <= 1024 * 1024
        )
    except (OSError, ValueError):
        return False


def _source_reader(name):
    """Require system readers or a toolchain ripgrep, never a project wrapper."""
    from agent_runtime import agent_home

    located = shutil.which(name)
    if not located or not Path(located).is_absolute():
        return False
    path = Path(located)
    resolved = path.resolve(strict=True)
    if name == "rg":
        releases = agent_home() / "packages/app-server-daemon/releases"
        system = path.parent in {Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt/homebrew/bin")}
        bundled = path.parent.name == "codex-path" and path.parent.parent.parent == releases
        if os.environ.get("RIPGREP_CONFIG_PATH") or not (system or bundled):
            return False
        # Homebrew links bin/rg to Cellar/ripgrep/<version>/bin/rg.
        cellar = path.parent.parent / "Cellar/ripgrep"
        if resolved != path and not (system and resolved.parts[-2:] == ("bin", "rg")
                                     and resolved.parent.parent.parent == cellar):
            return False
    elif resolved != Path("/bin/ls" if name == "ls" else "/usr/bin/" + name).resolve(strict=True):
        return False
    info = resolved.stat()
    return (stat.S_ISREG(info.st_mode) and info.st_uid in ({0, os.getuid()} if name == "rg" else {0})
            and not info.st_mode & 0o022 and bool(info.st_mode & 0o111))


def _source_operands(value, bindings, cwd):
    """Expand only quoted, locally bound path prefixes and one filename list."""
    prefix = re.match(r'"\$([A-Z])(/[A-Za-z0-9_./@+-]+)?"', value)
    if prefix:
        base = bindings.get(prefix[1])
        if base is None:
            return ()
        value = base + (prefix[2] or "") + value[prefix.end():]
    elif len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
        if "{" in value:
            return ()
        value = value[1:-1]
    match = re.fullmatch(
        r"([A-Za-z0-9_./@+][A-Za-z0-9_./@+-]*)(?:\{(\w+(?:,\w+){1,7})\}([A-Za-z0-9_.-]*))?",
        value, re.ASCII,
    )
    if not match:
        return ()
    if not match[2]:
        return (cwd / value,)
    return tuple(cwd / (match[1] + item + match[3]) for item in match[2].split(","))


def _implement_source_search(command, cwd):
    """Recognize a complete read batch. Never evaluate shell input or run rg."""
    if len(command) > 8192 or any(c in command for c in "\r\n\0"):
        return False
    # Quoted sed ranges and search alternatives can contain separators.
    parts = re.findall(r"(?:[^;']|'[^']*')+", command)
    if len(parts) > 16 or ";".join(parts) != command:
        return False
    bindings = {}
    readers = set()
    try:
        for part in parts:
            part = part.strip(" \t")
            assignment = re.fullmatch(r"([A-Z])=(?:\$([A-Z]))?(/[A-Za-z0-9_./@+-]+)", part)
            if assignment:
                if readers or assignment[1] in bindings:
                    return False
                base = bindings[assignment[2]] if assignment[2] else ""
                bindings[assignment[1]] = base + assignment[3]
                continue
            reader = re.fullmatch(
                r"(rg -n(?: '(?!-)[^']{1,1024}'|(?: -e '[^']{1,1024}'){1,8})(?: --)?"
                r"|sed -n '(?:[0-9]{1,6},)?[0-9]{1,6}p"
                r"(?:;(?:[0-9]{1,6},)?[0-9]{1,6}p)*'|head -[1-9][0-9]{0,2}|wc -l|ls -l) (.+)",
                part,
            )
            if not reader:
                return False
            name = reader[1].split(" ", 1)[0]
            if name not in readers and not _source_reader(name):
                return False
            readers.add(name)
            if name == "rg":
                paths = []
                for operand in reader[2].split():
                    matched = _source_operands(operand, bindings, cwd)
                    if not matched or len(paths) + len(matched) > 8:
                        return False
                    paths.extend(matched)
                if not paths:
                    return False
                for path in paths:
                    info = path.lstat()
                    if (not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024
                            or path.resolve(strict=True) != path):
                        return False
            elif not _source_operands(reader[2], bindings, cwd):
                return False
        return "rg" in readers
    except (KeyError, OSError, RuntimeError, ValueError):
        return False


_AMBIGUOUS_IMPLEMENT_COMMAND = (
    "Implement could not verify a direct transaction or a supported source read. "
    "This tool call was denied before execution."
)


def _implement_command_reason(payload, command, cwd):
    """Classify only the private native Implement commit facade, not arbitrary Python."""
    if "implement-" not in command or "commit_transaction" not in command:
        return None
    if _implement_literal_search(command) or _implement_source_search(command, cwd):
        return None
    from agent_runtime import installed_skills_dir, native_session_id
    try:
        words = shlex.split(command)
    except ValueError:
        return _AMBIGUOUS_IMPLEMENT_COMMAND
    try:
        expected = installed_skills_dir() / "commit/scripts/commit_transaction.py"
    except (OSError, ValueError, KeyError, TypeError):
        return "Use the complete canonical installed Implement commit owner directly."
    if (payload.get("is_subagent") or str(payload.get("agent_type") or "root").lower() not in {"root", "primary"}):
        return "Only the native primary lead may invoke a direct Implement transaction."
    if any(token in command for token in (";", "|", "&", "\n", "`", "$", ">", "<")):
        return _AMBIGUOUS_IMPLEMENT_COMMAND
    if len(words) > 1 and words[1] == "-B":
        words = [words[0], *words[2:]]
    actions = {"implement-" + name for name in ("begin", "allocate", "resume", "register", "merge", "prepare", "execute", "discover", "status", "close", "baseline", "deliver", "retire", "release", "restart", "relocate", "restore-branch", "recover-paused-queue")}
    if (len(words) < 3 or re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(words[0]).name) is None
            or words[1] != str(expected) or words[2] not in actions or not expected.is_file()
            or expected.is_symlink() or not (expected.parent / "implement_local.py").is_file()):
        return "Use the complete canonical installed Implement commit owner directly."
    def option(name):
        if words.count(name) != 1 or words.index(name) + 1 >= len(words):
            return None
        return words[words.index(name) + 1]
    origin = option("--origin-root")
    session = option("--session-id")
    if not session or session != payload.get("session_id"):
        if not session:
            return ("Implement could not identify a unique session selector for this transaction call. "
                    "Help requests are checked too.")
        return "Implement transaction session must match the native hook payload."
    # Native hook identity comes from stdin; CLI identity comes from its own
    # execution environment. Codex hook processes need not inherit the CLI env.
    if native_session_id() and session != native_session_id():
        return "Implement transaction session differs from the native hook environment."
    if (not origin or not Path(origin).is_absolute()
            or not cwd.is_relative_to(Path(origin)) or Path(origin).resolve() != Path(origin)):
        return "Implement transaction origin must match the native caller checkout."
    return None


def _heartbeat_literal_inspection(command, words, cwd=None):
    """Exclude bounded literal reads from invocation checks, never scope checks.

    Quoted search patterns are data. Shell composition, expansion, executable
    options and PATH scripts are not inspections, even when they contain a
    protected helper name.
    """
    if (not words or words[0] not in {"/bin/cat", "/usr/bin/sed", "/usr/bin/grep", "/usr/bin/shasum"}
            or len(command.encode("utf-8")) > 8192):
        return False
    quote = None
    escaped = False
    for char in command:
        if char in "\n\r\0":
            return False
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
        elif char == quote:
            quote = None
        elif char in "\"'" and quote is None:
            quote = char
        elif quote != "'" and char in "$`":
            return False
        elif quote is None and char in ";|&<>()*?[]{}~":
            return False
    if quote or escaped:
        return False
    name = Path(words[0]).name
    arguments = list(words[1:])
    if name == "sed":
        if len(arguments) != 3 or arguments[0] != "-n":
            return False
        match = re.fullmatch(r"([1-9][0-9]{0,5})(?:,([1-9][0-9]{0,5}))?p", arguments[1])
        if match is None or not int(match[1]) <= int(match[2] or match[1]) < int(match[1]) + 200:
            return False
        paths = arguments[2:]
    elif name == "cat":
        paths = arguments[1:] if arguments[:1] == ["--"] else arguments
    elif name == "shasum":
        if arguments[:3] != ["-a", "256", "--"]:
            return False
        paths = arguments[3:]
    elif words[0] == "/usr/bin/grep":
        flags = {"-n", "--line-number", "-F", "--fixed-strings", "-i", "--ignore-case",
                 "-E", "--extended-regexp", "-w", "--word-regexp", "-x", "--line-regexp"}
        while arguments and arguments[0].startswith("-"):
            option = arguments.pop(0)
            if option == "--":
                break
            if option not in flags:
                return False
        if len(arguments) < 2 or len(arguments[0]) > 1024:
            return False
        paths = arguments[1:]
    else:
        return False
    if not 1 <= len(paths) <= 8 or any(path.startswith("-") for path in paths):
        return False
    try:
        expected = Path(words[0]).resolve(strict=True)
        info = expected.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022 or not info.st_mode & 0o111):
            return False
        system = Path({"cat": "/bin/cat", "sed": "/usr/bin/sed", "grep": "/usr/bin/grep",
                       "shasum": "/usr/bin/shasum"}[name]).resolve(strict=True)
        if expected != system or info.st_uid != 0:
            return False
        total = 0
        for spelling in paths:
            path = Path(spelling)
            if not path.is_absolute():
                path = (cwd or Path.cwd()) / path
            source = path.lstat()
            if not stat.S_ISREG(source.st_mode) or source.st_size > 2 * 1024 * 1024:
                return False
            total += source.st_size
        return total <= 8 * 1024 * 1024
    except (OSError, ValueError):
        return False


def _heartbeat_source_removal(payload, command, words, cwd):
    """Classify exact source-file operands after the native-primary guard.

    This proves no helper invocation, not cleanup authority or preservation.
    The original command must still traverse every downstream mutation guard.
    """
    if (not 3 <= len(words) <= 18 or words[0] != "/bin/rm" or words[1] != "--"
            or len(command.encode("utf-8")) > 65536
            or any(char in command for char in "$`;|&<>()\n\r\0")
            or len(set(words[2:])) != len(words[2:])):
        return False
    from agent_runtime import agent_home, agent_name, installed_skills_dir, native_session_id
    from lib.sdlc_state import git_common_dir, resolve_project_root, run_git
    session = payload.get("session_id")
    if (not isinstance(session, str) or re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session) is None
            or session in {".", ".."} or (native_session_id() and native_session_id() != session)
            or not isinstance(payload.get("cwd"), str) or not Path(payload["cwd"]).is_absolute()):
        return False
    try:
        expected = Path("/bin/rm").resolve(strict=True)
        info = expected.stat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or info.st_mode & 0o022 or not info.st_mode & 0o111):
            return False
        protected = tuple(agent_home(host).resolve() for host in ("codex", "claude"))
        protected += ((Path.home() / ".agents/skills").resolve(),)
        for host in ("codex", "claude"):
            try:
                protected += (installed_skills_dir(host).resolve(),)
            except (OSError, ValueError):
                if host == agent_name():
                    return False
        common = git_common_dir(cwd)
        if common is None:
            return False
        # A copied .git pointer can report the right common directory and a
        # different toplevel. Require the actual canonical registration too.
        inventory = run_git(cwd, ["worktree", "list", "--porcelain", "-z"])
        if not inventory.endswith("\0\0") or len(inventory.encode("utf-8")) > 65536:
            return False
        records = inventory[:-2].split("\0\0")
        if not 1 <= len(records) <= 256:
            return False
        registered, seen = set(), set()
        for record in records:
            fields = [field.partition(" ") for field in record.split("\0")]
            labels = [field[0] for field in fields]
            if (not fields or labels[0] != "worktree" or len(set(labels)) != len(labels)
                    or set(labels) - {"worktree", "HEAD", "branch", "detached", "bare", "locked", "prunable"}):
                return False
            spelling = fields[0][2]
            root = Path(spelling)
            if (not root.is_absolute() or str(root) != spelling or root.resolve() != root or root in seen):
                return False
            seen.add(root)
            if not {"bare", "prunable"}.intersection(labels):
                registered.add(root)
        if resolve_project_root(cwd) not in registered:
            return False
        roots, common_dirs = {}, {}
        for argument in words[2:]:
            path = Path(argument)
            if (not path.is_absolute() or str(path) != argument or path.resolve(strict=True) != path
                    or any(char in argument for char in "*?[]{}")
                    or any(part.casefold() == ".git" for part in path.parts)
                    or any(path.is_relative_to(root) for root in protected)):
                return False
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o022):
                return False
            if path.parent not in roots:
                roots[path.parent] = resolve_project_root(path.parent)
            root = roots[path.parent]
            if root not in registered or not path.is_relative_to(root / "skills/implement"):
                return False
            if root not in common_dirs:
                common_dirs[root] = git_common_dir(root)
            if common_dirs[root] != common:
                return False
        return True
    except (OSError, ValueError):
        return False


_HEARTBEAT_DIRECT_COMMAND = (
    "Implement heartbeat requires one direct command without shell composition, "
    "expansion, or redirection. Capture the tool result instead."
)
_HEARTBEAT_DATA_HINT = (
    " Inline code mentioning the helper cannot be proven data-only. For source hashes, "
    "use /usr/bin/shasum -a 256 -- <literal-path>; prepare data separately."
)


def _heartbeat_pid_query():
    """One PID-only lookup. Use the raw spelling so no shell syntax is admitted."""
    return f"/usr/bin/pgrep -u {os.geteuid()} -f 'implement_dispatch_heartbeat[.]py'"


def _heartbeat_pid_lookup_reason(payload, command, native_session):
    if command != _heartbeat_pid_query():
        return f"For heartbeat process IDs, run only {_heartbeat_pid_query()}"
    session = payload.get("session_id")
    if (not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session)
            or session in {".", ".."} or (native_session and session != native_session)):
        return "Heartbeat inspection requires the current native session."
    try:
        info = Path("/usr/bin/pgrep").lstat()
        if (stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022 and info.st_mode & 0o111):
            return None
    except OSError:
        pass
    return "Heartbeat process lookup requires a trusted system pgrep executable."


def _implement_heartbeat_reason(payload, command, cwd):
    """Admit only the installed primary-session heartbeat's closed CLI surface."""
    try:
        words = shlex.split(command)
    except ValueError:
        return (_HEARTBEAT_DIRECT_COMMAND
                if "implement_dispatch_heartbeat" in command else None)
    if "implement_dispatch_heartbeat" not in command and not any("implement_dispatch_heartbeat" in word for word in words):
        return None
    if _heartbeat_literal_inspection(command, words, cwd):
        return None
    if words and Path(words[0]).name in {"rg", "grep", "sed", "cat", "shasum"}:
        return ("Protected heartbeat source inspection requires a fixed system reader; "
                "PATH commands and reader execution options are not admitted. Use "
                "/usr/bin/grep -n -E '<pattern>' <literal-path>, "
                "/usr/bin/sed -n '1,150p' <literal-path>, or "
                "/usr/bin/shasum -a 256 -- <literal-path>; capture the tool result.")
    from agent_runtime import installed_skills_dir, agent_name, native_session_id, agent_home
    if (agent_name() != "codex" or os.environ.get("SKILLS_AGENT", "codex") != "codex"
            or any(payload.get(key) for key in ("agent_id", "is_subagent", "subagent_id", "parent_thread_id", "parent_session_id"))
            or str(payload.get("agent_type") or "root").lower() not in {"root", "primary"}
            or str(payload.get("role") or "root").lower() not in {"root", "primary"}):
        return "Only the native Codex primary may invoke the direct Implement heartbeat."
    if words and Path(words[0]).name == "pgrep":
        return _heartbeat_pid_lookup_reason(payload, command, native_session_id())
    inline = bool(words and re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(words[0]).name)
                  and any(word in {"-", "-c"} for word in words[1:5]))
    # This hint changes the denial text only. Never infer that inline code is inert.
    if inline and re.search(r"\b(?:ps|pgrep)\b", command):
        return ("Inline Python can execute the heartbeat helper. For process IDs only, "
                f"run {_heartbeat_pid_query()} as a separate command.")
    if any(char in command for char in (";", "|", "&", "\n", "`", "$", ">", "<")):
        return _HEARTBEAT_DIRECT_COMMAND + (_HEARTBEAT_DATA_HINT if inline else "")
    if _heartbeat_source_removal(payload, command, words, cwd):
        return None
    if len(words) > 1 and words[1] == "-B":
        words = [words[0], *words[2:]]
    try:
        expected = installed_skills_dir("codex") / "implement/assets/hooks/implement_dispatch_heartbeat.py"
    except (OSError, ValueError, KeyError, TypeError):
        return "Use the authenticated native plugin heartbeat owner directly."
    try:
        info = expected.lstat()
        safe_entry = (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                      and info.st_nlink == 1 and not info.st_mode & 0o022
                      and expected.resolve(strict=True) == expected)
    except OSError:
        safe_entry = False
    if (len(words) < 3 or not safe_entry or words[1] != str(expected)
            or re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(words[0]).name) is None):
        return "Use the canonical installed Implement heartbeat helper directly."
    try:
        import shutil
        # Use the same trusted interpreter identity and ownership boundary as
        # checkpoint data projection. A Python-looking basename is not proof:
        # an absolute wrapper or a PATH shadow must never receive this route.
        python = Path(sys.executable).resolve(strict=True)
        info = python.stat()
        selected = (words[0] if Path(words[0]).is_absolute()
                    else shutil.which(words[0]) if Path(words[0]).name == words[0] else None)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022 or not info.st_mode & 0o111
                or not selected or not Path(selected).is_absolute()
                or Path(selected).resolve(strict=True) != python):
            return "Implement heartbeat requires the verified native hook interpreter."
    except (OSError, ValueError):
        return "Implement heartbeat interpreter could not be verified."
    required = {
        "status": set(),
        "queue-status": set(),
        "queue-apply": {"--generation", "--expected-revision", "--request-file"},
        "start": {"--expected-epoch", "--expected-generation"},
        "review-ack": {"--generation", "--token", "--cycle-id"},
        "stop": {"--generation"},
    }
    if len(words) < 7 or words[2] != "--origin-root" or words[4] != "--session-id":
        return "Implement heartbeat requires origin and session options before its action."
    action = words[6]
    if action not in required:
        return "Unsupported Implement heartbeat action."
    needed = required[action] | {"--origin-root", "--session-id"}
    permitted = needed | ({"--interval-minutes"} if action == "start" else set())
    if action == "stop":
        permitted.add("--reason")
    options = {}
    arguments = words[2:6] + words[7:]
    if len(arguments) % 2:
        return "Implement heartbeat requires closed, paired options."
    for name, value in zip(arguments[::2], arguments[1::2]):
        if name not in permitted or name in options or not value or value.startswith("--"):
            if action == "queue-status" and name not in permitted:
                return "Invalid queue-status options. This read-only query takes no action options."
            return "Implement heartbeat options are unknown, duplicated or malformed."
        options[name] = value
    if not needed.issubset(options):
        return "Implement heartbeat requires its exact identity and action selectors."
    if "--reason" in options and options["--reason"] not in {
            "user-stop", "checkpoint", "delivery", "host-limit", "interval-change"}:
        return "Implement heartbeat requires a recognized lifecycle stop reason."
    for name in ("--expected-epoch", "--expected-generation", "--generation", "--token", "--cycle-id"):
        if name in options and not (name.startswith("--expected-") and options[name] == "absent"):
            if re.fullmatch(r"[0-9a-f]{32}", options[name]) is None:
                return "Implement heartbeat generation and token selectors are invalid."
    interval = options.get("--interval-minutes")
    if interval is not None and (re.fullmatch(r"[1-9][0-9]?", interval) is None or int(interval) > 60):
        return "Implement heartbeat interval must be an integer from 1 through 60 minutes."
    revision = options.get("--expected-revision")
    if revision is not None and (re.fullmatch(r"0|[1-9][0-9]{0,18}", revision) is None
                                 or int(revision) >= 2**63):
        return "Implement queue revision must be a bounded nonnegative integer."
    session = options["--session-id"]
    if (re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session) is None or session in {".", ".."}
            or session != payload.get("session_id") or (native_session_id() and session != native_session_id())):
        return "Implement heartbeat session must match the native payload and environment."
    try:
        support = _load_skill_support(
            'global-context', __file__, 'worktree/assets/hooks/pre_tool_use_sdlc_policy.py',
        )
        state = support["global_context_state"]
        origin = Path(options["--origin-root"])
        tool_input = payload.get("tool_input")
        tool_input = tool_input if isinstance(tool_input, dict) else {}
        execution = tool_input.get("workdir", tool_input.get("cwd", str(cwd)))
        if (not isinstance(payload.get("cwd"), str) or not payload["cwd"]
                or not isinstance(execution, str) or not execution
                or not origin.is_absolute() or origin.resolve(strict=True) != origin
                or not origin.is_dir()
                or Path(state.resolve_root(str(cwd))).resolve() != origin
                or Path(state.resolve_root(str(resolve_path(execution, cwd)))).resolve() != origin):
            return ("Implement heartbeat origin must match the original native workspace. "
                    "From the original checkout, run git rev-parse --show-toplevel separately. "
                    "Use that absolute path for --origin-root and the command workdir.")
        if action == "queue-apply":
            request = Path(options["--request-file"])
            session_dir = state.state_file_for_payload(
                str(origin), {"session_id": session}, agent_home("codex"),
            ).parent
            if (not request.is_absolute() or str(request) != options["--request-file"]
                    or request.parent != session_dir
                    or request.resolve(strict=True) != request
                    or re.fullmatch(r"implement-queue-request-[0-9a-f]{32}\.json", request.name) is None):
                return "Implement queue request must be a protected current-session file."
            info = request.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077
                    or not 0 < info.st_size <= 512 * 1024):
                return "Implement queue request must be a bounded private regular file."
    except (OSError, ValueError, ImportError):
        return "Implement heartbeat origin could not be verified."
    return None


def _native_worktree_reason(payload, context, cwd, tool_input):
    """Classify one native local creation; grant no ownership or project writes."""
    from agent_runtime import agent_name, native_session_id
    from lib.sdlc_state import run_git
    session = payload.get("session_id")
    if (context.role != "root" or not context.quiescent or agent_name() != "codex"
            or os.environ.get("SKILLS_AGENT", "codex") != "codex"
            or any(payload.get(key) for key in ("agent_id", "is_subagent", "subagent_id",
                       "parent_thread_id", "parent_session_id"))
            or str(payload.get("agent_type") or "root").lower() not in {"root", "primary"}
            or str(payload.get("role") or "root").lower() not in {"root", "primary"}
            or not isinstance(session, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", session)
            or session in {".", ".."} or (native_session_id() and native_session_id() != session)):
        return "Native worktree creation requires the current quiescent Codex primary."
    if (type(tool_input) is not dict or set(tool_input) != {"allowAsync", "ref"}
            or tool_input["allowAsync"] is not True or not isinstance(tool_input["ref"], str)
            or re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", tool_input["ref"]) is None):
        return "Native worktree creation requires allowAsync true and one full local commit ID."
    try:
        root = context.project_root
        if (cwd.resolve(strict=True) != cwd or root.resolve(strict=True) != root
                or not cwd.is_relative_to(root)):
            return "Native worktree creation must use the current local project checkout."
        repository = run_git(cwd, ["rev-parse", "--show-toplevel"])
        if not repository or repository != run_git(root, ["rev-parse", "--show-toplevel"]):
            return "Native worktree creation requires a verified local repository."
        if run_git(cwd, ["cat-file", "-t", tool_input["ref"]]) != "commit":
            return "Native worktree creation requires an existing local commit object."
    except (OSError, ValueError):
        return "Native worktree creation could not verify its local repository."
    return None


def _evaluate_local(payload: dict[str, Any], context: LocalContext, cwd: Path,
                    tool_name: str, tool_input: Any, command: str,
                    invocation_command: str | None = None) -> dict[str, Any]:
    """No legacy discovery, phase routing, owner subprocess or history logging."""
    primary_lead = (context.role == "root" and context.quiescent and not payload.get("is_subagent")
                    and str(payload.get("agent_type") or "root").lower() in {"root", "primary"})
    if tool_name == "Bash" and command == _heartbeat_pid_query() and not primary_lead:
        return deny("Heartbeat process inspection requires the quiescent native primary lead.")
    if context.role == "reviewer":
        if tool_name == "Bash":
            reason = _local_review_shell_reason(context, command, cwd)
            if reason:
                return deny(reason)
            if secret_finding(command):
                return deny("Blocked: review command appears to contain a secret.")
            return allow()
        if tool_name not in {"Read", "Glob", "Grep"}:
            return deny("Local review stages permit only read-only file inspection tools.")
        if not isinstance(tool_input, dict):
            return deny("Local review inspection requires an explicit file scope.")
        target = tool_input.get("file_path") if tool_name == "Read" else tool_input.get("path", str(cwd))
        try:
            path = review_read_path(context, target, cwd, directory=tool_name != "Read")
            if tool_name == "Glob":
                pattern = tool_input.get("pattern", "")
                if not path.is_relative_to(context.task_root) or not isinstance(pattern, str) or Path(pattern).is_absolute() or ".." in Path(pattern).parts or any(char in pattern for char in "\\\0") or pattern.startswith("~"):
                    return deny("Local review file discovery must stay in its candidate.")
            projected_size = path.stat().st_size if path.is_file() else 0
            if tool_name == "Read" and ("offset" in tool_input or "limit" in tool_input):
                first, count = tool_input.get("offset"), tool_input.get("limit")
                if (type(first) is not int or not 1 <= first <= 999999
                        or type(count) is not int or not 1 <= count <= 200):
                    return deny("Local review Read requires offset 1..999999 and limit 1..200.")
                projected_size, _ = _review_projection(path, first, count, scan_budget=REVIEW_SCAN_BYTES)
            if projected_size > REVIEW_OUTPUT_BYTES:
                return deny("Local review size exceeds its bound; use explicit Read offset/limit or a smaller sed/head/tail range.")
        except (OSError, LocalContextError):
            return deny("Local review inspection is outside its candidate or selected instructions.")
        return allow()
    if tool_name == "Skill":
        selected = str(tool_input.get("skill", "")).split(":")[-1]
        if context.role in {"worker", "resolver"} and selected in {"implement", "sdlc-start", "sdlc-workflow-test", "worktree", "commit", "commit-push", "create-pr", "merge-pr"}:
            return deny("Local workers cannot start workflows or publish independently.")
        return allow()
    if tool_name == "Bash":
        invocation = command if invocation_command is None else invocation_command
        if "commit_transaction" in invocation and "implement-" in invocation and not primary_lead:
            return deny("Implement commits belong to the quiescent native primary lead.")
        reason = _local_shell_reason(context, command, cwd, primary_lead=primary_lead)
        if reason:
            return deny(reason)
        if secret_finding(command):
            return deny("Blocked: shell command appears to contain a secret.")
    elif tool_name in {"apply_patch", "Edit", "Write"}:
        if tool_name == "apply_patch":
            if isinstance(tool_input, str):
                command = tool_input
            elif isinstance(tool_input, dict):
                command = tool_input.get("command", tool_input.get("patch", ""))
            if not isinstance(command, str):
                return deny("Patch tool requires explicit patch text.")
            targets = extract_apply_patch_targets(command, cwd)
        else:
            path = tool_input.get("file_path")
            command = tool_input.get("content" if tool_name == "Write" else "new_string")
            if not isinstance(path, str) or not path or not isinstance(command, str):
                return deny("Write tool requires explicit path and text content.")
            targets = [resolve_path(path, cwd)]
        reason = write_target_reason(context, targets)
        if reason:
            return deny(reason)
        if secret_finding(command, native_patch=tool_name == "apply_patch"):
            return deny("Blocked: patch appears to contain a secret.")
        return spec_warning_or_denial(command, targets, context.project_root, {}) or allow()
    elif tool_name.startswith("mcp__"):
        if secret_finding(command):
            return deny("Blocked: MCP arguments appear to contain a secret.")
        if tool_name == "mcp__codex_tui__create_worktree":
            reason = _native_worktree_reason(payload, context, cwd, tool_input)
            return deny(reason) if reason else allow()
        lower = tool_name.lower()
        if any(word in lower for word in ("write", "create", "update", "delete", "remove", "move", "rename", "patch", "edit", "dispatch", "approve", "merge", "push")):
            paths = extract_mcp_paths(tool_input, cwd)
            if not paths or "github" in lower:
                return deny("Local workflow context does not authorize external mutations.")
            reason = write_target_reason(context, paths)
            if reason:
                return deny(reason)
    return allow()


def evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("hook_event_name") != "PreToolUse":
        return allow()

    selected_input = payload.get("tool_input")
    if payload.get("tool_name") == "Skill" and isinstance(selected_input, dict):
        selected = str(selected_input.get("skill", "")).split(":")[-1]
        if selected.startswith("sdlc-"):
            return deny("SDLC skills are retired and unavailable; preserve historical ownership and evidence.")

    cwd = resolve_path(payload.get("cwd") or ".")
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input") or {}
    command = _tool_text(tool_input)

    if tool_name in {"apply_patch", "Edit", "Write"}:
        from agent_runtime import agent_home
        protected = agent_home() / "commit-transactions"
        if tool_name == "apply_patch":
            targets = extract_apply_patch_targets(command, cwd)
        else:
            target = tool_input.get("file_path")
            targets = [resolve_path(target, cwd)] if isinstance(target, str) else []
        if any(path.is_relative_to(protected) or path.resolve().is_relative_to(protected) for path in targets):
            return deny("Commit control records are writable only by their canonical transaction owner.")

    invocation_command, checkpoint_targets = command, ()
    if tool_name == "Bash":
        reason = _commit_record_write_reason(command, cwd)
        if reason:
            return deny(reason)
        invocation_command, checkpoint_targets = _checkpoint_invocation_projection(payload, command, cwd)
        reason = _implement_command_reason(payload, invocation_command, cwd)
        if reason:
            return deny(reason)
        reason = _implement_heartbeat_reason(payload, invocation_command, cwd)
        if reason:
            return deny(reason)
        if checkpoint_targets:
            reason = dangerous_shell_reason(command)
            if reason:
                return deny(reason)
            if secret_finding(command):
                return deny("Blocked: shell command appears to contain a secret.")

    try:
        local = local_context(payload.get("cwd") or ".")
    except (LocalContextError, OSError, ValueError):
        return deny("Blocked: retained local workflow state is invalid or stale; preserve it and reconcile with its existing owner.")
    if local is not None:
        if checkpoint_targets:
            reason = write_target_reason(local, list(checkpoint_targets))
            if reason:
                return deny(reason)
        return _evaluate_local(payload, local, cwd, tool_name, tool_input, command, invocation_command)

    active = None
    try:
        execution = None
        if tool_name == "Skill":
            import shlex
            arguments = shlex.split(str(tool_input.get("args") or ""))
            if "--execution" in arguments:
                if arguments.count("--execution") != 1 or arguments.index("--execution") + 1 >= len(arguments):
                    return _deny(payload, "One explicit execution selector is required.", active=None)
                execution = arguments[arguments.index("--execution") + 1]
        active, _, current_state, _ = load_active_state(cwd, session_id=payload.get("session_id"), execution_id=execution)
    except ValueError as error:
        return _deny(
            payload,
            f"Blocked: active SDLC state is corrupt and must be repaired before mutating actions ({error}).",
            active=active,
        )

    if tool_name == "Skill":
        return allow()

    if active is None:
        return allow()

    project_root = active.project_root

    if tool_name == "Bash":
        danger = dangerous_shell_reason(command)
        if danger:
            return _deny(payload, danger, active=active)
        git_reason = git_policy_reason(command, project_root, active)
        if git_reason:
            return _deny(payload, git_reason, active=active)
        if _command_starts_with_write(command):
            targets = extract_obvious_command_paths(command, cwd)
            target_reason = validate_write_targets(targets, project_root, active)
            if target_reason:
                return _deny(payload, target_reason, active=active)
        finding = secret_finding(command)
        if finding is not None:
            representation = ("shell-command" if isinstance(tool_input, dict)
                              and isinstance(tool_input.get("command"), str) else "tool-json")
            return _deny(payload, "Blocked: shell command appears to contain a secret.", active=active,
                         screening={**finding, "representation": representation})
        return _allow(payload, active=active)

    if tool_name in {"apply_patch", "Edit", "Write"}:
        if tool_name == "apply_patch":
            targets = extract_apply_patch_targets(command, cwd)
        else:
            path = tool_input.get("file_path")
            if not isinstance(path, str) or not path:
                return _deny(payload, "Write tool requires one explicit file path.", active=active)
            targets = [resolve_path(path, cwd)]
            field = "content" if tool_name == "Write" else "new_string"
            if not isinstance(tool_input.get(field), str):
                return _deny(payload, "Write tool requires explicit text content.", active=active)
            command = tool_input[field]
        target_reason = validate_write_targets(
            targets, project_root, active, allow_global_agents=True
        )
        if target_reason:
            return _deny(payload, target_reason, active=active)
        finding = secret_finding(command, native_patch=tool_name == "apply_patch")
        if finding is not None:
            representation = {"apply_patch": "patch-text", "Write": "write-content", "Edit": "edit-content"}
            return _deny(payload, "Blocked: patch appears to contain a secret.", active=active,
                         screening={**finding, "representation": representation[tool_name]})
        spec_decision = spec_warning_or_denial(
            command, targets, project_root, current_state
        )
        if spec_decision:
            if (
                spec_decision.get("hookSpecificOutput", {}).get("permissionDecision")
                == "deny"
            ):
                return _deny(
                    payload,
                    spec_decision["hookSpecificOutput"]["permissionDecisionReason"],
                    active=active,
                )
            return _allow(payload, spec_decision, active=active)
        return _allow(payload, active=active)

    if tool_name.startswith("mcp__"):
        reason = mcp_policy_reason(tool_name, tool_input, cwd, project_root, active)
        if reason:
            return _deny(payload, reason, active=active)
        return _allow(payload, active=active)

    return _allow(payload, active=active)


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = evaluate(payload)
        if result:
            print(json.dumps(result, sort_keys=True))
        return 0
    except Exception as exc:  # pragma: no cover - fail closed for hook runtime
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": f"Blocked: Worktree PreToolUse hook failed closed: {exc}",
                    }
                },
                sort_keys=True,
            )
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
