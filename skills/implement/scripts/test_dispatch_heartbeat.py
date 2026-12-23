#!/usr/bin/env python3
"""Private fixture tests, not native Codex activation or three-hour evidence."""
from __future__ import annotations

import copy
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import patch

CATALOG = Path(__file__).resolve().parents[2]
HOOKS = CATALOG / "implement/assets/hooks"
SUPPORT = CATALOG / "global-context-management/scripts"
namespace = {}
exec(compile((CATALOG / "global-context-management/assets/trusted_runtime_bootstrap.py.template").read_bytes(),
             "reviewed-bootstrap", "exec"), namespace)
runtime = namespace["_load_skill_support"]("implement-heartbeat", str(HOOKS / "implement_dispatch_heartbeat.py"),
                                           "implement/assets/hooks/implement_dispatch_heartbeat.py", source_only=True)
heartbeat = runtime["implement_heartbeat_state"]
from test_ready_queue import BASE, action_spec, put_payload, task_spec  # noqa: E402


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


def race_queue_claim(home, root, generation, revision, task_id, now, worker_id, connection):
    store = heartbeat.Store(home, root, "session", clock=lambda: now)
    request = {"request_id": uuid.uuid4().hex, "operation": "claim",
               "payload": {"task_id": task_id, "worker_id": worker_id}}
    path = store.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
    with path.open("x") as stream:
        path.chmod(0o600)
        json.dump(request, stream)
    connection.send("ready")
    connection.recv()
    try:
        result = store.queue_apply(generation, revision, str(path))
        connection.send(result["status"])
    except (ValueError, OSError):
        connection.send("refused")


def race_coordination(home, root, now, connection):
    store = heartbeat.Store(home, root, "session", clock=lambda: now)
    connection.send("ready")
    connection.recv()
    outputs = []
    store.wait_once(outputs.append)
    connection.send(outputs)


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

    def completed_cycle(self, token):
        """Exercise the real receipt transitions; this is not a native trial."""
        generation = self.store.status()["generation"]
        def apply(operation, **payload):
            request_id = uuid.uuid4().hex
            path = self.store.path / ("implement-queue-request-" + request_id + ".json")
            path.write_text(json.dumps({"request_id": request_id, "operation": operation, "payload": payload}))
            path.chmod(0o600)
            self.store.queue_apply(generation, self.store.queue_status()["revision"], path)
            return request_id
        if self.store.queue_status()["revision"] == 0:
            apply("put", **put_payload([]))
        opened = apply("open-cycle", trigger="heartbeat" if token else "result", heartbeat_token=token,
                       backlog_ref="evidence/backlog", backlog_sha256="a" * 64, eligible_areas=[], unit_catalog=[])
        self.clock.now += 0.01
        apply("reconcile", observation_id=uuid.uuid4().hex, observed_at=self.clock.now,
              complete=True, base_id=BASE, resources_ready=False, workers=[])
        return apply("close-cycle", cycle_id=opened, report_ref="evidence/report", report_sha256="b" * 64,
                     actions=[{"id": "refill", "cause": "scope_review", "owner": "lead",
                               "next_action_ref": "evidence/finalize", "revisit_ref": "evidence/scope-change",
                               "evidence_ref": "evidence/backlog", "evidence_sha256": "a" * 64}],
                     resolved=[], units=[])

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


class CliStorageTests(HeartbeatFixture):
    def test_queue_event_recognition_is_closed_and_identity_bound(self):
        entry = "/fixture/owner.py"
        identity = {"root": "/fixture/workspace", "session_id": "primary"}
        command = ("python3 -B /fixture/owner.py --origin-root /fixture/workspace "
                   "--session-id primary queue-apply --generation " + "a" * 32
                   + " --expected-revision 1 --request-file /fixture/request.json")
        payload = {"tool_name": "Bash", "tool_input": {"command": command}}
        self.assertTrue(heartbeat._queue_command_event(payload, entry, identity))
        for other in ({**payload, "tool_name": "apply_patch"},
                      {**payload, "tool_input": None},
                      {**payload, "tool_input": {"command": command + " | cat"}},
                      {**payload, "tool_input": {"command": command.replace("primary", "foreign")}},
                      {**payload, "tool_input": {"command": command.replace("queue-apply", "queue-status")}}):
            self.assertFalse(heartbeat._queue_command_event(other, entry, identity))

    def test_cli_errors_outside_queue_prepublication_remain_uncertain(self):
        argv = ["--origin-root", heartbeat.resolve_root(os.getcwd()), "--session-id", "session", "status"]
        for error in (
            heartbeat.ready_queue.QueueError("queue cleanup headroom reserved"),
            heartbeat.ready_queue.QueueError("queue storage exhausted"),
            heartbeat.ready_queue.QueueError("request storage exhausted"),
            heartbeat.ready_queue.QueueError("stale queue revision"),
            heartbeat.ready_queue.QueueError("roster reconciliation required"),
            heartbeat.ready_queue.QueueError("capacity or observation unavailable"),
            heartbeat.ready_queue.QueueError("private-untrusted-content"),
            heartbeat.QueuePrepublicationError("private-untrusted-content"),
            heartbeat.HeartbeatError("busy"),
            OSError("private-untrusted-content"),
        ):
            with self.subTest(error=type(error).__name__):
                out, err = io.StringIO(), io.StringIO()
                def fail_binding(*args, error=error):
                    raise error
                with patch.dict(heartbeat.run_cli.__globals__, {"_binding": fail_binding}), redirect_stdout(out), redirect_stderr(err):
                    status = heartbeat.run_cli(argv, "unused-test-entry")
                self.assertEqual(status, 1)
                self.assertNotIn("private-untrusted-content", out.getvalue() + err.getvalue())
                self.assertEqual(out.getvalue(), "")
                self.assertIn("unconfirmed", err.getvalue())


class HeartbeatTests(HeartbeatFixture):
    def test_stop_waits_for_normal_queue_writer_without_losing_peer_continuation(self):
        self.start()
        observation, _ = self.store.stop_review()
        process, pipe = self.child(hold_lock, self.store, heartbeat.GENERATION_LOCK)
        try:
            peer = {"decision": "block", "reason": "Complete the pending peer review."}
            actual = self.store.finish_stop(observation, peer)
            self.assertEqual(actual["decision"], "block")
            self.assertIn(peer["reason"], actual["reason"])
            self.assertEqual(self.store.status()["status"], "active")
            self.store.invalidate()
            self.assertIs(self.store.finish_stop(observation, peer)["continue"], False)
        finally:
            pipe.send("release")
            process.join(5)

    def test_binding_peer_stop_fences_generation_while_queue_and_state_locks_are_busy(self):
        self.start()
        observation, _ = self.store.stop_review()
        terminal = {"continue": False, "stopReason": "Binding host limit"}
        with self.store.directory() as directory:
            with (self.store.lock(directory, heartbeat.GENERATION_LOCK) as writer,
                  self.store.lock(directory, heartbeat.STATE_LOCK) as timer):
                self.assertTrue(writer and timer)
                self.assertEqual(self.store.finish_stop(observation, terminal), terminal)
        stopped = self.store.status()
        self.assertEqual(stopped["status"], "inactive")
        self.store.start(stopped["epoch"], stopped["generation"])
        self.assertEqual(self.store.finish_stop(observation, terminal), terminal)
        self.assertEqual(self.store.status()["status"], "active")

    def diagnose_stall(self):
        observation, decision = self.store.stop_review(continued=True)
        self.assertIn("Diagnose", decision["reason"])
        self.store.finish_stop(observation, decision)

    def test_voluntary_stop_continues_once_with_same_generation_and_respects_interrupt(self):
        self.start()
        observation, decision = self.store.stop_review()
        self.assertEqual(decision["decision"], "block")
        self.assertEqual(self.store.finish_stop(observation, decision), decision)
        self.assertEqual(self.store.status()["status"], "active")
        self.assertEqual(self.store.status()["generation"], observation[1])
        self.diagnose_stall()
        repeated, outcome = self.store.stop_review(continued=True)
        self.assertIs(outcome["continue"], False)
        self.store.invalidate()
        self.assertIs(self.store.finish_stop(repeated, decision)["continue"], False)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_terminal_peer_disarms_while_voluntary_disarm_requires_proof(self):
        self.start()
        generation = self.store.status()["generation"]
        with self.assertRaisesRegex(ValueError, "whole-scope evidence"):
            self.store.invalidate(generation, require_coverage=True)
        observation, decision = self.store.stop_review()
        self.assertEqual(decision["decision"], "block")
        terminal = {"continue": False, "stopReason": "Binding host limit"}
        self.assertEqual(self.store.finish_stop(observation, terminal), terminal)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_coordination_suppression_keeps_periodic_timer(self):
        self.start()
        outputs = []
        self.store.wait_once(outputs.append, coordination=False)
        self.assertEqual(self.read()["ticks"], 1)
        self.assertIsNotNone(self.read()["pending_token"])
        self.assertEqual(len(outputs), 1)
        self.assertIn("progress and dispatch", json.dumps(outputs))

    def test_missing_status_is_read_only(self):
        self.assertEqual(self.store.status(), {"status": "inactive", "epoch": "absent", "generation": "absent"})
        self.assertEqual(list(self.home.iterdir()), [])

    def test_default_combines_report_and_dispatch_at_thirty_minutes(self):
        start = self.store.start("absent", "absent")
        self.assertEqual(self.store.status()["interval_seconds"], 1800)
        self.assertEqual(self.read()["next_due"], 2800)
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(self.clock.now, 2800)
        context = outputs[0]["hookSpecificOutput"]["additionalContext"]
        for obligation in ("progress and dispatch review", "eight-field progress report",
                           "fresh laptop timestamp", "accepted completion-unit counts",
                           "next unmet condition", "dispatch eligible", "why none fits",
                           "discard stale or consumed context", "before retrying",
                           "no separate reporting timer", "grants no authority",
                           "Current issues", "Parked issues",
                           "Fields: Work this interval; Done; Number of active workers;",
                           "confirmed coding starts", "accepted coding results",
                           "explicit queue diagnostics", "idle capacity",
                           "beyond the current slice", "specific planning or dependency-unblocking action",
                           "[parallel] or [serial]"):
            with self.subTest(obligation=obligation):
                self.assertIn(obligation, context)
        self.assertNotIn("/10", context)
        self.assertNotIn("Num of tasks ready", context)
        self.assertIn(start["epoch"], context)
        self.assertIn(start["generation"], context)
        token = self.read()["pending_token"]
        self.assertIn(token, context)
        cycle = self.completed_cycle(token)
        self.store.acknowledge(start["generation"], token, cycle)
        self.assertIsNone(self.store.status()["pending_token"])
        self.assertTrue(self.store.acknowledge(start["generation"], token, cycle)["unchanged"])
        self.assertEqual(self.read()["reviews"], 1)
        self.assertEqual(self.read()["next_due"], 4600)

    def test_oversized_timer_clock_is_a_bounded_boundary_error(self):
        self.start()
        original = self.read()
        for field in ("started", "next_due"):
            with self.subTest(field=field):
                with self.store.directory() as directory:
                    self.store.write(directory, heartbeat.STATE, {**original, field: 10**400})
                with self.assertRaises(heartbeat.HeartbeatError):
                    self.store.status()

    def test_custom_interval_tick_and_exact_acknowledgment(self):
        start = self.start()
        self.assertEqual(self.read()["next_due"], 1600)
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        self.assertEqual(self.clock.now, 1600)
        state = self.read()
        self.assertEqual((state["ticks"], state["reviews"]), (1, 0))
        token = state["pending_token"]
        self.assertIn(token, outputs[0]["hookSpecificOutput"]["additionalContext"])
        cycle = self.completed_cycle(token)
        self.assertFalse(self.store.acknowledge(start["generation"], token, cycle)["unchanged"])
        self.assertTrue(self.store.acknowledge(start["generation"], token, cycle)["unchanged"])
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

    def test_old_stop_cannot_revoke_an_interleaved_new_generation(self):
        start = self.start()
        original = self.store.write
        newer = []

        def interleave(directory, name, value, **options):
            if name == heartbeat.EPOCH:
                try:
                    newer.append(self.store.start(start["epoch"], start["generation"]))
                except heartbeat.HeartbeatError:
                    pass  # Serializing the competing start is also a valid outcome.
            return original(directory, name, value, **options)

        with patch.object(self.store, "write", side_effect=interleave):
            self.store.invalidate(start["generation"])
        status = self.store.status()
        if newer:
            self.assertEqual(status["generation"], newer[0]["generation"])
            self.assertEqual(status["status"], "active")
        else:
            self.assertEqual(status["generation"], start["generation"])
            self.assertEqual(status["status"], "inactive")

    def test_generation_guard_preserves_unconditional_native_revocation(self):
        start = self.start()
        process, pipe = self.child(hold_lock, self.store, heartbeat.GENERATION_LOCK)
        self.assertTrue(pipe.recv())
        before = self.read()
        with self.assertRaises(heartbeat.HeartbeatError):
            self.store.start(start["epoch"], start["generation"])
        with self.assertRaises(heartbeat.HeartbeatError):
            self.store.invalidate(start["generation"])
        self.assertEqual(self.read(), before)
        self.assertEqual(self.store.status()["status"], "active")
        self.store.invalidate()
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
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], token, "none")
        cycle = self.completed_cycle(token)
        self.store.acknowledge(start["generation"], token, cycle)
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], token, "dispatched")
        self.store.invalidate()
        with self.assertRaises(ValueError):
            self.store.acknowledge(start["generation"], token, cycle)
        self.assertEqual(self.read()["reviews"], 1)

    def test_lock_inodes_survive_start_stop_resume(self):
        self.start()
        locks = (heartbeat.STATE_LOCK, heartbeat.TIMER_LOCK, heartbeat.GENERATION_LOCK)
        before = [(self.store.path / name).stat().st_ino for name in locks]
        self.store.invalidate()
        status = self.store.status()
        self.store.start(status["epoch"], status["generation"])
        self.assertEqual(before, [(self.store.path / name).stat().st_ino
                                 for name in locks])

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


