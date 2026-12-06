"""Fixed local provenance proof, not a sandbox for untrusted programs."""

import base64
import errno
import json
import os
import platform
import selectors
import signal
import stat
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

_INPUT_LIMIT = 4 * 1024 * 1024
_OUTPUT_LIMIT = 4096
_SECONDS = 60
_BYTES = ("raw_revision", "raw_payload", "public_key_pem", "bundle_bytes")
_FIELDS = {
    *_BYTES,
    "trust_policy",
    "signer_identity",
    "expected_repository_binding_id",
    "expected_environment_id",
    "expected_deployment_id",
    "cosign_executable",
}
_AUDIT_ARCH_X86_64 = 0xC000003E
_DENIED = (*range(41, 56), 288, 299, 307, 425, 426, 427)
_ERRNO = 0x00050000 | errno.EPERM
_ALLOW = 0x7FFF0000
_FAILED_QUIESCENT = 70
_RESULT_FIELDS = {
    "denied_errno",
    "revision_sha256",
    "payload_sha256",
    "verifier_sha256",
    "qualified_for_runtime",
}


def _linux_filter():
    # Linux v6.12 syscall_64.tbl. No caller-selected syscall or filter policy.
    rows = [
        (0x20, 0, 0, 4),  # LD arch
        (0x15, 1, 0, _AUDIT_ARCH_X86_64),
        (0x06, 0, 0, 0x80000000),  # KILL_PROCESS for another ABI
        (0x20, 0, 0, 0),  # LD nr
        (0x45, 0, 1, 0x40000000),  # x32 bit
        (0x06, 0, 0, _ERRNO),
        (0x35, 0, 2, 512),  # legacy x32-only range, also reject without ABI bit
        (0x25, 1, 0, 547),
        (0x06, 0, 0, _ERRNO),
    ]
    for number in _DENIED:
        rows.extend(((0x15, 0, 1, number), (0x06, 0, 0, _ERRNO)))
    return (*rows, (0x06, 0, 0, _ALLOW))


