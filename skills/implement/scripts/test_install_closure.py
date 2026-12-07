"""Disposable scoped install and genuine fixture receipt-to-commit proof."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

CATALOG = Path(__file__).resolve().parents[2]
SELECTION = ("implement", "commit", "worktree", "global-context-management",
             "maintain-project-specs", "align", "code-review", "apply-security", "linter")


class InstalledImplementTests(unittest.TestCase):
    def test_heartbeat_native_registration_repeated_install_and_claude_rejection(self):
        with tempfile.TemporaryDirectory(prefix="heartbeat-install-") as temporary:
            base = Path(temporary).resolve()
            home = base / "home"
            home.mkdir()
            agent = base / "codex"
            hooks = agent / "hooks"
            hooks.mkdir(parents=True, mode=0o700)
            unrelated = hooks / "unrelated.sh"
            unrelated.write_text("#!/bin/sh\nexit 0\n")
            unrelated.chmod(0o700)
            unrelated_entry = {"matcher": "fixture-tool", "hooks": [
                {"type": "command", "command": str(unrelated), "timeout": 7},
            ]}
            settings = agent / "hooks.json"
            settings.write_text(json.dumps({"fixtureSetting": "preserved", "hooks": {
                "PostToolUse": [unrelated_entry],
            }}))
            env = {**os.environ, "HOME": str(home), "CODEX_HOME": str(agent),
                   "CODEX_THREAD_ID": "fixture-root", "SKILLS_AGENT": "codex", "NO_COLOR": "1"}

            def run(command, *, environment=env, input=None, ok=True):
                result = subprocess.run(command, cwd=base, env=environment, text=True,
                                        input=input, capture_output=True, timeout=120)
                if ok:
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result

            command = ["bash", str(CATALOG / "install-skills.sh"), "--agent", "codex"]
            for name in SELECTION:
                command += ["--skill", name]
            run(command + [str(CATALOG), str(home / ".agents/skills")])
            self.assertEqual((hooks / "global_context_state.py").read_bytes(),
                             (CATALOG / "global-context-management/assets/global_context_state.py.template").read_bytes())
            self.assertFalse((hooks / "session_start_context.py").exists())
            self.assertFalse((hooks / "user_prompt_context.py").exists())
            self.assertFalse((home / ".agents/skills/config-codex").exists())
            hook_command = ["bash", str(CATALOG / "install-skills.sh"), "--agent", "codex",
                            "--install-hooks", str(CATALOG / "implement/assets/hooks"),
                            "--register-hooks", "--refresh-hook-registrations"]
            run(hook_command)
            first = settings.read_bytes()
            run(hook_command)
            self.assertEqual(settings.read_bytes(), first)
            registered = json.loads(first)
            self.assertEqual(registered["fixtureSetting"], "preserved")
            self.assertIn(unrelated_entry, registered["hooks"]["PostToolUse"])
            self.assertEqual(unrelated.read_text(), "#!/bin/sh\nexit 0\n")
            entry = hooks / "implement_dispatch_heartbeat.py"
            for name in ("implement_dispatch_heartbeat.py", "implement_heartbeat_state.py"):
                self.assertEqual((hooks / name).read_bytes(),
                                 (CATALOG / "implement/assets/hooks" / name).read_bytes())
            self.assertTrue((hooks / "global_context_state.py").is_file())
            observed = {}
            for event, entries in registered["hooks"].items():
                for registration in entries:
                    for handler in registration["hooks"]:
                        if "implement_dispatch_heartbeat.py" in handler["command"]:
                            self.assertNotIn(event, observed)
                            self.assertEqual(shlex.split(handler["command"]),
                                             ["SKILLS_AGENT=codex", "python3", "-B",
                                              "${CODEX_HOME:-$HOME/.codex}/hooks/implement_dispatch_heartbeat.py"])
                            self.assertNotIn("hook_runtime.py", handler["command"])
                            observed[event] = (registration, handler)
            self.assertEqual(set(observed), {"PostToolUse", "Interrupt", "Stop", "SessionEnd", "SessionStart"})
            self.assertIs(observed["PostToolUse"][1]["async"], True)
            self.assertEqual(observed["PostToolUse"][1]["timeout"], 3660)
            for event in ("Interrupt", "Stop", "SessionEnd", "SessionStart"):
                self.assertFalse(observed[event][1].get("async", False))
                self.assertEqual(observed[event][1]["timeout"], 3)
            self.assertEqual(observed["SessionStart"][0]["matcher"], "startup|resume")
            inactive = run(["bash", "-c", observed["PostToolUse"][1]["command"]], input=json.dumps({
                "hook_event_name": "PostToolUse", "cwd": str(base), "session_id": "fixture-root",
            }))
            self.assertEqual(inactive.stdout, "")
            # Source registration cannot silently route through the generic
            # adapter's 35-second subprocess ceiling on either installation.
            def gated_cli(action, *selectors):
                argv = [sys.executable, "-B", str(entry), "--origin-root", str(base),
                        "--session-id", "fixture-root", action, *selectors]
                decision = run([sys.executable, "-B", str(hooks / "pre_tool_use_sdlc_policy.py")],
                               input=json.dumps({"hook_event_name": "PreToolUse", "cwd": str(base),
                                   "session_id": "fixture-root", "agent_type": "root",
                                   "tool_name": "Bash", "tool_input": {"command": shlex.join(argv)}}))
                self.assertEqual(decision.stdout.strip(), "")
                return json.loads(run(argv).stdout)

            self.assertEqual(gated_cli("status")["status"], "inactive")
            started = gated_cli("start", "--expected-epoch", "absent", "--expected-generation", "absent")
            self.assertEqual(started["status"], "active")
            # Exercise the actual installed runtime parser and state owner with
            # an accelerated fixture clock only; this is not native timer proof.
            fixture_tick = (
                "import runpy, time\n"
                f"namespace = runpy.run_path({str(entry)!r}, run_name='installed_fixture')\n"
                f"heartbeat = namespace['_load_skill_support']('implement-heartbeat', {str(entry)!r}, "
                "'implement/assets/hooks/implement_dispatch_heartbeat.py')['implement_heartbeat_state']\n"
                f"store = heartbeat.Store(heartbeat.Path({str(agent)!r}), {str(base)!r}, 'fixture-root', "
                "clock=lambda: time.monotonic() + 601)\n"
                "outputs = []\nstore.wait_once(outputs.append)\nassert len(outputs) == 1\n"
            )
            run([sys.executable, "-B", "-c", fixture_tick])
            pending = gated_cli("status")
            acknowledged = gated_cli("review-ack", "--generation", started["generation"],
                                     "--token", pending["pending_token"], "--outcome", "none")
            self.assertEqual(acknowledged["status"], "acknowledged")
            self.assertEqual(gated_cli("stop", "--generation", started["generation"])["status"], "inactive")

            claude = base / "claude"
            (claude / "hooks").mkdir(parents=True, mode=0o700)
            (claude / "hooks/unrelated.sh").write_bytes(unrelated.read_bytes())
            (claude / "settings.json").write_text('{"fixtureSetting":"preserved","hooks":{}}\n')
            before = {str(p.relative_to(claude)): (p.read_bytes(), p.stat().st_mode)
                      for p in claude.rglob("*") if p.is_file()}
            claude_env = {key: value for key, value in env.items() if key != "CODEX_THREAD_ID"}
            claude_env.update(SKILLS_AGENT="claude", CLAUDE_CONFIG_DIR=str(claude))
            rejected = run(["bash", str(CATALOG / "install-skills.sh"), "--agent", "claude",
                            "--install-hooks", str(CATALOG / "implement/assets/hooks"), "--register-hooks"],
                           environment=claude_env, ok=False)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("no reviewed host adapter", rejected.stdout + rejected.stderr)
            self.assertEqual(before, {str(p.relative_to(claude)): (p.read_bytes(), p.stat().st_mode)
                                      for p in claude.rglob("*") if p.is_file()})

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
