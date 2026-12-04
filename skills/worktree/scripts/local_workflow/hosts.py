"""Native CLI adapters with bounded streams and owned local process groups.

No command, prompt, raw stream, tool payload or result content is written to the
adapter's artifacts. Results are returned in memory; the caller must validate
them before publishing them. Native CLI history follows the user's own settings.
Quiescence covers the owned POSIX group, not remote jobs or escaped daemons.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid


FRAME_LIMIT = 1024 * 1024
EVENT_LIMIT = 2048
PROBE_LIMIT = 128 * 1024
DIAGNOSTIC_LIMIT = 16 * 1024
MEMORY_INTERVAL = 1.0
HEARTBEAT_INTERVAL = 15.0
STOP_GRACE = 0.25
CLEANUP_TIMEOUT = 5.0
_SESSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\Z")
_DENIAL = re.compile(
    rb"permission[_ -]denied|approval[_ -]required|authentication[_ -]required|"
    rb"not authenticated|not logged in|please (?:log|sign) in|requires? (?:approval|permission)",
    re.IGNORECASE,
)
_ANCHOR = (
    "import os,signal; signal.signal(signal.SIGTERM,signal.SIG_IGN); "
    "signal.signal(signal.SIGINT,signal.SIG_IGN); "
    "os.write(1,b'ready\\n'); os.read(0,1)"
)
_GATE = (
    "import os,sys; fd=int(sys.argv[1]); allowed=os.read(fd,1)==b'G'; "
    "os.close(fd); "
    "os.execvpe(sys.argv[2],sys.argv[2:],os.environ) if allowed else sys.exit(125)"
)
_MEMORY = None
_SENSITIVE_LINE = re.compile(
    r"(?i)(?:password|passwd|secret|token|api[_-]?key|authorization|credential)"
    r"[\w\s\"'-]*[:=]|bearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_)[A-Za-z0-9_-]+|"
    r"https?://|-----BEGIN .*PRIVATE KEY-----"
)


def _strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result
    def constant(_):
        raise ValueError("nonfinite JSON number")
    def number(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError("nonfinite JSON number")
        return parsed
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant, parse_float=number)


def _memory_sample():
    """Reuse the shared physical-host measurement and its thresholds unchanged."""
    global _MEMORY
    if _MEMORY is None:
        source = Path(__file__).resolve().parents[3] / "global-context-management/scripts/host_memory.py"
        spec = importlib.util.spec_from_file_location("local_workflow_host_memory", source)
        if spec is None or spec.loader is None:
            return {"status": "unknown"}
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except (OSError, ImportError):
            return {"status": "unknown"}
        _MEMORY = module
    return _MEMORY.sample()


def _host(host):
    if host not in {"codex", "claude"}:
        raise ValueError("unsupported native host")
    return host


def _native_environment(host):
    """Select discovery host; native CLI/hooks supply the fresh session identity.

    This follows agent_runtime.runtime_environment(fresh_session=True)'s identity
    rule without changing selected homes, configuration, credentials or policy.
    These environment keys are discovery hints, never workflow authority.
    """
    environment = dict(os.environ)
    environment["SKILLS_AGENT"] = _host(host)
    environment["LOCAL_WORKFLOW_CHILD"] = "1"
    environment.pop("CODEX_THREAD_ID", None)
    environment.pop("SKILLS_SESSION_ID", None)
    return environment


def _schema_text(schema):
    if isinstance(schema, dict):
        value = schema
    else:
        with Path(schema).open("rb") as stream:
            raw = stream.read(FRAME_LIMIT + 1)
        if len(raw) > FRAME_LIMIT:
            raise ValueError("schema exceeds adapter limit")
        value = _strict_json(raw)
    if not isinstance(value, dict):
        raise ValueError("schema must be an object")
    text = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(text.encode()) > FRAME_LIMIT:
        raise ValueError("schema exceeds adapter limit")
    return text


def build_command(host, cwd, prompt, result_schema, readonly=False, session_id=None):
    """Build a fresh invocation, or resume only an explicitly supplied task ID.

    The caller owns the same-task check for a resume ID. Codex schemas are file
    paths; Claude schemas may also be mappings. No model, selected-home, trust,
    approval, writable sandbox, settings or authentication override is added.
    Claude's read-only tool selection restricts builtins, not configured hooks
    or MCP services; callers must not treat it as an OS isolation boundary.
    """
    _host(host)
    location = str(Path(cwd).resolve(strict=True))
    if not Path(location).is_dir() or not isinstance(prompt, str) or "\x00" in prompt:
        raise ValueError("invalid native working directory or prompt")
    if session_id is not None and (
        not isinstance(session_id, str) or not _SESSION.fullmatch(session_id)
    ):
        raise ValueError("resume requires an explicit native session ID")
    if host == "codex":
        # The controller also supplies captured folders and delivery candidates
        # without .git. This lifts the repository check, not any permission rule.
        command = ["codex", "exec", "--cd", location, "--json", "--skip-git-repo-check"]
        if readonly:
            command += ["--sandbox", "read-only"]
        if result_schema is not None:
            if isinstance(result_schema, dict):
                raise ValueError("Codex build_command requires a schema file path")
            command += ["--output-schema", str(Path(result_schema).resolve(strict=True))]
        if session_id is not None:
            command += ["resume", session_id]
    else:
        command = ["claude", "-p", "--output-format", "stream-json", "--verbose",
                   "--permission-prompts", "none"]
        if readonly:
            command += ["--tools", "Read,Grep,Glob"]
        if result_schema is not None:
            command += ["--json-schema", _schema_text(result_schema)]
        if session_id is not None:
            command += ["--resume", session_id]
    return [*command, "--", prompt]


def _json_bytes(value):
    return (json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n").encode()


def _private_write(path, value):
    """Exclusive artifacts prevent accidental retries from replacing evidence."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(_json_bytes(value))
        stream.flush()
        os.fsync(stream.fileno())