class ReadyQueueStoreTests(HeartbeatFixture):
    """Real protected files and process locks around deterministic queue changes."""

    def initialize(self, count=1, **binding):
        self.generation = self.start()["generation"]
        self.apply_queue("put", **put_payload([task_spec(f"task-{index}") for index in range(count)]), **binding)
        self.reconcile()

    def test_native_dispatch_requires_review_even_on_first_generation(self):
        self.initialize()
        native = heartbeat.Store(self.home, str(self.root), "session", clock=self.clock.read, native_dispatch=True)
        view = native.queue_status()
        self.assertTrue(view["design_review_required"])
        self.assertFalse(view["admission_ready"])
        self.assertEqual(view["dispatchable_all_ids"], [])
        path = self.request_file("claim", task_id="task-0", worker_id=None)
        with self.assertRaisesRegex(heartbeat.QueuePrepublicationError, "design_review_required"):
            native.queue_apply(self.generation, view["revision"], path)
        self.assertEqual(native.queue_status()["revision"], view["revision"])
        self.store = native
        self.reconcile()
        self.assertIn("Review the assigned design", native.stop_review()[1]["reason"])
        self.assertFalse(native.queue_status()["admission_ready"])

    def test_stop_counts_new_task_progress_and_ignores_roster_churn(self):
        self.initialize(count=0)
        observation, first = self.store.stop_review()
        self.store.finish_stop(observation, first)
        self.apply_queue("put", **put_payload([task_spec("new")]))
        active, second = self.store.stop_review(continued=True)
        self.assertEqual(second["decision"], "block")
        self.store.finish_stop(active, second)
        self.reconcile()
        HeartbeatTests.diagnose_stall(self)
        self.assertIs(self.store.stop_review(continued=True)[1]["continue"], False)

    def test_local_no_progress_stop_rechecks_an_inflight_publication(self):
        self.initialize(count=0)
        observation, first = self.store.stop_review()
        self.store.finish_stop(observation, first)
        HeartbeatTests.diagnose_stall(self)
        repeated, terminal = self.store.stop_review(continued=True)
        self.assertIs(terminal["continue"], False)
        with self.store.directory() as directory:
            with self.store.lock(directory, heartbeat.GENERATION_LOCK) as writer:
                self.assertTrue(writer)
                self.assertEqual(self.store.finish_stop(repeated, terminal, local_terminal=True)["decision"], "block")
        self.apply_queue("put", **put_payload([task_spec("new")]))
        self.assertEqual(self.store.finish_stop(repeated, terminal, local_terminal=True)["decision"], "block")
        current, decision = self.store.stop_review(continued=True)
        self.assertEqual(self.store.finish_stop(current, decision)["decision"], "block")
        self.assertEqual(self.store.status()["status"], "active")
        HeartbeatTests.diagnose_stall(self)
        final, unchanged = self.store.stop_review(continued=True)
        self.assertIs(self.store.finish_stop(final, unchanged, local_terminal=True)["continue"], False)
        self.assertEqual(self.store.status()["status"], "inactive")

    def reviewed_catalog(self, scope=None, unresolved=()):
        scope = scope or {"mode": "design"}
        objective = put_payload([])["objective_sha256"]
        self.initialize(count=0, objective_contract_sha256=heartbeat.objective_acceptance.scope_digest(objective, scope))
        unit = {"id": "feature", "definition_sha256": "a" * 64}
        criteria = [{"id": key, "definition_sha256": "b" * 64} for key in ("read", "write")]
        basis = {"schema": "implement/design-review-v2", "scope": scope, "specification": {}, "unresolved": [], "objective_sha256": objective,
                 "review_sha256": "c" * 64, "snapshot_sha256": "d" * 64, "criteria": criteria}
        basis["unresolved"] = list(unresolved)
        raw = json.dumps(basis).encode()
        digest = hashlib.sha256(raw).hexdigest()
        source = self.store.path / ("implement-design-review-" + digest + ".json")
        source.write_bytes(raw)
        source.chmod(0o600)
        opening = dict(trigger="start", heartbeat_token=None, backlog_ref=source.name, backlog_sha256=digest,
                       eligible_areas=[], unit_catalog=[unit])
        catalog = [dict(row, unit_id=unit["id"]) for row in criteria]
        return unit, opening, catalog

    def test_single_slot_forecasts_only_a_claimable_design_criterion(self):
        _, opening, catalog = self.reviewed_catalog(unresolved=["read"])
        self.store.native_dispatch = True
        self.apply_queue("open-cycle", **opening, criterion_catalog=catalog)
        tasks = [dict(task_spec(key), criterion_pins={criterion: "b" * 64})
                 for key, criterion in (("alpha", "read"), ("zeta", "write"))]
        self.apply_queue("put", **put_payload(tasks))
        self.reconcile(limit_total=2)
        self.assertEqual(self.store.queue_status()["dispatchable_all_ids"], ["zeta"])
        with self.assertRaisesRegex(heartbeat.QueuePrepublicationError, "design_review_required"):
            self.apply_queue("claim", task_id="alpha", worker_id=None)
        self.apply_queue("claim", task_id="zeta", worker_id=None)

    def test_review_basis_and_stop_projection_follow_the_published_queue(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Fixture", "-c", "user.email=test@example.org",
                        "commit", "--allow-empty", "-qm", "Test base"], check=True)
        candidate = subprocess.check_output(["git", "-C", str(self.root), "rev-parse", "HEAD"], text=True).strip()
        base = patch(__name__ + ".BASE", candidate)
        base.start()
        self.addCleanup(base.stop)
        unit, opening, catalog = self.reviewed_catalog({"mode": "maintenance", "authority_ref": "test/request",
                                                       "objective_sha256": put_payload([])["objective_sha256"]})
        with self.assertRaisesRegex(heartbeat.HeartbeatError, "omitted or changed"):
            self.apply_queue("open-cycle", **opening, criterion_catalog=catalog[:1])
        # An empty preliminary review carries no frozen units. Enroll only on a
        # reconciled resume, retaining the preliminary cycle and its obligation.
        self.completed_cycle(None)
        self.reconcile()
        with self.assertRaisesRegex(ValueError, "quiescent reviewed resume"):
            self.apply_queue("open-cycle", **opening, criterion_catalog=catalog)
        opening["trigger"] = "resume"
        request = self.request_file("open-cycle", **opening, criterion_catalog=catalog)
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], request)
        before, stale = self.store.stop_review()
        self.store.finish_stop(before, stale)
        self.reconcile()
        observed, review = self.store.stop_review(continued=True)
        self.assertEqual(review.get("decision"), "block")
        self.assertIn("close-cycle", review["reason"])
        self.store.finish_stop(observed, review)
        self.reconcile()
        HeartbeatTests.diagnose_stall(self)
        self.assertIs(self.store.stop_review(continued=True)[1]["continue"], False)
        evidence = dict(evidence_ref="checks/accepted", evidence_sha256="e" * 64)
        action = dict(id="refill", cause="backlog_exhausted", owner="lead", next_action_ref="checks/report",
                      revisit_ref="event/scope-change", **evidence)
        rows = [dict(id=row["id"], disposition="verified", owner="lead", next_action_ref="checks/accepted",
                     revisit_ref="event/scope-change", **evidence) for row in catalog]
        path = self.store.path / opening["backlog_ref"]
        packet = {"schema": "implement/acceptance-v1", "plan_sha256": self.queue_state()["plan_sha256"],
                  "scope": ".", "candidate": BASE, "catalog": path.read_text(),
                  "integration_ref": subprocess.check_output(["git", "-C", self.root, "symbolic-ref", "HEAD"], text=True).strip(),
                  "checks": [{"candidate": BASE, "method": "read and write fixture", "observed": "matched",
                              "boundary": "fixture", "reviewer": "lead", "result": "passed",
                              "criterion_pins": {c["id"]: c["definition_sha256"] for c in catalog}}]}
        raw = json.dumps(packet).encode()
        key = hashlib.sha256(raw).hexdigest()
        proof = self.store.path / ("implement-acceptance-" + key + ".json")
        proof.write_bytes(raw)
        proof.chmod(0o600)
        self.store.native_dispatch = True
        self.apply_queue("close-cycle", acceptance_sha256=key, cycle_id=json.loads(request.read_bytes())["request_id"],
                         report_ref="checks/report", report_sha256="e" * 64, resolved=[], actions=[action],
                         units=[dict(unit, status="complete", **evidence)], criterion_coverage=rows)
        with patch.object(heartbeat.ready_queue, "storage_decoded", side_effect=AssertionError("expanded queue at Stop")):
            observation, decision = self.store.stop_review()
            self.assertEqual(decision, {})
            subprocess.run(["git", "-C", self.root, "-c", "user.name=Fixture", "-c", "user.email=test@example.org",
                            "commit", "--allow-empty", "-qm", "Integration advanced"], check=True)
            self.assertEqual(self.store.stop_review()[1]["decision"], "block")
            self.clock.now += heartbeat.ready_queue.FRESH_SECONDS + 1
            self.assertEqual(self.store.stop_review()[1]["decision"], "block")
            self.assertEqual(self.store.finish_stop(observation, {"continue": True})["decision"], "block")
        self.reconcile()
        self.assertIn("open-cycle", self.store.stop_review()[1]["reason"])

    def close_with_external_criterion(self):
        unit, opening, catalog = self.reviewed_catalog()
        self.completed_cycle(None)
        self.reconcile()
        request = self.request_file("open-cycle", **{**opening, "trigger": "resume"}, criterion_catalog=catalog)
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], request)
        self.reconcile()
        evidence = dict(evidence_ref="checks/assessment", evidence_sha256="e" * 64)
        rows = [dict(id="read", disposition="external", owner="external:publisher", next_action_ref="input/review",
                     revisit_ref="event/publication", **evidence),
                dict(id="write", disposition="verified", owner="lead", next_action_ref="checks/accepted",
                     revisit_ref="event/change", **evidence)]
        action = dict(id="refill", cause="backlog_exhausted", owner="lead", next_action_ref="checks/report",
                      revisit_ref="event/publication", **evidence)
        self.apply_queue("close-cycle", cycle_id=json.loads(request.read_bytes())["request_id"],
                         report_ref="checks/report", report_sha256="e" * 64, resolved=[], actions=[action],
                         units=[dict(unit, status="partial", **evidence)], criterion_coverage=rows)

    def test_quiescent_external_criterion_reports_owner_and_revisit_on_stop(self):
        self.close_with_external_criterion()
        observation, decision = self.store.stop_review()
        self.assertEqual(decision, {})
        result = self.store.finish_stop(observation, {"continue": True})
        self.assertIs(result["continue"], True)
        for expected in ("unfinished", "read", "external:publisher", "event/publication"):
            self.assertIn(expected, result["systemMessage"])
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_coverage_checked_stop_reports_external_criterion(self):
        self.close_with_external_criterion()
        result = self.store.invalidate(self.generation, require_coverage=True)
        self.assertEqual(result["status"], "inactive")
        self.assertIn("event/publication", result["systemMessage"])

    def test_explicit_resume_releases_pauses_across_restart_without_dispatch(self):
        self.initialize(count=0)
        self.apply_queue("put", **put_payload([
            *(task_spec(f"work-{i}", hold="pause") for i in range(11)),
            task_spec("manual", hold="await-originals"),
            task_spec("dependent", hold="pause", depends_on=["manual"]),
        ]))
        self.store.invalidate(self.generation)
        stopped = self.store.status()
        self.generation = self.store.start(stopped["epoch"], stopped["generation"])["generation"]
        self.reconcile()
        self.assertEqual(self.store.queue_status()["counts"]["ready_coding"], 0)
        opened = self.request_file("open-cycle", trigger="resume", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        revision = self.store.queue_status()["revision"]
        code, out, err = self.queue_cli(opened, revision)
        self.assertEqual((code, err), (0, ""))
        self.assertFalse(json.loads(out)["dispatch_allowed"])
        self.assertIsNone(self.store.queue_status()["counts"]["ready_coding"])
        self.reconcile()
        view = self.store.queue_status()
        self.assertEqual(view["counts"]["ready_coding"], 11)
        self.assertEqual(view["counts"]["planned_coding"], 13)
        self.assertEqual(view["pools"]["implementation"]["charged"], 0)
        self.assertNotIn("manual", view["dispatchable_ids"])
        self.assertNotIn("dependent", view["dispatchable_ids"])
        # After the lead verifies the originals, only the evidenced hold clears.
        self.apply_queue("replan", task_id="manual", spec=task_spec("manual"),
                         reason_ref="evidence/originals")
        self.assertEqual(self.store.queue_status()["counts"]["ready_coding"], 12)
        self.assert_queue_rejection(self.request_file("claim", task_id="dependent", worker_id=None),
                                    "task_not_ready")
        claim = self.apply_queue("claim", task_id="work-0", worker_id=None)
        self.assertTrue(claim["dispatch_allowed"])

    def test_cli_unassigned_claim_rejects_without_state_or_receipt(self):
        self.initialize(count=0)
        self.apply_queue("put", **put_payload([task_spec("plan", kind="planning")]))
        request = self.request_file("claim", task_id="plan", worker_id=None)

        def files():
            return {path: path.read_bytes() for path in self.base.rglob("*") if path.is_file()}

        before = files()
        self.assert_queue_rejection(request, "task_not_ready")
        self.assertEqual(files(), before)

    def test_cli_rejection_and_ambiguous_publication_have_distinct_effects(self):
        self.initialize()
        request = self.request_file("claim", task_id="task-0", worker_id=None)
        revision = self.store.queue_status()["revision"]
        argv = ["--origin-root", heartbeat.resolve_root(os.getcwd()), "--session-id", "session",
                "queue-apply", "--generation", self.generation, "--expected-revision", str(revision),
                "--request-file", str(request)]
        path = self.store.path / heartbeat.QUEUE
        before = path.read_bytes()
        out, err = io.StringIO(), io.StringIO()
        stale = argv.copy()
        stale[stale.index("--expected-revision") + 1] = "0"
        with patch.dict(heartbeat.run_cli.__globals__, {"_binding": lambda *args: self.store}), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(heartbeat.run_cli(stale, "unused-fixture"), 1)
        self.assertEqual(json.loads(out.getvalue())["reason"], "stale_queue_revision")
        self.assertFalse(json.loads(out.getvalue())["dispatch_allowed"])
        self.assertEqual(path.read_bytes(), before)
        original_write = self.store.write

        def fail_after_write(directory, name, value, **options):
            original_write(directory, name, value, **options)
            if name == heartbeat.QUEUE:
                raise OSError("publication acknowledgment lost")

        out, err = io.StringIO(), io.StringIO()
        with patch.dict(heartbeat.run_cli.__globals__, {"_binding": lambda *args: self.store}), patch.object(self.store, "write", fail_after_write), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(heartbeat.run_cli(argv, "unused-fixture"), 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("unconfirmed", err.getvalue())
        self.assertEqual(self.store.queue_status()["revision"], revision + 1)
        replay = self.store.queue_apply(self.generation, revision, request)
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])

    def request_file(self, operation, **payload):
        path = self.store.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        with path.open("x") as stream:
            path.chmod(0o600)
            json.dump({"request_id": uuid.uuid4().hex, "operation": operation, "payload": payload}, stream)
        return path

    def queue_cli(self, request, revision):
        argv = ["--origin-root", heartbeat.resolve_root(os.getcwd()), "--session-id", "session",
                "queue-apply", "--generation", self.generation, "--expected-revision", str(revision),
                "--request-file", str(request)]
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(heartbeat.run_cli.__globals__, {"_binding": lambda *args: self.store}), redirect_stdout(out), redirect_stderr(err):
            status = heartbeat.run_cli(argv, "unused-fixture")
        return status, out.getvalue(), err.getvalue()

    def assert_queue_rejection(self, request, reason):
        revision = self.store.queue_status()["revision"]
        queue_path = self.store.path / heartbeat.QUEUE
        before = queue_path.read_bytes()
        request_before = request.read_bytes()
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual(status, 1)
        self.assertEqual(queue_path.read_bytes(), before)
        self.assertEqual(request.read_bytes(), request_before)
        self.assertFalse(any(row["request_id"] == json.loads(request_before)["request_id"]
                             for row in self.queue_state()["receipts"]))
        self.assertEqual(err, "")
        self.assertEqual(json.loads(out), {"status": "rejected", "reason": reason, "dispatch_allowed": False})

    def test_cli_cycle_ack_is_bounded_without_truncating_canonical_evidence(self):
        self.initialize(count=0)
        catalog = [{"id": f"unit-{index}", "definition_sha256": "c" * 64}
                   for index in range(134)]
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=catalog)
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], opened)
        self.reconcile()
        units = [dict(row, status="unassessed", evidence_ref="evidence/preserved",
                      evidence_sha256="d" * 64) for row in catalog]
        request = self.request_file(
            "close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
            report_ref="evidence/report", report_sha256="d" * 64,
            actions=[dict(id="refill", cause="scope_review", owner="lead",
                          next_action_ref="plan/remaining", revisit_ref="event/result",
                          evidence_ref="evidence/preserved", evidence_sha256="d" * 64)],
            resolved=[], units=units)
        revision = self.store.queue_status()["revision"]
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual((status, err), (0, ""))
        self.assertLess(len(out.encode()), 512)
        self.assertEqual(json.loads(out), {
            "status": "orchestration_recorded", "operation": "close-cycle",
            "revision": revision + 1, "replayed": False, "dispatch_allowed": False})
        state = self.queue_state()
        recorded = state["receipts"][-1]["result"]
        self.assertEqual(recorded["payload"]["units"], units)
        self.assertGreater(len(json.dumps(recorded)), 16384)
        raw = (self.store.path / heartbeat.QUEUE).read_bytes()
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual((status, err), (0, ""))
        self.assertLess(len(out.encode()), 512)
        self.assertTrue(json.loads(out)["replayed"])
        self.assertFalse(json.loads(out)["dispatch_allowed"])
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), raw)
        self.assertEqual(self.queue_state(), state)

    def test_cli_action_count_rejection_preserves_every_file_and_receipt(self):
        self.initialize(count=0)
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[])
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], opened)
        self.reconcile()
        cycle = json.loads(opened.read_bytes())["request_id"]
        for count in (129, 133, 128):
            actions = [action_spec()] + [action_spec(f"action-{index}", "unknown")
                                         for index in range(count - 1)]
            request = self.request_file("close-cycle", cycle_id=cycle, report_ref="evidence/report",
                                        report_sha256="d" * 64, actions=actions, resolved=[], units=[])
            before = {path.name: path.read_bytes() for path in self.store.path.iterdir() if path.is_file()}
            state = self.queue_state()
            with self.subTest(count=count):
                if count > 128:
                    self.assert_queue_rejection(request, "action_limit_exceeded")
                    self.assertEqual(self.queue_state(), state)
                    self.assertEqual({path.name: path.read_bytes() for path in self.store.path.iterdir()
                                      if path.is_file()}, before)
                else:
                    status, out, err = self.queue_cli(request, state["revision"])
                    self.assertEqual((status, err), (0, ""))
                    self.assertFalse(json.loads(out)["dispatch_allowed"])
                    self.assertEqual(self.queue_state()["receipts"][-1]["result"]["payload"]["actions"], actions)
                    published = (self.store.path / heartbeat.QUEUE).read_bytes()
                    status, out, err = self.queue_cli(request, state["revision"])
                    self.assertEqual((status, err), (0, ""))
                    self.assertTrue(json.loads(out)["replayed"])
                    self.assertFalse(json.loads(out)["dispatch_allowed"])
                    self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), published)
                    self.assertEqual(request.read_bytes(), before[request.name])

    def test_cli_claim_keeps_its_actual_reservation_and_dispatch_permission(self):
        self.initialize()
        request = self.request_file("claim", task_id="task-0", worker_id=None)
        revision = self.store.queue_status()["revision"]
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual((status, err), (0, ""))
        claim = json.loads(out)
        self.assertTrue(claim["dispatch_allowed"])
        self.assertEqual(claim["token"], self.queue_state()["tasks"]["task-0"]["attempts"][-1]["id"])
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out)["token"], claim["token"])
        self.assertTrue(json.loads(out)["replayed"])
        self.assertFalse(json.loads(out)["dispatch_allowed"])

    def test_cli_invalid_planner_resource_list_rejects_before_publication(self):
        self.initialize(count=0)
        request = self.request_file("put", **put_payload([
            task_spec("planner", kind="planning", read_keys=["unqualified-resource"], write_keys=[])]))
        with self.assertRaisesRegex(heartbeat.ready_queue.QueueError, "^invalid list$"):
            heartbeat.ready_queue.apply(self.queue_state(), json.loads(request.read_bytes()),
                                        expected_revision=self.store.queue_status()["revision"],
                                        identity=self.store.identity, epoch=self.store.status()["epoch"],
                                        generation=self.generation, now=self.clock.now,
                                        generation_started=self.read()["started"])
        self.assert_queue_rejection(request, "invalid_queue_list")

    def test_cli_dependency_cause_without_queued_dependency_rejects_before_publication(self):
        self.initialize(count=0)
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[])
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], opened)
        self.reconcile()
        request = self.request_file("close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
                                    report_ref="evidence/report", report_sha256="d" * 64,
                                    actions=[{"id": "refill", "cause": "dependency", "owner": "lead",
                                              "next_action_ref": "plan/next", "revisit_ref": "event/result",
                                              "evidence_ref": "evidence/verified", "evidence_sha256": "a" * 64}],
                                    resolved=[], units=[])
        with self.assertRaisesRegex(heartbeat.ready_queue.QueueError, "^dependency shortfall is not observed$"):
            heartbeat.ready_queue.apply(self.queue_state(), json.loads(request.read_bytes()),
                                        expected_revision=self.store.queue_status()["revision"],
                                        identity=self.store.identity, epoch=self.store.status()["epoch"],
                                        generation=self.generation, now=self.clock.now,
                                        generation_started=self.read()["started"])
        self.assert_queue_rejection(request, "dependency_shortfall_unobserved")

    def test_cli_cycle_close_requires_a_post_open_reconciliation_receipt(self):
        self.initialize(count=0)
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[])
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], opened)
        self.assertEqual(self.queue_state()["roster"]["observed_at"], self.clock.now)
        request = self.request_file(
            "close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
            report_ref="evidence/report", report_sha256="d" * 64,
            actions=[action_spec()], resolved=[], units=[])
        self.assert_queue_rejection(request, "cycle_reconciliation_missing")
        self.reconcile()
        status, out, err = self.queue_cli(request, self.store.queue_status()["revision"])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out)["status"], "orchestration_recorded")
        self.assertFalse(json.loads(out)["dispatch_allowed"])

    def test_cli_cycle_close_rejects_post_open_receipt_with_pre_open_observation(self):
        self.initialize(count=0)
        observed_at = self.queue_state()["roster"]["observed_at"]
        self.clock.now += 1
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=[], unit_catalog=[])
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], opened)
        self.apply_queue("reconcile", observation_id=uuid.uuid4().hex,
                         observed_at=observed_at, complete=True, base_id=BASE,
                         resources_ready=True, workers=[])
        self.observe_native()
        request = self.request_file(
            "close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
            report_ref="evidence/report", report_sha256="d" * 64,
            actions=[action_spec()], resolved=[], units=[])
        with self.assertRaisesRegex(heartbeat.ready_queue.QueueError, "^cycle reconciliation missing$"):
            heartbeat.ready_queue.apply(self.queue_state(), json.loads(request.read_bytes()),
                                        expected_revision=self.store.queue_status()["revision"],
                                        identity=self.store.identity, epoch=self.store.status()["epoch"],
                                        generation=self.generation, now=self.clock.now,
                                        generation_started=self.read()["started"])
        self.assert_queue_rejection(request, "cycle_reconciliation_missing")
        request_before = request.read_bytes()
        self.reconcile()
        revision = self.store.queue_status()["revision"]
        status, out, err = self.queue_cli(request, revision)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out)["status"], "orchestration_recorded")
        self.assertFalse(json.loads(out)["dispatch_allowed"])
        self.assertEqual(request.read_bytes(), request_before)
        self.assertEqual(sum(row["request_id"] == json.loads(request_before)["request_id"]
                             for row in self.queue_state()["receipts"]), 1)

    def test_cli_both_queue_lock_refusals_are_prepublication_rejections(self):
        self.initialize(count=0)
        request = self.request_file("put", **put_payload([task_spec("new-task")]))
        revision = self.store.queue_status()["revision"]
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        for lock in (heartbeat.GENERATION_LOCK, heartbeat.QUEUE_LOCK):
            with self.subTest(lock=lock):
                process, connection = self.child(hold_lock, self.store, lock)
                self.assertTrue(connection.recv())
                try:
                    status, out, err = self.queue_cli(request, revision)
                    self.assertEqual(status, 1)
                    self.assertEqual(json.loads(out), {"status": "rejected", "reason": "queue_busy",
                                                     "dispatch_allowed": False})
                    self.assertEqual(err, "")
                    self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
                finally:
                    connection.send("release")
                    process.join(5)
                self.assertFalse(process.is_alive())

    def test_queue_mutation_survives_transient_lock_contention(self):
        self.initialize(count=0)
        for lock in (heartbeat.GENERATION_LOCK, heartbeat.QUEUE_LOCK):
            with self.subTest(lock=lock):
                revision = self.store.queue_status()["revision"]
                request = self.request_file("put", **put_payload([task_spec("after-transient-lock")]))
                process, connection = self.child(hold_lock, self.store, lock)
                self.assertTrue(connection.recv())
                release = threading.Timer(0.1, connection.send, args=("release",))
                release.start()
                try:
                    result = self.store.queue_apply(self.generation, revision, request)
                    self.assertEqual(result["revision"], revision + 1)
                finally:
                    release.join(5)
                    process.join(5)
                self.assertFalse(release.is_alive())
                self.assertFalse(process.is_alive())
                self.assertEqual(self.queue_state()["revision"], revision + 1)

    def test_queue_wait_rechecks_revocation_before_publication(self):
        self.initialize(count=0)
        revision = self.store.queue_status()["revision"]
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        request = self.request_file("put", **put_payload([task_spec("revoked-during-wait")]))
        process, connection = self.child(hold_lock, self.store, heartbeat.QUEUE_LOCK)
        self.assertTrue(connection.recv())
        invalidated = []

        def revoke_and_release():
            try:
                self.store.invalidate()
                invalidated.append(True)
            finally:
                connection.send("release")

        release = threading.Timer(0.1, revoke_and_release)
        release.start()
        try:
            with self.assertRaises((heartbeat.HeartbeatError, heartbeat.ready_queue.QueueError)) as raised:
                self.store.queue_apply(self.generation, revision, request)
            self.assertNotIsInstance(raised.exception, heartbeat.QueuePrepublicationError)
        finally:
            release.join(5)
            process.join(5)
        self.assertEqual(invalidated, [True])
        self.assertFalse(release.is_alive())
        self.assertFalse(process.is_alive())
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_cli_unknown_prepublication_errors_are_sanitized_and_unconfirmed(self):
        self.initialize(count=0)
        request = self.request_file("put", **put_payload([task_spec("new-task")]))
        revision = self.store.queue_status()["revision"]
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        sensitive = "invalid list /private/sensitive-value"
        for error in (heartbeat.ready_queue.QueueError(sensitive),
                      heartbeat.ready_queue.QueueError("action limit exceeded /private/sensitive-value"),
                      heartbeat.ready_queue.QueueError("planning area already assigned /private/sensitive-value"),
                      heartbeat.ready_queue.QueueError("cycle reconciliation missing /private/sensitive-value"),
                      OSError(sensitive),
                      heartbeat.HeartbeatError("busy"), heartbeat.HeartbeatError("revoked queue operation")):
            with self.subTest(error=type(error).__name__), patch.object(heartbeat.ready_queue, "apply", side_effect=error):
                status, out, err = self.queue_cli(request, revision)
            self.assertEqual(status, 1)
            self.assertEqual(out, "")
            self.assertIn("unconfirmed", err)
            self.assertNotIn(sensitive, err)
            self.assertNotIn("/private/sensitive-value", err)
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_cli_planning_area_conflict_is_a_confirmed_nonmutating_refusal(self):
        self.initialize(count=0)
        self.apply_queue("put", **put_payload([
            task_spec("first", kind="planning", write_keys=[]),
            task_spec("second", kind="planning", write_keys=[]),
        ]))
        self.assign_planners(["first"])

        def conflict():
            return self.request_file(
                "assign-planner", task_id="second", area_id="area-first",
                unit_ids=["unit-a"], evidence_ref="evidence/assignment",
                evidence_sha256="a" * 64,
            )

        self.assert_queue_rejection(conflict(), "planning_area_assigned")
        claim = self.apply_queue("claim", task_id="first", worker_id=None)
        self.apply_queue("bind", task_id="first", token=claim["token"], worker_id="planner")
        self.reconcile([{"id": "planner", "state": "quiescent"}])
        self.apply_queue(
            "settle", task_id="first", token=claim["token"], outcome="proposed",
            evidence_ref="evidence/returned-plan", evidence_sha256="b" * 64,
            quiescence_ref="evidence/release", unlaunched=False,
        )
        self.assert_queue_rejection(conflict(), "planning_area_assigned")

    def test_cli_retains_existing_fixed_reasons_only_inside_pure_queue_transition(self):
        self.initialize(count=0)
        request = self.request_file("put", **put_payload([task_spec("new-task")]))
        for message, reason in (
            ("queue cleanup headroom reserved", "queue_storage_headroom"),
            ("queue storage exhausted", "queue_storage_exhausted"),
            ("request storage exhausted", "request_storage_exhausted"),
            ("stale queue revision", "stale_queue_revision"),
            ("roster reconciliation required", "roster_stale"),
            ("stale roster observation", "roster_stale"),
            ("stale native observation", "native_observation_stale"),
            ("capacity or observation unavailable", "admission_unavailable"),
            ("task is not ready", "task_not_ready"),
            ("worker target or pool unavailable", "worker_unavailable"),
            ("action limit exceeded", "action_limit_exceeded"),
        ):
            with self.subTest(reason=reason), patch.object(
                heartbeat.ready_queue, "apply", side_effect=heartbeat.ready_queue.QueueError(message)
            ):
                self.assert_queue_rejection(request, reason)

    def test_cli_allowlisted_errors_after_publication_remain_unconfirmed(self):
        self.initialize(count=0)
        original_write = self.store.write
        for message in ("invalid list", "dependency shortfall is not observed", "stale queue revision",
                        "action limit exceeded", "planning area already assigned", "cycle reconciliation missing"):
            request = self.request_file("put", **put_payload([]))
            revision = self.store.queue_status()["revision"]

            def fail_after_write(directory, name, value, diagnostic=message, **options):
                original_write(directory, name, value, **options)
                if name == heartbeat.QUEUE:
                    raise heartbeat.ready_queue.QueueError(diagnostic)

            with self.subTest(message=message), patch.object(self.store, "write", fail_after_write):
                status, out, err = self.queue_cli(request, revision)
            self.assertEqual(status, 1)
            self.assertEqual(out, "")
            self.assertIn("unconfirmed", err)
            self.assertEqual(self.store.queue_status()["revision"], revision + 1)
            replay = self.store.queue_apply(self.generation, revision, request)
            self.assertTrue(replay["replayed"])
            self.assertFalse(replay["dispatch_allowed"])

    def apply_queue(self, operation, **payload):
        revision = self.store.queue_status()["revision"]
        return self.store.queue_apply(self.generation, revision,
                                      str(self.request_file(operation, **payload)))

    def assign_planners(self, task_ids):
        """Assign the actual planner fixtures through the protected queue owner."""
        self.apply_queue("open-cycle", trigger="result", heartbeat_token=None,
                         backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                         eligible_areas=["area-" + task_id for task_id in task_ids],
                         unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
        for task_id in task_ids:
            self.apply_queue("assign-planner", task_id=task_id, area_id="area-" + task_id,
                             unit_ids=["unit-a"], evidence_ref="evidence/assignment",
                             evidence_sha256="a" * 64)

    def reconcile(self, workers=(), *, native=True, limit_total=21, open_ids=None):
        self.clock.now += 0.01
        result = self.apply_queue("reconcile", observation_id=uuid.uuid4().hex,
                                  observed_at=self.clock.now, complete=True, base_id=BASE,
                                  resources_ready=True, workers=list(workers))
        if native and self.store.status()["status"] == "active":
            self.observe_native(limit_total=limit_total, open_ids=open_ids)
        return result

    def observe_native(self, *, limit_total=21, open_ids=None):
        roster = self.queue_state()["roster"]
        if open_ids is None:
            open_ids = ["lead", *(worker["id"] for worker in roster["workers"])]
        return self.apply_queue("observe-native-capacity",
                                roster_observation_id=roster["observation_id"],
                                observed_at=self.clock.now, complete=True, limit_total=limit_total,
                                lead_id="lead", open_ids=open_ids,
                                evidence_ref="evidence/native-inventory", evidence_sha256="8" * 64)

    def queue_state(self):
        with self.store.directory() as directory:
            return self.store.read(directory, heartbeat.QUEUE, limit=heartbeat.ready_queue.MAX_BYTES)

    def repeated_reports(self):
        self.initialize(count=0)
        for _ in range(3):
            opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                       backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                       eligible_areas=[], unit_catalog=[{"id": "unit-a", "definition_sha256": "b" * 64}])
            self.store.queue_apply(self.generation, self.store.queue_status()["revision"], str(opened))
            self.reconcile()
            closed = self.request_file("close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
                                       report_ref="evidence/report", report_sha256="d" * 64,
                                       actions=[{"id": "refill", "cause": "scope_review", "owner": "lead",
                                                 "next_action_ref": "plan/next", "revisit_ref": "event/result",
                                                 "evidence_ref": "evidence/verified", "evidence_sha256": "a" * 64}],
                                       resolved=[], units=[{"id": "unit-a", "definition_sha256": "b" * 64,
                                                            "status": "unassessed", "evidence_ref": "evidence/verified",
                                                            "evidence_sha256": "a" * 64}])
            revision = self.store.queue_status()["revision"]
            self.store.queue_apply(self.generation, revision, str(closed))
        return closed, revision

    def test_row_encoding_preserves_literal_status_replay_and_next_owner_transition(self):
        request, revision = self.repeated_reports()
        path = self.store.path / heartbeat.QUEUE
        logical = self.queue_state()
        compact = path.read_bytes()
        self.assertIn(b'"$repeat"', compact)
        # Model a retained literal snapshot from before this storage selection.
        path.write_bytes(heartbeat.ready_queue.encoded(logical))
        before = (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)
        self.assertEqual(self.store.queue_status()["revision"], logical["revision"])
        replay = self.store.queue_apply(self.generation, revision, str(request))
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual((path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns), before)
        self.reconcile(native=False)
        after = self.queue_state()
        self.assertEqual(after["receipts"][:-1], logical["receipts"])
        self.assertEqual(after["tasks"], logical["tasks"])
        self.assertIn(b'"$repeat"', path.read_bytes())
        self.assertLess(len(path.read_bytes()), len(heartbeat.ready_queue.encoded(after)))
        with self.store.directory() as directory:
            captured, digest = self.store.read(directory, heartbeat.QUEUE,
                                                limit=heartbeat.ready_queue.MAX_BYTES, with_digest=True)
        self.assertEqual(captured, after)
        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_compressed_encoding_preserves_replay_and_ordinary_owner_publication(self):
        request, revision = self.repeated_reports()
        path = self.store.path / heartbeat.QUEUE
        logical = self.queue_state()
        before = (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)
        with patch.object(heartbeat.ready_queue, "_COMPRESS_AT_BYTES", 0):
            self.assertEqual(self.store.queue_status()["revision"], logical["revision"])
            self.assertTrue(self.store.queue_apply(self.generation, revision, str(request))["replayed"])
            self.assertEqual((path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns), before)
            self.reconcile(native=False)
            after = self.queue_state()
            self.assertEqual(after["receipts"][:-1], logical["receipts"])
            self.assertEqual(after["tasks"], logical["tasks"])
            self.assertEqual(json.loads(path.read_bytes())["storage"], "implement-ready-queue-zlib-v1")
            self.assertLess(len(path.read_bytes()), len(before[0]))
            raw = path.read_bytes()
            self.assertEqual(self.store.queue_status()["revision"], after["revision"])
            self.assertEqual(path.read_bytes(), raw)
            broken = json.loads(raw)
            broken["payload"] += "!"
            path.write_bytes(heartbeat.ready_queue.encoded(broken))
            broken_raw = path.read_bytes()
            self.assertEqual(self.store.queue_status()["status"], "unavailable")
            with self.assertRaises(ValueError):
                self.reconcile(native=False)
            self.assertEqual(path.read_bytes(), broken_raw)

    def test_invalid_encoded_queue_remains_unchanged_and_holds_admission(self):
        self.repeated_reports()
        path = self.store.path / heartbeat.QUEUE
        data = json.loads(path.read_bytes())
        closes = [item for item in data["receipts"] if item["result"].get("operation") == "close-cycle"]
        closes[-1]["result"]["payload"]["units"][0] = {"$repeat": [9999, 0]}
        path.write_text(json.dumps(data))
        before = path.read_bytes()
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        with self.assertRaises(ValueError):
            self.store.queue_apply(self.generation, data["revision"], str(self.request_file("put", **put_payload([]))))
        self.assertEqual(path.read_bytes(), before)

    def test_terminal_tasks_without_objective_coverage_allow_only_paused_release(self):
        self.initialize()
        self.apply_queue("retire", task_id="task-0", evidence_ref="evidence/superseded",
                         evidence_sha256="7" * 64)
        key = "c" * 64
        self.apply_queue("seal", handoff_ref="milestone/" + key)
        self.store.invalidate(self.generation)
        prior = self.queue_state()
        with self.assertRaisesRegex(heartbeat.HeartbeatError, "unfinished queue"):
            self.store.milestone_snapshot(key, require_complete=True)
        self.assertTrue(self.store.milestone_snapshot(key))
        self.assertEqual(self.queue_state(), prior)

    def test_milestone_seal_requires_resume_capacity(self):
        self.repeated_reports()
        initial = self.queue_state()
        with patch.object(heartbeat.ready_queue, "MAX_RECEIPTS", len(initial["receipts"]) + 1):
            with self.assertRaises(ValueError):
                self.apply_queue("seal", handoff_ref="milestone/" + "c" * 64)
        self.assertEqual(self.queue_state(), initial)

    def test_milestone_preserves_same_session_history_without_dispatch(self):
        self.repeated_reports()
        key = "b" * 64
        self.apply_queue("seal", handoff_ref="milestone/" + key)
        original = self.queue_state()
        with self.assertRaises(ValueError):
            self.store.milestone_snapshot(key)
        self.store.invalidate(self.generation)
        snapshot = self.store.milestone_snapshot(key)
        with self.assertRaises(ValueError):
            self.store.resume_milestone(snapshot, "session", "a" * 64)
        self.store.resume_milestone(snapshot, "session", key)
        self.store.resume_milestone(snapshot, "session", key)
        current = self.queue_state()
        self.assertEqual(current["revision"], original["revision"] + 1)
        self.assertEqual(current["tasks"], original["tasks"])
        self.assertEqual(current["receipts"][:-1], original["receipts"])
        self.assertIsNone(current["sealed"])
        self.assertIsNone(current["roster"])
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_milestone_cannot_be_adopted_as_an_ordinary_seal(self):
        self.repeated_reports()
        key = "c" * 64
        self.apply_queue("seal", handoff_ref="milestone/" + key)
        self.store.invalidate(self.generation)
        snapshot = self.store.milestone_snapshot(key)
        successor = heartbeat.Store(self.home, str(self.root), "successor")
        with self.assertRaises(ValueError):
            successor._queue_source({"operation": "adopt", "request_id": uuid.uuid4().hex,
                                     "payload": {**snapshot, "ownership_ref": "ordinary/release"}})
        self.store.resume_milestone(snapshot, "successor", key)
        self.assertEqual(successor.queue_status()["revision"], snapshot["source_revision"] + 1)
        self.assertEqual(self.store.queue_status()["status"], "sealed")

    def test_sealed_encoded_adoption_binds_raw_source_and_preserves_receipts(self):
        self.check_sealed_encoding_adoption(b'"$repeat"')

    def test_sealed_compressed_adoption_binds_raw_source_and_preserves_receipts(self):
        with patch.object(heartbeat.ready_queue, "_COMPRESS_AT_BYTES", 0):
            self.check_sealed_encoding_adoption(b'"storage"')

    def check_sealed_encoding_adoption(self, expected_encoding):
        self.repeated_reports()
        self.apply_queue("seal", handoff_ref="evidence/handoff")
        source = self.queue_state()
        path = self.store.path / heartbeat.QUEUE
        raw = path.read_bytes()
        self.assertIn(expected_encoding, raw)
        successor = heartbeat.Store(self.home, str(self.root), "successor",
                                    clock=self.clock.read, sleep=self.clock.sleep)
        generation = successor.start("absent", "absent")["generation"]
        request = successor.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        payload = {"source_session": "session", "source_revision": source["revision"],
                   "source_sha256": hashlib.sha256(heartbeat.ready_queue.encoded(source)).hexdigest(),
                   "ownership_ref": "evidence/canonical-transfer"}
        with request.open("x") as stream:
            request.chmod(0o600)
            json.dump({"request_id": uuid.uuid4().hex, "operation": "adopt", "payload": payload}, stream)
        with self.assertRaises(ValueError):
            successor.queue_apply(generation, 0, str(request))
        self.assertFalse((successor.path / heartbeat.QUEUE).exists())
        payload["source_sha256"] = hashlib.sha256(raw).hexdigest()
        request.write_text(json.dumps({"request_id": uuid.uuid4().hex, "operation": "adopt", "payload": payload}))
        successor.queue_apply(generation, 0, str(request))
        with successor.directory() as directory:
            adopted = successor.read(directory, heartbeat.QUEUE, limit=heartbeat.ready_queue.MAX_BYTES)
        self.assertEqual(adopted["receipts"][:-1], source["receipts"])
        self.assertEqual(adopted["tasks"], source["tasks"])
        self.assertEqual(adopted["lineage"]["source_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(path.read_bytes(), raw)
        self.assertFalse(successor.queue_status()["admission_ready"])

    def coordination_event(self):
        # Simulate the existing async periodic waiter without advancing time.
        with self.store.directory() as directory, self.store.lock(directory, heartbeat.TIMER_LOCK) as acquired:
            self.assertTrue(acquired)
            return self.emit()

    def test_coordination_deduplicates_changes_and_new_debt_after_resolution(self):
        self.initialize()
        before, queue_before = self.read(), self.queue_state()
        self.assertEqual(len(self.coordination_event()), 1)
        self.assertEqual(self.coordination_event(), [])
        self.reconcile()  # A journal revision alone is not new debt.
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)
        self.assertEqual(self.queue_state()["tasks"], queue_before["tasks"])
        self.apply_queue("replan", task_id="task-0", reason_ref="evidence/hold",
                         spec=task_spec("task-0", hold="input"))
        notice = self.coordination_event()[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("unblock: 1", notice)
        self.assertIn("revisit-blocker task:task-0", notice)
        self.assertEqual(self.coordination_event(), [])
        self.reconcile()
        self.assertEqual(self.coordination_event(), [])
        self.apply_queue("replan", task_id="task-0", reason_ref="evidence/ready", spec=task_spec("task-0"))
        self.assertEqual(len(self.coordination_event()), 1)
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)

    def test_lead_blocker_preparation_notice_preserves_queue_and_reporting_clock(self):
        self.initialize(count=0)
        opened = self.request_file("open-cycle", trigger="result", heartbeat_token=None,
                                   backlog_ref="plan/backlog", backlog_sha256="c" * 64,
                                   eligible_areas=["publication"], unit_catalog=[])
        self.store.queue_apply(self.generation, self.store.queue_status()["revision"], str(opened))
        self.reconcile()
        common = {"owner": "lead", "next_action_ref": "plan/prepare-publication",
                  "revisit_ref": "event/result", "evidence_ref": "evidence/verified",
                  "evidence_sha256": "a" * 64}
        self.apply_queue("close-cycle", cycle_id=json.loads(opened.read_bytes())["request_id"],
                         report_ref="evidence/report", report_sha256="d" * 64,
                         actions=[{"id": "refill", "cause": "orchestration_failure", **common},
                                  {"id": "plan:publication", "cause": "dependency", **common}],
                         resolved=[], units=[])
        before, queue_before = self.read(), self.queue_state()
        notice = self.coordination_event()[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("prepare-unblock-plan publication", notice)
        self.assertIn("revisit-blocker plan:publication", notice)
        self.assertIn("The lead still owns publication, acceptance and hold removal", notice)
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)
        self.assertEqual(self.queue_state(), queue_before)

    def test_never_started_retirement_persists_null_output_and_replays_without_dispatch(self):
        self.initialize()
        self.apply_queue("replan", task_id="task-0", reason_ref="evidence/hold",
                         spec=task_spec("task-0", hold="input"))
        before = self.read()
        request = self.request_file("retire", task_id="task-0", evidence_ref="evidence/obsolete",
                                    evidence_sha256="7" * 64)
        revision = self.store.queue_status()["revision"]
        result = self.store.queue_apply(self.generation, revision, request)
        path = self.store.path / heartbeat.QUEUE
        raw = path.read_bytes()
        task = self.queue_state()["tasks"]["task-0"]
        self.assertEqual(task["state"], "retired")
        self.assertEqual(task["attempts"], [])
        self.assertIsNone(task["result"]["output_sha256"])
        replay = self.store.queue_apply(self.generation, revision, request)
        self.assertEqual(replay, {**result, "replayed": True, "dispatch_allowed": False})
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.read(), before)
        self.assertEqual(self.coordination_event(), [])

    def test_planning_retirement_notice_and_store_preserve_history_and_report_timer(self):
        from test_orchestration_cycle import OrchestrationTests

        self.initialize(count=0)
        fixture = OrchestrationTests()
        fixture.setUp()
        fixture.historical_proposed_planner()
        # An inert historical private fixture, not an operation on live state.
        retained = copy.deepcopy(fixture.state)
        retained.update(identity=self.store.identity, epoch=self.read()["epoch"], generation=self.generation)
        with self.store.directory() as directory:
            self.store.write(directory, heartbeat.QUEUE, retained)
        self.clock.now = fixture.now + 1
        self.reconcile()
        before, queue_before = self.read(), self.queue_state()
        notice = self.coordination_event()[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("review-retirement planner", notice)
        self.assertNotIn("submit-plan planner", notice)
        self.assertIn("not retirement authority", notice)
        self.assertIn("never fabricate assignment, submission or acceptance history", notice)
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)
        self.assertEqual(self.queue_state(), queue_before)
        request = self.request_file("retire", task_id="planner", evidence_ref="evidence/superseded",
                                    evidence_sha256="7" * 64)
        revision = queue_before["revision"]
        result = self.store.queue_apply(self.generation, revision, request)
        retired = self.queue_state()
        self.assertEqual(retired["receipts"][:-1], queue_before["receipts"])
        self.assertEqual(retired["tasks"]["planner"]["attempts"], queue_before["tasks"]["planner"]["attempts"])
        self.assertEqual(retired["tasks"]["planner"]["result"]["output_sha256"],
                         queue_before["tasks"]["planner"]["result"]["evidence_sha256"])
        self.assertEqual(self.store.queue_apply(self.generation, revision, request),
                         {**result, "replayed": True, "dispatch_allowed": False})
        self.assertEqual(self.queue_state(), retired)
        self.assertEqual(self.read(), before)

    def test_coordination_returns_without_waiting_even_when_timer_is_free(self):
        self.initialize()
        before = self.read()
        with patch.object(self.store, "sleep", side_effect=AssertionError("advisory entered timer wait")):
            self.assertEqual(len(self.emit()), 1)
        self.assertEqual(self.read(), before)
        # An unchanged advisory falls back to the ordinary reporting timer.
        self.assertIn("eight-field progress report", self.emit()[0]["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.read()["ticks"], 1)

    def test_coordination_pending_report_suppresses_notice_without_retiming(self):
        self.initialize()
        self.clock.now = self.read()["next_due"]
        self.emit()
        before = self.read()
        self.reconcile()
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)

    def test_coordination_stale_observations_request_reconciliation_only(self):
        self.initialize()
        self.clock.now += 61
        before = self.read()
        output = self.coordination_event()[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("reconcile: 1; settle: 0; decide: 0; dispatch: 0; plan: 0", output)
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read(), before)

    def test_coordination_unsafe_record_never_blocks_due_reporting(self):
        self.initialize()
        target = self.store.path / heartbeat.ADVISORY
        outside = self.base / "outside"
        outside.write_text("private-prompt")
        outside.chmod(0o600)
        for kind in ("malformed", "foreign", "symlink", "hardlink", "mode", "oversized", "fifo"):
            with self.subTest(kind=kind):
                if target.exists() or target.is_symlink():
                    target.unlink()
                if kind == "symlink":
                    target.symlink_to(outside)
                elif kind == "hardlink":
                    os.link(outside, target)
                elif kind == "fifo":
                    os.mkfifo(target, 0o600)
                else:
                    target.write_text("private-prompt" if kind != "oversized" else "x" * (heartbeat.LIMIT + 1))
                    target.chmod(0o644 if kind == "mode" else 0o600)
                    if kind == "foreign":
                        target.write_text(json.dumps({"version": 1, "identity": {"root": "foreign", "session_id": "foreign"},
                                                      "epoch": "1" * 32, "generation": "2" * 32, "fingerprint": "a" * 64}))
                self.assertEqual(self.coordination_event(), [])
                self.clock.now = self.read()["next_due"]
                output = self.emit()[0]["hookSpecificOutput"]["additionalContext"]
                self.assertIn("eight-field progress report", output)
                self.assertNotIn("private-prompt", output)
                with self.store.directory() as directory:
                    value = self.read()
                    value["pending_token"] = None  # Isolate advisory custody cases in private fixture.
                    self.store.write(directory, heartbeat.STATE, value)
        self.assertEqual(outside.read_text(), "private-prompt")

    def test_coordination_revocation_during_publication_prevents_emission(self):
        self.initialize()
        original = self.store.write
        def revoke(directory, name, value, **options):
            original(directory, name, value, **options)
            if name == heartbeat.ADVISORY:
                self.store.invalidate()
        with patch.object(self.store, "write", side_effect=revoke):
            self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.store.status()["status"], "inactive")
        self.assertEqual(self.emit(), [])
        self.assertEqual(self.read()["ticks"], 0)

    def test_coordination_new_generation_does_not_inherit_dedup(self):
        self.initialize()
        self.assertEqual(len(self.coordination_event()), 1)
        status = self.store.status()
        self.store.invalidate()
        self.assertEqual(self.coordination_event(), [])
        self.generation = self.store.start(self.store.status()["epoch"], status["generation"])["generation"]
        self.assertEqual(len(self.coordination_event()), 1)  # Old observations require reconciliation.
        self.assertEqual(self.read()["ticks"], 0)

    def test_concurrent_coordination_observers_emit_once_and_join(self):
        self.initialize()
        with self.store.directory() as directory, self.store.lock(directory, heartbeat.TIMER_LOCK) as acquired:
            self.assertTrue(acquired)
            observers = [self.child(race_coordination, self.home, str(self.root), self.clock.now) for _ in range(3)]
            for _, connection in observers:
                self.assertEqual(connection.recv(), "ready")
                connection.send("observe")
            outputs = []
            for process, connection in observers:
                self.assertTrue(connection.poll(5))
                outputs.extend(connection.recv())
                process.join(5)
                self.assertEqual(process.exitcode, 0)
            self.assertEqual(len(outputs), 1)
        record = self.store.path / heartbeat.ADVISORY
        self.assertEqual(record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.read()["ticks"], 0)

    def test_coordination_busy_state_and_queue_are_neutral(self):
        self.initialize()
        for name in (heartbeat.STATE_LOCK, heartbeat.QUEUE_LOCK):
            with self.subTest(name=name), self.store.directory() as directory, self.store.lock(directory, name) as acquired:
                self.assertTrue(acquired)
                self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read()["ticks"], 0)

    def test_losing_queue_observer_leaves_state_lock_for_winner(self):
        self.initialize()
        lock = self.store.lock
        for phase in ("snapshot", "publication"):
            with self.subTest(phase=phase):
                snapshots = 0
                lost_queue = False

                @contextmanager
                def contend(directory, name, **options):
                    nonlocal snapshots, lost_queue
                    if name == heartbeat.QUEUE_LOCK:
                        snapshots += 1
                        if snapshots == (1 if phase == "snapshot" else 2):
                            with lock(directory, name) as winner:
                                self.assertTrue(winner)
                                with lock(directory, name, **options) as acquired:
                                    self.assertFalse(acquired)
                                    lost_queue = True
                                    yield acquired
                                return
                    if name == heartbeat.STATE_LOCK:
                        self.assertFalse(lost_queue, "loser can block the winning observer")
                    with lock(directory, name, **options) as acquired:
                        yield acquired

                with patch.object(self.store, "lock", contend):
                    self.assertEqual(self.coordination_event(), [])
                self.assertTrue(lost_queue)
                self.assertFalse((self.store.path / heartbeat.ADVISORY).exists())
        self.assertEqual(len(self.coordination_event()), 1)
        self.assertEqual(self.coordination_event(), [])
        self.assertEqual(self.read()["ticks"], 0)

    def test_coordination_derivation_allows_writer_and_discards_changed_snapshot(self):
        self.initialize()
        before = self.read()
        revision = self.queue_state()["revision"]
        request = self.request_file("put", **put_payload([task_spec("next-task")]))
        derive = heartbeat.ready_queue.coordination_status
        writes = []

        def interleave(value, **options):
            writes.append(self.store.queue_apply(self.generation, revision, request))
            return derive(value, **options)

        with patch.object(heartbeat.ready_queue, "coordination_status", interleave):
            self.assertEqual(self.coordination_event(), [])
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0]["revision"], revision + 1)
        self.assertEqual(self.queue_state()["revision"], revision + 1)
        self.assertFalse((self.store.path / heartbeat.ADVISORY).exists())
        self.assertEqual(self.read(), before)
        self.assertEqual(len(self.coordination_event()), 1)

    def test_coordination_derivation_allows_stop_and_suppresses_revoked_notice(self):
        self.initialize()
        derive = heartbeat.ready_queue.coordination_status
        stopped = []

        def interleave(value, **options):
            stopped.append(self.store.invalidate(self.generation))
            return derive(value, **options)

        with patch.object(heartbeat.ready_queue, "coordination_status", interleave):
            self.assertEqual(self.coordination_event(), [])
        self.assertEqual(len(stopped), 1)
        self.assertEqual(self.store.status()["status"], "inactive")
        self.assertFalse((self.store.path / heartbeat.ADVISORY).exists())

    def test_absent_queue_status_does_not_create_or_modify_files(self):
        self.assertEqual(self.store.queue_status()["revision"], 0)
        self.assertEqual(list(self.home.iterdir()), [])
        self.start()
        before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in self.store.path.iterdir()}
        self.assertEqual(self.store.queue_status()["revision"], 0)
        after = {path.name: (path.read_bytes(), path.stat().st_mtime_ns)
                 for path in self.store.path.iterdir()}
        self.assertEqual(after, before)

    def test_queue_summary_releases_snapshot_lock_before_derivation(self):
        self.initialize()
        revision = self.queue_state()["revision"]
        request = self.request_file("put", **put_payload([task_spec("next-task")]))
        summarize = heartbeat.ready_queue.summary
        writes = []

        def interleave(value, **options):
            writes.append(self.store.queue_apply(self.generation, revision, request))
            return summarize(value, **options)

        with patch.object(heartbeat.ready_queue, "summary", interleave):
            view = self.store.queue_status()
        self.assertEqual(len(writes), 1)
        self.assertEqual(writes[0]["revision"], revision + 1)
        self.assertEqual(view["revision"], revision)
        self.assertNotIn("next-task", view["ready_ids"])
        self.assertEqual(self.queue_state()["revision"], revision + 1)

    def test_queue_snapshot_still_refuses_an_active_writer_lock(self):
        self.initialize()
        before = self.queue_state()
        with self.store.directory() as directory, self.store.lock(directory, heartbeat.QUEUE_LOCK) as acquired:
            self.assertTrue(acquired)
            self.assertEqual(self.store.queue_status()["status"], "unavailable")
        self.assertEqual(self.queue_state(), before)

    @patch.object(heartbeat.ready_queue, "_COMPRESS_AT_BYTES", heartbeat.ready_queue.MAX_LOGICAL_BYTES)
    def test_larger_protected_queue_round_trips_without_changing_timer_limit(self):
        # Keep exercising the actual large-file reader independently of compression.
        self.initialize(count=0)
        timer = (self.store.path / heartbeat.STATE).read_bytes()
        tasks = [task_spec(f"wide-{i:03d}", read_keys=[f"contract:{j:02d}/" + "a" * 170 for j in range(32)])
                 for i in range(500)]
        self.apply_queue("put", **put_payload(tasks))
        before = self.queue_state()
        self.assertGreater((self.store.path / heartbeat.QUEUE).stat().st_size, 512 * 1024)
        self.assertEqual(len(before["tasks"]), 500)
        self.assertEqual(self.store.queue_status()["counts"]["ready_coding"], 500)
        self.apply_queue("claim", task_id="wide-000", worker_id=None)
        after = self.queue_state()
        self.assertEqual(after["receipts"][:len(before["receipts"])], before["receipts"])
        self.assertEqual((self.store.path / heartbeat.STATE).read_bytes(), timer)
        self.assertEqual(heartbeat.LIMIT, 16384)

    def test_queue_budget_does_not_relax_timer_file_limit(self):
        self.initialize(count=40)
        queue_path = self.store.path / heartbeat.QUEUE
        self.assertGreater(queue_path.stat().st_size, heartbeat.LIMIT)
        self.assertLess(queue_path.stat().st_size, heartbeat.ready_queue.MAX_BYTES)
        before = (self.store.path / heartbeat.STATE).read_bytes()
        with self.store.directory() as directory, self.assertRaises(ValueError):
            self.store.write(directory, heartbeat.STATE, {"oversized": "x" * heartbeat.LIMIT})
        self.assertEqual((self.store.path / heartbeat.STATE).read_bytes(), before)
        self.assertEqual(self.store.queue_status()["revision"], 3)

    def test_notice_distinguishes_serial_buffer_from_launch_batch_without_writes(self):
        self.initialize(count=0)
        self.apply_queue("put", **put_payload([
            task_spec(f"serial-{index:02d}", write_keys=["dispatch:serial"])
            for index in range(10)
        ]))
        self.reconcile()
        before = self.queue_state()
        with self.store.directory() as directory:
            _, notice = self.store._queue_notice(directory, self.read()["epoch"], self.generation)
        self.assertNotIn("/10", notice)
        self.assertIn("planned 10; prepared 10; dispatchable now 1", notice)
        self.assertIn("serial-00 [serial]", notice)
        self.assertIn("Task details truncated", notice)
        self.assertNotIn("docs/design.md", notice)
        self.assertEqual(self.queue_state(), before)

    def test_interrupted_preparation_can_seal_only_quiescent_review(self):
        self.initialize()
        self.apply_queue("prepare-delivery", inventory_sha256="a" * 64, planners=[])
        self.store.invalidate(self.generation)
        key = "d" * 64
        seal = dict(handoff_ref="milestone/" + key, drafts_sha256="b" * 64)
        with self.assertRaises(ValueError):
            self.store.check_delivery("b" * 64)
        self.reconcile()
        self.reconcile([{"id": "/root/reviewer", "state": "active"}])
        with self.assertRaises(ValueError):
            self.apply_queue("seal", **seal)
        self.reconcile([{"id": "/root/reviewer", "state": "quiescent"}])
        self.store.check_delivery("b" * 64)
        for invalid in (None, "bad"):
            with self.assertRaises(ValueError):
                self.store.check_delivery(invalid)
        with self.assertRaises(ValueError):
            self.apply_queue("claim", task_id="task-0", worker_id=None)
        with self.assertRaises(ValueError):
            self.apply_queue("seal", handoff_ref=seal["handoff_ref"])
        with self.assertRaises(ValueError):
            self.apply_queue("seal", **{**seal, "handoff_ref": "milestone/invalid"})
        self.apply_queue("seal", **seal)
        self.assertEqual(self.store.status()["status"], "inactive")
        self.store.milestone_snapshot(key, drafts_sha256="b" * 64)

    def test_changed_frozen_review_cannot_release_another_archive(self):
        self.initialize()
        self.apply_queue("prepare-delivery", inventory_sha256="a" * 64, planners=[])
        self.apply_queue("freeze-delivery", drafts_sha256="b" * 64)
        self.store.check_delivery("b" * 64)
        self.apply_queue("refresh-delivery", previous_sha256="b" * 64, drafts_sha256="c" * 64,
                         evidence_ref="review/drift", evidence_sha256="e" * 64)
        key = "d" * 64
        self.apply_queue("seal", handoff_ref="milestone/" + key)
        self.store.invalidate(self.generation)
        with self.assertRaises(ValueError):
            self.store.milestone_snapshot(key, drafts_sha256="b" * 64)
        with self.assertRaises(ValueError):
            self.store.milestone_snapshot(key)
        self.store.milestone_snapshot(key, drafts_sha256="c" * 64)

    def test_delivery_suppresses_refill_and_binds_manifest(self):
        self.initialize(count=1)
        self.apply_queue("prepare-delivery", inventory_sha256="a" * 64, planners=[])
        with self.assertRaises(ValueError):
            self.store.check_delivery(None)
        self.reconcile()
        self.apply_queue("freeze-delivery", drafts_sha256="b" * 64)
        self.store.check_delivery("b" * 64)
        with self.assertRaises(ValueError):
            self.store.check_delivery("c" * 64)
        outputs = []
        with self.store.directory() as directory:
            self.assertFalse(self.store._coordination_notice(directory, self.read()["epoch"],
                                                            self.generation, outputs.append))
        self.assertFalse(outputs)
        self.clock.now = self.read()["next_due"]
        self.store.wait_once(outputs.append)
        notice = outputs[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("DELIVERING", notice)
        self.assertNotIn(heartbeat.PROMPT, notice)
        self.assertIsNone(self.read()["pending_token"])
        self.assertNotIn("token:", notice)
        self.clock.now = self.read()["next_due"]
        self.store.wait_once(outputs.append)
        self.assertEqual(len(outputs), 2)
        self.assertIsNone(self.read()["pending_token"])
        self.assertEqual(self.read()["reviews"], 0)

    def test_busy_delivery_notice_preserves_preparation_token(self):
        self.initialize()
        self.clock.now = self.read()["next_due"]
        self.emit()
        prior = self.read()
        self.assertIsNotNone(prior["pending_token"])
        self.apply_queue("prepare-delivery", inventory_sha256="a" * 64, planners=[])
        process, connection = self.child(hold_lock, self.store, heartbeat.QUEUE_LOCK)
        self.assertTrue(connection.recv())
        try:
            self.clock.now = prior["next_due"]
            outputs = []
            self.store.wait_once(outputs.append)
            notice = outputs[0]["hookSpecificOutput"]["additionalContext"]
            self.assertIn("PREPARING_DELIVERY", notice)
            self.assertNotIn("token:", notice)
            self.assertEqual(self.read()["pending_token"], prior["pending_token"])
            self.assertEqual(self.read()["ticks"], prior["ticks"])
        finally:
            connection.send("release")
            process.join(5)

    def test_stale_notice_never_reports_an_empty_ready_buffer(self):
        self.initialize(count=10)
        self.clock.now += heartbeat.ready_queue.FRESH_SECONDS + 1
        with self.store.directory() as directory:
            _, notice = self.store._queue_notice(directory, self.read()["epoch"], self.generation)
        self.assertIn("readiness unknown", notice)
        self.assertNotIn("/10", notice)
        self.assertNotIn("prepared 0", notice)

    def test_empty_notice_does_not_infer_idle_workers_or_surface_a_ratio(self):
        self.initialize(count=0)
        with self.store.directory() as directory:
            _, notice = self.store._queue_notice(directory, self.read()["epoch"], self.generation)
        self.assertNotIn("/10", notice)
        self.assertNotIn("starved", notice)
        self.assertIn("planned 0; prepared 0; dispatchable now 0", notice)
        self.assertIn("No queued tasks", notice)

    def test_notice_preserves_unknown_for_unobserved_bound_worker(self):
        self.initialize(count=2)
        claim = self.apply_queue("claim", task_id="task-0", worker_id=None)
        self.apply_queue("bind", task_id="task-0", token=claim["token"], worker_id="new-worker")
        self.reconcile([])
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        with self.store.directory() as directory:
            _, notice = self.store._queue_notice(directory, self.read()["epoch"], self.generation)
        for field in ("total unknown active/2 charged/21", "open handles 1", "charged slots 2"):
            self.assertIn(field, notice)
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_notice_distinguishes_pools_active_workers_and_charged_native_slots(self):
        self.initialize(count=1)
        self.apply_queue("put", **put_payload([task_spec("plan", kind="planning")]))
        self.assign_planners(["plan"])
        self.apply_queue("claim", task_id="plan", worker_id=None)
        claim = self.apply_queue("claim", task_id="task-0", worker_id=None)
        self.apply_queue("bind", task_id="task-0", token=claim["token"], worker_id="worker")
        self.reconcile([{"id": "worker", "state": "active"}], limit_total=17)
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        with self.store.directory() as directory:
            _, notice = self.store._queue_notice(directory, self.read()["epoch"], self.generation)
        for field in ("planning 0 active/1 charged/4", "implementation 1 active/1 charged/16",
                      "lead 1", "total 2 active/3 charged/21", "native ceiling 17",
                      "open handles 2", "charged slots 3"):
            with self.subTest(field=field):
                self.assertIn(field, notice)
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_missing_native_capacity_denies_claim_but_preserves_due_obligation(self):
        self.generation = self.start()["generation"]
        self.apply_queue("put", **put_payload([task_spec("task")]))
        self.reconcile(native=False)
        self.assertEqual(self.store.queue_status()["counts"]["ready_coding"], 1)
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        with self.assertRaises(ValueError):
            self.apply_queue("claim", task_id="task", worker_id=None)
        self.clock.now = self.read()["next_due"]
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        self.assertIn("eight-field progress report", outputs[0]["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.read()["next_due"], self.clock.now + 600)
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def assert_last_slot_race(self, held_kinds, contender_kind, *, limit_total=21, worker_id=None):
        self.initialize(count=0)
        self.apply_queue("put", **put_payload([
            *(task_spec(f"held-{index}", kind=kind) for index, kind in enumerate(held_kinds)),
            task_spec("task-0", kind=contender_kind), task_spec("task-1", kind=contender_kind),
        ]))
        workers = [{"id": worker_id, "state": "quiescent"}] if worker_id else []
        self.reconcile(workers, limit_total=limit_total)
        planners = [f"held-{index}" for index, kind in enumerate(held_kinds) if kind == "planning"]
        if contender_kind == "planning":
            planners.extend(["task-0", "task-1"])
        if planners:
            self.assign_planners(planners)
        for index in range(len(held_kinds)):
            self.apply_queue("claim", task_id=f"held-{index}", worker_id=None)
        revision = self.store.queue_status()["revision"]
        first, one = self.child(race_queue_claim, self.home, str(self.root), self.generation,
                                revision, "task-0", self.clock.now, worker_id)
        second, two = self.child(race_queue_claim, self.home, str(self.root), self.generation,
                                 revision, "task-1", self.clock.now, worker_id)
        self.assertEqual((one.recv(), two.recv()), ("ready", "ready"))
        one.send("go")
        two.send("go")
        self.assertTrue(one.poll(5) and two.poll(5), "claim contenders did not settle")
        self.assertEqual(sorted((one.recv(), two.recv())), ["refused", "reserved"])
        first.join(5)
        second.join(5)
        self.assertEqual(first.exitcode, 0)
        self.assertEqual(second.exitcode, 0)
        self.assertEqual(self.store.queue_status()["capacity_used"], len(held_kinds) + 1)
        pending = [identifier for identifier, task in self.queue_state()["tasks"].items()
                   if task["state"] == "queued"]
        self.assertEqual(len(pending), 1)
        with self.assertRaises(ValueError):
            self.apply_queue("claim", worker_id=worker_id, task_id=pending[0])

    def test_two_processes_compete_for_the_fourth_planning_slot(self):
        self.assert_last_slot_race(["planning"] * 3, "planning")
        self.assertEqual(self.store.queue_status()["pools"]["planning"]["charged"], 4)

    def test_two_processes_compete_for_the_sixteenth_implementation_slot(self):
        self.assert_last_slot_race(["coding"] * 14 + ["review"], "review")
        self.assertEqual(self.store.queue_status()["pools"]["implementation"]["charged"], 16)

    def test_two_processes_compete_for_the_twentieth_managed_slot(self):
        self.assert_last_slot_race(["coding"] * 16 + ["planning"] * 3, "planning")
        self.assertEqual(self.store.queue_status()["total_charged"], 21)

    def test_two_processes_compete_for_the_last_observed_native_slot(self):
        self.assert_last_slot_race([], "coding", limit_total=2)
        self.assertEqual(self.store.queue_status()["native_capacity"]["charged"], 2)

    def test_two_processes_cannot_reserve_the_same_reusable_handle(self):
        self.assert_last_slot_race([], "coding", limit_total=2, worker_id="managed-idle")
        self.assertEqual(self.store.queue_status()["native_capacity"]["charged"], 2)
        task = next(task for task in self.queue_state()["tasks"].values() if task["state"] == "reserved")
        self.assertIsNone(task["attempts"][-1]["worker_id"])

    def test_revoked_queue_publication_retains_attempt_without_dispatch_authority(self):
        self.initialize()
        original = self.store.write

        def revoke(directory, name, value, **options):
            original(directory, name, value, **options)
            if name == heartbeat.QUEUE:
                self.store.invalidate()

        with patch.object(self.store, "write", side_effect=revoke), self.assertRaises(ValueError):
            self.apply_queue("claim", worker_id=None, task_id="task-0")
        retained = copy.deepcopy(self.queue_state()["tasks"]["task-0"])
        self.assertEqual(len(retained["attempts"]), 1)
        self.assertEqual(self.store.status()["status"], "inactive")
        old = self.store.status()
        self.generation = self.store.start(old["epoch"], old["generation"])["generation"]
        self.assertFalse(self.store.queue_status()["admission_ready"])
        self.reconcile()
        retained["state"] = "unknown"
        retained["attempts"][-1]["state"] = "unknown"
        retained["attempts"][-1]["quiescence_floor"] = {
            "epoch": self.store.status()["epoch"], "generation": self.generation,
            "after": self.clock.now,
        }
        self.assertEqual(self.queue_state()["tasks"]["task-0"], retained)
        self.assertEqual(self.store.queue_status()["capacity_used"], 1)

    def test_request_file_boundary_rejects_aliases_unsafe_modes_and_duplicate_keys(self):
        self.initialize()
        request = self.request_file("claim", worker_id=None, task_id="task-0")
        revision = self.store.queue_status()["revision"]
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        original = request.read_bytes()

        def refuse(path):
            with self.assertRaises((ValueError, OSError)):
                self.store.queue_apply(self.generation, revision, str(path))
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

        outside = self.base / request.name
        outside.write_bytes(original)
        outside.chmod(0o600)
        refuse(outside)
        refuse(request.parent / ".." / request.parent.name / request.name)
        wrong_name = request.with_name("queue-request.json")
        wrong_name.write_bytes(original)
        wrong_name.chmod(0o600)
        refuse(wrong_name)
        request.chmod(0o644)
        refuse(request)
        request.chmod(0o600)
        request.write_bytes(b"x" * (heartbeat.ready_queue.MAX_BYTES + 1))
        refuse(request)
        request.write_text('{"request_id":"' + "a" * 32 + '","request_id":"' + "b" * 32 + '"}')
        refuse(request)
        request.unlink()
        request.symlink_to(outside)
        refuse(request)
        request.unlink()
        os.link(outside, request)
        refuse(request)

    def test_busy_queue_does_not_suppress_due_reminder_or_change_cadence(self):
        self.initialize()
        process, connection = self.child(hold_lock, self.store, heartbeat.QUEUE_LOCK)
        self.assertTrue(connection.recv())
        try:
            outputs = self.emit()
            self.assertEqual(len(outputs), 1)
            context = outputs[0]["hookSpecificOutput"]["additionalContext"]
            self.assertIn("unavailable", context.lower())
            self.assertIn("eight-field progress report", context)
            self.assertEqual(self.read()["next_due"], self.clock.now + 600)
        finally:
            connection.send("release")
            process.join(5)

    def test_malformed_queue_does_not_suppress_the_progress_obligation(self):
        self.initialize()
        target = self.store.path / heartbeat.QUEUE
        target.write_text('{"version":true}')
        before = target.read_bytes()
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        context = outputs[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("unavailable", context.lower())
        self.assertIn("eight-field progress report", context)
        self.assertEqual(target.read_bytes(), before)

        self.assertEqual(self.store.queue_status()["status"], "unavailable")

    def test_oversized_numeric_clock_does_not_suppress_the_progress_obligation(self):
        self.initialize()
        target = self.store.path / heartbeat.QUEUE
        value = self.queue_state()
        value["roster"]["observed_at"] = 10**400
        target.write_text(json.dumps(value))
        before = target.read_bytes()
        outputs = self.emit()
        self.assertEqual(len(outputs), 1)
        context = outputs[0]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("unavailable", context.lower())
        self.assertIn("eight-field progress report", context)
        self.assertEqual(target.read_bytes(), before)

    def test_stale_revision_and_foreign_generation_preserve_queue(self):
        self.initialize()
        request = self.request_file("claim", worker_id=None, task_id="task-0")
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        for generation, revision in (("f" * 32, 2), (self.generation, 1)):
            with self.subTest(generation=generation, revision=revision), self.assertRaises(ValueError):
                self.store.queue_apply(generation, revision, str(request))
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_inactive_cleanup_can_reconcile_settle_seal_and_transfer_without_new_work(self):
        self.initialize(count=2)
        claim = self.apply_queue("claim", worker_id=None, task_id="task-0")
        self.apply_queue("bind", task_id="task-0", token=claim["token"], worker_id="/root/worker")
        self.store.invalidate(self.generation)
        self.assertEqual(self.store.status()["status"], "inactive")
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        for operation, payload in (
            ("claim", {"task_id": "task-1", "worker_id": None}),
            ("put", put_payload([task_spec("additional")])),
            ("retry", {"task_id": "task-0", "reason_ref": "evidence/retry"}),
            ("replan", {"task_id": "task-0", "reason_ref": "evidence/replan", "spec": task_spec("task-0")}),
            ("accept", {"task_id": "task-0", "base_id": BASE,
                        "evidence_ref": "evidence/accept", "evidence_sha256": "a" * 64}),
            ("adopt", {"source_session": "other", "source_revision": 1,
                       "source_sha256": "a" * 64, "ownership_ref": "evidence/transfer"}),
            ("observe-native-capacity", {
                "roster_observation_id": self.queue_state()["roster"]["observation_id"],
                "observed_at": self.clock.now, "complete": True, "limit_total": 21,
                "lead_id": "lead", "open_ids": ["lead", "/root/worker"],
                "evidence_ref": "evidence/inactive", "evidence_sha256": "a" * 64,
            }),
        ):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                self.apply_queue(operation, **payload)
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.clock.now += 1
        self.reconcile([{"id": "/root/worker", "state": "unknown"}])
        self.clock.now += 1
        self.reconcile([{"id": "/root/worker", "state": "quiescent"}])
        self.apply_queue("settle", task_id="task-0", token=claim["token"], outcome="proposed",
                         evidence_ref="evidence/result", evidence_sha256="a" * 64,
                         quiescence_ref="evidence/joined-all-jobs", unlaunched=False)
        self.apply_queue("seal", handoff_ref="evidence/canonical-handoff")
        self.assertEqual(self.store.status()["status"], "inactive")
        source_bytes = (self.store.path / heartbeat.QUEUE).read_bytes()
        source = self.queue_state()
        successor = heartbeat.Store(self.home, str(self.root), "successor",
                                    clock=self.clock.read, sleep=self.clock.sleep)
        generation = successor.start("absent", "absent")["generation"]
        path = successor.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        with path.open("x") as stream:
            path.chmod(0o600)
            json.dump({"request_id": uuid.uuid4().hex, "operation": "adopt", "payload": {
                "source_session": "session", "source_revision": source["revision"],
                "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
                "ownership_ref": "evidence/canonical-transfer",
            }}, stream)
        successor.queue_apply(generation, 0, str(path))
        with successor.directory() as directory:
            adopted = successor.read(directory, heartbeat.QUEUE, limit=heartbeat.ready_queue.MAX_BYTES)
        self.assertEqual(adopted["tasks"], source["tasks"])
        self.assertFalse(successor.queue_status()["admission_ready"])
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), source_bytes)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_relocated_generation_can_seal_only_after_new_quiescence(self):
        self.initialize()
        self.store.invalidate(self.generation)
        # Already reconciled against the revoked epoch before moving.
        self.reconcile()
        self.reconcile()
        original = self.store
        target = heartbeat.Store(self.home, str(self.base / "sibling"), "session", clock=self.clock.read)
        with original.relocate_paused(target, "a" * 64, prepared=False, bound=False, prepare=lambda _: None):
            pass
        self.store = target
        self.assertEqual(self.store.status()["recovery_generation"], self.generation)
        self.assertEqual(self.store.status()["generation"], "absent")
        before = self.queue_state()
        for operation, payload in (("seal", {"handoff_ref": "handoff/owner"}),
                                   ("claim", {"task_id": "task-0", "worker_id": None})):
            with self.assertRaises(ValueError):
                self.apply_queue(operation, **payload)
        self.assertEqual(self.queue_state(), before)
        self.reconcile()
        with self.assertRaises(ValueError):
            self.apply_queue("seal", handoff_ref="handoff/owner")
        self.reconcile()
        self.apply_queue("seal", handoff_ref="handoff/owner")
        self.assertEqual(self.store.status()["status"], "inactive")
        self.assertEqual(self.queue_state()["tasks"], before["tasks"])
        with self.assertRaises(ValueError):
            original.status()
        sealed = self.queue_state()
        checksum = hashlib.sha256((target.path / heartbeat.QUEUE).read_bytes()).hexdigest()
        self.store = heartbeat.Store(self.home, target.identity["root"], "successor", clock=self.clock.read)
        self.generation = self.store.start("absent", "absent")["generation"]
        self.apply_queue("adopt", source_session="session", source_revision=sealed["revision"],
                         source_sha256=checksum, ownership_ref="handoff/receiver")
        self.assertEqual(self.queue_state()["tasks"], sealed["tasks"])
        self.assertEqual(self.queue_state()["revision"], sealed["revision"] + 1)
        self.assertFalse(self.store.queue_status()["admission_ready"])
        self.assertEqual(target.status()["status"], "inactive")

    def test_inactive_exact_receipt_replay_recovers_no_dispatch_authority(self):
        self.initialize(count=2)
        request = self.request_file("claim", worker_id=None, task_id="task-0")
        revision = self.store.queue_status()["revision"]
        claim = self.store.queue_apply(self.generation, revision, str(request))
        self.store.invalidate(self.generation)
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        replay = self.store.queue_apply(self.generation, revision, str(request))
        self.assertEqual(replay["token"], claim["token"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.assertEqual(self.store.status()["status"], "inactive")
        with self.assertRaises(ValueError):
            self.apply_queue("claim", worker_id=None, task_id="task-1")
        changed = json.loads(request.read_text())
        changed["payload"]["task_id"] = "task-1"
        request.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):
            self.store.queue_apply(self.generation, revision, str(request))
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_inactive_seal_needs_post_recovery_quiescence_even_without_attempts(self):
        self.initialize()
        before_stop_observation = self.clock.now
        self.store.invalidate(self.generation)
        self.clock.now += 1
        with self.assertRaises(ValueError):
            self.apply_queue("seal", handoff_ref="evidence/old-observation")
        try:
            self.apply_queue("reconcile", observation_id=uuid.uuid4().hex,
                             observed_at=before_stop_observation, complete=True, base_id=BASE,
                             resources_ready=True, workers=[])
        except ValueError:
            pass
        with self.assertRaises(ValueError):
            self.apply_queue("seal", handoff_ref="evidence/relabeled-observation")
        self.clock.now += 1
        self.reconcile()
        self.clock.now += 1
        self.reconcile()
        self.apply_queue("seal", handoff_ref="evidence/post-recovery-quiescence")
        self.assertEqual(self.store.status()["status"], "inactive")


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

    def test_predeadline_coordination_notice_completes_with_held_timer(self):
        # The real hook process must finish for native async delivery. The held
        # periodic waiter and a future deadline must not hide stale queue debt.
        self.store = heartbeat.Store(self.home, str(self.root), "session")
        generation = self.store.start("absent", "absent")["generation"]
        request = self.store.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        request.write_text(json.dumps({"request_id": uuid.uuid4().hex, "operation": "put",
                                       "payload": put_payload([task_spec("code")])}))
        request.chmod(0o600)
        self.store.queue_apply(generation, 0, request)
        before = self.read()
        queue_before = (self.store.path / heartbeat.QUEUE).read_bytes()
        process, connection = self.child(hold_lock, self.store, heartbeat.TIMER_LOCK)
        self.assertTrue(connection.recv())
        try:
            # Servicing this owner's queue must not emit a full advisory for
            # every intermediate receipt or consume its deduplication record.
            command = " ".join([sys.executable, "-B", str(self.entry), "--origin-root", str(self.root),
                                "--session-id", "session", "queue-apply", "--generation", generation,
                                "--expected-revision", "1", "--request-file", str(request)])
            servicing = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": command})
            self.assertEqual(servicing.stdout, "")
            self.assertFalse((self.store.path / heartbeat.ADVISORY).exists())
            result = self.hook("PostToolUse")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout, "pre-deadline coordination notice is missing")
            context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Implement coordination review due", context)
            self.assertIn("reconcile", context.lower())
            self.assertEqual(self.read(), before)
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), queue_before)
            self.assertEqual(self.hook("PostToolUse").stdout, "")
            advisory = (self.store.path / heartbeat.ADVISORY).read_bytes()
            for fields in ({"agent_id": "worker"}, {"role": "reviewer"}, {"session_id": "foreign"}):
                self.assertEqual(self.hook("PostToolUse", **fields).stdout, "")
            self.assertEqual((self.store.path / heartbeat.ADVISORY).read_bytes(), advisory)
        finally:
            connection.send("release")
            process.join(5)

    def test_real_bootstrap_and_cli_state(self):
        result = self.cli("status")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "inactive")
        self.assertFalse((self.home / "task-state").exists())
        result = self.cli("start", "--expected-epoch", "absent", "--expected-generation", "absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        generation = json.loads(result.stdout)["generation"]
        status = self.cli("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["interval_seconds"], 1800)
        self.assertEqual(self.cli("stop", "--generation", generation, "--reason", "user-stop").returncode, 0)

    def test_installed_queue_cli_preserves_closed_options_and_readonly_status(self):
        status = self.cli("queue-status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["revision"], 0)
        self.assertFalse((self.home / "task-state").exists())
        start = self.cli("start", "--expected-epoch", "absent", "--expected-generation", "absent")
        self.assertEqual(start.returncode, 0, start.stderr)
        generation = json.loads(start.stdout)["generation"]
        path = self.store.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        with path.open("x") as stream:
            path.chmod(0o600)
            json.dump({"request_id": uuid.uuid4().hex, "operation": "put",
                       "payload": put_payload([task_spec("queued")])}, stream)
        common = ("queue-apply", "--generation", generation, "--request-file", str(path))
        for revision in ("-1", "01", "+1", "1.0", "true", str(2**63)):
            with self.subTest(revision=revision):
                self.assertNotEqual(self.cli(*common, "--expected-revision", revision).returncode, 0)
        self.assertFalse((self.store.path / heartbeat.QUEUE).exists())
        for addition in (("--expected-revision", "0", "--expected-revision=0"),
                         ("--expected-revision", "0", "--request-file=" + str(path)),
                         ("--expected-revision", "0", "--token", "a" * 32)):
            with self.subTest(addition=addition):
                self.assertNotEqual(self.cli(*common, *addition).returncode, 0)
        applied = self.cli(*common, "--expected-revision", "0")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(json.loads(applied.stdout)["revision"], 1)
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        status = self.cli("queue-status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertEqual(json.loads(status.stdout)["revision"], 1)
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.assertNotEqual(self.cli("queue-status", "--generation", generation).returncode, 0)

    def test_installed_layout_cli_rejects_invalid_list_without_a_queue_receipt(self):
        start = self.cli("start", "--expected-epoch", "absent", "--expected-generation", "absent")
        self.assertEqual(start.returncode, 0, start.stderr)
        generation = json.loads(start.stdout)["generation"]
        path = self.store.path / ("implement-queue-request-" + uuid.uuid4().hex + ".json")
        with path.open("x") as stream:
            path.chmod(0o600)
            json.dump({"request_id": uuid.uuid4().hex, "operation": "put",
                       "payload": put_payload([task_spec("planner", kind="planning",
                                                        read_keys=["bare-resource"], write_keys=[])])}, stream)
        before = path.read_bytes()
        result = self.cli("queue-apply", "--generation", generation, "--expected-revision", "0",
                          "--request-file", str(path))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout), {"status": "rejected", "reason": "invalid_queue_list",
                                                    "dispatch_allowed": False})
        self.assertEqual(result.stderr, "")
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.store.path / heartbeat.QUEUE).exists())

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

    def test_oversized_timer_clock_is_neutral_in_a_native_hook_fixture(self):
        self.start()
        with self.store.directory() as directory:
            self.store.write(directory, heartbeat.STATE, {**self.read(), "started": 10**400})
        result = self.hook("PostToolUse")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_lifecycle_compact_preserves_but_resume_invalidates(self):
        self.store.start("absent", "absent")
        self.emit()
        before = self.read()
        result = self.hook("SessionStart", source="compact")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.read(), before)
        result = self.hook("SessionStart", source="resume")
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_interrupt_stop_end_never_change_shared_stop_decision(self):
        for event in ("Interrupt", "SessionEnd"):
            status = self.store.status()
            self.store.start(status["epoch"], status["generation"])
            self.assertEqual(self.store.status()["status"], "active")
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
        self.assertEqual(set(hooks), {"PostToolUse", "SessionStart", "Interrupt", "SessionEnd"})
        timer = hooks["PostToolUse"][0]["hooks"][0]
        self.assertEqual((timer["async"], timer["timeout"]), (True, 3660))
        for event in ("SessionStart", "Interrupt", "SessionEnd"):
            entry = hooks[event][0]["hooks"][0]
            self.assertEqual(entry["timeout"], 3)
            self.assertNotIn("async", entry)
        self.assertEqual(hooks["SessionStart"][0]["matcher"], "startup|resume")


if __name__ == "__main__":
    unittest.main()
