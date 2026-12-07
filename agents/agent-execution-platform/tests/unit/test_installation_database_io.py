"""Declared unit faults for SQL isolation, exact pairs and atomic transaction ownership."""

import copy
import os
import subprocess
import threading
from contextlib import contextmanager
from dataclasses import FrozenInstanceError
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest
from tests.fixtures.installation_schema import synthetic_projection

from ai_support.contracts import canonical_json, strict_json
from ai_support.deployment_control import installation_database_child as child
from ai_support.deployment_control import installation_database_io as owner
from ai_support.local_operators.installation import read_platform
from ai_support.local_operators.journal import digest


@pytest.fixture
def payload():
    binding = {
        "database_name": "application_db",
        "cluster_binding_id": "cluster",
        "owner_role": "application_owner",
        "runtime_role": "application_runtime",
        "migration_role": "application_migration",
        "pool_limit": 2,
        "migration_ledger": "aep.application_migrations",
        "object_namespace": "application",
        "runtime_secret_ref": "application-runtime",
        "migration_secret_ref": "application-migration",
        "runtime_database_access": ["application_db"],
        "migration_database_access": ["application_db"],
    }
    identity = {
        "deployment_id": "deployment",
        "environment_id": "environment",
        "recovery_generation": "original",
    }
    pin = {
        "format": "aep.local-journal-initialization.v1",
        "identity": identity,
        "initialization_id": "journal",
        "profile_sha256": "a" * 64,
        "service_binding_id": "journal",
        "endpoint": "https://journal.example.invalid",
        "region": "test",
        "bucket": "journal",
        "key_prefix": "original",
        "head_key": "original/head",
    }
    locator = {
        "format": "aep.local-journal-installation.v1",
        "identity": identity,
        "kubernetes_api_origin": "https://cluster.example.invalid",
        "namespace": "control",
        "pin_uid": "pin",
        "pin_sha256": digest(canonical_json(pin)),
        "genesis_head": {
            "key": pin["head_key"],
            "version_id": "first",
            "sha256": "c" * 64,
            "bytes": 1,
        },
    }
    target = {"hostname": "localhost", "port": 5432, "ca_sha256": digest(b"unit-ca")}
    origin = {
        "format": "aep.installation-database-origin.v1",
        "original_authority_sha256": "1" * 64,
        "journal_authority_sha256": "2" * 64,
        "database_authority_sha256": "3" * 64,
        "identity": identity,
        "operation_id": "database",
        "profile_sha256": "a" * 64,
        "binding_sha256": digest(canonical_json(binding)),
        "target": target,
        "original_target": {
            "api_origin": locator["kubernetes_api_origin"],
            "ca_sha256": "4" * 64,
            "cluster_namespace": {
                "name": "kube-system",
                "uid": "11111111-1111-1111-1111-111111111111",
            },
            "control_namespace": {"name": "control", "uid": "22222222-2222-2222-2222-222222222222"},
        },
        "installation": locator,
    }
    return {
        "binding": binding,
        "target": target,
        "origin": origin,
        "pin_record": {"pin": pin, "installation": locator},
        "schema": synthetic_projection(origin),
    }


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.1",
        "0x7f000001",
        "0x7f.0.0.1",
        "::1",
        "/tmp/db",
        "host,other",
        "host:5432",
        "host.",
        "a..b",
        "-host",
        "a" * 64,
        "ünicode",
        "host\n",
    ],
)
def test_target_rejects_address_and_conninfo_forms(payload, host):
    with pytest.raises(ValueError):
        owner.validate_target(dict(payload["target"], hostname=host))


@pytest.mark.parametrize("port", [True, 5432.0, "5432", 0, 65536])
def test_target_exact_integer_survives_payload_boundary(payload, port):
    payload["target"]["port"] = port
    with pytest.raises(ValueError):
        owner.validate_payload(payload)


def test_closed_payload_detaches_and_binds_exact_pair(payload):
    detached = owner.validate_payload(payload)
    payload["binding"]["pool_limit"] = 3
    assert detached["binding"]["pool_limit"] == 2
    with pytest.raises(ValueError):
        owner.validate_payload(payload)


