"""Actual local child custody; fault scripts are fixtures, never product inputs."""

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from tests.unit.test_resource_measurements import scope as scope

from ai_support import resource_measurement_process as product
from ai_support.resource_measurements import MeasurementUnavailable


def owner(scope):
    info = scope.stat()
    return product.CgroupMeasurementProcess(
        str(scope),
        expected_identity=(info.st_dev, info.st_ino),
    )


def absent(instance):
    assert instance.quiescent and instance._child.poll() is not None
    with pytest.raises(ProcessLookupError):
        os.killpg(instance._child.pid, 0)
    assert all(
        stream.closed
        for stream in (
            instance._child.stdin,
            instance._child.stdout,
            instance._child.stderr,
        )
    )


def fault_child(monkeypatch, body):
    original = subprocess.Popen

    def controlled(args, **kwargs):
        assert args == (sys.executable, "-I", "-B", "-m", "ai_support._resource_measurement_child")
        assert kwargs["env"] == {} and kwargs["cwd"] == "/"
        assert kwargs["close_fds"] and kwargs["start_new_session"]
        return original((sys.executable, "-I", "-B", "-c", body), **kwargs)

    monkeypatch.setattr(product.subprocess, "Popen", controlled)


def test_real_fixed_child_returns_partial_result_only_after_reap(scope):
    instance = owner(scope)
    result = instance.capture()
    assert result.memory_bytes == 700 and result.pids == 4
    assert result.completeness == "partial" and not result.qualified_for_runtime
    assert result.directory_identity == (scope.stat().st_dev, scope.stat().st_ino)
    absent(instance)
    assert instance.stop()
    with pytest.raises(MeasurementUnavailable):
        instance.capture()


def test_real_fixed_child_rejects_invalid_file_and_identity(scope):
    (scope / "memory.current").write_text("broken\n")
    instance = owner(scope)
    with pytest.raises(MeasurementUnavailable):
        instance.capture()
    absent(instance)
    wrong = product.CgroupMeasurementProcess(str(scope), expected_identity=(0, 0))
    with pytest.raises(MeasurementUnavailable):
        wrong.capture()
    absent(wrong)


@pytest.mark.parametrize(
    "body",
    [
        "import sys; sys.stdin.buffer.read(); sys.stdout.write('{}')",
        "import sys; sys.stdin.buffer.read(); sys.stdout.write('{')",
        "import sys; sys.stdin.buffer.read(); raise SystemExit(9)",
        "import os,sys; sys.stdin.buffer.read(); os.write(1,b'x'*300000)",
        "import os,sys; sys.stdin.buffer.read(); os.write(2,b'x'*300000)",
    ],
)
def test_fault_output_and_child_exit_never_yield_measurements(scope, monkeypatch, body):
    fault_child(monkeypatch, body)
    instance = owner(scope)
    try:
        with pytest.raises(MeasurementUnavailable):
            instance.capture()
        absent(instance)
    finally:
        assert instance.stop(cleanup_timeout_ms=1000)


def blocked_child(tmp_path):
    fifo, ready = tmp_path / "blocked-io", tmp_path / "reader-ready"
    os.mkfifo(fifo)
    body = (
        "import os,sys; sys.stdin.buffer.read(); "
        f"open({str(ready)!r},'w').close(); os.open({str(fifo)!r},os.O_RDONLY)"
    )
    return body, ready


def test_deadline_reaps_actual_child_blocked_in_fixture_io(scope, tmp_path, monkeypatch):
    body, ready = blocked_child(tmp_path)
    fault_child(monkeypatch, body)
    instance = owner(scope)
    started = time.monotonic()
    try:
        with pytest.raises(MeasurementUnavailable, match="deadline"):
            instance.capture(timeout_ms=250)
        assert ready.exists() and time.monotonic() - started < 2
        absent(instance)
    finally:
        assert instance.stop(cleanup_timeout_ms=1000)


def test_cancellation_after_spawn_reaps_actual_blocked_child(scope, tmp_path, monkeypatch):
    body, ready = blocked_child(tmp_path)
    fault_child(monkeypatch, body)
    instance, cancel = owner(scope), threading.Event()

    def cancel_when_blocked():
        until = time.monotonic() + 2
        while not ready.exists() and time.monotonic() < until:
            time.sleep(0.005)
        cancel.set()

    thread = threading.Thread(target=cancel_when_blocked)
    thread.start()
    try:
        with pytest.raises(MeasurementUnavailable, match="cancelled"):
            instance.capture(timeout_ms=2000, cancel_event=cancel)
        assert ready.exists()
        absent(instance)
    finally:
        thread.join(timeout=3)
        assert not thread.is_alive() and instance.stop(cleanup_timeout_ms=1000)


