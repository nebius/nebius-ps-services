"""Protected runtime child and owned cleanup models; originals use integration."""

import os
import threading
from time import monotonic

import pytest
from tests.unit.test_installation_database_io import Process
from tests.unit.test_installation_database_io import payload as payload

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators import migration_journal_io as transport
from ai_support.local_operators.migration_journal_child import connection_parameters

DATA = {}


def test_migration_journal_connection_has_fixed_role_and_transport(payload, tmp_path):
    values = connection_parameters(payload, b"unit-password", tmp_path / "ca.pem")
    assert values["user"] == payload["binding"]["migration_role"]
    assert values["user"] != payload["binding"]["runtime_role"]
    assert values["application_name"] == "aep-migration-journal"
    assert values["host"] == payload["target"]["hostname"]
    assert values["dbname"] == payload["binding"]["database_name"]
    assert values["sslmode"] == "verify-full" and values["sslcertmode"] == "disable"
    assert values["require_auth"] == "scram-sha-256" and values["channel_binding"] == "require"
    assert values["gssencmode"] == "disable"


@pytest.mark.parametrize("end", [None, "soon", True, float("nan"), float("inf"), -1])
def test_invalid_deadline_refuses_without_launch(payload, tmp_path, monkeypatch, end):
    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid runtime deadline launched a child")

    monkeypatch.setattr(transport.subprocess, "Popen", forbidden)
    owner = transport.MigrationJournalChildOwner(tmp_path)
    result = owner.run(payload, "pin", DATA, b"unit-password", b"unit-ca", end, threading.Event())
    assert result == transport.MigrationJournalObservation("unresolved", True)
    assert not owner._pending and not owner._lock.locked()
    assert owner.close() and not list(tmp_path.iterdir())


@pytest.mark.parametrize("cutoff", [None, "cancel", "deadline"])
def test_fixed_protected_child_withholds_success_after_late_cutoff(
    payload, tmp_path, monkeypatch, cutoff
):
    clock, cancel = [monotonic()], threading.Event()
    end = clock[0] + 10

    def launch(argv, **kwargs):
        assert argv[1:5] == [
            "-I",
            "-B",
            "-m",
            "ai_support.local_operators.migration_journal_child",
        ]
        assert "PGPASSWORD" not in kwargs["env"] and "PYTHONPATH" not in kwargs["env"]
        request, credential, reply = kwargs["pass_fds"]
        assert len({request, credential, reply}) == 3
        assert strict_json(os.read(request, 100_000))["action"] == "pin"
        assert os.read(credential, 4097) == b"unit-password"
        assert os.fstat(reply).st_mode & 0o077 == 0
        os.write(reply, canonical_json({"pin_record": payload["pin_record"]}))
        return Process()

    monkeypatch.setattr(transport.subprocess, "Popen", launch)
    monkeypatch.setattr(transport.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        transport.MigrationJournalChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {"state": "completed", "implementation": "binary", "libpq_version": 180006}
        ),
    )
    original_reap = transport.MigrationJournalChildOwner._reap

    def reap(owner, attempt):
        quiet = original_reap(attempt)
        if cutoff == "cancel":
            cancel.set()
        elif cutoff == "deadline":
            clock[0] = end
        return quiet

    monkeypatch.setattr(transport.MigrationJournalChildOwner, "_reap", reap)
    owner = transport.MigrationJournalChildOwner(tmp_path)
    result = owner.run(payload, "pin", DATA, b"unit-password", b"unit-ca", end, cancel)
    expected = (
        transport.MigrationJournalObservation("unresolved", True)
        if cutoff
        else transport.MigrationJournalObservation(
            "completed", True, {"pin_record": payload["pin_record"]}
        )
    )
    assert result == expected
    assert owner.close() and not list(tmp_path.iterdir())