@pytest.mark.parametrize(
    "field", ["identity", "profile_sha256", "installation", "target", "binding_sha256"]
)
def test_origin_mismatch_never_becomes_authority(payload, field):
    payload["origin"] = copy.deepcopy(payload["origin"])
    payload["origin"][field] = None
    with pytest.raises((ValueError, TypeError)):
        owner.validate_payload(payload)


@pytest.mark.parametrize("password", [b"", b"a\0b", b"\xff", b"a" * 4097, "password"])
def test_credential_bounds(password):
    with pytest.raises((ValueError, TypeError)):
        owner.validate_password(password)


def test_fixed_connection_parameters(payload):
    params = child.connection_parameters(payload, b"unit-password", Path("/captured/ca.pem"))
    assert params == {
        "host": "localhost",
        "port": 5432,
        "dbname": "application_db",
        "user": "application_migration",
        "password": "unit-password",
        "sslmode": "verify-full",
        "sslrootcert": "/captured/ca.pem",
        "sslcertmode": "disable",
        "sslnegotiation": "postgres",
        "gssencmode": "disable",
        "require_auth": "scram-sha-256",
        "channel_binding": "require",
        "connect_timeout": 5,
        "target_session_attrs": "read-write",
        "load_balance_hosts": "disable",
        "options": "-c search_path=",
        "application_name": "aep-original-database",
    }


class Database:
    """Declared unit transaction model. Native PostgreSQL owns SQL guard qualification."""

    def __init__(self):
        self.anchor, self.pins, self.calls = None, [], []
        self.fail_pin = False
        self.commits = self.rollbacks = 0

    @contextmanager
    def transaction(self):
        before = copy.deepcopy((self.anchor, self.pins))
        try:
            yield
        except Exception:
            self.anchor, self.pins = before
            self.rollbacks += 1
            raise
        else:
            self.commits += 1

    def execute(self, statement, parameters=()):
        self.calls.append(statement)
        if statement.startswith("SELECT * FROM aep.local_platforms"):
            return SimpleNamespace(fetchone=lambda: self.anchor)
        if statement.startswith("SELECT recovery_generation,record"):
            return SimpleNamespace(fetchall=lambda: self.pins)
        if statement.startswith("INSERT INTO aep.local_platforms"):
            self.anchor = {
                "recovery_generation": parameters[2],
                "original_installation": parameters[4].obj,
            }
        if statement.startswith("INSERT INTO aep.local_journal_pins"):
            if self.fail_pin:
                raise ValueError("declared between-insert failure")
            self.pins.append({"recovery_generation": parameters[2], "record": parameters[3].obj})
        return SimpleNamespace(fetchone=lambda: None)


@pytest.fixture
def database(monkeypatch):
    for name in ("_bounds", "_owner", "lock_schema", "verify_schema"):
        monkeypatch.setattr(child, name, lambda *_args: None)
    return Database()


def test_preflight_and_observe_do_not_create(payload, database):
    assert child.transaction(database, "preflight", payload, monotonic() + 10) == "absent"
    assert child.transaction(database, "observe", payload, monotonic() + 10) == "unresolved"
    assert not any(query.startswith("INSERT") for query in database.calls)
    assert database.calls.count("SET TRANSACTION READ ONLY") == 2


def test_runtime_anchor_projection_does_not_request_migration_only_provenance():
    calls = []
    connection = SimpleNamespace(
        execute=lambda query, key: (
            calls.append(query)
            or SimpleNamespace(fetchone=lambda: {"recovery_generation": "original"})
        )
    )
    assert read_platform(connection, ("deployment", "environment"), generation_only=True) == {
        "recovery_generation": "original"
    }
    assert calls == [
        "SELECT recovery_generation FROM aep.local_platforms WHERE deployment_id=%s AND environment_id=%s"
    ]


def test_one_locked_transaction_and_independent_progressed_observation(payload, database):
    assert child.transaction(database, "create", payload, monotonic() + 10) == "present"
    assert database.commits == 1
    assert database.calls[0].startswith("SELECT pg_advisory_xact_lock")
    database.anchor.update(completed_enrollment=True, epoch=7, sequence=9, head_sha256="b" * 64)
    assert child.transaction(database, "observe", payload, monotonic() + 10) == "present"
    assert database.anchor["sequence"] == 9
    with pytest.raises(ValueError):
        child.transaction(database, "create", payload, monotonic() + 10)
    assert len(database.pins) == 1


