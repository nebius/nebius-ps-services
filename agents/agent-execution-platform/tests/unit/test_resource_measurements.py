"""File-reader proof only; temporary files are not cgroups or runtime authority."""

import dataclasses
import os
import shutil
import threading
import traceback

import pytest

from ai_support import resource_measurements as owner

FILES = {
    "cgroup.type": "domain\n",
    "memory.max": "1024\n",
    "cpu.max": "200000 100000\n",
    "cpuset.cpus.effective": "0-3,8,10-11\n",
    "pids.max": "32\n",
    "memory.current": "700\n",
    "pids.current": "4\n",
    "memory.events": "low 0\nhigh 3\nmax 2\noom 1\noom_kill 1\noom_group_kill 0\n",
    "memory.stat": "anon 500\nfile 200\nkernel 10\nshmem 80\npgfault 20\n",
    "cpu.stat": "usage_usec 100\nuser_usec 70\nsystem_usec 30\nnr_periods 5\nnr_throttled 2\nthrottled_usec 10\n",
    "pids.events": "max 2\n",
    "cgroup.events": "populated 1\nfrozen 0\n",
}


@pytest.fixture
def scope(tmp_path):
    path = tmp_path.resolve() / "scope"
    path.mkdir()
    for name, value in FILES.items():
        (path / name).write_text(value)
    return path


def capture(scope, **kwargs):
    info = scope.stat()
    return owner.read_cgroup_measurements(
        str(scope), expected_identity=(info.st_dev, info.st_ino), **kwargs
    )


def test_detached_partial_values_never_confer_runtime_or_cleanup_authority(scope):
    result = capture(scope)
    assert (result.memory_bytes, result.memory_limit_bytes) == (700, 1024)
    assert (result.pids, result.pid_limit) == (4, 32)
    assert (result.cpu_quota_usec, result.cpu_period_usec) == (200000, 100000)
    assert result.cpu_ranges == ((0, 3), (8, 8), (10, 11))
    assert dict(dict(result.tables)["memory.stat"])["shmem"] == 80
    assert result.started_ns < result.completed_ns
    assert result.completeness == "partial"
    assert result.qualified_for_runtime is False
    assert "scope" not in repr(result) and "700" not in repr(result)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.memory_bytes = 1
    with pytest.raises((TypeError, ValueError), match="init=False"):
        dataclasses.replace(result, qualified_for_runtime=True)
    (scope / "memory.current").write_text("1\n")
    assert result.memory_bytes == 700


@pytest.mark.parametrize("value", ["max", "0", "18446744073709551615"])
def test_memory_and_pid_limits_preserve_unlimited_zero_and_large_values(scope, value):
    for name in ("memory.max", "pids.max"):
        (scope / name).write_text(value + "\n")
    result = capture(scope)
    expected = None if value == "max" else int(value)
    assert result.memory_limit_bytes == result.pid_limit == expected


def test_unlimited_cpu_is_not_replaced_with_a_default(scope):
    (scope / "cpu.max").write_text("max 100000\n")
    assert capture(scope).cpu_quota_usec is None


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("memory.current", "-1\n"),
        ("memory.current", "1.0\n"),
        ("memory.current", "18446744073709551616\n"),
        ("memory.current", "01\n"),
        ("memory.current", "1\r\n"),
        ("memory.current", "1"),
        ("memory.current", "1\0\n"),
        ("memory.current", "é\n"),
        ("memory.max", "infinity\n"),
        ("pids.max", "-1\n"),
        ("cpu.max", "1\n"),
        ("cpu.max", "1 0\n"),
        ("cpu.max", "0 1\n"),
        ("cpu.max", "1 2 3\n"),
        ("cgroup.type", "threaded\n"),
        ("cgroup.type", "domain threaded\n"),
        ("cgroup.type", "domain invalid\n"),
        ("cpuset.cpus.effective", "\n"),
        ("cpuset.cpus.effective", "3-1\n"),
        ("cpuset.cpus.effective", "0-3,3\n"),
        ("cpuset.cpus.effective", "65536\n"),
        ("cpuset.cpus.effective", "0-2-3\n"),
        ("cpuset.cpus.effective", "1,0\n"),
        ("memory.events", "low 0\nlow 1\n"),
        ("memory.stat", "anon 1\n"),
        ("pids.events", "max  1\n"),
        ("cgroup.events", "populated 2\nfrozen 0\n"),
        ("cgroup.events", "populated 0\nfrozen 2\n"),
        ("cpu.stat", "not-a-key 0\n"),
    ],
)
def test_malformed_measurements_fail_without_fallback(scope, name, value):
    (scope / name).write_text(value)
    with pytest.raises(owner.MeasurementUnavailable, match="^cgroup_measurement_unavailable$"):
        capture(scope)


