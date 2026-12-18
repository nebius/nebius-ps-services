"""Real signed originals and captured non-SQL child; no live deployment proof."""

import dataclasses
import hashlib
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest
from tests.fixtures.product_preview_originals import produce

from ai_support import configuration_artifacts
from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_migration_io as owner
from ai_support.deployment_control.installation_migration_inputs import (
    capture_migrations,
)
from ai_support.migration_artifacts import inspect_migration_wheel, produce_migration_artifact


@pytest.fixture
def ordinary_wheel():
    path = os.environ.get("AEP_TEST_MIGRATION_WHEEL")
    if not path:
        pytest.skip("Explicit ordinary application wheel required for native migration proof")
    return Path(path).resolve(strict=True).read_bytes()


@pytest.fixture
def tools():
    value = os.environ.get("AEP_COSIGN_EXECUTABLE")
    if not value:
        pytest.skip("Explicit pinned Cosign executable required for native migration proof")
    return Path(value).resolve(strict=True)


@pytest.fixture
def originals(tmp_path, ordinary_wheel, monkeypatch):
    # Source trials explicitly project ordinary build-generated resources. The
    # separate installed trial forbids this adapter and uses actual package data.
    if os.environ.get("AEP_TEST_MIGRATION_SOURCE") == "1":
        package = tmp_path / "source-resources"
        for path, raw in inspect_migration_wheel(ordinary_wheel).files:
            if path.startswith("ai_support/data/"):
                target = package / path.removeprefix("ai_support/data/")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
        monkeypatch.setattr(configuration_artifacts, "DATA", package)
    root = tmp_path / "originals"
    root.mkdir()
    return produce(root, application_wheel=ordinary_wheel)


def arguments(originals, tools):
    return (
        originals.original,
        originals.selection,
        "schema:application-migrations",
        "wheel:aep-python",
        tools,
    )


def workspace(tmp_path):
    path = tmp_path / "custody"
    path.mkdir(mode=0o700)
    return path.resolve()


@pytest.mark.parametrize("domain", ["knowledge_db", "memory_db"])
def test_signed_fixed_domain_capture_and_nonexecuting_child(
    originals, tools, ordinary_wheel, tmp_path, domain
):
    from ai_support.deployment_control.installation_domain_profiles import domain_profile

    profile = domain_profile(domain)
    artifact_id = next(
        row["artifact_id"]
        for row in strict_json(originals.original.raw_manifest)["artifacts"]
        if row["catalog_id"] == profile.catalog_id
    )
    captured = capture_migrations(
        originals.original,
        originals.selection,
        artifact_id,
        "wheel:aep-python",
        tools,
        domain=domain,
        cancel_event=threading.Event(),
    )
    manifest = strict_json(captured.manifest)
    assert captured.domain == domain and manifest["domain"] == domain
    assert captured.manifest == produce_migration_artifact(
        ordinary_wheel, "wheel:aep-python", domain
    )
    assert [unit["version"] for unit in manifest["units"]] == [1, 2]
    directory = workspace(tmp_path)
    child = owner.MigrationChildOwner(directory)
    try:
        result = child.run(
            originals.original,
            originals.selection,
            artifact_id,
            "wheel:aep-python",
            tools,
            time.monotonic() + 120,
            threading.Event(),
            domain=domain,
        )
        assert result.state == "described" and result.local_quiescent
        assert (
            result.package_files_sha256
            == hashlib.sha256(canonical_json(manifest["files"])).hexdigest()
        )
        other = "memory_db" if domain == "knowledge_db" else "knowledge_db"
        with pytest.raises(ValueError):
            capture_migrations(
                originals.original,
                originals.selection,
                artifact_id,
                "wheel:aep-python",
                tools,
                domain=other,
                cancel_event=threading.Event(),
            )
    finally:
        assert child.close() and not list(directory.iterdir())