class _CallbackError(RuntimeError):
    def __init__(self, event, error):
        super().__init__("event callback failed")
        self.event = event
        self.original = error


def _exception_details(error, stage):
    """Retain causal location/type without exception text, argv or frame locals."""
    result = {"stage": stage, "exception_type": "Exception"}
    if isinstance(error, _CallbackError):
        result.update(stage="event_callback", event=error.event)
        error = error.original
    allowed = {"OSError", "FileNotFoundError", "PermissionError", "BrokenPipeError",
               "BlockingIOError", "TimeoutError", "ValueError", "TypeError", "KeyError",
               "RuntimeError", "AttributeError", "RecursionError", "OperationalError",
               "DatabaseError", "ProgrammingError", "IntegrityError", "StoreError",
               "StaleResultError"}
    if type(error).__name__ in allowed:
        result["exception_type"] = type(error).__name__
    for name in ("errno", "sqlite_errorcode"):
        value = getattr(error, name, None)
        if type(value) is int:
            result[name] = value
    trace = error.__traceback__
    locations = []
    while trace is not None:
        filename = Path(trace.tb_frame.f_code.co_filename).name
        if filename in {"hosts.py", "runner.py", "store.py", "host_memory.py"}:
            locations.append({"source": filename, "line": trace.tb_lineno})
        trace = trace.tb_next
    result["locations"] = locations[-8:]
    return result


