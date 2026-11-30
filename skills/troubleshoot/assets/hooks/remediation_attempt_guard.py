#!/usr/bin/env python3
"""Enforce remediation budgets and concise troubleshoot-report safety."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import fcntl
from html import unescape as html_unescape
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname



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
_load_skill_support('runtime', __file__, 'troubleshoot/assets/hooks/remediation_attempt_guard.py')

from agent_runtime import agent_home, state_edit_only, REPAIR_ATTEMPTS_PER_ISSUE  # noqa: E402


SCHEMA = "codex/remediation-budget-v4"
PREVIOUS_SCHEMA = "codex/remediation-budget-v3"
LEGACY_SCHEMA = "codex/remediation-budget-v1"
AUTHORIZATION_SCHEMA = "codex/remediation-budget-authorization-v1"
AUTHORIZATION_FILE_NAME = "remediation-budget-authorization.json"
REPORT_OBLIGATION_SCHEMA = "codex/troubleshoot-report-obligation-v3"
PREVIOUS_REPORT_OBLIGATION_SCHEMA = "codex/troubleshoot-report-obligation-v2"
REPORT_OBLIGATION_FILE_NAME = "troubleshoot-report-obligation.json"
MARKER_START = "<!-- codex-remediation-budget:v1\n"
MARKER_END = "\n-->"
MAX_MARKER_PREFIX_BYTES = 64 * 1024
MAX_TASK_STATE_BYTES = 1024 * 1024
MAX_AUTHORIZATION_BYTES = 4096
MAX_REPORT_OBLIGATION_BYTES = 2048
MAX_ADDITIONAL_CONTEXT_CHARS = 800
MAX_FALLBACK_PREVIEW_CHARS = 9000
REPORT_READY_FIELD = "_troubleshootReportReady"
REPORT_FINALIZE_FIELD = "_troubleshootFinalizeReport"
REPORT_FINALIZED_FIELD = "_troubleshootReportFinalized"
DEFAULT_ATTEMPT_LIMIT = REPAIR_ATTEMPTS_PER_ISSUE
MAX_ATTEMPT_LIMIT = REPAIR_ATTEMPTS_PER_ISSUE
MAX_RECORDED_ATTEMPTS = REPAIR_ATTEMPTS_PER_ISSUE
DEFAULT_TIME_LIMIT_MINUTES = None
MAX_TIME_LIMIT_MINUTES = 180
HISTORICAL_MAX_ATTEMPT_LIMIT = 3
HISTORICAL_DEFAULT_TIME_LIMIT_MINUTES = 60
SUPPORTED_ATTEMPT_RESULTS = ("failed_same_blocker", "succeeded")
CANONICAL_ATTEMPT_FIELDS = (
    "blocker_key",
    "distinct_key",
    "hypothesis",
    "new_evidence",
    "remediation",
    "verification",
    "result",
)
CANONICAL_MARKER_FIELDS = {
    "schema",
    "blocker_key",
    "blocker_summary",
    "tranche",
    "started_at",
    "active_seconds",
    "attempt_limit",
    "time_limit_minutes",
    "budget_authorization_id",
    "attempts",
    "status",
    "stop_trigger",
    "override_summary",
}
SAFE_SESSION_RE = re.compile(r"[A-Za-z0-9._-]{1,80}")
AUTHORIZATION_ID_RE = re.compile(r"[0-9a-f]{32}")
DIGEST_RE = re.compile(r"[0-9a-f]{64}")
SENSITIVE_REPORT_RE = re.compile(
    r"(?i)(?:"
    r"-----BEGIN [A-Z ]+-----|"
    r"""["']?(?:access[_-]?key|api[_-]?key|authorization|certificate|cookie|"""
    r"credential|password|passwd|private[_-]?key|"
    r"""pwd|secret|session|token)["']?\s*[:=]\s*\S+|"""
    r"bearer\s+\S+"
    r")"
)
LOCAL_IDENTITY_PATH_RE = re.compile(
    r"(?i)(?:"
    r"/(?:Users|home)/[^\s`<>()\[\]]+|"
    r"[A-Z]:[\\/]+Users[\\/]+[^\s`<>()\[\]]+"
    r")"
)
URL_CANDIDATE_RE = re.compile(r"https?://[^\s<>()]+", re.IGNORECASE)
HOST_FIELD_RE = re.compile(
    r"(?i)(?:^|\s)-?\s*(?:public\s+)?(?:endpoint|host|hostname)\s*[:=]\s*"
    r"(?P<value>\S+)"
)
IPV4_CANDIDATE_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
IPV6_CANDIDATE_RE = re.compile(
    r"(?i)(?<![0-9a-f:])(?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4}(?![0-9a-f:])"
)
PRIVATE_HOST_RE = re.compile(
    r"(?i)\b(?:localhost|"
    r"(?:[a-z0-9-]+\.)+(?:internal|corp|private|local)(?:\.[a-z0-9-]+)*|"
    r"(?:internal|corp|private|local)(?:\.[a-z0-9-]+)+)\b"
)
CLOUD_ACCESS_KEY_RE = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
MARKDOWN_LINK_START_RE = re.compile(r"!?\[[^\r\n]*?\]\(")
INLINE_CODE_RE = re.compile(r"`(?P<value>[^`\r\n]+)`")
HTTP_ROUTE_RE = re.compile(
    r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+"
    r"(?P<route>/[A-Za-z0-9._~!$&'()*+,;=:@%/?#-]*)"
)
RELATIVE_PATH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"(?P<path>(?:\.{1,2}/)?[A-Za-z0-9_.-]+"
    r"(?:/[A-Za-z0-9_.-]+)+(?:\:\d+)?)"
    r"(?![A-Za-z0-9_.-])"
)
SINGLE_FILE_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"(?P<path>[A-Za-z0-9_.-]+\."
    r"(?:c|conf|cpp|go|h|hpp|ini|java|js|json|jsx|log|md|py|rs|sh|toml|"
    r"ts|tsx|txt|yaml|yml)(?:\:\d+)?)"
    r"(?![A-Za-z0-9_.-])",
    re.IGNORECASE,
)
WINDOWS_PATH_RE = re.compile(r"(?i)(?:\b[A-Z]:[\\/]|\\\\)[^\s`<>()\[\]]+")
UNIX_ABSOLUTE_PATH_RE = re.compile(r"(?<![A-Za-z0-9:])/[^\s`<>()\[\]]+")
HOME_PATH_RE = re.compile(r"(?<![A-Za-z0-9_.-])~[\\/][^\s`<>()\[\]]+")
FILE_URI_RE = re.compile(r"(?i)\bfile:(?://)?[^\s`<>()\[\]]+")
REPORT_SAFETY_ISSUE = "report contains sensitive or unsafe reference content"
REPORT_REFERENCE_FORMAT_ISSUE = "report contains a local reference format issue"
LOCAL_REFERENCE_SAFE = "safe_repo_local"
LOCAL_REFERENCE_FORMAT = "format_only"
LOCAL_REFERENCE_UNSAFE = "unsafe_private_or_escape"
LOCAL_REFERENCE_NONE = "not_local"
AMBIGUOUS_PERCENT_ESCAPE_RE = re.compile(r"(?i)%(?:00|25|2e|2f|5c)|%(?![0-9a-f]{2})")
DANGEROUS_URI_SCHEME_RE = re.compile(r"(?i)^(?:data|javascript|vbscript):")
DANGEROUS_URI_SCHEME_ANY_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9+.-])(?:data|javascript|vbscript):"
)
COMMON_REPOSITORY_PATH_ROOTS = {
    ".github",
    "app",
    "assets",
    "bin",
    "config",
    "configs",
    "docs",
    "lib",
    "references",
    "scripts",
    "src",
    "templates",
    "test",
    "tests",
}
SENSITIVE_REPORT_WARNING = (
    "Troubleshoot stopped because the report contained sensitive content or an "
    "unsafe local reference. The hook did not request an automatic rewrite. "
    "Review the visible response and invoke $troubleshoot again in a fresh turn "
    "for a public-safe report."
)
REPORT_MARKER = "REMEDIATION_BUDGET_EXHAUSTED"
MAX_REPORT_FIELD_CHARS = 70
REFERENCE_ROOT_UNSET = object()
LEGACY_EVIDENCE_NOTE = (
    "Retry-admission evidence summaries were not recorded by the earlier "
    "terminal marker contract."
)
REPORT_HEADINGS = (
    "## Outcome",
    "## Root Cause And Fix",
    "## Verification",
    "## Next Action",
)
OPTIONAL_REPORT_HEADING = "## Evidence Appendix"
GENERAL_REPORT_OUTCOMES = (
    "VERIFIED_FIXED",
    "DIAGNOSED-FIXED",
    "MITIGATED_NOT_PROVEN",
    "DIAGNOSED_NOT_FIXED",
    "BLOCKED_MISSING_EVIDENCE",
    "UNRESOLVED",
)
GENERAL_REPORT_NOTICE = (
    "# Troubleshooting Report;S=Outcome|Root Cause And Fix|Verification|Next Action;C="
    + "|".join(GENERAL_REPORT_OUTCOMES)
    + ";F=Classification|Confidence|Fixed scope|Current state|Root cause|Changes "
    "made|Verified|Not verified|Owner|Action|Done when;no secrets/private data;"
    "ref=inline/link@Git-root;prefer=`repo/path:line`;escape/private=stop/no-rewrite."
)
REPORT_CONFIDENCE_VALUES = ("High", "Medium", "Low", "Unknown")
VERIFIED_NO_GAP = "None within the declared scope."
INSUFFICIENT_PASS_DETAIL_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:unavailable|unverified|unproven|unexamined|unrun|unknown|"
    r"incomplete|insufficient|missing|absent)\b|"
    r"\b(?:not|never)\s+(?:available|run|examined|checked|verified|"
    r"proven|collected|captured)\b|"
    r"\bno(?:\s+[a-z][a-z-]*){0,8}\s+"
    r"(?:evidence|logs?|proof|verification|coverage)\b"
    r")"
)
PLACEHOLDER_TOKENS = {
    "a",
    "n",
    "none",
    "placeholder",
    "pending",
    "tbd",
    "todo",
    "unknown",
    "unavailable",
}


class GuardStateError(RuntimeError):
    """Raised when a present remediation marker cannot be trusted."""


@dataclass(frozen=True)
class GuardState:
    kind: str
    state_file: Path | None
    data: dict[str, Any] | None = None
    reason: str | None = None
    exhausted: bool = False
    stop_trigger: str | None = None
    issue_attempts: int | None = None
    issue_active_seconds: int | None = None
    issue_profile: dict[str, Any] | None = None


@dataclass(frozen=True)
class AuthorizationState:
    kind: str
    authorization_file: Path | None
    data: dict[str, Any] | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ReportObligationState:
    kind: str
    obligation_file: Path | None
    data: dict[str, Any] | None = None
    reason: str | None = None


@dataclass(frozen=True)
class TroubleshootInvocation:
    attempt_limit: int | None
    time_limit_minutes: int | None
    supplied_fields: frozenset[str]


def codex_home() -> Path:
    return agent_home()


def resolve_root(cwd: str) -> str:
    return resolve_git_root(cwd) or os.path.abspath(cwd)


