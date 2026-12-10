"""Authenticated native owners preserve protected workflow boundaries."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

SKILLS = Path(__file__).resolve().parents[2]
RUNTIME = SKILLS / "global-context-management/scripts/agent_runtime.py"


class LeadWorkflowInstallTests(unittest.TestCase):
    def test_native_owner_requires_enablement_identity_and_safe_files(self):
        for host in ("codex", "claude"):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary).resolve()
                home = base / host
                package = home / "plugins/cache/nebius-ps-services/skills/0.2.0"
                manifest = package / f".{host}-plugin/plugin.json"
                manifest.parent.mkdir(parents=True)
                manifest.write_text(json.dumps({"name": "skills", "version": "0.2.0"}))
                runtime = package / "global-context-management/scripts/agent_runtime.py"
                runtime.parent.mkdir(parents=True)
                runtime.write_bytes(RUNTIME.read_bytes())
                (runtime.parent / "git_environment.py").write_bytes((RUNTIME.parent / "git_environment.py").read_bytes())
                if host == "codex":
                    settings = home / "config.toml"
                    settings.write_text('[plugins."skills@nebius-ps-services"]\nenabled=true\n[marketplaces.nebius-ps-services]\nsource_type="local"\nsource="/fixture"\n')
                else:
                    settings = home / "settings.json"
                    settings.write_text(json.dumps({"enabledPlugins": {"skills@nebius-ps-services": True}}))
                    (home / "plugins/installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {"skills@nebius-ps-services": [{"scope": "user", "installPath": str(package), "version": "0.2.0"}]}}))
                env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "CLAUDE_", "SKILLS_", "PLUGIN_"))}
                env.update(CODEX_HOME=str(home), CLAUDE_CONFIG_DIR=str(home), SKILLS_AGENT=host)
                command = [sys.executable, "-B", "-c", f"import sys; sys.path.insert(0,{str(runtime.parent)!r}); from agent_runtime import installed_skills_dir; print(installed_skills_dir())"]
                good = subprocess.run(command, env=env, text=True, capture_output=True)
                self.assertEqual(good.returncode, 0, good.stderr)
                self.assertEqual(good.stdout.strip(), str(package))
                # Manifest versions must agree with the cache or registry identity.
                manifest.write_text(json.dumps({"name": "skills", "version": "9.9.9"}))
                self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
                manifest.write_text(json.dumps({"name": "skills", "version": "0.2.0"}))
                # A forged native root anchor cannot redirect the owner helper.
                conflict = {**env, "PLUGIN_ROOT" if host == "codex" else "CLAUDE_PLUGIN_ROOT": str(base / "foreign")}
                self.assertNotEqual(subprocess.run(command, env=conflict, capture_output=True).returncode, 0)
                runtime.chmod(0o666)
                self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
                runtime.chmod(0o600)
                settings.write_text("" if host == "codex" else "{}")
                self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