def _linux_deny_network():
    import ctypes

    if platform.machine() != "x86_64" or ctypes.sizeof(ctypes.c_void_p) != 8:
        raise RuntimeError("network_proof_platform")

    class Filter(ctypes.Structure):
        _fields_ = [
            ("code", ctypes.c_ushort),
            ("jt", ctypes.c_ubyte),
            ("jf", ctypes.c_ubyte),
            ("k", ctypes.c_uint32),
        ]

    class Program(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(Filter))]

    rows = _linux_filter()
    instructions = (Filter * len(rows))(*(Filter(*row) for row in rows))
    program = Program(len(rows), instructions)
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.restype = ctypes.c_int
    if libc.prctl(38, ctypes.c_ulong(1), 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise RuntimeError("network_proof_no_new_privs")
    if libc.prctl(22, 2, ctypes.byref(program), 0, 0) != 0:  # PR_SET_SECCOMP/FILTER
        raise RuntimeError("network_proof_filter")


def _socket_denial():
    import socket

    try:
        with socket.socket() as connection:
            connection.settimeout(1)
            connection.connect(("127.0.0.1", 9))
    except OSError as error:
        if error.errno in (errno.EPERM, errno.EACCES):
            return error.errno
    raise RuntimeError("network_proof_not_denied")


def _emit(value):
    raw = json.dumps(value, sort_keys=True).encode("ascii") + b"\n"
    if len(raw) > 512 or os.write(1, raw) != len(raw):
        raise RuntimeError("network_proof_output")


def _verify_child(path, retained, errors, *, cancel_event):
    # -I -S starts without site/application imports or test-runner monkeypatches.
    if any(stat.S_ISSOCK(os.fstat(fd).st_mode) for fd in (0, 1, 2)):
        raise RuntimeError("network_proof_stdio")
    if sys.platform == "linux":
        _linux_deny_network()
    elif sys.platform != "darwin":
        raise RuntimeError("network_proof_platform")
    denied = _socket_denial()

    import site

    site.main()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    from ai_support import _protected_key
    from ai_support.configuration_artifacts import verify_configuration_revision

    with path.open("rb") as stream:
        raw = stream.read(_INPUT_LIMIT + 1)
    if len(raw) > _INPUT_LIMIT:
        raise RuntimeError("network_proof_input")
    values = json.loads(raw)
    if type(values) is not dict or set(values) != _FIELDS:
        raise RuntimeError("network_proof_input")
    for key in _BYTES:
        values[key] = base64.b64decode(values[key], validate=True)
    values["cosign_executable"] = Path(values["cosign_executable"])
    original = _protected_key.subprocess.Popen

    class Observed(original):
        def __init__(self, *args, **kwargs):
            if retained[0] is not None:
                raise RuntimeError("network_proof_child")
            super().__init__(*args, **kwargs)
            retained[0] = self  # Preallocated owner slot, before fallible publication.
            try:
                if kwargs.get("start_new_session") is not True:
                    raise RuntimeError("network_proof_child")
                _emit({"cosign_pid": self.pid, "cosign_pgid": os.getpgid(self.pid)})
            except BaseException:
                # Never prevent the real handle reaching product with/finally.
                errors.append(True)

    try:
        _protected_key.subprocess.Popen = Observed
        result = verify_configuration_revision(**values, cancel_event=cancel_event)
    finally:
        _protected_key.subprocess.Popen = original
    if errors or retained[0] is None:
        raise RuntimeError("network_proof_verifier_cleanup")
    if (
        result.revision_bytes != values["raw_revision"]
        or result.payload_bytes != values["raw_payload"]
    ):
        raise RuntimeError("network_proof_result")
    return {
        "denied_errno": denied,
        "revision_sha256": result.revision_sha256,
        "payload_sha256": result.payload_sha256,
        "verifier_sha256": result.verifier_sha256,
        "qualified_for_runtime": result.qualified_for_runtime,
    }


def _reap_verifier(process):
    delayed = False
    while process is not None:
        try:
            if process.poll() is not None:
                return delayed
            delayed = True
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            delayed = True
        time.sleep(0.05)
    return delayed


def _child(path):
    # Only this outer owner assigns the reserved cleanup disposition, after reap.
    retained, errors, cancelled, prior = [None], [], [], {}
    cancel_event = threading.Event()
    failed = False
    result = None

    def cancel(sig, _frame):
        cancel_event.set()
        if not cancelled:
            cancelled.append(sig)

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            prior[sig] = signal.getsignal(sig)
            signal.signal(sig, cancel)
        try:
            result = _verify_child(path, retained, errors, cancel_event=cancel_event)
        except BaseException:
            # A supplied SystemExit(70) is not itself a cleanup acknowledgement.
            failed = True
        finally:
            delayed = _reap_verifier(retained[0])
        if not (failed or delayed or cancelled or errors):
            try:
                _emit(result)
                return 0
            except BaseException:
                pass  # Broken stdout cannot remove the already-proven custody fact.
        return _FAILED_QUIESCENT
    finally:
        for sig, handler in prior.items():
            signal.signal(sig, handler)


class _Output:
    def __init__(self):
        self.pids = []
        self.records = []
        self.pending = bytearray()
        self.count = 0
        self.eof = False
        self.invalid = False

    def feed(self, data):
        if not data:
            self.eof = True
            if self.pending:
                self.invalid = True
            return
        if self.invalid:
            return  # Continue draining without storing/parsing untrusted excess.
        self.count += len(data)
        try:
            if self.count > _OUTPUT_LIMIT:
                raise ValueError
            self.pending.extend(data)
            while b"\n" in self.pending:
                line, _, rest = self.pending.partition(b"\n")
                self.pending[:] = rest
                record = json.loads(line)
                if type(record) is not dict:
                    raise ValueError
                if set(record) == {"cosign_pid", "cosign_pgid"}:
                    pid = record["cosign_pid"]
                    if (
                        type(pid) is not int
                        or pid <= 1
                        or type(record["cosign_pgid"]) is not int
                        or record["cosign_pgid"] != pid
                        or self.pids
                    ):
                        raise ValueError
                    self.pids.append(pid)
                elif set(record) == _RESULT_FIELDS and not self.records:
                    self.records.append(record)
                else:
                    raise ValueError
        except (ValueError, UnicodeError):
            self.invalid = True
            self.pending.clear()
            raise RuntimeError("network_proof_output") from None


def _receive(selector, capture, timeout):
    for key, _ in selector.select(timeout):
        try:
            data = os.read(key.fd, 1024)
        except OSError:
            capture.invalid = capture.eof = True
            selector.unregister(key.fileobj)
            raise RuntimeError("network_proof_output") from None
        if not data:
            selector.unregister(key.fileobj)
        capture.feed(data)


def _read_child(process, capture, cancelled):
    deadline = time.monotonic() + _SECONDS
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0 or cancelled:
                raise RuntimeError("network_proof_timeout")
            _receive(selector, capture, min(remaining, 0.1))
        remaining = deadline - time.monotonic()
        if remaining <= 0 or capture.invalid or process.wait(timeout=remaining) != 0:
            raise RuntimeError("network_proof_child")
    if len(capture.records) != 1 or len(capture.pids) != 1:
        raise RuntimeError("network_proof_result")
    return capture.records[0]


def _cleanup(process, capture):
    if process.poll() is None:
        with suppress(OSError):
            process.terminate()
    warned = False
    with selectors.DefaultSelector() as selector:
        if not capture.eof:
            selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            # Operation timeout does not authorize losing a separate-session child.
            with suppress(OSError, RuntimeError):
                _receive(selector, capture, 0.1)
            code = None
            try:
                code = process.poll()
                if code is not None and capture.eof:
                    if process.wait(timeout=1) != code:
                        raise RuntimeError("network_proof_child")
                    if code == _FAILED_QUIESCENT:
                        return
                    if (
                        code == 0
                        and not capture.invalid
                        and len(capture.pids) == 1
                        and len(capture.records) == 1
                    ):
                        try:
                            os.kill(capture.pids[0], 0)
                        except ProcessLookupError:
                            return
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                pass
            if code is not None and not warned:
                with suppress(OSError):
                    os.write(2, b"network_proof_cleanup_pending\n")
                warned = True
            # Retain the exact owner even after malformed/lost output or abrupt exit.
            # No timer or proof-process exit alone establishes verifier absence.
            time.sleep(0.05)


def prove_configuration_network_denial(inputs, directory):
    """Run exactly the native configuration verifier and denial canary together."""
    if set(inputs) != _FIELDS:
        raise RuntimeError("network_proof_input")
    values = dict(inputs)
    for key in _BYTES:
        values[key] = base64.b64encode(values[key]).decode("ascii")
    values["cosign_executable"] = str(values["cosign_executable"])
    raw = json.dumps(values).encode("ascii")
    if len(raw) > _INPUT_LIMIT:
        raise RuntimeError("network_proof_input")
    path = directory / "network-proof-input.json"
    argv = [sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()), str(path)]
    if sys.platform == "darwin":
        argv[:0] = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]
    elif sys.platform != "linux" or platform.machine() != "x86_64":
        raise RuntimeError("network_proof_platform")
    capture = _Output()
    cancelled = []
    prior = {}
    created = False

    def cancel(sig, _frame):
        if not cancelled:
            cancelled.append(sig)

    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            prior[sig] = signal.getsignal(sig)
            signal.signal(sig, cancel)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        created = True
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(raw)
        if cancelled:
            raise RuntimeError("network_proof_cancelled")
        with subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
            env={
                "HOME": str(directory),
                "TMPDIR": str(directory),
                "PATH": "/usr/bin:/bin",
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        ) as process:
            try:
                return _read_child(process, capture, cancelled)
            finally:
                _cleanup(process, capture)
    finally:
        try:
            if created:
                path.unlink(missing_ok=True)
        finally:
            for sig, handler in prior.items():
                signal.signal(sig, handler)
            if cancelled:
                signal.raise_signal(cancelled[0])


def _entry(arguments):
    try:
        if len(arguments) != 1:
            raise RuntimeError("network_proof_input")
        return _child(Path(arguments[0]))
    except BaseException:
        return 1  # Never translate an arbitrary exception/SystemExit into cleanup proof.


if __name__ == "__main__":
    raise SystemExit(_entry(sys.argv[1:]))
