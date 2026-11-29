"""Synthetic host-load admission tests; never stress or tune the actual host."""

from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest import mock

import host_load as load


def memory(**overrides):
    return {"status": "normal", "method": "linux_memavailable",
            "available_bytes": 8 * 2**30,
            "observed_at": datetime.now(timezone.utc).isoformat(), **overrides}


class HostLoadTests(unittest.TestCase):
    def setUp(self):
        for patch in (
            mock.patch.object(load.sys, "platform", "linux"),
            mock.patch.object(load.sys, "_xoptions", {}),
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch.object(load.os, "cpu_count", return_value=8),
            mock.patch.object(load.os, "getloadavg", return_value=(1.0, 2.0, 3.0)),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_threshold_pressure_and_recovery(self):
        for value, status in ((6.39, "normal"), (6.4, "busy"), (8.0, "busy"), (1.0, "normal")):
            with self.subTest(value=value), mock.patch.object(load.os, "getloadavg", return_value=(value, 1, 1)):
                observation = load.sample(memory())
                self.assertEqual(observation["status"], status)
                self.assertEqual(load.admits(observation), status == "normal")

    def test_unknown_host_and_cpu_visibility_never_admit(self):
        for observation in (None, {}, memory(status="unknown"), memory(method="container_memavailable"),
                            memory(available_bytes=True), memory(available_bytes=-1)):
            with self.subTest(observation=observation):
                self.assertEqual(load.sample(observation)["status"], "unknown")
        for cpu in (None, True, 0, -1, 1.5, 2**21):
            with self.subTest(cpu=cpu), mock.patch.object(load.os, "cpu_count", return_value=cpu):
                self.assertEqual(load.sample(memory())["status"], "unknown")

    def test_stale_future_and_naive_observations_deny(self):
        now = datetime.now(timezone.utc)
        for stamp in ((now - timedelta(seconds=61)).isoformat(),
                      (now + timedelta(seconds=10)).isoformat(), "bad", now.replace(tzinfo=None).isoformat()):
            with self.subTest(stamp=stamp):
                self.assertEqual(load.sample(memory(observed_at=stamp))["status"], "unknown")
                current = load.sample(memory())
                for key in ("observed_at", "host_observed_at"):
                    self.assertFalse(load.admits({**current, key: stamp}))

    def test_overrides_deny_even_if_reported_count_looks_valid(self):
        with mock.patch.dict(os.environ, {"PYTHON_CPU_COUNT": "8"}):
            self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.object(load.sys, "_xoptions", {"cpu_count": "8"}):
            self.assertEqual(load.sample(memory())["status"], "unknown")

    def test_invalid_loads_and_measurement_errors_deny(self):
        for value in (float("nan"), float("inf"), -1, True, "1", 10**1000):
            with self.subTest(value=repr(value)[:30]), mock.patch.object(load.os, "getloadavg", return_value=(value, 1, 1)):
                self.assertEqual(load.sample(memory())["status"], "unknown")
        with mock.patch.object(load.os, "getloadavg", side_effect=OSError("synthetic private diagnostic")):
            result = load.sample(memory())
            self.assertEqual(result["status"], "unknown")
            self.assertNotIn("private", str(result))
        with mock.patch.object(load.sys, "platform", "unsupported"):
            self.assertEqual(load.sample(memory())["status"], "unknown")

    def test_healthy_label_does_not_override_values(self):
        observation = load.sample(memory())
        for patch in ({"load_average_1m": 8.0}, {"logical_cpus": True},
                      {"load_limit": 9.0}, {"host_method": "container_memavailable"},
                      {"load_average_1m": 10**1000}, {"method": "synthetic"}):
            with self.subTest(patch=str(patch)[:80]):
                self.assertFalse(load.admits({**observation, **patch}))
        self.assertFalse(load.admits(None))

    def test_malformed_container_values_deny_without_exceptions(self):
        observation = load.sample(memory())
        for value in ([], {}, ["normal"], {"status": "normal"}):
            for key in ("status", "method", "available_bytes", "observed_at"):
                with self.subTest(key=key, value=value):
                    self.assertEqual(load.sample(memory(**{key: value}))["status"], "unknown")
            for key in observation:
                with self.subTest(key=key, value=value):
                    self.assertFalse(load.admits({**observation, key: value}))


if __name__ == "__main__":
    unittest.main()
