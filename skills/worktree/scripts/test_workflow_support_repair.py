"""Real-Git support commits retain workflow authority and exact repair scope."""
import copy
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import workflow_objectives as objectives
import workflow_support_repair as repair
from workflow_state import WorkflowError, read, write


class SupportRepairTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.env = mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home),
                                               "CODEX_THREAD_ID": "coordinator", "SKILLS_AGENT": "codex"})
        self.env.start()
        self.addCleanup(self.env.stop)
        for args in (("init", "-b", "main"), ("config", "user.email", "fixture@example.com"),
                     ("config", "user.name", "Fixture")):
            self.git(*args)
        (self.repo / "app").mkdir()
        (self.repo / "app/README.md").write_text("application\n")
        self.catalog = self.repo / "skills"
        (self.catalog / "worktree").mkdir(parents=True)
        (self.catalog / "worktree/SKILL.md").write_text("fixture owner\n")
        (self.catalog / "helper.py").write_text("answer = 1\n")
        self.git("add", "-A")
        self.git("commit", "-m", "base")
        self.git("remote", "add", "origin", str(self.root / "origin.git"))
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.git("checkout", "-b", "feature/task")
        objective = {"outcome": "Implement application", "scope": ["app"],
                     "constraints": ["Repair workflow support and commit validated local source changes."],
                     "acceptance_criteria": ["Application checks pass"], "clarifications": [],
                     "provenance": {"kind": "direct_request", "source_sha256": "a" * 64}}
        with redirect_stdout(io.StringIO()):
            accepted = objectives.accept(self.repo / "app", self.home, "agentic-sdlc", "coordinator", objective)
        self.run = Path(accepted["run_dir"])
        self.source = mock.patch.object(repair, "_source_catalog", return_value=self.catalog)
        self.source.start()
        self.addCleanup(self.source.stop)
        self.base = self.git("rev-parse", "HEAD")
        (self.catalog / "helper.py").write_text("answer = 2\n")
        files = {"skills/helper.py": {"sha256": hashlib.sha256((self.catalog / "helper.py").read_bytes()).hexdigest(),
                                      "mode": "100644"}}
        report = {"schema": "workflow/support-repair-review-v1", "outcome": "passed",
                  "source_head": self.base, "files": files,
                  "checks": ["Synthetic regression fixture passed"],
                  "code_review": "passed", "security_review": "passed"}
        write(self.run / "context/repair-review.json", report)
        self.candidate = {"schema": "workflow/support-repair-candidate-v1", "operation_id": "fixture-repair",
                          "objective_sha256": accepted["objective_sha256"],
                          "authority": {"constraint_index": 0,
                                        "sha256": hashlib.sha256(objective["constraints"][0].encode()).hexdigest()},
                          "source_head": self.base, "source_branch": "feature/task", "files": files,
                          "review": {"path": "context/repair-review.json",
                                     "sha256": hashlib.sha256((self.run / "context/repair-review.json").read_bytes()).hexdigest()},
                          "message": "fix: repair workflow support"}

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args],
                                       stderr=subprocess.DEVNULL, text=True).strip()

    def seal(self, candidate=None, session="coordinator"):
        return repair.seal(self.run, session, candidate or self.candidate)

    def test_commit_is_exact_idempotent_and_does_not_advance_product(self):
        run_before = (self.run / "run.json").read_bytes()
        objective_before = (self.run / "objective.json").read_bytes()
        product = Path(read(self.run / "run.json")["project_root"])
        product_head = subprocess.check_output(["git", "-C", str(product), "rev-parse", "HEAD"])
        result = self.seal()
        self.assertEqual(result, self.seal())
        self.assertEqual(self.git("diff", "--name-only", self.base, "HEAD"), "skills/helper.py")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual((self.run / "run.json").read_bytes(), run_before)
        self.assertEqual((self.run / "objective.json").read_bytes(), objective_before)
        self.assertEqual(subprocess.check_output(["git", "-C", str(product), "rev-parse", "HEAD"]), product_head)

    def test_foreign_coordinator_and_stale_authority_are_rejected(self):
        with self.assertRaises(WorkflowError):
            self.seal(session="foreign")
        for key in ("objective_sha256", "constraint_hash", "constraint_index"):
            candidate = copy.deepcopy(self.candidate)
            if key == "objective_sha256":
                candidate[key] = "f" * 64
            elif key == "constraint_hash":
                candidate["authority"]["sha256"] = "f" * 64
            else:
                candidate["authority"][key] = True
            with self.assertRaises(WorkflowError):
                self.seal(candidate)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)

    def test_unrelated_dirt_source_drift_and_mode_changes_are_rejected(self):
        path = self.repo / "unrelated.txt"
        path.write_text("retain me\n")
        with self.assertRaises(WorkflowError):
            self.seal()
        self.assertEqual(path.read_text(), "retain me\n")
        path.unlink()
        helper = self.catalog / "helper.py"
        helper.chmod(0o755)
        with self.assertRaises(WorkflowError):
            self.seal()
        helper.chmod(0o644)
        helper.write_text("answer = 3\n")
        with self.assertRaises(WorkflowError):
            self.seal()
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)

    def test_product_paths_and_changed_review_cannot_be_admitted(self):
        candidate = copy.deepcopy(self.candidate)
        candidate["files"] = {"app/README.md": next(iter(candidate["files"].values()))}
        with self.assertRaises(WorkflowError):
            self.seal(candidate)
        review = self.run / "context/repair-review.json"
        review.write_bytes(review.read_bytes() + b"\n")
        with self.assertRaises(WorkflowError):
            self.seal()

    def test_fenced_run_cannot_commit(self):
        objectives.fence(self.run, "coordinator", "steering")
        with self.assertRaises(WorkflowError):
            self.seal()

    def test_frozen_execution_or_incomplete_review_cannot_commit(self):
        report_path = self.run / "context/repair-review.json"
        report = read(report_path)
        report["checks"] = "not a validation list"
        write(report_path, report)
        self.candidate["review"]["sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()
        with self.assertRaises(WorkflowError):
            self.seal()
        report["checks"] = ["Synthetic regression fixture passed"]
        write(report_path, report)
        self.candidate["review"]["sha256"] = hashlib.sha256(report_path.read_bytes()).hexdigest()
        write(self.run / "execution/fixture/coordinator.json", {"status": "integrated"})
        with self.assertRaisesRegex(WorkflowError, "frozen execution"):
            self.seal()
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)

    def test_interrupted_commit_recovers_exact_direct_child_once(self):
        original = repair.write
        def interrupt_result(path, *args, **kwargs):
            if path.name == "result.json":
                raise RuntimeError("fixture interruption after commit")
            return original(path, *args, **kwargs)
        with mock.patch.object(repair, "write", side_effect=interrupt_result):
            with self.assertRaisesRegex(RuntimeError, "after commit"):
                self.seal()
        committed = self.git("rev-parse", "HEAD")
        result = self.seal()
        self.assertEqual(result["head"], committed)
        candidate = copy.deepcopy(self.candidate)
        candidate["message"] = "different"
        with self.assertRaises(WorkflowError):
            self.seal(candidate)

    def test_source_provenance_requires_a_local_installed_marker(self):
        self.source.stop()
        installed = self.root / "installed/worktree"
        (installed / "scripts").mkdir(parents=True)
        marker = installed / ".install-source-id"
        marker.write_text("local:" + str(self.catalog / "worktree"))
        with mock.patch.object(repair, "__file__", str(installed / "scripts/workflow_support_repair.py")):
            self.assertEqual(repair._source_catalog(), self.catalog)
            marker.write_text("github:example/repository")
            with self.assertRaises(WorkflowError):
                repair._source_catalog()

    def test_standalone_installed_layout_cli_commits_with_real_provenance(self):
        installed = self.root / "installed"
        source_catalog = Path(__file__).resolve().parents[2]
        for name in ("worktree", "commit", "maintain-project-specs", "global-context-management"):
            shutil.copytree(source_catalog / name / "scripts", installed / name / "scripts",
                            ignore=shutil.ignore_patterns("__pycache__"))
        (installed / "worktree/.install-source-id").write_text("local:" + str(self.catalog / "worktree"))
        candidate = self.run / "context/repair-candidate.json"
        write(candidate, self.candidate)
        result = subprocess.run([sys.executable, "-B", str(installed / "worktree/scripts/workflow_intake.py"),
                                 "--owner", "agentic-sdlc", "seal-support-repair",
                                 "--run-dir", str(self.run), "--candidate", str(candidate)],
                                cwd=self.repo / "app", capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertNotEqual(self.git("rev-parse", "HEAD"), self.base)


if __name__ == "__main__":
    unittest.main()
