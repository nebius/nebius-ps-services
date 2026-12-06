"""Disposable scoped install and genuine fixture receipt-to-commit proof."""
import hashlib
import json
import os
from pathlib import Path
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
            catalog = home / ".agents/skills"
            unrelated = catalog / "fixture-unrelated"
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

            command = ["bash", str(CATALOG / "install-skills.sh"), "--agent", "codex"]
            for name in SELECTION:
                command += ["--skill", name]
            command += [str(CATALOG), str(catalog)]
            run(*command)
            self.assertEqual((unrelated / "SKILL.md").read_text(), "preserved\n")
            for relative in ("commit/scripts/implement_local.py", "implement/references/worktree-cleanup.md"):
                self.assertEqual((catalog / relative).read_bytes(), (CATALOG / relative).read_bytes())
            self.assertEqual((agent / "hooks/pre_tool_use_sdlc_policy.py").read_bytes(),
                             (CATALOG / "worktree/assets/hooks/pre_tool_use_sdlc_policy.py").read_bytes())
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
            hook = agent / "hooks/commit_intent.py"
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

            task = call("begin", "--intent-sha256", digest, "--plan-sha256", "a" * 64,
                        "--project-scope", "task", "--allow-slice", "first")["task"]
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
            call("close", "--task", task)
            denied = run(sys.executable, "-B", str(CATALOG / "commit/scripts/commit_transaction.py"),
                         "implement-status", "--origin-root", str(project), "--session-id", "fixture-root",
                         "--task", task, cwd=project, ok=False)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("canonical installed", denied.stdout)


if __name__ == "__main__":
    unittest.main()
