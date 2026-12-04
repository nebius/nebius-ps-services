"""Project supervision bound to an observed native application lifetime.

No daemon, service, heartbeat expiry, process-name scan or app signal is used.
Process identity is sampled from kernel birth time plus boot and executable.
The private records are same-user evidence, not an authorization token.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from local_workflow import hosts


class SupervisorError(RuntimeError):
    """A launch or application identity cannot safely be established."""


class _BsdInfo(ctypes.Structure):
    # Public Darwin proc_bsdinfo, apple-oss-distributions/xnu bsd/sys/proc_info.h.
    # https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/proc_info.h
    # https://github.com/apple-oss-distributions/xnu/blob/main/libsyscall/wrappers/libproc/libproc.h
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "flags", "status", "xstatus", "pid", "ppid", "uid", "gid", "ruid",
        "rgid", "svuid", "svgid", "reserved",
    )] + [("comm", ctypes.c_char * 16), ("name", ctypes.c_char * 32)] + [
        (name, ctypes.c_uint32) for name in ("nfiles", "pgid", "jobc", "tdev", "tpgid")
    ] + [("nice", ctypes.c_int32), ("start_sec", ctypes.c_uint64),
         ("start_usec", ctypes.c_uint64)]


def _darwin_probe(pid):
    if ctypes.sizeof(_BsdInfo) != 136 or _BsdInfo.start_sec.offset != 120:
        raise SupervisorError("unsupported process identity ABI")
    library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    library.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                                   ctypes.c_void_p, ctypes.c_int]
    library.proc_pidinfo.restype = ctypes.c_int
    library.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    library.proc_pidpath.restype = ctypes.c_int
    system = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    system.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p,
                                  ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
                                  ctypes.c_size_t]
    system.sysctlbyname.restype = ctypes.c_int
    boot = ctypes.create_string_buffer(37)
    size = ctypes.c_size_t(len(boot))
    if system.sysctlbyname(b"kern.bootsessionuuid", boot, ctypes.byref(size), None, 0):
        raise SupervisorError("boot identity is unavailable")
    info, after = _BsdInfo(), _BsdInfo()
    length = ctypes.sizeof(info)
    if library.proc_pidinfo(pid, 3, 0, ctypes.byref(info), length) != length:
        if ctypes.get_errno() in {errno.ESRCH, errno.ENOENT}:
            return None
        raise SupervisorError("process identity is unavailable")
    if info.status == 5:  # SZOMB: an exited app has no continuing lifetime.
        return None
    executable = ctypes.create_string_buffer(4096)
    if library.proc_pidpath(pid, executable, len(executable)) <= 0:
        raise SupervisorError("process executable is unavailable")
    if library.proc_pidinfo(pid, 3, 0, ctypes.byref(after), length) != length:
        raise SupervisorError("process changed during observation")
    before_key = (info.pid, info.ppid, info.uid, info.start_sec, info.start_usec)
    after_key = (after.pid, after.ppid, after.uid, after.start_sec, after.start_usec)
    if (before_key != after_key or after.status == 5 or info.pid != pid
            or info.start_sec <= 0 or info.start_usec >= 1000000):
        raise SupervisorError("process changed during observation")
    return {"pid": pid, "ppid": info.ppid, "uid": info.uid,
            "start_identity": f"darwin:{uuid.UUID(boot.value.decode())}:{info.start_sec}:{info.start_usec}",
            "executable": executable.value.decode()}


def _linux_probe(pid):
    root = Path("/proc") / str(pid)
    try:
        before = (root / "stat").read_text()
        values = before[before.rindex(")") + 2:].split()
        if values[0] in {"Z", "X", "x"}:
            return None
        executable = os.readlink(root / "exe")
        owner = root.stat().st_uid
        after = (root / "stat").read_text()
        again = after[after.rindex(")") + 2:].split()
        # https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html
        # ppid is field 4; starttime is field 22.
        if (values[1], values[19]) != (again[1], again[19]) or again[0] in {"Z", "X", "x"}:
            raise SupervisorError("process changed during observation")
        boot = uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip())
        return {"pid": pid, "ppid": int(values[1]), "uid": owner,
                "start_identity": f"linux:{boot}:{int(values[19])}", "executable": executable}
    except FileNotFoundError:
        return None


def _probe(pid):
    if type(pid) is not int or not 0 < pid < 2**31:
        raise SupervisorError("invalid process identity")
    try:
        if sys.platform == "darwin":
            return _darwin_probe(pid)
        if sys.platform.startswith("linux"):
            return _linux_probe(pid)
    except (OSError, ValueError, IndexError, UnicodeError) as error:
        raise SupervisorError("process identity is unavailable") from error
    raise SupervisorError("process identity is unsupported on this platform")


def _identity(row, host):
    return {"pid": row["pid"], "start_identity": row["start_identity"],
            "executable": row["executable"], "host": host}


def _valid(identity):
    if (not isinstance(identity, dict)
            or set(identity) != {"pid", "start_identity", "executable", "host"}
            or type(identity["pid"]) is not int or not 0 < identity["pid"] < 2**31
            or identity["host"] not in {"codex", "claude"}
            or not isinstance(identity["start_identity"], str)
            or not 1 <= len(identity["start_identity"]) <= 160
            or not isinstance(identity["executable"], str)
            or not Path(identity["executable"]).is_absolute()):
        raise SupervisorError("invalid process identity record")
    return identity


def alive(identity):
    """False means absent, exited or replaced; unreadable identity raises."""
    identity = _valid(identity)
    row = _probe(identity["pid"])
    return bool(row and row["uid"] == os.getuid()
                and _identity(row, identity["host"]) == identity)


def discover_app(host):
    """Find the topmost contiguous same-host executable in this ancestor chain.

    Generic node/python launchers are intentionally not guessed to be an app.
    The first verified non-native parent ends the native application's chain.
    Host names in environment or argv never establish application identity.
    """
    if host not in {"codex", "claude"}:
        raise SupervisorError("unsupported application host")
    if os.environ.get("LOCAL_WORKFLOW_CHILD") == "1":
        raise SupervisorError("worker children cannot attach a project supervisor")
    pid, seen, chain, matches = os.getpid(), set(), [], []
    for _ in range(64):
        if pid == 1:
            break
        if pid in seen or pid <= 0:
            raise SupervisorError("application ancestry is ambiguous")
        seen.add(pid)
        row = _probe(pid)
        if row is None:
            raise SupervisorError("application ancestry changed")
        chain.append(row)
        name = Path(row["executable"]).name.casefold()
        if name in {"codex", "claude"}:
            if row["uid"] != os.getuid() or name != host:
                raise SupervisorError("application ancestry has conflicting hosts")
            matches.append(_identity(row, host))
        elif matches:
            # Shells and other launchers alike end the contiguous native chain.
            # Do not cross a wrapper into an unrelated outer application. The
            # boundary's complete kernel identity is rechecked below as well.
            break
        pid = row["ppid"]
    else:
        raise SupervisorError("application ancestry exceeds its bound")
    if not matches:
        raise SupervisorError("a supported application ancestor was not observed")
    for before in chain:
        if _probe(before["pid"]) != before:
            raise SupervisorError("application ancestry changed")
    return matches[-1]


def _path(path, *, directory=False):
    path = Path(path).absolute()
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise SupervisorError("supervisor paths cannot contain symlinks")
        if part != path:
            sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
            if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022 and not sticky:
                raise SupervisorError("supervisor ancestry is unsafe")
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise SupervisorError("supervisor state must be owned and private")
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            raise SupervisorError("supervisor state directory is invalid")
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise SupervisorError("supervisor state file is invalid")
    return path


def _read(path):
    path = _path(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                or before.st_mode & 0o077 or before.st_nlink != 1):
            raise SupervisorError("supervisor state file is unsafe")
        raw = os.read(descriptor, 1024 * 1024 + 1)
        after = os.fstat(descriptor)
        bound = path.lstat()
        def key(row):
            return (row.st_dev, row.st_ino, row.st_uid, row.st_mode, row.st_nlink,
                    row.st_size, row.st_mtime_ns, row.st_ctime_ns)
        if key(before) != key(after) or key(after) != key(bound) or len(raw) > 1024 * 1024:
            raise SupervisorError("supervisor state changed while reading")
        return hosts._strict_json(raw)
    finally:
        os.close(descriptor)


def _write(path, value):
    path = Path(path)
    _path(path.parent, directory=True)
    if path.exists() or path.is_symlink():
        _path(path)
    descriptor, temporary = tempfile.mkstemp(prefix=".supervisor-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def _lock(path):
    _path(Path(path).parent, directory=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        _path(path)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise SupervisorError("supervisor operation is already active") from error
        yield
    finally:
        os.close(descriptor)


def _admission(project_dir, host):
    project_dir = _path(project_dir, directory=True)
    config = _read(project_dir / "project.json")
    if config.get("schema") != "local-workflow/project-v1" or config.get("host") != host:
        raise SupervisorError("project host or admission is invalid")
    database = _path(config["database"])
    from local_workflow.project_store import ProjectStore
    admitted = ProjectStore(database, create=False).project()
    if admitted["config"] != config:
        raise SupervisorError("project config differs from its admitted database")
    return config, admitted["state"]


def _execute(project_dir, callback):
    from local_workflow.watcher import run
    return run(project_dir, callback)


def _pinned_script(config):
    from local_workflow.runner import verify_release
    release = config["release"]
    verify_release(release)
    script = Path(release["root"]) / "worktree/scripts/local_workflow/supervisor.py"
    # The verified manifest must actually bind this entry point, not just a subset.
    manifest = hosts._strict_json((Path(release["root"]) / "release.json").read_bytes())
    relative = "worktree/scripts/local_workflow/supervisor.py"
    if manifest["files"].get(relative) != hashlib.sha256(script.read_bytes()).hexdigest():
        raise SupervisorError("supervisor entry point is not in the pinned release")
    return script.resolve(strict=True)


def ensure(project_dir, host, app_identity=None):
    """Attach once to an admitted project; never restart an uncertain launch."""
    try:
        if host not in {"codex", "claude"} or os.environ.get("LOCAL_WORKFLOW_CHILD") == "1":
            raise SupervisorError("worker children cannot attach a project supervisor")
        project_dir = _path(project_dir, directory=True)
        with _lock(project_dir / "supervisor-launch.lock"):
            current_path = project_dir / "supervisor.json"
            if current_path.exists() or current_path.is_symlink():
                current = _read(current_path)
                process = current.get("process")
                if process and alive(process):
                    return {"status": "running", "existing": True, "process": process,
                            "invocation": current["invocation"]}
                if current.get("status") == "launching":
                    return {"status": "unknown", "reason": "launch_handshake_unverified"}
            config = _read(project_dir / "project.json")
            if config.get("host") != host:
                return {"status": "not_started", "reason": "owning_host_required"}
            config, state = _admission(project_dir, host)
            if state not in {"active", "interrupted", "cancelling", "blocked"}:
                return {"status": "not_started", "project_state": state}
            actual = discover_app(host)
            if app_identity is not None and _valid(app_identity) != actual:
                raise SupervisorError("supplied app is not the observed application ancestor")
            nonce = uuid.uuid4().hex
            script = _pinned_script(config)
            folder = project_dir / "supervisors"
            folder.mkdir(mode=0o700, exist_ok=True)
            _path(folder, directory=True)
            attempt = folder / nonce
            attempt.mkdir(mode=0o700)
            launch = {"schema": "local-workflow/supervisor-v1", "invocation": nonce,
                      "status": "launching", "app_identity": actual, "process": None,
                      "project_sha256": hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()}
            identity_file = attempt / "app.json"
            _write(identity_file, launch)
            _write(current_path, launch)  # Durable intent precedes Popen.
            log = os.open(attempt / "supervisor.log", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                child = subprocess.Popen(
                    [sys.executable, "-B", str(script), "--project-dir", str(project_dir),
                     "--app-identity-file", str(identity_file)],
                    cwd=project_dir, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    start_new_session=True, close_fds=True,
                    env={**os.environ, "LOCAL_WORKFLOW_CHILD": "1"})
            finally:
                os.close(log)
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                current = _read(current_path)
                if current.get("invocation") != nonce:
                    raise SupervisorError("supervisor reservation changed")
                if current.get("process") and current["process"]["pid"] == child.pid:
                    if current.get("status") == "running" and alive(current["process"]):
                        return {"status": "running", "existing": False, "process": current["process"],
                                "invocation": nonce}
                    if current.get("status") == "stopped":
                        child.wait(timeout=1)
                        return {"status": "stopped", "invocation": nonce}
                if child.poll() is not None:
                    return {"status": "unknown", "reason": "launch_exited_without_handshake"}
                time.sleep(0.025)
            return {"status": "unknown", "reason": "launch_handshake_unverified"}
    except (SupervisorError, OSError, ValueError, KeyError, TypeError):
        return {"status": "blocked", "reason": "application_or_supervisor_identity_unverified"}


def serve(project_dir, app_identity, *, invocation=None):
    """Watch accepted work for this app lifetime; the coordinator owns effects."""
    app_identity = _valid(app_identity)
    project_dir = _path(project_dir, directory=True)
    with _lock(project_dir / "supervisor.lock"):
        record = _read(project_dir / "supervisor.json")
        if (record.get("status") != "launching" or record.get("app_identity") != app_identity
                or invocation is not None and record.get("invocation") != invocation):
            raise SupervisorError("supervisor launch authority changed")
        config, state = _admission(project_dir, app_identity["host"])
        expected = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        if record.get("project_sha256") != expected or state not in {"active", "interrupted", "cancelling", "blocked"}:
            raise SupervisorError("project admission changed before supervision")
        process = _probe(os.getpid())
        if process is None or process["uid"] != os.getuid() or not alive(app_identity):
            raise SupervisorError("application lifetime ended before supervision")
        stopped = False
        previous = {}
        def stop(_number, _frame):
            nonlocal stopped
            stopped = True
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous[number] = signal.signal(number, stop)
        last_sample, memory = 0.0, {"status": "unknown"}
        def stop_requested():
            nonlocal last_sample, memory
            if stopped:
                return True
            try:
                if not alive(app_identity):
                    return True
                now = time.monotonic()
                if now - last_sample >= 1:
                    memory, last_sample = hosts._memory_sample(), now
                return memory.get("status") not in {"normal", "warning"}
            except (SupervisorError, OSError, ValueError):
                return True
        record.update(status="running", process=_identity(process, app_identity["host"]))
        _write(project_dir / "supervisor.json", record)
        result = {"status": "interrupted"}
        try:
            result = _execute(project_dir, stop_requested)
            return result
        finally:
            record.update(status="stopped")
            _write(project_dir / "supervisor.json", record)
            for number, handler in previous.items():
                signal.signal(number, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project-dir", type=Path, required=True)
    parser.add_argument("--app-identity-file", type=Path, required=True)
    args = parser.parse_args()
    try:
        project = _path(args.project_dir, directory=True)
        launch = _read(args.app_identity_file)
        if not args.app_identity_file.absolute().is_relative_to(project / "supervisors"):
            raise SupervisorError("app observation file is outside its launch")
        if launch != _read(project / "supervisor.json"):
            raise SupervisorError("app observation differs from the pending launch")
        serve(project, launch["app_identity"], invocation=launch["invocation"])
        return 0
    except Exception as error:
        # Never persist exception text, project content, argv or native transcripts.
        location = None
        frame = error.__traceback__
        while frame is not None:
            if Path(frame.tb_frame.f_code.co_filename).name == "supervisor.py":
                location = frame.tb_lineno
            frame = frame.tb_next
        print(json.dumps({"status": "blocked", "reason": "supervisor_failed",
                          "exception_type": type(error).__name__, "source_line": location}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