class _Artifacts:
    def __init__(self, directory, callback):
        directory = Path(directory).absolute()
        if directory.is_symlink():
            raise ValueError("artifact directory cannot be a symbolic link")
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.directory = directory.resolve(strict=True)
        info = self.directory.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("artifact directory must be owned and not writable by others")
        self.callback = callback
        self.events = 0
        self.suppressed = 0
        self.stream = None
        if any((self.directory / name).exists() or (self.directory / name).is_symlink()
               for name in ("launch.json", "events.jsonl", "terminal.json")):
            raise FileExistsError("invocation artifacts already exist")
        fd = os.open(self.directory / "events.jsonl",
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        self.stream = os.fdopen(fd, "wb")

    def event(self, value):
        # All values are constructed by this adapter, never copied native payloads.
        self.events += 1
        retained = self.events <= EVENT_LIMIT or value["event"] != "native"
        if retained:
            self.stream.write(_json_bytes(value))
            self.stream.flush()
            if value["event"] == "launch":
                os.fsync(self.stream.fileno())
        else:
            self.suppressed += 1
        if retained and self.callback is not None:
            try:
                self.callback(dict(value))
            except Exception as error:
                raise _CallbackError(value["event"], error) from error

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None


class _Group:
    """An unreaped anchor pins PGID until the final owned-group signal."""
    def __init__(self):
        self.anchor = subprocess.Popen(
            [sys.executable, "-I", "-c", _ANCHOR], process_group=0,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.pid = self.anchor.pid
        self.closed = False
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(self.anchor.stdout, selectors.EVENT_READ)
                if not selector.select(5) or self.anchor.stdout.readline() != b"ready\n":
                    raise RuntimeError("process group anchor did not initialize")
            self.anchor.stdout.close()
        except BaseException:
            try:
                self.close()
                if not self.verify_absent():
                    raise RuntimeError("anchor cleanup is unverified")
            except BaseException as error:
                raise _UnverifiedCleanup() from error
            raise

    def close(self):
        if self.closed:
            return False
        try:
            for sig, delay in ((signal.SIGTERM, STOP_GRACE), (signal.SIGKILL, 0)):
                try:
                    os.killpg(self.pid, sig)
                except ProcessLookupError:
                    pass
                if delay:
                    time.sleep(delay)
        finally:
            self.anchor.wait(timeout=CLEANUP_TIMEOUT)
            self.closed = True
            self.anchor.stdin.close()
            if not self.anchor.stdout.closed:
                self.anchor.stdout.close()
        return True

    def verify_absent(self):
        deadline = time.monotonic() + CLEANUP_TIMEOUT
        while True:
            try:
                os.killpg(self.pid, 0)
            except ProcessLookupError:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.02)


class _UnverifiedCleanup(RuntimeError):
    """An anchor existed, but cleanup could not prove its group absent."""


class _Stream:
    def __init__(self, capture=0):
        self.digest = hashlib.sha256()
        self.size = 0
        self.eof = False
        self.capture = capture
        self.data = bytearray()
        self.denied = False
        self.tail = b""

    def feed(self, data):
        self.digest.update(data)
        self.size += len(data)
        self.denied |= bool(_DENIAL.search(self.tail + data))
        self.tail = data[-128:]
        if self.capture:
            self.data.extend(data[:max(0, self.capture - len(self.data))])

    def metadata(self):
        return {"bytes": self.size, "sha256": self.digest.hexdigest(), "complete": self.eof}


class _Native:
    """Frame bounded JSONL and retain only the terminal response in memory."""
    def __init__(self, host, structured, event):
        self.host, self.structured, self.event = host, structured, event
        self.pending = bytearray()
        self.discarding = False
        self.invalid = False
        self.terminal = False
        self.failed = False
        self.blocked = False
        self.session = None
        self.final = None
        self.result = None
        self.frames = 0

    def feed(self, data):
        for index, part in enumerate(data.split(b"\n")):
            if index:
                if not self.discarding and self.pending:
                    self.frame(bytes(self.pending))
                self.pending.clear()
                self.discarding = False
            if not self.discarding:
                if len(self.pending) + len(part) > FRAME_LIMIT:
                    self.invalid = True
                    self.pending.clear()
                    self.discarding = True
                else:
                    self.pending.extend(part)

    def frame(self, raw):
        self.frames += 1
        try:
            value = _strict_json(raw)
        except (ValueError, UnicodeError, RecursionError):
            self.invalid = True
            return
        if not isinstance(value, dict):
            self.invalid = True
            return
        kind = value.get("type")
        if not isinstance(kind, str) or self.terminal:
            self.invalid = True
            return
        session = value.get("thread_id") if self.host == "codex" else value.get("session_id")
        if session is not None:
            try:
                valid_session = isinstance(session, str) and str(uuid.UUID(session)) == session
            except ValueError:
                valid_session = False
            if not valid_session:
                self.invalid = True
            elif self.session is not None and self.session != session:
                self.invalid = True
            elif self.session is None:
                self.session = session
                self.event({"event": "native_session", "native_session": session})
        if self.host == "codex":
            if kind == "item.completed" and isinstance(value.get("item"), dict):
                item = value["item"]
                if item.get("type") == "agent_message":
                    if self.terminal or not isinstance(item.get("text"), str):
                        self.invalid = True
                    else:
                        self.final = item["text"]
            elif kind in {"turn.completed", "turn.failed"}:
                if self.terminal:
                    self.invalid = True
                self.terminal = True
                self.failed |= kind == "turn.failed"
                if self.failed:
                    self.blocked |= bool(_DENIAL.search(raw))
            elif kind == "error":
                self.failed = True
                self.blocked |= bool(_DENIAL.search(raw))
        else:
            if kind == "system" and value.get("subtype") == "permission_denied":
                self.blocked = True
            if kind == "result":
                if self.terminal:
                    self.invalid = True
                self.terminal = True
                self.blocked |= bool(value.get("permission_denials"))
                self.failed |= value.get("is_error") is not False or value.get("subtype") != "success"
                self.final = value.get("structured_output") if self.structured else value.get("result")
                if self.structured and "structured_output" not in value:
                    self.invalid = True
                if self.failed:
                    self.blocked |= bool(_DENIAL.search(raw))
        # Count unrecognized frames, but never pass their arbitrary names/content.
        kinds = {"thread.started", "turn.started", "turn.completed", "turn.failed", "error",
                 "item.started", "item.updated", "item.completed", "system", "assistant",
                 "user", "result", "stream_event"}
        self.event({"event": "native", "kind": kind if kind in kinds else "other",
                    "frame": self.frames, "terminal": self.terminal})

    def finish(self):
        # A partial line is not a complete JSONL event, even when its JSON parses.
        self.invalid |= bool(self.pending) or self.discarding
        if self.final is None:
            self.invalid = True
        if self.host == "codex" and self.structured and self.final is not None:
            try:
                self.result = _strict_json(self.final)
            except (ValueError, RecursionError):
                self.invalid = True
        else:
            self.result = self.final


def _supervise(argv, cwd, artifact_dir, timeout_seconds, on_event, cancelled,
               *, host=None, structured=False, capture=0):
    if (not isinstance(argv, (list, tuple)) or not argv
            or any(not isinstance(arg, str) or "\x00" in arg for arg in argv)):
        raise ValueError("argv must be a nonempty sequence of strings")
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or timeout_seconds <= 0):
        raise ValueError("timeout must be a positive finite number")
    location = Path(cwd).resolve(strict=True)
    if not location.is_dir():
        raise ValueError("working directory must exist")
    started = time.monotonic()
    artifacts = _Artifacts(artifact_dir, on_event)
    native = _Native(host, structured, artifacts.event) if host is not None else None
    streams = {name: _Stream(capture) for name in ("stdout", "stderr")}
    selector = selectors.DefaultSelector()
    group = process = gate = None
    exitcode = None
    reason = "supervision_failed"
    stage = "launch_record"
    supervision_error = None
    quiescent = True
    launch = {"invocation": uuid.uuid4().hex, "host": host or "command", "cwd": str(location),
              "command_sha256": hashlib.sha256(_json_bytes(list(argv))).hexdigest(),
              "timeout_seconds": timeout_seconds, "recorded_at": time.time()}
    try:
        _private_write(artifacts.directory / "launch.json", launch)
        stage = "cancellation_check"
        if os.name != "posix":
            reason = "process_group_unavailable"
        elif cancelled is not None and cancelled():
            reason = "cancelled"
        else:
            stage = "memory_sample"
            observation = _memory_sample()
            memory_status = observation.get("status", "unknown")
            artifacts.event({"event": "memory", "status": memory_status})
            if memory_status not in {"normal", "warning"}:
                reason = "memory_critical" if memory_status == "critical" else "memory_unknown"
            else:
                stage = "group_start"
                group = _Group()
                reader, gate = os.pipe()
                try:
                    stage = "process_start"
                    process = subprocess.Popen(
                        [sys.executable, "-I", "-c", _GATE, str(reader), *argv],
                        cwd=location, stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        process_group=group.pid, pass_fds=(reader,),
                        env=_native_environment(host) if host is not None else None,
                    )
                finally:
                    os.close(reader)
                for name in streams:
                    pipe = getattr(process, name)
                    os.set_blocking(pipe.fileno(), False)
                    selector.register(pipe, selectors.EVENT_READ, name)
                # The gated child cannot exec until this durable record and the
                # scheduler's callback have completed successfully.
                artifacts.event({"event": "launch", "pid": process.pid,
                                 "process_group": group.pid, "invocation": launch["invocation"]})
                os.write(gate, b"G")
                os.close(gate)
                gate = None
                next_sample = time.monotonic() + MEMORY_INTERVAL
                next_heartbeat = time.monotonic() + HEARTBEAT_INTERVAL
                reason = "exited"
                while True:
                    stage = "cancellation_check"
                    if cancelled is not None and cancelled():
                        reason = "cancelled"
                        break
                    if time.monotonic() - started >= timeout_seconds:
                        reason = "timeout"
                        break
                    if time.monotonic() >= next_sample:
                        stage = "memory_sample"
                        observation = _memory_sample()
                        observed = observation.get("status", "unknown")
                        if observed != memory_status:
                            artifacts.event({"event": "memory", "status": observed})
                            memory_status = observed
                        if observed not in {"normal", "warning"}:
                            reason = "memory_critical" if observed == "critical" else "memory_unknown"
                            break
                        next_sample = time.monotonic() + MEMORY_INTERVAL
                    if time.monotonic() >= next_heartbeat:
                        artifacts.event({"event": "heartbeat", "pid": process.pid,
                                         "process_group": group.pid,
                                         "elapsed": time.monotonic() - started,
                                         "observation": "supervisor_running"})
                        next_heartbeat = time.monotonic() + HEARTBEAT_INTERVAL
                    stage = "stream_read"
                    _drain(selector, streams, native, 0.05)
                    stage = "process_poll"
                    exitcode = process.poll()
                    if exitcode is not None:
                        break
    except _UnverifiedCleanup:
        quiescent = False
        reason = "cleanup_unverified"
    except KeyboardInterrupt:
        reason = "cancelled"
    except Exception as error:
        # Do not serialize arbitrary exception text (it can contain argv/secrets).
        reason = "supervision_failed"
        supervision_error = _exception_details(error, stage)
    finally:
        if gate is not None:
            os.close(gate)
        if group is not None:
            try:
                quiescent = group.close()
            except Exception as error:
                quiescent = False
                if supervision_error is None:
                    supervision_error = _exception_details(error, "group_cleanup")
        if process is not None:
            try:
                exitcode = process.wait(timeout=CLEANUP_TIMEOUT)
            except subprocess.TimeoutExpired:
                quiescent = False
            if group is not None:
                try:
                    quiescent &= group.verify_absent()
                except OSError:
                    quiescent = False
            # Draining is bounded after cleanup, so descendants holding pipes
            # cannot hang completion or turn CLI exit into false quiescence.
            deadline = time.monotonic() + 1
            try:
                while selector.get_map() and time.monotonic() < deadline:
                    _drain(selector, streams, native, 0.02)
            except Exception as error:
                reason = "supervision_failed"
                if supervision_error is None:
                    supervision_error = _exception_details(error, "stream_cleanup")
            quiescent &= all(stream.eof for stream in streams.values())
            for pipe in (process.stdout, process.stderr):
                pipe.close()
        selector.close()
    if native is not None:
        native.finish()
    terminal = native.terminal if native is not None else exitcode is not None
    if not quiescent:
        status = "unknown"
        reason = "cleanup_unverified"
    elif reason == "cancelled":
        status = "cancelled"
    elif reason == "timeout":
        status = "timed_out"
    elif reason in {"memory_critical", "memory_unknown", "process_group_unavailable"}:
        status = "blocked"
    elif reason != "exited":
        status = "unknown"
    elif native is not None and (native.blocked or (exitcode != 0 and streams["stderr"].denied)):
        status, reason = "blocked", "native_permission_or_auth_required"
    elif native is not None and (native.invalid or not native.terminal or native.session is None):
        status, reason = "unknown", "native_terminal_unverified"
    elif exitcode != 0 or (native is not None and native.failed):
        status, reason = "failed", "command_failed"
    else:
        status = "succeeded"
    result = native.result if native is not None and status == "succeeded" else None
    response = {"invocation": launch["invocation"],
                "launch_sha256": hashlib.sha256(_json_bytes(launch)).hexdigest(),
                "pid": process.pid if process is not None else None,
                "process_group": group.pid if group is not None else None,
                "status": status, "exitcode": exitcode, "native_session": native.session if native else None,
                "elapsed": time.monotonic() - started, "terminal": terminal, "quiescent": bool(quiescent),
                "quiescence_scope": "owned_posix_process_group", "result": result, "reason": reason,
                "logmetadata": {"artifact_dir": str(artifacts.directory),
                                "stdout": streams["stdout"].metadata(),
                                "stderr": streams["stderr"].metadata(),
                                "events": artifacts.events, "suppressed_events": artifacts.suppressed}}
    if supervision_error is not None:
        response["supervision_error"] = supervision_error
    persisted = {key: value for key, value in response.items() if key != "result"}
    if result is not None:
        raw = _json_bytes(result)
        persisted["result_metadata"] = {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    try:
        _private_write(artifacts.directory / "terminal.json", persisted)
        artifacts.event({"event": "terminal", "status": status, "quiescent": bool(quiescent),
                         "exitcode": exitcode})
    finally:
        artifacts.close()
    if capture:
        response["_capture"] = {key: bytes(stream.data) if stream.size <= capture else None
                                for key, stream in streams.items()}
    return response


def _drain(selector, streams, native, timeout):
    for key, _ in selector.select(timeout):
        chunk = os.read(key.fd, 65536)
        if chunk:
            streams[key.data].feed(chunk)
            if native is not None and key.data == "stdout":
                native.feed(chunk)
        else:
            streams[key.data].eof = True
            selector.unregister(key.fileobj)


def run_command(argv, cwd, artifact_dir, timeout_seconds, on_event=None, cancelled=None):
    """Run a check, returning bounded diagnostic text with sensitive lines removed.

    Diagnostic redaction is conservative, not a general data-loss-prevention
    guarantee. These strings are in-memory only; adapter artifacts remain hashes.
    """
    result = _supervise(argv, cwd, artifact_dir, timeout_seconds, on_event, cancelled,
                        capture=DIAGNOSTIC_LIMIT)
    captures = result.pop("_capture")
    for name, raw in captures.items():
        result[name] = _diagnostic(raw)
    return result


def _diagnostic(raw):
    if raw is None:
        return "[output exceeds diagnostic limit; see byte count and digest]"
    text = raw.decode("utf-8", errors="replace")
    # Drop terminal control sequences before screening/returning text.
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text)
    text = "".join(char for char in text if char in "\n\t" or ord(char) >= 32)
    if "PRIVATE KEY-----" in text:
        return "[sensitive output omitted]"
    return "\n".join("[sensitive line omitted]" if _SENSITIVE_LINE.search(line)
                     else line for line in text.splitlines())


