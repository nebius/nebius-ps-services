"""Real-Git admission and immutable-input regressions; no native-agent claims."""
from contextlib import contextmanager
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import workflow_inputs as inputs
import workflow_objectives as objectives
import workflow_projects as projects
import worktree_manager as manager
from workflow_state import WorkflowError, read, write


class ScopedAdmissionTests(unittest.TestCase):
    @contextmanager
    def fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            self.repo, self.home = root / "repo", root / "home"
            self.repo.mkdir()
            self.git("init", "-b", "main")
            self.git("config", "user.name", "Fixture")
            self.git("config", "user.email", "fixture@example.com")
            for name in ("clean/a.txt", "busy/b.txt", "shared/config.txt", "AGENTS.md", ".gitignore"):
                path = self.repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("baseline\n" if name != ".gitignore" else "ignored\n")
            self.git("add", "-A")
            self.git("commit", "-m", "baseline")
            self.git("remote", "add", "origin", str(root / "origin.git"))
            self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
            self.git("checkout", "-b", "feature/example-branch1")
            self.base = self.git("rev-parse", "HEAD")
            self.declaration = {"schema": inputs.SCHEMA, "base_head": self.base, "complete": True,
                                "claims": [{"kind": "prefix", "path": "shared"}]}
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home), "CODEX_THREAD_ID": "scoped-test"}), \
                    mock.patch("workflow_statistics.safe_record"), mock.patch("workflow_statistics.safe_clock"):
                yield

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True,
                                       stderr=subprocess.DEVNULL).strip()

    def accept(self, owner="implement", declaration=True, project="clean"):
        return objectives.accept(self.repo / project, self.home, owner, "scoped-test", {
            "outcome": "Update selected project", "scope": [project], "constraints": [],
            "acceptance_criteria": ["Selected project passes"], "clarifications": [],
            "provenance": {"kind": "direct_request", "source_sha256": "a" * 64}},
            input_dependencies=self.declaration if declaration else None)

    def add_gitlink(self):
        nested = self.repo / "vendor"
        nested.mkdir()
        def nested_git(*args):
            return subprocess.check_output(["git", "-C", str(nested), *args],
                                           stderr=subprocess.DEVNULL)
        nested_git("init", "-b", "main")
        nested_git("config", "user.name", "Fixture")
        nested_git("config", "user.email", "fixture@example.com")
        data = nested / "data/input.txt"
        data.parent.mkdir()
        data.write_text("baseline\n")
        nested_git("add", "-A")
        nested_git("commit", "-m", "nested baseline")
        (self.repo / ".gitmodules").write_text('[submodule "vendor"]\n\tpath = vendor\n\turl = ../vendor.git\n')
        self.git("add", "vendor", ".gitmodules")
        self.git("commit", "-m", "track shared gitlink")
        self.base = self.git("rev-parse", "HEAD")
        self.declaration["base_head"] = self.base
        return data

    def test_dirty_gitlink_blocks_nested_shared_inputs_for_both_owners(self):
        for owner in ("implement", "agentic-sdlc"):
            for claim in ({"kind": "exact", "path": "vendor/data/input.txt"},
                          {"kind": "prefix", "path": "vendor/data"}):
                with self.subTest(owner=owner, claim=claim), self.fixture():
                    data = self.add_gitlink()
                    data.write_text("uncommitted dependency\n")
                    self.assertEqual(manager.status_paths(self.repo), ["vendor"])
                    self.declaration["claims"] = [claim]
                    with self.assertRaises(WorkflowError):
                        self.accept(owner)
                    self.assertEqual(len(manager.list_worktrees(self.repo)), 1)

    def test_dirty_gitlink_blocks_new_read_and_write_claims(self):
        with self.fixture():
            data = self.add_gitlink()
            accepted = self.accept()
            run = Path(accepted["run_dir"])
            data.write_text("uncommitted dependency\n")
            added = {"kind": "exact", "path": "vendor/data/input.txt"}
            with self.assertRaises(WorkflowError):
                inputs.declare(run, {**self.declaration, "claims": [*self.declaration["claims"], added]})
            with self.assertRaises(WorkflowError):
                inputs.check_expansion(run, [added])

    def test_dependency_check_does_not_hide_configured_submodule_dirt(self):
        for key in ("submodule.vendor.ignore", "diff.ignoreSubmodules"):
            with self.subTest(key=key), self.fixture():
                data = self.add_gitlink()
                data.write_text("uncommitted dependency\n")
                self.git("config", key, "all")
                self.assertEqual(manager.status_paths(self.repo), [])
                # Observe hidden dirt even when declarations do not cross the
                # gitlink, so the unsupported-input guard cannot mask this check.
                self.assertIn("vendor", inputs.dirty_inputs(self.repo, self.declaration["claims"], base=self.base))
                inputs.check_source(self.repo, "clean", self.declaration, base=self.base)
                self.declaration["claims"] = [{"kind": "exact", "path": "vendor/data/input.txt"}]
                with self.assertRaises(WorkflowError):
                    self.accept()

    def test_gitlink_input_needs_supported_snapshot_even_when_status_is_clean(self):
        for ignored in (False, True):
            with self.subTest(ignored=ignored), self.fixture():
                data = self.add_gitlink()
                if ignored:
                    (self.repo / "vendor/.git/info/exclude").write_text("ignored-input\n")
                    data = self.repo / "vendor/ignored-input"
                    data.write_text("ignored dependency\n")
                self.assertEqual(manager.status_paths(self.repo, include_submodule_dirt=True), [])
                self.declaration["claims"] = [{"kind": "exact", "path": data.relative_to(self.repo).as_posix()}]
                with self.assertRaises(WorkflowError) as raised:
                    self.accept()
                self.assertEqual(raised.exception.code, "UNSUPPORTED_SUBMODULE_INPUT")

    def test_expanded_claim_does_not_reserve_human_sibling_bytes(self):
        with self.fixture():
            accepted = self.accept()
            run = Path(accepted["run_dir"])
            projects.claim(run, ["shared/owned"])
            (self.repo / "shared/config.txt").write_text("uncommitted sibling\n")
            inputs.check_expansion(run, [{"kind": "prefix", "path": "shared"}])
            self.assertEqual((self.repo / "shared/config.txt").read_text(), "uncommitted sibling\n")

    def test_both_owners_exclude_sibling_dirt_without_importing_or_changing_it(self):
        for owner in ("implement", "agentic-sdlc"):
            with self.subTest(owner=owner), self.fixture():
                busy = self.repo / "busy/b.txt"
                busy.write_text("staged\n")
                self.git("add", "busy/b.txt")
                busy.write_text("unstaged\n")
                (self.repo / "busy/untracked.txt").write_text("untracked\n")
                before = (self.git("rev-parse", "HEAD"), self.git("ls-files", "--stage"),
                          self.git("status", "--porcelain"), busy.read_bytes())
                accepted = self.accept(owner)
                outer = Path(accepted["project_root"]).parent
                self.assertEqual((outer / "busy/b.txt").read_text(), "baseline\n")
                self.assertFalse((outer / "busy/untracked.txt").exists())
                self.assertEqual(before, (self.git("rev-parse", "HEAD"), self.git("ls-files", "--stage"),
                                         self.git("status", "--porcelain"), busy.read_bytes()))

    def test_human_input_edits_do_not_enter_either_owned_snapshot(self):
        for owner in ("implement", "agentic-sdlc"):
            with self.subTest(owner=owner), self.fixture():
                (self.repo / "clean/a.txt").write_text("human draft\n")
                (self.repo / "AGENTS.md").write_text("uncommitted instructions\n")
                before = self.git("status", "--porcelain")
                accepted = self.accept(owner)
                outer = Path(accepted["project_root"]).parent
                self.assertNotEqual((outer / "clean/a.txt").read_text(), "human draft\n")
                self.assertEqual((outer / "AGENTS.md").read_text(), "baseline\n")
                self.assertEqual(self.git("status", "--porcelain"), before)

    def test_optional_declaration_can_be_absent_but_supplied_values_are_exact(self):
        with self.fixture():
            (self.repo / "busy/b.txt").write_text("dirty\n")
            self.accept(declaration=False)
        for bad in ("incomplete", "stale"):
            with self.subTest(case=bad), self.fixture():
                if bad == "incomplete":
                    self.declaration["complete"] = False
                else:
                    self.declaration["base_head"] = "0" * 40
                with self.assertRaises(WorkflowError):
                    self.accept()
                self.assertEqual(len(manager.list_worktrees(self.repo)), 1)

    def test_ignored_uncommitted_files_cannot_supply_declared_reads(self):
        with self.fixture():
            (self.repo / "ignored").write_text("uncommitted dependency\n")
            self.declaration["claims"] = [{"kind": "exact", "path": "ignored"}]
            with self.assertRaises(WorkflowError):
                self.accept()
        with self.fixture():
            (self.repo / "shared/ignored").write_text("uncommitted dependency\n")
            accepted = self.accept()
            self.assertFalse((Path(accepted["project_root"]).parent / "shared/ignored").exists())

    def test_creation_crash_cannot_reuse_an_outer_from_another_declared_base(self):
        with self.fixture():
            original = projects.update
            def crash(*args, **kwargs):
                if kwargs.get("state") == "allocated":
                    raise RuntimeError("creation crash")
                return original(*args, **kwargs)
            with mock.patch.object(projects, "update", side_effect=crash), self.assertRaises(RuntimeError):
                self.accept()
            self.assertEqual(len(manager.list_worktrees(self.repo)), 2)
            self.git("commit", "--allow-empty", "-m", "advance original")
            self.declaration["base_head"] = self.git("rev-parse", "HEAD")
            # Replay the interrupted intake; continuation requires a completed
            # runtime allocation and checks that separate boundary first.
            with self.assertRaisesRegex(WorkflowError, "captured source"):
                self.accept()
            self.assertEqual(len(manager.list_worktrees(self.repo)), 2)

    def test_whole_repository_and_human_rename_use_committed_input(self):
        for scope in ("clean", "."):
            with self.subTest(scope=scope), self.fixture():
                self.git("mv", "busy/b.txt", "clean/b.txt")
                before = self.git("status", "--porcelain")
                accepted = self.accept(project=scope)
                selected = Path(accepted["project_root"])
                outer = selected.parent if scope == "clean" else selected
                self.assertTrue((outer / "busy/b.txt").exists())
                self.assertFalse((outer / "clean/b.txt").exists())
                self.assertEqual(self.git("status", "--porcelain"), before)

    def test_second_preflight_does_not_import_racing_human_dirt(self):
        with self.fixture():
            original = manager._add_worktree_unlocked
            def race(**kwargs):
                (self.repo / "clean/a.txt").write_text("racing writer\n")
                return original(**kwargs)
            with mock.patch.object(manager, "_add_worktree_unlocked", side_effect=race):
                accepted = self.accept()
            self.assertNotEqual((Path(accepted["project_root"]) / "a.txt").read_text(), "racing writer\n")
            self.assertEqual((self.repo / "clean/a.txt").read_text(), "racing writer\n")

    def test_second_preflight_rejects_changed_declaration(self):
        with self.fixture():
            original = manager._add_worktree_unlocked
            def race(**kwargs):
                changed = {**self.declaration, "claims": []}
                write(kwargs["automatic_run"] / "input-dependencies.json", changed)
                return original(**kwargs)
            with mock.patch.object(manager, "_add_worktree_unlocked", side_effect=race), \
                    self.assertRaisesRegex((WorkflowError, manager.WorktreeError), "input changed"):
                self.accept()

    def test_queued_source_advance_retains_original_committed_input(self):
        with self.fixture():
            with mock.patch.object(projects, "admit", return_value=False):
                accepted = self.accept()
            self.git("commit", "--allow-empty", "-m", "source advance")
            result = objectives.continue_run(self.repo / "clean", self.home, "implement", "scoped-test")
            selected = Path(result["project_root"])
            self.assertEqual(manager._git(selected, "rev-parse", "HEAD"), self.base)
            self.assertEqual(result["run_dir"], accepted["run_dir"])

    def test_expanded_write_claims_remain_in_owned_snapshot(self):
        with self.fixture():
            accepted = self.accept()
            (self.repo / "busy/b.txt").write_text("dirty\n")
            inputs.check_expansion(Path(accepted["run_dir"]), [{"kind": "exact", "path": "busy/b.txt"}])
            self.assertEqual((self.repo / "busy/b.txt").read_text(), "dirty\n")

    def test_archive_preserves_earlier_declaration_and_detects_tampering(self):
        with self.fixture():
            accepted = self.accept()
            run = Path(accepted["run_dir"])
            key = inputs.current_digest(run)
            replacement = {**self.declaration, "claims": []}
            inputs.declare(run, replacement)
            self.assertEqual(inputs.frozen(run, key), self.declaration)
            self.assertNotEqual(inputs.current_digest(run), key)
            write(run / "input-declarations" / (key + ".json"), replacement)
            with self.assertRaisesRegex(WorkflowError, "digest changed"):
                inputs.frozen(run, key)

    def test_frozen_run_requires_fenced_replanning_for_new_inputs(self):
        with self.fixture():
            accepted = self.accept()
            run = Path(accepted["run_dir"])
            write(run / "bases/FEAT-001/example.json", {"frozen": True})
            with self.assertRaisesRegex(WorkflowError, "steering"):
                inputs.declare(run, {**self.declaration, "claims": []})
            self.assertEqual(read(run / "input-dependencies.json"), self.declaration)


if __name__ == "__main__":
    unittest.main()
