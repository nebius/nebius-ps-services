#!/usr/bin/env python3
"""Private fixture tests, not native Codex activation or default-hour evidence."""
from __future__ import annotations

import importlib.util
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

CATALOG = Path(__file__).resolve().parents[2]
HOOKS = CATALOG / "implement/assets/hooks"
SUPPORT = CATALOG / "global-context-management/scripts"
namespace = {}
exec(compile((CATALOG / "global-context-management/assets/trusted_runtime_bootstrap.py.template").read_bytes(),
             "reviewed-bootstrap", "exec"), namespace)
namespace["_load_skill_support"]("global-context", str(HOOKS / "implement_dispatch_heartbeat.py"),
                                  "implement/assets/hooks/implement_dispatch_heartbeat.py", source_only=True)
spec = importlib.util.spec_from_file_location("heartbeat_under_test", HOOKS / "implement_heartbeat_state.py")
heartbeat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(heartbeat)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def read(self):
        return self.now

    def sleep(self, _seconds):
        self.now += 60


def hold_lock(store, name, connection, crash=False):
    with store.directory() as directory, store.lock(directory, name) as acquired:
        connection.send(acquired)
        connection.recv()
        if crash:
            os._exit(0)


def race_start(home, root, connection):
    store = heartbeat.Store(home, root, "session")
    connection.send("ready")
    connection.recv()
    try:
        store.start("absent", "absent")
        connection.send("started")
    except (ValueError, OSError):
        connection.send("refused")


class HeartbeatFixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="implement-heartbeat-test-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir(mode=0o700)
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.clock = Clock()
        self.store = heartbeat.Store(self.home, str(self.root), "session", clock=self.clock.read, sleep=self.clock.sleep)

    def start(self, minutes=10):
        return self.store.start("absent", "absent", minutes)

    def read(self):
        with self.store.directory() as directory:
            return self.store.state(directory)

    def emit(self):
        outputs = []
        self.store.wait_once(outputs.append)
        return outputs

    def child(self, function, *args):
        context = multiprocessing.get_context("fork")
        parent, child = context.Pipe()
        process = context.Process(target=function, args=(*args, child))
        process.start()
        child.close()

        def cleanup():
            if process.is_alive():
                process.terminate()
            process.join(5)
            if process.is_alive():
                process.kill()
                process.join(5)
            self.assertFalse(process.is_alive(), "owned test child remains")
            parent.close()
            process.close()

        self.addCleanup(cleanup)
        self.assertTrue(parent.poll(5), "child did not reach bounded ready point")
        return process, parent


