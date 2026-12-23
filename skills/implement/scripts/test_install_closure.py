"""Disposable scoped install and genuine fixture receipt-to-commit proof."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CATALOG = Path(__file__).resolve().parents[2]
SELECTION = ("implement", "commit", "worktree", "global-context-management",
             "maintain-project-specs", "align", "code-review", "apply-security", "linter")


class InstalledImplementTests(unittest.TestCase):

    def test_scoped_install_and_native_owner_preserve_other_project(self):
        with tempfile.TemporaryDirectory(prefix="implement-install-") as temporary:
            base = Path(temporary).resolve()
            home = base / "home"
            home.mkdir()
            agent = base / "agent"
            agent.mkdir(mode=0o700)
            catalog = agent / "plugins/cache/nebius-ps-services/skills/0.2.0"
            unrelated = home / ".agents/skills/fixture-unrelated"
            unrelated.mkdir(parents=True)
            (unrelated / "SKILL.md").write_text("preserved\n")
            env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(agent),
                   "CODEX_THREAD_ID": "fixture-root", "SKILLS_AGENT": "codex", "NO_COLOR": "1"}

            def run(*args, cwd=base, input=None, ok=True):
                result = subprocess.run(args, cwd=cwd, env=env, input=input,
                                        text=True, capture_output=True, timeout=120)
                if ok:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result

            shutil.copytree(CATALOG, catalog, ignore=shutil.ignore_patterns("__pycache__", ".venv", ".pytest_cache", ".ruff_cache"))
            (agent / "config.toml").write_text('[plugins."skills@nebius-ps-services"]\nenabled=true\n[marketplaces.nebius-ps-services]\nsource_type="local"\nsource="/fixture"\n')
            env["PLUGIN_ROOT"] = str(catalog)
            env["PLUGIN_DATA"] = str(agent / "plugins/data/fixture")
            runtime = run(sys.executable, "-B", "-c",
                          f"import runpy; from pathlib import Path; m=runpy.run_path({str(catalog / 'global-context-management/scripts/hook_runtime.py')!r}); print(m['plugin_runtime'](Path({str(catalog)!r}), 'codex'))")
            hooks = Path(runtime.stdout.strip())
            self.assertEqual((unrelated / "SKILL.md").read_text(), "preserved\n")
            for relative in ("commit/scripts/implement_local.py", "commit/scripts/implement_milestone.py", "implement/references/worktree-cleanup.md",
                             "implement/scripts/delivery_drafts.py", "implement/scripts/checkpoint.py",
                             "implement/assets/hooks/implement_ready_queue.py",
                             "implement/assets/hooks/implement_heartbeat_state.py",
                             "implement/references/ready-queue.md"):
                self.assertEqual((catalog / relative).read_bytes(), (CATALOG / relative).read_bytes())
            project = base / "project"
            project.mkdir()
            def git(*args):
                return run("git", *args, cwd=project).stdout.strip()
            git("init", "-q")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.com")
            (project / "task").mkdir()
            (project / "task/code").write_text("before\n")
            (project / "other").write_text("original\n")
            git("add", "-A")
            git("commit", "-qm", "base")
            git("switch", "-qc", "feature/human")
            hook = hooks / "commit_intent.py"
            run(sys.executable, "-B", str(hook), cwd=project, input=json.dumps({
                "hook_event_name": "UserPromptSubmit", "cwd": str(project),
                "session_id": "fixture-root", "turn_id": "fixture-turn", "agent_type": "root",
                "prompt": "Implement the accepted plan with scoped local commits.",
            }))
            receipt = next((agent / "commit-transactions").glob("*/sessions/*/intent.json"))
            digest = hashlib.sha256((json.dumps(json.loads(receipt.read_text()), indent=2, sort_keys=True) + "\n").encode()).hexdigest()
            helper = catalog / "commit/scripts/commit_transaction.py"

            def call(action, *options):
                return json.loads(run(sys.executable, "-B", str(helper), "implement-" + action,
                                      "--origin-root", str(project), "--session-id", "fixture-root",
                                      *options, cwd=project).stdout)

            from test_objective_acceptance import fixture_scope, receipt_fixture
            task = call("begin", "--intent-sha256", digest, "--plan-sha256", "a" * 64,
                        "--objective-contract-sha256", fixture_scope()[2],
                        "--project-scope", "task", "--allow-slice", "first")["task"]
            baseline = base / "baseline"
            git("worktree", "add", "-qb", "feature/baseline", str(baseline))
            owner = call("status", "--task", task)["owner_sha256"]
            shared = ("--task", task, "--expected-owner-sha256", owner, "--intent-sha256", digest,
                      "--quiescence-verified")
            call("baseline", *shared, "--worktree", str(baseline), "--expected-ref", "refs/heads/feature/baseline",
                 "--expected-head", git("rev-parse", "HEAD"))
            worker = base / "worker"
            git("worktree", "add", "-qb", "feature/worker", str(worker))
            (worker / "task/code").write_text("accepted\n")
            (project / "other").write_text("staged\n")
            git("add", "other")
            (project / "other").write_text("unstaged\n")
            original_index = (project / ".git/index").read_bytes()
            manifest = base / "paths.json"
            manifest.write_text(json.dumps({"paths": ["task/code"]}))
            manifest.chmod(0o600)
            call("register", "--task", task, "--slice-id", "first", "--worktree", str(worker),
                 "--expected-head", git("rev-parse", "HEAD"), "--paths", str(manifest))
            prepared = call("prepare", "--task", task, "--slice-id", "first")
            result = call("execute", "--task", task, "--slice-id", "first", "--token", prepared["token"],
                          "--reviewed-tree", prepared["candidate_tree"], "--message", "Accepted slice")
            self.assertEqual(result["status"], "committed")
            self.assertEqual((project / ".git/index").read_bytes(), original_index)
            self.assertEqual((project / "other").read_text(), "unstaged\n")
            self.assertEqual(git("show", ":other"), "staged")
            git("-C", str(baseline), "merge", "--ff-only", result["commit"])
            receipt = receipt_fixture(worker / "task", agent, result["commit"], "a" * 64, base, package=catalog)
            delivery = call("deliver", *shared, "--expected-origin-ref", "refs/heads/feature/human",
                            "--expected-origin-head", git("rev-parse", "HEAD"), "--accepted-commit", result["commit"],
                            "--reviewed-tree", prepared["candidate_tree"], "--verification-sha256", receipt["sha256"],
                            "--worktree", str(worker), "--worktree", str(baseline))
            key = delivery["milestone_sha256"]
            self.assertEqual(git("rev-parse", "HEAD"), result["commit"])
            self.assertEqual(git("show", ":other"), "staged")
            self.assertEqual((project / "other").read_text(), "unstaged\n")
            for lane in (worker, baseline):
                call("retire", *shared, "--milestone-sha256", key, "--worktree", str(lane))
                self.assertFalse(lane.exists())
            summary = base / "summary.md"
            summary.write_text("Accepted fixture result. All lanes retired.")
            summary.chmod(0o600)
            saved = json.loads(run(sys.executable, "-B", str(catalog / "implement/scripts/checkpoint.py"),
                                   "save", "--agent-home", str(agent), "--project-root", str(project / "task"),
                                   "--task-id", "fixture", "--summary", str(summary), "--expected-sha256", "absent",
                                   "--quiescence", "verified", "--host", "codex", "--session-id", "fixture-root",
                                   "--milestone-sha256", key).stdout)
            final = call("release", *shared, "--checkpoint-id", "fixture", "--project-scope", "task",
                         "--checkpoint-sha256", saved["sha256"], "--completed")
            self.assertEqual(final["status"], "COMPLETED")
            denied = run(sys.executable, "-B", str(CATALOG / "commit/scripts/commit_transaction.py"),
                         "implement-status", "--origin-root", str(project), "--session-id", "fixture-root",
                         "--task", task, cwd=project, ok=False)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("canonical installed", denied.stdout)


if __name__ == "__main__":
    unittest.main()