def resolve_git_root(cwd: str) -> str | None:
    cwd = os.path.abspath(cwd)
    try:
        root = subprocess.check_output(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        root = ""
    return os.path.abspath(root) if root else None


def safe_segment(value: str, *, limit: int = 80) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", value).strip("-")
    return safe[:limit]


def session_segment(value: object) -> str:
    raw = str(value)
    if SAFE_SESSION_RE.fullmatch(raw) and raw not in {".", ".."}:
        return raw
    prefix = safe_segment(raw, limit=48) or "session"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def state_file_for_payload(payload: dict[str, Any]) -> Path | None:
    session_id = payload.get("session_id")
    cwd = payload.get("cwd")
    if session_id is None or str(session_id) == "" or not isinstance(cwd, str):
        return None
    root = resolve_root(cwd)
    home = codex_home()
    workspace_name = safe_segment(Path(root).name or "workspace") or "workspace"
    workspace_hash = hashlib.sha256(root.encode("utf-8")).hexdigest()[:12]
    return (
        home
        / "task-state"
        / f"{workspace_name}-{workspace_hash}"
        / session_segment(session_id)
        / "current.md"
    )


def authorization_file_for_payload(payload: dict[str, Any]) -> Path | None:
    state_file = state_file_for_payload(payload)
    if state_file is None:
        return None
    return state_file.with_name(AUTHORIZATION_FILE_NAME)


def report_obligation_file_for_payload(payload: dict[str, Any]) -> Path | None:
    state_file = state_file_for_payload(payload)
    if state_file is None:
        return None
    return state_file.with_name(REPORT_OBLIGATION_FILE_NAME)


def _payload_binding_hashes(payload: dict[str, Any]) -> tuple[str, str] | None:
    session_id = payload.get("session_id")
    cwd = payload.get("cwd")
    if session_id is None or str(session_id) == "" or not isinstance(cwd, str):
        return None
    workspace = hashlib.sha256(resolve_root(cwd).encode("utf-8")).hexdigest()
    session = hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()
    return workspace, session


def _assert_safe_state_file(state_file: Path) -> None:
    home = codex_home()
    if home.is_symlink():
        raise GuardStateError("CODEX_HOME is a symbolic link")
    task_root = home / "task-state"
    try:
        relative = state_file.relative_to(task_root)
    except ValueError as exc:
        raise GuardStateError("task-state path is outside the private root") from exc
    if (
        len(relative.parts) != 3
        or relative.parts[-1] != "current.md"
        or any(part in {"", ".", ".."} for part in relative.parts[:-1])
    ):
        raise GuardStateError("task-state path has an unexpected shape")
    current = task_root
    for part in relative.parts[:-1]:
        if current.is_symlink():
            raise GuardStateError("task-state directory contains a symbolic link")
        if current.exists() and not current.is_dir():
            raise GuardStateError("task-state parent is not a directory")
        current = current / part
    if current.is_symlink():
        raise GuardStateError("task-state directory contains a symbolic link")
    if state_file.is_symlink():
        raise GuardStateError("task-state file is a symbolic link")
    if state_file.exists() and not stat.S_ISREG(state_file.lstat().st_mode):
        raise GuardStateError("task-state path is not a regular file")


def _assert_safe_authorization_file(authorization_file: Path) -> None:
    state_file = authorization_file.with_name("current.md")
    if authorization_file.name != AUTHORIZATION_FILE_NAME:
        raise GuardStateError("authorization path has an unexpected name")
    _assert_safe_state_file(state_file)
    session_dir = authorization_file.parent
    if session_dir.is_symlink():
        raise GuardStateError("authorization directory is a symbolic link")
    if authorization_file.exists() and session_dir.exists():
        directory_stat = session_dir.lstat()
        directory_mode = stat.S_IMODE(directory_stat.st_mode)
        if directory_mode != 0o700:
            raise GuardStateError("authorization directory permissions must be 0700")
        if hasattr(os, "getuid") and directory_stat.st_uid != os.getuid():
            raise GuardStateError("authorization directory owner does not match")
    if authorization_file.is_symlink():
        raise GuardStateError("authorization file is a symbolic link")
    if authorization_file.exists():
        file_stat = authorization_file.lstat()
        if not stat.S_ISREG(file_stat.st_mode):
            raise GuardStateError("authorization path is not a regular file")
        if stat.S_IMODE(file_stat.st_mode) != 0o600:
            raise GuardStateError("authorization file permissions must be 0600")
        if hasattr(os, "getuid") and file_stat.st_uid != os.getuid():
            raise GuardStateError("authorization file owner does not match")


def _authorization_record(
    value: object, field: str, *, pending: bool
) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise GuardStateError(f"authorization {field} must be an object or null")
    expected_fields = {
        "authorization_id",
        "attempt_limit",
        "time_limit_minutes",
        "issued_turn_hash",
    }
    if pending:
        expected_fields.update(
            {
                "mode",
                "expected_marker_digest",
                "previous_blocker_key",
                "previous_tranche",
                "previous_started_at",
            }
        )
    if set(value) != expected_fields:
        raise GuardStateError(
            f"authorization {field} fields do not match the canonical schema"
        )
    authorization_id = value.get("authorization_id")
    if not isinstance(authorization_id, str) or not AUTHORIZATION_ID_RE.fullmatch(
        authorization_id
    ):
        raise GuardStateError(f"authorization {field} id is invalid")
    issued_turn_hash = value.get("issued_turn_hash")
    if not isinstance(issued_turn_hash, str) or not DIGEST_RE.fullmatch(
        issued_turn_hash
    ):
        raise GuardStateError(f"authorization {field} turn binding is invalid")
    _attempt_limit(value.get("attempt_limit"))
    _time_limit(value.get("time_limit_minutes"))
    if pending:
        if value.get("mode") not in {"resize_active", "next_tranche"}:
            raise GuardStateError("authorization pending mode is invalid")
        expected_digest = value.get("expected_marker_digest")
        if not isinstance(expected_digest, str) or not DIGEST_RE.fullmatch(
            expected_digest
        ):
            raise GuardStateError("authorization pending marker binding is invalid")
        _bounded_string(
            value.get("previous_blocker_key"),
            "authorization pending previous_blocker_key",
            256,
        )
        previous_tranche = value.get("previous_tranche")
        if (
            isinstance(previous_tranche, bool)
            or not isinstance(previous_tranche, int)
            or previous_tranche < 1
        ):
            raise GuardStateError(
                "authorization pending previous_tranche must be positive"
            )
        _bounded_string(
            value.get("previous_started_at"),
            "authorization pending previous_started_at",
            64,
        )
    return value


def _validate_authorization_data(
    data: object, payload: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise GuardStateError("authorization sidecar must contain a JSON object")
    if set(data) != {
        "schema",
        "workspace_hash",
        "session_hash",
        "current",
        "pending",
        "terminal",
    }:
        raise GuardStateError(
            "authorization sidecar fields do not match the canonical schema"
        )
    if data.get("schema") != AUTHORIZATION_SCHEMA:
        raise GuardStateError("authorization sidecar schema is invalid")
    bindings = _payload_binding_hashes(payload)
    if bindings is None:
        raise GuardStateError("authorization payload binding is unavailable")
    if data.get("workspace_hash") != bindings[0]:
        raise GuardStateError("authorization workspace binding does not match")
    if data.get("session_hash") != bindings[1]:
        raise GuardStateError("authorization session binding does not match")
    current = _authorization_record(data.get("current"), "current", pending=False)
    pending = _authorization_record(data.get("pending"), "pending", pending=True)
    terminal = data.get("terminal")
    if terminal is not None:
        if not isinstance(terminal, dict):
            raise GuardStateError("authorization terminal lock must be an object")
        if set(terminal) != {"marker_digest", "blocker_key", "tranche"}:
            raise GuardStateError(
                "authorization terminal fields do not match the canonical schema"
            )
        marker_digest = terminal.get("marker_digest")
        if not isinstance(marker_digest, str) or not DIGEST_RE.fullmatch(marker_digest):
            raise GuardStateError("authorization terminal marker binding is invalid")
        _bounded_string(
            terminal.get("blocker_key"),
            "authorization terminal blocker_key",
            256,
        )
        terminal_tranche = terminal.get("tranche")
        if (
            isinstance(terminal_tranche, bool)
            or not isinstance(terminal_tranche, int)
            or terminal_tranche < 1
        ):
            raise GuardStateError("authorization terminal tranche must be positive")
    if current is None and pending is None and terminal is None:
        raise GuardStateError("authorization sidecar has no active record")
    current_id = current.get("authorization_id") if current else None
    pending_id = pending.get("authorization_id") if pending else None
    if current_id is not None and current_id == pending_id:
        raise GuardStateError("authorization current and pending ids must differ")
    return data


def load_authorization_state(payload: dict[str, Any]) -> AuthorizationState:
    authorization_file = authorization_file_for_payload(payload)
    if authorization_file is None:
        return AuthorizationState("missing", None)
    try:
        _assert_safe_authorization_file(authorization_file)
        if not authorization_file.exists():
            return AuthorizationState("missing", authorization_file)
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(authorization_file, flags)
        try:
            file_stat = os.fstat(descriptor)
            if not stat.S_ISREG(file_stat.st_mode):
                raise GuardStateError("authorization path is not a regular file")
            if stat.S_IMODE(file_stat.st_mode) != 0o600:
                raise GuardStateError("authorization file permissions must be 0600")
            if hasattr(os, "getuid") and file_stat.st_uid != os.getuid():
                raise GuardStateError("authorization file owner does not match")
            chunks: list[bytes] = []
            remaining = MAX_AUTHORIZATION_BYTES + 1
            while remaining:
                chunk = os.read(descriptor, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_AUTHORIZATION_BYTES:
            raise GuardStateError("authorization sidecar exceeds 4096 bytes")
        data = _load_json_without_duplicate_keys(
            raw.decode("utf-8"), "authorization sidecar"
        )
        return AuthorizationState(
            "valid", authorization_file, _validate_authorization_data(data, payload)
        )
    except GuardStateError as exc:
        reason = _public_reason(str(exc))
    except json.JSONDecodeError:
        reason = "authorization sidecar JSON is malformed"
    except UnicodeError:
        reason = "authorization sidecar is not valid UTF-8"
    except OSError:
        reason = "authorization sidecar could not be read safely"
    return AuthorizationState("invalid", authorization_file, reason=reason)


def _write_authorization_data(
    payload: dict[str, Any], data: dict[str, Any]
) -> AuthorizationState:
    authorization_file = authorization_file_for_payload(payload)
    state_file = state_file_for_payload(payload)
    if authorization_file is None or state_file is None:
        raise GuardStateError("authorization path is unavailable")
    validated = _validate_authorization_data(data, payload)
    encoded = (
        json.dumps(validated, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    if len(encoded) > MAX_AUTHORIZATION_BYTES:
        raise GuardStateError("authorization sidecar exceeds 4096 bytes")

    _assert_safe_state_file(state_file)
    state_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _assert_safe_state_file(state_file)
    os.chmod(state_file.parent, 0o700, follow_symlinks=False)
    _assert_safe_authorization_file(authorization_file)

    directory_flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        directory_flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        directory_flags |= os.O_NOFOLLOW
    directory_descriptor = os.open(state_file.parent, directory_flags)
    temporary_name = f".{AUTHORIZATION_FILE_NAME}.{secrets.token_hex(12)}.tmp"
    try:
        directory_stat = os.fstat(directory_descriptor)
        if not stat.S_ISDIR(directory_stat.st_mode):
            raise GuardStateError("authorization directory is not a directory")
        if stat.S_IMODE(directory_stat.st_mode) != 0o700:
            raise GuardStateError("authorization directory permissions must be 0700")
        if hasattr(os, "getuid") and directory_stat.st_uid != os.getuid():
            raise GuardStateError("authorization directory owner does not match")
        file_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            file_flags |= os.O_NOFOLLOW
        descriptor = os.open(
            temporary_name, file_flags, 0o600, dir_fd=directory_descriptor
        )
        try:
            offset = 0
            while offset < len(encoded):
                written = os.write(descriptor, encoded[offset:])
                if written <= 0:
                    raise OSError("authorization sidecar write made no progress")
                offset += written
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(
            temporary_name,
            AUTHORIZATION_FILE_NAME,
            src_dir_fd=directory_descriptor,
            dst_dir_fd=directory_descriptor,
        )
        os.chmod(
            AUTHORIZATION_FILE_NAME,
            0o600,
            dir_fd=directory_descriptor,
            follow_symlinks=False,
        )
        os.fsync(directory_descriptor)
    finally:
        try:
            os.unlink(temporary_name, dir_fd=directory_descriptor)
        except FileNotFoundError:
            pass
        os.close(directory_descriptor)
    return AuthorizationState("valid", authorization_file, validated)


def _assert_safe_report_obligation_file(obligation_file: Path) -> None:
    state_file = obligation_file.with_name("current.md")
    if obligation_file.name != REPORT_OBLIGATION_FILE_NAME:
        raise GuardStateError("report obligation path has an unexpected name")
    _assert_safe_state_file(state_file)
    session_dir = obligation_file.parent
    if session_dir.is_symlink():
        raise GuardStateError("report obligation directory is a symbolic link")
    if obligation_file.exists() and session_dir.exists():
        directory_stat = session_dir.lstat()
        if stat.S_IMODE(directory_stat.st_mode) != 0o700:
            raise GuardStateError(
                "report obligation directory permissions must be 0700"
            )
        if hasattr(os, "getuid") and directory_stat.st_uid != os.getuid():
            raise GuardStateError("report obligation directory owner does not match")
    if obligation_file.is_symlink():
        raise GuardStateError("report obligation file is a symbolic link")
    if obligation_file.exists():
        file_stat = obligation_file.lstat()
        if not stat.S_ISREG(file_stat.st_mode):
            raise GuardStateError("report obligation path is not a regular file")
        if stat.S_IMODE(file_stat.st_mode) != 0o600:
            raise GuardStateError("report obligation file permissions must be 0600")
        if hasattr(os, "getuid") and file_stat.st_uid != os.getuid():
            raise GuardStateError("report obligation file owner does not match")


def _validate_report_obligation_data(
    data: object, payload: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise GuardStateError("report obligation must contain a JSON object")
    schema = data.get("schema")
    if schema == PREVIOUS_REPORT_OBLIGATION_SCHEMA:
        raise GuardStateError(
            "report obligation uses the previous schema; preserve it and start "
            "a fresh Codex session"
        )
    if schema != REPORT_OBLIGATION_SCHEMA:
        raise GuardStateError("report obligation schema is invalid")
    if set(data) != {
        "schema",
        "workspace_hash",
        "session_hash",
        "turn_hash",
        "status",
    }:
        raise GuardStateError(
            "report obligation fields do not match the canonical schema"
        )
    bindings = _payload_binding_hashes(payload)
    if bindings is None:
        raise GuardStateError("report obligation payload binding is unavailable")
    if data.get("workspace_hash") != bindings[0]:
        raise GuardStateError("report obligation workspace binding does not match")
    if data.get("session_hash") != bindings[1]:
        raise GuardStateError("report obligation session binding does not match")
    turn_hash = data.get("turn_hash")
    if not isinstance(turn_hash, str) or not DIGEST_RE.fullmatch(turn_hash):
        raise GuardStateError("report obligation turn binding is invalid")
    if data.get("status") not in {
        "active",
        "delivered",
        "advisory_incomplete",
        "sensitive_detected",
        "fallback",
    }:
        raise GuardStateError("report obligation status is invalid")
    return data


def load_report_obligation_state(
    payload: dict[str, Any],
) -> ReportObligationState:
    obligation_file = report_obligation_file_for_payload(payload)
    if obligation_file is None:
        return ReportObligationState("missing", None)
    try:
        _assert_safe_report_obligation_file(obligation_file)
        if not obligation_file.exists():
            return ReportObligationState("missing", obligation_file)
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(obligation_file, flags)
        try:
            file_stat = os.fstat(descriptor)
            if not stat.S_ISREG(file_stat.st_mode):
                raise GuardStateError("report obligation path is not a regular file")
            if stat.S_IMODE(file_stat.st_mode) != 0o600:
                raise GuardStateError("report obligation file permissions must be 0600")
            if hasattr(os, "getuid") and file_stat.st_uid != os.getuid():
                raise GuardStateError("report obligation file owner does not match")
            chunks: list[bytes] = []
            remaining = MAX_REPORT_OBLIGATION_BYTES + 1
            while remaining:
                chunk = os.read(descriptor, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_REPORT_OBLIGATION_BYTES:
            raise GuardStateError("report obligation exceeds 2048 bytes")
        data = _load_json_without_duplicate_keys(
            raw.decode("utf-8"), "report obligation"
        )
        return ReportObligationState(
            "valid",
            obligation_file,
            _validate_report_obligation_data(data, payload),
        )
    except GuardStateError as exc:
        reason = _public_reason(str(exc))
    except json.JSONDecodeError:
        reason = "report obligation JSON is malformed"
    except UnicodeError:
        reason = "report obligation is not valid UTF-8"
    except OSError:
        reason = "report obligation could not be read safely"
    return ReportObligationState("invalid", obligation_file, reason=reason)


def _write_report_obligation_data(
    payload: dict[str, Any], data: dict[str, Any]
) -> ReportObligationState:
    obligation_file = report_obligation_file_for_payload(payload)
    state_file = state_file_for_payload(payload)
    if obligation_file is None or state_file is None:
        raise GuardStateError("report obligation path is unavailable")
    validated = _validate_report_obligation_data(data, payload)
    encoded = (
        json.dumps(validated, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    if len(encoded) > MAX_REPORT_OBLIGATION_BYTES:
        raise GuardStateError("report obligation exceeds 2048 bytes")

    _assert_safe_state_file(state_file)
    state_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _assert_safe_state_file(state_file)
    os.chmod(state_file.parent, 0o700, follow_symlinks=False)
    _assert_safe_report_obligation_file(obligation_file)

    directory_flags = os.O_RDONLY
    if hasattr(os, "O_DIRECTORY"):
        directory_flags |= os.O_DIRECTORY
    if hasattr(os, "O_NOFOLLOW"):
        directory_flags |= os.O_NOFOLLOW
    directory_descriptor = os.open(state_file.parent, directory_flags)
    temporary_name = f".{REPORT_OBLIGATION_FILE_NAME}.{secrets.token_hex(12)}.tmp"
    try:
        directory_stat = os.fstat(directory_descriptor)
        if not stat.S_ISDIR(directory_stat.st_mode):
            raise GuardStateError("report obligation directory is not a directory")
        if stat.S_IMODE(directory_stat.st_mode) != 0o700:
            raise GuardStateError(
                "report obligation directory permissions must be 0700"
            )
        if hasattr(os, "getuid") and directory_stat.st_uid != os.getuid():
            raise GuardStateError("report obligation directory owner does not match")
        file_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            file_flags |= os.O_NOFOLLOW
        descriptor = os.open(
            temporary_name, file_flags, 0o600, dir_fd=directory_descriptor
        )
        try:
            offset = 0
            while offset < len(encoded):
                written = os.write(descriptor, encoded[offset:])
                if written <= 0:
                    raise OSError("report obligation write made no progress")
                offset += written
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        os.replace(
            temporary_name,
            REPORT_OBLIGATION_FILE_NAME,
            src_dir_fd=directory_descriptor,
            dst_dir_fd=directory_descriptor,
        )
        os.chmod(
            REPORT_OBLIGATION_FILE_NAME,
            0o600,
            dir_fd=directory_descriptor,
            follow_symlinks=False,
        )
        os.fsync(directory_descriptor)
    finally:
        try:
            os.unlink(temporary_name, dir_fd=directory_descriptor)
        except FileNotFoundError:
            pass
        os.close(directory_descriptor)
    return ReportObligationState("valid", obligation_file, validated)


def _report_obligation_active(obligation: ReportObligationState) -> bool:
    return (
        obligation.kind == "valid"
        and isinstance(obligation.data, dict)
        and obligation.data.get("status") == "active"
    )


def _bounded_string(value: object, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise GuardStateError(f"{field} must be a non-empty bounded string")
    if any(ord(character) < 32 and character not in "\t\n" for character in value):
        raise GuardStateError(f"{field} contains control characters")
    return value


def _positive_int_or_none(value: object, field: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise GuardStateError(f"{field} must be a positive integer or null")
    return value


def _attempt_limit(value: object) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
        or value > MAX_ATTEMPT_LIMIT
    ):
        raise GuardStateError(
            f"attempt_limit must be an integer from 1 to {MAX_ATTEMPT_LIMIT}"
        )
    return value


def _time_limit(value: object) -> int | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 1
        or value > MAX_TIME_LIMIT_MINUTES
    ):
        raise GuardStateError(
            f"time_limit_minutes must be an integer from 1 to {MAX_TIME_LIMIT_MINUTES}"
        )
    return value


def _normalized_ledger_value(value: str) -> str:
    return " ".join(value.split()).casefold()


def _parse_started_at(value: object) -> datetime:
    text = _bounded_string(value, "started_at", 64)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise GuardStateError("started_at must be an RFC3339 timestamp") from exc
    if parsed.tzinfo is None:
        raise GuardStateError("started_at must include a timezone")
    return parsed.astimezone(timezone.utc)


def _nonnegative_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GuardStateError(f"{field} must be a non-negative integer")
    return value


def _public_reason(reason: str) -> str:
    normalized = " ".join(reason.split())
    if not normalized:
        return "marker validation failed"
    return normalized[:512]


def _load_json_without_duplicate_keys(raw: str, label: str) -> object:
    def build_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise GuardStateError(f"{label} contains duplicate JSON keys")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=build_object)


def _marker_core_digest(data: dict[str, Any]) -> str:
    core = {
        key: value
        for key, value in data.items()
        if key
        not in {
            "attempt_limit",
            "time_limit_minutes",
            "budget_authorization_id",
        }
    }
    encoded = json.dumps(core, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _authorization_profile_matches(
    data: dict[str, Any], record: dict[str, Any] | None
) -> bool:
    return bool(
        record
        and data.get("budget_authorization_id") == record.get("authorization_id")
        and data.get("attempt_limit") == record.get("attempt_limit")
        and data.get("time_limit_minutes") == record.get("time_limit_minutes")
    )


def _marker_authorization_slot(
    data: dict[str, Any], authorization: AuthorizationState
) -> str | None:
    authorization_id = data.get("budget_authorization_id")
    if authorization_id is not None and (
        not isinstance(authorization_id, str)
        or not AUTHORIZATION_ID_RE.fullmatch(authorization_id)
    ):
        raise GuardStateError("budget_authorization_id must be null or a valid id")
    if authorization.kind == "invalid":
        raise GuardStateError(
            "authorization sidecar is invalid"
            + (f": {authorization.reason}" if authorization.reason else "")
        )
    if authorization.kind == "missing":
        if (
            authorization_id is None
            and data.get("attempt_limit") == DEFAULT_ATTEMPT_LIMIT
            and data.get("time_limit_minutes") == DEFAULT_TIME_LIMIT_MINUTES
        ):
            return "implicit_default"
        raise GuardStateError(
            "non-default or explicitly authorized budgets require the private "
            "session authorization sidecar"
        )

    authorization_data = authorization.data or {}
    current = authorization_data.get("current")
    pending = authorization_data.get("pending")
    terminal = authorization_data.get("terminal")
    if _authorization_profile_matches(data, current):
        slot = "current"
    elif _authorization_profile_matches(data, pending):
        slot = "pending"
    elif (
        current is None
        and authorization_id is None
        and data.get("attempt_limit") == DEFAULT_ATTEMPT_LIMIT
        and data.get("time_limit_minutes") == DEFAULT_TIME_LIMIT_MINUTES
    ):
        slot = "implicit_default"
    else:
        slot = None
    if slot is None:
        raise GuardStateError(
            "marker budget values and authorization id do not match the private "
            "session authorization"
        )
    if isinstance(terminal, dict) and _marker_core_digest(data) != terminal.get(
        "marker_digest"
    ):
        if not (
            slot == "pending"
            and isinstance(pending, dict)
            and pending.get("mode") == "next_tranche"
        ):
            raise GuardStateError(
                "an exhausted tranche cannot be reopened without a fresh-tranche "
                "authorization"
            )
    return slot


def _validate_data(
    data: object, authorization: AuthorizationState
) -> tuple[dict[str, Any], bool, str | None]:
    if not isinstance(data, dict):
        raise GuardStateError("marker must contain a JSON object")
    schema = data.get("schema")
    if schema == PREVIOUS_SCHEMA:
        raise GuardStateError(
            f"{PREVIOUS_SCHEMA} markers are not reinterpreted; replace the exact "
            f"marker with {SCHEMA} before continuing"
        )
    if schema not in {SCHEMA, LEGACY_SCHEMA}:
        raise GuardStateError(f"marker schema must be {SCHEMA}")
    legacy_report_only = schema == LEGACY_SCHEMA
    if not legacy_report_only and set(data) != CANONICAL_MARKER_FIELDS:
        missing = sorted(CANONICAL_MARKER_FIELDS - set(data))
        unknown = sorted(set(data) - CANONICAL_MARKER_FIELDS)
        details: list[str] = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unknown:
            details.append("unknown fields present")
        raise GuardStateError(
            "v4 marker fields do not match the canonical schema ("
            + "; ".join(details)
            + ")"
        )
    uses_historical_limits = legacy_report_only
    blocker_key = _bounded_string(data.get("blocker_key"), "blocker_key", 256)
    _bounded_string(data.get("blocker_summary"), "blocker_summary", 512)
    tranche = data.get("tranche")
    if isinstance(tranche, bool) or not isinstance(tranche, int) or tranche < 1:
        raise GuardStateError("tranche must be a positive integer")
    _parse_started_at(data.get("started_at"))
    active_seconds = _nonnegative_int(data.get("active_seconds"), "active_seconds")
    attempt_limit = _attempt_limit(data.get("attempt_limit"))
    if legacy_report_only:
        time_limit = _positive_int_or_none(
            data.get("time_limit_minutes"), "time_limit_minutes"
        )
    else:
        time_limit = _time_limit(data.get("time_limit_minutes"))
    if uses_historical_limits and attempt_limit > HISTORICAL_MAX_ATTEMPT_LIMIT:
        raise GuardStateError(
            f"{schema} attempt_limit must be an integer from 1 to "
            f"{HISTORICAL_MAX_ATTEMPT_LIMIT}"
        )
    if not uses_historical_limits:
        _marker_authorization_slot(data, authorization)
    override = data.get("override_summary")
    if override is not None:
        _bounded_string(override, "override_summary", 512)
    if uses_historical_limits:
        uses_historical_defaults = (
            attempt_limit == HISTORICAL_MAX_ATTEMPT_LIMIT
            and time_limit == HISTORICAL_DEFAULT_TIME_LIMIT_MINUTES
        )
        if (not uses_historical_defaults or tranche > 1) and override is None:
            raise GuardStateError(
                "historical non-default limits and continuation tranches require "
                "an explicit override summary"
            )
    elif tranche == 1 and override is not None:
        raise GuardStateError(
            "initial v4 tranche requires a null override_summary; "
            "override_summary records continuation authorization only"
        )
    elif tranche > 1 and override is None:
        raise GuardStateError(
            "continuation tranches require an explicit override summary"
        )

    status = data.get("status")
    if status not in {"active", "exhausted", "resolved"}:
        raise GuardStateError("status must be active, exhausted, or resolved")
    if legacy_report_only and status != "exhausted":
        raise GuardStateError(
            f"{LEGACY_SCHEMA} markers are accepted only as exhausted report-only "
            f"state; write {SCHEMA} for active or resolved state"
        )
    stop_trigger = data.get("stop_trigger")
    if stop_trigger not in {None, "attempt_limit", "time_limit"}:
        raise GuardStateError("stop_trigger is invalid")

    attempts = data.get("attempts")
    if not isinstance(attempts, list) or len(attempts) > MAX_RECORDED_ATTEMPTS:
        raise GuardStateError(
            f"attempts must be a list with at most {MAX_RECORDED_ATTEMPTS} entries"
        )
    if len(attempts) > attempt_limit:
        raise GuardStateError(
            "attempts must not contain more entries than the configured attempt_limit"
        )
    failed_keys: set[str] = set()
    hypotheses: set[str] = set()
    evidence_entries: set[str] = set()
    succeeded_at: int | None = None
    for index, attempt in enumerate(attempts, start=1):
        if not isinstance(attempt, dict):
            raise GuardStateError(f"attempt {index} must be an object")
        if not legacy_report_only:
            missing_fields = [
                field for field in CANONICAL_ATTEMPT_FIELDS if field not in attempt
            ]
            if missing_fields:
                raise GuardStateError(
                    f"attempt {index} is incomplete; missing canonical fields: "
                    + ", ".join(missing_fields)
                    + ". Attempt ledger entries record completed remediation and "
                    "verification only; if this attempt has not executed and been "
                    "verified, remove it and keep planned or in-progress work in "
                    "prose; otherwise repair every missing field atomically with the "
                    "verified result"
                )
            attempt_blocker_key = _bounded_string(
                attempt.get("blocker_key"), f"attempt {index} blocker_key", 256
            )
            if attempt_blocker_key != blocker_key:
                raise GuardStateError(
                    f"attempt {index} blocker_key must match the marker blocker_key; "
                    "a causally independent blocker requires a fresh marker with "
                    "an empty attempt ledger"
                )
        distinct_key = _bounded_string(
            attempt.get("distinct_key"), f"attempt {index} distinct_key", 256
        )
        if distinct_key in failed_keys:
            raise GuardStateError(
                "each retry must use a new distinct_key for a materially different "
                "hypothesis, changed variable, and bounded target"
            )
        hypothesis = _bounded_string(
            attempt.get("hypothesis"), f"attempt {index} hypothesis", 512
        )
        normalized_hypothesis = _normalized_ledger_value(hypothesis)
        if normalized_hypothesis in hypotheses:
            raise GuardStateError(
                "each retry must record a new evidence-derived hypothesis"
            )
        hypotheses.add(normalized_hypothesis)
        raw_new_evidence = attempt.get("new_evidence")
        if raw_new_evidence is None and legacy_report_only:
            new_evidence = None
        else:
            new_evidence = _bounded_string(
                raw_new_evidence, f"attempt {index} new_evidence", 768
            )
        if new_evidence is not None:
            normalized_evidence = _normalized_ledger_value(new_evidence)
            if normalized_evidence in evidence_entries:
                raise GuardStateError(
                    "each retry must record new evidence from logs, stack traces, "
                    "code inspection, or an equivalent observation"
                )
            evidence_entries.add(normalized_evidence)
        _bounded_string(attempt.get("remediation"), f"attempt {index} remediation", 512)
        _bounded_string(
            attempt.get("verification"), f"attempt {index} verification", 512
        )
        result = attempt.get("result")
        if result not in SUPPORTED_ATTEMPT_RESULTS:
            supported_results = " or ".join(SUPPORTED_ATTEMPT_RESULTS)
            raise GuardStateError(
                f"attempt {index} result must be {supported_results}; "
                "attempt ledger entries record completed remediation and verification "
                "only. If this attempt was not verified, remove it and keep unverified "
                "progress in prose. A causally independent blocker requires replacing "
                "the marker with a fresh empty attempt ledger"
            )
        if result == "failed_same_blocker":
            failed_keys.add(distinct_key)
        else:
            if succeeded_at is not None:
                raise GuardStateError("attempts may contain at most one success")
            succeeded_at = index

    if succeeded_at is not None and succeeded_at != len(attempts):
        raise GuardStateError("a successful attempt must be the final attempt")

    attempt_exhausted = len(failed_keys) >= attempt_limit
    time_exhausted = time_limit is not None and active_seconds >= time_limit * 60
    if status in {"active", "resolved"} and stop_trigger is not None:
        raise GuardStateError(f"{status} state requires a null stop_trigger")
    if status == "exhausted":
        if stop_trigger is None:
            raise GuardStateError("exhausted state requires a stop trigger")
        if stop_trigger == "attempt_limit" and not attempt_exhausted:
            raise GuardStateError(
                "attempt_limit stop_trigger requires the failed-attempt limit "
                "to be reached"
            )
        if stop_trigger == "time_limit" and not time_exhausted:
            raise GuardStateError(
                "time_limit stop_trigger requires the active-time limit to be reached"
            )
    if status == "resolved":
        if succeeded_at is None:
            raise GuardStateError("resolved state requires a successful final attempt")
        if attempt_exhausted or time_exhausted:
            raise GuardStateError(
                "resolved state cannot bypass an exhausted attempt or time limit"
            )
        return data, False, None
    if succeeded_at is not None:
        raise GuardStateError("a successful final attempt requires resolved state")

    exhausted = status == "exhausted" or attempt_exhausted or time_exhausted
    if stop_trigger is None:
        if attempt_exhausted:
            stop_trigger = "attempt_limit"
        elif time_exhausted:
            stop_trigger = "time_limit"
    return data, exhausted, stop_trigger


def load_guard_state(
    payload: dict[str, Any], authorization: AuthorizationState | None = None
) -> GuardState:
    state_file = state_file_for_payload(payload)
    if state_file is None:
        return GuardState("missing", None)
    if authorization is None:
        authorization = load_authorization_state(payload)
    try:
        _assert_safe_state_file(state_file)
        if not state_file.exists():
            return GuardState("missing", state_file)
        with state_file.open("rb") as handle:
            raw = handle.read(MAX_TASK_STATE_BYTES + 1)
        if len(raw) > MAX_TASK_STATE_BYTES:
            raise GuardStateError("task state exceeds the 1 MiB safety limit")
        marker_start = MARKER_START.encode("utf-8")
        marker_end = MARKER_END.encode("utf-8")
        prefix = raw[:MAX_MARKER_PREFIX_BYTES]
        start = prefix.find(marker_start)
        if start < 0:
            if raw.find(marker_start, MAX_MARKER_PREFIX_BYTES) >= 0:
                raise GuardStateError(
                    "remediation marker begins after the first 64 KiB"
                )
            return GuardState("missing", state_file)
        body_start = start + len(marker_start)
        end = prefix.find(marker_end, body_start)
        if end < 0:
            raise GuardStateError(
                "remediation marker is not terminated within the first 64 KiB"
            )
        if raw.find(marker_start, body_start) >= 0:
            raise GuardStateError("multiple remediation markers are not allowed")
        data = _load_json_without_duplicate_keys(
            raw[body_start:end].decode("utf-8"), "remediation marker"
        )
        validated, exhausted, stop_trigger = _validate_data(data, authorization)
        return GuardState(
            "valid",
            state_file,
            validated,
            exhausted=exhausted,
            stop_trigger=stop_trigger,
        )
    except GuardStateError as exc:
        reason = _public_reason(str(exc))
    except json.JSONDecodeError:
        reason = "marker JSON is malformed"
    except UnicodeError:
        reason = "marker text is not valid UTF-8"
    except OSError:
        reason = "task-state marker could not be read safely"
    return GuardState("invalid", state_file, reason=reason)


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _stop(reason: str, *, warning: str | None = None) -> dict[str, Any]:
    output: dict[str, Any] = {"continue": False, "stopReason": reason}
    if warning:
        output["systemMessage"] = warning
    return output


def _attempt_label(index: int) -> str:
    return f"attempt-{index}"


def _continue_with_report(
    reason: str,
    state: GuardState,
    report_issue: str,
    project_root: object | None = None,
) -> dict[str, Any]:
    return {
        "decision": "block",
        "reason": "\n".join(
            [
                reason,
                "Do not troubleshoot further or call tools.",
                "Return this hook-generated, bounded, redacted report exactly:",
                _validated_fallback_report(state, report_issue, project_root),
            ]
        ),
    }


def _continue_for_marker_repair(reason: str) -> dict[str, Any]:
    return {
        "decision": "block",
        "reason": "\n".join(
            [
                reason,
                "Repair only the exact advertised current.md marker before "
                "calling another tool.",
                "Marker validation and repair do not consume a remediation "
                "attempt and do not exhaust the active blocker budget.",
                "After repair, continue only if the marker is valid and its "
                "current blocker budget is still active.",
            ]
        ),
    }


def _patch_updates_only_state(payload: dict[str, Any], state_file: Path | None) -> bool:
    if state_file is None:
        return False
    try:
        _assert_safe_state_file(state_file)
    except GuardStateError:
        return False
    if state_edit_only(payload, state_file):
        return True
    if payload.get("tool_name") != "apply_patch":
        return False
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict) or not isinstance(
        tool_input.get("command"), str
    ):
        return False
    patch = tool_input["command"]
    if "*** Move to:" in patch or "*** Delete File:" in patch:
        return False
    targets = re.findall(
        r"^\*\*\* (Update|Add) File: (.+)$", patch, re.MULTILINE
    )
    if not targets:
        return False
    cwd = str(payload.get("cwd") or ".")
    expected = state_file.resolve(strict=False)
    expected_operation = "Update" if state_file.exists() else "Add"
    for operation, target in targets:
        if operation != expected_operation:
            return False
        candidate = Path(target.strip())
        if not candidate.is_absolute():
            candidate = Path(cwd) / candidate
        if candidate.resolve(strict=False) != expected:
            return False
    return True


def _substantive_report_value(value: str) -> bool:
    normalized_tokens = re.findall(r"[a-z]+", value.casefold())
    return (
        bool(value.strip())
        and any(character.isalnum() for character in value)
        and not (
            normalized_tokens
            and all(token in PLACEHOLDER_TOKENS for token in normalized_tokens)
        )
    )


def _prefixed_report_value(section_lines: list[str], prefix: str) -> str | None:
    matches = [
        line[len(prefix) :].strip()
        for line in section_lines
        if line.casefold().startswith(prefix.casefold())
    ]
    if len(matches) != 1 or not _substantive_report_value(matches[0]):
        return None
    return matches[0]


def _attempt_report_fields(
    section_lines: list[str], label: str
) -> tuple[str, str, str] | None:
    pattern = re.compile(
        rf"^-\s*{re.escape(label)}\s*\|\s*"
        r"Remediation:\s*(?P<remediation>.*?)\s*\|\s*"
        r"Verification:\s*(?P<verification>.*?)\s*\|\s*"
        r"Result:\s*(?P<result>[a-z_]+)\.?\s*$",
        re.IGNORECASE,
    )
    matches = [match for line in section_lines if (match := pattern.fullmatch(line))]
    if len(matches) != 1:
        return None
    match = matches[0]
    remediation = match.group("remediation").strip()
    verification = match.group("verification").strip()
    result = match.group("result")
    if not (
        _substantive_report_value(remediation)
        and _substantive_report_value(verification)
    ):
        return None
    return remediation, verification, result


def _evidence_report_value(section_lines: list[str], label: str) -> str | None:
    pattern = re.compile(
        rf"^-\s*{re.escape(label)}\s*\|\s*Evidence:\s*(?P<evidence>.+?)\s*$",
        re.IGNORECASE,
    )
    matches = [match for line in section_lines if (match := pattern.fullmatch(line))]
    if len(matches) != 1:
        return None
    evidence = matches[0].group("evidence").strip()
    return evidence if _substantive_report_value(evidence) else None


@dataclass(frozen=True)
class LocalReferenceDecision:
    status: str
    normalized: str | None = None


@dataclass(frozen=True)
class MarkdownTarget:
    full_span: tuple[int, int]
    target_span: tuple[int, int]
    value: str
    angle_wrapped: bool


@dataclass(frozen=True)
class ReportReferenceAnalysis:
    fatal: bool
    advisory: bool
    safe_spans: tuple[tuple[int, int], ...]


def _contains_sensitive_report_value(
    text: str, ignored_spans: tuple[tuple[int, int], ...] = ()
) -> bool:
    scan_values = tuple(dict.fromkeys((text, html_unescape(text))))
    for scan_value in scan_values:
        if (
            SENSITIVE_REPORT_RE.search(scan_value)
            or PRIVATE_HOST_RE.search(scan_value)
            or CLOUD_ACCESS_KEY_RE.search(scan_value)
        ):
            return True
    for match in LOCAL_IDENTITY_PATH_RE.finditer(text):
        if not any(
            start <= match.start() and match.end() <= end
            for start, end in ignored_spans
        ):
            return True
    for scan_value in scan_values:
        for match in HOST_FIELD_RE.finditer(scan_value):
            value = match.group("value").strip("[](),.;")
            if value.casefold().startswith(("http://", "https://")):
                continue
            hostname = value.rsplit(":", 1)[0].strip("[]")
            if PRIVATE_HOST_RE.search(hostname) or "." not in hostname:
                return True
            try:
                address = ipaddress.ip_address(hostname)
            except ValueError:
                address = None
            if address is not None and (
                address.is_private or address.is_loopback or address.is_link_local
            ):
                return True
        for candidate in URL_CANDIDATE_RE.findall(scan_value):
            try:
                parsed = urlsplit(candidate)
                hostname = parsed.hostname
                if parsed.username or parsed.password or not hostname:
                    return True
                if PRIVATE_HOST_RE.search(hostname) or "." not in hostname:
                    return True
                try:
                    address = ipaddress.ip_address(hostname)
                except ValueError:
                    address = None
                if address is not None and (
                    address.is_private or address.is_loopback or address.is_link_local
                ):
                    return True
            except ValueError:
                return True
        for candidate in (
            *IPV4_CANDIDATE_RE.findall(scan_value),
            *IPV6_CANDIDATE_RE.findall(scan_value),
        ):
            try:
                address = ipaddress.ip_address(candidate)
            except ValueError:
                continue
            if address.is_private or address.is_loopback or address.is_link_local:
                return True
    return False


def _blank_matches(text: str, pattern: re.Pattern[str]) -> str:
    characters = list(text)
    for match in pattern.finditer(text):
        for index in range(match.start(), match.end()):
            characters[index] = " "
    return "".join(characters)


def _blank_spans(text: str, spans: tuple[tuple[int, int], ...]) -> str:
    characters = list(text)
    for start, end in spans:
        for index in range(start, end):
            characters[index] = " "
    return "".join(characters)


def _markdown_unescape(value: str) -> str:
    return html_unescape(
        re.sub(r"\\([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])", r"\1", value)
    )


def _markdown_title_end(text: str, index: int) -> int | None:
    while index < len(text) and text[index] in " \t":
        index += 1
    if index >= len(text):
        return None
    if text[index] == ")":
        return index + 1
    opener = text[index]
    if opener not in {'"', "'", "("}:
        return None
    closer = ")" if opener == "(" else opener
    index += 1
    while index < len(text):
        if text[index] == "\\" and index + 1 < len(text):
            index += 2
            continue
        if text[index] in "\r\n":
            return None
        if text[index] == closer:
            index += 1
            while index < len(text) and text[index] in " \t":
                index += 1
            return index + 1 if index < len(text) and text[index] == ")" else None
        index += 1
    return None


def _markdown_targets(text: str) -> tuple[tuple[MarkdownTarget, ...], bool]:
    targets: list[MarkdownTarget] = []
    ambiguous = False
    for opener in MARKDOWN_LINK_START_RE.finditer(text):
        index = opener.end()
        target_start = index
        target_end: int | None = None
        link_end: int | None = None
        angle_wrapped = index < len(text) and text[index] == "<"
        if angle_wrapped:
            target_start = index + 1
            index += 1
            while index < len(text):
                if text[index] == "\\" and index + 1 < len(text):
                    index += 2
                    continue
                if text[index] in "\r\n<":
                    break
                if text[index] == ">":
                    target_end = index
                    link_end = _markdown_title_end(text, index + 1)
                    break
                index += 1
        else:
            depth = 0
            while index < len(text):
                character = text[index]
                if character == "\\" and index + 1 < len(text):
                    index += 2
                    continue
                if character in "\r\n":
                    break
                if character == "(":
                    depth += 1
                elif character == ")":
                    if depth == 0:
                        target_end = index
                        link_end = index + 1
                        break
                    depth -= 1
                elif character in " \t" and depth == 0:
                    target_end = index
                    link_end = _markdown_title_end(text, index)
                    break
                index += 1
        if target_end is None or link_end is None or target_end <= target_start:
            ambiguous = True
            continue
        targets.append(
            MarkdownTarget(
                full_span=(opener.start(), link_end),
                target_span=(target_start, target_end),
                value=_markdown_unescape(text[target_start:target_end]),
                angle_wrapped=angle_wrapped,
            )
        )
    return tuple(targets), ambiguous


def _public_markdown_target(target: str) -> bool:
    normalized = target.strip()
    if normalized.startswith("<") and normalized.endswith(">"):
        normalized = normalized[1:-1].strip()
    if normalized.startswith("#") and not any(
        character.isspace() for character in normalized
    ):
        return True
    if not normalized.casefold().startswith("https://") or any(
        character.isspace() for character in normalized
    ):
        return False
    try:
        parsed = urlsplit(normalized)
    except ValueError:
        return False
    return bool(parsed.hostname) and not parsed.username and not parsed.password


def _decode_local_reference(value: str) -> str | None:
    if AMBIGUOUS_PERCENT_ESCAPE_RE.search(value):
        return None
    try:
        decoded = unquote(value, errors="strict")
    except (UnicodeDecodeError, ValueError):
        return None
    if any(ord(character) < 32 or ord(character) == 127 for character in decoded):
        return None
    if AMBIGUOUS_PERCENT_ESCAPE_RE.search(decoded):
        return None
    return decoded


def _strip_line_suffix(value: str) -> tuple[str, str] | None:
    match = re.search(r":(?P<line>\d+)$", value)
    if match is None:
        return value, ""
    if int(match.group("line")) <= 0:
        return None
    return value[: match.start()], match.group(0)


def _classify_local_reference(
    candidate: str, project_root: object | None
) -> LocalReferenceDecision:
    normalized = candidate.strip()
    if normalized.startswith("<") and normalized.endswith(">"):
        normalized = normalized[1:-1].strip()
    if not normalized:
        return LocalReferenceDecision(LOCAL_REFERENCE_FORMAT)
    if normalized.startswith("#"):
        return LocalReferenceDecision(LOCAL_REFERENCE_NONE)
    if normalized.casefold().startswith(("http://", "https://")):
        return LocalReferenceDecision(LOCAL_REFERENCE_NONE)
    if DANGEROUS_URI_SCHEME_RE.match(normalized):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    if (
        re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", normalized)
        and not normalized.casefold().startswith("file:")
        and not WINDOWS_PATH_RE.fullmatch(normalized)
    ):
        return LocalReferenceDecision(
            LOCAL_REFERENCE_UNSAFE if "://" in normalized else LOCAL_REFERENCE_FORMAT
        )

    is_file_uri = normalized.casefold().startswith("file:")
    line_suffix = ""
    if is_file_uri:
        try:
            parsed = urlsplit(normalized)
        except ValueError:
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        if (
            parsed.scheme.casefold() != "file"
            or parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or not parsed.path.startswith("/")
        ):
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        decoded = _decode_local_reference(parsed.path)
        if decoded is None:
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        path_text = url2pathname(decoded)
    else:
        stripped = _strip_line_suffix(normalized)
        if stripped is None:
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        encoded_path, line_suffix = stripped
        decoded = _decode_local_reference(encoded_path)
        if decoded is None:
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        path_text = decoded

    if not path_text:
        return LocalReferenceDecision(LOCAL_REFERENCE_FORMAT)
    if DANGEROUS_URI_SCHEME_RE.match(path_text):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    if "?" in path_text or "#" in path_text:
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    windows_home = os.name == "nt" and path_text.startswith("~\\")
    if os.name != "nt" and ("\\" in path_text or WINDOWS_PATH_RE.fullmatch(path_text)):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    if path_text.startswith("//"):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)

    segment_text = path_text
    if segment_text.startswith("~/") or windows_home:
        segment_text = segment_text[2:]
    elif segment_text.startswith("/"):
        segment_text = segment_text[1:]
    segments = re.split(r"[\\/]" if os.name == "nt" else r"/", segment_text)
    if any(segment in {"", ".."} for segment in segments):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    format_only = any(segment == "." for segment in segments)

    expanded = (
        os.path.expanduser(path_text)
        if path_text.startswith("~/") or windows_home
        else path_text
    )
    path = Path(expanded)
    if any(part in {"", ".."} for part in path.parts):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    format_only = format_only or any(part == "." for part in path.parts)
    if project_root is None:
        if path.is_absolute() or path_text.startswith("~/") or is_file_uri:
            return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
        if format_only:
            return LocalReferenceDecision(LOCAL_REFERENCE_FORMAT, path.as_posix())
        return LocalReferenceDecision(
            LOCAL_REFERENCE_SAFE, f"{path.as_posix()}{line_suffix}"
        )

    try:
        root = Path(str(project_root)).resolve(strict=False)
        resolved = (
            path.resolve(strict=False)
            if path.is_absolute()
            else (root / path).resolve(strict=False)
        )
        relative = resolved.relative_to(root)
    except (OSError, RuntimeError, ValueError):
        return LocalReferenceDecision(LOCAL_REFERENCE_UNSAFE)
    if relative == Path(".") or format_only:
        return LocalReferenceDecision(LOCAL_REFERENCE_FORMAT, relative.as_posix())
    return LocalReferenceDecision(
        LOCAL_REFERENCE_SAFE, f"{relative.as_posix()}{line_suffix}"
    )


def _looks_like_local_reference(candidate: str) -> bool:
    path_text = re.sub(r":\d+$", "", candidate.strip())
    segments = path_text.split("/")
    return bool(
        path_text.startswith(("./", "../"))
        or re.search(r":\d+$", candidate)
        or (segments and segments[0].casefold() in COMMON_REPOSITORY_PATH_ROOTS)
        or (segments and "." in segments[-1])
    )


def _inline_reference_decision(
    value: str, project_root: object | None
) -> LocalReferenceDecision:
    if HTTP_ROUTE_RE.fullmatch(value.strip()) or _public_markdown_target(value):
        return LocalReferenceDecision(LOCAL_REFERENCE_NONE)
    stripped = value.strip()
    if stripped.casefold().startswith("http://"):
        return LocalReferenceDecision(LOCAL_REFERENCE_FORMAT)
    if not (
        stripped.casefold().startswith("file:")
        or stripped.startswith(("/", "~/", "./", "../"))
        or "\\" in stripped
        or WINDOWS_PATH_RE.fullmatch(stripped)
        or RELATIVE_PATH_TOKEN_RE.fullmatch(stripped)
        or SINGLE_FILE_TOKEN_RE.fullmatch(stripped)
    ):
        return LocalReferenceDecision(LOCAL_REFERENCE_NONE)
    return _classify_local_reference(stripped, project_root)


def _report_reference_analysis(
    text: str, project_root: object | None
) -> ReportReferenceAnalysis:
    fatal = False
    advisory = False
    safe_spans: list[tuple[int, int]] = []
    if DANGEROUS_URI_SCHEME_ANY_RE.search(html_unescape(text)):
        fatal = True

    markdown_targets, ambiguous_markdown = _markdown_targets(text)
    if ambiguous_markdown:
        fatal = True
    for target_match in markdown_targets:
        target = target_match.value
        if _public_markdown_target(target):
            continue
        if target.strip().casefold().startswith("http://"):
            advisory = True
            continue
        decision = _classify_local_reference(target, project_root)
        if decision.status == LOCAL_REFERENCE_SAFE:
            safe_spans.append(target_match.target_span)
            if decision.normalized is not None and _contains_sensitive_report_value(
                decision.normalized
            ):
                fatal = True
        elif decision.status == LOCAL_REFERENCE_UNSAFE:
            fatal = True
        else:
            advisory = True
            if decision.normalized is not None:
                safe_spans.append(target_match.target_span)
                if _contains_sensitive_report_value(decision.normalized):
                    fatal = True

    for match in INLINE_CODE_RE.finditer(text):
        decision = _inline_reference_decision(match.group("value"), project_root)
        if decision.status == LOCAL_REFERENCE_SAFE:
            safe_spans.append(match.span("value"))
            if decision.normalized is not None and _contains_sensitive_report_value(
                decision.normalized
            ):
                fatal = True
        elif decision.status == LOCAL_REFERENCE_UNSAFE:
            fatal = True
        elif decision.status == LOCAL_REFERENCE_FORMAT:
            advisory = True
            if decision.normalized is not None:
                safe_spans.append(match.span("value"))
                if _contains_sensitive_report_value(decision.normalized):
                    fatal = True

    prose = _blank_spans(text, tuple(target.full_span for target in markdown_targets))
    prose = _blank_matches(prose, INLINE_CODE_RE)
    if any(
        match.group(0).casefold().startswith("http://")
        for match in URL_CANDIDATE_RE.finditer(text)
    ):
        advisory = True
    prose = _blank_matches(prose, URL_CANDIDATE_RE)
    prose = _blank_matches(prose, HTTP_ROUTE_RE)
    if (
        FILE_URI_RE.search(prose)
        or WINDOWS_PATH_RE.search(prose)
        or HOME_PATH_RE.search(prose)
    ):
        fatal = True
    for match in UNIX_ABSOLUTE_PATH_RE.finditer(prose):
        candidate = match.group(0)
        if candidate.startswith(
            (
                "/Users/",
                "/home/",
                "/tmp/",
                "/var/",
                "/etc/",
                "/opt/",
                "/usr/",
                "/private/",
            )
        ):
            fatal = True
    for match in RELATIVE_PATH_TOKEN_RE.finditer(prose):
        candidate = match.group("path")
        if "/" in candidate and _looks_like_local_reference(candidate):
            advisory = True
    if project_root is not None:
        root = Path(str(project_root))
        for match in SINGLE_FILE_TOKEN_RE.finditer(prose):
            if (root / re.sub(r":\d+$", "", match.group("path"))).exists():
                advisory = True
    return ReportReferenceAnalysis(fatal, advisory, tuple(safe_spans))


def _normalize_safe_local_references(text: str, project_root: object) -> str | None:
    replacements: list[tuple[int, int, str]] = []
    analysis = _report_reference_analysis(text, project_root)
    if analysis.fatal or analysis.advisory:
        return None
    markdown_targets, ambiguous_markdown = _markdown_targets(text)
    if ambiguous_markdown:
        return None
    for target_match in markdown_targets:
        target = target_match.value
        decision = _classify_local_reference(target, project_root)
        if decision.status == LOCAL_REFERENCE_SAFE and decision.normalized is not None:
            replacement = decision.normalized
            if any(character.isspace() for character in replacement) and not (
                target_match.angle_wrapped
            ):
                replacement = f"<{replacement}>"
            replacements.append((*target_match.target_span, replacement))
    for match in INLINE_CODE_RE.finditer(text):
        decision = _inline_reference_decision(match.group("value"), project_root)
        if decision.status == LOCAL_REFERENCE_SAFE and decision.normalized is not None:
            replacements.append((*match.span("value"), decision.normalized))
    normalized = text
    for start, end, replacement in sorted(replacements, reverse=True):
        normalized = normalized[:start] + replacement + normalized[end:]
    return normalized


def _bounded_report_value(
    value: object,
    fallback: str,
    limit: int = MAX_REPORT_FIELD_CHARS,
    project_root: object | None = REFERENCE_ROOT_UNSET,
) -> str:
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if project_root is not REFERENCE_ROOT_UNSET and text:
        normalized = _normalize_safe_local_references(text, project_root)
        text = normalized or ""
    if not text or _contains_sensitive_report_value(text):
        text = fallback
    if len(text) <= limit:
        return text
    markdown_targets, ambiguous_markdown = _markdown_targets(text)
    if (
        markdown_targets
        or ambiguous_markdown
        or INLINE_CODE_RE.search(text)
        or "`" in text
        or URL_CANDIDATE_RE.search(text)
    ):
        return fallback
    return text[: limit - 3].rstrip() + "..."


def _bounded_attempt_report_value(
    value: object,
    fallback: str,
    limit: int = MAX_REPORT_FIELD_CHARS,
    project_root: object | None = REFERENCE_ROOT_UNSET,
) -> str:
    return _bounded_report_value(value, fallback, limit, project_root).replace("|", "/")


def _concise_report_sections(
    message: object, project_root: object | None = None
) -> tuple[dict[str, list[str]] | None, str]:
    if not isinstance(message, str):
        return None, "response is not text"
    reference_analysis = _report_reference_analysis(message, project_root)
    if reference_analysis.fatal or _contains_sensitive_report_value(
        message, reference_analysis.safe_spans
    ):
        return None, REPORT_SAFETY_ISSUE
    if reference_analysis.advisory:
        return None, REPORT_REFERENCE_FORMAT_ISSUE
    lines = [line.strip() for line in message.splitlines()]
    if lines.count("# Troubleshooting Report") != 1:
        return None, "report requires exactly one `# Troubleshooting Report` title"
    title_position = lines.index("# Troubleshooting Report")
    actual_headings = [
        line for line in lines[title_position + 1 :] if line.startswith("## ")
    ]
    expected_headings = list(REPORT_HEADINGS)
    if actual_headings not in (
        expected_headings,
        [*expected_headings, OPTIONAL_REPORT_HEADING],
    ):
        for heading in expected_headings:
            if heading not in actual_headings:
                return None, f"missing required heading `{heading}`"
        return None, "report headings are duplicated, reordered, or unsupported"

    positions = [
        lines.index(heading, title_position + 1) for heading in actual_headings
    ]
    positions.append(len(lines))
    sections: dict[str, list[str]] = {}
    for index, position in enumerate(positions[:-1]):
        heading = actual_headings[index]
        section_lines = [
            line for line in lines[position + 1 : positions[index + 1]] if line
        ]
        if not _substantive_report_value(" ".join(section_lines)):
            return None, f"section `{heading}` is not substantive"
        sections[heading] = section_lines

    classification_pattern = re.compile(
        r"^-\s*Classification:\s*(?P<classification>[A-Z_-]+)$"
    )
    classifications = [
        match.group("classification")
        for line in sections["## Outcome"]
        if (match := classification_pattern.fullmatch(line))
    ]
    if len(classifications) != 1 or classifications[0] not in GENERAL_REPORT_OUTCOMES:
        return None, "Outcome requires one supported `- Classification:` line"
    classification = classifications[0]

    required_fields = {
        "## Outcome": (
            "- Confidence:",
            "- Fixed scope:",
            "- Current state:",
        ),
        "## Root Cause And Fix": ("- Root cause:", "- Changes made:"),
        "## Verification": ("- Verified:", "- Not verified:"),
        "## Next Action": ("- Owner:", "- Action:", "- Done when:"),
    }
    values: dict[str, str] = {}
    for heading, prefixes in required_fields.items():
        for prefix in prefixes:
            if prefix == "- Confidence:":
                matches = [
                    line[len(prefix) :].strip()
                    for line in sections[heading]
                    if line.casefold().startswith(prefix.casefold())
                ]
                value = matches[0] if len(matches) == 1 else None
            else:
                value = _prefixed_report_value(sections[heading], prefix)
            if value is None:
                return None, f"{heading} requires one substantive `{prefix}` line"
            values[prefix] = value

    confidence = values["- Confidence:"]
    if confidence not in REPORT_CONFIDENCE_VALUES:
        return None, "Confidence must be High, Medium, Low, or Unknown"

    if classification in {"DIAGNOSED-FIXED", "VERIFIED_FIXED"}:
        fixed_scope = values["- Fixed scope:"]
        root_cause = values["- Root cause:"]
        changes = values["- Changes made:"]
        verified = values["- Verified:"]
        if any(
            INSUFFICIENT_PASS_DETAIL_RE.search(value)
            for value in (fixed_scope, root_cause, verified)
        ):
            return None, f"{classification} requires affirmative scoped causal proof"
        if re.search(
            r"(?i)\b(?:no|not)\s+(?:owner-correct\s+)?(?:change|changes|repair|fix)\b",
            changes,
        ):
            return None, f"{classification} requires an applied owner-correct repair"
        if re.search(
            r"(?i)\b(?:planned|proposed|pending|unapplied|not\s+yet\s+applied|"
            r"awaiting\s+(?:implementation|repair))\b",
            changes,
        ):
            return None, f"{classification} requires an applied owner-correct repair"
    if (
        classification == "VERIFIED_FIXED"
        and values["- Not verified:"] != VERIFIED_NO_GAP
    ):
        return None, (
            "VERIFIED_FIXED requires `- Not verified: " + VERIFIED_NO_GAP + "`"
        )
    return sections, ""


def _general_report_complete(
    message: object, project_root: object | None = None
) -> tuple[bool, str]:
    sections, issue = _concise_report_sections(message, project_root)
    return sections is not None, issue


def _trusted_report_state_recovery(report_issue: str) -> str:
    return "\n".join(
        [
            "Troubleshoot reporting state must be resolved before this turn can stop.",
            f"Current state issue: {_public_reason(report_issue)}.",
            "Do not call tools or rewrite private state speculatively. Preserve the "
            "state and follow the stated recovery action.",
        ]
    )


def _report_state_write_failure() -> dict[str, Any]:
    return _stop(
        "Troubleshoot stopped because its private report status could not be recorded.",
        warning=(
            "Troubleshoot stopped at a trusted reporting-state boundary. The "
            "assistant response was not repeated. Preserve the private state and "
            "start a fresh Codex session before invoking $troubleshoot again."
        ),
    )


def _general_fallback_report(report_issue: str) -> str:
    issue = _bounded_report_value(
        _public_reason(report_issue),
        "The assistant response could not be accepted safely.",
        limit=120,
    )
    return "\n".join(
        [
            "# Troubleshooting Report",
            "## Outcome",
            "- Classification: UNRESOLVED",
            "- Confidence: Unknown",
            "- Fixed scope: No target repair is claimed by this safety fallback.",
            "- Current state: Reporting stopped at the redaction or trusted-state boundary.",
            "## Root Cause And Fix",
            f"- Root cause: The report could not be accepted safely because {issue}",
            "- Changes made: No target mutation was performed by the reporting fallback.",
            "## Verification",
            "- Verified: The hook detected the reporting safety boundary.",
            "- Not verified: Target diagnosis, repair, and runtime state remain unverified.",
            "## Next Action",
            "- Owner: User and troubleshooting agent",
            "- Action: Review the omitted evidence and resume with a redacted report.",
            "- Done when: A public-safe report accurately states the target outcome.",
        ]
    )


def _report_classification(sections: dict[str, list[str]]) -> str:
    prefix = "- Classification:"
    return next(
        line[len(prefix) :].strip()
        for line in sections["## Outcome"]
        if line.startswith(prefix)
    )


def _report_complete(
    message: object, state: GuardState, project_root: object | None = None
) -> tuple[bool, str]:
    if not isinstance(message, str) or REPORT_MARKER not in message:
        return False, f"missing `{REPORT_MARKER}`"
    sections, issue = _concise_report_sections(message, project_root)
    if sections is None:
        return False, issue
    markers = [line for line in sections["## Outcome"] if line == f"- {REPORT_MARKER}"]
    if markers != [f"- {REPORT_MARKER}"]:
        return False, f"Outcome requires exactly one `- {REPORT_MARKER}` line"
    classification = _report_classification(sections)
    if classification not in (
        "UNRESOLVED",
        "BLOCKED_MISSING_EVIDENCE",
        "DIAGNOSED_NOT_FIXED",
    ):
        return False, "Outcome lacks a supported unresolved classification"
    stop_trigger_lines = [
        line.removeprefix("- Stop trigger:").strip()
        for line in sections["## Outcome"]
        if line.startswith("- Stop trigger:")
    ]
    if stop_trigger_lines != [state.stop_trigger]:
        return False, f"Outcome requires exact stop trigger `{state.stop_trigger}`"

    data = state.data or {}
    blocker = _prefixed_report_value(sections["## Root Cause And Fix"], "- Root cause:")
    expected_blocker = _bounded_report_value(
        data.get("blocker_summary"),
        "The recorded blocker remains unresolved.",
        project_root=project_root,
    )
    if blocker != expected_blocker:
        return False, "Root cause must exactly match the bounded marker-derived blocker"
    blocker_key = _prefixed_report_value(
        sections["## Root Cause And Fix"], "- Blocker key:"
    )
    expected_blocker_key = _bounded_report_value(
        data.get("blocker_key"),
        "The recorded blocker source is unavailable.",
        project_root=project_root,
    )
    if blocker_key != expected_blocker_key:
        return False, "Blocker key must exactly match the bounded marker-derived value"

    attempts = data.get("attempts")
    if isinstance(attempts, list):
        legacy_evidence = False
        for index, attempt in enumerate(attempts, start=1):
            if not isinstance(attempt, dict):
                return False, f"{_attempt_label(index)} is not a valid attempt object"
            label = _attempt_label(index)
            fields = _attempt_report_fields(sections["## Root Cause And Fix"], label)
            if fields is None:
                return False, f"Root Cause And Fix requires marker-derived {label}"
            expected_remediation = _bounded_attempt_report_value(
                attempt.get("remediation"),
                "Remediation summary unavailable.",
                project_root=project_root,
            )
            expected_verification = _bounded_attempt_report_value(
                attempt.get("verification"),
                "Verification summary unavailable.",
                project_root=project_root,
            )
            if fields != (
                expected_remediation,
                expected_verification,
                attempt.get("result"),
            ):
                return False, f"{label} does not match its marker-derived fields"
            evidence = _evidence_report_value(sections["## Verification"], label)
            new_evidence = attempt.get("new_evidence")
            expected_evidence = (
                "Historical evidence summary unavailable."
                if new_evidence is None
                else _bounded_report_value(
                    new_evidence,
                    "Evidence summary unavailable.",
                    project_root=project_root,
                )
            )
            if evidence != expected_evidence:
                return (
                    False,
                    f"Verification requires marker-derived evidence for {label}",
                )
            if new_evidence is None:
                legacy_evidence = True
        if legacy_evidence and not any(
            LEGACY_EVIDENCE_NOTE in line for line in sections["## Verification"]
        ):
            return False, "Verification omits the historical marker limitation"
    return True, ""


def _fallback_report(
    state: GuardState,
    report_issue: str,
    project_root: object | None = None,
) -> str:
    data = state.data or {}
    attempts = data.get("attempts")
    attempt_lines: list[str] = []
    evidence_lines: list[str] = []
    legacy_evidence = False
    if isinstance(attempts, list):
        for index, attempt in enumerate(attempts, start=1):
            if not isinstance(attempt, dict):
                continue
            label = _attempt_label(index)
            attempt_lines.append(
                f"- {label} | Remediation: "
                f"{_bounded_attempt_report_value(attempt.get('remediation'), 'Remediation summary unavailable.', project_root=project_root)} | "
                f"Verification: {_bounded_attempt_report_value(attempt.get('verification'), 'Verification summary unavailable.', project_root=project_root)} | "
                f"Result: {_bounded_report_value(attempt.get('result'), 'Result unavailable.', limit=40, project_root=project_root)}"
            )
            new_evidence = attempt.get("new_evidence")
            if new_evidence is None:
                legacy_evidence = True
                evidence = "Historical evidence summary unavailable."
            else:
                evidence = _bounded_report_value(
                    new_evidence,
                    "Evidence summary unavailable.",
                    project_root=project_root,
                )
            evidence_lines.append(f"- {label} | Evidence: {evidence}")
    if legacy_evidence:
        evidence_lines.append(f"- {LEGACY_EVIDENCE_NOTE}")

    blocker = _bounded_report_value(
        data.get("blocker_summary"),
        "The recorded blocker remains unresolved.",
        project_root=project_root,
    )
    blocker_key = _bounded_report_value(
        data.get("blocker_key"),
        "The recorded blocker source is unavailable.",
        project_root=project_root,
    )
    return "\n".join(
        [
            "# Troubleshooting Report",
            "## Outcome",
            "- Classification: UNRESOLVED",
            "- Confidence: Unknown",
            "- Fixed scope: No fixed scope was proven before budget exhaustion.",
            ("- Current state: The issue is in Unresolved-queue; independent work may continue."
             if state.issue_attempts is not None else
             "- Current state: The bounded tranche is exhausted; further tools are denied."),
            f"- {REPORT_MARKER}",
            f"- Stop trigger: {state.stop_trigger or 'unknown'}",
            "## Root Cause And Fix",
            f"- Root cause: {blocker}",
            f"- Blocker key: {blocker_key}",
            *attempt_lines,
            "- Changes made: Marker-recorded attempts did not remove the blocker.",
            "## Verification",
            "- Verified: The recorded attempts retained the same bounded blocker.",
            *evidence_lines,
            "- Not verified: A durable repair and end-to-end recovery remain unverified.",
            "## Next Action",
            "- Owner: User",
            "- Action: Review retained evidence and plan reimplementation without resetting attempts.",
            "- Done when: The unresolved issue has an evidence-backed reimplementation plan.",
        ]
    )


def _validated_fallback_report(
    state: GuardState,
    report_issue: str,
    project_root: object | None = None,
) -> str:
    report = _fallback_report(state, report_issue, project_root)
    complete, _ = _report_complete(report, state, project_root)
    if complete:
        return report
    return _general_fallback_report(
        "the exhausted marker could not be rendered as a public-safe report"
    )


def _parse_troubleshoot_invocation(prompt: object) -> TroubleshootInvocation | None:
    if not isinstance(prompt, str):
        return None
    stripped = prompt.lstrip()
    skill_name = "$troubleshoot"
    if not stripped.startswith(skill_name):
        return None
    if len(stripped) > len(skill_name) and not stripped[len(skill_name)].isspace():
        return None

    supplied: dict[str, int] = {}
    remainder = stripped[len(skill_name) :]
    for match in re.finditer(r"\S+", remainder):
        token = match.group(0)
        known_prefix = token.startswith("--attempt-limit") or token.startswith(
            "--time-limit-minutes"
        )
        if not known_prefix:
            break
        if len(token) > 64:
            raise GuardStateError("budget flag is too long")
        parsed = re.fullmatch(
            r"--(?P<name>attempt-limit|time-limit-minutes)=(?P<value>[0-9]+)",
            token,
        )
        if parsed is None:
            raise GuardStateError(
                "budget flags must use --attempt-limit=N or --time-limit-minutes=N"
            )
        name = parsed.group("name")
        if name in supplied:
            raise GuardStateError(f"duplicate --{name} budget flag")
        value = int(parsed.group("value"))
        if name == "attempt-limit":
            _attempt_limit(value)
        else:
            _time_limit(value)
        supplied[name] = value
    return TroubleshootInvocation(
        attempt_limit=supplied.get("attempt-limit"),
        time_limit_minutes=supplied.get("time-limit-minutes"),
        supplied_fields=frozenset(supplied),
    )


def _turn_hash(payload: dict[str, Any]) -> str:
    turn_id = payload.get("turn_id")
    if not isinstance(turn_id, str) or not turn_id or len(turn_id) > 256:
        raise GuardStateError("UserPromptSubmit turn_id is required for authorization")
    return hashlib.sha256(turn_id.encode("utf-8")).hexdigest()


def _begin_report_obligation(
    payload: dict[str, Any], obligation: ReportObligationState
) -> ReportObligationState:
    if obligation.kind == "invalid":
        raise GuardStateError(
            "report obligation is invalid"
            + (f": {obligation.reason}" if obligation.reason else "")
        )
    if _report_obligation_active(obligation):
        return obligation
    bindings = _payload_binding_hashes(payload)
    if bindings is None:
        raise GuardStateError("session and workspace bindings are required")
    return _write_report_obligation_data(
        payload,
        {
            "schema": REPORT_OBLIGATION_SCHEMA,
            "workspace_hash": bindings[0],
            "session_hash": bindings[1],
            "turn_hash": _turn_hash(payload),
            "status": "active",
        },
    )


def _update_report_obligation(
    payload: dict[str, Any],
    obligation: ReportObligationState,
    *,
    status: str | None = None,
) -> ReportObligationState:
    if obligation.kind != "valid" or not isinstance(obligation.data, dict):
        raise GuardStateError("a valid report obligation is required")
    data = json.loads(json.dumps(obligation.data))
    if status is not None:
        data["status"] = status
    return _write_report_obligation_data(payload, data)


def _report_turn_matches(
    payload: dict[str, Any], obligation: ReportObligationState
) -> bool:
    if not _report_obligation_active(obligation):
        return True
    try:
        current_turn_hash = _turn_hash(payload)
    except GuardStateError:
        return False
    return current_turn_hash == (obligation.data or {}).get("turn_hash")


def _authorization_base_data(
    payload: dict[str, Any], authorization: AuthorizationState
) -> dict[str, Any]:
    if authorization.kind == "valid" and authorization.data is not None:
        return json.loads(json.dumps(authorization.data))
    if authorization.kind == "invalid":
        raise GuardStateError(
            "authorization sidecar is invalid"
            + (f": {authorization.reason}" if authorization.reason else "")
        )
    bindings = _payload_binding_hashes(payload)
    if bindings is None:
        raise GuardStateError("session and workspace bindings are required")
    return {
        "schema": AUTHORIZATION_SCHEMA,
        "workspace_hash": bindings[0],
        "session_hash": bindings[1],
        "current": None,
        "pending": None,
        "terminal": None,
    }


def _profile_from_authorization(
    authorization: AuthorizationState,
) -> tuple[int, int, str | None]:
    if authorization.kind == "valid":
        current = (authorization.data or {}).get("current")
        if isinstance(current, dict):
            return (
                int(current["attempt_limit"]),
                _time_limit(current["time_limit_minutes"]),
                str(current["authorization_id"]),
            )
    return DEFAULT_ATTEMPT_LIMIT, DEFAULT_TIME_LIMIT_MINUTES, None


def _new_authorization_record(
    payload: dict[str, Any], attempt_limit: int, time_limit_minutes: int | None
) -> dict[str, Any]:
    return {
        "authorization_id": secrets.token_hex(16),
        "attempt_limit": _attempt_limit(attempt_limit),
        "time_limit_minutes": _time_limit(time_limit_minutes),
        "issued_turn_hash": _turn_hash(payload),
    }


def _save_current_profile(
    payload: dict[str, Any],
    authorization: AuthorizationState,
    attempt_limit: int,
    time_limit_minutes: int | None,
) -> AuthorizationState:
    data = _authorization_base_data(payload, authorization)
    data["current"] = _new_authorization_record(
        payload, attempt_limit, time_limit_minutes
    )
    data["pending"] = None
    data["terminal"] = None
    return _write_authorization_data(payload, data)


def _save_pending_profile(
    payload: dict[str, Any],
    authorization: AuthorizationState,
    state: GuardState,
    attempt_limit: int,
    time_limit_minutes: int | None,
    mode: str,
) -> AuthorizationState:
    if state.kind != "valid" or state.data is None:
        raise GuardStateError("a valid marker is required for a pending budget change")
    data = _authorization_base_data(payload, authorization)
    pending = _new_authorization_record(payload, attempt_limit, time_limit_minutes)
    pending.update(
        {
            "mode": mode,
            "expected_marker_digest": _marker_core_digest(state.data),
            "previous_blocker_key": state.data["blocker_key"],
            "previous_tranche": state.data["tranche"],
            "previous_started_at": state.data["started_at"],
        }
    )
    data["pending"] = pending
    return _write_authorization_data(payload, data)


def _pending_transition_issue(
    state: GuardState, authorization: AuthorizationState
) -> str | None:
    if authorization.kind != "valid":
        return "pending authorization requires a valid authorization sidecar"
    if state.kind == "missing":
        return "the remediation marker is missing from current.md"
    if state.kind == "invalid":
        return "the remediation marker is invalid" + (
            f": {state.reason}" if state.reason else ""
        )
    if state.kind != "valid" or state.data is None:
        return "pending authorization requires a valid remediation marker"
    pending = (authorization.data or {}).get("pending")
    if not isinstance(pending, dict):
        return None
    try:
        slot = _marker_authorization_slot(state.data, authorization)
    except GuardStateError as exc:
        return _public_reason(str(exc))
    if slot != "pending":
        return "pending authorization has not yet been applied to current.md"

    if pending["mode"] == "resize_active":
        if _marker_core_digest(state.data) != pending["expected_marker_digest"]:
            return (
                "active resize must preserve the blocker, tranche, ledger, "
                "counters, lifecycle, and timestamps"
            )
        return None

    if (
        state.data.get("status") != "active"
        or state.data.get("attempts") != []
        or state.data.get("active_seconds") != 0
        or state.data.get("stop_trigger") is not None
        or state.data.get("started_at") == pending.get("previous_started_at")
    ):
        return "a fresh tranche requires active empty state and fresh counters"
    same_blocker = state.data.get("blocker_key") == pending["previous_blocker_key"]
    if same_blocker:
        if (
            state.data.get("tranche") != pending["previous_tranche"] + 1
            or state.data.get("override_summary") is None
        ):
            return (
                "same-blocker continuation requires the next tranche and a "
                "continuation-only override_summary"
            )
    elif (
        state.data.get("tranche") != 1 or state.data.get("override_summary") is not None
    ):
        return (
            "a causally independent blocker requires tranche 1 and a null "
            "override_summary"
        )
    return None


def _promote_pending_authorization(
    payload: dict[str, Any], authorization: AuthorizationState
) -> AuthorizationState:
    data = _authorization_base_data(payload, authorization)
    pending = data.get("pending")
    if not isinstance(pending, dict):
        return authorization
    data["current"] = {
        field: pending[field]
        for field in (
            "authorization_id",
            "attempt_limit",
            "time_limit_minutes",
            "issued_turn_hash",
        )
    }
    data["pending"] = None
    data["terminal"] = None
    return _write_authorization_data(payload, data)


def _ensure_terminal_lock(
    payload: dict[str, Any],
    state: GuardState,
    authorization: AuthorizationState,
) -> AuthorizationState:
    if state.kind != "valid" or state.data is None or not state.exhausted:
        return authorization
    if authorization.kind == "invalid":
        return authorization
    if authorization.kind == "valid" and isinstance(
        (authorization.data or {}).get("terminal"), dict
    ):
        return authorization
    data = _authorization_base_data(payload, authorization)
    data["terminal"] = {
        "marker_digest": _marker_core_digest(state.data),
        "blocker_key": state.data["blocker_key"],
        "tranche": state.data["tranche"],
    }
    return _write_authorization_data(payload, data)


def _prompt_context(message: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": message,
        }
    }


def _profile_context(
    attempt_limit: int,
    time_limit_minutes: int | None,
    authorization_id: str | None,
) -> str:
    marker_id = "null" if authorization_id is None else authorization_id
    return (
        "Troubleshoot remediation profile for this session: "
        f"attempt_limit={attempt_limit}, "
        f"time_limit_minutes={json.dumps(time_limit_minutes)}, "
        f"budget_authorization_id={marker_id}. New markers must use schema "
        f"{SCHEMA} and these exact values."
    )


def _pending_context(
    pending: dict[str, Any],
    issue: str | None = None,
    state_kind: str | None = None,
) -> str:
    issue_context = (
        "Pending authorization cannot be promoted: "
        + _bounded_report_value(
            _public_reason(issue), "invalid marker state", limit=160
        )
        + ". "
        if issue
        else ""
    )
    patch_contract = (
        "Use one exact apply_patch targeting only the advertised current.md: "
        "*** Update File when it exists, or *** Add File only when it is absent. "
        "Delete File and Delete/Add replacement are denied. "
    )
    if pending["mode"] == "resize_active":
        if issue and state_kind == "missing":
            action = (
                "Before another tool call, restore the exact pre-resize canonical "
                "marker in current.md; the sidecar cannot reconstruct a deleted "
                "marker. If unavailable, request a fresh user-authorized troubleshoot "
                "session; do not reset or invent blocker state."
            )
        elif issue:
            action = (
                "Before another tool call, repair the exact advertised current.md: "
                "Restore every non-profile field to its exact pre-resize value and "
                "apply the authorized profile change atomically; do not reset or "
                "invent blocker state."
            )
        else:
            action = (
                "Before another tool call, update only attempt_limit, "
                "time_limit_minutes, and budget_authorization_id in the exact "
                "advertised current.md marker; preserve its blocker, tranche, "
                "attempt ledger, counters, lifecycle, and timestamps."
            )
    else:
        action = (
            "Replace the prior terminal marker with one complete canonical fresh "
            "active marker: blocker_key/public-safe blocker_summary; attempts=[]; "
            "active_seconds=0; fresh started_at; status=active; stop_trigger=null. "
            "Same: same key, tranche+1, continuation override_summary. Independent: "
            "new key, tranche=1, override_summary=null."
        )
    return (
        f"{issue_context}{patch_contract}{action} schema={SCHEMA}; "
        f"attempt_limit={pending['attempt_limit']}; "
        f"time_limit_minutes={json.dumps(pending['time_limit_minutes'])}; "
        f"budget_authorization_id={pending['authorization_id']}."
    )


def _pending_prompt_context(
    pending: dict[str, Any],
    issue: str | None = None,
    state_kind: str | None = None,
) -> str:
    issue_text = _public_reason(issue) if issue else ""
    if "missing:" in issue_text:
        missing_fields = issue_text.split("missing:", 1)[1]
        issue_text = "remediation marker is invalid: missing:" + missing_fields
    issue_context = (
        "Invalid: "
        + _bounded_report_value(issue_text, "invalid marker state", limit=96)
        + ". "
        if issue
        else ""
    )
    if pending["mode"] == "resize_active":
        if issue and state_kind == "missing":
            action = (
                "The sidecar cannot reconstruct a deleted marker; restore exact "
                "pre-resize current.md or start a fresh user-authorized troubleshoot "
                "session; do not reset or invent state."
            )
        elif issue:
            action = (
                "Restore every non-profile field in current.md; apply the authorized "
                "profile change atomically."
            )
        else:
            action = (
                "Before another tool call, change only attempt_limit, "
                "time_limit_minutes, budget_authorization_id in current.md; preserve "
                "its blocker, tranche, attempt ledger, counters, lifecycle, timestamps."
            )
    elif issue:
        action = (
            "Repair active current.md fields=blocker_key|blocker_summary|tranche|"
            "override_summary|attempts|active_seconds|started_at|status|stop_trigger."
        )
    else:
        action = (
            "Replace prior terminal marker with complete canonical fresh active "
            "marker: blocker_key=prior/new;blocker_summary=public-safe;tranche=+1/1;"
            "override_summary=continuation/null;attempts=[];active_seconds=0;"
            "started_at=new;status=active;stop_trigger=null."
        )
    return (
        f"{issue_context}{action} schema={SCHEMA};"
        f"attempt_limit={pending['attempt_limit']};"
        f"time_limit_minutes={json.dumps(pending['time_limit_minutes'])};"
        f"budget_authorization_id={pending['authorization_id']}."
    )


def evaluate_user_prompt(
    payload: dict[str, Any],
    state: GuardState,
    authorization: AuthorizationState,
    report_obligation: ReportObligationState,
) -> dict[str, Any]:
    try:
        invocation = _parse_troubleshoot_invocation(payload.get("prompt"))
    except GuardStateError as exc:
        return {"decision": "block", "reason": _public_reason(str(exc))}

    if invocation is not None:
        try:
            report_obligation = _begin_report_obligation(payload, report_obligation)
        except GuardStateError as exc:
            return {"decision": "block", "reason": _public_reason(str(exc))}

    report_notice = ""
    if _report_obligation_active(report_obligation):
        if _report_turn_matches(payload, report_obligation):
            report_notice = GENERAL_REPORT_NOTICE
        else:
            report_notice = (
                "An earlier troubleshoot report remains undelivered after an "
                "interrupted turn. Report that state before starting new work."
            )
    elif report_obligation.kind == "invalid":
        report_notice = (
            "The private troubleshoot report obligation is invalid"
            + (f": {report_obligation.reason}" if report_obligation.reason else "")
            + "."
        )

    def prompt_context(message: str) -> dict[str, Any]:
        combined = "\n".join(part for part in (report_notice, message) if part)
        if len(combined) > MAX_ADDITIONAL_CONTEXT_CHARS:
            return {
                "decision": "block",
                "reason": "Troubleshoot prompt context exceeds its safe bound.",
            }
        return _prompt_context(combined)

    pending = (
        (authorization.data or {}).get("pending")
        if authorization.kind == "valid"
        else None
    )
    if isinstance(pending, dict):
        return prompt_context(
            _pending_prompt_context(
                pending, _pending_transition_issue(state, authorization), state.kind
            )
        )

    if authorization.kind == "invalid":
        reason = "Troubleshoot budget authorization is invalid"
        if authorization.reason:
            reason += f": {authorization.reason}"
        if invocation is not None:
            return {"decision": "block", "reason": reason}
        return prompt_context(reason + ". Repair the private sidecar before use.")

    if state.kind == "invalid":
        reason = "Troubleshoot remediation marker requires exact repair"
        if state.reason:
            reason += f": {state.reason}"
        return prompt_context(
            reason + ". Repair the exact advertised current.md marker before applying "
            "any requested budget change."
        )

    current_attempts, current_minutes, current_id = _profile_from_authorization(
        authorization
    )
    requested_attempts = current_attempts
    requested_minutes = current_minutes
    supplied_fields: frozenset[str] = frozenset()
    if invocation is not None:
        supplied_fields = invocation.supplied_fields
        if supplied_fields and state.issue_profile is not None:
            requested_attempts = state.issue_profile["attempt_limit"]
            requested_minutes = state.issue_profile["time_limit_minutes"]
        if invocation.attempt_limit is not None:
            requested_attempts = invocation.attempt_limit
        if invocation.time_limit_minutes is not None:
            requested_minutes = invocation.time_limit_minutes

    if (
        state.kind == "missing"
        and authorization.kind == "valid"
        and isinstance((authorization.data or {}).get("terminal"), dict)
    ):
        try:
            authorization = _save_current_profile(
                payload,
                authorization,
                requested_attempts,
                requested_minutes,
            )
        except GuardStateError as exc:
            return {"decision": "block", "reason": _public_reason(str(exc))}
        current_attempts, current_minutes, current_id = _profile_from_authorization(
            authorization
        )
        return prompt_context(
            _profile_context(current_attempts, current_minutes, current_id)
        )

    if state.kind == "valid" and state.exhausted:
        try:
            updated = _save_pending_profile(
                payload,
                authorization,
                state,
                requested_attempts,
                requested_minutes,
                "next_tranche",
            )
        except GuardStateError as exc:
            return {"decision": "block", "reason": _public_reason(str(exc))}
        return prompt_context(_pending_prompt_context((updated.data or {})["pending"]))

    if invocation is None:
        if authorization.kind == "valid":
            return prompt_context(
                _profile_context(current_attempts, current_minutes, current_id)
            )
        return prompt_context("") if report_notice else {}

    if (
        state.kind == "valid"
        and state.data is not None
        and state.data["status"] in {"active", "resolved"}
    ):
        if not supplied_fields:
            return prompt_context(
                _profile_context(current_attempts, current_minutes, current_id)
            )
        consumed_attempts = state.issue_attempts if state.issue_attempts is not None else len(state.data["attempts"])
        consumed_seconds = state.issue_active_seconds if state.issue_active_seconds is not None else state.data["active_seconds"]
        if requested_attempts <= consumed_attempts:
            return {
                "decision": "block",
                "reason": (
                    "attempt_limit must remain strictly greater than the "
                    f"{consumed_attempts} completed attempts"
                ),
            }
        if requested_minutes is not None and requested_minutes * 60 <= consumed_seconds:
            return {
                "decision": "block",
                "reason": (
                    "time_limit_minutes must remain strictly above the "
                    f"{consumed_seconds} consumed active seconds"
                ),
            }
        try:
            updated = _save_pending_profile(
                payload,
                authorization,
                state,
                requested_attempts,
                requested_minutes,
                "resize_active",
            )
        except GuardStateError as exc:
            return {"decision": "block", "reason": _public_reason(str(exc))}
        return prompt_context(_pending_prompt_context((updated.data or {})["pending"]))

    if supplied_fields:
        try:
            updated = _save_current_profile(
                payload,
                authorization,
                requested_attempts,
                requested_minutes,
            )
        except GuardStateError as exc:
            return {"decision": "block", "reason": _public_reason(str(exc))}
        current = (updated.data or {})["current"]
        return prompt_context(
            _profile_context(
                current["attempt_limit"],
                current["time_limit_minutes"],
                current["authorization_id"],
            )
        )
    return prompt_context(
        _profile_context(current_attempts, current_minutes, current_id)
    )


def evaluate_pre_tool(
    payload: dict[str, Any],
    state: GuardState,
    authorization: AuthorizationState,
    report_obligation: ReportObligationState,
) -> dict[str, Any]:
    report_denial: dict[str, Any] | None = None
    if report_obligation.kind == "invalid":
        report_denial = _deny(
            "Troubleshoot reporting state is invalid"
            + (
                f": {_public_reason(report_obligation.reason)}"
                if report_obligation.reason
                else ""
            )
            + ". Preserve the private state and resolve this trusted-state "
            "boundary before calling another tool."
        )
    terminal = (
        (authorization.data or {}).get("terminal")
        if authorization.kind == "valid"
        else None
    )
    pending = (
        (authorization.data or {}).get("pending")
        if authorization.kind == "valid"
        else None
    )
    if isinstance(pending, dict):
        if _patch_updates_only_state(payload, state.state_file):
            return {}
        pending_context = _pending_context(
            pending, _pending_transition_issue(state, authorization), state.kind
        )
        return _deny(
            "A user-authorized troubleshoot budget update is pending. "
            + pending_context
        )
    if state.kind == "missing" and isinstance(terminal, dict):
        if _patch_updates_only_state(payload, state.state_file):
            return {}
        return _deny(
            "The exhausted tranche terminal lock remains active while its "
            "current.md marker is missing. Restore only that exact marker or wait "
            "for a new user instruction before another tool call."
        )
    if state.kind == "missing":
        return report_denial or {}
    if state.kind == "invalid":
        if _patch_updates_only_state(payload, state.state_file):
            return {}
        return _deny(
            "Remediation budget state is present but invalid"
            + (f": {state.reason}" if state.reason else "")
            + ". Repair only the exact advertised current.md marker before another "
            "tool call. Marker repair does not consume an attempt or exhaust the "
            "current blocker budget; resume only after the marker validates."
        )
    if not state.exhausted:
        return report_denial or {}
    if _patch_updates_only_state(payload, state.state_file):
        return {}
    return _deny(
        "Remediation budget exhausted. Stop all tool use and return the complete "
        f"troubleshooting report with `{REPORT_MARKER}`. A new user instruction is "
        "required before another bounded tranche."
    )


def _close_report_obligation(
    payload: dict[str, Any],
    report_obligation: ReportObligationState,
    status: str,
) -> None:
    if not _report_obligation_active(report_obligation):
        return
    _update_report_obligation(payload, report_obligation, status=status)


def _evaluate_general_report_stop(
    payload: dict[str, Any], report_obligation: ReportObligationState
) -> dict[str, Any]:
    if report_obligation.kind == "invalid":
        report_issue = "private report obligation is invalid" + (
            f": {report_obligation.reason}" if report_obligation.reason else ""
        )
        if payload.get("stop_hook_active"):
            return _stop(
                "Troubleshoot reporting state remained invalid after one recovery request.",
                warning=_general_fallback_report(report_issue),
            )
        return {
            "decision": "block",
            "reason": _trusted_report_state_recovery(report_issue),
        }
    if not _report_obligation_active(report_obligation):
        return {"continue": True}

    cwd = payload.get("cwd")
    project_root = resolve_git_root(cwd) if isinstance(cwd, str) else None
    report_complete, report_issue = _general_report_complete(
        payload.get("last_assistant_message"), project_root
    )
    if report_complete:
        if not payload.get(REPORT_FINALIZE_FIELD):
            return {"continue": True, REPORT_READY_FIELD: True}
        try:
            _close_report_obligation(payload, report_obligation, "delivered")
        except GuardStateError:
            return _report_state_write_failure()
        return {"continue": True, REPORT_FINALIZED_FIELD: True}

    if report_issue != REPORT_SAFETY_ISSUE:
        try:
            _close_report_obligation(payload, report_obligation, "advisory_incomplete")
        except GuardStateError:
            return _report_state_write_failure()
        return {"continue": True}

    try:
        _close_report_obligation(payload, report_obligation, "sensitive_detected")
    except GuardStateError:
        return _report_state_write_failure()
    return _stop(
        "Troubleshoot stopped after sensitive or unsafe report content was detected.",
        warning=SENSITIVE_REPORT_WARNING,
    )


def evaluate_stop(
    payload: dict[str, Any],
    state: GuardState,
    authorization: AuthorizationState,
    report_obligation: ReportObligationState,
) -> dict[str, Any]:
    terminal = (
        (authorization.data or {}).get("terminal")
        if authorization.kind == "valid"
        else None
    )
    pending = (
        (authorization.data or {}).get("pending")
        if authorization.kind == "valid"
        else None
    )
    if isinstance(pending, dict):
        pending_context = _pending_context(
            pending, _pending_transition_issue(state, authorization), state.kind
        )
        if payload.get("stop_hook_active"):
            return _stop(
                "Troubleshoot budget update remains pending after one marker request.",
                warning=pending_context,
            )
        return {
            "decision": "block",
            "reason": pending_context,
        }
    if state.kind == "missing" and isinstance(terminal, dict):
        message = (
            "The exhausted tranche terminal lock remains active while its "
            "current.md marker is missing. Restore only that exact marker or wait "
            "for a new user instruction."
        )
        if payload.get("stop_hook_active"):
            return _stop(
                "The exhausted marker remained missing after one restore request.",
                warning=message,
            )
        return {"decision": "block", "reason": message}
    if state.kind == "missing" or (state.kind == "valid" and not state.exhausted):
        return _evaluate_general_report_stop(payload, report_obligation)
    if state.kind == "invalid":
        if payload.get("stop_hook_active"):
            return _stop(
                "The remediation budget marker remained invalid after one repair request.",
                warning=(
                    "The remediation guard stopped to avoid an infinite loop. "
                    "Marker repair is still required, but no remediation attempt "
                    "was consumed or exhausted."
                ),
            )
        return _continue_for_marker_repair(
            "The remediation budget marker is invalid"
            + (f": {state.reason}" if state.reason else "")
            + "."
        )
    cwd = payload.get("cwd")
    project_root = resolve_git_root(cwd) if isinstance(cwd, str) else None
    report_complete, report_issue = _report_complete(
        payload.get("last_assistant_message"), state, project_root
    )
    if report_complete:
        if not payload.get(REPORT_FINALIZE_FIELD):
            return {"continue": True, REPORT_READY_FIELD: True}
        try:
            _close_report_obligation(payload, report_obligation, "delivered")
        except GuardStateError as exc:
            return {
                "decision": "block",
                "reason": _trusted_report_state_recovery(
                    "the validated exhausted report could not be recorded: "
                    + _public_reason(str(exc))
                ),
            }
        result = _stop(
            "Remediation budget exhausted and troubleshooting report delivered."
        )
        result[REPORT_FINALIZED_FIELD] = True
        return result
    if payload.get("stop_hook_active"):
        try:
            _close_report_obligation(payload, report_obligation, "fallback")
        except GuardStateError:
            pass
        return _stop(
            "Remediation budget exhausted; a bounded fallback report was emitted.",
            warning=_validated_fallback_report(state, report_issue, project_root),
        )
    return _continue_with_report(
        "The remediation budget is exhausted and the previous response did not "
        "contain the complete user-visible report. Produce it now.",
        state,
        report_issue,
        project_root,
    )


def evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    event = payload.get("hook_event_name")
    authorization = load_authorization_state(payload)
    report_obligation = load_report_obligation_state(payload)
    state = load_guard_state(payload, authorization)
    if event in {"PreToolUse", "Stop"} and authorization.kind == "valid":
        pending = (authorization.data or {}).get("pending")
        if (
            isinstance(pending, dict)
            and _pending_transition_issue(state, authorization) is None
        ):
            authorization = _promote_pending_authorization(payload, authorization)
            state = load_guard_state(payload, authorization)
    queued = False
    if (state.kind == "valid" and state.data.get("schema") == SCHEMA
            and not (authorization.data or {}).get("pending")):
        try:
            state, queued = reconcile_issue_history(payload, state)
        except (GuardStateError, OSError, ValueError, KeyError) as error:
            state = GuardState("invalid", state.state_file, reason=_public_reason(str(error)))
    if state.kind == "valid" and state.exhausted and not queued:
        authorization = _ensure_terminal_lock(payload, state, authorization)
        state = load_guard_state(payload, authorization)
    if event == "UserPromptSubmit":
        if queued:
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                    "additionalContext": "The selected issue remains in Unresolved-queue at its recorded issue limit. "
                    "This prompt does not renew its budget. Continue independent authorized work; "
                    "preserve the issue history and prepare its final review."}}
        return evaluate_user_prompt(payload, state, authorization, report_obligation)
    if queued:
        # No semantic guessing about shell commands. The selected exhausted issue
        # remains fenced until the agent replaces its marker with a distinct issue.
        if event == "PreToolUse":
            if _patch_updates_only_state(payload, state.state_file):
                return {}
            return _deny("This issue is in the private Unresolved-queue. Preserve its evidence; "
                         "select independent work by updating current.md before more tools. "
                         "Do not retry or reset this issue. Review it at the end.")
    if event == "PreToolUse":
        return evaluate_pre_tool(payload, state, authorization, report_obligation)
    if event == "Stop":
        return evaluate_stop(payload, state, authorization, report_obligation)
    return {"continue": True}


def reconcile_issue_history(payload, state):
    """Persist issue spend across marker replacement and fresh sessions.

    The blocker key includes the feature/project scope. This owner is standalone
    only: nested SDLC diagnostics do not create a standalone marker.
    """
    data = state.data
    binding = _payload_binding_hashes(payload)
    if binding is None or state.state_file is None:
        raise GuardStateError("issue history requires a workspace binding")
    _assert_safe_state_file(state.state_file)
    # Explicit profile authority may constrain an episode; it never changes the
    # lifetime identity or replenishes the issue's ten-attempt allowance.
    if data["tranche"] > 1:
        if data["budget_authorization_id"] is None:
            raise GuardStateError("another tranche requires explicit user authorization")
    identity = hashlib.sha256(json.dumps([binding[0], data["blocker_key"]]).encode()).hexdigest()
    root = state.state_file.parent.parent / "remediation-issues"
    root.mkdir(mode=0o700, exist_ok=True)
    metadata = root.lstat()
    if (not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise GuardStateError("unsafe issue history directory")
    directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    lock_fd = os.open(".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        meta = os.fstat(lock_fd)
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid():
            raise GuardStateError("unsafe issue history lock")
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        name = identity + ".json"
        record = {"schema": "troubleshoot/issue-history-v1", "issue_id": identity,
                  "workspace_sha256": binding[0], "attempts": {}, "episodes": {}, "queued": False}
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError:
            fd = None
        if fd is not None:
            try:
                meta = os.fstat(fd)
                if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid()
                        or meta.st_nlink != 1 or stat.S_IMODE(meta.st_mode) != 0o600 or meta.st_size > 65536):
                    raise GuardStateError("unsafe issue history record")
                record = _load_json_without_duplicate_keys(os.read(fd, 65537).decode(), "issue history")
            finally:
                os.close(fd)
            if (record.get("schema") != "troubleshoot/issue-history-v1" or record.get("issue_id") != identity
                    or record.get("workspace_sha256") != binding[0]
                    or not isinstance(record.get("attempts"), dict) or len(record["attempts"]) > 10
                    or not isinstance(record.get("episodes"), dict) or type(record.get("queued")) is not bool):
                raise GuardStateError("invalid issue history record")
        def hashed(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if fd is not None and record.get("record_sha256") != hashed({k: v for k, v in record.items() if k != "record_sha256"}):
            raise GuardStateError("issue history content changed")
        episode = hashed([data["started_at"], data["tranche"]])
        previous = record["episodes"].get(episode, {"attempts": [], "active_seconds": 0})
        selected = [hashed(attempt["distinct_key"]) for attempt in data["attempts"]]
        if (selected[:len(previous["attempts"])] != previous["attempts"]
                or data["active_seconds"] < previous["active_seconds"]):
            raise GuardStateError("issue history cannot truncate attempts or active time")
        additions = {}
        for key, attempt in zip(selected, data["attempts"], strict=True):
            value = {"sha256": hashed(attempt), "episode": episode, "result": attempt["result"]}
            if key in record["attempts"] and record["attempts"][key] != value:
                raise GuardStateError("issue attempt changed or was replayed in another episode")
            additions[key] = value
        merged = dict(record["attempts"], **additions)
        if len(merged) > REPAIR_ATTEMPTS_PER_ISSUE:
            raise GuardStateError("issue already used its ten repair attempts")
        if record["queued"] and merged != record["attempts"]:
            raise GuardStateError("queued issue cannot accept another repair")
        profile = record.get("profile", {"attempt_limit": data["attempt_limit"],
            "time_limit_minutes": data["time_limit_minutes"], "authorization_id": data["budget_authorization_id"]})
        if (not record["queued"] and data["budget_authorization_id"] is not None
                and data["budget_authorization_id"] != profile["authorization_id"]):
            profile = {"attempt_limit": data["attempt_limit"], "time_limit_minutes": data["time_limit_minutes"],
                       "authorization_id": data["budget_authorization_id"]}
        if not record["queued"]:
            record["profile"] = profile
            record["attempts"] = merged
            record["episodes"][episode] = {"attempts": selected, "active_seconds": data["active_seconds"]}
            record["total_active_seconds"] = sum(value["active_seconds"] for value in record["episodes"].values())
            expired = profile["time_limit_minutes"] is not None and record["total_active_seconds"] >= profile["time_limit_minutes"] * 60
            record["queued"] = expired or (len(merged) >= profile["attempt_limit"] and data["status"] != "resolved")
            record["stop_trigger"] = "time_limit" if expired else "attempt_limit" if record["queued"] else None
        record.setdefault("issue", {
            "blocker_key": _bounded_report_value(data["blocker_key"], "Issue identity redacted.",
                limit=256, project_root=payload.get("cwd")),
            "summary": _bounded_report_value(data["blocker_summary"], "Issue summary redacted.",
                limit=512, project_root=payload.get("cwd"))})
        evidence = record.setdefault("evidence", {})
        for key, attempt in zip(selected, data["attempts"], strict=True):
            safe = {field: _bounded_report_value(attempt.get(field), "Summary redacted or unavailable.",
                    limit=768, project_root=payload.get("cwd")) for field in CANONICAL_ATTEMPT_FIELDS}
            safe["blocker_summary"] = _bounded_report_value(data["blocker_summary"], "Issue summary redacted.",
                limit=512, project_root=payload.get("cwd"))
            if key not in evidence:
                if record["queued"] and key not in additions:
                    raise GuardStateError("queued evidence is incomplete")
                evidence[key] = safe
        record["record_sha256"] = hashed({k: v for k, v in record.items() if k != "record_sha256"})
        def save(target, value, *, immutable=False):
            raw = (json.dumps(value, sort_keys=True) + "\n").encode()
            if len(raw) > 65536:
                raise GuardStateError("issue history exceeds bounded storage")
            if immutable:
                try:
                    old = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
                except FileNotFoundError:
                    old = None
                if old is not None:
                    try:
                        meta = os.fstat(old)
                        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_nlink != 1
                                or stat.S_IMODE(meta.st_mode) != 0o600 or meta.st_size != len(raw)
                                or os.read(old, len(raw) + 1) != raw):
                            raise GuardStateError("immutable issue evidence changed")
                        return
                    finally:
                        os.close(old)
            temporary = ".issue-" + secrets.token_hex(12)
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target, src_dir_fd=directory, dst_dir_fd=directory)
                os.fsync(directory)
            finally:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass
        for value in evidence.values():
            save("evidence-" + hashed(value) + ".json", value, immutable=True)
        save(name, record)
        if record["queued"]:
            save("Unresolved-queue-" + name, {"schema": "troubleshoot/unresolved-issue-v1",
                 "issue_id": identity, "issue": record["issue"], "history_sha256": hashed(record), "attempts": len(merged),
                 "stop_trigger": record["stop_trigger"],
                 "evidence": sorted("evidence-" + hashed(value) + ".json" for value in evidence.values()),
                 "next_action": "Review evidence and plan reimplementation; no automatic budget renewal."})
        return replace(state, exhausted=state.exhausted or record["queued"],
                       issue_attempts=len(merged),
                       issue_active_seconds=record["total_active_seconds"],
                       issue_profile=profile,
                       stop_trigger=record["stop_trigger"] if record["queued"] else state.stop_trigger), record["queued"]
    finally:
        os.close(lock_fd)
        os.close(directory)


def main() -> int:
    payload: object = {}
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            raise ValueError("hook payload must be an object")
        print(json.dumps(evaluate(payload), sort_keys=True))
        return 0
    except Exception:  # pragma: no cover - command-hook safety boundary
        event = payload.get("hook_event_name") if isinstance(payload, dict) else None
        if event == "PreToolUse":
            output = _deny("Remediation guard failed closed due to an internal error.")
        elif event == "UserPromptSubmit":
            output = {
                "decision": "block",
                "reason": (
                    "Remediation authorization failed closed due to an internal error."
                ),
            }
        else:
            output = _stop("Remediation guard failed closed due to an internal error.")
        print(json.dumps(output, sort_keys=True))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
