"""Current distribution and CI must not restore archived SDLC skill owners."""
from pathlib import Path
import json
import re
import unittest


ROOT = Path(__file__).resolve().parents[2]


class CurrentCatalogTests(unittest.TestCase):
    def test_native_plugins_exactly_match_retained_skill_folders(self):
        expected = {p.name for p in ROOT.iterdir() if (p / "SKILL.md").is_file()}
        self.assertTrue(expected)
        self.assertFalse({name for name in expected if name.startswith("sdlc-")})
        for directory in (".codex-plugin", ".claude-plugin"):
            with self.subTest(plugin=directory):
                manifest = json.loads((ROOT / directory / "plugin.json").read_text())
                skills = manifest["skills"]
                self.assertEqual(len(skills), len(set(skills)))
                self.assertEqual({Path(value).name for value in skills}, expected)

    def test_current_skill_links_do_not_require_archived_owners(self):
        for path in ROOT.glob("*/SKILL.md"):
            with self.subTest(skill=path.parent.name):
                targets = re.findall(r"\]\(([^)]+)\)", path.read_text())
                self.assertFalse([target for target in targets if re.search(r"(?:^|/)sdlc-[^/]+/", target)])

    def test_repository_workflows_do_not_execute_archived_skill_paths(self):
        workflows = list((ROOT.parent / ".github/workflows").glob("*.y*ml"))
        self.assertTrue(workflows)
        for path in workflows:
            with self.subTest(workflow=path.name):
                self.assertNotRegex(path.read_text(), r"(?:skills/|[ \t])sdlc-[\w-]+/")


if __name__ == "__main__":
    unittest.main()
