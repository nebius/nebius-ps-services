"""Schema child custody/protocol controls; captures are explicit unit fixtures."""

import os
import threading
import time
from types import SimpleNamespace

import pytest
from tests.fixtures.migration_wheel import wheel
from tests.unit.test_application_installation_context import context
from tests.unit.test_installation_database_io import payload as payload
from tests.unit.test_installation_migration_io import Process

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_schema_io as owner
from ai_support.deployment_control.installation_migration_inputs import (
    CapturedMigrations,
)
from ai_support.local_operators.journal import digest
from ai_support.migration_artifacts import inspect_migration_wheel, produce_migration_artifact


@pytest.fixture
def component(tmp_path, monkeypatch, payload):
    raw = wheel()
    manifest_raw = produce_migration_artifact(raw, "wheel:aep-python")
    manifest = strict_json(manifest_raw)
    captured = CapturedMigrations(
        "0" * 64, "schema:application-migrations", manifest_raw, inspect_migration_wheel(raw)
    )
    payload["schema"]["origin"].update(
        migration_manifest_sha256=digest(manifest_raw),
        package_files_sha256=digest(canonical_json(manifest["files"])),
        runtime_lock_sha256=manifest["runtime_lock_sha256"],
        wheel_sha256=manifest["wheel"]["sha256"],
    )
    payload["schema"]["units"] = [
        {k: row[k] for k in ("version", "checksum")} for row in manifest["units"]
    ]
    reply = {
        "state": "present",
        "implementation": "binary",
        "libpq_version": 180006,
        "package_files_sha256": payload["schema"]["origin"]["package_files_sha256"],
    }
    process = Process()
    launches = []

    def launch(command, **kwargs):
        launches.append((command, kwargs))
        assert command[1:6] == ["-I", "-B", "-S", "-c", owner.BOOTSTRAP]
        assert set(kwargs["env"]) == {
            "PATH",
            "HOME",
            "PSYCOPG_IMPL",
            "PGSYSCONFDIR",
            "PGSERVICEFILE",
            "PGPASSFILE",
        }
        assert kwargs["close_fds"] is True and len(kwargs["pass_fds"]) == 2
        request, password = kwargs["pass_fds"]
        control = strict_json(os.pread(request, 3 * 1024**2, 0), max_bytes=3 * 1024**2)
        assert set(control) == {
            "mode",
            "payload",
            "manifest",
            "libraries",
            "end",
            "application_context",
        }
        assert control["application_context"] == context(payload).values(payload)
        assert os.pread(password, 4097, 0) == b"unit-only-password"
        assert b"unit-only-password" not in canonical_json(control)
        assert "unit-only-password" not in str(command) + str(kwargs["env"])
        return process

    monkeypatch.setattr(owner.subprocess, "Popen", launch)
    monkeypatch.setattr(owner.SchemaChildOwner, "_receive", staticmethod(lambda *_: reply))
    tmp_path.chmod(0o700)
    return SimpleNamespace(
        child=owner.SchemaChildOwner(tmp_path.resolve()),
        payload=payload,
        captured=captured,
        context=context(payload),
        reply=reply,
        process=process,
        launches=launches,
    )


def run(c, cancel=None, end=None):
    return c.child.run(
        "create",
        c.payload,
        c.captured,
        c.context,
        b"unit-only-password",
        b"unit-ca",
        time.monotonic() + 20 if end is None else end,
        cancel or threading.Event(),
    )


def test_fixed_schema_command_descriptors_and_cleanup(component):
    assert run(component).state == "present" and len(component.launches) == 1
    assert component.child.close() and not any(component.child.directory.iterdir())


def test_old_schema_postconditions_never_dispatch(component):
    component.payload["schema"]["origin"]["postconditions_version"] = 1
    assert run(component).state == "unresolved"
    assert component.launches == []
    assert component.child.close() and not any(component.child.directory.iterdir())


@pytest.mark.parametrize("fault", ["cancel", "deadline"])
def test_schema_cleanup_rechecks_cutoff(component, monkeypatch, fault):
    cancel = threading.Event()
    end = time.monotonic() + 20
    reap = component.child._reap

    def cleanup(attempt):
        result = reap(attempt)
        if fault == "cancel":
            cancel.set()
        else:
            monkeypatch.setattr(owner.time, "monotonic", lambda: end + 1)
        return result

    monkeypatch.setattr(component.child, "_reap", cleanup)
    result = run(component, cancel, end)
    assert result.state == "unresolved" and result.local_quiescent


@pytest.mark.parametrize(
    "field", ["implementation", "libpq_version", "package_files_sha256", "state"]
)
def test_schema_closed_reply_rejects_drift(component, field):
    component.reply[field] = {
        "implementation": "python",
        "libpq_version": 170000,
        "package_files_sha256": "f" * 64,
        "state": "created",
    }[field]
    assert run(component).state == "unresolved"
    assert component.child.close() and not any(component.child.directory.iterdir())


def test_schema_pending_cleanup_excludes_another_attempt(component, monkeypatch):
    reap = component.child._reap
    monkeypatch.setattr(component.child, "_reap", lambda attempt: False)
    first = run(component)
    assert first.state == "unresolved" and not first.local_quiescent
    assert not run(component).local_quiescent and len(component.launches) == 1
    monkeypatch.setattr(component.child, "_reap", reap)
    assert component.child.close() and not any(component.child.directory.iterdir())


@pytest.mark.parametrize(
    "field,value",
    (
        ("target_version", 60),
        ("target_version", 63),
        ("target_version", True),
        ("postconditions_version", 10),
        ("postconditions_version", 13),
        ("postconditions_version", True),
    ),
)
def test_only_current_62_12_provenance_can_dispatch(component, field, value):
    component.payload["schema"]["origin"][field] = value
    assert run(component).state == "unresolved" and component.launches == []
    assert component.child.close() and not any(component.child.directory.iterdir())


@pytest.mark.parametrize("fault", ["dict", "missing", "origin", "schema"])
def test_context_mismatch_refuses_before_capture_or_dispatch(component, fault):
    from ai_support.db.application_installation_context import _ApplicationInstallationContext

    if fault == "missing":
        component.context = None
    elif fault == "dict":
        component.context = component.context.values(component.payload)
    else:
        value = component.context.values(component.payload)
        if fault == "origin":
            value["database_origin"]["operation_id"] = "other"
        else:
            value["schema"]["origin"]["runtime_lock_sha256"] = "f" * 64
        component.context = _ApplicationInstallationContext(canonical_json(value))
    result = run(component)
    assert result.state == "unresolved" and result.local_quiescent
    assert component.launches == [] and not any(component.child.directory.iterdir())
