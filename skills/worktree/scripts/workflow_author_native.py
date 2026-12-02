"""Narrow macOS author identity and original Codex exec-terminal evidence.

No launch, signal, cleanup, pre-start attestation or workflow authority lives
here. The caller must already own a child before observing it. Native archives
are trusted host records within the existing same-user filesystem boundary;
this reader does not claim cryptographic protection from that user's writes.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import uuid

from workflow_state import WorkflowError, _load_skill_support, digest

_load_skill_support('runtime', __file__, 'worktree/scripts/workflow_author_native.py')
from agent_runtime import agent_home, agent_name  # noqa: E402

MAX_SELECTED_BYTES = 256 * 1024 * 1024
MAX_LINE = 16 * 1024 * 1024
MAX_OUTPUT = 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}\Z")
CALL = re.compile(r"call_[A-Za-z0-9_-]{1,128}\Z")


def _require(condition, message):
    if not condition:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", message)


class _BsdInfo(ctypes.Structure):
    # Public Darwin proc_bsdinfo, <sys/proc_info.h>; MAXCOMLEN is 16.
    # ABI: apple-oss-distributions/xnu, bsd/sys/proc_info.h and
    # libsyscall/wrappers/libproc/libproc.h; short reads fail closed.
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "flags", "status", "xstatus", "pid", "ppid", "uid", "gid", "ruid",
        "rgid", "svuid", "svgid", "reserved",
    )] + [("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32)] + [
        (name, ctypes.c_uint32) for name in ("nfiles", "pgid", "jobc", "tdev", "tpgid")
    ] + [("nice", ctypes.c_int32), ("start_sec", ctypes.c_uint64),
         ("start_usec", ctypes.c_uint64)]


def _darwin_process(pid):
    """Read a public fixed ABI; short/error results are never a fallback."""
    _require(ctypes.sizeof(_BsdInfo) == 136 and _BsdInfo.start_sec.offset == 120,
             "unsupported process ABI layout")
    lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                                ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.restype = ctypes.c_int
    info = _BsdInfo()
    size = ctypes.sizeof(info)
    _require(lib.proc_pidinfo(pid, 3, 0, ctypes.byref(info), size) == size,
             "process birth observation is unavailable")
    return info


def _darwin_boot():
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
                                ctypes.c_size_t]
    lib.sysctlbyname.restype = ctypes.c_int
    buf = ctypes.create_string_buffer(37)
    size = ctypes.c_size_t(len(buf))
    _require(lib.sysctlbyname(b"kern.bootsessionuuid", buf, ctypes.byref(size), None, 0) == 0
             and size.value == 37 and buf.raw[-1:] == b"\0",
             "boot identity observation is unavailable")
    try:
        return str(uuid.UUID(buf.value.decode("ascii")))
    except (ValueError, UnicodeError) as error:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", "invalid OS boot identity") from error


def observe_owned_process(pid):
    """Identity only for the caller or its still-owned direct child, never custody."""
    _require(type(pid) is int and 0 < pid <= 2**31 - 1, "invalid owned process ID")
    _require(sys.platform == "darwin", "author process identity requires supported macOS ABI")
    try:
        boot = _darwin_boot()
        info = _darwin_process(pid)
        again = _darwin_process(pid)
        _require(info.pid == pid and info.uid == os.getuid()
                 and info.status in {1, 2, 3, 4} and again.status in {1, 2, 3, 4}
                 and (pid == os.getpid() or info.ppid == os.getpid())
                 and info.start_sec > 0 and info.start_usec < 1000000
                 and (info.pid, info.ppid, info.uid, info.start_sec, info.start_usec)
                 == (again.pid, again.ppid, again.uid, again.start_sec, again.start_usec)
                 and boot == _darwin_boot(), "process identity changed or is not locally owned")
        return {"pid": pid, "boot_id": boot,
                "start_identity": f"darwin-proc-bsdinfo:{info.start_sec}:{info.start_usec:06d}"}
    except (OSError, AttributeError) as error:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", "OS process identity is unavailable") from error


def self_process_identity():
    return observe_owned_process(os.getpid())


def _invocation(value):
    keys = {"argv", "cwd", "operation_id", "nonce", "source_sha256",
            "executable_sha256"}
    _require(type(value) is dict and set(value) == keys, "invalid expected invocation")
    argv = value["argv"]
    _require(type(argv) is list and 1 <= len(argv) <= 128
             and all(type(x) is str and x and "\0" not in x and len(x) <= 16384 for x in argv)
             and Path(argv[0]).is_absolute(), "invalid pinned argv")
    cwd = value["cwd"]
    _require(type(cwd) is str and Path(cwd).is_absolute()
             and str(Path(cwd)) == cwd and ".." not in Path(cwd).parts,
             "invalid pinned working directory")
    _require(all(type(value[k]) is str and 0 < len(value[k]) <= 256
                 for k in ("operation_id", "nonce"))
             and all(type(value[k]) is str and SHA.fullmatch(value[k])
                     for k in ("source_sha256", "executable_sha256")),
             "invalid invocation binding")
    return value


def invocation_digest(invocation):
    return digest(_invocation(invocation))


def canonical_exec_call(expected_invocation):
    """The sole supported wrapper; no JS/shell parser or arbitrary callback."""
    value = _invocation(expected_invocation)
    args = {"cmd": "exec " + shlex.join(value["argv"]), "workdir": value["cwd"],
            "shell": "/bin/sh", "login": False, "tty": False,
            "yield_time_ms": 1000, "max_output_tokens": 4000}
    return "text(await tools.exec_command(" + json.dumps(args, separators=(",", ":")) + "));\n"


def canonical_poll_call(session_id):
    _require(type(session_id) is int and session_id > 0, "invalid exec session")
    args = {"session_id": session_id, "chars": "", "yield_time_ms": 1000,
            "max_output_tokens": 4000}
    return "text(await tools.write_stdin(" + json.dumps(args, separators=(",", ":")) + "));\n"


def _json(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            _require(key not in value, "duplicate native JSON key")
            value[key] = item
        return value
    try:
        return json.loads(raw, object_pairs_hook=unique,
                          parse_constant=lambda _: _require(False, "invalid native JSON number"))
    except (ValueError, UnicodeError, RecursionError) as error:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", "malformed native evidence") from error


def _read_archive(reference, session, selection):
    """Select bounded evidence from a fresh, twice-read initial byte prefix.

    Archive growth is not a proof expiry. Never chase the growing EOF or retain
    the whole archive; all complete records in the captured prefix still receive
    JSON/header validation. No selected result escapes before the second digest
    and descriptor/path checks agree. This remains a sampled filesystem proof.
    """
    _require(agent_name() == "codex", "unsupported native terminal host")
    try:
        _require(str(uuid.UUID(session)) == session, "invalid native session")
    except (ValueError, TypeError, AttributeError) as error:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", "invalid native session") from error
    _require(type(reference) is dict and set(reference) == {"archive", "call_id"}
             and type(reference["call_id"]) is str and CALL.fullmatch(reference["call_id"])
             and type(reference["archive"]) is str, "invalid native locator")
    relative = Path(reference["archive"])
    _require(len(relative.parts) == 4
             and all(re.fullmatch(pattern, part) for pattern, part in zip(
                 (r"\d{4}", r"\d{2}", r"\d{2}",
                  r"rollout-\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}-" + re.escape(session) + r"\.jsonl"),
                 relative.parts, strict=True)), "native archive is outside the session namespace")
    path = agent_home() / "sessions" / relative
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.parts[1:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            _require(info.st_uid in {0, os.getuid()}
                     and (not info.st_mode & 0o022 or info.st_uid == 0 and info.st_mode & stat.S_ISVTX),
                     "unsafe native archive ancestry")
        source = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            before = os.fstat(source)
            _require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                     and before.st_nlink == 1 and not before.st_mode & 0o022
                     and before.st_size > 0, "unsafe or empty native archive")
            with os.fdopen(os.dup(source), "rb") as stream:
                first = _scan_records(stream, before.st_size, session, selection.accept)
                selection.finish()
                stream.seek(0)
                repeated = _scan_records(stream, before.st_size, session, selection.repeat)
            after = os.fstat(source)
            bound = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
            def identity(s):
                return s.st_dev, s.st_ino, s.st_uid, s.st_mode, s.st_nlink
            _require(identity(before) == identity(after) == identity(bound)
                     and after.st_size >= before.st_size and bound.st_size >= before.st_size
                     and first == repeated,
                     "native archive changed while reading")
            return selection.result()
        finally:
            os.close(source)
    except OSError as error:
        raise WorkflowError("AUTHOR_NATIVE_UNPROVEN", "native archive is unavailable or unsafe") from error
    finally:
        os.close(fd)


def _scan_records(stream, size, session, accept):
    """Hash exactly size bytes, parsing complete bounded JSONL records only."""
    remaining, number, records = size, 0, 0
    proof = hashlib.sha256()
    while remaining:
        raw = stream.readline(min(remaining, MAX_LINE + 1))
        _require(raw, "native archive changed while reading")
        remaining -= len(raw)
        proof.update(raw)
        number += 1
        _require(len(raw) <= MAX_LINE, "native record exceeds bound")
        if not raw.endswith(b"\n"):
            _require(remaining == 0, "native archive changed while reading")
            break
        row = _json(raw)
        _require(type(row) is dict, "invalid native record")
        if number == 1:
            _require(row.get("type") == "session_meta"
                     and type(row.get("payload")) is dict
                     and row["payload"].get("id") == session, "foreign native archive")
        elif row.get("type") == "session_meta":
            _require(False, "duplicate native session header")
        if row.get("type") == "response_item" and type(row.get("payload")) is dict:
            records += 1
            accept(number, raw, row["payload"])
    _require(records, "native archive has no complete tool evidence")
    return proof.hexdigest()


class _SelectedRecords:
    def __init__(self, lines):
        _require(type(lines) is set and 1 <= len(lines) <= 256
                 and all(type(n) is int and n > 1 for n in lines),
                 "invalid native record selection")
        self.lines, self.rows, self.bytes = lines, {}, 0

    def accept(self, number, raw, payload):
        if number in self.lines:
            self.bytes += len(raw)
            _require(self.bytes <= MAX_SELECTED_BYTES, "selected native evidence exceeds bound")
            self.rows[number] = (hashlib.sha256(raw).hexdigest(), payload)

    def finish(self):
        pass

    def repeat(self, number, raw, payload):
        pass

    def result(self):
        return self.rows


def _record_rows(reference, session, lines):
    """Historical reviewers select exact rows, never arbitrary copied archives."""
    return _read_archive(reference, session, _SelectedRecords(lines))


def _exec_output(payload):
    """Only the host wrapper envelope supplies exec state, never stdout text."""
    blocks = payload.get("output")
    _require(type(blocks) is list and len(blocks) == 2
             and all(type(b) is dict and set(b) == {"type", "text"}
                     and b["type"] == "input_text" and type(b["text"]) is str for b in blocks),
             "unsupported native exec output envelope")
    _require(re.fullmatch(r"Script completed\nWall time [0-9.]+ seconds\nOutput:\n", blocks[0]["text"]),
             "outer native script is not complete")
    value = _json(blocks[1]["text"])
    allowed = {"chunk_id", "wall_time_seconds", "exit_code", "original_token_count", "output", "session_id"}
    _require(type(value) is dict and set(value) <= allowed
             and {"chunk_id", "wall_time_seconds", "output"} <= set(value)
             and type(value["output"]) is str and len(value["output"].encode()) <= MAX_OUTPUT,
             "unsupported or truncated exec result")
    terminal = type(value.get("exit_code")) is int
    _require((terminal and value.get("session_id") is None)
             or (not terminal and value.get("exit_code") is None
                 and type(value.get("session_id")) is int and value["session_id"] > 0),
             "ambiguous exec terminal state")
    return value


class _TerminalSelection:
    """Bounded chain state; the repeat scan also finds earlier duplicate IDs."""
    CALLS = {"custom_tool_call", "function_call"}
    OUTPUTS = {"custom_tool_call_output", "function_call_output"}

    def __init__(self, reference, session, expected, result_sha256):
        self.reference, self.session, self.expected = reference, session, expected
        self.result_sha256 = result_sha256
        self.phase, self.current, self.exec_session = "before", None, None
        self.evidence, self.chunks, self.identities = [], [], {}
        self.output_bytes = 0
        self.terminal = None

    def _call(self, number, raw, payload, code):
        identity = payload.get("call_id")
        _require(payload.get("type") == "custom_tool_call"
                 and payload.get("name") == "exec" and payload.get("input") == code
                 and type(identity) is str and CALL.fullmatch(identity),
                 "original native invocation or poll is foreign or unsupported")
        _require(identity not in self.identities, "duplicate native poll identity")
        _require(len(self.identities) < 1024, "native exec poll chain exceeds bound")
        self.identities[identity] = [0, 0]
        self.current, self.phase = identity, "output"
        self.evidence.append({"line": number, "sha256": hashlib.sha256(raw).hexdigest()})

    def accept(self, number, raw, payload):
        kind, identity = payload.get("type"), payload.get("call_id")
        if self.phase == "before":
            if kind in self.CALLS and identity == self.reference["call_id"]:
                self._call(number, raw, payload, canonical_exec_call(self.expected))
        elif self.phase == "poll":
            if kind in self.CALLS:
                self._call(number, raw, payload, canonical_poll_call(self.exec_session))
        elif self.phase == "output":
            _require(kind not in self.CALLS, "native exec chain contains an overlapping tool invocation")
            if kind in self.OUTPUTS and identity == self.current:
                _require(kind == "custom_tool_call_output", "original exec result is absent or ambiguous")
                if payload.get("output") == "aborted before dispatch":
                    # Exact host cancellation envelope for a validated empty
                    # poll only. It neither consumed bytes nor ended the exec.
                    # Initial invocation cancellation cannot prove a body ran.
                    _require(self.exec_session is not None,
                             "original invocation was aborted before dispatch")
                    self.evidence.append({"line": number, "sha256": hashlib.sha256(raw).hexdigest()})
                    self.phase = "poll"
                    return
                result = _exec_output(payload)
                self.evidence.append({"line": number, "sha256": hashlib.sha256(raw).hexdigest()})
                self.output_bytes += len(result["output"].encode())
                _require(self.output_bytes <= MAX_OUTPUT, "owner output exceeds bound")
                self.chunks.append(result["output"])
                if type(result.get("exit_code")) is int:
                    owner = _json("".join(self.chunks))
                    _require(type(owner) is dict and digest(owner) == self.result_sha256,
                             "original owner result does not match")
                    self.terminal, self.phase = result["exit_code"], "done"
                else:
                    if self.exec_session is None:
                        self.exec_session = result["session_id"]
                    _require(result["session_id"] == self.exec_session, "original exec session changed")
                    self.phase = "poll"

    def finish(self):
        _require(self.phase == "done", "original native invocation or uninterrupted terminal proof is absent")

    def repeat(self, number, raw, payload):
        identity, kind = payload.get("call_id"), payload.get("type")
        if type(identity) is str and identity in self.identities:
            if kind in self.CALLS:
                self.identities[identity][0] += 1
            elif kind in self.OUTPUTS:
                self.identities[identity][1] += 1

    def result(self):
        _require(all(counts == [1, 1] for counts in self.identities.values()),
                 "original native call or output identity is duplicated")
        return {"schema": "workflow/author-native-terminal-v1", "session": self.session,
                "call_id": self.reference["call_id"], "archive": self.reference["archive"],
                "invocation_sha256": digest(self.expected), "exit_code": self.terminal,
                "result_sha256": self.result_sha256, "evidence": self.evidence}


def verify_exec_terminal(reference, *, session, expected_invocation):
    """Read original exec/polls; absent/unsupported proof raises, never reruns.

    The caller checks the source/executable hashes and result's operation/nonce
    against its immutable operation. They are not inferred from printed output.
    Nonzero exec status is retained as failure, not promoted to body success.
    Only a contiguous original exec/empty-poll tool chain is supported. Unknown
    interposed calls may consume output or affect the session, even when their
    wrapper text does not name write_stdin. Do not infer safety by parsing JS.
    Exec termination alone does not prove descendant or resource quiescence.
    """
    _require(type(expected_invocation) is dict
             and type(expected_invocation.get("result_sha256")) is str
             and SHA.fullmatch(expected_invocation["result_sha256"]), "invalid expected result digest")
    expected = _invocation({k: v for k, v in expected_invocation.items() if k != "result_sha256"})
    return _read_archive(reference, session, _TerminalSelection(
        reference, session, expected, expected_invocation["result_sha256"]))
