"""Simulated fixed syscall boundaries; these tests never capture a Linux process."""

import asyncio
import copy
import json
import os
import pickle
import stat
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai_support.model_gateway import execution_capture as capture
from ai_support.model_gateway.execution_capture_records import (
    ExecutionCaptureError,
    decode_execution_capture,
)


def challenge():
    return json.dumps(
        dict(
            schema_version=1,
            kind="gateway_execution_challenge",
            challenge_id="challenge",
            operation_id="op",
            nonce="0" * 64,
            deployment_id="deployment",
            environment_id="environment",
            registration_id="registration",
            registration_revision=1,
            designation_revision=1,
            boot_id="boot",
            boot_epoch=1,
            recovery_generation=0,
            fence_revision=1,
            process_profile_sha256="1" * 64,
            issued_at="2000-01-01T00:00:00.000000Z",
            expires_at="2000-01-01T00:00:30.000000Z",
        ),
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def stat_bytes(pid=123, ticks="12345"):
    return f"{pid} (a name ) with (parens)) S {' '.join(['0'] * 18)} {ticks} 0\n".encode()


class FakeOS:
    O_RDONLY = os.O_RDONLY
    O_CLOEXEC = os.O_CLOEXEC
    O_DIRECTORY = os.O_DIRECTORY
    O_NOFOLLOW = os.O_NOFOLLOW

    def __init__(self):
        self.pid = 123
        self.proc_self = "123"
        self.machine = "x86_64"
        self.next_fd = 100
        self.opened = {}
        self.closed = []
        self.events = []
        self.fail_at = None
        self.close_failure = None
        self.ns_offset = 0
        self.start = "12345"
        self.boot = b"12345678-1234-1234-1234-123456789abc\n"
        self.groups = b"0::/fixture\n"
        self.after_read = None

    def getpid(self):
        self.events.append("pid")
        return self.pid

    def uname(self):
        return SimpleNamespace(machine=self.machine)

    def readlink(self, name, *, dir_fd):
        assert name == "self" and self.opened[dir_fd][0] == "/proc"
        return self.proc_self

    def allocate(self, name):
        if name == self.fail_at:
            raise OSError("private-path-must-not-escape")
        fd = self.next_fd
        self.next_fd += 1
        self.opened[fd] = [name, 0]
        return fd

    def pidfd_open(self, pid, flags):
        assert pid == self.pid and flags == 0
        return self.allocate("pidfd")

    def open(self, path, flags, *, dir_fd=None):
        assert flags & self.O_CLOEXEC
        if path == "/proc":
            assert dir_fd is None and flags & self.O_DIRECTORY and flags & self.O_NOFOLLOW
        elif path == "123":
            assert self.opened[dir_fd][0] == "/proc" and flags & self.O_DIRECTORY
        elif path == "sys/kernel/random/boot_id":
            assert self.opened[dir_fd][0] == "/proc" and flags & self.O_NOFOLLOW
        else:
            assert self.opened[dir_fd][0] == "123"
            assert path in {"stat", "cgroup", *("ns/" + name for name in capture.NAMESPACES)}
        return self.allocate(path)

    def read(self, fd, maximum):
        name, offset = self.opened[fd]
        data = {
            "stat": stat_bytes(ticks=self.start),
            "cgroup": self.groups,
            "sys/kernel/random/boot_id": self.boot,
        }[name]
        result = data[offset : offset + min(maximum, 11)]  # Force bounded multi-read assembly.
        self.opened[fd][1] += len(result)
        if self.after_read:
            self.after_read()
        return result

    def fstat(self, fd):
        name = self.opened[fd][0]
        return SimpleNamespace(
            st_mode=stat.S_IFDIR if name in {"/proc", "123"} else stat.S_IFREG,
            st_dev=17,
            st_ino=(capture.NAMESPACES.index(name[3:]) + 10 + self.ns_offset)
            if name.startswith("ns/")
            else 2,
        )

    def close(self, fd):
        assert fd in self.opened, "double-close"
        name = self.opened.pop(fd)[0]
        self.closed.append(fd)
        if name == self.close_failure:
            raise OSError("private-close-detail")


@pytest.fixture
def world(monkeypatch):
    system = FakeOS()
    state = SimpleNamespace(
        tick=1_000_000,
        wall=datetime(2000, 1, 1, 0, 0, 1, tzinfo=UTC),
        thread=object(),
        loop=None,
        ready=False,
        filesystem_failure=None,
    )
    version = SimpleNamespace(major=3, minor=12, micro=12, releaselevel="final", serial=0)
    interpreter = SimpleNamespace(
        platform="linux",
        byteorder="little",
        version_info=version,
        implementation=SimpleNamespace(name="cpython", cache_tag="cpython-312"),
        flags=SimpleNamespace(isolated=1, no_site=1),
    )
    monkeypatch.setattr(capture, "os", system)
    monkeypatch.setattr(capture, "sys", interpreter)
    monkeypatch.setattr(
        capture,
        "sysconfig",
        SimpleNamespace(get_config_var=lambda name: "cpython-312-x86_64-linux-gnu"),
    )
    monkeypatch.setattr(
        capture,
        "threading",
        SimpleNamespace(Event=threading.Event, current_thread=lambda: state.thread),
    )
    monkeypatch.setattr(capture, "_loop", lambda: state.loop)
    monkeypatch.setattr(capture, "time", SimpleNamespace(monotonic_ns=lambda: state.tick))
    monkeypatch.setattr(capture, "datetime", SimpleNamespace(now=lambda tz: state.wall))
    monkeypatch.setattr(
        capture,
        "select",
        SimpleNamespace(
            POLLIN=1,
            POLLHUP=16,
            POLLERR=8,
            poll=lambda: SimpleNamespace(
                register=lambda fd, mask: None,
                poll=lambda timeout: [(100, 1)] if state.ready else [],
            ),
        ),
    )
    original_filesystem = capture._require_filesystem

    def filesystem(fd, expected):
        name = system.opened[fd][0]
        if state.filesystem_failure == name:
            capture._fail("capture_unavailable")
        assert expected == (capture._NS_MAGIC if name.startswith("ns/") else capture._PROC_MAGIC)

    monkeypatch.setattr(capture, "_require_filesystem", filesystem)
    yield SimpleNamespace(
        os=system, state=state, sys=interpreter, original_filesystem=original_filesystem
    )
    assert not system.opened, "fixture observed leaked descriptors"


def error(suffix, function, *args, **kwargs):
    with pytest.raises(ExecutionCaptureError) as caught:
        function(*args, **kwargs)
    assert caught.value.code == "gateway_execution_" + suffix
    assert caught.value.args == (caught.value.code,)
    assert "private" not in str(caught.value)
    assert caught.value.__suppress_context__


def test_fixed_self_capture_reopens_namespaces_and_closes(world):
    before = world.os.next_fd
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        assert len(world.os.opened) == 10  # pidfd, root/proc, seven retained namespaces
        original_deadline = owner._deadline
        raw = owner.snapshot()
        value = json.loads(raw)
        assert value["process"]["pid"] == world.os.pid
        assert value["process"]["start_ticks"] == world.os.start
        assert value["python"]["version"] == "3.12.12"
        assert value["authority_granted"] is value["runtime_qualified"] is False
        assert decode_execution_capture(raw).raw_bytes == raw
        mutable = json.loads(raw)
        mutable["process"]["pid"] = 999
        assert json.loads(owner.snapshot())["process"]["pid"] == 123
        owner.recheck()
        assert owner._deadline == original_deadline
        assert len(world.os.opened) == 10
        assert world.os.next_fd > before + 7 * 4  # Current namespace references reopened.
    assert len(world.os.closed) == world.os.next_fd - before
    error("capture_closed", owner.snapshot)
    error("capture_closed", owner.recheck)
    error("capture_closed", owner.__enter__)


@pytest.mark.parametrize(
    "point",
    ["pidfd", "/proc", "123", "stat", "sys/kernel/random/boot_id", "ns/cgroup", "ns/net", "cgroup"],
)
def test_partial_acquisition_cleanup(world, point):
    world.os.fail_at = point
    error(
        "capture_unavailable",
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__,
    )
    assert not world.os.opened


@pytest.mark.parametrize("point", ["/proc", "123", "stat", "ns/cgroup", "ns/uts", "cgroup"])
def test_wrong_filesystem_refuses_and_closes(world, point):
    world.state.filesystem_failure = point
    error(
        "capture_unavailable",
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__,
    )


def test_real_fstatfs_fixed_structure_and_errors(world, monkeypatch):
    class Function:
        def __call__(self, fd, pointer):
            assert fd == 77
            pointer._obj.type = capture._PROC_MAGIC
            return 0

    function = Function()
    monkeypatch.setattr(capture.ctypes, "CDLL", lambda *a, **k: SimpleNamespace(fstatfs=function))
    world.original_filesystem(77, capture._PROC_MAGIC)
    error("capture_unavailable", world.original_filesystem, 77, capture._NS_MAGIC)
    assert function.argtypes == [capture.ctypes.c_int, capture.ctypes.POINTER(capture._StatFS)]
    assert capture.ctypes.sizeof(capture._StatFS) == 120
    monkeypatch.setattr(capture.ctypes, "sizeof", lambda _: 4)
    error("capture_platform", world.original_filesystem, 77, capture._PROC_MAGIC)


def test_pid_precedes_thread_loop_and_fd_use(world, monkeypatch):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        retained = dict(world.os.opened)
        world.os.pid = 999

        def forbidden():
            raise AssertionError("accessed after PID refusal")

        monkeypatch.setattr(capture.threading, "current_thread", forbidden)
        monkeypatch.setattr(capture, "_loop", forbidden)
        error("capture_owner", owner.recheck)
        error("capture_owner", owner.__exit__, None, None, None)
        assert world.os.opened == retained
        world.os.pid = 123
        monkeypatch.setattr(capture.threading, "current_thread", lambda: world.state.thread)
        monkeypatch.setattr(capture, "_loop", lambda: world.state.loop)


@pytest.mark.parametrize("key", ["thread", "loop"])
def test_foreign_thread_or_loop_refuses_without_descriptor_use(world, key):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        original = getattr(world.state, key)
        before = world.os.next_fd
        setattr(world.state, key, object())
        error("capture_owner", owner.snapshot)
        assert world.os.next_fd == before
        setattr(world.state, key, original)


def test_copy_pickle_and_manually_restored_owner_refuse(world):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        for function in (copy.copy, copy.deepcopy, pickle.dumps):
            error("capture_owner", function, owner)
        restored = object.__new__(type(owner))
        for slot in owner.__slots__:
            setattr(restored, slot, getattr(owner, slot))
        error("capture_owner", restored.snapshot)
        error("capture_owner", owner.__enter__)


@pytest.mark.parametrize(
    "key,value",
    [
        ("start", "54321"),
        ("boot", b"87654321-1234-1234-1234-123456789abc\n"),
        ("ns_offset", 1),
        ("groups", b"0::/changed\n"),
    ],
)
def test_identity_drift_refuses(world, key, value):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        setattr(world.os, key, value)
        error("capture_changed", owner.snapshot)


def test_pidfd_readiness_refuses(world):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        world.state.ready = True
        error("capture_changed", owner.recheck)


def test_proc_mount_pid_namespace_must_correspond_to_actual_self(world):
    world.os.proc_self = "456"
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event())
    try:
        error("capture_unavailable", owner.__enter__)
    finally:
        owner.__exit__(None, None, None)