def test_signed_real_wheel_import_origin_and_exact_cleanup(
    originals, tools, ordinary_wheel, tmp_path, monkeypatch
):
    manifest = strict_json(produce_migration_artifact(ordinary_wheel, "wheel:aep-python"))
    native = subprocess.Popen
    children = []
    shadow = tmp_path / "shadow" / "ai_support"
    shadow.mkdir(parents=True)
    (shadow / "__init__.py").write_text("raise RuntimeError('ambient package imported')\n")
    monkeypatch.setenv("PYTHONPATH", str(shadow.parent))
    monkeypatch.setenv("PGSERVICE", "hostile-unused-service")

    def launch(command, **kwargs):
        if "-S" in command:
            assert command[1:5] == ["-I", "-B", "-S", "-c"]
            assert set(kwargs["env"]) == {"PATH", "HOME"}
            assert len(kwargs["pass_fds"]) == 1
            assert kwargs["close_fds"] is True
            root = kwargs["cwd"] / "package"
            observed = []
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    raw = path.read_bytes()
                    observed.append(
                        {
                            "path": path.relative_to(root).as_posix(),
                            "bytes": len(raw),
                            "sha256": hashlib.sha256(raw).hexdigest(),
                        }
                    )
            assert observed == manifest["files"]
            process = native(command, **kwargs)
            children.append((process, kwargs["cwd"]))
            return process
        return native(command, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    directory = workspace(tmp_path)
    child = owner.MigrationChildOwner(directory)
    result = child.run(*arguments(originals, tools), time.monotonic() + 120, threading.Event())
    assert result.state == "described" and result.local_quiescent
    assert (
        result.package_files_sha256 == hashlib.sha256(canonical_json(manifest["files"])).hexdigest()
    )
    assert result.runtime_lock_sha256 == manifest["runtime_lock_sha256"]
    assert {name for name, _ in result.origins} == {
        "ai_support",
        "ai_support.db",
        "ai_support.contracts",
        "ai_support.db.migration_inventory",
        "ai_support.deployment_control",
        "ai_support.deployment_control.installation_domain_profiles",
    }
    assert len(children) == 1
    assert children[0][0].poll() == 0 and not children[0][1].exists()
    assert child.close() and list(directory.iterdir()) == []


@pytest.mark.parametrize(
    "fault",
    ["wrong_schema_instance", "wrong_wheel_instance", "wheel_bytes", "sidecar_bytes", "signature"],
)
def test_original_authentication_and_exact_artifact_instance_refusal(
    originals, tools, tmp_path, fault
):
    original = originals.original
    migration_id, wheel_id = "schema:application-migrations", "wheel:aep-python"
    if fault == "wrong_schema_instance":
        migration_id = "schema:aep-schema"
    elif fault == "wrong_wheel_instance":
        wheel_id = "image:aep-backend"
    elif fault in {"wheel_bytes", "sidecar_bytes"}:
        selected = wheel_id if fault == "wheel_bytes" else migration_id
        row = next(
            r
            for r in strict_json(original.raw_manifest)["artifacts"]
            if r["artifact_id"] == selected
        )
        path = original.artifact_root / row["digest"]
        path.write_bytes(path.read_bytes() + b"tamper")
    else:
        raw = strict_json(original.raw_manifest)
        raw["release_id"] = "changed-after-signature"
        original = dataclasses.replace(original, raw_manifest=canonical_json(raw))
    with pytest.raises((ValueError, RuntimeError)):
        capture_migrations(
            original,
            originals.selection,
            migration_id,
            wheel_id,
            tools,
            cancel_event=threading.Event(),
        )


@pytest.mark.parametrize("fault", ["drift", "extra", "cancel", "spawn"])
def test_captured_drift_and_process_failures_cleanup(
    originals, tools, tmp_path, monkeypatch, fault
):
    native = subprocess.Popen
    children, roots = [], []
    cancel = threading.Event()

    def launch(command, **kwargs):
        if "-S" not in command:
            return native(command, **kwargs)
        roots.append(kwargs["cwd"])
        if fault == "spawn":
            raise OSError("declared spawn failure")
        if fault in {"drift", "extra"}:
            path = (
                kwargs["cwd"]
                / "package/ai_support"
                / ("__init__.py" if fault == "drift" else "extra.py")
            )
            if path.exists():
                path.chmod(0o600)
            path.write_text("# declared capture drift\n")
        process = native(command, **kwargs)
        children.append(process)
        if fault == "cancel":
            cancel.set()
        return process

    monkeypatch.setattr(subprocess, "Popen", launch)
    directory = workspace(tmp_path)
    child = owner.MigrationChildOwner(directory)
    result = child.run(*arguments(originals, tools), time.monotonic() + 120, cancel)
    assert result == owner.MigrationDescription("unresolved", True)
    assert len(roots) == 1 and all(not root.exists() for root in roots)
    assert all(process.poll() is not None for process in children)
    assert child.close() and list(directory.iterdir()) == []