def execute(host, cwd, prompt, artifact_dir, schema=None, readonly=False,
            timeout_seconds=1800, on_event=None, cancelled=None, executable=None):
    """Execute a fresh native task. Resume requires an explicit build_command call.

    ``succeeded`` requires a complete native terminal, zero CLI exit and verified
    local-group cleanup. The caller still owns schema and task-result validation.
    Failure stderr is bounded and sanitized in memory; no native stream is logged.
    """
    _host(host)
    schema_path = None
    try:
        if schema is not None and host == "codex" and isinstance(schema, dict):
            # Ephemeral private schema input is removed after the invocation.
            fd, name = tempfile.mkstemp(prefix="local-workflow-schema-", suffix=".json")
            schema_path = Path(name)
            with os.fdopen(fd, "w") as stream:
                stream.write(_schema_text(schema))
            selected_schema = schema_path
        else:
            selected_schema = schema
        command = build_command(host, cwd, prompt, selected_schema, readonly)
        if executable is not None:
            command[0] = os.fspath(executable)
        result = _supervise(command, cwd, artifact_dir, timeout_seconds, on_event, cancelled,
                            host=host, structured=schema is not None, capture=DIAGNOSTIC_LIMIT)
        captures = result.pop("_capture")
        if result["status"] != "succeeded":
            result["stderr"] = _diagnostic(captures["stderr"])
        return result
    finally:
        if schema_path is not None:
            schema_path.unlink(missing_ok=True)