def test_cancel_before_acquisition_and_during_read_closes(world):
    cancellation = threading.Event()
    cancellation.set()
    error(
        "capture_cancelled",
        capture.open_execution_capture(challenge(), cancel_event=cancellation).__enter__,
    )
    assert not world.os.opened
    cancellation.clear()
    world.os.after_read = cancellation.set
    error(
        "capture_cancelled",
        capture.open_execution_capture(challenge(), cancel_event=cancellation).__enter__,
    )


def test_deadline_is_original_and_checks_after_read(world):
    owner = capture.open_execution_capture(
        challenge(), cancel_event=threading.Event(), max_duration_ms=1
    )
    world.state.tick += 1_000_000
    error("capture_deadline", owner.__enter__)
    world.os.after_read = lambda: setattr(world.state, "tick", world.state.tick + 1_000_000)
    error(
        "capture_deadline",
        capture.open_execution_capture(
            challenge(), cancel_event=threading.Event(), max_duration_ms=1
        ).__enter__,
    )


@pytest.mark.parametrize("kind", ["cancel", "deadline"])
def test_final_admission_rejects_late_change(world, monkeypatch, kind):
    cancellation = threading.Event()
    with capture.open_execution_capture(challenge(), cancel_event=cancellation) as owner:
        original = capture.decode_execution_capture

        def late(raw):
            result = original(raw)
            if kind == "cancel":
                cancellation.set()
            else:
                world.state.tick = owner._deadline
            return result

        monkeypatch.setattr(capture, "decode_execution_capture", late)
        error("capture_cancelled" if kind == "cancel" else "capture_deadline", owner.snapshot)


