"""Selected template payloads use the same destinations as the installer."""

import tempfile
import unittest
from pathlib import Path

from preflight_hook_support import check


class HookSupportPreflightTests(unittest.TestCase):
    def test_selected_templates_supply_dependencies_and_replace_old_consumers(self):
        with tempfile.TemporaryDirectory(prefix="hook-closure-") as temporary:
            root = Path(temporary).resolve()
            hooks = root / "home/hooks"
            hooks.mkdir(parents=True)
            (hooks / "consumer.py").write_text(
                "_load_skill_support('global-context', __file__)\n"
            )
            (hooks / "replacement.py").write_text(
                "_load_skill_support('obsolete', __file__)\n"
            )
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "global_context_state.py.template").write_text(
                "# selected dependency\n"
            )
            (bundle / "replacement.py.template").write_text("# selected replacement\n")
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            check(Path(__file__).resolve().parent, root / "home", [bundle])
            self.assertEqual(
                before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            )


if __name__ == "__main__":
    unittest.main()
