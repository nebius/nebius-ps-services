"""Real private SQLite fixtures with explicitly synthetic native receipts."""
from pathlib import Path
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worktree/scripts"))
from local_workflow.store import Store
from local_workflow.runner import pin_release
import implement_observation as observation


class RunnerFixture:
    """No agent, controller, check command, app or browser is executed."""
    def __init__(self, root, name="project-b", run_id="a" * 32):
        self.home = root / "home"
        self.project = root / name
        self.project.mkdir(parents=True, exist_ok=True)
        self.state = self.home / "local-workflows"
        self.state.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.run = self.state / "runs" / run_id
        self.run.mkdir(parents=True, mode=0o700)
        self.plan = {"tasks": [{"id": "task", "goal": "Fixture only", "write_paths": ["x"],
                                "depends_on": [], "checks": [], "procedures": []}], "checks": []}
        release = pin_release(self.run, self.plan)
        self.store = Store(self.state / "state.sqlite")
        self.store.create_run(self.run.name, "implement", str(self.project), "Synthetic fixture", self.plan,
                              {"run_dir": str(self.run), "release": release})
        observation.write(self.run / "run.json", {
            "schema": "local-workflow/run-v1", "run_id": self.run.name, "host": "codex",
            "database": str(self.state / "state.sqlite"), "release": release})
        observation.write(self.state / "projects" / (observation.digest(str(self.project)) + ".json"),
                          {"run_id": self.run.name, "run_dir": str(self.run), "profile": "implement"})

    def native(self, stage, identity):
        launch = {"invocation": identity, "host": "codex", "recorded_at": 1}
        observation.write(stage / "launch.json", launch)
        observation.write(stage / "terminal.json", {
            "invocation": identity,
            "launch_sha256": hashlib.sha256((stage / "launch.json").read_bytes()).hexdigest(),
            "status": "succeeded", "exitcode": 0, "terminal": True,
            "quiescent": True, "native_session": identity})

    def finish(self):
        task, = self.store.reserve_ready(self.run.name, 1)
        authority = {"reservation_nonce": task["reservation_nonce"],
                     "owner_generation": task["owner_generation"]}
        self.store.record_launch(self.run.name, "task", 1, {"fixture": True}, **authority)
        self.store.heartbeat(self.run.name, "task", 1,
                             {"event": "native_session", "native_session": "fixture-worker"}, **authority)
        folder = self.run / "attempts/task-1"
        self.native(folder / "worker", "fixture-worker")
        self.native(folder / "review", "fixture-reviewer")
        result = {"status": "integrated", "quiescent": True}
        observation.write(folder / "completion.json", {"status": "succeeded", "result": result,
                                                       "reservation_nonce": task["reservation_nonce"]})
        self.store.complete_task(self.run.name, "task", 1, "succeeded", result, **authority)
        journal = self.run / "workspace/delivery/fixture/journal.json"
        delivered = {"status": "delivered", "journal": str(journal)}
        observation.write(journal, {"status": "complete", "result": delivered})
        self.store.begin_operation(self.run.name, "delivery", "delivery",
                                   {"prepared": {"id": "fixture"}, "checks": {"status": "passed"}})
        self.store.finish_operation(self.run.name, "delivery", delivered)
        self.store.set_run_state(self.run.name, "completed")


