"""Deterministic CPU windows and inert probes; no native sampling or host stress."""

import io
import json
import os
import signal
import subprocess
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import host_load as load

BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def memory(**overrides):
    return {"status": "normal", "method": "linux_memavailable",
            "available_bytes": 8 * 2**30,
            "observed_at": load.datetime.now(UTC).isoformat(), **overrides}


class Clock:
    def __init__(self):
        self.value = 1000.0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


class StateTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        clock = self.clock

        class Date:
            @staticmethod
            def now(_zone):
                return BASE_TIME + timedelta(seconds=clock.value - 1000)

            fromisoformat = staticmethod(datetime.fromisoformat)

        self.patches = [
            mock.patch.object(load.sys, "platform", "linux"),
            mock.patch.object(load.sys, "_xoptions", {}),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(load.os, "cpu_count", return_value=8),
            mock.patch.object(load.time, "monotonic", side_effect=clock.now),
            mock.patch.object(load.time, "sleep", side_effect=clock.sleep),
            mock.patch.object(load, "datetime", Date),
            mock.patch.object(load.host_memory, "sample", side_effect=lambda: memory()),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.values = iter([20])
        self.windows = []
        self.measure = mock.patch.object(load, "_measure", side_effect=self.window).start()
        self.addCleanup(mock.patch.stopall)

    def window(self, clock, deadline):
        started = clock()
        self.windows.append((started, deadline))
        if len(self.windows) > 130:
            raise AssertionError("Unbounded recovery")
        self.clock.sleep(1)
        return next(self.values, 90), 1.0

    def sample(self, values, initial=None):
        self.values = iter(values)
        return load.sample(memory() if initial is None else initial)

    def test_inclusive_first_window_threshold_and_final_memory_refresh(self):
        for value in (0, 79.99, 80):
            with self.subTest(value=value):
                old = memory()
                result = self.sample([value], old)
                self.assertTrue(load.admits(result))
                self.assertEqual(result["healthy_windows"], 1)
                self.assertFalse(result["recovery_required"])
                self.assertNotEqual(result["host_observed_at"], old["observed_at"])
                self.assertNotIn("load_average_1m", result)
                self.assertNotIn("pressure_duration", result)

    def test_high_requires_two_complete_healthy_windows(self):
        result = self.sample([80.01, 80, 80])
        self.assertTrue(load.admits(result))
        self.assertTrue(result["recovery_required"])
        self.assertEqual(result["healthy_windows"], 2)
        self.assertEqual(len(self.windows), 3)
        self.assertEqual(self.windows[1][1], self.windows[2][1])

    def test_sustained_high_expires_at_original_deadline(self):
        result = self.sample([90] * 61)
        self.assertEqual(result["status"], "busy")
        self.assertEqual(result["reason"], "cpu_recovery_deadline")
        self.assertEqual(self.clock.value, 1061)
        self.assertFalse(load.admits({**result, "status": "normal"}))

    def test_dips_do_not_reset_deadline_or_allow_one_window_recovery(self):
        result = self.sample([90, *([20, 90] * 30)])
        deadlines = {deadline for _, deadline in self.windows if deadline is not None}
        self.assertEqual(deadlines, {1061.0})
        self.assertEqual(result["status"], "busy")
        self.assertEqual(self.clock.value, 1061)

    def test_repeated_calls_never_grant_high_cpu_grace(self):
        for _ in range(2):
            result = self.sample([99] * 61)
            self.assertEqual(result["status"], "busy")
            self.assertFalse(load.admits(result))
        self.assertEqual(self.clock.value, 1122)

    def test_second_low_window_at_deadline_cannot_admit(self):
        result = self.sample([90] * 59 + [20, 20])
        self.assertEqual(result["status"], "busy")
        self.assertEqual(result["healthy_windows"], 1)
        self.assertFalse(load.admits({**result, "status": "normal"}))

    def test_memory_probe_overrun_never_starts_another_cpu_window(self):
        def delayed_memory():
            self.clock.sleep(60)
            return memory()
        with mock.patch.object(load.host_memory, "sample", side_effect=delayed_memory):
            result = self.sample([90, 20, 20])
        self.assertEqual(result["status"], "busy")
        self.assertEqual(len(self.windows), 1)
        self.assertEqual(self.clock.value, 1061)

    def test_final_memory_probe_cannot_admit_after_expiry(self):
        calls = 0

        def delayed_memory():
            nonlocal calls
            calls += 1
            if calls == 3:
                self.clock.sleep(59)
            return memory()
        with mock.patch.object(load.host_memory, "sample", side_effect=delayed_memory):
            result = self.sample([90, 20, 20])
        self.assertEqual(result["status"], "busy")
        self.assertEqual(len(self.windows), 3)
        self.assertFalse(load.admits({**result, "status": "normal"}))

    def test_initial_critical_unknown_or_false_healthy_memory_never_probes_cpu(self):
        for value in (memory(status="critical", available_bytes=2 * 2**30),
                      memory(status="unknown"), memory(available_bytes=2 * 2**30),
                      memory(available_bytes=True), memory(available_bytes=2**61),
                      memory(method="container_memavailable"), memory(method="darwin_reclaimable_estimate")):
            with self.subTest(value=value):
                self.assertEqual(load.sample(value)["status"], "unknown")
        self.measure.assert_not_called()

    def test_memory_floor_and_unknown_interrupt_wait_immediately(self):
        for value in (memory(status="critical", available_bytes=2 * 2**30),
                      memory(status="unknown"), memory(available_bytes=-1)):
            with self.subTest(value=value), mock.patch.object(load.host_memory, "sample", return_value=value):
                before = len(self.windows)
                self.assertEqual(self.sample([90])["status"], "unknown")
                self.assertEqual(len(self.windows), before + 1)

    def test_warning_continues_and_final_critical_rejects_low_cpu(self):
        with mock.patch.object(load.host_memory, "sample", side_effect=lambda: memory(status="warning", available_bytes=3 * 2**30)):
            self.assertTrue(load.admits(self.sample([90, 20, 20])))
        with mock.patch.object(load.host_memory, "sample", return_value=memory(status="critical", available_bytes=0)):
            self.assertEqual(self.sample([0])["status"], "unknown")

    def test_invalid_cpu_counts_and_overrides_fail_before_cpu_measurement(self):
        for count in (None, True, 0, -1, 1.5, 2**21):
            with self.subTest(count=count), mock.patch.object(load.os, "cpu_count", return_value=count):
                self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.dict(os.environ, {"PYTHON_CPU_COUNT": "8"}):
            self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.object(load.sys, "_xoptions", {"cpu_count": "8"}):
            self.assertEqual(load.sample(memory())["status"], "unknown")
        self.measure.assert_not_called()

    def test_cpu_identity_change_during_wait_fails_closed(self):
        with mock.patch.object(load.os, "cpu_count", side_effect=[8, 8, 9]):
            self.assertEqual(self.sample([90])["status"], "unknown")

    def test_invalid_measurements_are_sanitized(self):
        for value in (float("nan"), float("inf"), -1, 101, True, "1", 10**1000):
            with self.subTest(value=repr(value)[:25]), mock.patch.object(load, "_measure", return_value=(value, 1.0)):
                self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.object(load, "_measure", side_effect=OSError("private diagnostic")):
            result = load.sample(memory())
            self.assertEqual(result["status"], "unknown")
            self.assertNotIn("private", str(result))

    def test_unknown_memory_exception_and_unsupported_platform_are_static(self):
        with mock.patch.object(load.host_memory, "sample", side_effect=RuntimeError("private detail")):
            result = self.sample([0])
            self.assertEqual(result["status"], "unknown")
            self.assertNotIn("private", str(result))
        with mock.patch.object(load.sys, "platform", "unsupported"):
            self.assertEqual(load.sample(memory())["status"], "unknown")

    def test_cancellation_propagates_from_measurement_and_memory(self):
        with mock.patch.object(load, "_measure", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            load.sample(memory())
        with mock.patch.object(load.host_memory, "sample", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.sample([90])

    def test_negative_elapsed_and_clock_reversal_do_not_admit(self):
        for elapsed in (-1, 0, True, float("nan"), 4):
            with self.subTest(elapsed=elapsed), mock.patch.object(load, "_measure", return_value=(0, elapsed)):
                self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.object(load.time, "monotonic", side_effect=[1000, 999]):
            self.assertEqual(self.sample([0])["status"], "unknown")
        # UTC remains valid; a reversal during final memory refresh still denies.
        with mock.patch.object(load.time, "monotonic", side_effect=[1000, 1001, 1000]):
            self.assertEqual(self.sample([0])["status"], "unknown")

    def test_stale_future_naive_and_invalid_timestamps_fail(self):
        now = load.datetime.now(UTC)
        for stamp in ((now - timedelta(seconds=61)).isoformat(), (now + timedelta(seconds=1)).isoformat(),
                      now.replace(tzinfo=None).isoformat(), "bad", [], "x" * 65):
            with self.subTest(stamp=stamp):
                self.assertEqual(load.sample(memory(observed_at=stamp))["status"], "unknown")

    def test_admits_rejects_old_method_bad_values_and_labels_without_io(self):
        result = self.sample([0])
        patches = ({"method": "host_load_average_1m"}, {"cpu_utilization_percent": 81},
                   {"logical_cpus": True}, {"cpu_limit_percent": True},
                   {"host_available_bytes": 2 * 2**30}, {"host_status": "critical"},
                   {"measurement_method": "caller_claim"}, {"recovery_required": 1},
                   {"healthy_windows": True}, {"window_seconds": True},
                   {"recovery_required": True, "healthy_windows": 1},
                   {"observed_at": "bad"}, {"host_observed_at": "bad"})
        with mock.patch.object(load, "_measure", side_effect=AssertionError("blocking")), \
                mock.patch.object(load.host_memory, "sample", side_effect=AssertionError("blocking")), \
                mock.patch.object(load.os, "cpu_count", side_effect=AssertionError("blocking")):
            self.assertTrue(load.admits(result))
            for patch in patches:
                with self.subTest(patch=patch):
                    self.assertFalse(load.admits({**result, **patch}))

    def test_malformed_container_values_never_raise_or_admit(self):
        result = self.sample([0])
        for value in ([], {}, ["normal"], {"status": "normal"}):
            for key in result:
                with self.subTest(key=key, value=value):
                    self.assertFalse(load.admits({**result, key: value}))
            for key in memory():
                with self.subTest(memory_key=key, value=value):
                    self.assertEqual(load.sample(memory(**{key: value}))["status"], "unknown")
        self.assertFalse(load.admits(None))

    def test_snapshot_exit_codes_and_cancel_restores_handler(self):
        result = self.sample([0])
        original = signal.getsignal(signal.SIGTERM)
        for observation, code in ((result, 0), ({**result, "status": "busy"}, 75), ({"status": "unknown"}, 75)):
            with mock.patch.object(load, "sample", return_value=observation), mock.patch("sys.stdout", new_callable=io.StringIO) as output:
                self.assertEqual(load.main(["snapshot"]), code)
                self.assertEqual(json.loads(output.getvalue()), observation)
        with mock.patch.object(load, "sample", side_effect=KeyboardInterrupt):
            self.assertEqual(load.main(["snapshot"]), 130)
        self.assertIs(signal.getsignal(signal.SIGTERM), original)


class ParserTests(unittest.TestCase):
    def test_darwin_native_integer_hundredths_in_each_column(self):
        first = "CPU usage: 10.0% user, 10.0% sys, 80.0% idle\n"
        for second, expected in (
            ("22.95% user, 16.8% sys, 60.96% idle", 39.04),
            ("5.4% user, 20.5% sys, 74.91% idle", 25.09),
            ("69.95% user, 10.0% sys, 20.5% idle", 79.95),
        ):
            with self.subTest(second=second):
                self.assertEqual(load.parse_darwin(first + "CPU usage: " + second + "\n"), expected)

    def test_darwin_native_hundredths_preserve_admission_boundary(self):
        for row, expected in (
            ("69.95% user, 10.0% sys, 20.5% idle", 79.95),
            ("70.0% user, 10.0% sys, 20.0% idle", 80.0),
            ("70.1% user, 10.0% sys, 19.99% idle", 80.01),
        ):
            with self.subTest(row=row):
                observed = load.parse_darwin(("CPU usage: " + row + "\n") * 2)
                self.assertEqual(observed, expected)
                self.assertEqual(observed <= load.CPU_LIMIT_PERCENT, expected <= 80.0)

    def test_unused_first_native_total_cannot_reject_valid_second_interval(self):
        # Retain the prior float-rendered diagnostic fixture as a synthetic
        # invalid-first/valid-second control, not as exact native token evidence.
        first = "CPU usage: 16.78% user, 16.50% sys, 67.15% idle\n"
        second = "CPU usage: 18.81% user, 10.32% sys, 70.86% idle\n"
        self.assertEqual(load.parse_darwin(first + second), 29.14)
        self.assertEqual(load.parse_darwin(second + second), 29.14)
        with self.assertRaises(load.MeasurementError):
            load.parse_darwin(second + first)
        for malformed in (first.replace("16.78", "101.00"), first.replace("user", "unknown")):
            with self.subTest(malformed=malformed), self.assertRaises(load.MeasurementError):
                load.parse_darwin(malformed + second)

    def test_darwin_second_complete_row_and_rounding(self):
        raw = "Processes: 100 total\nCPU usage: 99.00% user, 1.00% sys, 0.00% idle\nCPU usage: 10.00% user, 9.98% sys, 80.00% idle\n"
        self.assertEqual(load.parse_darwin(raw), 20)
        self.assertEqual(load.parse_darwin(raw.replace("80.00% idle", "20.00% idle").replace("10.00% user, 9.98% sys", "70.00% user, 10.00% sys")), 80)

    def test_darwin_malformed_rows_and_labels_fail(self):
        row = "CPU usage: 10.00% user, 10.00% sys, 80.00% idle\n"
        for raw in (row, row * 3, row + row.replace("sys", "system"), row + " " + row,
                    row + row.replace("80.00", "nan"), row + row.replace("80.00", "-1"),
                    row + row.replace("80.00", "1000"), row + row.replace("80.00", "50"),
                    row + row.replace("80.00", "50.00"), row + row.replace("80.00", "80.001"),
                    row + row.replace("80.00", "100.1"), row + row.replace("80.00", "80."),
                    row + row.replace("CPU usage:", "CPU usage: injected"),
                    row + row.replace("% idle", "% idle extra"), row + row.replace("user", "üser"),
                    row * 2 + chr(0), "x" * (load.MAX_PROBE_BYTES + 1), None):
            with self.subTest(raw=str(raw)[:70]), self.assertRaises(load.MeasurementError):
                load.parse_darwin(raw)

    def test_linux_guest_not_double_counted_idle_iowait_available_steal_busy(self):
        before = (100,) * 10
        delta = (30, 10, 10, 30, 10, 0, 0, 10, 20, 5)
        after = tuple(old + change for old, change in zip(before, delta))
        self.assertEqual(load.linux_utilization(before, after), 60)
        self.assertEqual(load.linux_utilization((0,) * 8, (0, 0, 0, 80, 0, 0, 0, 20)), 20)

    def test_linux_every_counter_decrease_including_guest_and_iowait_fails(self):
        before = (10,) * 10
        for index in range(10):
            after = [20] * 10
            after[index] = 9
            with self.subTest(index=index), self.assertRaises(load.MeasurementError):
                load.linux_utilization(before, tuple(after))
        with self.assertRaises(load.MeasurementError):
            load.linux_utilization(before, before)

    def test_linux_strict_aggregate_shape_and_bounds(self):
        row = "cpu  1 2 3 4 5 6 7 8 9 10\n"
        self.assertEqual(load.parse_linux(row + "cpu0 1 2 3 4\n"), tuple(range(1, 11)))
        for raw in (row * 2, row.replace("cpu ", "cpu0 "), " " + row, "cpu 1 2\n",
                    row.replace(" 10", " -10"), row.replace(" 10", " 1.0"),
                    row.replace(" 10", " " + str(2**64)), row.replace(" 10", " ١٠"),
                    row.rstrip() + " 11\n", row + chr(127), "x" * (load.MAX_PROBE_BYTES + 1)):
            with self.subTest(raw=raw[:80]), self.assertRaises(load.MeasurementError):
                load.parse_linux(raw)
        for before, after in (([0] * 8, (1,) * 8), ((0,) * 8, (1,) * 9),
                              ((True,) * 8, (1,) * 8), ((0,) * 8, (2**64,) * 8)):
            with self.assertRaises(load.MeasurementError):
                load.linux_utilization(before, after)

    def test_proc_stat_read_is_bounded_and_ascii(self):
        for raw, error in ((b"x" * (load.MAX_PROBE_BYTES + 1), load.MeasurementError),
                           (bytes([255, 10]), UnicodeDecodeError)):
            stream = io.BytesIO(raw)
            with mock.patch.object(Path, "open", return_value=stream), self.assertRaises(error):
                load._proc_stat()

    def test_proc_stat_reads_only_complete_bounded_first_line(self):
        row = b"cpu  1 2 3 4 5 6 7 8 9 10\n"
        stream = io.BytesIO(row + b"cpu0 1 2 3 4\n" * load.MAX_PROBE_BYTES)
        with mock.patch.object(Path, "open", return_value=stream):
            self.assertEqual(load._proc_stat(), row.decode("ascii"))
        for raw in (b"", row.rstrip(), b"x" * load.MAX_PROBE_BYTES + b"\n"):
            with self.subTest(size=len(raw)), mock.patch.object(Path, "open", return_value=io.BytesIO(raw)), self.assertRaises(load.MeasurementError):
                load._proc_stat()

    def test_linux_complete_one_second_window_and_insufficient_deadline(self):
        clock = Clock()
        with mock.patch.object(load.sys, "platform", "linux"), \
                mock.patch.object(load, "_proc_stat", side_effect=["cpu 0 0 0 0 0 0 0 0\n", "cpu 10 0 0 90 0 0 0 0\n"]) as read, \
                mock.patch.object(load.time, "sleep", side_effect=clock.sleep) as sleep:
            utilization, elapsed = load._measure(clock.now, None)
            self.assertEqual((utilization, elapsed), (10, 1))
            sleep.assert_called_once_with(1)
            with self.assertRaises(load.DeadlineReached):
                load._measure(clock.now, clock.value + 0.5)
            self.assertEqual(read.call_count, 2)

    def test_probe_completion_at_deadline_is_not_recovery(self):
        clock = Clock()
        with mock.patch.object(load.sys, "platform", "linux"), \
                mock.patch.object(load, "_proc_stat", side_effect=["cpu 0 0 0 0 0 0 0 0\n", "cpu 0 0 0 100 0 0 0 0\n"]), \
                mock.patch.object(load.time, "sleep", side_effect=clock.sleep), \
                self.assertRaises(load.DeadlineReached):
            load._measure(clock.now, clock.value + 1)


class Pipe:
    def __init__(self, identity):
        self.identity = identity
        self.closed = False

    def fileno(self):
        return self.identity

    def close(self):
        self.closed = True


class Child:
    def __init__(self, code=0):
        self.stdout = Pipe(11)
        self.stderr = Pipe(12)
        self.returncode = None
        self.code = code
        self.killed = False
        self.waits = []

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        self.waits.append(timeout)
        if self.returncode is None:
            self.returncode = self.code
        return self.returncode

    def kill(self):
        self.killed = True
        self.returncode = -9


class Selector:
    def __init__(self, event=None):
        self.entries = {}
        self.event = event

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def register(self, pipe, _events):
        self.entries[pipe] = SimpleNamespace(fileobj=pipe)

    def unregister(self, pipe):
        self.entries.pop(pipe)

    def get_map(self):
        return self.entries

    def select(self, timeout):
        if self.event:
            return self.event(timeout)
        return [(key, 1) for key in list(self.entries.values())]


class TopProbeTests(unittest.TestCase):
    def test_fallible_preparation_precedes_probe_allocation(self):
        child = Child()
        with mock.patch.object(load, "bytearray", side_effect=MemoryError, create=True), \
                mock.patch.object(load.subprocess, "Popen", return_value=child) as spawn, \
                self.assertRaises(MemoryError):
            load._top(Clock().now, None)
        spawn.assert_not_called()

    def test_spawn_failure_restores_original_signal_mask_without_child(self):
        original = {signal.SIGUSR1}
        with mock.patch.object(load.signal, "pthread_sigmask", return_value=original) as mask, \
                mock.patch.object(load.subprocess, "Popen", side_effect=OSError), \
                self.assertRaises(OSError):
            load._top(Clock().now, None)
        self.assertEqual(mask.call_args_list, [
            mock.call(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM}),
            mock.call(signal.SIG_SETMASK, original)])

    def test_pending_publication_and_cleanup_cancellation_reaps_owned_child(self):
        for interrupt_at in (1, 2):
            child = Child()
            original = {signal.SIGUSR1}
            restores = 0

            def mask(how, values, original=original, child=child, interrupt_at=interrupt_at):
                nonlocal restores
                if how == signal.SIG_BLOCK:
                    self.assertEqual(values, {signal.SIGINT, signal.SIGTERM})
                else:
                    self.assertEqual((how, values), (signal.SIG_SETMASK, original))
                    restores += 1
                    if restores == 2:
                        self.assertTrue(child.waits)
                        self.assertTrue(child.stdout.closed and child.stderr.closed)
                    if restores == interrupt_at:
                        raise KeyboardInterrupt
                return original

            with self.subTest(interrupt_at=interrupt_at), \
                    mock.patch.object(load.signal, "pthread_sigmask", side_effect=mask), \
                    mock.patch.object(load.subprocess, "Popen", return_value=child), \
                    mock.patch.object(load.selectors, "DefaultSelector", side_effect=load.MeasurementError), \
                    mock.patch.object(load.signal, "signal", side_effect=AssertionError("caller handler changed")), \
                    self.assertRaises(KeyboardInterrupt):
                load._top(Clock().now, None)
            self.assertEqual(restores, 2)
            self.assertTrue(child.killed)
            self.assertTrue(child.waits)
            self.assertTrue(child.stdout.closed and child.stderr.closed)

    def run_probe(self, stdout=b"native", stderr=b"", *, code=0, event=None, deadline=None):
        clock = Clock()
        child = Child(code)
        streams = {11: io.BytesIO(stdout), 12: io.BytesIO(stderr)}
        reads = []
        selector = Selector(event=(lambda timeout: event(clock, timeout)) if event else None)

        def read(identity, count):
            value = streams[identity].read(count)
            reads.append((identity, len(value)))
            return value

        with mock.patch.object(load.subprocess, "Popen", return_value=child) as spawn, \
                mock.patch.object(load.signal, "pthread_sigmask", return_value=set()), \
                mock.patch.object(load.selectors, "DefaultSelector", return_value=selector), \
                mock.patch.object(load.os, "read", side_effect=read):
            try:
                value = load._top(clock.now, deadline)
            except (load.MeasurementError, UnicodeDecodeError, KeyboardInterrupt) as error:
                value = error
        return value, child, spawn, reads

    def test_fixed_command_environment_pipes_and_reaping(self):
        value, child, spawn, _ = self.run_probe()
        self.assertEqual(value, "native")
        self.assertEqual(spawn.call_args.args, (load.TOP_COMMAND,))
        self.assertEqual(load.TOP_COMMAND, ("/usr/bin/top", "-c", "n", "-F", "-R", "-l", "2", "-s", "1", "-n", "0"))
        self.assertEqual(spawn.call_args.kwargs["env"], {"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
        self.assertEqual(spawn.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertTrue(spawn.call_args.kwargs["close_fds"])
        self.assertNotIn("shell", spawn.call_args.kwargs)
        self.assertFalse(child.killed)
        self.assertTrue(child.stdout.closed and child.stderr.closed)

    def test_output_limit_stops_before_unbounded_buffering(self):
        value, child, _, reads = self.run_probe(b"x" * (load.MAX_PROBE_BYTES * 2))
        self.assertIsInstance(value, load.MeasurementError)
        self.assertTrue(child.killed)
        self.assertLessEqual(sum(size for _, size in reads), load.MAX_PROBE_BYTES + 1)
        self.assertTrue(child.stdout.closed and child.stderr.closed)

    def test_stderr_nonzero_and_nonascii_fail_closed(self):
        for kwargs in ({"stderr": b"private error"}, {"code": 1}, {"stdout": bytes([255])}):
            with self.subTest(kwargs=kwargs):
                value, child, _, _ = self.run_probe(**kwargs)
                self.assertIsInstance(value, (load.MeasurementError, UnicodeDecodeError))
                self.assertNotIn("private error", str(value))
                self.assertTrue(child.stdout.closed and child.stderr.closed)

    def test_timeout_and_cancellation_reap_only_owned_probe(self):
        def expired(clock, timeout):
            clock.sleep(timeout)
            return []

        def interrupted(_clock, _timeout):
            raise KeyboardInterrupt

        for event, expected in ((expired, load.MeasurementError), (interrupted, KeyboardInterrupt)):
            with self.subTest(event=event.__name__):
                value, child, _, _ = self.run_probe(event=event)
                self.assertIsInstance(value, expected)
                self.assertTrue(child.killed)
                self.assertTrue(child.waits)
                self.assertTrue(child.stdout.closed and child.stderr.closed)

    def test_expired_or_incomplete_deadline_never_starts_probe(self):
        for deadline in (999, 1000, 1000.5):
            with self.subTest(deadline=deadline):
                value, _, spawn, _ = self.run_probe(deadline=deadline)
                self.assertIsInstance(value, load.DeadlineReached)
                spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
