"""Native hook checks accept both authenticated Codex cache layouts."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest

PATH = Path(__file__).with_name("check-local-idempotency.py")
SPEC = importlib.util.spec_from_file_location("plugin_hook_checker", PATH)
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)
SOURCE = PATH.parents[2]


class PluginHookTests(unittest.TestCase):
    def test_both_authenticated_cache_layouts(self):
        modules = CHECKER._load_skill_support(
            "projector", str(PATH), "config-codex/scripts/check-local-idempotency.py",
            source_only=True,
        )
        version = json.loads((SOURCE / ".codex-plugin/plugin.json").read_text())["version"]
        for layout in (version, "local"):
            with self.subTest(layout=layout), tempfile.TemporaryDirectory() as temporary:
                home = Path(temporary).resolve()
                root = home / "plugins/cache/nebius-ps-services/skills" / layout
                (root / ".codex-plugin").mkdir(parents=True)
                shutil.copy2(SOURCE / ".codex-plugin/plugin.json", root / ".codex-plugin/plugin.json")
                for owner in modules["hook_runtime"].OWNERS:
                    shutil.copytree(SOURCE / owner / "assets", root / owner / "assets",
                                    ignore=shutil.ignore_patterns("__pycache__"))
                shutil.copytree(SOURCE / "global-context-management/scripts",
                                root / "global-context-management/scripts",
                                ignore=shutil.ignore_patterns("__pycache__"))
                (home / "config.toml").write_text(
                    '[plugins."skills@nebius-ps-services"]\nenabled=true\n'
                    '[marketplaces.nebius-ps-services]\nsource_type="local"\nsource="/fixture"\n')
                failures = []
                with redirect_stdout(io.StringIO()):
                    CHECKER.check_plugin_hooks(home, failures)
                self.assertEqual(failures, [])
                other = root.parent / ("local" if layout == version else version)
                other.mkdir()
                with redirect_stdout(io.StringIO()):
                    CHECKER.check_plugin_hooks(home, failures)
                self.assertTrue(failures, "ambiguous cache roots must require review")


if __name__ == "__main__":
    unittest.main()