def test_cleanup_attempts_every_descriptor_without_retry(world):
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__()
    outstanding = set(world.os.opened)
    world.os.close_failure = "ns/uts"
    error("capture_cleanup", owner.__exit__, None, None, None)
    assert outstanding <= set(world.os.closed) and not world.os.opened
    error("capture_closed", owner.snapshot)


def test_interrupted_close_still_attempts_remaining_descriptors(world):
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__()
    original = world.os.close
    first = True
    interruption = KeyboardInterrupt()

    def interrupted(fd):
        nonlocal first
        original(fd)
        if first:
            first = False
            raise interruption

    world.os.close = interrupted
    failure = None
    try:
        owner.__exit__(None, None, None)
    except BaseException as exc:
        failure = exc
    remaining = len(world.os.opened)
    world.os.close = original
    owner.__exit__(None, None, None)  # Test-owned recovery after recording the failed oracle.
    assert remaining == 0
    assert failure is interruption
    assert failure.__notes__ == ["gateway_execution_capture_cleanup"]


@pytest.mark.parametrize(
    "kind", [KeyboardInterrupt, SystemExit, asyncio.CancelledError, GeneratorExit]
)
@pytest.mark.parametrize(
    "stage", ["acquisition", "temporary_read", "temporary_namespace", "body", "close"]
)
def test_interruption_identity_survives_cleanup_failure(world, monkeypatch, kind, stage):
    interruption = kind("original interruption")
    cause = RuntimeError("original cause")
    interruption.__cause__ = cause
    original_args = interruption.args
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event())
    original_close = world.os.close
    attempts = []
    closing_started = False

    def closing(fd):
        attempts.append(fd)
        original_close(fd)
        if stage == "close" and closing_started and len(attempts) == 1:
            raise interruption

    world.os.close = closing
    if stage == "acquisition":
        allocate = world.os.allocate

        def allocate_interrupted(name):
            if name == "123":
                raise interruption
            return allocate(name)

        world.os.allocate = allocate_interrupted
        world.os.close_failure = "pidfd"
    elif stage == "temporary_read":

        def interrupt_read():
            raise interruption

        world.os.after_read = interrupt_read
        world.os.close_failure = "stat"
    elif stage == "temporary_namespace":
        filesystem = capture._require_filesystem

        def interrupted_namespace(fd, expected):
            if world.os.opened[fd][0] == "ns/cgroup":
                raise interruption
            filesystem(fd, expected)

        monkeypatch.setattr(capture, "_require_filesystem", interrupted_namespace)
        world.os.close_failure = "ns/cgroup"
    failure = None
    try:
        if stage in {"acquisition", "temporary_read", "temporary_namespace"}:
            owner.__enter__()
        else:
            with owner:
                attempts.clear()
                closing_started = True
                world.os.close_failure = "ns/user" if stage == "close" else "ns/uts"
                if stage == "body":
                    raise interruption
    except BaseException as exc:
        failure = exc
    assert failure is interruption
    assert failure.args == original_args and failure.__cause__ is cause
    assert failure.__notes__ == ["gateway_execution_capture_cleanup"]
    assert len(attempts) == len(set(attempts))
    assert not world.os.opened


