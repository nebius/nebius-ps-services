"""Real-Git support commits retain workflow authority and exact repair scope."""
import copy
from contextlib import redirect_stdout
import hashlib
import io
import json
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
        self.human = self.repo
        from workflow_support_workspace import allocate
        authority = {"constraint_index": 0, "sha256": hashlib.sha256(objective["constraints"][0].encode()).hexdigest()}
        workspace = allocate(self.run, "coordinator", {"operation_id": "fixture-repair", "files": ["skills/helper.py"], "authority": authority})
        self.repo = Path(workspace["checkout"])
        self.catalog = self.repo / "skills"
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
                          "source_head": self.base, "source_branch": workspace["branch"], "files": files,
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

    @unittest.skipUnless((Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts/repair_control.py").is_file(),
                         "Historical repair owner was retired; no active plugin dependency")
    def test_hq_source_repair_keeps_product_custody_and_charged_dispatch(self):
        import workflow_hq as hq
        from workflow_support_revision import _repair_owner
        import workflow_support_workspace as workspace
        _repair_owner()
        import repair_control
        hq.continue_project(self.human / "app", self.home, "hq")
        request = {"operation_id": "hq-repair", "execution": "FEAT-001",
                   "dispatch_id": "retained-dispatch", "files": ["skills/helper.py"]}
        # Accounting has its own owner tests; this seam fixes one charged dispatch.
        with mock.patch.object(repair_control, "_load_control", return_value={}), \
             mock.patch.object(repair_control, "_pending_repair", return_value=({}, {"dispatch_id": "retained-dispatch"})):
            receipt = hq.request_support(self.run, "coordinator", request)
            before = (self.run / "run.json").read_bytes()
            with mock.patch("workflow_author_operations.guard_mutation", side_effect=AssertionError("product custody")), \
                 mock.patch("workflow_deferred_writers.repair_quiescence", side_effect=AssertionError("worker drain")):
                allocated = workspace.allocate(self.run, "hq", {"operation_id": "hq-repair",
                    "files": request["files"], "authority": self.candidate["authority"]}, hq_generation=1)
                checkout = Path(allocated["checkout"])
                (checkout / "skills/helper.py").write_text("answer = 2\n")
                candidate = {**self.candidate, "operation_id": "hq-repair", "source_branch": allocated["branch"]}
                result = repair.seal(self.run, "hq", candidate, hq_generation=1)
                self.assertEqual(result, repair.seal(self.run, "hq", candidate, hq_generation=1))
            self.assertEqual(hq.request_support(self.run, "coordinator", request), receipt)
            with self.assertRaises(WorkflowError):
                workspace.allocate(self.run, "hq", {"operation_id": "hq-repair",
                    "files": ["skills/other.py"], "authority": candidate["authority"]}, hq_generation=1)
            self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_packaging_requires_exact_reviewed_revision_and_receipt(self):
        from workflow_support_workspace import load, authenticate_revision
        record = load(self.run, "fixture-repair")
        with self.assertRaises(WorkflowError):
            authenticate_revision(record)
        self.seal()
        record = load(self.run, "fixture-repair")
        self.assertEqual(authenticate_revision(record), record)
        helper = self.catalog / "helper.py"
        helper.write_text("answer = 3\n")
        with self.assertRaises(WorkflowError):
            authenticate_revision(record)
        helper.write_text("answer = 2\n")
        receipt = self.run / "support-repairs/fixture-repair/result.json"
        original = receipt.read_bytes()
        write(receipt, {"forged": True})
        with self.assertRaises(WorkflowError):
            authenticate_revision(record)
        receipt.write_bytes(original)
        self.assertEqual(authenticate_revision(record), record)

    def test_allocation_recovers_ref_creation_before_worktree_creation(self):
        import workflow_support_workspace as workspace
        candidate = {"operation_id": "interrupted-repair", "files": ["skills/helper.py"],
                     "authority": self.candidate["authority"]}
        original = workspace._git
        def interrupted(path, *args):
            if args[:2] == ("worktree", "add"):
                original(path, "branch", args[4], args[-1])
                raise RuntimeError("interrupted after ref creation")
            return original(path, *args)
        with mock.patch.object(workspace, "_git", side_effect=interrupted), self.assertRaises(RuntimeError):
            workspace.allocate(self.run, "coordinator", candidate)
        record = workspace.allocate(self.run, "coordinator", candidate)
        self.assertEqual(original(Path(record["checkout"]), "rev-parse", "HEAD"), record["input_head"])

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

    def test_fenced_run_cannot_allocate_repair_workspace(self):
        from workflow_support_workspace import allocate
        objectives.fence(self.run, "coordinator", "cancelled")
        before = (self.git("show-ref"), self.git("worktree", "list", "--porcelain"))
        with self.assertRaises(WorkflowError):
            allocate(self.run, "coordinator", {"operation_id": "fenced-repair",
                     "files": ["skills/helper.py"], "authority": self.candidate["authority"]})
        self.assertEqual(before, (self.git("show-ref"), self.git("worktree", "list", "--porcelain")))
        self.assertFalse((self.run / "support-repairs/fenced-repair").exists())

    def test_active_author_custody_blocks_repair_allocation(self):
        from workflow_support_workspace import allocate
        with mock.patch("workflow_author_operations.guard_mutation", side_effect=WorkflowError("AUTHOR_BUSY", "active author")):
            with self.assertRaises(WorkflowError):
                allocate(self.run, "coordinator", {"operation_id": "busy-repair",
                         "files": ["skills/helper.py"], "authority": self.candidate["authority"]})
        self.assertFalse((self.run / "support-repairs/busy-repair").exists())

    def test_incomplete_review_blocks_but_quiescent_unfinished_execution_can_repair(self):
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
        self.seal()
        self.assertNotEqual(self.git("rev-parse", "HEAD"), self.base)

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

    @unittest.skipUnless((Path(__file__).resolve().parents[2] / "sdlc-classify-failure/scripts/repair_control.py").is_file(),
                         "Historical repair owner was retired; no active plugin dependency")
    def test_supported_installer_packages_sealed_owned_repair_without_activation(self):
        from workflow_support_workspace import allocate
        # Fixture setup supplies a complete independent source repository.
        source = self.human / "skills"
        shutil.copytree(Path(__file__).resolve().parents[2], source, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for args in (("add", "-A"), ("commit", "-qm", "fixture full source")):
            subprocess.run(["git", "-C", str(self.human), *args], check=True)
        record = allocate(self.run, "coordinator", {"operation_id": "bundle-repair",
                          "files": ["skills/worktree/SKILL.md"], "authority": self.candidate["authority"]})
        checkout = Path(record["checkout"])
        relative = "skills/worktree/SKILL.md"
        file = checkout / relative
        original = (self.human / relative).read_bytes()
        file.write_bytes(file.read_bytes() + b"\nQualified repair fixture.\n")
        files = {relative: {"sha256": hashlib.sha256(file.read_bytes()).hexdigest(), "mode": "100644"}}
        review = self.run / "context/bundle-review.json"
        write(review, {"schema": "workflow/support-repair-review-v1", "outcome": "passed",
                       "source_head": record["input_head"], "files": files,
                       "checks": ["Synthetic reviewed source fixture"], "code_review": "passed", "security_review": "passed"})
        candidate = {**self.candidate, "operation_id": "bundle-repair", "source_head": record["input_head"],
                     "source_branch": record["branch"], "files": files,
                     "review": {"path": "context/bundle-review.json", "sha256": hashlib.sha256(review.read_bytes()).hexdigest()}}
        repair.seal(self.run, "coordinator", candidate)
        ignored = checkout / "skills/worktree/scripts/local_runtime.py"
        exclude = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / "info/exclude"
        with exclude.open("a") as stream:
            stream.write("\nskills/worktree/scripts/local_runtime.py\n")
        ignored.write_text("unreviewed = True\n")
        before = (self.run / "runtime/current.json").read_bytes()
        result = subprocess.run([sys.executable, "-B", str(checkout / "skills/worktree/scripts/workflow_runtime_install.py"),
                                 "--run-dir", str(self.run), "--operation", "bundle-repair"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        packaged = json.loads(result.stdout)
        self.assertEqual(packaged["status"], "PACKAGED")
        self.assertEqual(packaged["activation"], "NOT_OBSERVED")
        self.assertEqual((Path(packaged["bundle"]["catalog"]) / "worktree/SKILL.md").read_bytes(), file.read_bytes())
        self.assertFalse((Path(packaged["bundle"]["catalog"]) / "worktree/scripts/local_runtime.py").exists())
        manifest = read(Path(packaged["bundle"]["catalog"]).parent / "manifest.json")
        sealed = self.git("rev-parse", record["branch"])
        self.assertEqual(manifest["reviewed_source"]["commit"], sealed)
        self.assertEqual(manifest["modes"]["worktree/SKILL.md"], "100644")
        self.assertEqual((self.run / "runtime/current.json").read_bytes(), before)
        self.assertEqual((self.human / relative).read_bytes(), original)
        import workflow_runtime_install as installer
        import workflow_hq as hq
        from workflow_support_revision import _repair_owner
        _repair_owner()
        import repair_control
        hq.continue_project(self.human / "app", self.home, "repair-hq")
        request = {"operation_id": "bundle-repair", "execution": "FEAT-001",
                   "dispatch_id": "same-charged-dispatch", "files": [relative]}
        with mock.patch.object(repair_control, "_load_control", return_value={}), \
             mock.patch.object(repair_control, "_pending_repair", return_value=({}, {"dispatch_id": "same-charged-dispatch"})):
            hq.request_support(self.run, "coordinator", request)
            with mock.patch("workflow_deferred_writers.repair_quiescence", side_effect=AssertionError("product drain")):
                hq_bundle = installer.package(self.run, "bundle-repair", "repair-hq", hq_generation=1)
            self.assertEqual(hq_bundle, packaged["bundle"])
            self.assertEqual((self.run / "runtime/current.json").read_bytes(), before)
        build = installer.build
        def changed_after_authentication(*args, **kwargs):
            file.write_bytes(file.read_bytes() + b"unreviewed after authentication\n")
            return build(*args, **kwargs)
        with mock.patch.object(installer, "build", side_effect=changed_after_authentication):
            with self.assertRaises(WorkflowError):
                installer.package(self.run, "bundle-repair", "coordinator")
        self.assertEqual((self.run / "runtime/current.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
