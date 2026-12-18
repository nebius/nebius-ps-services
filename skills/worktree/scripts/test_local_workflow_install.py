"""Complete native package dependency closure; no copied-skill install modes."""
from pathlib import Path
import json
import unittest

SKILLS = Path(__file__).resolve().parents[2]
REQUIRED = (
    "implement/references/implementation-loop.md",
    "implement/references/worktree-cleanup.md",
    "implement/scripts/delivery_drafts.py",
    "commit/scripts/commit_transaction.py",
    "commit/scripts/implement_local.py", "commit/scripts/implement_milestone.py",
    "global-context-management/references/agent-hosts.md",
    "global-context-management/scripts/host_memory.py",
    "global-context-management/scripts/host_load.py",
)
LEAD_CLOSURE = ("implement", "commit", "global-context-management", "maintain-project-specs",
                "align", "code-review", "apply-security", "linter")


class LocalWorkflowInstallTests(unittest.TestCase):
    def test_both_native_manifests_include_complete_instruction_closure(self):
        for host in ("codex", "claude"):
            manifest = json.loads((SKILLS / f".{host}-plugin/plugin.json").read_text())
            self.assertTrue({"./" + name for name in LEAD_CLOSURE}.issubset(manifest["skills"]))
            self.assertIn("./install-plugins", manifest["skills"])
            self.assertFalse(any("sdlc-" in name for name in manifest["skills"]))
        for name in REQUIRED:
            self.assertTrue((SKILLS / name).is_file(), name)
            self.assertFalse((SKILLS / name).is_symlink(), name)

    def test_completion_arbiter_and_codex_only_heartbeat(self):
        for host in ("codex", "claude"):
            hooks = json.loads((SKILLS / f".{host}-plugin/plugin.json").read_text())["hooks"]
            hooks = hooks["hooks"] if host == "codex" else hooks
            stop = [h for e in hooks["Stop"] for h in e["hooks"]]
            self.assertEqual(sum("stop_lifecycle_arbiter.py" in h["command"] for h in stop), 1)
            self.assertEqual("implement_dispatch_heartbeat.py" in json.dumps(hooks), host == "codex")
            if host == "codex":
                hook = hooks["PostToolUse"][0]["hooks"][0]
                self.assertTrue(hook["async"])
                self.assertEqual(hook["timeout"], 3660)
                self.assertIn("--native-stream", hook["command"])


if __name__ == "__main__":
    unittest.main()
