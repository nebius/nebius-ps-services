"""Fixture-owner controls; no artifact qualification is inferred from these tests."""

import io
import os
import tarfile
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

__test__ = False


class ArchiveOwnerTests(unittest.TestCase):
    def setUp(self):
        import wheel_probe

        self.probe = wheel_probe
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.current = self.root / "scripts/smoke-wheel.py"
        self.current.parent.mkdir()
        self.current.write_bytes((wheel_probe.PROJECT / "scripts/smoke-wheel.py").read_bytes())
        previous = self.root / "tests/slice021/previous-smoke.txt"
        previous.parent.mkdir(parents=True)
        previous.write_bytes(Path(__file__).with_name("previous-smoke.txt").read_bytes())

    def test_appended_consumer_checks_preserve_archive_owner(self):
        owner = self.probe.current_archive_owner(self.root)
        self.assertIn("from ai_support.agents.service import", owner["VERIFY"])
        self.assertEqual(
            tuple(owner["RESOURCES"]),
            (
                owner["RUNTIME_LOCK"],
                *self.probe.RESOURCES,
                "data/schemas/model-credential-approvals.schema.json",
                "data/schemas/model-catalog-approvals.schema.json",
            ),
        )

    def test_original_consumer_assertion_cannot_be_weakened(self):
        source = self.current.read_text()
        changed = source.replace("assert locations,", "assert True,")
        self.assertNotEqual(source, changed)
        self.current.write_text(changed)
        with (
            patch.object(self.probe, "CURRENT_SMOKE_SHA256", self.probe.digest(changed.encode())),
            self.assertRaisesRegex(AssertionError, "Original installed-consumer checks changed"),
        ):
            self.probe.current_archive_owner(self.root)

    def test_archive_owner_cannot_be_changed(self):
        source = self.current.read_text()
        changed = source.replace('raise RuntimeError("Expected one source archive root")', "pass")
        self.assertNotEqual(source, changed)
        self.current.write_text(changed)
        with (
            patch.object(self.probe, "CURRENT_SMOKE_SHA256", self.probe.digest(changed.encode())),
            self.assertRaisesRegex(AssertionError, "Original source archive predicates changed"),
        ):
            self.probe.current_archive_owner(self.root)

    def test_exact_current_owner_rejects_even_ast_identical_drift_before_loading(self):
        self.current.write_bytes(self.current.read_bytes() + b"\n")
        with (
            patch.object(self.probe.runpy, "run_path") as load,
            self.assertRaisesRegex(AssertionError, "Accepted current smoke owner changed"),
        ):
            self.probe.current_archive_owner(self.root)
        load.assert_not_called()

    def test_historical_smoke_cannot_replace_current_owner(self):
        self.current.write_bytes((self.root / "tests/slice021/previous-smoke.txt").read_bytes())
        with self.assertRaisesRegex(AssertionError, "Accepted current smoke owner changed"):
            self.probe.current_archive_owner(self.root)

    def test_historical_baseline_cannot_be_refreshed(self):
        baseline = self.root / "tests/slice021/previous-smoke.txt"
        baseline.write_bytes(baseline.read_bytes() + b"\n")
        with self.assertRaisesRegex(AssertionError, "Historical smoke baseline changed"):
            self.probe.current_archive_owner(self.root)

    def test_original_wheel_predicate_cannot_be_weakened(self):
        source = self.current.read_text()
        changed = source.replace(
            'raise RuntimeError(f"Undeclared package resource: {name}")', "pass"
        )
        self.assertNotEqual(source, changed)
        self.current.write_text(changed)
        with (
            patch.object(self.probe, "CURRENT_SMOKE_SHA256", self.probe.digest(changed.encode())),
            self.assertRaisesRegex(AssertionError, "Original wheel member predicates changed"),
        ):
            self.probe.current_archive_owner(self.root)

    def archives(self, directory, mutation=None):
        # Synthetic archive fixtures exercise the real accepted predicates.
        # They are never described as built distributions or installed proof.
        directory.mkdir()
        source, wheel = directory / "fixture.tar.gz", directory / "fixture.whl"
        expected = b"version = 1\n# raw fixture bytes\n"
        entries = [
            ("fixture/uv.lock", expected),
            ("fixture/src/_aep_build.py", b"# inert fixture\n"),
        ]
        if mutation == "source_missing":
            entries.pop(0)
        elif mutation == "source_duplicate":
            entries.append(entries[0])
        elif mutation == "source_mismatch":
            entries[0] = (entries[0][0], expected.replace(b"1", b"2", 1))
        elif mutation == "source_packaged_lock":
            entries.append(("fixture/src/ai_support/data/agent-runtime.uv.lock", expected))
        elif mutation == "source_hook_missing":
            entries.pop(1)
        elif mutation == "source_hook_duplicate":
            entries.append(entries[1])
        with tarfile.open(source, "w:gz") as archive:
            for name, data in entries:
                info = tarfile.TarInfo(name)
                info.mode, info.size = 0o644, len(data)
                archive.addfile(info, io.BytesIO(data))
        with ZipFile(wheel, "w") as archive:
            name = "ai_support/data/agent-runtime.uv.lock"
            if mutation != "wheel_missing":
                archive.writestr(
                    name, expected if mutation != "wheel_mismatch" else expected + b" "
                )
            if mutation == "wheel_duplicate":
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(name, expected)
            if mutation == "wheel_hook":
                archive.writestr("ai_support/_aep_build.py", b"# inert fixture\n")
            archive.writestr(
                "fixture-1.0.dist-info/METADATA",
                "Metadata-Version: 2.1\nName: fixture\nVersion: 1.0\n",
            )
        return source, wheel, expected

    def test_current_raw_lock_archive_identity_is_separate_from_schema_resources(self):
        owner = self.probe.current_archive_owner(self.root)
        source, wheel, expected = self.archives(self.root / "valid")
        identity = owner["verify_lock_archives"](source, wheel, expected)
        digest = self.probe.digest(expected)
        self.assertEqual(
            identity,
            {
                "source_sha256": digest,
                "sdist_sha256": digest,
                "wheel_sha256": digest,
                "size": len(expected),
            },
        )
        self.assertNotIn(owner["RUNTIME_LOCK"], self.probe.RESOURCES)

    def test_missing_duplicate_or_mismatched_raw_lock_is_rejected(self):
        owner = self.probe.current_archive_owner(self.root)
        mutations = (
            "source_missing",
            "source_duplicate",
            "source_mismatch",
            "source_packaged_lock",
            "source_hook_missing",
            "source_hook_duplicate",
            "wheel_missing",
            "wheel_duplicate",
            "wheel_mismatch",
            "wheel_hook",
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                source, wheel, expected = self.archives(self.root / mutation, mutation)
                with self.assertRaisesRegex(RuntimeError, "runtime lock (source archive|wheel)"):
                    owner["verify_lock_archives"](source, wheel, expected)

    def test_original_undeclared_archive_negatives_still_use_current_owner(self):
        owner = self.probe.current_archive_owner(self.root)
        source, wheel, expected = self.archives(self.root / "valid")
        (self.root / "uv.lock").write_bytes(expected)
        (self.root / "pyproject.toml").write_text('[project]\nname = "fixture"\n')
        fixture = self.root / "negative"
        fixture.mkdir()
        with patch.dict(os.environ, {"PIP_NO_INDEX": "1"}):
            self.probe.original_negatives(owner, source, wheel, fixture, "fixture")