def capabilities(host, executable=None):
    """Probe version/help only; never log in, edit config or run a model turn."""
    _host(host)
    executable = os.fspath(executable) if executable is not None else host
    commands = [[executable, "--version"],
                [executable, "exec", "--help"] if host == "codex" else [executable, "--help"]]
    results = []
    outputs = []
    with tempfile.TemporaryDirectory(prefix="local-workflow-capabilities-") as directory:
        for index, command in enumerate(commands):
            result = _supervise(command, Path.cwd(), Path(directory) / str(index), 5,
                                None, None, capture=PROBE_LIMIT)
            outputs.append(result.pop("_capture"))
            results.append(result)
    version_raw = outputs[0]["stdout"] or b""
    match = re.search(rb"(?<![\d.])(\d+\.\d+\.\d+)(?![\d.])", version_raw)
    version = match.group(1).decode("ascii") if match else None
    help_text = outputs[1]["stdout"] or b""
    flags = ([b"--json", b"--output-schema", b"--skip-git-repo-check"] if host == "codex"
             else [b"--output-format", b"--verbose", b"--json-schema", b"--permission-prompts"])
    available = all(item["status"] == "succeeded" for item in results) and version is not None
    supported = available and all(flag in help_text for flag in flags)
    return {"host": host, "available": available, "supported": supported, "version": version,
            "structured_output": supported, "fresh_by_default": True,
            "resume_requires_explicit_session": True,
            "readonly_scope": "sandbox" if host == "codex" else "builtin_tool_allowlist",
            "configuration": "inherited", "local_process_group_supervision": os.name == "posix",
            "reason": "capabilities_observed" if supported else "required_capabilities_unavailable"}