@pytest.mark.parametrize("kind", [KeyboardInterrupt, SystemExit, asyncio.CancelledError])
def test_incoming_interruption_precedes_a_second_close_interruption(world, kind):
    original_interruption = kind()
    later_interruption = KeyboardInterrupt()
    original_close = world.os.close
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event())
    failure = None
    try:
        with owner:

            def interrupting_close(fd):
                original_close(fd)
                raise later_interruption

            world.os.close = interrupting_close
            raise original_interruption
    except BaseException as exc:
        failure = exc
    assert failure is original_interruption
    assert failure.__notes__ == ["gateway_execution_capture_cleanup"]
    assert not world.os.opened


def test_event_cancellation_is_not_replaced_by_cleanup_failure(world):
    cancellation = threading.Event()
    world.os.after_read = cancellation.set
    world.os.close_failure = "stat"
    owner = capture.open_execution_capture(challenge(), cancel_event=cancellation)
    with pytest.raises(ExecutionCaptureError) as caught:
        owner.__enter__()
    assert caught.value.code == "gateway_execution_capture_cancelled"
    assert caught.value.__notes__ == ["gateway_execution_capture_cleanup"]
    assert not world.os.opened


def test_interruption_without_cleanup_failure_has_no_cleanup_note(world):
    interruption = asyncio.CancelledError()
    caught = None
    try:
        with capture.open_execution_capture(challenge(), cancel_event=threading.Event()):
            raise interruption
    except BaseException as exc:
        caught = exc
    assert caught is interruption and not hasattr(caught, "__notes__")