def test_pre_cancel_and_invalid_budgets_create_no_process(scope, monkeypatch):
    def no_spawn(*args, **kwargs):
        pytest.fail("Refused capture must not spawn")

    monkeypatch.setattr(product.subprocess, "Popen", no_spawn)
    instance, cancel = owner(scope), threading.Event()
    cancel.set()
    with pytest.raises(MeasurementUnavailable, match="cancelled"):
        instance.capture(cancel_event=cancel)
    for duration in (0, True, 5001, 1.0):
        with pytest.raises(MeasurementUnavailable):
            instance.capture(timeout_ms=duration)
    assert instance.quiescent and instance._child is None


def test_cleanup_failure_retains_exact_owner_and_descriptors_then_retries(
    scope,
    tmp_path,
    monkeypatch,
):
    body, ready = blocked_child(tmp_path)
    fault_child(monkeypatch, body)
    instance, killpg = owner(scope), os.killpg

    def unavailable_signal(pid, sig):
        assert instance._child is not None and pid == instance._child.pid
        if sig == 0:
            return killpg(pid, sig)
        # Declared fixture fault: delivery does not establish termination.
        return None

    try:
        with monkeypatch.context() as controlled:
            controlled.setattr(product.os, "killpg", unavailable_signal)
            with pytest.raises(product.MeasurementCleanupPending) as raised:
                instance.capture(timeout_ms=250)
            assert raised.value.owner is instance and ready.exists()
            assert not instance.quiescent and instance._child.poll() is None
            assert not instance._child.stdout.closed
            with pytest.raises(MeasurementUnavailable):
                instance.capture()
        assert instance.stop(cleanup_timeout_ms=1000)
        absent(instance)
    finally:
        assert instance.stop(cleanup_timeout_ms=1000)


def test_cleanup_reaps_fixture_descendant_before_group_absence(scope, tmp_path, monkeypatch):
    child_marker = tmp_path / "descendant"
    body = f"""
import os,signal,sys,time
sys.stdin.buffer.read()
pid=os.fork()
if pid == 0:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    open({str(child_marker)!r}, 'w').write(str(os.getpid()))
    while True: time.sleep(1)
def reap(sig, frame):
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    raise SystemExit(0)
signal.signal(signal.SIGTERM, reap)
while True: time.sleep(1)
"""
    fault_child(monkeypatch, body)
    instance = owner(scope)
    try:
        with pytest.raises(MeasurementUnavailable, match="deadline"):
            instance.capture(timeout_ms=250)
        assert child_marker.exists()
        descendant = int(child_marker.read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(descendant, 0)
        absent(instance)
    finally:
        assert instance.stop(cleanup_timeout_ms=1000)


def test_result_is_not_returned_when_cancelled_during_parent_validation(scope, monkeypatch):
    instance, cancel = owner(scope), threading.Event()
    original = product.parse_result

    def cancel_before_admission(*args):
        result = original(*args)
        cancel.set()
        return result

    monkeypatch.setattr(product, "parse_result", cancel_before_admission)
    with pytest.raises(MeasurementUnavailable, match="cancelled"):
        instance.capture(cancel_event=cancel)
    absent(instance)


@pytest.mark.parametrize("reason", ["cancelled", "deadline"])
def test_result_is_not_returned_when_authority_ends_during_cleanup(scope, monkeypatch, reason):
    instance, cancel = owner(scope), threading.Event()
    original = instance._stop

    def cancel_after_cleanup(**kwargs):
        quiet = original(**kwargs)
        if reason == "cancelled":
            cancel.set()
        else:
            time.sleep(1.01)  # Declared real cleanup delay, after process absence.
        return quiet

    monkeypatch.setattr(instance, "_stop", cancel_after_cleanup)
    with pytest.raises(MeasurementUnavailable, match=reason):
        instance.capture(cancel_event=cancel)
    absent(instance)


def test_concurrent_callers_cannot_claim_the_same_owner_twice(scope, monkeypatch):
    instance = owner(scope)
    entered, release = threading.Event(), threading.Event()
    guard, calls = threading.Lock(), []
    original_check, original_spawn = instance._check, subprocess.Popen
    children = []

    def delayed_check(deadline, cancel):
        with guard:
            calls.append(True)
            first = len(calls) == 1
        if first:
            entered.set()
            assert release.wait(timeout=3)
        original_check(deadline, cancel)

    def observed_spawn(*args, **kwargs):
        child = original_spawn(*args, **kwargs)
        children.append(child)
        return child

    def capture():
        try:
            return instance.capture(timeout_ms=5000)
        except MeasurementUnavailable:
            return None

    monkeypatch.setattr(instance, "_check", delayed_check)
    monkeypatch.setattr(product.subprocess, "Popen", observed_spawn)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(capture)
        assert entered.wait(timeout=2)
        assert not instance.stop()  # A concurrent cleanup caller cannot mutate custody.
        second = pool.submit(capture)
        try:
            second_result = second.result(timeout=2)
        finally:
            release.set()
        first_result = first.result(timeout=2)
    # Both original-code calls complete cleanly in this controlled ordering;
    # no orphan is created merely to demonstrate the double-admission defect.
    assert all(child.poll() is not None for child in children)
    assert len(children) == 1
    assert sum(value is not None for value in (first_result, second_result)) == 1
    absent(instance)
