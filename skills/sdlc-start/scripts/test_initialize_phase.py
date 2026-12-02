#!/usr/bin/env python3
"""Real intake, ownership and crash-recovery checks for initial phase state."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "worktree/scripts"))
sys.path.insert(0, str(Path(__file__).parent))
import workflow_intake  # noqa: E402,F401 — load the trusted runtime first
import workflow_objectives as objectives  # noqa: E402
from workflow_state import WorkflowError, read, write  # noqa: E402

SCRIPT = Path(__file__).with_name("initialize_phase.py")


class InitializePhaseTests(unittest.TestCase):
    def test_source_inventory_precedes_initialization_without_task_plans(self):
        import hashlib
        import workflow_statistics
        source = self.project / "README.md"
        reference = {"kind": "project", "path": "README.md", "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "anchor": "fixture"}
        candidate = {"schema": "workflow/architecture-inventory-v1", "layers": [
            {"id": "LAYER-docs", "name": "Documentation", "origin": "observed", "sources": [reference]}],
            "components": [{"id": "COMP-readme", "name": "Fixture readme", "origin": "observed", "layer": "LAYER-docs",
                            "features": [], "sources": [reference]}], "gaps": ["Counter implementation is not yet planned."]}
        workflow_statistics.inventory(self.run, candidate, "startup-root")
        initial = (self.run / "statistics/initial.json").read_bytes()
        self.assertEqual(json.loads(initial)["architecture"]["component_count"], 1)
        self.assertEqual(json.loads(initial)["task_counts"]["known"], 0)
        self.initialize()
        self.assertEqual(initial, (self.run / "statistics/initial.json").read_bytes())

    def test_accepted_objective_supplies_planned_architecture_before_project_changes(self):
        import hashlib
        import workflow_statistics
        project_before = self.git("status", "--porcelain")
        latest = read(self.run / "objective.json")["revisions"][-1]
        source = self.run / latest["snapshot"]
        reference = {"kind": "objective", "path": latest["snapshot"],
                     "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "anchor": "outcome and scope"}
        candidate = {"schema": "workflow/architecture-inventory-v1", "layers": [
            {"id": "LAYER-counter", "name": "Counter logic", "origin": "declared", "sources": [reference]}],
            "components": [{"id": "COMP-counter", "name": "Counter", "origin": "declared", "layer": "LAYER-counter",
                            "features": [], "sources": [reference]}], "gaps": ["Tasks are not planned yet."]}
        workflow_statistics.inventory(self.run, candidate, "startup-root")
        self.initialize()
        report = read(self.run / "statistics/initial.json")
        self.assertEqual(report["architecture"]["new_planned_components"], ["COMP-counter"])
        self.assertEqual(report["architecture"]["existing_components"], [])
        self.assertEqual(report["architecture_currentness"], "current")
        self.assertEqual(report["task_counts"]["known"], 0)
        self.assertEqual(project_before, self.git("status", "--porcelain"))
        candidate["layers"][0]["origin"] = "observed"
        with self.assertRaisesRegex(WorkflowError, "project source evidence"):
            workflow_statistics.inventory(self.run, candidate, "startup-root")
        candidate["layers"][0]["origin"] = "declared"
        reference["path"] = "run.json"
        with self.assertRaisesRegex(WorkflowError, "accepted objective revision"):
            workflow_statistics.inventory(self.run, candidate, "startup-root")

    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.home = self.root / "agent"
        self.home.mkdir(mode=0o700)
        self.enterContext(mock.patch.dict(os.environ, {
            "CODEX_HOME": str(self.home), "CODEX_THREAD_ID": "startup-root",
            "SKILLS_AGENT": "codex", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1",
        }))
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.com")
        (self.project / "README.md").write_text("fixture\n")
        self.git("add", "-A")
        self.git("commit", "-m", "fixture")
        origin = self.root / "origin.git"
        self.git("init", "--bare", "-b", "main", str(origin))
        self.git("remote", "add", "origin", str(origin))
        self.git("push", "origin", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        accepted = objectives.accept(self.project, self.home, "agentic-sdlc", "startup-hq", {
            "outcome": "Implement a counter", "scope": ["counter"],
            "constraints": [], "acceptance_criteria": ["counter increments"],
            "clarifications": [], "provenance": {"kind": "direct_request", "source_sha256": "a" * 64},
        }, hq_session="startup-hq")
        self.run = Path(accepted["run_dir"])
        import workflow_hq as hq
        nonce = hq.arm(self.run, "startup-hq", 1)["launch"]["nonce"]
        hq.bind(self.run, "startup-hq", 1, nonce, "startup-root")
        hq.claim(self.run, self.home, "startup-root", nonce)
        hq.finish(self.run, "startup-root", 1)
        accepted = hq.resume(self.run, self.home, "startup-root")
        self.project = Path(accepted["project_root"])

    def test_replaced_and_retired_prephase_coordinators_preserve_initialization(self):
        import workflow_hq as hq
        def observation(session):
            return {"schema": hq.OBSERVATION, "session_sha256": objectives.session_hash(session),
                    "native_session": session, "status": "crashed", "source": "codex-native",
                    "evidence_sha256": "e" * 64}
        hq.observe(self.run, "startup-hq", 1, observation("startup-root"))
        nonce = hq.arm(self.run, "startup-hq", 1)["launch"]["nonce"]
        hq.bind(self.run, "startup-hq", 1, nonce, "unclaimed-child")
        hq.retire_launch(self.run, "startup-hq", 1, {"nonce": nonce, "observation": observation("unclaimed-child")})
        nonce = hq.arm(self.run, "startup-hq", 1)["launch"]["nonce"]
        hq.bind(self.run, "startup-hq", 1, nonce, "claimed-child")
        hq.claim(self.run, self.home, "claimed-child", nonce)
        hq.observe(self.run, "startup-hq", 1, observation("claimed-child"))
        nonce = hq.arm(self.run, "startup-hq", 1)["launch"]["nonce"]
        hq.bind(self.run, "startup-hq", 1, nonce, "final-child")
        hq.claim(self.run, self.home, "final-child", nonce)
        hq.finish(self.run, "final-child", 3)
        hq.resume(self.run, self.home, "final-child")
        with mock.patch.dict(os.environ, {"CODEX_THREAD_ID": "final-child"}):
            self.assertEqual(self.initialize()["status"], "INITIALIZED")
            self.assertEqual(self.initialize()["status"], "ALREADY_INITIALIZED")

    def test_initialization_rejects_nonstartup_role_and_runtime_evidence(self):
        for relative in ("continuation/author/extra.json", "continuation/verifiers/extra.json", "runtime/adoptions/extra.json"):
            with self.subTest(relative=relative):
                path = self.run / relative
                write(path, {"unrelated": True})
                self.assert_blocked_unchanged()
                path.unlink()
                path.parent.rmdir()

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.project), *args], text=True, stderr=subprocess.DEVNULL,
        ).strip()

    def helper(self):
        return importlib.import_module("initialize_phase")

    def initialize(self):
        return self.helper().initialize(self.project)

    def snapshot(self):
        return {str(p.relative_to(self.run)): p.read_bytes()
                for p in self.run.rglob("*") if p.is_file()}

    def assert_blocked_unchanged(self):
        before = self.snapshot()
        with self.assertRaises((WorkflowError, OSError, ValueError)):
            self.initialize()
        self.assertEqual(before, self.snapshot())

    def test_hook_only_history_is_preserved_by_fresh_cli(self):
        history = self.run / "history"
        history.mkdir(mode=0o700)
        audit = history / "hook-events.jsonl"
        audit.write_text('{"event":"PreToolUse","decision":"allow"}\n')
        audit.chmod(0o600)
        write(history / "continuation-state.json", {"no_progress_count": 1})
        before = self.snapshot()
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.project)],
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(result.stdout)["status"], "INITIALIZED")
        current = read(self.run / "current-state.json")
        self.assertEqual(current["current_phase"], "sdlc-start")
        self.assertEqual(current["status"], "running")
        self.assertEqual(set(current["retry_counts"].values()), {0})
        self.assertIsNone(current["last_successful_phase"])
        self.assertIsNone(current["current_execution"])
        self.assert_publication(current)
        after = self.snapshot()
        for name, data in before.items():
            if name in {"statistics/current.json", "statistics/current.md"}:
                continue  # Progress changes; initial/history artifacts remain immutable.
            self.assertEqual(after[name], data, name)

    def assert_publication(self, current):
        relative = "checkpoints/" + current["checkpoint_id"] + ".json"
        checkpoint = read(self.run / relative)
        self.assertEqual(read(self.run / "checkpoints/latest.json"), {
            "checkpoint_id": current["checkpoint_id"], "path": relative,
            "created_at": checkpoint["created_at"],
        })
        self.assertEqual(checkpoint["created_at"], current["updated_at"])
        self.assertEqual(checkpoint["fingerprint_ids"], [])
        self.assertTrue(checkpoint["evidence"])
        self.assertTrue(all(value is None for value in checkpoint["evidence"].values()))
        self.assertEqual({key: checkpoint[key] for key in current}, current)

    def test_repeated_initialization_is_read_only(self):
        self.initialize()
        before = self.snapshot()
        self.assertEqual(self.initialize()["status"], "ALREADY_INITIALIZED")
        self.assertEqual(before, self.snapshot())

    def declare_inputs(self, claims=None):
        import workflow_inputs
        value = {"schema": workflow_inputs.SCHEMA,
                 "base_head": read(self.run / "run.json")["source_head"],
                 "complete": True,
                 "claims": claims if claims is not None else [{"kind": "prefix", "path": "."}]}
        workflow_inputs.declare(self.run, value)
        return value

    def test_intake_input_declarations_are_preserved_through_initialization(self):
        self.declare_inputs()
        self.declare_inputs([{"kind": "exact", "path": "README.md"}])
        inputs = {name: data for name, data in self.snapshot().items()
                  if name.startswith(("input-dependencies", "input-declarations/"))}
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.project)],
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(result.stdout)["status"], "INITIALIZED")
        self.assert_publication(read(self.run / "current-state.json"))
        for name, data in inputs.items():
            self.assertEqual((self.run / name).read_bytes(), data)
        before = self.snapshot()
        self.assertEqual(self.initialize()["status"], "ALREADY_INITIALIZED")
        self.assertEqual(before, self.snapshot())

    def test_input_manifest_requires_its_immutable_archive(self):
        import workflow_inputs
        value = self.declare_inputs()
        (self.run / "input-declarations" / (workflow_inputs.fingerprint(value) + ".json")).unlink()
        self.assert_blocked_unchanged()

    def test_orphaned_input_archive_blocks_initialization(self):
        self.declare_inputs()
        (self.run / "input-dependencies.json").unlink()
        self.assert_blocked_unchanged()

    def test_input_declarations_require_the_captured_source_head(self):
        import workflow_inputs
        value = {**self.declare_inputs(), "base_head": "f" * 40}
        workflow_inputs.archive(self.run, value)
        write(self.run / "input-dependencies.json", value)
        self.assert_blocked_unchanged()

    def test_changed_input_archive_blocks_initialization(self):
        import workflow_inputs
        value = self.declare_inputs()
        path = self.run / "input-declarations" / (workflow_inputs.fingerprint(value) + ".json")
        write(path, {**value, "claims": []})
        self.assert_blocked_unchanged()

    def test_changed_current_inputs_require_an_immutable_archive(self):
        value = self.declare_inputs()
        write(self.run / "input-dependencies.json", {**value, "claims": []})
        self.assert_blocked_unchanged()

    def test_unknown_input_archive_content_blocks_initialization(self):
        value = self.declare_inputs()
        write(self.run / "input-declarations" / "unrecognized.json", value)
        self.assert_blocked_unchanged()

    def test_symlinked_input_archive_blocks_initialization(self):
        import workflow_inputs
        value = self.declare_inputs()
        path = self.run / "input-declarations" / (workflow_inputs.fingerprint(value) + ".json")
        outside = self.root / "outside.json"
        path.rename(outside)
        path.symlink_to(outside)
        self.assert_blocked_unchanged()

    def assert_sanitized_cli_rejection(self):
        before = self.snapshot()
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.project)],
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["status"], "BLOCKED")
        self.assertEqual(json.loads(result.stdout)["code"], "UNCOMMITTED_INPUT")
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(before, self.snapshot())

    def test_malformed_current_input_claim_is_rejected_without_traceback(self):
        value = self.declare_inputs()
        value["claims"] = [{"kind": [], "path": "README.md"}]
        write(self.run / "input-dependencies.json", value)
        self.assert_sanitized_cli_rejection()

    def test_malformed_archived_input_claim_is_rejected_without_traceback(self):
        import workflow_inputs
        value = self.declare_inputs()
        value["claims"] = [{"kind": {}, "path": "README.md"}]
        write(self.run / "input-declarations" / (workflow_inputs.fingerprint(value) + ".json"), value)
        self.assert_sanitized_cli_rejection()

    def test_concurrent_initialization_has_one_authoritative_snapshot(self):
        self.helper()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.initialize(), range(2)))
        self.assertCountEqual([v["status"] for v in results], ["INITIALIZED", "ALREADY_INITIALIZED"])
        self.assertEqual(len(list((self.run / "checkpoints").glob("checkpoint-*.json"))), 1)

    def test_foreign_or_missing_native_session_has_no_effect(self):
        for session in ("foreign-worker", ""):
            with self.subTest(session=bool(session)), mock.patch.dict(os.environ, {"CODEX_THREAD_ID": session}):
                self.assert_blocked_unchanged()

    def test_wrong_selected_home_or_project_has_no_effect(self):
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root / "foreign")}):
            self.assert_blocked_unchanged()
        with self.assertRaises(WorkflowError):
            self.helper().initialize(self.root)

    def test_active_ownership_disagreement_has_no_effect(self):
        for name, field, value in (
            ("active-run.json", "run_id", "run-foreign"),
            ("active.lock", "owner_session_hash", "f" * 64),
            ("active.lock", "project_id", "foreign"),
            ("active.lock", "status", "done"),
            ("project.json", "project_root", str(self.root)),
        ):
            path = self.run.parent / name
            original = read(path)
            with self.subTest(name=name, field=field):
                write(path, {**original, field: value})
                self.assert_blocked_unchanged()
            write(path, original)

    def test_fenced_or_nonaccepted_run_is_not_reinitialized(self):
        path = self.run / "run.json"
        original = read(path)
        for change in ({"fence": "steering"}, {"status": "done"}):
            write(path, {**original, **change})
            self.assert_blocked_unchanged()
        write(path, original)

    def test_later_or_unknown_evidence_is_not_deleted(self):
        for name in ("history/iteration-0007.md", "history/unknown.json", "plans/plan.md",
                     "execution/FEAT-001/coordinator.json", "evidence/result.json", "unknown.json"):
            path = self.run / name
            created = []
            parent = path.parent
            while parent != self.run and not parent.exists():
                created.append(parent)
                parent = parent.parent
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text("retained evidence\n")
            path.chmod(0o600)
            with self.subTest(name=name):
                self.assert_blocked_unchanged()
            path.unlink()
            for directory in created:
                directory.rmdir()

    def test_progressed_state_is_never_reset(self):
        self.initialize()
        current = read(self.run / "current-state.json")
        current.update(current_phase="sdlc-tdd", iteration_count=9, last_successful_phase="sdlc-create-plan")
        current["retry_counts"]["test"] = 2
        write(self.run / "current-state.json", current)
        self.assert_blocked_unchanged()

    def test_interrupted_initial_publication_uses_new_snapshot(self):
        helper = self.helper()
        for boundary in ("checkpoint", "latest", "current", "history"):
            with self.subTest(boundary=boundary):
                self.setUp()
                original = helper.write
                history_write = helper._write_history
                def interrupted(path, value, **kwargs):
                    original(path, value, **kwargs)
                    if ((boundary == "checkpoint" and path.name.startswith("checkpoint-"))
                            or boundary == "latest" and path.name == "latest.json"
                            or boundary == "current" and path.name == "current-state.json"):
                        raise OSError("simulated interruption")
                def interrupted_history(*args):
                    history_write(*args)
                    if boundary == "history":
                        raise OSError("simulated interruption")
                with (mock.patch.object(helper, "write", side_effect=interrupted),
                      mock.patch.object(helper, "_write_history", side_effect=interrupted_history)):
                    with self.assertRaises(OSError):
                        self.initialize()
                before = self.snapshot()
                result = self.initialize()
                self.assertEqual(result["status"], "ALREADY_INITIALIZED" if boundary == "history" else "RECOVERED")
                after = self.snapshot()
                for name, data in before.items():
                    if name not in {"current-state.json", "checkpoints/latest.json",
                                    "statistics/current.json", "statistics/current.md"}:
                        self.assertEqual(after[name], data, name)
                self.assert_publication(read(self.run / "current-state.json"))

    def test_corrupt_snapshot_or_pointer_is_retained(self):
        self.initialize()
        for name in ("checkpoints/checkpoint-0001.json", "checkpoints/latest.json", "current-state.json"):
            path = self.run / name
            original = path.read_bytes()
            path.write_text('{"truncated":')
            with self.subTest(name=name):
                self.assert_blocked_unchanged()
            path.write_bytes(original)

    def test_unsafe_history_is_rejected_without_touching_target(self):
        target = self.root / "outside.json"
        target.write_text("outside\n")
        history = self.run / "history"
        history.mkdir(mode=0o700)
        (history / "hook-events.jsonl").symlink_to(target)
        self.assert_blocked_unchanged()
        self.assertEqual(target.read_text(), "outside\n")

    def test_no_public_identity_override(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.project), "--session", "startup-root"],
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.run / "current-state.json").exists())

    def test_partial_initial_history_is_preserved_and_recovered(self):
        self.initialize()
        current = read(self.run / "current-state.json")
        path = self.run / "history/iteration-0001.md"
        for partial in (b"", b"# Initial phase checkpoint\n"):
            path.write_bytes(partial)
            result = self.initialize()
            self.assertEqual(result["status"], "RECOVERED")
            self.assertEqual(path.read_bytes(), partial)
            next_state = read(self.run / "current-state.json")
            self.assertNotEqual(next_state["checkpoint_id"], current["checkpoint_id"])
            self.assert_publication(next_state)
            # Exercise a torn newest history file on the next iteration.
            current = next_state
            path = self.run / "history" / (current["checkpoint_id"].replace("checkpoint-", "iteration-") + ".md")

    def managed_intake(self):
        import worktree_manager as manager
        self.assertTrue(read(self.run / "run.json")["automatic_outer"])
        lease = read(self.run / "execution/interop.json")
        self.assertEqual(lease["mode"], "managed")
        self.assertFalse(lease["released"])
        return manager

    def test_managed_intake_requires_exact_active_outer_lease(self):
        self.managed_intake()
        path = self.run / "execution/interop.json"
        original = read(path)
        self.assertEqual(self.initialize()["status"], "INITIALIZED")
        path.unlink()
        self.assert_blocked_unchanged()
        path.parent.rmdir()
        self.assert_blocked_unchanged()
        write(path, {**original, "lease_id": "f" * 32})
        self.assert_blocked_unchanged()
        write(path, original)
        self.assertEqual(self.initialize()["status"], "ALREADY_INITIALIZED")

    def test_externally_released_outer_lease_cannot_initialize(self):
        manager = self.managed_intake()
        lease = read(self.run / "execution/interop.json")
        manager.task_lease_promote(cwd=self.project, owner_kind="agentic-sdlc",
                                   name=lease["name"], lease_id=lease["lease_id"],
                                   expected_head=lease["initial_head"], promoted_head=lease["initial_head"])
        with self.assertRaisesRegex(manager.WorktreeError, "automatic outer lease stays owned"):
            manager.task_lease_release(cwd=self.project, owner_kind="agentic-sdlc",
                                      name=lease["name"], lease_id=lease["lease_id"],
                                      promoted_head=lease["initial_head"])
        # Inject an external lease-owner transition after proving the public guard.
        import worktree_interop as lease_owner
        primary, _ = manager.discover_repository(self.project)
        released = lease_owner.release_task_lease(
            primary, name=lease["name"], token=lease["lease_id"], owner_kind="agentic-sdlc",
            observed_outer_head=lease["initial_head"],
            registered_worktrees={Path(row.path).resolve() for row in manager.list_worktrees(primary)},
            existing_branches=set(manager._git(
                primary, "for-each-ref", "--format=%(refname:short)", "refs/heads/",
            ).splitlines()),
        )
        self.assertEqual(released["state"], "released")
        manager._record_manifest_lease(
            primary, name=lease["name"], owner_kind="agentic-sdlc",
            token=lease["lease_id"], state="released",
        )
        self.assert_blocked_unchanged()


if __name__ == "__main__":
    unittest.main()
