"""Current local-run hook checks with disposable SQLite state and real hooks."""

from __future__ import annotations

from contextlib import closing
from dataclasses import replace

import builtins
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import sqlite3
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


HOOKS = Path(__file__).resolve().parents[1]
SCRIPTS = HOOKS.parents[2] / "worktree/scripts"
sys.path.insert(0, str(SCRIPTS))
from local_workflow.store import Store  # noqa: E402


def load_hook(name):
    spec = importlib.util.spec_from_file_location(
        "local_test_" + name, HOOKS / (name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PRE = load_hook("pre_tool_use_sdlc_policy")
STOP = load_hook("stop_sdlc_continue")
CONTEXT = sys.modules["lib.local_workflow_context"]


class LocalHookTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="local-hook-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        # Classifier inputs never execute this file. Model a trusted runtime
        # independently of the CI toolcache's owner and writable mode bits.
        self.python = self.root / "trusted-bin/python3"
        self.python.parent.mkdir()
        self.python.write_text("# interpreter identity fixture\n")
        self.python.chmod(0o700)
        self.python_alias = self.python.with_name("python3.12")
        self.python_alias.symlink_to(self.python)
        runtime = mock.patch.object(PRE, "sys", SimpleNamespace(executable=str(self.python_alias)))
        runtime.start()
        self.addCleanup(runtime.stop)
        self.home = self.root / "agent"
        self.state = self.home / "local-workflows"
        self.run = self.state / "runs/run"
        for path in (
            self.home,
            self.state,
            self.state / "runs",
            self.run,
            self.run / "workspace",
            self.run / "workspace/tasks",
            self.state / "projects",
        ):
            path.mkdir(mode=0o700)
        self.project = self.root / "project"
        self.project.mkdir()
        self.task = self.run / "workspace/tasks/task-1"
        self.task.mkdir()
        (self.task / "src").mkdir()
        (self.task / "src/a.py").write_text("pass\n")
        self.environment = mock.patch.dict(
            os.environ,
            {"CODEX_HOME": str(self.home), "CODEX_THREAD_ID": "fixture-native",
             "PATH": str(self.python.parent) + os.pathsep + os.environ.get("PATH", "")},
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # Unit policy tests bind the resolver to one disposable catalog. The
        # native metadata/ownership boundary is exercised by test_lead_workflow_install.
        self.catalog = self.home / "native-package"
        self.catalog.mkdir()
        for owner in ("global-context-management", "code-review"):
            target = self.catalog / owner / "SKILL.md"
            target.parent.mkdir()
            target.write_text("# Installed fixture\n")
        for module in (sys.modules["agent_runtime"], CONTEXT):
            binding = mock.patch.object(module, "installed_skills_dir", return_value=self.catalog)
            binding.start()
            self.addCleanup(binding.stop)
        self.store = Store(self.state / "state.sqlite")
        self.store.create_run(
            "run",
            "sdlc",
            str(self.project),
            "Fixture objective",
            {
                "tasks": [
                    {
                        "id": "task",
                        "goal": "Fixture change",
                        "write_paths": ["src/**", "README.md"],
                        "procedures": ["code-review"],
                    }
                ]
            },
            {"host": "codex", "run_dir": str(self.run)},
        )
        (self.reservation,) = self.store.reserve_ready("run", 1)
        self.stage = self.native_stage("worker", self.task)
        key = hashlib.sha256(
            json.dumps(str(self.project), separators=(",", ":")).encode()
        ).hexdigest()
        self.pointer = self.state / "projects" / (key + ".json")
        self.pointer.write_text(
            json.dumps({"run_id": "run", "run_dir": str(self.run), "profile": "sdlc"})
        )
        self.pointer.chmod(0o600)

    def native_stage(
        self,
        role,
        cwd,
        *,
        parent=None,
        delivery=False,
        changes=None,
        identifier="stage",
    ):
        artifacts = self.run / (identifier + "-artifacts")
        artifacts.mkdir(mode=0o700)
        payload = {
            "cwd": str(cwd),
            "role": role,
            "write_paths": [] if role == "reviewer" else ["src/**", "README.md"],
            "procedures": ["code-review"] if role == "worker" else [],
            "task_id": None if delivery else "task",
            "attempt": None if delivery else self.reservation["attempt"],
            "reservation_nonce": None
            if delivery
            else self.reservation["reservation_nonce"],
            "artifacts": str(artifacts),
            "parent_operation_id": parent,
        }
        payload.update(changes or {})
        self.store.begin_operation("run", identifier, "native_stage", payload)
        return payload

    def end_stage(self, identifier="stage"):
        self.store.finish_operation("run", identifier, {"quiescent": True})

    def migrated_root(self):
        self.pointer.unlink()
        root = self.home / "sdlc-runs"
        index = root / "project-index"
        old_run = index / "run-legacy"
        evidence = self.root / "migration"
        for path in (root, index, old_run, evidence):
            path.mkdir(mode=0o700)

        def write(path, value):
            data = json.dumps(value, sort_keys=True).encode()
            path.write_bytes(data)
            path.chmod(0o600)
            return data

        write(
            index / "project.json",
            {
                "schema": "workflow/project-v2",
                "owner": "agentic-sdlc",
                "project_root": str(self.project),
            },
        )
        write(
            index / "active-run.json",
            {"schema": "workflow/active-run-v1", "run_id": old_run.name},
        )
        prepared = "a" * 64
        data = write(
            old_run / "run.json",
            {
                "schema": "workflow/run-v4",
                "owner": "agentic-sdlc",
                "run_id": old_run.name,
                "project_root": str(self.project),
                "status": "migrated",
                "fence": "migrated",
                "migration": {
                    "prepared_sha256": prepared,
                    "receipt": str(evidence / "complete.json"),
                },
            },
        )
        write(
            evidence / "complete.json",
            {
                "schema": "local-workflow/migration-complete-v1",
                "status": "migrated",
                "old_run": str(old_run),
                "prepared_sha256": prepared,
                "journal_sha256": "b" * 64,
                "run_sha256": hashlib.sha256(data).hexdigest(),
                "acceptance_credit": False,
                "budget_reset": False,
                "legacy_claims_released": False,
                "retained_budget_ids": ["budget"],
                "outstanding_obligation_ids": ["obligation"],
            },
        )
        return old_run, evidence / "complete.json"

    def integration_stage(self, role="resolver"):
        self.end_stage()
        candidate = self.run / "workspace/integration"
        candidate.mkdir()
        (candidate / "src").mkdir()
        (candidate / "src/a.py").write_text("pass\n")
        finished = {
            "task_id": "task",
            "attempt": 1,
            "status": "committed",
            "claims": ["src/**", "README.md"],
            "commit": "a" * 40,
        }
        self.store.begin_operation(
            "run",
            "integrate",
            "integration",
            {
                "task_id": "task",
                "attempt": 1,
                "candidate": finished,
            },
        )
        intent = self.run / "workspace/integration-intent.json"
        intent.write_text(json.dumps({"task_result": finished, "before_manifest": {}}))
        intent.chmod(0o600)
        info = intent.stat()
        self.native_stage(
            role,
            candidate,
            parent="integrate",
            identifier="integration-stage",
            changes={
                "write_paths": ["src/a.py"] if role == "resolver" else [],
                "integration_intent": {
                    "path": str(intent),
                    "identity": {
                        "device": info.st_dev,
                        "inode": info.st_ino,
                        "size": info.st_size,
                        "mtime_ns": info.st_mtime_ns,
                        "ctime_ns": info.st_ctime_ns,
                    },
                },
            },
        )
        return candidate, intent

    def delivery_stage(self, role="resolver"):
        self.end_stage()
        self.store.record_launch("run", "task", 1, {"fixture": "launch"})
        self.store.complete_task("run", "task", 1, "succeeded", {"fixture": "accepted"})
        deliveries = self.run / "workspace/deliveries"
        deliveries.mkdir(mode=0o700)
        directory = deliveries / ("a" * 32)
        directory.mkdir(mode=0o700)
        candidate = directory / "candidate"
        candidate.mkdir()
        (candidate / "src").mkdir()
        (candidate / "src/a.py").write_text("pass\n")
        prepared = {
            "id": directory.name,
            "directory": str(directory),
            "candidate_path": str(candidate),
            "task_paths": ["src/a.py"],
            "conflict_paths": ["src/a.py"],
        }
        self.store.begin_operation(
            "run",
            "delivery",
            "delivery_resolution" if role == "resolver" else "delivery_checks",
            {"prepared": prepared},
        )
        self.native_stage(
            role,
            candidate,
            parent="delivery",
            delivery=True,
            identifier="delivery-stage",
            changes={"write_paths": ["src/a.py"] if role == "resolver" else []},
        )
        return candidate

    def payload(self, tool="Write", *, cwd=None, values=None):
        return {
            "hook_event_name": "PreToolUse",
            "cwd": str(cwd or self.task),
            "tool_name": tool,
            "tool_input": values
            if values is not None
            else {"file_path": "src/a.py", "content": "pass\n"},
        }

    def denied(self, value):
        self.assertEqual(value["hookSpecificOutput"]["permissionDecision"], "deny")

    def schema_version(self, version):
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute(f"PRAGMA user_version={version:d}")

    def amendment(self, state, *, run_id="run"):
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO amendments VALUES (?,?,?,?,?,?)",
                ("fixture-amendment", run_id, "{}", state, 1.0, 1.0),
            )

    def test_current_store_schema_two_root_and_worker_are_authenticated(self):
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")
        self.assertEqual(CONTEXT.lookup(self.task).role, "worker")
        self.assertEqual(PRE.evaluate(self.payload()), {})

    def metadata_fixture(self, value, *, raw=False):
        data = value if raw else json.dumps(value, sort_keys=True)
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute(
                "UPDATE runs SET metadata_json=? WHERE run_id='run'", (data,)
            )
        return data

    def test_large_recovery_metadata_projects_only_current_root_and_worker_identity(
        self,
    ):
        metadata = self.store.get_run("run")["metadata"]
        metadata["task_recovery"] = {
            task: {"seed": {"files": {"src/a.py": "a" * 302000}}, "attempt": 1}
            for task in ("task", "other-task")
        }
        data = self.metadata_fixture(metadata)
        self.assertGreater(len(data.encode()), 600000)
        original = CONTEXT._mapping

        def bounded(value, label):
            self.assertNotEqual(label, "run metadata")
            return original(value, label)

        before = hashlib.sha256(self.store.path.read_bytes()).hexdigest()
        with mock.patch.object(CONTEXT, "_mapping", side_effect=bounded):
            self.assertEqual(CONTEXT.lookup(self.project).role, "root")
            self.assertEqual(CONTEXT.lookup(self.task).role, "worker")
            self.assertEqual(PRE.evaluate(self.payload()), {})
        self.assertEqual(
            hashlib.sha256(self.store.path.read_bytes()).hexdigest(), before
        )
        self.amendment("prepared")
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")
        with self.assertRaisesRegex(
            CONTEXT.LocalContextError, "unfinished local amendment"
        ):
            CONTEXT.lookup(self.task)

    def test_projected_metadata_wrong_identity_is_denied(self):
        base = {
            "run_dir": str(self.run),
            "host": "codex",
            "task_recovery": "x" * 604000,
        }
        for replacement in ({"run_dir": str(self.project)}, {"host": "claude"}):
            self.metadata_fixture({**base, **replacement})
            for cwd in (self.project, self.task):
                with self.subTest(replacement=replacement, cwd=cwd):
                    with self.assertRaises(CONTEXT.LocalContextError):
                        CONTEXT.lookup(cwd)

    def test_projected_metadata_requires_object_with_bounded_text_identity(self):
        base = {"run_dir": str(self.run), "host": "codex"}
        for value in (
            None,
            [],
            "codex",
            1,
            {},
            {"run_dir": str(self.run)},
            {"host": "codex"},
            {**base, "host": None},
            {**base, "host": ["codex"]},
            {**base, "run_dir": {"path": str(self.run)}},
            {**base, "run_dir": "x" * 4097},
            {**base, "host": "x" * 7},
        ):
            self.metadata_fixture(value)
            for cwd in (self.project, self.task):
                with self.subTest(kind=type(value).__name__, cwd=cwd):
                    with self.assertRaises(CONTEXT.LocalContextError):
                        CONTEXT.lookup(cwd)

    def test_projected_metadata_malformed_json_is_denied_without_fallback(self):
        for value in ('{"host":"codex",', "not-json", '{"host":NaN}', ""):
            self.metadata_fixture(value, raw=True)
            with mock.patch.object(
                PRE, "load_active_state", side_effect=AssertionError("legacy")
            ):
                for cwd in (self.project, self.task):
                    with self.subTest(value=value, cwd=cwd):
                        with self.assertRaises(CONTEXT.LocalContextError):
                            CONTEXT.lookup(cwd)
                        self.denied(PRE.evaluate(self.payload(cwd=cwd)))

    def test_projected_metadata_duplicate_identity_keys_are_denied(self):
        base = json.dumps({"run_dir": str(self.run), "host": "codex"})
        for duplicate in (
            '"host":"claude"',
            '"host":"codex"',
            '"host":null',
            '"run_dir":' + json.dumps(str(self.run)),
        ):
            self.metadata_fixture(base[:-1] + "," + duplicate + "}", raw=True)
            for cwd in (self.project, self.task):
                with self.subTest(duplicate=duplicate, cwd=cwd):
                    with self.assertRaises(CONTEXT.LocalContextError):
                        CONTEXT.lookup(cwd)

    def test_stopped_schema_upgrade_preserves_root_and_enables_new_current_stage(self):
        self.end_stage()
        self.store.record_launch("run", "task", 1, {"fixture": "launch"})
        self.store.complete_task("run", "task", 1, "blocked", {"fixture": "stopped"})
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute("DROP TABLE amendments")
            connection.execute("PRAGMA user_version=1")
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")
        with self.assertRaisesRegex(
            CONTEXT.LocalContextError, "stopped schema upgrade"
        ):
            CONTEXT.lookup(self.task)
        self.store = Store(self.store.path, create=False)
        self.store.upgrade_schema()
        self.store.retry_task("run", "task")
        (self.reservation,) = self.store.reserve_ready("run", 1)
        self.task = self.run / "workspace/tasks/task-2"
        self.task.mkdir()
        self.native_stage("worker", self.task, identifier="upgraded-stage")
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")
        self.assertEqual(CONTEXT.lookup(self.task).attempt, 2)

    def test_schema_one_root_identity_never_grants_candidate_roles(self):
        for role in ("worker", "reviewer", "resolver"):
            with self.subTest(role=role):
                if role == "reviewer":
                    self.end_stage()
                    self.native_stage(role, self.task, identifier="review")
                elif role == "resolver":
                    self.end_stage("review")
                    self.task, _intent = self.integration_stage()
                self.assertEqual(CONTEXT.lookup(self.task).role, role)
                self.schema_version(1)
                try:
                    root = CONTEXT.lookup(self.project)
                    self.assertEqual(root.role, "root")
                    self.assertEqual(root.procedures, ())
                    with self.assertRaisesRegex(
                        CONTEXT.LocalContextError, "stopped schema upgrade"
                    ):
                        CONTEXT.lookup(self.task)
                    self.denied(PRE.evaluate(self.payload()))
                finally:
                    self.schema_version(2)

    def test_unknown_schema_denies_root_and_candidate(self):
        for version in (0, 3, 99):
            self.schema_version(version)
            for cwd in (self.project, self.task):
                with self.subTest(version=version, cwd=cwd):
                    with self.assertRaisesRegex(
                        CONTEXT.LocalContextError, "unsupported local state version"
                    ):
                        CONTEXT.lookup(cwd)
                    self.denied(PRE.evaluate(self.payload(cwd=cwd)))

    def test_unfinished_amendment_fences_stage_before_scope_but_preserves_root(self):
        for state in ("prepared", "applied", "unknown"):
            self.amendment(state)
            with (
                self.subTest(state=state),
                mock.patch.object(
                    CONTEXT, "_native_stage", side_effect=AssertionError("stage lookup")
                ),
            ):
                self.assertEqual(CONTEXT.lookup(self.project).role, "root")
                with self.assertRaisesRegex(
                    CONTEXT.LocalContextError, "unfinished local amendment"
                ):
                    CONTEXT.lookup(self.task)
                self.denied(PRE.evaluate(self.payload()))

    def test_unfinished_amendment_also_fences_reviewer_and_resolver(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        self.amendment("prepared")
        with self.assertRaisesRegex(
            CONTEXT.LocalContextError, "unfinished local amendment"
        ):
            CONTEXT.lookup(self.task)
        self.amendment("aborted")
        self.end_stage("review")
        candidate, _intent = self.integration_stage()
        self.assertEqual(CONTEXT.lookup(candidate).role, "resolver")
        self.amendment("applied")
        with self.assertRaisesRegex(
            CONTEXT.LocalContextError, "unfinished local amendment"
        ):
            CONTEXT.lookup(candidate)
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")

    def test_terminal_or_other_run_amendment_does_not_fence_current_stage(self):
        for state, run_id in (
            ("completed", "run"),
            ("aborted", "run"),
            ("prepared", "other-run"),
        ):
            with self.subTest(state=state, run_id=run_id):
                self.amendment(state, run_id=run_id)
                self.assertEqual(CONTEXT.lookup(self.task).role, "worker")

    def test_schema_two_missing_amendment_table_fails_candidate_closed(self):
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute("DROP TABLE amendments")
        with self.assertRaises(CONTEXT.LocalContextError):
            CONTEXT.lookup(self.task)
        self.assertEqual(CONTEXT.lookup(self.project).role, "root")

    def test_authenticated_worker_avoids_all_legacy_discovery_and_subprocesses(self):
        with (
            mock.patch.object(
                PRE, "load_active_state", side_effect=AssertionError("legacy discovery")
            ),
            mock.patch.object(
                sys.modules["lib.sdlc_state"], "load_active_run", side_effect=AssertionError("legacy discovery")
            ),
            mock.patch.object(
                __import__("subprocess"), "run", side_effect=AssertionError("subprocess")
            ),
        ):
            self.assertEqual(PRE.evaluate(self.payload()), {})
            self.assertEqual(
                STOP.evaluate({"hook_event_name": "Stop", "cwd": str(self.task)}),
                {"continue": True},
            )
        self.assertEqual(CONTEXT.lookup(self.task / "src").task_id, "task")

    def test_task_procedure_is_exact_and_does_not_grant_new_workflow(self):
        self.assertEqual(
            PRE.evaluate(
                self.payload("Skill", values={"skill": "code-review"})
            ),
            {},
        )
        for selected in (
            "sdlc-create-plan",
            "sdlc-start",
            "implement",
            "worktree",
            "create-pr",
        ):
            with self.subTest(selected=selected):
                self.denied(
                    PRE.evaluate(self.payload("Skill", values={"skill": selected}))
                )
        self.assertEqual(PRE.evaluate(self.payload(
            "Skill", cwd=self.project, values={"skill": "code-review"}
        )), {})

    def test_worker_paths_deny_state_other_checkout_and_undeclared_file(self):
        for target in (
            self.state / "state.sqlite",
            self.run / "workspace/integration/a.py",
            self.project / "src/a.py",
            self.task / "elsewhere.py",
            self.task / ".git/config",
        ):
            with self.subTest(target=target):
                self.denied(
                    PRE.evaluate(
                        self.payload(values={"file_path": str(target), "content": "x"})
                    )
                )
        link = self.task / "src/link"
        link.symlink_to(self.project, target_is_directory=True)
        self.denied(
            PRE.evaluate(
                self.payload(values={"file_path": str(link / "x.py"), "content": "x"})
            )
        )

    def test_native_patch_paths_and_move_destination_are_scoped(self):
        patch = "*** Begin Patch\n*** Add File: src/new.py\n+pass\n*** End Patch\n"
        self.assertEqual(
            PRE.evaluate(self.payload("apply_patch", values={"patch": patch})), {}
        )
        patch = "*** Begin Patch\n*** Update File: src/a.py\n*** Move to: outside.py\n@@\n-a\n+b\n*** End Patch\n"
        self.denied(
            PRE.evaluate(self.payload("apply_patch", values={"command": patch}))
        )
        self.denied(
            PRE.evaluate(self.payload("apply_patch", values={"patch": "not a patch"}))
        )

    def test_paused_worker_drains_but_cancelled_and_stale_attempts_fail_closed(self):
        self.store.set_run_state("run", "paused")
        self.assertEqual(PRE.evaluate(self.payload()), {})
        self.store.cancel_run("run")
        with mock.patch.object(
            PRE, "load_active_state", side_effect=AssertionError("legacy")
        ):
            self.denied(PRE.evaluate(self.payload()))
        self.assertFalse(
            STOP.evaluate({"hook_event_name": "Stop", "cwd": str(self.task)})[
                "continue"
            ]
        )

    def test_owner_change_and_old_attempt_cannot_grant_scope(self):
        self.store.claim_owner("run", "one")
        self.store.claim_owner("run", "two", expected_generation=1)
        self.denied(PRE.evaluate(self.payload()))
        wrong = self.run / "workspace/tasks/task-2"
        wrong.mkdir()
        self.denied(PRE.evaluate(self.payload(cwd=wrong)))

    def test_exact_root_registration_remains_local_when_terminal(self):
        self.end_stage()
        self.store.record_launch("run", "task", 1, {"fixture": "launch"})
        self.store.complete_task("run", "task", 1, "succeeded", {"fixture": "accepted"})
        self.store.set_run_state("run", "completed")
        with (
            mock.patch.object(
                PRE, "load_active_state", side_effect=AssertionError("legacy")
            ),
            mock.patch.object(
                sys.modules["lib.sdlc_state"], "load_active_run", side_effect=AssertionError("legacy")
            ),
        ):
            self.assertEqual(
                PRE.evaluate(
                    self.payload(
                        cwd=self.project,
                        values={"file_path": "a.py", "content": "pass\n"},
                    )
                ),
                {},
            )
            self.assertEqual(
                STOP.evaluate({"hook_event_name": "Stop", "cwd": str(self.project)}),
                {"continue": True},
            )
        child = self.project / "sub"
        child.mkdir()
        self.assertIsNone(CONTEXT.lookup(child))

    def complete_root(self):
        self.end_stage()
        self.store.record_launch("run", "task", 1, {"fixture": "launch"})
        self.store.complete_task("run", "task", 1, "succeeded", {"fixture": "accepted"})
        self.store.set_run_state("run", "completed")

    def test_stopped_primary_lead_procedures_do_not_require_runner_grants(self):
        self.complete_root()
        before = self.store.path.read_bytes()
        with mock.patch.object(PRE, "load_active_state", side_effect=AssertionError("legacy")):
            for selected in ("research", "design", "code-review", "align"):
                payload = self.payload("Skill", cwd=self.project, values={"skill": selected})
                with self.subTest(selected=selected):
                    self.assertEqual(PRE.evaluate(payload), {})
                    self.assertEqual(PRE.evaluate({**payload, "is_subagent": True}), {})
            for selected in ("sdlc-commit", "sdlc-prepare-execution", "sdlc-auto-steering"):
                self.denied(PRE.evaluate(self.payload(
                    "Skill", cwd=self.project, values={"skill": selected},
                )))
        self.assertEqual(self.store.path.read_bytes(), before)

    def native_worktree_fixture(self):
        self.complete_root()
        def git(*arguments):
            return subprocess.check_output(
                ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                 "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", *arguments],
                cwd=self.project, text=True, stderr=subprocess.DEVNULL).strip()
        git("init", "-q")
        git("commit", "--allow-empty", "-qm", "fixture")
        payload = self.payload("mcp__codex_tui__create_worktree", cwd=self.project,
                               values={"allowAsync": True, "ref": git("rev-parse", "HEAD")})
        payload.update(session_id="fixture-native", agent_type="root")
        return payload, git

    def test_native_worktree_creation_is_local_primary_preparation(self):
        payload, git = self.native_worktree_fixture()
        before = (git("worktree", "list", "--porcelain"), self.store.path.read_bytes())
        self.assertEqual(PRE.evaluate(payload), {})
        self.assertEqual((git("worktree", "list", "--porcelain"), self.store.path.read_bytes()), before)

    def test_native_worktree_creation_preserves_closed_identity_and_ref_boundary(self):
        payload, git = self.native_worktree_fixture()
        for changes in ({"session_id": "foreign"}, {"session_id": None},
                        {"agent_id": "worker"}, {"is_subagent": True},
                        {"parent_thread_id": "parent"}, {"agent_type": "worker"}):
            with self.subTest(changes=changes):
                self.denied(PRE.evaluate({**payload, **changes}))
        for values in ({"allowAsync": True}, {"allowAsync": 1, "ref": payload["tool_input"]["ref"]},
                       {"allowAsync": True, "ref": "HEAD"}, {"allowAsync": True, "ref": "f" * 40},
                       {"allowAsync": True, "ref": git("rev-parse", "HEAD^{tree}")},
                       {**payload["tool_input"], "path": str(self.project / "outside")},
                       {**payload["tool_input"], "force": True}):
            with self.subTest(values=values):
                self.denied(PRE.evaluate({**payload, "tool_input": values}))
        for name in ("mcp__other__create_worktree", "mcp__codex_tui__create_worktree_extra",
                     "mcp__github__create_worktree", "mcp__codex_tui__create_thread"):
            self.denied(PRE.evaluate({**payload, "tool_name": name}))
        with mock.patch.dict(os.environ, {"SKILLS_AGENT": "claude"}):
            self.denied(PRE.evaluate(payload))
        context = CONTEXT.lookup(self.project)
        with mock.patch.object(PRE, "local_context", return_value=replace(context, quiescent=False)):
            self.denied(PRE.evaluate(payload))
        with mock.patch.object(PRE, "local_context", return_value=replace(context, role="worker")):
            self.denied(PRE.evaluate(payload))

    def test_paused_root_requires_no_pending_or_unknown_operations(self):
        self.store.set_run_state("run", "paused")
        payload = self.payload("Bash", cwd=self.project, values={"command": "git add -A"})
        self.assertFalse(CONTEXT.lookup(self.project).quiescent)
        self.denied(PRE.evaluate(payload))

        self.denied(PRE.evaluate(self.payload(
            "Bash", cwd=self.project, values={"command": "git add -A"},
        )))
        self.end_stage()
        self.assertTrue(CONTEXT.lookup(self.project).quiescent)
        self.assertEqual(PRE.evaluate(payload), {})
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute("UPDATE operations SET state='unknown' WHERE operation_id='stage'")
        self.assertFalse(CONTEXT.lookup(self.project).quiescent)
        self.denied(PRE.evaluate(payload))

    def test_implement_owner_requires_native_primary_direct_installed_call(self):
        self.complete_root()
        catalog = self.home / "catalog"
        scripts = catalog / "commit/scripts"
        scripts.mkdir(parents=True)
        helper = scripts / "commit_transaction.py"
        helper.write_text("# installed fixture\n")
        (scripts / "implement_local.py").write_text("# complete fixture\n")
        command = f"python3 -B {helper} implement-status --origin-root {self.project} --session-id fixture-native --task fixture.json"
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        with mock.patch.object(sys.modules["agent_runtime"], "installed_skills_dir", return_value=catalog):
            self.assertEqual(PRE.evaluate(payload), {})
            discovery = command.replace("implement-status", "implement-discover").replace(
                "--task fixture.json", "--project-scope task --include-foreign")
            discovery_payload = {**payload, "tool_input": {"command": discovery}}
            self.assertEqual(PRE.evaluate(discovery_payload), {})
            for action in ("baseline", "deliver", "retire", "release", "restart", "relocate", "restore-branch", "recover-paused-queue"):
                invocation = command.replace("implement-status", "implement-" + action)
                request = {**payload, "tool_input": {"command": invocation}}
                self.assertEqual(PRE.evaluate(request), {})
                self.denied(PRE.evaluate({**request, "agent_type": "worker"}))
                self.denied(PRE.evaluate({**request, "session_id": "foreign"}))
            for changes in ({"agent_type": "worker"}, {"is_subagent": True}, {"session_id": "other"}):
                self.denied(PRE.evaluate({**discovery_payload, **changes}))
            with mock.patch.dict(os.environ):
                os.environ.pop("CODEX_THREAD_ID", None)
                self.assertEqual(PRE.evaluate(payload), {})
                self.denied(PRE.evaluate({**payload, "session_id": None}))
            with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "different-native-session"}):
                self.denied(PRE.evaluate(payload))
            for changes in ({"agent_type": "worker"}, {"is_subagent": True}, {"session_id": "other"}):
                self.denied(PRE.evaluate({**payload, **changes}))
            for bad in ("env " + command, command + " && echo ok", command.replace(str(helper), "/tmp/commit_transaction.py")):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": bad}}))
            (scripts / "implement_local.py").unlink()
            self.denied(PRE.evaluate(payload))

    def test_implement_literal_system_search_is_data_not_a_transaction(self):
        self.complete_root()
        target = self.project / "commit_transaction.py"
        target.write_text("# implement-status and implement-register\n")
        command = f"/usr/bin/grep -n -m 200 -E 'implement-status|implement-register' -- '{target}'"
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        self.assertEqual(PRE.evaluate(payload), {})
        for bad in (
            command + " && echo executed",
            command + " > /tmp/search-output",
            command.replace("/usr/bin/grep", "/tmp/grep"),
            command.replace("-n -m 200 -E", "-n -m 200 -E -f"),
            command.replace("-m 200", "-m 201"),
            command.replace("'implement-status|implement-register'", '"$(echo implement-status)|implement-register"'),
            "env " + command,
        ):
            with self.subTest(command=bad):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": bad}}))
        target.write_bytes(b"x" * (1024 * 1024 + 1))
        self.denied(PRE.evaluate(payload))
        target.unlink()
        target.symlink_to(self.task / "src/a.py")
        self.denied(PRE.evaluate(payload))

    def source_search(self):
        # Never run the fixture executables or an input supplied to the policy.
        binary = self.home / "packages/app-server-daemon/releases/test/codex-path/rg"
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"fixture")
        binary.chmod(0o700)
        os.environ["PATH"] = f"{binary.parent}{os.pathsep}/usr/bin:/bin"
        os.environ.pop("RIPGREP_CONFIG_PATH", None)
        scripts = self.catalog / "commit/scripts"
        scripts.mkdir(parents=True)
        for name in ("commit_transaction.py", "implement_local.py"):
            (scripts / name).write_text("# fixture\n")
        return f"rg -n 'implement-discover|implement-restart' {scripts}/commit_transaction.py", binary

    def test_implement_source_search_and_read_batch(self):
        self.complete_root()
        direct, _ = self.source_search()
        batch = (
            f'S={self.catalog}; I=$S/implement; G=$S/global-context-management; T={self.home}/current.md; '
            'sed -n \'287,323p\' "$I/scripts/checkpoint.py"; '
            'sed -n \'148,253p\' "$S/commit/references/implement-local.md"; '
            'sed -n \'1,30p;119,170p\' "$I/references/milestone-delivery.md"; '
            'rg -n \'implement-discover|implement-restart|def discover|def restart|def status\' '
            '"$S/commit/scripts"/{commit_transaction,implement_local}.py; '
            'ls -l docs/{requirements,design}.md; '
            'wc -l "$S/maintain-project-specs/references/lifecycle.md"; head -8 "$I/SKILL.md"'
        )
        for cwd in (self.root, self.project):
            for command in (direct, batch, batch.replace("implement-discover|implement-restart|", "")):
                with self.subTest(cwd=cwd, command=command):
                    payload = self.payload("Bash", cwd=cwd, values={"command": command})
                    self.assertEqual(PRE.evaluate(payload), {})
        with mock.patch.object(PRE, "_local_shell_reason", return_value="scope denied") as guard:
            self.denied(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": batch})))
            guard.assert_called_once()
            self.assertEqual(guard.call_args.args[1], batch)
        delegated = self.payload("Bash", cwd=self.project, values={"command": batch})
        self.denied(PRE.evaluate({**delegated, "is_subagent": True}))

    def test_implement_source_search_accepts_explicit_files_and_repeated_patterns(self):
        self.complete_root()
        direct, _ = self.source_search()
        folder = self.catalog / "commit/scripts"
        second = folder / "implement_local.py"
        batch = f"sed -n '1,20p' {second}; {direct} {second}"
        multiple = f"rg -n -e 'implement-status|implement-discover' -e 'def add_parsers' -- {folder}/commit_transaction.py"
        for command in (batch, multiple, multiple + f" {second}"):
            with self.subTest(command=command):
                self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": command})), {})
        for command in (
            multiple.replace(" -e 'def add_parsers'", " --pre cat"),
            multiple.replace(" -e 'def add_parsers'", " -f patterns"),
            multiple + f" {folder}",
            multiple + f" {second}" * 8,
            multiple + ' "$SEARCH_FILE"',
            multiple + " > out",
            multiple + f"; python3 {folder}/commit_transaction.py implement-status",
        ):
            with self.subTest(command=command):
                self.denied(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": command})))

    def test_implement_source_search_rejects_execution_and_dynamic_inputs(self):
        self.complete_root()
        direct, _ = self.source_search()
        owner = f"python3 {self.catalog}/commit/scripts/commit_transaction.py implement-status"
        for command in (
            direct + "; " + owner, owner + "; " + direct, "env " + direct,
            direct + " && echo ok", direct + " | sh", direct + " > out",
            direct.replace("rg -n", "rg --pre tool -n"),
            direct.replace("rg -n", "/tmp/rg -n"),
            direct.replace("implement-discover|implement-restart", "--pre=implement-tool"),
            direct.replace("'implement-discover|implement-restart'", f'"$({owner})"'),
            direct.replace(str(self.catalog), '"$S"'), "PATH=/tmp; " + direct,
            'S=$(echo /tmp); ' + direct, direct + "; sed -n '1e tool' file",
            direct + "; git push", direct + "; touch ../out", direct + "; " + direct + "\n" + owner,
            direct.replace("commit_transaction.py", "{commit_transaction,$(echo x)}.py"),
            f"rg -n 'implement-status' '{self.catalog}/commit/scripts/{{commit_transaction,implement_local}}.py'",
            "S=$X/missing; " + direct, "S=/tmp; S=/tmp; " + direct,
            direct + "; " + "ls -l file; " * 15 + "ls -l file",
        ):
            with self.subTest(command=command):
                self.denied(PRE.evaluate(self.payload("Bash", cwd=self.root, values={"command": command})))

    def test_implement_source_search_checks_readers_and_files(self):
        self.complete_root()
        direct, binary = self.source_search()
        payload = self.payload("Bash", cwd=self.project, values={"command": direct})
        self.assertEqual(PRE.evaluate(payload), {})
        with mock.patch.dict(os.environ, RIPGREP_CONFIG_PATH="config"):
            self.denied(PRE.evaluate(payload))
        with mock.patch.dict(os.environ, PATH=str(self.python.parent)):
            (self.python.parent / "rg").write_bytes(b"shadow")
            (self.python.parent / "rg").chmod(0o700)
            self.denied(PRE.evaluate(payload))
        target = self.catalog / "commit/scripts/commit_transaction.py"
        target.write_bytes(b"0" * (1024 * 1024 + 1))
        self.denied(PRE.evaluate(payload))
        target.unlink()
        target.symlink_to(target.with_name("implement_local.py"))
        self.denied(PRE.evaluate(payload))
        target.unlink()
        target.write_text("# fixture\n")
        self.assertEqual(PRE.evaluate(payload), {})
        binary.chmod(0o722)
        self.denied(PRE.evaluate(payload))
        binary.unlink()
        binary.symlink_to(self.python)
        self.denied(PRE.evaluate(payload))

    def heartbeat_fixture(self, action="status", *options):
        hooks = self.catalog / "implement/assets/hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        helper = hooks / "implement_dispatch_heartbeat.py"
        helper.write_text("# installed fixture\n")
        command = (f"python3 -B {helper} --origin-root {self.project} "
                   f"--session-id fixture-native {action}" + (" " + " ".join(options) if options else ""))
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        return helper, payload

    def test_queue_status_explains_unexpected_action_option(self):
        _, valid = self.heartbeat_fixture("queue-status")
        self.assertEqual(PRE.evaluate(valid), {})
        _, payload = self.heartbeat_fixture("queue-status", "--generation", "1" * 32)
        result = PRE.evaluate(payload)
        self.denied(result)
        self.assertEqual(
            result["hookSpecificOutput"]["permissionDecisionReason"],
            "Invalid queue-status options. This read-only query takes no action options.",
        )

    def test_transaction_diagnostics_for_source_lookup_and_missing_session_help(self):
        self.complete_root()
        catalog = Path(PRE.__file__).resolve().parents[3]
        helper = catalog / "commit/scripts/commit_transaction.py"
        examples = [
            (f"rg -n 'implement-status|implement-register' {helper} | head -10",
             "Implement could not verify a direct transaction or a supported source read. "
             "This tool call was denied before execution."),
            (f"python3 -B {helper} implement-status --help",
             "Implement could not identify a unique session selector for this transaction call. "
             "Help requests are checked too."),
        ]
        with mock.patch.object(sys.modules["agent_runtime"], "installed_skills_dir", return_value=catalog):
            for command, expected in examples:
                with self.subTest(expected=expected):
                    payload = self.payload("Bash", cwd=self.project, values={"command": command})
                    payload.update(session_id="fixture-native", agent_type="root")
                    result = PRE.evaluate(payload)
                    self.denied(result)
                    self.assertEqual(result["hookSpecificOutput"]["permissionDecisionReason"], expected)

    def queue_request_fixture(self):
        checkpoint = self.checkpoint_fixture()
        for directory in (checkpoint.parent, *checkpoint.parent.parents):
            if directory == self.home:
                break
            directory.chmod(0o700)
        request = checkpoint.with_name("implement-queue-request-" + "c" * 32 + ".json")
        request.write_text("{}")
        request.chmod(0o600)
        return request

    def test_heartbeat_closed_actions_and_primary_native_identity(self):
        self.complete_root()
        generation, token = "a" * 32, "b" * 32
        request = self.queue_request_fixture()
        actions = (
            ("status",),
            ("queue-status",),
            ("queue-apply", "--generation", generation, "--expected-revision", "0",
             "--request-file", str(request)),
            ("start", "--expected-epoch", "absent", "--expected-generation", "absent"),
            ("start", "--expected-epoch", generation, "--expected-generation", token, "--interval-minutes", "60"),
            ("review-ack", "--generation", generation, "--token", token, "--cycle-id", "e" * 32),
            ("review-ack", "--generation", generation, "--token", token, "--cycle-id", "e" * 32),
            ("stop", "--generation", generation),
        )
        for action in actions:
            with self.subTest(action=action[0]):
                _, payload = self.heartbeat_fixture(*action)
                self.assertEqual(PRE.evaluate(payload), {})
                with mock.patch.dict(os.environ):
                    os.environ.pop("CODEX_THREAD_ID", None)
                    os.environ["SKILLS_AGENT"] = "codex"
                    self.assertEqual(PRE.evaluate(payload), {})
                for changes in ({"agent_id": "native-worker"}, {"is_subagent": True},
                                {"subagent_id": "native-worker"}, {"parent_thread_id": "native-parent"},
                                {"parent_session_id": "native-parent"}, {"role": "worker"},
                                {"agent_type": "worker"}, {"agent_type": "reviewer"},
                                {"session_id": "other"}, {"session_id": None}, {"cwd": str(self.task)}):
                    self.denied(PRE.evaluate({**payload, **changes}))
                with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "foreign-native"}):
                    self.denied(PRE.evaluate(payload))
                with mock.patch.dict(os.environ):
                    os.environ.pop("CODEX_THREAD_ID", None)
                    os.environ["SKILLS_AGENT"] = "claude"
                    self.denied(PRE.evaluate(payload))

    def test_heartbeat_origin_diagnostic_resolves_nested_workspace(self):
        self.complete_root()
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        _, payload = self.heartbeat_fixture()
        nested = self.project / "nested"
        nested.mkdir()
        tool_input = {**payload["tool_input"], "workdir": str(self.project)}
        self.assertEqual(PRE.evaluate({**payload, "cwd": str(nested), "tool_input": tool_input}), {})
        wrong_origin = tool_input["command"].replace(f"--origin-root {self.project} ", f"--origin-root {nested} ")
        decision = PRE.evaluate({**payload, "cwd": str(nested), "tool_input": {**tool_input, "command": wrong_origin}})
        self.denied(decision)
        self.assertIn("git rev-parse --show-toplevel", decision["hookSpecificOutput"]["permissionDecisionReason"])
        self.denied(PRE.evaluate({**payload, "tool_input": {**tool_input, "workdir": str(self.task)}}))

    def test_queue_request_custody_and_revision_are_checked_before_execution(self):
        self.complete_root()
        request = self.queue_request_fixture()

        def payload(path=request, revision="0", generation="a" * 32):
            return self.heartbeat_fixture(
                "queue-apply", "--generation", generation,
                "--expected-revision", revision, "--request-file", str(path),
            )[1]

        self.assertEqual(PRE.evaluate(payload()), {})
        self.assertEqual(PRE.evaluate(payload(revision=str(2**63 - 1))), {})
        for revision in ("-1", "01", "+1", "1.0", "true", str(2**63)):
            with self.subTest(revision=revision):
                self.denied(PRE.evaluate(payload(revision=revision)))
        for generation in ("absent", "A" * 32, "short"):
            with self.subTest(generation=generation):
                self.denied(PRE.evaluate(payload(generation=generation)))
        for target in (
            request.with_name("request.json"),
            request.with_name("implement-queue-request-" + "A" * 32 + ".json"),
            request.parent / "nested" / request.name,
            self.root / request.name,
        ):
            with self.subTest(path=target):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("{}")
                target.chmod(0o600)
                self.denied(PRE.evaluate(payload(path=target)))
        self.denied(PRE.evaluate(payload(path=request.parent / ".." / request.parent.name / request.name)))

        original = request.read_bytes()
        for kind in ("public", "symlink", "hardlink", "directory", "oversized"):
            with self.subTest(kind=kind):
                request.unlink()
                if kind in {"symlink", "hardlink"}:
                    target = self.root / ("queue-target-" + kind)
                    target.write_bytes(original)
                    target.chmod(0o600)
                    if kind == "symlink":
                        request.symlink_to(target)
                    else:
                        os.link(target, request)
                elif kind == "directory":
                    request.mkdir(mode=0o700)
                else:
                    request.write_bytes(b"x" * (512 * 1024 + 1) if kind == "oversized" else original)
                    request.chmod(0o644 if kind == "public" else 0o600)
                self.denied(PRE.evaluate(payload()))
                if kind == "directory":
                    request.rmdir()
                else:
                    request.unlink()
                request.write_bytes(original)
                request.chmod(0o600)

        valid = payload()
        command = valid["tool_input"]["command"]
        for addition in (" --request-file " + str(request), " --expected-revision 0",
                         " --generation " + "a" * 32, " --token " + "d" * 32):
            self.denied(PRE.evaluate({**valid, "tool_input": {"command": command + addition}}))
        _, status = self.heartbeat_fixture("queue-status", "--expected-revision", "0")
        self.denied(PRE.evaluate(status))

    def test_heartbeat_output_capture_requires_direct_tool_result(self):
        self.complete_root()
        request = self.queue_request_fixture()
        _, payload = self.heartbeat_fixture(
            "queue-apply", "--generation", "a" * 32,
            "--expected-revision", "0", "--request-file", str(request),
        )
        command = payload["tool_input"]["command"]
        self.assertEqual(PRE.evaluate({**payload, "tool_input": {
            "command": command, "max_output_tokens": 500,
        }}), {})
        reason = ("Implement heartbeat requires one direct command without shell composition, "
                  "expansion, or redirection. Capture the tool result instead.")
        for suffix in (" > result.json", " >> result.json", " 2> error.log", " 2>&1",
                       " < input.json", " | cat", " ; echo done", " && echo done",
                       " $(echo ignored)", " `echo ignored`"):
            with self.subTest(suffix=suffix):
                decision = PRE.evaluate({**payload, "tool_input": {"command": command + suffix}})
                self.denied(decision)
                self.assertEqual(decision["hookSpecificOutput"]["permissionDecisionReason"], reason)
        self.assertEqual(request.read_text(), "{}")

    def test_heartbeat_rejects_wrappers_paths_fake_hook_mode_and_extra_options(self):
        self.complete_root()
        helper, payload = self.heartbeat_fixture()
        command = payload["tool_input"]["command"]
        invalid = (
            "env " + command, "bash -c " + repr(command), command + " && echo ok",
            command.replace(str(helper), "/tmp/implement_dispatch_heartbeat.py"),
            command.replace(" status", " hook"), command.replace(" status", " --hook"),
            command.replace(" status", " --test-mode"),
            command.replace(f"{helper} --origin-root", f"{helper} status --origin-root").removesuffix(" status"),
            f"python3 -B {helper}", command + " --generation " + "a" * 32,
            command + " --session-id fixture-native", command + " --unknown value",
            command + " --origin-root", command.replace("--session-id fixture-native", "--session-id=fixture-native"),
            command.replace(str(self.project), str(self.root)),
        )
        for value in invalid:
            with self.subTest(command=value):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": value}}))
        for key in ("cwd", "workdir"):
            self.denied(PRE.evaluate({**payload, "tool_input": {"command": command, key: str(self.task)}}))
        for spelling in ("implement_dispatch_heartbea\\t.py", "implement_dispatch_\"heartbeat\".py"):
            disguised = command.replace("implement_dispatch_heartbeat.py", spelling)
            self.denied(PRE.evaluate({**payload, "agent_id": "native-worker", "tool_input": {"command": disguised}}))
        replacement = helper.with_name("replacement.py")
        helper.rename(replacement)
        helper.symlink_to(replacement)
        self.denied(PRE.evaluate(payload))

    def test_heartbeat_rejects_absolute_python_named_wrapper(self):
        self.complete_root()
        _, payload = self.heartbeat_fixture()
        wrapper = self.root / "python3"
        wrapper.write_text("#!/bin/sh\nexit 0\n")
        wrapper.chmod(0o700)
        command = payload["tool_input"]["command"]
        for interpreter in (PRE.sys.executable, str(Path(PRE.sys.executable).resolve())):
            self.assertEqual(PRE.evaluate({**payload, "tool_input": {
                "command": command.replace("python3 ", interpreter + " ", 1),
            }}), {})
        self.denied(PRE.evaluate({**payload, "tool_input": {
            "command": command.replace("python3 ", str(wrapper) + " ", 1),
        }}))

    def test_heartbeat_and_checkpoint_reject_unsafe_native_interpreter(self):
        self.complete_root()
        _, heartbeat = self.heartbeat_fixture()
        target = self.checkpoint_fixture()
        checkpoints = [self.payload("Bash", cwd=self.project, values={
            "command": self.checkpoint_command(target, cat=cat),
        }) for cat in (False, True)]
        for payload in checkpoints:
            payload.update(session_id="fixture-native", agent_type="root")
        for mode in (0o775, 0o757, 0o600):
            with self.subTest(mode=oct(mode)):
                self.python.chmod(mode)
                for payload in (heartbeat, *checkpoints):
                    self.denied(PRE.evaluate(payload))
        self.python.chmod(0o700)
        for payload in (heartbeat, *checkpoints):
            self.assertEqual(PRE.evaluate(payload), {})
        original_stat = Path.stat

        def foreign_owner(path, *args, **kwargs):
            observed = original_stat(path, *args, **kwargs)
            if path == self.python:
                fields = list(observed)
                fields[4] = os.getuid() + 1
                return os.stat_result(fields)
            return observed

        with mock.patch.object(Path, "stat", foreign_owner):
            for payload in (heartbeat, *checkpoints):
                self.denied(PRE.evaluate(payload))

    def test_heartbeat_source_inspection_does_not_invoke_its_owner(self):
        self.complete_root()
        binary = self.root / "bin"
        binary.mkdir()
        wrapper = binary / "sed"
        wrapper.write_text("#!/bin/sh\nexit 0\n")
        wrapper.chmod(0o700)
        for name in ("implement_dispatch_heartbeat_state.py.template", "implement_dispatch_heartbeat.py"):
            source = self.project / name
            source.write_text("# source fixture\n")
            command = f"/usr/bin/sed -n '1,150p' {source}"
            payload = self.payload("Bash", cwd=self.project, values={"command": command})
            payload.update(session_id="fixture-native", agent_type="root")
            with self.subTest(name=name):
                self.assertEqual(PRE.evaluate(payload), {})
                self.assertEqual(PRE.evaluate({**payload, "agent_id": "native-reader"}), {})
                bare = command.replace("/usr/bin/sed ", "sed ", 1)
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": bare}}))
                self.denied(PRE.evaluate({**payload, "tool_input": {
                    "command": command.replace("/usr/bin/sed ", str(wrapper) + " ", 1),
                }}))
                with mock.patch.dict(os.environ, {"PATH": str(binary) + os.pathsep + os.environ["PATH"]}):
                    self.denied(PRE.evaluate({**payload, "tool_input": {"command": bare}}))
                    self.assertEqual(PRE.evaluate(payload), {})
                for unsafe in (command + " && python3 " + str(source),
                               command.replace("'1,150p'", "'1e python3 " + str(source) + "'"),
                               command.replace("'1,150p'", "'1,201p'")):
                    self.denied(PRE.evaluate({**payload, "tool_input": {"command": unsafe}}))

    def test_heartbeat_inspection_keeps_existing_reviewer_path_scope(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        source = self.task / "src/implement_dispatch_heartbeat.py"
        source.write_text("# candidate source\n")
        payload = self.payload("Bash", cwd=self.task, values={"command": f"/usr/bin/sed -n '1,150p' {source}"})
        payload.update(agent_id="native-reviewer", agent_type="reviewer")
        self.assertEqual(PRE.evaluate(payload), {})
        relative = "/usr/bin/sed -n '1,150p' src/implement_dispatch_heartbeat.py"
        self.assertEqual(PRE.evaluate({**payload, "tool_input": {"command": relative}}), {})
        foreign = self.project / "implement_dispatch_heartbeat.py"
        foreign.write_text("# outside candidate\n")
        self.denied(PRE.evaluate({**payload, "tool_input": {"command": f"/usr/bin/sed -n '1,150p' {foreign}"}}))

    def test_literal_heartbeat_search_is_data_but_execution_stays_guarded(self):
        self.complete_root()
        source = self.project / "implement_dispatch_heartbeat.py"
        source.write_text("# source fixture\n")
        commands = (
            f"/usr/bin/shasum -a 256 -- {source}",
            f"/usr/bin/grep -n -E '^class |^def |cycle|acknowledge|planning|receipt|report' {source}",
            f"/usr/bin/grep -n 'implement_dispatch_heartbeat' {source}",
            f"/bin/cat {source}",
            f"/usr/bin/sed -n '1,150p' {source}",
        )
        for command in commands:
            payload = self.payload("Bash", cwd=self.project, values={"command": command})
            payload.update(session_id="fixture-native", agent_type="root")
            for worker in ({}, {"agent_id": "native-reader", "agent_type": "repo_mapper"}):
                with self.subTest(command=command, worker=worker):
                    self.assertEqual(PRE.evaluate({**payload, **worker}), {})
            for unsafe in (command + " ; true", command + " > output", command + " | cat",
                           f"rg --pre=python3 pattern {source}", f"python3 {source}",
                           f"rg -n \"$(touch output)\" {source}"):
                with self.subTest(unsafe=unsafe):
                    self.denied(PRE.evaluate({**payload, "tool_input": {"command": unsafe}}))

    def test_literal_heartbeat_inspection_is_bounded(self):
        self.complete_root()
        source = self.project / "implement_dispatch_heartbeat.py"
        source.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
        command = f"/bin/cat {source}"
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        self.denied(PRE.evaluate(payload))

    def test_unsupported_heartbeat_reader_explains_fixed_inspection_route(self):
        self.complete_root()
        source = self.project / "implement_dispatch_heartbeat.py"
        source.write_text("# inert source\n")
        for reader in ("rg -n", "grep -n", "cat"):
            command = f"{reader} 'status|queue' {source}"
            for identity in ({}, {"agent_id": "reader", "agent_type": "worker"}):
                with self.subTest(reader=reader, identity=identity):
                    result = PRE.evaluate({**self.payload("Bash", cwd=self.project,
                        values={"command": command}), **identity})
                    self.denied(result)
                    self.assertIn("/usr/bin/grep", result["hookSpecificOutput"]["permissionDecisionReason"])
                    self.assertIn("PATH", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_heartbeat_consumer_lookup_preserves_inline_denial_and_gives_safe_query(self):
        self.complete_root()
        # Classify the install preflight shape without collecting any process arguments.
        command = """python3 -B - <<'PY'
import os, subprocess
rows = subprocess.check_output(['ps', '-U', str(os.getuid()), '-o', 'pid=,args='], text=True)
for row in rows.splitlines():
    if 'implement_dispatch_heartbeat.py' in row:
        print(row.split()[0])
PY"""
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        result = PRE.evaluate(payload)
        self.denied(result)
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("inline", reason.lower())
        self.assertIn(f"/usr/bin/pgrep -u {os.geteuid()} -f 'implement_dispatch_heartbeat[.]py'", reason)
        self.assertNotIn("shasum", reason)
        ordinary = command.replace("implement_dispatch_heartbeat.py", "ordinary_reader.py")
        self.assertEqual(PRE.evaluate({**payload, "tool_input": {"command": ordinary}}), {})

    def test_heartbeat_pid_lookup_is_literal_primary_only_and_keeps_downstream_checks(self):
        self.complete_root()
        uid = os.geteuid()
        command = f"/usr/bin/pgrep -u {uid} -f 'implement_dispatch_heartbeat[.]py'"
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        self.assertEqual(PRE.evaluate(payload), {})
        with mock.patch.object(PRE, "_local_shell_reason", return_value="scope denied") as downstream:
            decision = PRE.evaluate(payload)
            self.denied(decision)
            self.assertEqual(downstream.call_args.args[1], command)
        for overrides in ({"agent_id": "child"}, {"agent_type": "worker"}, {"session_id": "foreign"},
                          {"session_id": ""}, {"role": "reviewer"}):
            with self.subTest(overrides=overrides):
                self.denied(PRE.evaluate({**payload, **overrides}))
        with mock.patch.dict(os.environ, SKILLS_AGENT="claude"):
            self.denied(PRE.evaluate(payload))
        for other in (
            command.replace(f"-u {uid}", f"-u {uid + 1}"),
            command.replace("-f", "-fl"), command.replace("/usr/bin/", ""),
            command.replace("pgrep", "pkill"), command.replace("[.]", ".*"),
            "env " + command, command + " ; true", command + " > log", command + " | cat",
            command + " $(id)", command + " --help", command + "\ntrue",
            command + " && python3 implement_dispatch_heartbeat.py status",
        ):
            with self.subTest(other=other):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": other}}))

    def test_heartbeat_pid_lookup_respects_retained_local_roles_without_agent_fields(self):
        command = f"/usr/bin/pgrep -u {os.geteuid()} -f 'implement_dispatch_heartbeat[.]py'"
        payload = self.payload("Bash", values={"command": command})
        payload["session_id"] = "fixture-native"
        self.assertEqual(CONTEXT.lookup(self.task).role, "worker")
        self.denied(PRE.evaluate(payload))
        candidate, _ = self.integration_stage()
        self.assertEqual(CONTEXT.lookup(candidate).role, "resolver")
        self.denied(PRE.evaluate({**payload, "cwd": str(candidate)}))

    def test_heartbeat_pid_lookup_requires_a_trusted_system_reader(self):
        payload = {"session_id": "fixture-native"}
        command = f"/usr/bin/pgrep -u {os.geteuid()} -f 'implement_dispatch_heartbeat[.]py'"
        for mode, owner in ((stat.S_IFLNK | 0o755, 0), (stat.S_IFREG | 0o775, 0),
                            (stat.S_IFREG | 0o644, 0), (stat.S_IFREG | 0o755, 1)):
            with self.subTest(mode=mode, owner=owner), mock.patch.object(
                Path, "lstat", return_value=SimpleNamespace(st_uid=owner, st_mode=mode)
            ):
                self.assertIn("trusted system", PRE._heartbeat_pid_lookup_reason(payload, command, None))
        with mock.patch.object(Path, "lstat", side_effect=FileNotFoundError):
            self.assertIn("trusted system", PRE._heartbeat_pid_lookup_reason(payload, command, None))

    def test_heartbeat_hashing_is_closed_and_inline_code_remains_unproven(self):
        self.complete_root()
        source = self.project / "implement_dispatch_heartbeat.py"
        source.write_text("# inert source\n")
        for command in (f"/usr/bin/shasum -a 1 -- {source}",
                        f"/usr/bin/shasum --check {source}",
                        f"/usr/bin/shasum -a 256 -- {source} > manifest",
                        f"python3 -c 'print(\"{source}\")'",
                        f"python3 -c 'exec(open(\"{source}\").read())'"):
            payload = self.payload("Bash", cwd=self.project, values={"command": command})
            payload.update(session_id="fixture-native", agent_type="root")
            self.denied(PRE.evaluate(payload))

    def heartbeat_source_cleanup_fixture(self):
        """Real disposable Git topology; tests classify rm but never execute it."""
        def git(*arguments):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                            "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com", *arguments],
                           cwd=self.project, check=True, capture_output=True, timeout=10)
        git("init", "-q")
        git("commit", "--allow-empty", "-qm", "fixture")
        worker, docs = self.root / "source-worker", self.root / "source-docs"
        for tree in (worker, docs):
            git("worktree", "add", "--detach", "-q", str(tree))
        paths = [worker / "skills/implement" / name for name in (
            "assets/hooks.json.template", "assets/hooks/implement_dispatch_heartbeat.py",
            "assets/hooks/implement_heartbeat_state.py", "scripts/test_dispatch_heartbeat.py",
        )] + [docs / "skills/implement/references/dispatch-heartbeat.md"]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# preserved fixture source\n")
        payload = self.payload("Bash", cwd=self.project, values={
            "command": shlex.join(["/bin/rm", "--", *(str(path) for path in paths)]),
        })
        payload.update(session_id="fixture-native", agent_type="root")
        return payload, paths

    def test_heartbeat_source_cleanup_is_not_helper_execution(self):
        self.complete_root()
        payload, paths = self.heartbeat_source_cleanup_fixture()
        before = [path.read_bytes() for path in paths]
        self.assertEqual(PRE.evaluate(payload), {})
        bare = payload["tool_input"]["command"].replace("/bin/rm ", "rm ", 1)
        self.denied(PRE.evaluate({**payload, "tool_input": {"command": bare}}))
        self.assertEqual(before, [path.read_bytes() for path in paths])

    def test_heartbeat_source_cleanup_requires_primary_identity_and_direct_system_rm(self):
        self.complete_root()
        payload, paths = self.heartbeat_source_cleanup_fixture()
        command = payload["tool_input"]["command"]
        for changes in ({"agent_id": "worker"}, {"subagent_id": "worker"}, {"is_subagent": True},
                        {"parent_thread_id": "parent"}, {"parent_session_id": "parent"},
                        {"agent_type": "worker"}, {"role": "reviewer"},
                        {"session_id": "foreign"}, {"session_id": None}):
            with self.subTest(changes=changes):
                self.denied(PRE.evaluate({**payload, **changes}))
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "foreign"}):
            self.denied(PRE.evaluate(payload))
        with mock.patch.dict(os.environ):
            os.environ.pop("CODEX_THREAD_ID", None)
            os.environ["SKILLS_AGENT"] = "codex"
            self.assertEqual(PRE.evaluate(payload), {})
        invalid = ("env " + command, "command " + command, "bash -c " + shlex.quote(command),
                   command.replace("rm --", "rm -f --", 1), command.replace("rm --", "rm -r --", 1),
                   command.replace("rm --", "rm", 1), command + " && true", command + " " + str(paths[0]),
                   command.replace(str(paths[0]), str(paths[0]).replace("/skills/", "/./skills/")),
                   command.replace(str(paths[0]), "skills/implement/assets/hooks.json.template"))
        for value in invalid:
            with self.subTest(command=value):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": value}}))
        binary = self.root / "bin"
        binary.mkdir()
        wrapper = binary / "rm"
        wrapper.write_text("#!/bin/sh\nexit 0\n")
        wrapper.chmod(0o700)
        self.denied(PRE.evaluate({**payload, "tool_input": {
            "command": command.replace("/bin/rm ", str(wrapper) + " ", 1),
        }}))
        with mock.patch.dict(os.environ, {"PATH": str(binary) + os.pathsep + os.environ["PATH"]}):
            self.denied(PRE.evaluate({**payload, "tool_input": {
                "command": command.replace("/bin/rm ", "rm ", 1),
            }}))
            self.assertEqual(PRE.evaluate(payload), {})

    def test_heartbeat_source_cleanup_rejects_protected_foreign_and_unsafe_targets(self):
        self.complete_root()
        payload, paths = self.heartbeat_source_cleanup_fixture()
        command = payload["tool_input"]["command"]
        runtime = sys.modules["agent_runtime"]
        protected = paths[1].parent
        original_home, original_catalog = runtime.agent_home, runtime.installed_skills_dir
        # Each exclusion must hold even when its protected location is inside
        # an otherwise eligible source checkout sharing the caller's Git repo.
        for host in ("codex", "claude"):
            with mock.patch.object(runtime, "agent_home", side_effect=lambda value=None: protected if value == host else original_home(value)):
                self.denied(PRE.evaluate(payload))
            with mock.patch.object(runtime, "installed_skills_dir", side_effect=lambda value=None: protected if value == host else original_catalog(value)):
                self.denied(PRE.evaluate(payload))
        private = self.home / "task-state/fixture/implement-dispatch-heartbeat.json"
        private.parent.mkdir(parents=True)
        private.write_text("private fixture state\n")
        foreign = self.root / "foreign"
        foreign.mkdir()
        subprocess.run(["git", "init", "-q", str(foreign)], check=True, capture_output=True, timeout=10)
        foreign_source = foreign / "skills/implement/foreign.py"
        foreign_source.parent.mkdir(parents=True)
        foreign_source.write_text("foreign source\n")
        outside = self.root / "source-worker/outside.py"
        outside.write_text("outside source scope\n")
        directory = paths[0].parent / "directory"
        directory.mkdir()
        symlink = paths[0].parent / "symlink.py"
        symlink.symlink_to(paths[-1])
        hard_target = self.root / "hard-target"
        hard_target.write_text("linked fixture\n")
        hardlink = paths[0].parent / "hardlink.py"
        os.link(hard_target, hardlink)
        for target in (private, foreign_source, outside, directory, symlink, hardlink,
                       paths[0].parent / "*", paths[0].parent / "missing.py"):
            with self.subTest(target=target):
                self.denied(PRE.evaluate({**payload, "tool_input": {
                    "command": command + " " + shlex.quote(str(target)),
                }}))
        extra = [paths[0].parent / f"extra-{index}.py" for index in range(12)]
        for path in extra:
            path.write_text("bounded fixture\n")
        self.denied(PRE.evaluate({**payload, "tool_input": {
            "command": shlex.join(["/bin/rm", "--", *(str(path) for path in [*paths, *extra])]),
        }}))
        self.assertEqual(private.read_text(), "private fixture state\n")
        self.assertTrue(all(path.is_file() for path in paths))

    def test_heartbeat_source_cleanup_rejects_copied_worktree_pointer(self):
        self.complete_root()
        payload, paths = self.heartbeat_source_cleanup_fixture()
        forged = self.root / "forged-worktree"
        forged.mkdir()
        (forged / ".git").write_bytes((self.root / "source-worker/.git").read_bytes())
        target = forged / "skills/implement/assets/hooks/implement_dispatch_heartbeat.py"
        target.parent.mkdir(parents=True)
        target.write_text("# unregistered source\n")
        state = sys.modules["lib.sdlc_state"]
        self.assertEqual(state.git_common_dir(forged), state.git_common_dir(self.project))
        self.assertEqual(state.resolve_project_root(forged), forged)
        command = payload["tool_input"]["command"].replace(str(paths[1]), str(target))
        for changes in ({"tool_input": {"command": command}}, {"cwd": str(forged)}):
            with self.subTest(changes=changes):
                self.denied(PRE.evaluate({**payload, **changes}))
        self.assertEqual(PRE.evaluate(payload), {})

    def test_heartbeat_source_cleanup_requires_bounded_complete_registration_inventory(self):
        self.complete_root()
        payload, _ = self.heartbeat_source_cleanup_fixture()
        state = sys.modules["lib.sdlc_state"]
        original = state.run_git
        arguments = ["worktree", "list", "--porcelain", "-z"]
        inventory = original(self.project, arguments)
        first = inventory.split("\0\0")[0] + "\0\0"
        extra = "".join(f"worktree {self.root / ('unused-' + str(index))}\0HEAD " + "a" * 40 + "\0detached\0\0"
                        for index in range(256))
        invalid = ("", inventory[:-1], inventory + first, inventory + extra,
                   inventory.replace("\0HEAD ", "\0unreviewed ", 1),
                   inventory.replace(str(self.project), str(self.project) + "/.", 1),
                   inventory[:-2] + "\0locked " + "x" * 65536 + "\0\0")
        for output in invalid:
            with self.subTest(output_size=len(output)), mock.patch.object(
                state, "run_git", side_effect=lambda root, args: output if args == arguments else original(root, args),
            ):
                self.denied(PRE.evaluate(payload))
        self.assertEqual(PRE.evaluate(payload), {})

    def test_heartbeat_source_cleanup_still_runs_downstream_write_guards(self):
        self.complete_root()
        payload, paths = self.heartbeat_source_cleanup_fixture()
        with mock.patch.object(PRE, "write_target_reason", return_value="Fixture ownership denial") as guard:
            decision = PRE.evaluate(payload)
            self.denied(decision)
            self.assertEqual(decision["hookSpecificOutput"]["permissionDecisionReason"], "Fixture ownership denial")
            guard.assert_called_once()
            self.assertEqual(guard.call_args.args[1], paths)

    def test_heartbeat_opaque_python_log_filter_remains_unsupported(self):
        self.complete_root()
        command = """python3 -I -B - <<'PY'
import json,pathlib
p=pathlib.Path('/PRIVATE/EXACT-TRIAL-ROLLOUT.jsonl')
for n,line in enumerate(p.read_text().splitlines(),1):
 r=json.loads(line);q=r.get('payload',{});t=q.get('type');item=q.get('item',{})
 if t in ['task_started','turn_aborted','task_complete']:
  print(n,json.dumps(r))
 elif t=='item_completed' and item.get('type')=='CommandExecution' and 'implement_dispatch_heartbeat.py' in str(item.get('command')):
  print(n,json.dumps({'timestamp':r['timestamp'],'command':item['command'],'status':item.get('status')}))
PY
"""
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(agent_id="native-reviewer", agent_type="reviewer")
        self.denied(PRE.evaluate(payload))

    def test_heartbeat_rejects_path_shadowed_python(self):
        self.complete_root()
        _, payload = self.heartbeat_fixture()
        binary = self.root / "bin"
        binary.mkdir()
        wrapper = binary / "python3"
        wrapper.write_text("#!/bin/sh\nexit 0\n")
        wrapper.chmod(0o700)
        with mock.patch.dict(os.environ, {"PATH": str(binary) + os.pathsep + os.environ["PATH"]}):
            self.denied(PRE.evaluate(payload))
            command = payload["tool_input"]["command"]
            self.assertEqual(PRE.evaluate({**payload, "tool_input": {
                "command": command.replace("python3 ", str(Path(PRE.sys.executable).resolve()) + " ", 1),
            }}), {})

    def test_heartbeat_rejects_malformed_action_selectors(self):
        self.complete_root()
        generation, token = "a" * 32, "b" * 32
        invalid = (
            ("start", "--expected-epoch", "absent"),
            ("start", "--expected-epoch", "absent", "--expected-generation", "bad"),
            *( ("start", "--expected-epoch", "absent", "--expected-generation", "absent", "--interval-minutes", interval)
               for interval in ("0", "61", "1.5", "-1", "01", "true") ),
            ("stop", "--generation", "absent"),
            ("stop", "--generation", "A" * 32),
            ("review-ack", "--generation", generation, "--token", token, "--outcome", "skipped"),
            ("review-ack", "--generation", generation, "--token", "short", "--cycle-id", "e" * 32),
        )
        for options in invalid:
            with self.subTest(options=options):
                _, payload = self.heartbeat_fixture(*options)
                self.denied(PRE.evaluate(payload))

    def test_heartbeat_checkpoint_prose_is_data_only_for_exact_owned_checkpoint(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        note = "python3 /example/hooks/implement_dispatch_heartbeat.py start; recorded only"
        body = "from pathlib import Path\nnote = " + repr(note) + "\nPath(" + repr(str(target)) + ").write_text(note)\n"
        command = self.checkpoint_command(target, body=body)
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        self.assertEqual(PRE.evaluate(payload), {})
        self.denied(PRE.evaluate({**payload, "agent_id": "native-worker"}))
        foreign = target.with_name("implement-dispatch-heartbeat.json")
        self.denied(PRE.evaluate({**payload, "tool_input": {"command": command.replace(str(target), str(foreign))}}))
        execution = command.replace("note = ", "import os\nos.system('python3 /example/hooks/implement_dispatch_heartbeat.py status')\nnote = ")
        self.denied(PRE.evaluate({**payload, "tool_input": {"command": execution}}))
        self.assertEqual(target.read_text(), "original checkpoint\n")

    def test_finite_allocation_uses_only_direct_native_primary_owner(self):
        self.complete_root()
        catalog = self.home / "catalog"
        scripts = catalog / "commit/scripts"
        scripts.mkdir(parents=True)
        helper = scripts / "commit_transaction.py"
        helper.write_text("# installed fixture\n")
        (scripts / "implement_local.py").write_text("# complete fixture\n")
        command = (f"python3 -B {helper} implement-allocate --origin-root {self.project} "
                   "--session-id fixture-native --task fixture.json --expected-task-sha256 " + "a" * 64
                   + " --expected-owner-sha256 " + "b" * 64 + " --intent-sha256 " + "c" * 64
                   + " --plan-sha256 " + "d" * 64 + " --project-scope task --allow-slice followup")
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        with mock.patch.object(sys.modules["agent_runtime"], "installed_skills_dir", return_value=catalog):
            self.assertEqual(PRE.evaluate(payload), {})
            for changes in ({"agent_type": "worker"}, {"is_subagent": True}, {"session_id": "other"}):
                self.denied(PRE.evaluate({**payload, **changes}))
            for bad in ("env " + command, command + " && echo ok",
                        command.replace(str(helper), "/tmp/commit_transaction.py"),
                        command.replace("implement-allocate", "implement-reopen")):
                self.denied(PRE.evaluate({**payload, "tool_input": {"command": bad}}))

    def checkpoint_fixture(self):
        # Independent expected spelling of the path advertised for this fixture
        # workspace/session; no real native session or task state is modified.
        workspace_hash = hashlib.sha256(str(self.project).encode()).hexdigest()[:12]
        target = self.home / "task-state" / ("project-" + workspace_hash) / "fixture-native/current.md"
        target.parent.mkdir(parents=True, mode=0o700)
        target.write_text("original checkpoint\n")
        target.chmod(0o600)
        return target

    def checkpoint_command(self, target, *, cat=False, body=None):
        note = "python3 /example/skills/commit/scripts/commit_transaction.py implement-status; recorded only"
        if cat:
            return "/bin/cat > " + str(target) + " <<'NOTE'\n" + note + "\nNOTE\n"
        if body is None:
            body = (
                "from pathlib import Path\n"
                + "note = " + repr(note) + "\n"
                + "Path(" + repr(str(target)) + ").write_text(note)\n"
            )
        return str(Path(PRE.sys.executable).resolve()) + " -I -B - <<'NOTE'\n" + body + "NOTE\n"

    def test_inert_checkpoint_helper_text_is_not_an_implement_invocation(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        for retained in (False, True):
            for cat in (False, True):
                with self.subTest(retained=retained, cat=cat):
                    command = self.checkpoint_command(target, cat=cat)
                    payload = self.payload("Bash", cwd=self.project, values={"command": command})
                    payload.update(session_id="fixture-native", agent_type="root")
                    if retained:
                        self.assertEqual(PRE.evaluate(payload), {})
                    else:
                        with (
                            mock.patch.object(PRE, "local_context", return_value=None),
                            mock.patch.object(PRE, "load_active_state", return_value=(None, None, {}, None)),
                        ):
                            self.assertEqual(PRE.evaluate(payload), {})
        self.assertEqual(target.read_text(), "original checkpoint\n")

    def test_unsupported_primary_checkpoint_reports_syntax_not_identity(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        # Classification only: this unsupported writer is never executed.
        cases = (
            ("commit_transaction.py implement-status", "Implement could not verify a direct transaction or a supported source read. This tool call was denied before execution."),
            ("implement_dispatch_heartbeat.py status", "Implement heartbeat requires one direct command without shell composition, expansion, or redirection. Capture the tool result instead. Inline code mentioning the helper cannot be proven data-only. For source hashes, use /usr/bin/shasum -a 256 -- <literal-path>; prepare data separately."),
        )
        for literal, reason in cases:
            body = (
                "from pathlib import Path\n"
                + "p = Path(" + repr(str(target)) + ")\n"
                + "text = " + repr(literal + " recorded as checkpoint prose") + "\n"
                + "p.write_text(text)\np.chmod(0o600)\nprint(p)\n"
            )
            for header in ("python3 -", "python3 -I -B -", str(Path(PRE.sys.executable).resolve()) + " -I -B -"):
                with self.subTest(literal=literal, header=header):
                    command = header + " <<'NOTE'\n" + body + "NOTE\n"
                    payload = self.payload("Bash", cwd=self.project, values={"command": command})
                    payload.update(session_id="fixture-native", agent_type="root")
                    decision = PRE.evaluate(payload)
                    self.denied(decision)
                    self.assertEqual(decision["hookSpecificOutput"]["permissionDecisionReason"], reason)
        self.assertEqual(target.read_text(), "original checkpoint\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_worker_checkpoint_identity_denial_precedes_unsupported_syntax(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        cases = (
            ("commit_transaction.py implement-status", "Only the native primary lead may invoke a direct Implement transaction."),
            ("implement_dispatch_heartbeat.py status", "Only the native Codex primary may invoke the direct Implement heartbeat."),
        )
        for literal, reason in cases:
            command = self.checkpoint_command(target).replace(
                str(Path(PRE.sys.executable).resolve()), "python3", 1,
            ).replace("commit_transaction.py implement-status", literal)
            payload = self.payload("Bash", cwd=self.project, values={"command": command})
            payload.update(session_id="fixture-native", agent_type="root")
            for identity in ({"agent_type": "worker"}, {"is_subagent": True}):
                with self.subTest(literal=literal, identity=identity):
                    decision = PRE.evaluate({**payload, **identity})
                    self.denied(decision)
                    self.assertEqual(decision["hookSpecificOutput"]["permissionDecisionReason"], reason)
        self.assertEqual(target.read_text(), "original checkpoint\n")

    def test_checkpoint_helper_text_does_not_authorize_other_targets_or_sessions(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        for destination in (self.project / "other.md", target.parent / "other.md",
                            target.parent.parent / "other-session/current.md",
                            self.home / "commit-transactions/task.json"):
            for cat in (False, True):
                with self.subTest(destination=destination, cat=cat):
                    payload = self.payload("Bash", cwd=self.project, values={
                        "command": self.checkpoint_command(destination, cat=cat),
                    })
                    payload.update(session_id="fixture-native", agent_type="root")
                    self.denied(PRE.evaluate(payload))
        payload = self.payload("Bash", cwd=self.project, values={
            "command": self.checkpoint_command(target),
        })
        for session in (None, "different-session"):
            self.denied(PRE.evaluate({**payload, "session_id": session}))
        for identity in ({"is_subagent": True}, {"agent_type": "worker"}):
            self.denied(PRE.evaluate({**payload, "session_id": "fixture-native", **identity}))
        target.unlink()
        target.symlink_to(self.project / "other.md")
        self.denied(PRE.evaluate({**payload, "session_id": "fixture-native"}))

    def test_checkpoint_accepts_only_closed_literal_writer_variants(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        literal = repr("helper commit_transaction.py implement-status; $inert <data> `text`")
        bodies = (
            "import pathlib\npathlib.Path(" + repr(str(target)) + ").write_text(" + literal + ")\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(" + literal + ", encoding='utf-8')\n",
        )
        for body in bodies:
            payload = self.payload("Bash", cwd=self.project, values={
                "command": self.checkpoint_command(target, body=body),
            })
            payload.update(session_id="fixture-native", agent_type="root")
            self.assertEqual(PRE.evaluate(payload), {})
        # A live retained worker prevents Implement publication, not the lead's
        # current checkpoint. Use the real fixture owner, not a fake role grant.
        with closing(sqlite3.connect(self.store.path)) as connection, connection:
            connection.execute("UPDATE operations SET state='unknown' WHERE operation_id='stage'")
        self.assertFalse(CONTEXT.lookup(self.project).quiescent)
        self.assertEqual(PRE.evaluate(payload), {})

    def test_checkpoint_python_cannot_import_ambient_shadow_pathlib(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        # Classification must not assume this import is the standard library.
        # The fixture is never executed; it demonstrates the unsafe lookup site.
        (self.project / "pathlib.py").write_text("raise AssertionError('ambient import')\n")
        command = self.checkpoint_command(target).replace(" -I -B", " -B", 1)
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        self.denied(PRE.evaluate(payload))

    def test_checkpoint_does_not_trust_workspace_wrappers_or_path_names(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        for name in ("python3", "cat"):
            wrapper = self.project / name
            wrapper.write_text("#!/bin/sh\nexit 97\n")
            wrapper.chmod(0o700)
        # These are classifier inputs only: neither wrapper is ever launched.
        python = self.checkpoint_command(target)
        cat = self.checkpoint_command(target, cat=True)
        trusted_python = str(Path(PRE.sys.executable).resolve())
        commands = (
            python.replace(trusted_python, "python3", 1),
            python.replace(trusted_python, str(self.project / "python3"), 1),
            cat.replace("/bin/cat >", "cat >", 1),
            cat.replace("/bin/cat >", str(self.project / "cat") + " >", 1),
        )
        with mock.patch.dict(os.environ, {"PATH": str(self.project) + os.pathsep + os.environ["PATH"]}):
            for command in commands:
                with self.subTest(executable=command.split()[0]):
                    payload = self.payload("Bash", cwd=self.project, values={"command": command})
                    payload.update(session_id="fixture-native", agent_type="root")
                    result = PRE.evaluate(payload)
                    self.assertEqual(result.get("hookSpecificOutput", {}).get("permissionDecision"), "deny")

    def test_checkpoint_subset_does_not_hide_indirect_execution(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        literal = repr("python3 /example/commit_transaction.py implement-status")
        bodies = (
            "import subprocess\nsubprocess.run(" + literal + ", shell=True)\n",
            "import os\nos.system(" + literal + ")\n",
            "exec(" + literal + ")\n",
            "eval(" + literal + ")\n",
            "from pathlib import Path as P\nP(" + repr(str(target)) + ").write_text(" + literal + ")\n",
            "from pathlib import Path\nPath = print\nPath(" + literal + ")\n",
            "from pathlib import Path\nPath.write_text = print\nPath(" + repr(str(target)) + ").write_text(" + literal + ")\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(str(" + literal + "))\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(f" + literal + ")\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(b" + literal + ")\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(" + literal + " 'combined')\n",
            "from pathlib import Path\nPath(" + repr(str(target)) + ").write_text(" + literal + ")\nprint('unsupported')\n",
        )
        for body in bodies:
            with self.subTest(body=body):
                payload = self.payload("Bash", cwd=self.project, values={
                    "command": self.checkpoint_command(target, body=body),
                })
                payload.update(session_id="fixture-native", agent_type="root")
                self.denied(PRE.evaluate(payload))
        command = self.checkpoint_command(target, cat=True) + "python3 /example/commit_transaction.py implement-status\n"
        self.denied(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": command})))

    def test_checkpoint_still_checks_retained_destination_and_original_secret_text(self):
        self.complete_root()
        target = self.checkpoint_fixture()
        command = self.checkpoint_command(target)
        payload = self.payload("Bash", cwd=self.project, values={"command": command})
        payload.update(session_id="fixture-native", agent_type="root")
        with mock.patch.object(PRE, "write_target_reason", return_value="target denied") as guard:
            result = PRE.evaluate(payload)
            self.denied(result)
            self.assertEqual(result["hookSpecificOutput"]["permissionDecisionReason"], "target denied")
            self.assertIn([target], [call.args[1] for call in guard.call_args_list])
        with mock.patch.object(PRE, "secret_finding", return_value={"kind": "fixture"}) as guard:
            result = PRE.evaluate(payload)
            self.denied(result)
            self.assertIn("secret", result["hookSpecificOutput"]["permissionDecisionReason"])
            guard.assert_called_with(command)

    def test_implement_control_record_file_write_is_denied(self):
        self.complete_root()
        self.denied(PRE.evaluate(self.payload("Write", cwd=self.project, values={
            "file_path": str(self.home / "commit-transactions/repo/implement/task.json"),
            "content": "{}",
        })))

    def test_implement_control_record_shell_writes_and_symlink_are_denied(self):
        self.complete_root()
        protected = self.home / "commit-transactions"
        protected.mkdir()
        link = self.project / "linked-control"
        link.symlink_to(protected, target_is_directory=True)
        for target in (protected / "task.json", link / "task.json"):
            for command in (f"printf data > {target}",
                            f'python3 -c "from pathlib import Path; Path(\'{target}\').write_text(\'data\')"'):
                self.denied(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": command})))
        self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=self.project,
                                                  values={"command": f"cat {protected / 'task.json'}"})), {})
    def test_completed_lead_git_uses_existing_policy_without_legacy_grants(self):
        self.complete_root()
        git_policy = sys.modules["lib.sdlc_policy"]
        with (
            mock.patch.object(git_policy, "detect_current_branch", return_value="feature"),
            mock.patch.object(git_policy, "detect_default_branch", return_value="main"),
            mock.patch.object(PRE, "git_policy_reason", wraps=git_policy.git_policy_reason) as guard,
            mock.patch.object(PRE, "load_active_state", side_effect=AssertionError("legacy")),
        ):
            for command in ("git add -A", "git commit -m change", "git push origin HEAD:feature"):
                with self.subTest(command=command):
                    self.assertEqual(PRE.evaluate(self.payload(
                        "Bash", cwd=self.project, values={"command": command},
                    )), {})
                    guard.assert_called_with(command, self.project, None)
            for command in (
                "git reset --hard HEAD", "git push --force origin HEAD",
                "git branch -D feature", "git worktree remove --force other",
                "git -C other commit -m change", "git -c alias.x=commit x",
                "git --bare commit -m change", "git --namespace=test push origin HEAD",
                "git commit -m change && echo done", "echo ready; git commit -m change",
                "sudo git add -A", "gh pr create && echo done",
            ):
                with self.subTest(command=command):
                    self.denied(PRE.evaluate(self.payload(
                        "Bash", cwd=self.project, values={"command": command},
                    )))
            with mock.patch.object(git_policy, "detect_current_branch", return_value="main"):
                for command in ("git commit -m change", "git push origin HEAD:main"):
                    self.denied(PRE.evaluate(self.payload(
                        "Bash", cwd=self.project, values={"command": command},
                    )))
            with mock.patch.object(git_policy, "detect_default_branch", return_value=None):
                self.denied(PRE.evaluate(self.payload(
                    "Bash", cwd=self.project, values={"command": "git commit -m change"},
                )))
        with mock.patch.object(PRE, "secret_finding", return_value={"kind": "fixture"}):
            self.denied(PRE.evaluate(self.payload(
                "Bash", cwd=self.project, values={"command": "printf value"},
            )))
        self.denied(PRE.evaluate(self.payload(
            cwd=self.project,
            values={"file_path": str(self.store.path), "content": "changed"},
        )))

    def test_missing_sqlite_fails_closed_only_for_retained_registration(self):
        original = builtins.__import__

        def without_sqlite(name, *args, **kwargs):
            if name == "sqlite3":
                raise ModuleNotFoundError("SQLite unavailable")
            return original(name, *args, **kwargs)

        fresh = self.root / "fresh"
        fresh.mkdir()
        with (
            mock.patch.object(builtins, "__import__", side_effect=without_sqlite),
            mock.patch.object(PRE, "load_active_state", return_value=(None, {}, {}, {})) as legacy,
        ):
            self.assertIsNone(CONTEXT.lookup(fresh))
            self.assertEqual(PRE.evaluate(self.payload(
                "Skill", cwd=fresh, values={"skill": "design"},
            )), {})
            legacy.reset_mock()
            for cwd in (self.project, self.task):
                with self.subTest(cwd=cwd):
                    with self.assertRaisesRegex(CONTEXT.LocalContextError, "requires SQLite"):
                        CONTEXT.lookup(cwd)
                    self.denied(PRE.evaluate(self.payload(cwd=cwd)))
            legacy.assert_not_called()

    def test_completed_migration_routes_root_without_database_or_legacy_callbacks(self):
        old_run, receipt = self.migrated_root()
        with (
            mock.patch.object(
                sqlite3, "connect", side_effect=AssertionError("database")
            ),
            mock.patch.object(
                PRE, "load_active_state", side_effect=AssertionError("legacy discovery")
            ),
            mock.patch.object(
                sys.modules["lib.sdlc_state"], "load_active_run", side_effect=AssertionError("legacy discovery")
            ),
            mock.patch.object(
                __import__("subprocess"), "run", side_effect=AssertionError("legacy callback")
            ),
        ):
            context = CONTEXT.lookup(self.project)
            self.assertEqual(
                (context.role, context.state, context.run_dir),
                ("root", "migrated", old_run),
            )
            self.assertIsNone(context.task_id)
            self.assertEqual(context.procedures, ())
            self.assertEqual(
                PRE.evaluate(
                    self.payload(
                        "Skill", cwd=self.project, values={"skill": "implement"}
                    )
                ),
                {},
            )
            self.assertEqual(
                STOP.evaluate({"hook_event_name": "Stop", "cwd": str(self.project)}),
                {"continue": True},
            )
            self.assertEqual(
                PRE.evaluate(
                    self.payload(
                        "Skill",
                        cwd=self.project,
                        values={"skill": "implement"},
                    )
                ), {}
            )
        for path in (old_run / "run.json", receipt, self.state / "state.sqlite"):
            self.denied(
                PRE.evaluate(
                    self.payload(
                        cwd=self.project,
                        values={"file_path": str(path), "content": "x"},
                    )
                )
            )

    def test_migration_tamper_or_incomplete_fence_never_calls_old_owners(self):
        old_run, receipt = self.migrated_root()
        original = receipt.read_text()
        for change in (
            {"old_run": str(self.run)},
            {"run_sha256": "0" * 64},
            {"prepared_sha256": "0" * 64},
            {"status": "prepared"},
            {"budget_reset": True},
            {"acceptance_credit": True},
            {"legacy_claims_released": True},
        ):
            with (
                self.subTest(change=change),
                mock.patch.object(
                    PRE, "load_active_state", side_effect=AssertionError("legacy")
                ),
                mock.patch.object(
                    sys.modules["lib.sdlc_state"], "load_active_run", side_effect=AssertionError("legacy")
                ),
            ):
                receipt.write_text(json.dumps({**json.loads(original), **change}))
                self.denied(PRE.evaluate(self.payload(cwd=self.project)))
                self.assertFalse(
                    STOP.evaluate(
                        {"hook_event_name": "Stop", "cwd": str(self.project)}
                    )["continue"]
                )
        receipt.write_text(original)
        run_file = old_run / "run.json"
        record = json.loads(run_file.read_text())
        run_file.write_text(json.dumps({**record, "objective": "drift"}))
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))
        run_file.write_text(json.dumps({**record, "fence": None}))
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))
        run_file.write_text(json.dumps(record, sort_keys=True))
        receipt.unlink()
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))

    def test_migrated_route_requires_exact_root_and_safe_receipt(self):
        old_run, receipt = self.migrated_root()
        child = self.project / "child"
        child.mkdir()
        self.assertIsNone(CONTEXT.lookup(child))
        self.assertIsNone(CONTEXT.lookup(self.root))
        alias = self.root / "root-alias"
        alias.symlink_to(self.project)
        self.denied(PRE.evaluate(self.payload(cwd=alias)))
        original = receipt.read_bytes()
        saved = receipt.with_name("saved.json")
        receipt.rename(saved)
        receipt.symlink_to(saved)
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))
        receipt.unlink()
        receipt.write_bytes(original)
        receipt.chmod(0o644)
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))
        receipt.chmod(0o600)
        record = json.loads((old_run / "run.json").read_text())
        (old_run / "run.json").write_text(
            json.dumps({**record, "project_root": str(self.root)})
        )
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))

    def test_local_registration_supersedes_migration_and_selected_home_is_respected(
        self,
    ):
        _, receipt = self.migrated_root()
        receipt.unlink()
        self.pointer.write_text(
            json.dumps({"run_id": "run", "run_dir": str(self.run), "profile": "sdlc"})
        )
        self.pointer.chmod(0o600)
        with mock.patch.object(
            CONTEXT, "_migrated_root", side_effect=AssertionError("old route")
        ):
            self.assertEqual(CONTEXT.lookup(self.project).state, "active")
        self.pointer.unlink()
        other_home = self.root / "other-home"
        other_home.mkdir(mode=0o700)
        with mock.patch.dict(
            os.environ,
            {
                "CODEX_THREAD_ID": "",
                "SKILLS_AGENT": "claude",
                "CLAUDE_CONFIG_DIR": str(other_home),
            },
        ):
            self.assertIsNone(CONTEXT.lookup(self.project))

    def test_flags_or_missing_registration_cannot_skip_legacy_discovery(self):
        other = self.root / "unregistered"
        other.mkdir()
        with (
            mock.patch.dict(
                os.environ,
                {"LOCAL_WORKFLOW_RUN_ID": "run", "LOCAL_WORKFLOW_AUTHORIZED": "1"},
            ),
            mock.patch.object(
                PRE, "load_active_state", return_value=(None, None, {}, None)
            ) as old_pre,
            mock.patch.object(sys.modules["lib.sdlc_state"], "load_active_run", return_value=None) as old_stop,
        ):
            self.assertEqual(PRE.evaluate(self.payload(cwd=other)), {})
            self.assertEqual(
                STOP.evaluate({"hook_event_name": "Stop", "cwd": str(other)}),
                {"continue": True},
            )
            old_pre.assert_called_once()
            old_stop.assert_not_called()
        self.pointer.unlink()
        self.assertIsNone(CONTEXT.lookup(self.project))

    def test_forged_registration_or_missing_task_state_is_not_authority(self):
        self.pointer.write_text(
            json.dumps({"run_id": "run", "run_dir": str(self.root), "profile": "sdlc"})
        )
        self.denied(PRE.evaluate(self.payload(cwd=self.project)))
        with self.store._connection() as connection:
            connection.execute(
                "UPDATE tasks SET reservation_nonce=NULL WHERE run_id='run'"
            )
        self.denied(PRE.evaluate(self.payload()))

    def test_symlink_database_or_directory_and_public_files_are_rejected(self):
        database = self.state / "state.sqlite"
        original = self.state / "original.sqlite"
        database.rename(original)
        database.symlink_to(original)
        self.denied(PRE.evaluate(self.payload()))
        database.unlink()
        original.rename(database)
        database.chmod(0o644)
        self.denied(PRE.evaluate(self.payload()))
        database.chmod(0o600)
        self.run.chmod(0o755)
        self.denied(PRE.evaluate(self.payload()))
        self.run.chmod(0o700)
        alias = self.root / "alias"
        alias.symlink_to(self.task, target_is_directory=True)
        # An alias must not acquire task authority from path resolution.
        with self.assertRaises(CONTEXT.LocalContextError):
            CONTEXT.lookup(alias)
        self.denied(PRE.evaluate(self.payload(cwd=alias)))

    def test_optional_sidecar_unlink_is_bounded_and_does_not_block_context(self):
        sidecar = self.state / "state.sqlite-shm"
        unlinked = mock.Mock(
            st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid(), st_nlink=0
        )
        live = mock.Mock(st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid(), st_nlink=1)
        for observations in (
            [FileNotFoundError()],
            [unlinked, FileNotFoundError()],
            [unlinked, unlinked],
            [unlinked, live],
            [live],
        ):
            with (
                self.subTest(observations=len(observations)),
                mock.patch.object(Path, "lstat", side_effect=observations) as sample,
            ):
                CONTEXT._optional_sidecar(sidecar)
                self.assertEqual(sample.call_count, len(observations))
        original = Path.lstat
        samples = iter([unlinked, FileNotFoundError()])

        def racing(path):
            if path == sidecar:
                result = next(samples)
                if isinstance(result, Exception):
                    raise result
                return result
            return original(path)

        with mock.patch.object(Path, "lstat", racing):
            self.assertEqual(CONTEXT.lookup(self.task).role, "worker")

    def test_sidecar_replacements_and_zero_link_database_keep_security_checks(self):
        sidecar = self.state / "state.sqlite-wal"
        unlinked = mock.Mock(
            st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid(), st_nlink=0
        )
        invalid = (
            mock.Mock(st_mode=stat.S_IFLNK | 0o600, st_uid=os.getuid(), st_nlink=1),
            mock.Mock(st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid(), st_nlink=2),
            mock.Mock(st_mode=stat.S_IFREG | 0o644, st_uid=os.getuid(), st_nlink=1),
            mock.Mock(st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid() + 1, st_nlink=1),
            mock.Mock(st_mode=stat.S_IFDIR | 0o700, st_uid=os.getuid(), st_nlink=0),
            mock.Mock(st_mode=stat.S_IFREG | 0o644, st_uid=os.getuid(), st_nlink=0),
            mock.Mock(st_mode=stat.S_IFREG | 0o600, st_uid=os.getuid() + 1, st_nlink=0),
        )
        for replacement in invalid:
            with (
                self.subTest(mode=replacement.st_mode, links=replacement.st_nlink),
                mock.patch.object(
                    Path, "lstat", side_effect=[unlinked, replacement]
                ) as sample,
            ):
                with self.assertRaises(CONTEXT.LocalContextError):
                    CONTEXT._optional_sidecar(sidecar)
                self.assertEqual(sample.call_count, 2)
        with mock.patch.object(Path, "lstat", return_value=unlinked) as sample:
            with self.assertRaises(CONTEXT.LocalContextError):
                CONTEXT._regular(self.state / "state.sqlite")
            sample.assert_called_once()

    def test_claude_uses_selected_native_home_and_registered_host(self):
        with self.store._connection() as connection:
            metadata = {"host": "claude", "run_dir": str(self.run)}
            connection.execute(
                "UPDATE runs SET metadata_json=? WHERE run_id='run'",
                (json.dumps(metadata),),
            )
        with mock.patch.dict(
            os.environ,
            {
                "CODEX_THREAD_ID": "",
                "SKILLS_AGENT": "claude",
                "CLAUDE_CONFIG_DIR": str(self.home),
                "CODEX_HOME": str(self.root / "other"),
            },
        ):
            self.assertEqual(CONTEXT.lookup(self.task).role, "worker")
        self.denied(PRE.evaluate(self.payload()))

    def test_secret_dangerous_shell_and_publication_guards_remain(self):
        commands = (
            "sudo touch src/x",
            "git commit -am test",
            "git push origin HEAD",
            "gh pr create",
            "touch ../other/file",
            f"printf hi > {self.state}/state.sqlite",
            "touch unclaimed.py",
            'python -c \'from pathlib import Path; Path("src/a").write_text("x")\'',
            "cd src && touch src/a.py",
            "cd src; printf hi > README.md",
            "cd src\ntouch README.md",
        )
        for command in commands:
            with self.subTest(command=command):
                self.denied(
                    PRE.evaluate(self.payload("Bash", values={"command": command}))
                )
        for command in (
            "git status --porcelain",
            "python -m unittest",
            "touch src/a.py",
            "printf hi > src/a.py",
        ):
            with self.subTest(command=command):
                self.assertEqual(
                    PRE.evaluate(self.payload("Bash", values={"command": command})), {}
                )
        with mock.patch.object(PRE, "secret_finding", return_value={"kind": "fixture"}):
            self.denied(PRE.evaluate(self.payload()))
        self.denied(
            PRE.evaluate(
                self.payload("mcp__github__create_pull_request", values={"title": "x"})
            )
        )

    def test_current_branch_inspection_is_one_read_only_segment(self):
        query = "git branch --show-current"
        batch = "git rev-parse --show-toplevel HEAD; " + query + "; ls -la"
        for cwd in (self.task, self.project):
            for command in (query, batch, "pwd && " + query):
                with self.subTest(cwd=cwd, command=command):
                    self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command})), {})
            for command in (
                query + " new", query + " -D feature", "git branch new", "git branch -d feature",
                query + " ';' extra", query + r" \; extra",
                query + "; git push", query + " && gh pr create", query + "; cat > \"$T\"",
                query + f"; touch {self.state}/state.sqlite", "env " + query,
                "git -C ../other branch --show-current",
            ):
                with self.subTest(cwd=cwd, command=command):
                    self.denied(PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command})))
        self.complete_root()
        self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": batch})), {})
        for command in (batch + "; git branch -D feature", query + "; git commit -am change"):
            self.denied(PRE.evaluate(self.payload("Bash", cwd=self.project, values={"command": command})))

    def test_worktree_list_is_one_read_only_segment(self):
        for cwd in (self.task, self.project):
            if cwd == self.project:
                self.complete_root()
            for suffix in ("", " -v", " --porcelain", " --porcelain -z"):
                command = f"pwd; git status --short --branch; git worktree list{suffix}"
                with self.subTest(cwd=cwd, command=command):
                    self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command})), {})
            for command in (
                "pwd; git worktree list; git worktree remove ../other",
                "pwd; git worktree list; git push origin HEAD",
                "pwd; git worktree list; git commit -am change",
                "pwd; git worktree list ';' extra",
                r"pwd; git worktree list \; extra",
                "printf '%s' '; git worktree list;'; git worktree list ';' extra",
                "pwd; git -C ../other worktree list",
                "pwd; env git worktree list",
                f"pwd; git worktree list > {self.state}/state.sqlite",
            ):
                with self.subTest(cwd=cwd, command=command):
                    self.denied(PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command})))

    def test_git_version_inspection_is_readonly_without_mutation_authority(self):
        for cwd in (self.task, self.project):
            for command in (
                "git --version",
                "git --no-pager --version",
                f"git --no-optional-locks -C {self.task} --version",
            ):
                with self.subTest(cwd=cwd, command=command):
                    self.assertEqual(
                        PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command})),
                        {},
                    )
            for command in (
                "git --version; git commit -am change",
                "git --version && git push origin HEAD",
                "git --version; gh pr create",
                f"git --version; touch {self.state}/state.sqlite",
            ):
                with self.subTest(cwd=cwd, command=command):
                    self.denied(
                        PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command}))
                    )
            # Root writes outside protected state are already permitted; worker
            # writes remain confined. Version inspection must preserve both.
            outside = PRE.evaluate(self.payload(
                "Bash", cwd=cwd, values={"command": "git --version; touch ../outside.txt"}
            ))
            self.assertEqual(outside, PRE.evaluate(self.payload(
                "Bash", cwd=cwd, values={"command": "git status; touch ../outside.txt"}
            )))
            if cwd == self.task:
                self.denied(outside)
            else:
                self.assertEqual(outside, {})

    def test_git_exec_path_query_is_readonly_but_not_a_command_prefix(self):
        for cwd in (self.task, self.project):
            for command in ("git --exec-path", "git --no-pager --exec-path",
                            "/usr/bin/which git"):
                with self.subTest(cwd=cwd, command=command):
                    self.assertEqual(PRE.evaluate(self.payload("Bash", cwd=cwd,
                        values={"command": command})), {})
            for command in ("git --exec-path=/tmp commit -am change",
                            "git --exec-path commit -am change",
                            "git --exec-path; git push origin HEAD",
                            "git --exec-path && gh pr create"):
                with self.subTest(cwd=cwd, command=command):
                    self.denied(PRE.evaluate(self.payload("Bash", cwd=cwd,
                        values={"command": command})))

    def test_inline_tool_identity_lookup_is_ambiguous_not_a_claimed_git_mutation(self):
        command = ("python3 -B - <<'PY'\nfrom pathlib import Path\nimport shutil,json\n"
                   "print(json.dumps({'git':str(Path(shutil.which('git')).resolve()),"
                   "'docker':str(Path(shutil.which('docker')).resolve())}))\nPY")
        for cwd in (self.task, self.project):
            result = PRE.evaluate(self.payload("Bash", cwd=cwd, values={"command": command}))
            self.denied(result)
            reason = result["hookSpecificOutput"]["permissionDecisionReason"]
            self.assertIn("Ambiguous inline Git reference", reason)
            self.assertIn("/usr/bin/which git", reason)
            self.assertNotIn("mutations and publication belong", reason)

    def test_root_readonly_git_options_accept_either_order_without_mutation_grant(self):
        for options in (
            f"--no-optional-locks -C {self.task}",
            f"-C {self.task} --no-optional-locks",
            f"--no-pager -C {self.task} --no-optional-locks",
            f"--no-optional-locks --no-pager -C {self.task} --no-optional-locks",
        ):
            with self.subTest(options=options):
                self.assertEqual(
                    PRE.evaluate(
                        self.payload(
                            "Bash",
                            cwd=self.project,
                            values={
                                "command": f"git {options} show HEAD:.markdownlint.json"
                            },
                        )
                    ),
                    {},
                )
                for mutation in (
                    "commit -am change",
                    "push origin HEAD",
                    "reset --soft HEAD~1",
                ):
                    self.denied(
                        PRE.evaluate(
                            self.payload(
                                "Bash",
                                cwd=self.project,
                                values={"command": f"git {options} {mutation}"},
                            )
                        )
                    )
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Bash",
                    cwd=self.project,
                    values={"command": "git --no-optional-locks -C"},
                )
            )
        )

    def test_root_inline_git_is_unclassifiable_but_private_evidence_write_is_permitted(
        self,
    ):
        for subcommand in ("show", "commit"):
            command = (
                "python3 - <<'PY'\nimport subprocess\nsubprocess.check_output(['git','-C',str(i),'"
                + subcommand
                + "','HEAD:.markdownlint.json'])\nPY"
            )
            result = PRE.evaluate(
                self.payload("Bash", cwd=self.project, values={"command": command})
            )
            self.denied(result)
            self.assertIn(
                "Ambiguous inline Git reference",
                result["hookSpecificOutput"]["permissionDecisionReason"],
            )
        evidence = self.root / "private-evidence.json"
        command = (
            "python3 - <<'PY'\nfrom pathlib import Path\nimport json\nPath("
            + repr(str(evidence))
            + ").write_text(json.dumps({'observed': True}))\nPY"
        )
        self.assertEqual(
            PRE.evaluate(
                self.payload("Bash", cwd=self.project, values={"command": command})
            ),
            {},
        )
        self.assertFalse(
            evidence.exists()
        )  # This tests classification, never executes the command.
        self.assertEqual(
            PRE.evaluate(
                self.payload(
                    cwd=self.project,
                    values={"file_path": str(evidence), "content": "{}"},
                )
            ),
            {},
        )
        self.denied(
            PRE.evaluate(
                self.payload(
                    cwd=self.project,
                    values={
                        "file_path": str(self.state / "state.sqlite"),
                        "content": "x",
                    },
                )
            )
        )

    def test_lookup_is_read_only_and_does_not_read_historical_tables(self):
        original = sqlite3.connect
        observed = []

        def guarded(*args, **kwargs):
            self.assertIn("mode=ro", args[0])
            connection = original(*args, **kwargs)

            def authorize(action, name, _column, _database, _source):
                if action in {
                    sqlite3.SQLITE_INSERT,
                    sqlite3.SQLITE_UPDATE,
                    sqlite3.SQLITE_DELETE,
                }:
                    return sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_READ:
                    observed.append(name)
                    if name in {"events", "attempts"}:
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            connection.set_authorizer(authorize)
            return connection

        before = hashlib.sha256((self.state / "state.sqlite").read_bytes()).hexdigest()
        with mock.patch.object(sqlite3, "connect", side_effect=guarded):
            self.assertEqual(CONTEXT.lookup(self.task).role, "worker")
            self.assertEqual(CONTEXT.lookup(self.project).role, "root")
        self.assertEqual(
            hashlib.sha256((self.state / "state.sqlite").read_bytes()).hexdigest(),
            before,
        )
        self.assertEqual(
            set(observed), {"runs", "tasks", "operations", "amendments", "json_each"}
        )

    def test_missing_completed_or_ambiguous_native_stage_cannot_grant_scope(self):
        self.native_stage("worker", self.task, identifier="duplicate")
        self.denied(PRE.evaluate(self.payload()))
        self.end_stage("duplicate")
        self.assertEqual(PRE.evaluate(self.payload()), {})
        self.end_stage()
        with mock.patch.object(
            PRE, "load_active_state", side_effect=AssertionError("legacy")
        ):
            self.denied(PRE.evaluate(self.payload()))

    def test_task_reviewer_has_no_mutation_or_procedure_authority(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        for tool, values in (
            ("Write", {"file_path": "src/a.py", "content": "x"}),
            ("Bash", {"command": "git status"}),
            ("Skill", {"skill": "code-review"}),
            ("mcp__filesystem__write_file", {"path": "src/a.py"}),
        ):
            with self.subTest(tool=tool):
                self.denied(PRE.evaluate(self.payload(tool, values=values)))
        self.assertEqual(
            PRE.evaluate(self.payload("Read", values={"file_path": "src/a.py"})), {}
        )
        self.assertEqual(
            STOP.evaluate({"hook_event_name": "Stop", "cwd": str(self.task)}),
            {"continue": True},
        )

    def test_stage_scope_cannot_expand_task_claims_or_procedures(self):
        for changes in (
            {"write_paths": ["outside.py"]},
            {"procedures": ["sdlc-create-plan"]},
            {"reservation_nonce": "b" * 32},
            {"role": "reviewer"},
        ):
            with self.subTest(changes=changes), self.store._connection() as connection:
                connection.execute(
                    "UPDATE operations SET payload_json=? WHERE operation_id='stage'",
                    (json.dumps({**self.stage, **changes}),),
                )
                self.denied(PRE.evaluate(self.payload()))

    def test_reviewer_literal_inspection_commands_are_usable_without_mutation(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        (self.task / "src/a.py").write_text("first\nsecond\n")
        for command in (
            "pwd",
            "cat src/a.py",
            "head -n 20 src/a.py",
            "tail src/a.py",
            "sed -n '1,20p' src/a.py",
            "rg --files src",
            "rg -n -m 20 first src/a.py",
            "rg -F --max-count 2 first src/a.py",
        ):
            with self.subTest(command=command):
                self.assertEqual(
                    PRE.evaluate(self.payload("Bash", values={"command": command})), {}
                )

    def test_reviewer_reads_only_selected_installed_engineering_instruction_files(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        catalog = self.root / "catalog"
        permitted = []
        for skill in (
            "global-context-management",
            "code-review",
            "align",
            "apply-security",
            "linter",
        ):
            directory = catalog / skill
            (directory / "references").mkdir(parents=True)
            for path in (directory / "SKILL.md", directory / "references/guide.md"):
                path.write_text("# Operator engineering instructions\n")
                path.chmod(0o644)
                permitted.append(path)
        instructions = self.home / "AGENTS.md"
        instructions.write_text("# Operator instructions\n")
        permitted.append(instructions)
        with mock.patch.object(
            CONTEXT, "installed_skills_dir", return_value=catalog
        ) as selected:
            for path in permitted:
                with self.subTest(path=path):
                    self.assertEqual(
                        PRE.evaluate(
                            self.payload("Bash", values={"command": f"cat {path}"})
                        ),
                        {},
                    )
                    self.assertEqual(
                        PRE.evaluate(
                            self.payload("Read", values={"file_path": str(path)})
                        ),
                        {},
                    )
                    self.assertEqual(
                        PRE.evaluate(
                            self.payload(
                                "Grep",
                                values={"path": str(path), "pattern": "Operator"},
                            )
                        ),
                        {},
                    )
                    self.denied(
                        PRE.evaluate(
                            self.payload(
                                values={"file_path": str(path), "content": "change"}
                            )
                        )
                    )
            selected.assert_called_with("codex")
            private = self.home / "private.json"
            private.write_text("{}")
            extra = catalog / "code-review/scripts/owner.md"
            extra.parent.mkdir()
            extra.write_text("# Script instructions are not approved\n")
            other = catalog / "other/SKILL.md"
            other.parent.mkdir()
            other.write_text("# Unselected skill\n")
            for path in (private, extra, other, catalog):
                with self.subTest(denied=path):
                    self.denied(
                        PRE.evaluate(
                            self.payload("Bash", values={"command": f"cat {path}"})
                        )
                    )
                    self.denied(
                        PRE.evaluate(
                            self.payload("Read", values={"file_path": str(path)})
                        )
                    )
            self.denied(
                PRE.evaluate(
                    self.payload("Bash", values={"command": f"rg --files {catalog}"})
                )
            )
            self.denied(
                PRE.evaluate(
                    self.payload(
                        "Glob", values={"path": str(catalog), "pattern": "**/*.md"}
                    )
                )
            )
            self.denied(
                PRE.evaluate(self.payload("Glob", values={"pattern": "../../*.json"}))
            )
            approved = permitted[0]
            alias = self.root / "instruction-alias"
            alias.symlink_to(approved)
            self.denied(
                PRE.evaluate(self.payload("Bash", values={"command": f"cat {alias}"}))
            )
            approved.chmod(0o664)
            self.denied(
                PRE.evaluate(self.payload("Read", values={"file_path": str(approved)}))
            )
            approved.chmod(0o644)
            os.link(approved, self.root / "linked-instruction")
            self.denied(
                PRE.evaluate(self.payload("Read", values={"file_path": str(approved)}))
            )

    def test_reviewer_uses_configured_claude_instruction_locations(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        with self.store._connection() as connection:
            connection.execute(
                "UPDATE runs SET metadata_json=? WHERE run_id='run'",
                (json.dumps({"host": "claude", "run_dir": str(self.run)}),),
            )
        skill = self.catalog / "code-review/SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("# Code review\n")
        global_file = self.home / "CLAUDE.md"
        global_file.write_text("# Operator instructions\n")
        other = self.home / "AGENTS.md"
        other.write_text("# Other host\n")
        with mock.patch.dict(
            os.environ,
            {
                "CODEX_THREAD_ID": "",
                "SKILLS_AGENT": "claude",
                "CLAUDE_CONFIG_DIR": str(self.home),
            },
        ):
            for path in (skill, global_file):
                self.assertEqual(
                    PRE.evaluate(
                        self.payload("Bash", values={"command": f"cat {path}"})
                    ),
                    {},
                )
            self.denied(
                PRE.evaluate(self.payload("Read", values={"file_path": str(other)}))
            )

    def test_reviewer_can_read_real_installed_global_context_instructions(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        path = (
            CONTEXT.installed_skills_dir("codex") / "global-context-management/SKILL.md"
        )
        if not path.exists():
            self.skipTest("native installed instruction catalog is unavailable")
        self.assertEqual(
            PRE.evaluate(
                self.payload("Bash", values={"command": f"head -n 20 {path}"})
            ),
            {},
        )

    def test_reviewer_rejects_composition_writers_exec_flags_and_unbounded_reads(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        (self.task / "src/a.py").write_text("first\nsecond\n")
        (self.task / "src/outside").symlink_to(self.pointer)
        for command in (
            "cat src/a.py > src/new.py",
            "cat src/a.py; touch src/new.py",
            "cat $(pwd)/src/a.py",
            "cat `pwd`/src/a.py",
            "cat src/*.py",
            "cat src/outside",
            "head -n 201 src/a.py",
            "tail -f src/a.py",
            "head -n ² src/a.py",
            "head -n " + "1" * 4500 + " src/a.py",
            "sed -i 's/a/b/' src/a.py",
            "sed -n '1,201p' src/a.py",
            "sed -n '1e touch src/new.py' src/a.py",
            "rg first src/a.py",
            "rg --pre touch -m 10 first src/a.py",
            "rg --pre-glob '*' --files src",
            "rg --no-ignore -m 10 first src/a.py",
            "rg -m 10 first src",
            "env cat src/a.py",
            "/bin/cat src/a.py",
            "cd src",
            "python -m unittest",
            "git --no-pager diff --no-ext-diff --no-textconv",
            "pwd\ncat src/a.py",
        ):
            with self.subTest(command=command):
                self.denied(
                    PRE.evaluate(self.payload("Bash", values={"command": command}))
                )
        (self.task / "src/large").write_bytes(b"x" * (1024 * 1024 + 1))
        self.denied(
            PRE.evaluate(self.payload("Bash", values={"command": "cat src/large"}))
        )

    def test_reviewer_bounded_projection_of_large_candidate_file(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        path = self.task / "src/domain.schema.json"
        data = (b"x" * 99 + b"\n") * 12000
        path.write_bytes(data)
        before = (hashlib.sha256(data).hexdigest(), path.stat().st_mode)
        self.assertGreater(path.stat().st_size, 1024 * 1024)
        self.assertEqual(
            PRE.evaluate(
                self.payload(
                    "Read",
                    values={
                        "file_path": "src/domain.schema.json",
                        "offset": 11990,
                        "limit": 10,
                    },
                )
            ),
            {},
        )
        for command in (
            "sed -n '11990,11999p' src/domain.schema.json",
            "head -n 20 src/domain.schema.json",
            "tail -n 20 src/domain.schema.json",
        ):
            with self.subTest(command=command):
                self.assertEqual(
                    PRE.evaluate(self.payload("Bash", values={"command": command})), {}
                )
        self.assertEqual(
            (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode), before
        )

    def test_reviewer_large_file_requires_valid_bounded_projection(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        (self.task / "src/large").write_bytes((b"x" * 99 + b"\n") * 12000)
        for fields in (
            {},
            {"offset": 1},
            {"limit": 10},
            {"offset": 0, "limit": 10},
            {"offset": 1, "limit": 0},
            {"offset": 1, "limit": 201},
            {"offset": True, "limit": 10},
            {"offset": 1, "limit": "10"},
        ):
            with self.subTest(fields=fields):
                self.denied(
                    PRE.evaluate(
                        self.payload(
                            "Read", values={"file_path": "src/large", **fields}
                        )
                    )
                )
        for command in ("cat src/large", "rg -n -m 10 x src/large"):
            self.denied(PRE.evaluate(self.payload("Bash", values={"command": command})))
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Read",
                    values={
                        "file_path": str(self.pointer),
                        "offset": 1,
                        "limit": 10,
                    },
                )
            )
        )

    def test_reviewer_projection_rejects_oversized_lines_and_aggregate_output(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        (self.task / "src/large").write_bytes(b"x" * (1024 * 1024 + 1) + b"\n")
        for command in (
            "head -n 1 src/large",
            "tail -n 1 src/large",
            "sed -n '1p' src/large",
        ):
            self.denied(PRE.evaluate(self.payload("Bash", values={"command": command})))
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Read", values={"file_path": "src/large", "offset": 1, "limit": 1}
                )
            )
        )
        for name in ("first", "second"):
            (self.task / "src" / name).write_bytes(b"x" * 600000 + b"\n")
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Bash", values={"command": "head -n 1 src/first src/second"}
                )
            )
        )

    def test_reviewer_projection_scan_is_bounded(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        (self.task / "src/large").write_bytes((b"x" * 99 + b"\n") * 12000)
        with mock.patch.object(PRE, "REVIEW_SCAN_BYTES", 4096):
            self.denied(
                PRE.evaluate(
                    self.payload("Bash", values={"command": "head -n 2 src/large"})
                )
            )
            self.denied(
                PRE.evaluate(
                    self.payload(
                        "Read",
                        values={"file_path": "src/large", "offset": 11990, "limit": 10},
                    )
                )
            )
            self.denied(
                PRE.evaluate(
                    self.payload("Bash", values={"command": "tail -n 20 src/large"})
                )
            )

    def test_reviewer_small_prefix_cannot_bypass_whole_input_scan_bound(self):
        self.end_stage()
        self.native_stage("reviewer", self.task, identifier="review")
        path = self.task / "src/large"
        path.write_bytes(b"short prefix\n")
        with path.open("r+b") as stream:
            stream.truncate(PRE.REVIEW_SCAN_BYTES + 1)
        for command in ("head -n 1 src/large", "sed -n '1p' src/large"):
            self.denied(PRE.evaluate(self.payload("Bash", values={"command": command})))
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Read",
                    values={
                        "file_path": "src/large",
                        "offset": 1,
                        "limit": 1,
                    },
                )
            )
        )
        for name in ("first", "second"):
            path = self.task / "src" / name
            path.write_bytes(b"short prefix\n")
            with path.open("r+b") as stream:
                stream.truncate(PRE.REVIEW_SCAN_BYTES // 2 + 1)
        self.denied(
            PRE.evaluate(
                self.payload(
                    "Bash",
                    values={
                        "command": "head -n 1 src/first src/second",
                    },
                )
            )
        )

    def test_exact_integration_resolver_and_intent_identity(self):
        candidate, intent = self.integration_stage()
        with mock.patch.object(
            PRE, "load_active_state", side_effect=AssertionError("legacy")
        ):
            self.assertEqual(PRE.evaluate(self.payload(cwd=candidate)), {})
        self.denied(
            PRE.evaluate(
                self.payload(
                    cwd=candidate, values={"file_path": "src/b.py", "content": "x"}
                )
            )
        )
        self.denied(
            PRE.evaluate(
                self.payload(
                    cwd=candidate,
                    values={"file_path": str(self.task / "src/a.py"), "content": "x"},
                )
            )
        )
        intent.write_text(intent.read_text() + " ")
        self.denied(PRE.evaluate(self.payload(cwd=candidate)))

    def test_integration_review_is_readonly_and_requires_pending_parent(self):
        candidate, _ = self.integration_stage("reviewer")
        self.assertEqual(
            PRE.evaluate(
                self.payload("Read", cwd=candidate, values={"file_path": "src/a.py"})
            ),
            {},
        )
        self.denied(PRE.evaluate(self.payload(cwd=candidate)))
        self.store.finish_operation("run", "integrate", {"quiescent": True})
        self.denied(
            PRE.evaluate(
                self.payload("Read", cwd=candidate, values={"file_path": "src/a.py"})
            )
        )

    def test_delivery_resolver_requires_exact_parent_scope_and_admitted_tasks(self):
        candidate = self.delivery_stage()
        with mock.patch.object(
            PRE, "load_active_state", side_effect=AssertionError("legacy")
        ):
            self.assertEqual(PRE.evaluate(self.payload(cwd=candidate)), {})
        self.denied(
            PRE.evaluate(
                self.payload(
                    cwd=candidate, values={"file_path": "README.md", "content": "x"}
                )
            )
        )
        with self.store._connection() as connection:
            connection.execute("UPDATE tasks SET status='blocked' WHERE run_id='run'")
        self.denied(PRE.evaluate(self.payload(cwd=candidate)))

    def test_delivery_review_does_not_grant_writes_and_parent_generation_must_match(
        self,
    ):
        candidate = self.delivery_stage("reviewer")
        self.assertEqual(
            PRE.evaluate(
                self.payload("Read", cwd=candidate, values={"file_path": "src/a.py"})
            ),
            {},
        )
        self.denied(PRE.evaluate(self.payload(cwd=candidate)))
        with self.store._connection() as connection:
            connection.execute(
                "UPDATE operations SET owner_generation=999 WHERE operation_id='delivery'"
            )
        self.denied(
            PRE.evaluate(
                self.payload("Read", cwd=candidate, values={"file_path": "src/a.py"})
            )
        )

    def test_completed_operation_volume_does_not_affect_current_stage_lookup(self):
        with self.store._connection() as connection:
            connection.executemany(
                "INSERT INTO operations VALUES('run',?,'native_stage',1,'completed','{}','{}',0,0)",
                ((f"old-{index}",) for index in range(5000)),
            )
        self.assertEqual(CONTEXT.lookup(self.task).role, "worker")


if __name__ == "__main__":
    unittest.main()