class HeartbeatTests(HeartbeatFixture):
    def test_missing_status_is_read_only(self):
        self.assertEqual(self.store.status(), {"status": "inactive", "epoch": "absent", "generation": "absent"})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_default_tick_and_exact_acknowledgment(self):
        start = self.start()
        self.assertEqual(self.read()["next_due"], 1600)
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(self.clock.now, 1600)
        state = self.read()
        self.assertEqual((state["ticks"], state["reviews"]), (1, 0))
        token = state["pending_token"]
        self.assertIn(token, outputs[0]["hookSpecificOutput"]["additionalContext"])
        self.assertFalse(self.store.acknowledge(start["generation"], token, "none")["unchanged"])
        self.assertTrue(self.store.acknowledge(start["generation"], token, "none")["unchanged"])
        self.assertEqual(self.read()["reviews"], 1)

    def test_lost_ack_reuses_token_only_at_next_interval(self):
        self.start()
        self.emit()
        token = self.read()["pending_token"]
        self.emit()
        self.assertEqual(self.clock.now, 2200)
        self.assertEqual(self.read()["pending_token"], token)
        self.assertEqual(self.read()["reviews"], 0)

    def test_late_events_coalesce_without_catchup_burst(self):
        self.start()
        self.clock.now = 10000
        self.assertEqual(len(self.emit()), 1)
        self.assertEqual(self.read()["ticks"], 1)
        self.assertEqual(self.read()["next_due"], 10600)

    def test_wall_clock_does_not_control_deadline(self):
        self.start()
        with patch.object(time, "time", return_value=-10**9):
            self.assertEqual(len(self.emit()), 1)
        self.assertEqual(self.clock.now, 1600)

    def test_clock_reset_requires_explicit_start(self):
        self.start()
        self.clock.now = 0
        self.assertEqual(self.store.status()["status"], "inactive")
        self.assertEqual(self.emit(), [])

    def test_invalid_intervals_and_selectors_do_not_create_state(self):
        for interval in (0, 61, -1, True, 1.5):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                self.store.start("absent", "absent", interval)
        with self.assertRaises(ValueError):
            self.store.start("garbage", "absent")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_supported_interval_boundaries(self):
        start = self.start(1)
        self.assertEqual(self.read()["interval_seconds"], 60)
        self.store.start(start["epoch"], start["generation"], 60)
        self.assertEqual(self.read()["interval_seconds"], 3600)

    def test_duplicate_start_and_stale_stop_cannot_replace_current(self):
        start = self.start()
        with self.assertRaises(ValueError):
            self.start()
        current = self.store.start(start["epoch"], start["generation"])
        before = self.read()
        with self.assertRaises(ValueError):
            self.store.invalidate(start["generation"])
        self.assertEqual(self.read(), before)
        self.assertEqual(self.store.status()["generation"], current["generation"])

    def test_stop_invalidates_without_taking_held_state_lock(self):
        start = self.start()
        process, pipe = self.child(hold_lock, self.store, heartbeat.STATE_LOCK)
        self.assertTrue(pipe.recv())
        before = time.monotonic()
        self.store.invalidate(start["generation"])
        self.assertLess(time.monotonic() - before, 1)
        self.assertEqual(self.store.status()["status"], "inactive")
        pipe.send("release")
        process.join(5)

    def test_initial_invalidation_fences_an_already_observed_absent_start(self):
        observed = self.store.status()
        self.store.invalidate()
        with self.assertRaises(ValueError):
            self.store.start(observed["epoch"], observed["generation"])
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_duplicate_timer_exits_promptly_under_live_flock(self):
        self.start()
        _, pipe = self.child(hold_lock, self.store, heartbeat.TIMER_LOCK)
        self.assertTrue(pipe.recv())
        self.assertEqual(self.emit(), [])
        self.assertEqual(self.clock.now, 1000)

    def test_start_refuses_live_timer_without_changing_generation(self):
        start = self.start()
        _, pipe = self.child(hold_lock, self.store, heartbeat.TIMER_LOCK)
        self.assertTrue(pipe.recv())
        before = self.read()
        with self.assertRaises(ValueError):
            self.store.start(start["epoch"], start["generation"])
        self.assertEqual(self.read(), before)

    def test_crash_recovery_requires_actual_lock_release(self):
        self.start()
        context = multiprocessing.get_context("fork")
        parent, child = context.Pipe()
        process = context.Process(target=hold_lock, args=(self.store, heartbeat.TIMER_LOCK, child, True))
        process.start()
        child.close()
        try:
            self.assertTrue(parent.poll(5))
            self.assertTrue(parent.recv())
            self.clock.now = 100000
            self.assertEqual(self.emit(), [])
            parent.send("crash")
            process.join(5)
            self.assertFalse(process.is_alive())
            self.assertEqual(len(self.emit()), 1)
        finally:
            if process.is_alive():
                process.kill()
            process.join(5)
            parent.close()
            process.close()

    def test_concurrent_start_has_single_winner(self):
        first, one = self.child(race_start, self.home, str(self.root))
        second, two = self.child(race_start, self.home, str(self.root))
        self.assertEqual((one.recv(), two.recv()), ("ready", "ready"))
        one.send("go")
        two.send("go")
        self.assertTrue(one.poll(5) and two.poll(5))
        self.assertEqual(sorted((one.recv(), two.recv())), ["refused", "started"])
        first.join(5)
        second.join(5)

    def test_revocation_during_start_publication_cannot_resurrect(self):
        original = self.store.write

        def revoke(directory, name, value, **options):
            original(directory, name, value, **options)
            if name == heartbeat.STATE:
                self.store.invalidate()

        with patch.object(self.store, "write", side_effect=revoke), self.assertRaises(ValueError):
            self.start()
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_revocation_before_output_suppresses_context(self):
        self.start()
        original = self.store.write

        def revoke(directory, name, value, **options):
            original(directory, name, value, **options)
            if name == heartbeat.STATE and value["pending_token"]:
                self.store.invalidate()

        with patch.object(self.store, "write", side_effect=revoke):
            self.assertEqual(self.emit(), [])

    def test_stdout_loss_preserves_pending_and_notification_bound(self):
        self.start()
        with self.assertRaises(BrokenPipeError):
            self.store.wait_once(lambda _: (_ for _ in ()).throw(BrokenPipeError()))
        pending = self.read()["pending_token"]
        self.emit()
        self.assertEqual(self.clock.now, 2200)
        self.assertEqual(self.read()["pending_token"], pending)

    def test_stale_ack_and_changed_outcome_do_not_count_reviews(self):
        start = self.start()
        self.emit()
        token = self.read()["pending_token"]
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], "f" * 32, "none")
        self.store.acknowledge(start["generation"], token, "none")
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], token, "dispatched")
        self.store.invalidate()
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], token, "none")
        self.assertEqual(self.read()["reviews"], 1)

    def test_lock_inodes_survive_start_stop_resume(self):
        self.start()
        before = [(self.store.path / name).stat().st_ino for name in (heartbeat.STATE_LOCK, heartbeat.TIMER_LOCK)]
        self.store.invalidate()
        status = self.store.status()
        self.store.start(status["epoch"], status["generation"])
        self.assertEqual(before, [(self.store.path / name).stat().st_ino
                                 for name in (heartbeat.STATE_LOCK, heartbeat.TIMER_LOCK)])

    def test_unsafe_files_are_not_repaired_or_followed(self):
        self.start()
        target = self.store.path / heartbeat.STATE
        original = target.read_bytes()
        for mode in (0o644, 0o660):
            target.chmod(mode)
            with self.assertRaises(ValueError):
                self.store.status()
            self.assertEqual(target.stat().st_mode & 0o777, mode)
        target.chmod(0o600)
        linked = self.base / "linked"
        os.link(target, linked)
        with self.assertRaises(ValueError):
            self.store.status()
        linked.unlink()
        target.unlink()
        linked.write_bytes(original)
        target.symlink_to(linked)
        with self.assertRaises(OSError):
            self.store.status()
        self.assertEqual(linked.read_bytes(), original)

    def test_symlink_directory_is_refused(self):
        outside = self.base / "outside"
        outside.mkdir(mode=0o700)
        (self.home / "task-state").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            self.start()
        self.assertEqual(list(outside.iterdir()), [])

    def test_malformed_and_foreign_state_never_emits(self):
        self.start()
        target = self.store.path / heartbeat.STATE
        original = target.read_bytes()
        for raw in (b'{"version":1,"version":1}', b'[]', b'{}', b'x' * 16385):
            target.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.emit()
        value = json.loads(original)
        value["identity"]["session_id"] = "foreign"
        target.write_text(json.dumps(value))
        with self.assertRaises(ValueError):
            self.emit()

    def test_malformed_state_value_types_are_boundary_errors(self):
        self.start()
        target = self.store.path / heartbeat.STATE
        original = json.loads(target.read_bytes())
        for key, bad in (("last_outcome", []), ("ticks", "0"), ("next_due", float("nan")),
                         ("timer", {"pid": True, "token": "f" * 32})):
            target.write_text(json.dumps({**original, key: bad}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.emit()


class EntrypointTests(HeartbeatFixture):
    """Synthetic host envelopes exercise the real installed-layout bootstrap."""

    def setUp(self):
        super().setUp()
        package = self.home / "plugins/cache/nebius-ps-services/skills/0.2.0"
        for relative in ("global-context-management/scripts", "global-context-management/assets", "implement/assets/hooks"):
            shutil.copytree(CATALOG / relative, package / relative, ignore=shutil.ignore_patterns("__pycache__"))
        manifest = package / ".codex-plugin/plugin.json"
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({"name": "skills", "version": "0.2.0"}))
        (self.home / "config.toml").write_text('[plugins."skills@nebius-ps-services"]\nenabled = true\n[marketplaces.nebius-ps-services]\nsource_type = "local"\nsource = "/fixture"\n')
        self.entry = package / "implement/assets/hooks/implement_dispatch_heartbeat.py"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "SKILLS_", "PYTHON"))}
        self.env.update(CODEX_HOME=str(self.home), CODEX_THREAD_ID="session", SKILLS_AGENT="codex", PYTHONDONTWRITEBYTECODE="1")

    def cli(self, *args, entry=None, env=None):
        return subprocess.run([sys.executable, "-B", str(entry or self.entry), *args,
                               "--origin-root", str(self.root), "--session-id", "session"],
                              cwd=self.root, env=env or self.env, capture_output=True, text=True, timeout=5)

    def hook(self, event, **fields):
        payload = {"hook_event_name": event, "cwd": str(self.root), "session_id": "session", **fields}
        return subprocess.run([sys.executable, "-B", str(self.entry)], input=json.dumps(payload),
                              cwd=self.root, env=self.env, capture_output=True, text=True, timeout=5)

    def test_real_bootstrap_and_cli_state(self):
        result = self.cli("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "inactive")
        self.assertFalse((self.home / "task-state").exists())
        result = self.cli("start", "--expected-epoch", "absent", "--expected-generation", "absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        generation = json.loads(result.stdout)["generation"]
        self.assertEqual(self.cli("stop", "--generation", generation).returncode, 0)

    def test_no_hook_mode_and_invalid_intervals(self):
        for args in (("hook",), ("start", "--expected-epoch", "absent", "--expected-generation", "absent", "--interval-minutes", "0")):
            self.assertNotEqual(self.cli(*args).returncode, 0)
        self.assertFalse((self.home / "task-state").exists())

    def test_repeated_options_in_equals_or_mixed_forms_are_refused(self):
        common = ("start", "--expected-epoch", "absent", "--expected-generation", "absent")
        for options in (("--interval-minutes=1", "--interval-minutes=2"),
                        ("--interval-minutes", "1", "--interval-minutes=2"),
                        ("--session-id=session",), (f"--origin-root={self.root}",)):
            with self.subTest(options=options):
                self.assertNotEqual(self.cli(*common, *options).returncode, 0)
                self.assertFalse((self.home / "task-state").exists())

    def test_copied_entry_and_foreign_cli_identity_rejected(self):
        alternate = self.home / "copy.py"
        shutil.copyfile(self.entry, alternate)
        self.assertNotEqual(self.cli("status", entry=alternate).returncode, 0)
        env = {**self.env, "CODEX_THREAD_ID": "foreign"}
        self.assertNotEqual(self.cli("status", env=env).returncode, 0)
        self.assertFalse((self.home / "task-state").exists())

    def test_native_worker_envelopes_and_foreign_session_are_silent(self):
        self.start()
        before = (self.store.path / heartbeat.STATE).read_bytes()
        for fields in ({"agent_id": "worker"}, {"is_subagent": True}, {"agent_type": "worker"}, {"role": "reviewer"}, {"session_id": "foreign"}):
            result = self.hook("PostToolUse", **fields)
            self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual((self.store.path / heartbeat.STATE).read_bytes(), before)

    def test_malformed_native_event_and_source_are_silent(self):
        for event, fields in (([], {}), ("SessionStart", {"source": []})):
            result = self.hook(event, **fields)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertFalse((self.home / "task-state").exists())

    def test_lifecycle_compact_preserves_but_resume_invalidates(self):
        self.start()
        epoch = self.store.status()["epoch"]
        result = self.hook("SessionStart", source="compact")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.store.status()["epoch"], epoch)
        result = self.hook("SessionStart", source="resume")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_interrupt_stop_end_never_change_shared_stop_decision(self):
        self.start()
        for event in ("Interrupt", "Stop", "SessionEnd"):
            result = self.hook(event)
            self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_invalid_epoch_reports_unconfirmed_invalidation(self):
        self.start()
        (self.store.path / heartbeat.EPOCH).write_text("{}")
        result = self.hook("Interrupt")
        self.assertEqual(result.returncode, 0)
        self.assertIn("unconfirmed", json.loads(result.stdout)["systemMessage"])
        self.assertNotIn("decision", result.stdout)

    def test_native_template_has_one_shot_and_bounded_lifecycle(self):
        hooks = json.loads((CATALOG / "implement/assets/hooks.json.template").read_text())["hooks"]
        self.assertEqual(set(hooks), {"PostToolUse", "SessionStart", "Interrupt", "Stop", "SessionEnd"})
        timer = hooks["PostToolUse"][0]["hooks"][0]
        self.assertEqual((timer["async"], timer["timeout"]), (True, 3660))
        for event in ("SessionStart", "Interrupt", "Stop", "SessionEnd"):
            entry = hooks[event][0]["hooks"][0]
            self.assertEqual(entry["timeout"], 3)
            self.assertNotIn("async", entry)
        self.assertEqual(hooks["SessionStart"][0]["matcher"], "startup|resume")


if __name__ == "__main__":
    unittest.main()