class ProjectFixture:
    """Real project/finite SQLite with synthetic stopped/native receipts only."""
    def __init__(self, root, count=1):
        from local_workflow.project_store import ProjectStore
        self.root, self.base, self.count = root, RunnerFixture(root), count
        self.home, self.project, self.run = self.base.home, self.base.project, self.base.run
        self.store = self.base.store
        self.plan = self.store.get_run(self.run.name)["plan"]
        key = hashlib.sha256(os.fsencode(str(self.project))).hexdigest()
        self.project_dir = self.home / "agent-workflows/projects" / key / "objectives" / ("c" * 64)
        self.project_dir.mkdir(parents=True, mode=0o700)
        release = pin_release(self.project_dir, self.plan)
        self.config = {"schema": "local-workflow/project-v1", "project_id": "c" * 64,
            "project_root": str(self.project), "profile": "implement", "host": "codex",
            "objective": "Fixture only", "database": str(self.project_dir / "project.sqlite"),
            "run_state_root": str(self.home / "local-workflows"), "release": release}
        observation.write(self.project_dir / "project.json", self.config)
        observation.write(self.project_dir.parent.parent / "current.json", {"objective_id": "c" * 64})
        self.project_store = ProjectStore(self.config["database"])
        self.project_store.admit(self.config, [{"id": f"item-{index}", "goal": "Fixture only",
            "dependencies": [], "write_paths": ["x"], "plan": self.plan} for index in range(count)])

    def bind(self, index=0):
        fixture = self.base if index == 0 else RunnerFixture(self.root, run_id="b" * 32)
        value = fixture.store.get_run(fixture.run.name)["metadata"]
        value.update(project_id=self.config["project_id"], admission_key=observation.digest({
            "project": self.config["project_id"], "item": f"item-{index}"}))
        # Fixture-only setup of the real owner's exact admission metadata.
        with fixture.store._transaction() as db:
            db.execute("UPDATE runs SET metadata_json=? WHERE run_id=?", (json.dumps(value), fixture.run.name))
        self.project_store.bind_run(f"item-{index}", str(fixture.run))
        return fixture

    def stopped(self):
        launch = {"schema": "local-workflow/supervisor-v1", "invocation": "d" * 32,
            "status": "launching", "process": None,
            "project_sha256": hashlib.sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest(),
            "app_identity": {"pid": os.getpid(), "start_identity": "synthetic-app", "executable": sys.executable, "host": "codex"}}
        observation.write(self.project_dir / "supervisors" / ("d" * 32) / "app.json", launch)
        observation.write(self.project_dir / "supervisor.json", {**launch, "status": "stopped",
            "process": {"pid": os.getpid(), "start_identity": "synthetic-ended", "executable": sys.executable, "host": "codex"}})

    def finish(self):
        for index in range(self.count):
            fixture = self.bind(index)
            fixture.finish()
            self.project_store.finish_item(f"item-{index}", "delivered")
        self.project_store.set_state("completed")
        self.stopped()


