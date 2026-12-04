"""Setup-only regressions for immutable inclusion evidence; no compiler credit.

Run with unittest discover -s tests/slice021 -p test_type_inclusion.py.
The command receipt and private writes are real; compiler execution is stubbed.
Keep this separate from the original product pytest collection.
"""

import io
import json
import stat
import subprocess
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

__test__ = False


class TypeInclusionEvidenceTests(unittest.TestCase):
    def setUp(self):
        # unittest discovery supplies the script-style imports without changing
        # the original product pytest collection or its import configuration.
        import common
        import type_inclusion

        self.common = common
        self.inclusion = type_inclusion
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.frontend = self.root / "frontend"
        self.fixture = self.frontend / "src/lib/__tests__/specialist-contracts.types.ts"
        self.fixture.parent.mkdir(parents=True)
        self.fixture.write_text("// inert inclusion fixture\n")
        self.cli = self.frontend / "node_modules/.bin/tsc"
        self.cli.parent.mkdir(parents=True)
        self.cli.write_text("compiler execution is stubbed\n")
        compiler_package = self.frontend / "node_modules/typescript/package.json"
        compiler_package.parent.mkdir()
        compiler_package.write_text(json.dumps({"version": "0.0.0-fixture"}))
        (self.frontend / "package.json").write_text(
            json.dumps(
                {
                    "scripts": {"typecheck": "tsc -b --pretty false"},
                    "devDependencies": {"typescript": "0.0.0-fixture"},
                }
            )
        )
        (self.frontend / "tsconfig.json").write_text(
            json.dumps(
                {
                    "files": [],
                    "references": [
                        {"path": "./tsconfig.app.json"},
                        {"path": "./tsconfig.node.json"},
                    ],
                }
            )
        )
        self.caches = []
        for name in ("app", "node"):
            cache = self.frontend / f"node_modules/.cache/{name}.tsbuildinfo"
            cache.parent.mkdir(exist_ok=True)
            cache.write_bytes(b"existing incremental state\n")
            self.caches.append(cache)
            (self.frontend / f"tsconfig.{name}.json").write_text(
                json.dumps(
                    {"compilerOptions": {"tsBuildInfoFile": str(cache.relative_to(self.frontend))}}
                )
            )
        self.evidence = self.root / "evidence"
        self.evidence.mkdir()
        self.selected = [self.fixture]
        self.exit_code = 0
        self.on_compile = lambda: None
        self.stack.enter_context(patch.object(type_inclusion, "PROJECT", self.root))
        self.inventory = self.stack.enter_context(patch.object(type_inclusion, "inventory"))
        self.assert_inventory = self.stack.enter_context(
            patch.object(type_inclusion, "assert_inventory")
        )
        self.compiler = self.stack.enter_context(
            patch.object(common.subprocess, "run", side_effect=self.compile)
        )

    def compile(self, argv, **kwargs):
        self.on_compile()
        kwargs["stdout"].write("".join(f"{path}\n" for path in self.selected).encode())
        kwargs["stderr"].write(b"fixture compiler diagnostic\n")
        return subprocess.CompletedProcess(argv, self.exit_code)

    def observe(self):
        with redirect_stdout(io.StringIO()):
            return self.inclusion.observe(self.evidence)

    def assert_rejected(self):
        with self.assertRaises(AssertionError):
            self.observe()
        self.assertFalse((self.evidence / "type-fixture-inclusion.json").exists())

    def test_command_receipt_and_semantic_result_are_distinct_and_immutable(self):
        result = self.observe()
        expected = {
            "fixture_sha256": self.common.digest(self.fixture.read_bytes()),
            "compiler_sha256": self.common.digest(self.cli.read_bytes()),
            "selected_once": True,
            "semantic_typecheck": False,
            "original_build_mode_may_reuse_valid_incremental_state": True,
        }
        self.assertEqual(result, expected)
        semantic = self.evidence / "type-fixture-inclusion.json"
        self.assertEqual(json.loads(semantic.read_bytes()), expected)
        receipt = json.loads((self.evidence / "type-fixture-inclusion-command.json").read_bytes())
        self.assertEqual(receipt["exit_code"], 0)
        self.assertEqual(receipt["cwd"], str(self.frontend))
        self.assertEqual(
            receipt["argv"],
            [
                str(self.cli),
                "--project",
                "tsconfig.app.json",
                "--listFilesOnly",
                "--pretty",
                "false",
                "--incremental",
                "--tsBuildInfoFile",
                str(self.evidence / "inclusion.tsbuildinfo"),
            ],
        )
        for stream in ("stdout", "stderr"):
            data = (self.evidence / f"type-fixture-inclusion-command.{stream}").read_bytes()
            self.assertEqual(receipt[f"{stream}_sha256"], self.common.digest(data))
        self.inventory.assert_called_once_with()
        self.assert_inventory.assert_called_once_with(self.inventory.return_value)
        saved = {path: path.read_bytes() for path in self.evidence.iterdir()}
        self.assertEqual(len(saved), 4)
        for path, data in saved.items():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                self.common.private_write(path, b"replacement")
            self.assertEqual(path.read_bytes(), data)
        with self.assertRaises(FileExistsError):
            self.observe()
        self.assertEqual({path: path.read_bytes() for path in self.evidence.iterdir()}, saved)
        self.compiler.assert_called_once()

    def test_existing_semantic_result_is_not_overwritten(self):
        semantic = self.evidence / "type-fixture-inclusion.json"
        self.common.private_write(semantic, b"existing semantic evidence\n")
        with self.assertRaises(FileExistsError):
            self.observe()
        self.assertEqual(semantic.read_bytes(), b"existing semantic evidence\n")
        receipt = json.loads((self.evidence / "type-fixture-inclusion-command.json").read_bytes())
        self.assertEqual(receipt["exit_code"], 0)

    def test_missing_fixture_selection_is_rejected(self):
        self.selected = [self.cli]
        self.assert_rejected()

    def test_duplicate_fixture_selection_is_rejected(self):
        self.selected *= 2
        self.assert_rejected()

    def test_empty_selection_is_rejected(self):
        self.selected = []
        self.assert_rejected()

    def test_private_build_data_emission_is_rejected(self):
        self.on_compile = lambda: (self.evidence / "inclusion.tsbuildinfo").write_bytes(b"new")
        self.assert_rejected()

    def test_existing_incremental_cache_mutation_is_rejected(self):
        self.on_compile = lambda: self.caches[0].write_bytes(b"changed")
        self.assert_rejected()

    def test_inventory_change_is_rejected(self):
        self.assert_inventory.side_effect = AssertionError("Candidate source or index changed")
        self.assert_rejected()

    def test_compiler_failure_preserves_receipt_without_semantic_success(self):
        self.exit_code = 2
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            self.observe()
        self.assertEqual(raised.exception.returncode, 2)
        receipt = json.loads((self.evidence / "type-fixture-inclusion-command.json").read_bytes())
        self.assertEqual(receipt["exit_code"], 2)
        self.assertFalse((self.evidence / "type-fixture-inclusion.json").exists())


if __name__ == "__main__":
    unittest.main()