def _read_artifact(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            raise ValueError("unsafe invocation artifact")
        raw = stream.read(PROBE_LIMIT + 1)
    if len(raw) > PROBE_LIMIT:
        raise ValueError("oversized invocation artifact")
    value = _strict_json(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid invocation artifact")
    return value, raw


def inspect_invocation(artifact_dir):
    """Reconcile an already terminal local group, without signals or replay.

    A missing terminal remains unknown, even when the old PID no longer exists.
    Any presently occupied PGID also remains unknown, including PID reuse.
    Native results were deliberately not persisted and cannot be reconstructed.
    """
    unknown = {"status": "unknown", "reason": "invocation_unverified", "terminal": False,
               "quiescent": False, "result": None, "result_available": False,
               "quiescence_scope": "owned_posix_process_group"}
    try:
        directory = Path(artifact_dir).absolute()
        if directory.is_symlink():
            return unknown
        launch, raw = _read_artifact(directory / "launch.json")
        terminal, _ = _read_artifact(directory / "terminal.json")
        if (not isinstance(launch.get("invocation"), str)
                or not re.fullmatch(r"[a-f0-9]{32}", launch["invocation"])
                or terminal.get("invocation") != launch["invocation"]
                or terminal.get("launch_sha256") != hashlib.sha256(raw).hexdigest()
                or terminal.get("quiescent") is not True
                or terminal.get("quiescence_scope") != "owned_posix_process_group"
                or terminal.get("status") not in {"succeeded", "failed", "blocked", "cancelled", "timed_out", "unknown"}):
            return unknown
        pgid = terminal.get("process_group")
        if pgid is not None:
            if type(pgid) is not int or pgid <= 1 or os.name != "posix":
                return unknown
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                pass
            else:
                return {**unknown, "invocation": launch["invocation"], "reason": "group_identity_unresolved"}
            streams = terminal.get("logmetadata", {})
            if not all(streams.get(name, {}).get("complete") is True for name in ("stdout", "stderr")):
                return unknown
        elif terminal.get("pid") is not None or terminal.get("exitcode") is not None:
            return unknown
        return {**terminal, "result": None, "result_available": False}
    except (OSError, ValueError, TypeError, RecursionError):
        return unknown