def test_between_insert_failure_rolls_back_both_rows(payload, database):
    database.fail_pin = True
    with pytest.raises(ValueError):
        child.transaction(database, "create", payload, monotonic() + 10)
    assert database.anchor is None and not database.pins and database.rollbacks == 1


@pytest.mark.parametrize("fault", ["unproven", "origin", "pin", "missing_pin", "generation"])
def test_reconciliation_never_adopts_unproven_or_partial_pairs(payload, database, fault):
    child.transaction(database, "create", payload, monotonic() + 10)
    if fault == "unproven":
        database.anchor["original_installation"] = None
    elif fault == "origin":
        database.anchor["original_installation"] = {}
    elif fault == "pin":
        database.pins[0]["record"] = {}
    elif fault == "missing_pin":
        database.pins.clear()
    else:
        database.pins[0]["recovery_generation"] = "other"
    before = copy.deepcopy((database.anchor, database.pins))
    assert child.transaction(database, "observe", payload, monotonic() + 10) == "unresolved"
    assert child.transaction(database, "preflight", payload, monotonic() + 10) == "unresolved"
    with pytest.raises(ValueError):
        child.transaction(database, "create", payload, monotonic() + 10)
    assert (database.anchor, database.pins) == before


@pytest.mark.parametrize(
    ("implementation", "version"),
    [("python", 180006), ("c", 180006), ("binary", 170000), ("binary", 190000)],
)
def test_actual_libpq_is_checked_before_connection(payload, monkeypatch, implementation, version):
    monkeypatch.setattr(child.pq, "__impl__", implementation)
    monkeypatch.setattr(child.pq, "version", lambda: version)
    monkeypatch.setattr(
        child.psycopg, "connect", lambda **_kwargs: pytest.fail("unqualified connection")
    )
    with pytest.raises(ValueError):
        child.execute("preflight", payload, b"unit", Path("/ca"), monotonic() + 10)


class Process:
    stdin = stdout = None
    returncode = 0

    def poll(self):
        return self.returncode

    def kill(self):
        self.killed = True

    def wait(self, timeout):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("fixed-child", timeout)


def test_child_isolation_and_protected_descriptor_handoff(payload, monkeypatch, tmp_path):
    tmp_path.chmod(0o700)
    seen = {}
    for name in (
        "PGHOST",
        "PGOPTIONS",
        "PGSERVICE",
        "SSL_CERT_FILE",
        "PYTHONPATH",
        "DYLD_LIBRARY_PATH",
        "LD_PRELOAD",
    ):
        monkeypatch.setenv(name, "poisoned")

    def launch(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        fd, secret = kwargs["pass_fds"]
        assert strict_json(os.read(fd, owner.CONTROL_BYTES + 1024))["payload"] == payload
        assert os.read(secret, 4097) == b"unit-password"
        assert os.fstat(secret).st_mode & 0o077 == 0
        return Process()

    monkeypatch.setattr(owner.subprocess, "Popen", launch)
    monkeypatch.setattr(
        owner.DatabaseChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {"state": "absent", "implementation": "binary", "libpq_version": 180006}
        ),
    )
    sql = owner.DatabaseChildOwner(tmp_path)
    result = sql.run(
        "preflight", payload, b"unit-password", b"unit-ca", monotonic() + 10, threading.Event()
    )
    assert result == owner.DatabaseObservation("absent", True, "binary", 180006)
    assert seen["argv"][1:5] == [
        "-I",
        "-B",
        "-m",
        "ai_support.deployment_control.installation_database_child",
    ]
    assert set(seen["env"]) == {
        "PATH",
        "HOME",
        "PSYCOPG_IMPL",
        "PGSYSCONFDIR",
        "PGSERVICEFILE",
        "PGPASSFILE",
    }
    assert "unit-password" not in str(seen)
    assert not list(tmp_path.iterdir()) and sql.close()
    with pytest.raises(FrozenInstanceError):
        result.state = "present"


