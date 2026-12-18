"""Fixture-owner controls; no artifact qualification is inferred from these tests."""

import io
import os
import tarfile
import tempfile
import unittest
import warnings
from contextlib import redirect_stdout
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
                "data/application-migrations.json",
                "data/knowledge-migrations.json",
                "data/memory-migrations.json",
                "data/human-access.json",
                "data/current-human-access.json",
                "data/mandatory-duty-policy.json",
                "data/agent-templates.json",
                "data/capabilities.json",
                "data/support-agent-skills/catalog.json",
                "data/schemas/capabilities.schema.json",
                "data/schemas/domain.schema.json",
                "data/schemas/resource-control-v1.schema.json",
                "data/schemas/role-catalog.schema.json",
                "data/schemas/model-credential-approvals.schema.json",
                "data/schemas/model-catalog-approvals.schema.json",
            ),
        )

    def test_package_predicate_may_only_add_the_exact_support_clause(self):
        original = self.current.read_text()
        for expression in ('path.suffix == ".md"', "path.as_posix() in RESOURCES"):
            with self.subTest(expression=expression):
                changed = original.replace(expression, "True")
                self.assertNotEqual(original, changed)
                self.current.write_text(changed)
                with (
                    patch.object(
                        self.probe, "CURRENT_SMOKE_SHA256", self.probe.digest(changed.encode())
                    ),
                    self.assertRaisesRegex(AssertionError, "Original package predicate"),
                ):
                    self.probe.current_archive_owner(self.root)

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

    def archives(self, directory, mutation=None, *, resources=None):
        # Synthetic archive fixtures exercise the real accepted predicates.
        # They are never described as built distributions or installed proof.
        directory.mkdir()
        source, wheel = directory / "fixture.tar.gz", directory / "fixture.whl"
        expected = (
            (self.probe.PROJECT / "uv.lock").read_bytes()
            if resources is not None
            else b"version = 1\n# raw fixture bytes\n"
        )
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
        for name, data in (resources or {}).items():
            entries.append((f"fixture/src/ai_support/{name}", data))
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
            for resource, data in (resources or {}).items():
                archive.writestr(f"ai_support/{resource}", data)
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

    def package_inputs(self, owner):
        package = self.probe.PROJECT / "src/ai_support"
        resources = {
            name: (package / name).read_bytes()
            for name in owner["RESOURCES"]
            if name != owner["RUNTIME_LOCK"]
        }
        for path in (package / owner["SUPPORT_INSTRUCTIONS"]).rglob("*.md"):
            resources[path.relative_to(package).as_posix()] = path.read_bytes()
        return resources

    def test_archives_bind_current_and_historical_permissions_separately(self):
        project = self.probe.PROJECT
        owner = self.probe.current_archive_owner(project)
        values = self.package_inputs(owner)
        original, current = "data/human-access.json", "data/current-human-access.json"
        source, wheel, _ = self.archives(self.root / "matches", resources=values)
        observed, version = self.probe.resource_bytes(owner, source, wheel, project)
        self.assertEqual(version, "1.0")
        self.assertEqual(observed, {k: self.probe.digest(v) for k, v in values.items()})
        self.assertNotEqual(observed[original], observed[current])
        for name, bad in (
            ("historical", {original: values[current]}),
            ("current", {current: values[original]}),
            ("extra", {owner["SUPPORT_INSTRUCTIONS"] + "unknown.md": b"extra"}),
        ):
            with self.subTest(name=name):
                source, wheel, _ = self.archives(self.root / name, resources=values | bad)
                with self.assertRaisesRegex(
                    RuntimeError, "catalog source archive|support instruction archive inventory"
                ):
                    self.probe.resource_bytes(owner, source, wheel, project)

    def test_original_undeclared_archive_negatives_still_use_current_owner(self):
        owner = self.probe.current_archive_owner(self.probe.PROJECT)
        source, wheel, _ = self.archives(self.root / "valid", resources=self.package_inputs(owner))
        fixture = self.root / "negative"
        fixture.mkdir()
        with patch.dict(os.environ, {"PIP_NO_INDEX": "1"}), redirect_stdout(io.StringIO()):
            self.probe.original_negatives(owner, source, wheel, fixture, "fixture")