def test_existing_notes_preserved_without_calling_overridden_note_hook(world):
    interruption = asyncio.CancelledError()
    interruption.add_note("existing note")

    def forbidden_note(_note):
        raise AssertionError("caller hook must not run")

    interruption.add_note = forbidden_note
    caught = None
    try:
        with capture.open_execution_capture(challenge(), cancel_event=threading.Event()):
            world.os.close_failure = "ns/uts"
            raise interruption
    except BaseException as exc:
        caught = exc
    assert caught is interruption
    assert caught.__notes__ == ["existing note", "gateway_execution_capture_cleanup"]


def test_pending_interruption_does_not_allow_foreign_pid_cleanup(world):
    owner = capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__()
    interruption = asyncio.CancelledError()
    before = list(world.os.closed)
    world.os.pid = 999
    failure = None
    try:
        owner.__exit__(type(interruption), interruption, None)
    except BaseException as exc:
        failure = exc
    finally:
        world.os.pid = 123
    assert failure is interruption
    assert failure.__notes__ == ["gateway_execution_capture_cleanup"]
    assert world.os.closed == before
    owner.__exit__(None, None, None)


def test_ordinary_body_and_cleanup_failure_retains_cleanup_error(world):
    with (
        pytest.raises(ExecutionCaptureError, match="gateway_execution_capture_cleanup"),
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()),
    ):
        world.os.close_failure = "ns/uts"
        raise RuntimeError("ordinary body failure")


def test_body_exception_closes_without_replacement(world):
    with (
        pytest.raises(RuntimeError, match="body failed"),
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()),
    ):
        raise RuntimeError("body failed")
    assert not world.os.opened


