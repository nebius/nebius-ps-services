"""Runtime transport refusal models; genuine process/TLS proof is integration."""

from threading import Event
from time import monotonic

import pytest
from tests.unit.test_installation_database_io import Process
from tests.unit.test_installation_database_io import payload as payload

from ai_support.deployment_control import runtime_database_io as owner
from ai_support.deployment_control.runtime_database_child import connection_parameters


@pytest.mark.parametrize("end", [None, "soon", True, float("nan"), float("inf"), -1])
def test_invalid_deadline_refuses_without_launch(payload, tmp_path, monkeypatch, end):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid runtime deadline launched a child")

    monkeypatch.setattr(owner.subprocess, "Popen", forbidden)
    child = owner.RuntimeDatabaseChildOwner(tmp_path)
    result = child.run(payload, b"unit-password", b"unit-ca", end, Event())
    assert result == owner.DatabaseObservation("unresolved", True)
    assert not child._pending and not child._lock.locked()
    assert list(tmp_path.iterdir()) == []
    assert child.close()


def test_runtime_connection_has_fixed_identity_and_transport(payload, tmp_path):
    values = connection_parameters(payload, b"unit-password", tmp_path / "ca.pem")
    assert values["user"] == payload["binding"]["runtime_role"]
    assert values["user"] != payload["binding"]["migration_role"]
    assert values["host"] == payload["target"]["hostname"]
    assert values["dbname"] == payload["binding"]["database_name"]
    assert values["application_name"] == "aep-runtime-original"
    assert values["sslmode"] == "verify-full" and values["sslcertmode"] == "disable"
    assert values["require_auth"] == "scram-sha-256" and values["channel_binding"] == "require"
    assert values["gssencmode"] == "disable"


@pytest.mark.parametrize("cutoff", ["cancel", "deadline"])
def test_late_cutoff_withholds_success_after_child_cleanup(payload, tmp_path, monkeypatch, cutoff):
    now, cancel = [monotonic()], Event()
    end = now[0] + 10

    def received(*args):
        if cutoff == "cancel":
            cancel.set()
        else:
            now[0] = end + 1
        return {"state": "present", "implementation": "binary", "libpq_version": 180006}

    monkeypatch.setattr(owner.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *args, **kwargs: Process())
    monkeypatch.setattr(owner.RuntimeDatabaseChildOwner, "_receive", staticmethod(received))
    child = owner.RuntimeDatabaseChildOwner(tmp_path)
    assert child.run(
        payload, b"unit-password", b"unit-ca", end, cancel
    ) == owner.DatabaseObservation("unresolved", True)
    assert not child._pending and list(tmp_path.iterdir()) == []
    assert child.close()
