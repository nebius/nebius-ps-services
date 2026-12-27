"""Selected template payloads use the same destinations as the installer."""

import tempfile
import unittest
from pathlib import Path

from preflight_hook_support import check


class HookSupportPreflightTests(unittest.TestCase):
    def test_canonical_context_template_is_supplied_without_a_context_hook_bundle(self):
        with tempfile.TemporaryDirectory(prefix="shared-context-closure-") as temporary:
            root = Path(temporary).resolve()
            hooks = root / "home/hooks"
            hooks.mkdir(parents=True)
            (hooks / "consumer.py").write_text("_load_skill_support('global-context', __file__)\n")
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            check(Path(__file__).resolve().parent, root / "home", [])
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})

    def test_conflicting_context_payload_is_rejected_before_home_creation(self):
        with tempfile.TemporaryDirectory(prefix="shared-context-conflict-") as temporary:
            root = Path(temporary).resolve()
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "global_context_state.py").write_text("# conflicting module\n")
            with self.assertRaisesRegex(ValueError, "differs from its canonical shared source"):
                check(Path(__file__).resolve().parent, root / "home", [bundle])
            self.assertFalse((root / "home").exists())

    def test_missing_or_unsafe_context_source_is_rejected_before_home_creation(self):
        with tempfile.TemporaryDirectory(prefix="shared-context-source-") as temporary:
            root = Path(temporary).resolve()
            support = root / "global-context-management/scripts"
            support.mkdir(parents=True)
            source = support.parent / "assets/global_context_state.py.template"
            for unsafe in ("missing", "writable", "symlink"):
                with self.subTest(unsafe=unsafe):
                    if unsafe != "missing":
                        source.parent.mkdir(exist_ok=True)
                        if unsafe == "symlink":
                            source.symlink_to(Path(__file__))
                        else:
                            source.write_text("# unsafe module\n")
                            source.chmod(0o666)
                    with self.assertRaisesRegex(ValueError, "Unsafe or missing shared hook dependency"):
                        check(support, root / "home", [])
                    self.assertFalse((root / "home").exists())
                    source.unlink(missing_ok=True)

    def test_retained_heartbeat_requires_its_state_module_without_effects(self):
        with tempfile.TemporaryDirectory(prefix="heartbeat-closure-") as temporary:
            root = Path(temporary).resolve()
            hooks = root / "home/hooks"
            hooks.mkdir(parents=True)
            (hooks / "implement_dispatch_heartbeat.py").write_text(
                "_load_skill_support('implement-heartbeat', __file__)\n"
            )
            (hooks / "global_context_state.py").write_text("# retained dependency\n")
            support = Path(__file__).resolve().parent
            bundle = root / "bundle"
            bundle.mkdir()
            dependencies = [bundle / name for name in (
                "implement_ready_queue.py", "objective_acceptance.py", "implement_heartbeat_state.py"
            )]
            for dependency in dependencies:
                dependency.write_text("# selected heartbeat dependency\n")
            for dependency in dependencies:
                with self.subTest(missing=dependency.name):
                    original = dependency.read_bytes()
                    dependency.unlink()
                    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
                    with self.assertRaisesRegex(ValueError, f"Incomplete retained hook support: {dependency.stem}\\.py"):
                        check(support, root / "home", [bundle])
                    self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})
                    dependency.write_bytes(original)
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            check(support, root / "home", [bundle])
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})
            for dependency in dependencies:
                with self.subTest(unsafe=dependency.name):
                    dependency.chmod(0o666)
                    with self.assertRaisesRegex(ValueError, "Incomplete retained hook support"):
                        check(support, root / "home", [bundle])
                    dependency.chmod(0o644)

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
            (bundle / "global_context_state.py.template").write_bytes(
                (Path(__file__).resolve().parents[1] / "assets/global_context_state.py.template").read_bytes()
            )
            (bundle / "replacement.py.template").write_text("# selected replacement\n")
            before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            check(Path(__file__).resolve().parent, root / "home", [bundle])
            self.assertEqual(
                before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
            )


if __name__ == "__main__":
    unittest.main()