def test_uncertain_child_retains_workspace_until_actual_join(payload, monkeypatch, tmp_path):
    tmp_path.chmod(0o700)
    process = Process()
    process.returncode = None
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(
        owner.DatabaseChildOwner,
        "_receive",
        staticmethod(lambda *_: (_ for _ in ()).throw(ValueError("declared lost reply"))),
    )
    sql = owner.DatabaseChildOwner(tmp_path)
    result = sql.run(
        "create", payload, b"unit-password", b"unit-ca", monotonic() + 10, threading.Event()
    )
    assert result == owner.DatabaseObservation("unresolved", False)
    assert list(tmp_path.iterdir()) and not sql.close()
    assert (
        sql.run(
            "observe", payload, b"unit-password", b"unit-ca", monotonic() + 10, threading.Event()
        ).local_quiescent
        is False
    )
    process.returncode = -9
    assert sql.close() and not list(tmp_path.iterdir())


def test_stream_close_fault_releases_lock_and_retains_cleanup(payload, monkeypatch, tmp_path):
    tmp_path.chmod(0o700)

    class Stream:
        attempts = 0

        def close(self):
            self.attempts += 1
            if self.attempts == 1:
                raise OSError("declared close fault")

    process = Process()
    process.stdout = Stream()
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(
        owner.DatabaseChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {"state": "present", "implementation": "binary", "libpq_version": 180006}
        ),
    )
    sql = owner.DatabaseChildOwner(tmp_path)
    result = sql.run(
        "create", payload, b"unit-password", b"unit-ca", monotonic() + 10, threading.Event()
    )
    assert result.local_quiescent is False
    assert not sql._lock.locked() and sql._pending
    assert sql.close() and not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("implementation", "version"),
    [("python", 180006), ("c", 180006), ("binary", 170006), ("binary", 190000)],
)
def test_failed_qualification_retains_only_nonsecret_actual_metadata(
    payload, monkeypatch, tmp_path, implementation, version
):
    tmp_path.chmod(0o700)
    monkeypatch.setattr(owner.subprocess, "Popen", lambda *_args, **_kwargs: Process())
    monkeypatch.setattr(
        owner.DatabaseChildOwner,
        "_receive",
        staticmethod(
            lambda *_: {
                "state": "present",
                "implementation": implementation,
                "libpq_version": version,
            }
        ),
    )
    sql = owner.DatabaseChildOwner(tmp_path)
    result = sql.run(
        "preflight", payload, b"unit-password", b"unit-ca", monotonic() + 10, threading.Event()
    )
    assert result == owner.DatabaseObservation("unresolved", True, implementation, version)
    assert sql.close()


@pytest.mark.parametrize("fault", ["oversize", "cancel", "expired", "status", "duplicate"])
def test_reply_transport_is_bounded_and_cancellable(fault):
    read, write = os.pipe()
    process = Process()
    process.stdout = os.fdopen(read, "rb")
    cancel = threading.Event()
    data = (
        b"x" * 1025 if fault == "oversize" else b'{"a":1,"a":2}' if fault == "duplicate" else b"{}"
    )
    os.write(write, data)
    os.close(write)
    if fault == "cancel":
        cancel.set()
    if fault == "status":
        process.returncode = 1
    try:
        with pytest.raises(ValueError):
            owner.DatabaseChildOwner._receive(
                process, monotonic() + (-1 if fault == "expired" else 10), cancel
            )
    finally:
        process.stdout.close()


@pytest.mark.parametrize("fault", ["cancel", "expired", "ca", "mode"])
def test_invalid_or_cancelled_request_never_spawns(payload, monkeypatch, tmp_path, fault):
    tmp_path.chmod(0o700)
    cancel = threading.Event()
    if fault == "cancel":
        cancel.set()
    monkeypatch.setattr(
        owner.subprocess, "Popen", lambda *_args, **_kwargs: pytest.fail("unexpected dispatch")
    )
    sql = owner.DatabaseChildOwner(tmp_path)
    result = sql.run(
        "other" if fault == "mode" else "create",
        payload,
        b"unit-password",
        b"wrong" if fault == "ca" else b"unit-ca",
        monotonic() + (-1 if fault == "expired" else 10),
        cancel,
    )
    assert result == owner.DatabaseObservation("unresolved", True) and sql.close()