class ObservationTests(unittest.TestCase):
    def test_direct_entry_resolves_canonical_engine_without_preloaded_test_paths(self):
        scripts = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.run([sys.executable, "-I", "-B", "-c",
                "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                "import implement_observation as observer; "
                "observer.require_fixture_quiescence(Path(sys.argv[2]), [])",
                str(scripts), temporary], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="implement-observer-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.fixture = RunnerFixture(self.root)

    def test_registry_sqlite_and_pinned_delivery_join(self):
        fixture = self.fixture
        fixture.finish()
        before = fixture.store.events(fixture.run.name)
        self.assertIsNone(observation.discover(fixture.home, fixture.project))
        completed = observation.completed(fixture.run)
        self.assertEqual(completed["run"]["state"], "completed")
        self.assertEqual(before, fixture.store.events(fixture.run.name))
        with observation.connection(fixture.state / "state.sqlite") as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("UPDATE runs SET state='blocked'")

    def test_missing_registry_does_not_bootstrap_or_adopt_legacy(self):
        missing = self.root / "other"
        missing.mkdir()
        self.assertIsNone(observation.discover(self.fixture.home, missing))
        self.assertEqual(len(self.fixture.store.events(self.fixture.run.name)), 1)

    def test_completed_status_without_terminal_or_delivery_is_rejected(self):
        fixture = self.fixture
        # Intentionally corrupt this disposable DB; the real owner forbids it.
        with fixture.store._transaction() as db:
            db.execute("UPDATE runs SET state='completed'")
        with self.assertRaisesRegex(ValueError, "all tasks"):
            observation.completed(fixture.run)
        with fixture.store._transaction() as db:
            db.execute("UPDATE runs SET state='active'")
        fixture.finish()
        path = fixture.run / "attempts/task-1/worker/terminal.json"
        value = observation.read(path)
        observation.write(path, {**value, "quiescent": False})
        with self.assertRaisesRegex(ValueError, "cleanup"):
            observation.completed(fixture.run)

    def test_changed_pinned_runner_or_launch_cannot_qualify(self):
        fixture = self.fixture
        fixture.finish()
        observed = observation.snapshot(fixture.run)
        member = fixture.run / "runtime/worktree/scripts/local_workflow/hosts.py"
        member.chmod(0o600)
        member.write_bytes(b"changed\n")
        with self.assertRaisesRegex(ValueError, "member changed"):
            observation.verify_release(observed)
        launch = fixture.run / "attempts/task-1/worker/launch.json"
        observation.write(launch, {"invocation": "other"})
        with self.assertRaisesRegex(ValueError, "bound successful"):
            observation.terminal(launch.parent, native=True)

    def test_project_is_discoverable_before_any_batch_or_native_claim(self):
        fixture = ProjectFixture(self.root / "project-fixture")
        observed = observation.discover(fixture.home, fixture.project)
        self.assertEqual(observed["project_dir"], fixture.project_dir)
        self.assertEqual(observed["project"]["state"], "active")
        self.assertEqual(observed["run_dirs"], [])
        with self.assertRaisesRegex(ValueError, "every item"):
            observation.project_completed(fixture.project_dir)

    def test_first_delivered_batch_does_not_complete_the_backlog(self):
        fixture = ProjectFixture(self.root / "project-fixture", count=2)
        first = fixture.bind()
        first.finish()
        fixture.project_store.finish_item("item-0", "delivered")
        fixture.stopped()
        with self.assertRaisesRegex(ValueError, "every item"):
            observation.project_completed(fixture.project_dir)
        second = fixture.bind(1)
        second.finish()
        fixture.project_store.finish_item("item-1", "delivered")
        fixture.project_store.set_state("completed")
        observed = observation.project_completed(fixture.project_dir)
        self.assertEqual(len(observed["runs"]), 2)
        self.assertEqual(observed["runs"][0]["run_dir"], first.run)

    def test_project_completion_needs_exact_supervisor_terminal_and_absent_identity(self):
        from unittest.mock import patch
        fixture = ProjectFixture(self.root / "project-fixture")
        fixture.finish()
        with patch("local_workflow.supervisor.alive", return_value=True):
            with self.assertRaises(observation.ObservationIncomplete):
                observation.project_completed(fixture.project_dir)
        state = observation.read(fixture.project_dir / "supervisor.json")
        observation.write(fixture.project_dir / "supervisor.json", {**state, "project_sha256": "wrong"})
        with self.assertRaisesRegex(ValueError, "original launch"):
            observation.project_completed(fixture.project_dir)

    def test_project_registry_escape_and_config_change_are_rejected(self):
        fixture = ProjectFixture(self.root / "project-fixture")
        observation.write(fixture.project_dir.parent.parent / "current.json", {"objective_id": "../escape"})
        with self.assertRaisesRegex(ValueError, "registry objective"):
            observation.discover(fixture.home, fixture.project)

    def test_cleanup_requires_supervisor_and_every_retained_native_group(self):
        from unittest.mock import patch
        fixture = ProjectFixture(self.root / "project-fixture")
        fixture.finish()
        with patch("local_workflow.supervisor.alive", return_value=True):
            with self.assertRaisesRegex(observation.ObservationIncomplete, "supervisor cleanup"):
                observation.require_fixture_quiescence(fixture.home, [fixture.project])
        with patch("local_workflow.hosts.inspect_invocation", return_value={"quiescent": False}):
            with self.assertRaisesRegex(observation.ObservationIncomplete, "process-group cleanup"):
                observation.require_fixture_quiescence(fixture.home, [fixture.project])
        with patch("local_workflow.hosts.inspect_invocation", return_value={"quiescent": True}) as inspect:
            observation.require_fixture_quiescence(fixture.home, [fixture.project])
            self.assertEqual(inspect.call_count, 2)
        self.assertTrue(fixture.project_dir.exists())  # All three passes are read-only.

    def test_native_activity_requires_callbacks_and_post_admission_refill(self):
        events = []
        def add(task, at, event, kind="heartbeat", **payload):
            events.append({"task_id": task, "attempt": 1, "kind": kind,
                           "created_at": at, "payload": {"event": event, **payload}})
        add("a", 1, "native_session", native_session="a-native")
        add("b", 2, "native_session", native_session="b-native")
        add("a", 3, "heartbeat")
        add("a", 4, "", "task_completed", status="succeeded")
        add("c", 5, "native_session", native_session="c-native")
        add("b", 6, "heartbeat")
        add("c", 7, "heartbeat")
        value = observation.activity({"events": events})
        self.assertEqual(value["observed_max_workers"], 2)
        self.assertTrue(value["observed_slot_refill"])
        self.assertFalse(observation.activity({"events": [row for row in events
            if row["kind"] != "task_completed"]})["observed_slot_refill"])
        self.assertEqual(observation.activity({"events": []})["observed_max_workers"], 0)


if __name__ == "__main__":
    unittest.main()