@pytest.mark.parametrize("name", FILES)
def test_each_mandatory_file_missing_or_symlinked_is_unavailable(scope, name):
    (scope / name).unlink()
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)
    target = scope.parent / "sentinel-private-path"
    target.write_text(FILES[name])
    (scope / name).symlink_to(target)
    with pytest.raises(owner.MeasurementUnavailable) as error:
        capture(scope)
    assert "sentinel-private-path" not in "".join(traceback.format_exception(error.value))


def test_oversized_empty_and_fifo_files_are_rejected(scope):
    path = scope / "memory.current"
    for content in (b"", b"1" * (owner._MAX_FILE_BYTES + 1)):
        path.write_bytes(content)
        with pytest.raises(owner.MeasurementUnavailable):
            capture(scope)
    path.unlink()
    os.mkfifo(path)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)


def test_directory_identity_and_symlink_ancestors_are_rejected(scope):
    with pytest.raises(owner.MeasurementUnavailable):
        owner.read_cgroup_measurements(str(scope), expected_identity=(0, 0))
    alias = scope.parent / "alias"
    alias.symlink_to(scope, target_is_directory=True)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(alias)
    parent_alias = scope.parent / "parent-alias"
    parent_alias.symlink_to(scope.parent, target_is_directory=True)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(parent_alias / "scope")


@pytest.mark.parametrize("setting", owner._SETTINGS)
def test_changed_enforcement_setting_invalidates_capture(scope, monkeypatch, setting):
    original = owner._Capture.read
    values = {
        "cgroup.type": "threaded",
        "memory.max": "2048",
        "cpu.max": "100 1000",
        "cpuset.cpus.effective": "0",
        "pids.max": "16",
    }

    def read(self, directory, name):
        result = original(self, directory, name)
        if name == "pids.current":
            (scope / setting).write_text(values[setting] + "\n")
        return result

    monkeypatch.setattr(owner._Capture, "read", read)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)


def test_directory_replacement_is_detected_at_return(scope, monkeypatch):
    original = owner._Capture.read

    def read(self, directory, name):
        result = original(self, directory, name)
        if name == "pids.current":
            moved = scope.with_name("old-scope")
            scope.rename(moved)
            shutil.copytree(moved, scope)
        return result

    monkeypatch.setattr(owner._Capture, "read", read)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)


def test_file_replacement_is_detected_during_read(scope, monkeypatch):
    original = owner.os.read
    replaced = False

    def read(descriptor, size):
        nonlocal replaced
        result = original(descriptor, size)
        if not replaced:
            replaced = True
            (scope / "cgroup.type").unlink()
            (scope / "cgroup.type").write_text("domain\n")
        return result

    monkeypatch.setattr(owner.os, "read", read)
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)


@pytest.mark.parametrize("failure", ["none", "missing", "cancel", "deadline"])
def test_descriptors_close_on_all_capture_exits(scope, monkeypatch, failure):
    live = set()
    opened, closed = os.open, os.close
    cancel = threading.Event()

    def open_fd(*args, **kwargs):
        descriptor = opened(*args, **kwargs)
        live.add(descriptor)
        return descriptor

    def close_fd(descriptor):
        closed(descriptor)
        live.remove(descriptor)

    monkeypatch.setattr(owner.os, "open", open_fd)
    monkeypatch.setattr(owner.os, "close", close_fd)
    original = owner._Capture.read

    def read(self, directory, name):
        result = original(self, directory, name)
        if name == "memory.current":
            if failure == "missing":
                (scope / "pids.current").unlink()
            elif failure == "cancel":
                cancel.set()
            elif failure == "deadline":
                self.deadline = 0
        return result

    monkeypatch.setattr(owner._Capture, "read", read)
    if failure == "none":
        capture(scope, cancel_event=cancel)
    else:
        with pytest.raises(owner.MeasurementUnavailable):
            capture(scope, cancel_event=cancel)
    assert not live


