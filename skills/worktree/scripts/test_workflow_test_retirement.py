"""Real TEST archive concurrency; native identities and exits remain fixtures."""

from pathlib import Path
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_resources as resources
import workflow_revision_retirement as retirement
from workflow_state import read, write
from test_workflow_design_revision import fixture_replan_future
from test_workflow_execution import capacity_fixture
from test_workflow_test_revision import ConcurrentTestRevisionFixture


class TestRetirementConcurrencyTests(ConcurrentTestRevisionFixture):
    def replacement(self):
        prepared = self.prepare_revision()
        self.review(prepared)
        self.sealed = self.seal()
        original = self.fixture.plan.read_text()
        plan = self.fixture.plan.with_name("FEAT-001.plan.v2.md")
        plan.write_text(original.replace("Plan v1", "Plan v2") +
                        "### TASK-002" + original.split("### TASK-001", 1)[1])
        plan.with_suffix(".md.lock").write_text("locked\n")
        fixture_replan_future(self.run_dir, "FEAT-001", plan, 2)

    def dispatch_replacement(self):
        write(self.run_dir / "host-capacity.json", capacity_fixture(self.run_dir, 2))
        return engine.prepare_wave(self.run_dir, "FEAT-001", "WAVE-002")

    def archive(self):
        return self.run_dir / "execution/FEAT-001/retired-workers" / self.assignment["assignment_digest"]

    def peer_bytes(self):
        paths = list((self.run_dir / "execution/FEAT-002").rglob("*.json"))
        paths += list((self.run_dir / "resource-reservations").glob("FEAT-002-*.json"))
        paths += [self.peer_checkout / "README.md"]
        if (self.peer_checkout / "src/peer.py").exists():
            paths += [self.peer_checkout / "src/peer.py"]
        return {path: path.read_bytes() for path in paths}

    def test_assigned_then_running_peer_survives_archive_and_absent_checkout_replay(self):
        self.peer(start=False)
        self.shared_capacity()
        self.replacement()
        assigned = self.peer_bytes()
        reservations = self.peer_reservations()
        save = retirement._save_snapshot

        def cut(path, value):
            save(path, value)
            raise RuntimeError("fixture archive publication cut")

        with mock.patch.object(retirement, "_save_snapshot", side_effect=cut), \
                self.assertRaisesRegex(RuntimeError, "archive publication cut"):
            self.dispatch_replacement()
        self.assertEqual(self.peer_bytes(), assigned)
        self.assertEqual(self.peer_reservations(), reservations)
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        snapshot = (self.archive() / "snapshot.json").read_bytes()
        self.start_peer()
        lease = resources.acquire(self.run_dir.parents[2],
            engine.assignment_path(self.run_dir, "FEAT-002", "WAVE-001", "TASK-001"),
            "peer-test", self.peer_session)
        running = self.peer_bytes()
        lease_path = Path(lease["lease_path"])
        lease_bytes = lease_path.read_bytes()
        interop = engine._interop

        def release_cut(action, *args, **kwargs):
            if action == "archived worker release":
                raise RuntimeError("fixture archive release cut")
            return interop(action, *args, **kwargs)

        with mock.patch.object(engine, "_interop", side_effect=release_cut), \
                self.assertRaisesRegex(RuntimeError, "archive release cut"):
            self.dispatch_replacement()
        self.assertFalse(Path(self.assignment["worktree"]).exists())
        self.assertFalse(engine.local_branch_exists(self.project, self.assignment["branch"]))
        self.assertFalse((self.archive() / "retired.json").exists())
        self.assertEqual(self.peer_bytes(), running)
        self.assertEqual(self.peer_reservations(), reservations)
        self.assertEqual(lease_path.read_bytes(), lease_bytes)
        # Reappearing caller-created paths never count as exact archive replay.
        worker = Path(self.assignment["worktree"])
        worker.mkdir()
        with self.assertRaises(engine.ExecutionError):
            self.dispatch_replacement()
        worker.rmdir()
        fresh, = self.dispatch_replacement()
        self.assertEqual(fresh["base_head"], self.sealed["head"])
        self.assertFalse((Path(fresh["worktree"]) / "src/a.py").exists())
        self.assertEqual((self.archive() / "snapshot.json").read_bytes(), snapshot)
        self.assertTrue((self.archive() / "retired.json").is_file())
        self.assertEqual(self.peer_bytes(), running)
        self.assertEqual(self.peer_reservations(), reservations)
        self.assertEqual(lease_path.read_bytes(), lease_bytes)
        engine.heartbeat_task(self.run_dir, "FEAT-002", "WAVE-001", "TASK-001",
            self.peer_assignment["assignment_digest"], "implementing", self.peer_session,
            Path(self.peer_assignment["scope_cwd"]))

    def test_overlap_unknown_and_live_target_deny_before_archive_effects(self):
        # A future peer may legitimately claim the retired task's original
        # source path; that does not authorize concurrent physical retirement.
        lease = resources.acquire(self.run_dir.parents[2],
            engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
            "design-test", self.worker_session)
        lease_path = Path(lease["lease_path"])
        active_lease = read(lease_path)
        released_lease = resources.release(self.run_dir.parents[2],
            engine.assignment_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001"),
            "design-test", self.session, termination=self.termination)
        self.replacement()
        self.peer(claim="src/a.py")
        before = self.peer_bytes()
        def retire():
            retirement.retire_sealed_revision_workers(self.run_dir, "FEAT-001")
        target = engine.task_path(self.run_dir, "FEAT-001", "WAVE-001", "TASK-001")
        stopped = read(target)
        stray = engine.wave_path(self.run_dir, "FEAT-002", "WAVE-999")
        write(stray, {"active_task_ids": ["TASK-001"]})
        with self.assertRaisesRegex(engine.ExecutionError, "wave inventory differs") as denied:
            retire()
        self.assertEqual(denied.exception.code, "RECOVERY_REQUIRED")
        stray.unlink()
        write(target, {**stopped, "status": "running"})
        with self.assertRaisesRegex(engine.ExecutionError, "exact stopped assignment"):
            retire()
        write(target, stopped)
        write(lease_path, active_lease)
        with self.assertRaisesRegex(engine.ExecutionError, "release assignment runtime leases") as denied:
            retire()
        self.assertEqual(denied.exception.code, "RESOURCE_BUSY")
        write(lease_path, released_lease)
        shared = self.run_dir / "aggregation/operations/fixture.json"
        write(shared, {"status": "running", "target": {}})
        with self.assertRaisesRegex(engine.ExecutionError, "shared or ambiguous"):
            retire()
        shared.unlink()
        with self.assertRaisesRegex(engine.ExecutionError, "conflicts with an active or reserved peer"):
            retire()
        self.assertFalse(self.archive().exists())
        self.assertEqual(self.candidate.read_bytes(), self.candidate_bytes)
        self.assertEqual(self.peer_bytes(), before)


if __name__ == "__main__":
    unittest.main()
