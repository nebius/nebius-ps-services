"""Amendment crash cuts using disposable SQLite and real checked candidates."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from local_workflow import hosts, project, recovery, runner, workspace
from local_workflow.project_store import ProjectStore
from local_workflow.store import Store, StoreError


class AmendmentTests(unittest.TestCase):
    def test_runtime_only_preserves_failed_candidate_state_and_exhausted_budget(self):
        f = self.fixture(attempts=1)
        replacement = runner.pin_release(
            f["directory"] / "runtime-replacement",
            f["store"].get_run(f["run_id"])["plan"],
        )
        request = {
            **f["request"],
            "mode": "runtime_only",
            "upgrade_runtime": True,
            "replacement_release": replacement,
        }
        runner.write_json(f["request_path"], request)
        before_task = f["store"].get_task(f["run_id"], "task")
        before_item = f["project"].items()[0]
        before_run = f["store"].get_run(f["run_id"])
        result = recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(result["status"], "runtime_updated")
        self.assertEqual(f["store"].get_task(f["run_id"], "task"), before_task)
        self.assertEqual(f["project"].items()[0], before_item)
        self.assertEqual(f["project"].project()["state"], "blocked")
        after_run = f["store"].get_run(f["run_id"])
        self.assertEqual(after_run["state"], "blocked")
        self.assertEqual(after_run["plan"], before_run["plan"])
        self.assertEqual(
            after_run["metadata"], {**before_run["metadata"], "release": replacement}
        )
        self.assertEqual(recovery.apply(f["directory"], f["request_path"]), result)
        self.assertEqual(f["store"].reserve_ready(f["run_id"], 1), [])

    def test_runtime_only_rejects_scope_change_or_hold_release(self):
        f = self.fixture()
        for changes in (
            {"added_paths": ["new.txt"]},
            {"hold_resolution": {}},
            {"upgrade_runtime": False},
        ):
            request = {
                **f["request"],
                "mode": "runtime_only",
                "upgrade_runtime": True,
                **changes,
            }
            runner.write_json(f["request_path"], request)
            with self.assertRaisesRegex(recovery.RecoveryError, "Runtime-only"):
                recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(f["store"].get_task(f["run_id"], "task")["status"], "blocked")

    def test_runtime_only_interrupted_publication_replays_without_requeue(self):
        f = self.fixture()
        before = f["store"].get_task(f["run_id"], "task")
        replacement = runner.pin_release(
            f["directory"] / "reporter-runtime", f["store"].get_run(f["run_id"])["plan"]
        )
        request = {
            **f["request"],
            "mode": "runtime_only",
            "upgrade_runtime": True,
            "replacement_release": replacement,
        }
        runner.write_json(f["request_path"], request)
        with patch.object(
            ProjectStore,
            "finish_amendment",
            side_effect=InterruptedError("publication cut"),
        ):
            with self.assertRaises(InterruptedError):
                recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(f["project"].project()["state"], "blocked")
        self.assertTrue(f["project"].pending_amendments())
        self.assertEqual(f["store"].get_task(f["run_id"], "task"), before)
        result = recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(result["status"], "runtime_updated")
        self.assertEqual(f["project"].project()["state"], "blocked")
        self.assertEqual(f["store"].get_run(f["run_id"])["state"], "blocked")
        self.assertEqual(f["store"].get_task(f["run_id"], "task"), before)

    def fixture(self, *, rejected=False, attempts=3, sibling=False):
        temp = tempfile.TemporaryDirectory(prefix="local-amendment-")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        environment = patch.dict(
            os.environ, {"LOCAL_WORKFLOW_STATE_HOME": str(root / "shared")}
        )
        environment.start()
        self.addCleanup(environment.stop)
        source = root / "source"
        source.mkdir()
        (source / "unchanged.txt").write_text("original\n")
        plan = {
            "schema": "local-workflow/plan-v1",
            "profile": "implement",
            "objective": "Recover original candidate",
            "tasks": [
                {
                    "id": "task",
                    "goal": "Change candidate",
                    "write_paths": ["owned.txt"],
                    "checks": [[sys.executable, "-c", "pass"]],
                    "max_attempts": attempts,
                    "timeout_seconds": 30,
                }
            ],
            "checks": [[sys.executable, "-c", "pass"]],
        }
        if sibling:
            plan["tasks"].append(
                {**plan["tasks"][0], "id": "peer", "write_paths": ["peer.txt"]}
            )
        with patch.object(runner, "home", return_value=root / "runs"):
            admitted = project.admit(
                source,
                "codex",
                "implement",
                project.from_plan(plan),
                state_root=root / "registry",
            )
        directory = Path(admitted["project_dir"])
        config = runner.read_json(directory / "project.json")
        project_store = ProjectStore(config["database"], create=False)
        item = project_store.items()[0]
        created = runner.start(
            source,
            "codex",
            "implement",
            item["plan"],
            state_root=root / "runs",
            project_id=config["project_id"],
            admission_key=runner.digest(
                {"project": config["project_id"], "item": item["id"]}
            ),
        )
        run_dir = Path(created["run_dir"])
        project_store.bind_run(item["id"], run_dir)
        run_config = runner.read_json(run_dir / "run.json")
        store = Store(run_config["database"], create=False)
        run_id = created["run_id"]
        capture = runner.read_json(store.get_run(run_id)["metadata"]["capture_path"])
        task = store.reserve_ready(run_id, 1)[0]
        checkout = workspace.create_task(capture, "task", 1)
        (checkout / "owned.txt").write_text("retained candidate\n")
        if rejected:
            (checkout / "new.txt").write_text("authorized scope correction\n")
            workspace.close_task(capture, checkout, "task", observed_quiescent=True)
            candidate = None
        else:
            candidate = workspace.finish_task(
                capture, checkout, "task", task["write_paths"]
            )
        stage = run_dir / "attempts" / "task-1" / "check"
        runner.write_json(stage / "stage.json", {"kind": "check", "cwd": str(checkout)})
        result = hosts.run_command([sys.executable, "-c", "pass"], checkout, stage, 30)
        self.assertEqual(result["status"], "succeeded")
        store.record_launch(run_id, "task", 1, runner.read_json(stage / "launch.json"))
        store.complete_task(
            run_id,
            "task",
            1,
            "blocked",
            {"reason": "review blocked", "candidate": candidate, "quiescent": True},
        )
        peer_seed = None
        if sibling:
            peer = store.reserve_ready(run_id, 1)[0]
            peer_path = workspace.create_task(capture, "peer", 1)
            (peer_path / "peer.txt").write_text("peer retained\n")
            peer_candidate = workspace.finish_task(
                capture, peer_path, "peer", peer["write_paths"]
            )
            peer_stage = run_dir / "attempts" / "peer-1" / "check"
            runner.write_json(
                peer_stage / "stage.json", {"kind": "check", "cwd": str(peer_path)}
            )
            terminal = hosts.run_command(
                [sys.executable, "-c", "pass"], peer_path, peer_stage, 30
            )
            self.assertEqual(terminal["status"], "succeeded")
            store.record_launch(
                run_id, "peer", 1, runner.read_json(peer_stage / "launch.json")
            )
            store.complete_task(
                run_id,
                "peer",
                1,
                "blocked",
                {
                    "reason": "peer blocked",
                    "candidate": peer_candidate,
                    "quiescent": True,
                },
            )
            peer_seed = workspace.salvage_candidate(
                capture, peer_path, "peer", peer["write_paths"], observed_quiescent=True
            )
        store.set_run_state(run_id, "blocked")
        project_store.finish_item(item["id"], "blocked", "original failure")
        project_store.set_state("blocked")
        claims = ["owned.txt", "new.txt"] if rejected else ["owned.txt"]
        seed = workspace.salvage_candidate(
            capture, checkout, "task", claims, observed_quiescent=True
        )
        task = store.get_task(run_id, "task")
        item = project_store.items()[0]
        request = {
            "schema": "local-workflow/recovery-v1",
            "id": "amendment-1",
            "project_id": config["project_id"],
            "item_id": item["id"],
            "run_id": run_id,
            "task_id": "task",
            "predecessor": recovery.predecessor(
                config, item, store.get_run(run_id), task
            ),
            "added_paths": ["new.txt"] if rejected else [],
            "mode": "validation_only",
            "candidate": {
                "path": seed["artifact_path"],
                "sha256": hashlib.sha256(
                    Path(seed["artifact_path"]).read_bytes()
                ).hexdigest(),
            },
            "authorization": {
                "reason": "Correct the recorded blocker",
                "evidence": "Root approved scoped recovery",
            },
            "upgrade_runtime": False,
        }
        request_path = root / "request.json"
        runner.write_json(request_path, request)
        return {
            "directory": directory,
            "request_path": request_path,
            "request": request,
            "store": store,
            "project": project_store,
            "run_id": run_id,
            "capture": capture,
            "seed": seed,
            "task": task,
            "config": config,
            "run_dir": run_dir,
            "peer_seed": peer_seed,
        }

    def test_recovery_retains_result_budget_and_rejected_candidate(self):
        f = self.fixture(rejected=True)
        original_release = runner.read_json(f["run_dir"] / "run.json")["release"]
        result = recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(result["consumed_attempts"], 1)
        task = f["store"].get_task(f["run_id"], "task")
        self.assertEqual(task["status"], "pending")
        self.assertEqual(task["result"], f["task"]["result"])
        self.assertEqual(task["attempt"], 1)
        self.assertEqual(
            runner.read_json(f["run_dir"] / "run.json")["release"], original_release
        )
        self.assertEqual(task["write_paths"], ["owned.txt", "new.txt"])
        self.assertEqual(recovery.apply(f["directory"], f["request_path"]), result)
        next_task = f["store"].reserve_ready(f["run_id"], 1)[0]
        self.assertEqual(next_task["attempt"], 2)
        self.assertEqual(next_task["max_attempts"], 3)
        self.assertEqual(next_task["recovery"]["mode"], "validation_only")
        self.assertEqual(next_task["recovery"]["added_paths"], ["new.txt"])
        self.assertEqual(
            next_task["recovery"]["authorization"], f["request"]["authorization"]
        )
        self.assertEqual(next_task["prior_result"], f["task"]["result"])
        self.assertEqual(
            workspace.validate_salvage(f["capture"], f["seed"], task["write_paths"]),
            f["seed"],
        )

    def test_every_journal_cut_restarts_without_mixed_execution(self):
        for cls, method in (
            (ProjectStore, "begin_amendment"),
            (Store, "begin_amendment"),
            (ProjectStore, "apply_amendment"),
            (Store, "apply_amendment"),
            (ProjectStore, "finish_amendment"),
            (Store, "finish_amendment"),
        ):
            with self.subTest(owner=cls.__name__, method=method):
                f = self.fixture()
                original = getattr(cls, method)

                def interrupted(obj, *args, **kwargs):
                    original(obj, *args, **kwargs)
                    raise InterruptedError("fixture after durable cut")

                with (
                    patch.object(cls, method, interrupted),
                    self.assertRaises(InterruptedError),
                ):
                    recovery.apply(f["directory"], f["request_path"])
                project_journal = f["project"].amendment("amendment-1")
                run_journal = f["store"].amendment("amendment-1")
                if project_journal["state"] != "complete":
                    with self.assertRaisesRegex(ValueError, "amendment"):
                        f["project"].require_ready()
                if run_journal and run_journal["state"] != "completed":
                    with self.assertRaisesRegex(StoreError, "amendment"):
                        f["store"].reserve_ready(f["run_id"], 1)
                self.assertEqual(
                    recovery.apply(f["directory"], f["request_path"])["status"],
                    "recovered",
                )
                self.assertEqual(f["store"].get_task(f["run_id"], "task")["attempt"], 1)

    def test_stale_bindings_and_candidate_drift_refuse_before_journal(self):
        f = self.fixture()
        changed = dict(f["request"])
        changed["predecessor"] = {**changed["predecessor"], "attempt": 0}
        runner.write_json(f["request_path"], changed)
        with self.assertRaisesRegex(recovery.RecoveryError, "Stale"):
            recovery.apply(f["directory"], f["request_path"])
        runner.write_json(f["request_path"], f["request"])
        (Path(f["seed"]["candidate_path"]) / "owned.txt").write_text("drift\n")
        with self.assertRaises(workspace.WorkspaceError):
            recovery.apply(f["directory"], f["request_path"])
        self.assertIsNone(f["project"].amendment("amendment-1"))

    def test_unknown_writer_and_exhausted_budget_never_amend(self):
        f = self.fixture(attempts=1)
        with self.assertRaisesRegex(recovery.RecoveryError, "remaining budget"):
            recovery.apply(f["directory"], f["request_path"])
        f = self.fixture()
        stage = f["run_dir"] / "attempts" / "task-1" / "unknown"
        runner.write_json(
            stage / "stage.json", {"kind": "native", "cwd": str(f["run_dir"])}
        )
        with self.assertRaisesRegex(recovery.RecoveryError, "quiescent"):
            recovery.apply(f["directory"], f["request_path"])
        self.assertIsNone(f["store"].amendment("amendment-1"))

    def test_child_cannot_invoke_root_amendment(self):
        with patch.dict(os.environ, {"LOCAL_WORKFLOW_CHILD": "1"}):
            with self.assertRaisesRegex(recovery.RecoveryError, "root owner"):
                recovery.apply("/unused", "/unused")

    def test_shared_capacity_without_a_launch_blocks_recovery(self):
        f = self.fixture()
        recovery.capacity.Capacity().reserve(
            "reserved-before-launch",
            {"run_id": f["run_id"], "task_id": "task", "attempt": 2},
        )
        with self.assertRaisesRegex(recovery.RecoveryError, "shared native capacity"):
            recovery.apply(f["directory"], f["request_path"])
        self.assertIsNone(f["store"].amendment("amendment-1"))

    def test_runtime_upgrade_retains_pins_and_pause(self):
        f = self.fixture()
        f["project"].set_state("paused")
        f["store"].set_run_state(f["run_id"], "paused")
        replacement = runner.pin_release(
            f["directory"] / "successor",
            {"tasks": [{"procedures": sorted(runner.PROCEDURES)}]},
        )
        request = {
            **f["request"],
            "upgrade_runtime": True,
            "replacement_release": replacement,
        }
        runner.write_json(f["request_path"], request)
        recovery.apply(f["directory"], f["request_path"])
        self.assertEqual(f["project"].project()["state"], "paused")
        self.assertEqual(f["store"].get_run(f["run_id"])["state"], "paused")
        self.assertEqual(f["store"].reserve_ready(f["run_id"], 1), [])
        runner.verify_release(f["config"]["release"])
        self.assertEqual(
            runner.read_json(f["directory"] / "project.json")["release"], replacement
        )
        self.assertEqual(
            runner.read_json(f["run_dir"] / "run.json")["release"], replacement
        )

    def test_config_projection_cuts_and_foreign_edits(self):
        for cut in (1, 2):
            with self.subTest(cut=cut):
                f = self.fixture()
                original = recovery._projection
                calls = []

                def interrupted(*args):
                    original(*args)
                    calls.append(args[0])
                    if len(calls) == cut:
                        raise InterruptedError("configuration publication cut")

                with (
                    patch.object(recovery, "_projection", interrupted),
                    self.assertRaises(InterruptedError),
                ):
                    recovery.apply(f["directory"], f["request_path"])
                with self.assertRaisesRegex(StoreError, "amendment"):
                    f["store"].require_ready(f["run_id"])
                self.assertEqual(
                    recovery.apply(f["directory"], f["request_path"])["status"],
                    "recovered",
                )
        f = self.fixture()
        with (
            patch.object(recovery, "_projection", side_effect=InterruptedError()),
            self.assertRaises(InterruptedError),
        ):
            recovery.apply(f["directory"], f["request_path"])
        config = runner.read_json(f["run_dir"] / "run.json")
        runner.write_json(f["run_dir"] / "run.json", {**config, "host": "claude"})
        with self.assertRaisesRegex(recovery.RecoveryError, "projection changed"):
            recovery.apply(f["directory"], f["request_path"])
        with self.assertRaisesRegex(StoreError, "amendment"):
            f["store"].require_ready(f["run_id"])

    def test_old_schema_planning_launch_without_slots_refuses_upgrade(self):
        f = self.fixture()
        with f["store"]._connection() as connection:
            connection.execute("DROP TABLE native_slot_events")
            connection.execute("DROP TABLE native_slots")
            connection.execute("DROP TABLE amendments")
            connection.execute("PRAGMA user_version=1")
        artifacts = f["directory"] / "planning" / "original-planner" / "1"
        runner.write_json(
            artifacts / "intent.json",
            {"item_id": "original-planner", "state": "planned"},
        )
        runner.write_json(
            artifacts / "native" / "launch.json", {"invocation": "1" * 32}
        )
        with self.assertRaisesRegex(recovery.RecoveryError, "planning writer"):
            recovery.apply(f["directory"], f["request_path"])
        with f["store"]._connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertIsNone(f["store"].amendment("amendment-1"))

    def test_explicit_stopped_schema_upgrade_keeps_original_attempts(self):
        f = self.fixture()
        with f["store"]._connection() as connection:
            original = [
                tuple(row) for row in connection.execute("SELECT * FROM attempts")
            ]
            connection.execute("DROP TABLE native_slot_events")
            connection.execute("DROP TABLE native_slots")
            connection.execute("DROP TABLE amendments")
            connection.execute("PRAGMA user_version=1")
        Store(f["store"].path)
        with self.assertRaisesRegex(StoreError, "schema upgrade"):
            f["store"].claim_owner(f["run_id"], "new-owner")
        self.assertEqual(
            recovery.apply(f["directory"], f["request_path"])["status"], "recovered"
        )
        with f["store"]._connection() as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(
                [tuple(row) for row in connection.execute("SELECT * FROM attempts")],
                original,
            )

    def test_cancel_before_projection_aborts_and_after_projection_finishes_closed(self):
        for cut in ("begin_amendment", "apply_amendment"):
            with self.subTest(cut=cut):
                f = self.fixture()
                original = getattr(ProjectStore, cut)

                def cancelled(obj, *args, **kwargs):
                    value = original(obj, *args, **kwargs)
                    f["project"].set_state("cancelling")
                    f["store"].cancel_run(f["run_id"])
                    return value

                with patch.object(ProjectStore, cut, cancelled):
                    result = recovery.apply(f["directory"], f["request_path"])
                self.assertEqual(
                    result["status"],
                    "cancelled" if cut == "begin_amendment" else "recovered",
                )
                self.assertTrue(f["store"].get_run(f["run_id"])["cancel_requested"])
                self.assertEqual(f["store"].get_task(f["run_id"], "task")["attempt"], 1)
                self.assertEqual(f["store"].reserve_ready(f["run_id"], 1), [])
                self.assertEqual(
                    recovery.apply(f["directory"], f["request_path"]), result
                )

    def test_two_stopped_tasks_amend_in_sequence_without_budget_reset(self):
        f = self.fixture(sibling=True)
        recovery.apply(f["directory"], f["request_path"])
        config = runner.read_json(f["directory"] / "project.json")
        item = f["project"].items()[0]
        task = f["store"].get_task(f["run_id"], "peer")
        seed = f["peer_seed"]
        request = {
            **f["request"],
            "id": "amendment-2",
            "task_id": "peer",
            "predecessor": recovery.predecessor(
                config, item, f["store"].get_run(f["run_id"]), task
            ),
            "candidate": {
                "path": seed["artifact_path"],
                "sha256": hashlib.sha256(
                    Path(seed["artifact_path"]).read_bytes()
                ).hexdigest(),
            },
        }
        runner.write_json(f["request_path"], request)
        recovery.apply(f["directory"], f["request_path"])
        current = f["store"].list_tasks(f["run_id"])
        self.assertEqual([task["attempt"] for task in current], [1, 1])
        self.assertEqual(
            {task["recovery"]["amendment_id"] for task in current},
            {"amendment-1", "amendment-2"},
        )
        reserved = f["store"].reserve_ready(f["run_id"], 2)
        self.assertEqual([task["attempt"] for task in reserved], [2, 2])


if __name__ == "__main__":
    unittest.main()