def test_middle_snapshot_os_error_is_sanitized(world, monkeypatch):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        original = capture._ExecutionCaptureOwner._observe
        calls = 0

        def fail_second(instance, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("private-read-detail")
            return original(instance, **kwargs)

        monkeypatch.setattr(capture._ExecutionCaptureOwner, "_observe", fail_second)
        error("capture_unavailable", owner.snapshot)


def test_middle_observation_drift_cannot_hide_between_matching_rechecks(world, monkeypatch):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        original = capture._ExecutionCaptureOwner._observe
        calls = 0

        def transient(instance, **kwargs):
            nonlocal calls
            calls += 1
            observed = original(instance, **kwargs)
            if calls == 2:
                observed["cgroup_memberships"][0]["path"] = "/transient"
            return observed

        monkeypatch.setattr(capture._ExecutionCaptureOwner, "_observe", transient)
        error("capture_changed", owner.snapshot)


def test_pid_first_also_protects_temporary_descriptor_cleanup(world):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        before = len(world.os.closed)
        world.os.after_read = lambda: setattr(world.os, "pid", 999)
        try:
            error("capture_owner", owner._read, owner._proc, "stat", 4096)
            assert len(world.os.closed) == before
        finally:
            world.os.pid = 123
            world.os.after_read = None


@pytest.mark.parametrize("value", [True, False, 0, 1001, 1.5, None])
def test_duration_bounds(world, value):
    error(
        "record_input",
        capture.open_execution_capture,
        challenge(),
        cancel_event=threading.Event(),
        max_duration_ms=value,
    )


def test_event_must_be_exact_original_type(world):
    class Derived(threading.Event):
        pass

    for event in (None, object(), Derived()):
        error("record_input", capture.open_execution_capture, challenge(), cancel_event=event)


@pytest.mark.parametrize(
    "part,key,value",
    [
        ("version_info", "releaselevel", "candidate"),
        ("version_info", "serial", 1),
        ("version_info", "micro", True),
        ("implementation", "cache_tag", None),
        ("implementation", "name", "pypy"),
        ("flags", "isolated", True),
        ("flags", "no_site", 2),
    ],
)
def test_actual_interpreter_rejections(world, part, key, value):
    setattr(getattr(world.sys, part), key, value)
    error(
        "capture_platform",
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__,
    )


def test_actual_false_flags_preserved_and_not_filled_from_profile(world):
    world.sys.flags.isolated = world.sys.flags.no_site = 0
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        value = json.loads(owner.snapshot())
        assert value["python"]["isolated"] is value["python"]["no_site"] is False


def test_actual_null_soabi_and_string_subclass_refuse(world, monkeypatch):
    class Derived(str):
        pass

    world.sys.implementation.name = Derived("cpython")
    error("capture_platform", capture._actual_python)
    world.sys.implementation.name = "cpython"
    monkeypatch.setattr(capture.sysconfig, "get_config_var", lambda _: None)
    error("capture_platform", capture._actual_python)


def test_elapsed_is_monotonic_and_independent_of_wall_clock(world):
    world.os.after_read = lambda: setattr(world.state, "tick", world.state.tick + 7)
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        value = json.loads(owner.snapshot())
        assert value["started_at"] == value["finished_at"]
        assert int(value["elapsed_ns"]) > 0


def test_expiry_endpoint_refuses_snapshot_and_closes(world):
    with capture.open_execution_capture(challenge(), cancel_event=threading.Event()) as owner:
        world.state.wall = datetime(2000, 1, 1, 0, 0, 30, tzinfo=UTC)
        error("capture_correspondence", owner.snapshot)


@pytest.mark.parametrize("field,value", [("boot", b"x" * 129), ("groups", b"x" * 16385)])
def test_bounded_fixed_reads_never_truncate(world, field, value):
    setattr(world.os, field, value)
    error(
        "record_bounds",
        capture.open_execution_capture(challenge(), cancel_event=threading.Event()).__enter__,
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"123 x S 1\n",
        stat_bytes(pid=124),
        stat_bytes(ticks="0"),
        stat_bytes(ticks="01"),
        stat_bytes(ticks="18446744073709551616"),
        b"x" * 4097,
        stat_bytes().replace(b" S ", b" ?? "),
    ],
)
def test_stat_malformed(raw):
    error("record_input", capture._stat_start, raw, 123)


def test_stat_parentheses_and_space_in_command():
    assert capture._stat_start(stat_bytes(), 123) == "12345"


@pytest.mark.parametrize(
    "raw",
    [
        b"0::/",
        b"0::/\n\n",
        b"0:cpu:/\n",
        b"1::/\n",
        b"01:cpu:/\n",
        b"1:cpu,cpu:/\n",
        b"1:name=a,name=b:/\n",
        b"1:cpu ,memory:/\n",
        b"0::/a/../b\n",
        b"0::/\x00\n",
        b"0::/\xff\n",
        b"0::/\n0::/other\n",
    ],
)
def test_proc_cgroup_malformed(raw):
    error("record_input", capture._cgroups, raw)


def test_proc_cgroup_preserves_named_tokens_colon_path_and_canonical_sort():
    assert capture._cgroups(b"2:name=systemd,cpu:/x:y\n0::/\n") == [
        dict(hierarchy_id=0, controllers=[], path="/"),
        dict(hierarchy_id=2, controllers=["cpu", "name=systemd"], path="/x:y"),
    ]
    assert capture._cgroups(b"") == []
    error("record_bounds", capture._cgroups, b"x" * 16385)
