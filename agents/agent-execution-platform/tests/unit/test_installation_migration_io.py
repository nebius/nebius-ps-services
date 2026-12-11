"""Component fault controls; supplied captures here are explicit verification doubles."""

import hashlib
import socket
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from tests.fixtures.migration_wheel import wheel

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import _installation_child as custody
from ai_support.deployment_control import installation_migration_io as owner
from ai_support.deployment_control.installation_migration_inputs import (
    CapturedApplicationMigrations,
)
from ai_support.migration_artifacts import inspect_migration_wheel, produce_migration_artifact


class Process:
    stdin = stdout = None
    returncode = 0
    joined = True

    def poll(self):
        return self.returncode

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        if not self.joined:
            raise subprocess.TimeoutExpired("fixed-child", timeout)
        return self.returncode


@pytest.fixture
def component(tmp_path, monkeypatch):
    raw = wheel()
    manifest = produce_migration_artifact(raw, "wheel:aep-python")
    captured = CapturedApplicationMigrations(
        "0" * 64, "schema:application-migrations", manifest, inspect_migration_wheel(raw)
    )
    monkeypatch.setattr(owner, "capture_application_migrations", lambda *_a, **_k: captured)
    value = strict_json(manifest)
    units = [
        {key: row[key] for key in ("version", "entrypoint", "source_paths")}
        for row in value["units"]
    ]
    reply = {
        "state": "described",
        "inventory_sha256": hashlib.sha256(canonical_json(units)).hexdigest(),
        "package_files_sha256": hashlib.sha256(canonical_json(value["files"])).hexdigest(),
        "runtime_lock_sha256": value["runtime_lock_sha256"],
        "origins": [["ai_support.db.migration_inventory", "ai_support/db/foundation_migration.py"]],
    }
    process = Process()
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *_a, **_k: process)
    monkeypatch.setattr(owner.MigrationChildOwner, "_receive", staticmethod(lambda *_: reply))
    tmp_path.chmod(0o700)
    return owner.MigrationChildOwner(tmp_path.resolve()), process, reply


def run(child, cancel=None, end=None):
    return child.run(
        None,
        None,
        "schema:application-migrations",
        "wheel:aep-python",
        None,
        time.monotonic() + 10 if end is None else end,
        threading.Event() if cancel is None else cancel,
    )


@pytest.mark.parametrize("fault", ["cancel", "deadline"])
def test_final_cleanup_must_not_admit_cancelled_or_expired_result(component, monkeypatch, fault):
    child, _, _ = component
    cancel = threading.Event()
    end = time.monotonic() + 10
    reap = child._reap

    def cleanup(attempt):
        quiet = reap(attempt)
        if fault == "cancel":
            cancel.set()
        else:
            monkeypatch.setattr(owner, "time", SimpleNamespace(monotonic=lambda: end + 1))
        return quiet

    monkeypatch.setattr(child, "_reap", cleanup)
    assert run(child, cancel, end) == owner.MigrationDescription("unresolved", True)
    assert child.close() and list(child.directory.iterdir()) == []


@pytest.mark.parametrize("fault", ["unreaped", "cleanup"])
def test_uncertain_cleanup_retains_workspace_and_excludes_next_attempt(
    component, monkeypatch, fault
):
    child, process, _ = component
    with monkeypatch.context() as patch:
        if fault == "unreaped":
            process.joined = False
        else:
            patch.setattr(
                custody.shutil,
                "rmtree",
                lambda *_: (_ for _ in ()).throw(OSError("declared cleanup fault")),
            )
        assert run(child) == owner.MigrationDescription("unresolved", False)
        roots = list(child.directory.iterdir())
        assert len(roots) == 1 and not child.close()
        assert run(child) == owner.MigrationDescription("unresolved", False)
        assert list(child.directory.iterdir()) == roots
    process.joined = True
    assert child.close() and list(child.directory.iterdir()) == []


def test_concurrent_owner_refuses_without_releasing_custody(component):
    child, _, _ = component
    assert child._lock.acquire(blocking=False)
    try:
        assert run(child) == owner.MigrationDescription("unresolved", False)
        assert not child.close()
    finally:
        child._lock.release()
    assert child.close()


@pytest.mark.parametrize("fault", ["digest", "fields", "origin", "state"])
def test_closed_reply_rejects_mismatch(component, fault):
    child, _, reply = component
    if fault == "digest":
        reply["inventory_sha256"] = "0" * 64
    elif fault == "fields":
        reply["command"] = "arbitrary"
    elif fault == "origin":
        reply["origins"] = [["ai_support.db.migration_inventory", "/ambient/code.py"]]
    else:
        reply["state"] = "executed"
    assert run(child) == owner.MigrationDescription("unresolved", True)
    assert child.close()


@pytest.mark.parametrize("fault", ["oversize", "malformed", "duplicate", "cancel", "status"])
def test_migration_reply_transport_bound(fault):
    reader, writer = socket.socketpair()
    process = Process()
    process.stdout = reader.makefile("rb")
    cancel = threading.Event()
    data = (
        b"x" * (16 * 1024 + 1)
        if fault == "oversize"
        else b"{"
        if fault == "malformed"
        else b'{"a":1,"a":2}'
        if fault == "duplicate"
        else b"{}"
    )
    writer.settimeout(2)

    def send():
        try:
            writer.sendall(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            writer.close()

    sender = threading.Thread(target=send)
    sender.start()
    if fault == "cancel":
        cancel.set()
    if fault == "status":
        process.returncode = 1
    try:
        with pytest.raises(ValueError):
            owner.MigrationChildOwner._receive(process, time.monotonic() + 5, cancel)
    finally:
        process.stdout.close()
        reader.close()
        sender.join(timeout=3)
        assert not sender.is_alive()