def test_counter_deltas_do_not_treat_falling_gauges_or_states_as_resets(scope):
    previous = capture(scope)
    (scope / "memory.current").write_text("1\n")
    (scope / "pids.current").write_text("0\n")
    (scope / "cgroup.events").write_text("populated 0\nfrozen 0\n")
    (scope / "memory.stat").write_text("anon 0\nfile 1\nkernel 0\nshmem 0\npgfault 0\n")
    (scope / "pids.events").write_text("max 4\n")
    current = capture(scope)
    result = owner.compare_cgroup_counters(previous, current)
    assert dict(result.counters)["pids.events"] == (("max", 2),)
    assert set(dict(result.counters)) == {"cpu.stat", "memory.events", "pids.events"}
    assert result.elapsed_ns > 0 and result.completeness == "partial"
    assert result.qualified_for_runtime is False


@pytest.mark.parametrize(
    "name,key", [("cpu.stat", "usage_usec"), ("memory.events", "high"), ("pids.events", "max")]
)
def test_documented_counter_resets_remain_unknown(scope, name, key):
    previous = capture(scope)
    rows = dict(dict(previous.tables)[name])
    rows[key] = 0
    (scope / name).write_text("".join(f"{k} {v}\n" for k, v in rows.items()))
    with pytest.raises(owner.MeasurementUnavailable):
        owner.compare_cgroup_counters(previous, capture(scope))


def test_counter_comparison_rejects_identity_settings_time_and_key_changes(scope):
    previous, current = capture(scope), capture(scope)
    variants = [
        dataclasses.replace(current, directory_identity=(0, 0)),
        dataclasses.replace(current, settings=()),
        dataclasses.replace(current, started_ns=previous.started_ns),
    ]
    tables = dict(current.tables)
    tables["cpu.stat"] = (*tables["cpu.stat"], ("future_counter", 0))
    variants.append(dataclasses.replace(current, tables=tuple(tables.items())))
    for changed in variants:
        with pytest.raises(owner.MeasurementUnavailable):
            owner.compare_cgroup_counters(previous, changed)


@pytest.mark.parametrize("duration", [True, 0, -1, 1001, 1.5])
def test_duration_is_finite_exact_integer(scope, duration):
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope, max_duration_ms=duration)


def test_pre_cancelled_capture_opens_no_files(scope, monkeypatch):
    cancel = threading.Event()
    cancel.set()
    monkeypatch.setattr(owner.os, "open", lambda *a, **k: pytest.fail("opened"))
    with pytest.raises(owner.MeasurementUnavailable, match="cancelled"):
        capture(scope, cancel_event=cancel)


def test_unknown_counter_fields_are_retained_but_not_interpreted(scope):
    path = scope / "cpu.stat"
    path.write_text(FILES["cpu.stat"] + "future_value 9\n")
    previous = capture(scope)
    path.write_text(FILES["cpu.stat"] + "future_value 1\n")
    current = capture(scope)
    deltas = owner.compare_cgroup_counters(previous, current)
    assert dict(dict(current.tables)["cpu.stat"])["future_value"] == 1
    assert "future_value" not in dict(dict(deltas.counters)["cpu.stat"])


@pytest.mark.parametrize("suffix", ["/../scope", "/.", "/", "/" + "/".join(["x"] * 65)])
def test_noncanonical_or_excessive_paths_are_rejected_before_open(scope, monkeypatch, suffix):
    monkeypatch.setattr(owner.os, "open", lambda *a, **k: pytest.fail("opened"))
    with pytest.raises(owner.MeasurementUnavailable):
        owner.read_cgroup_measurements(str(scope) + suffix, expected_identity=(1, 1))


def test_oversized_key_table_and_cpu_range_count_are_bounded(scope):
    path = scope / "memory.stat"
    path.write_text(FILES["memory.stat"] + "".join(f"key{i} 0\n" for i in range(256)))
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)
    path.write_text(FILES["memory.stat"])
    (scope / "cpuset.cpus.effective").write_text(",".join(str(i) for i in range(1025)) + "\n")
    with pytest.raises(owner.MeasurementUnavailable):
        capture(scope)
