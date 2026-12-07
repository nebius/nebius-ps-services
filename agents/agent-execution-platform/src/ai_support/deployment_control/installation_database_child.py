"""Fixed subprocess entry point for one original-database transaction.

The private lifecycle owner decides whether to send create. This child does not
reconstruct that authority, retry a create, or adopt an existing platform.
"""

from __future__ import annotations

import math
import os
import stat
import sys
import time
from pathlib import Path

import psycopg
from psycopg import pq, sql
from psycopg.rows import dict_row

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.installation import (
    insert_journal_pin,
    insert_platform,
    lock_platform,
    read_platform,
)
from ai_support.local_operators.journal import digest, shape

from .installation_database_io import (
    CA_BYTES,
    CONTROL_BYTES,
    PASSWORD_BYTES,
    validate_password,
    validate_payload,
)
from .registry import _bounds, _owner


def _remaining(end):
    if time.monotonic() >= end:
        raise ValueError("installation_database_deadline")


def connection_parameters(payload, password, ca_path):
    binding, target = payload["binding"], payload["target"]
    return {
        "host": target["hostname"],
        "port": target["port"],
        "dbname": binding["database_name"],
        "user": binding["migration_role"],
        "password": validate_password(password),
        "sslmode": "verify-full",
        "sslrootcert": str(ca_path),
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


def _schema(connection, binding):
    owner = binding["owner_role"]
    if connection.execute(
        "SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname='aep'"
    ).fetchone() != (owner,):
        raise ValueError("installation_database_schema")
    for table in (
        "local_platforms",
        "local_journal_pins",
        binding["migration_ledger"].split(".")[-1],
    ):
        if connection.execute(
            "SELECT c.relkind,pg_get_userbyid(c.relowner) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='aep' AND c.relname=%s",
            (table,),
        ).fetchone() != ("r", owner):
            raise ValueError("installation_database_schema")
    ledger = sql.Identifier("aep", binding["migration_ledger"].split(".")[-1])
    if connection.execute(
        sql.SQL("SELECT version FROM {} WHERE version=53").format(ledger)
    ).fetchone() != (53,):
        raise ValueError("installation_database_schema")


def _pair(connection, payload):
    origin = payload["origin"]
    identity = origin["identity"]
    key = identity["deployment_id"], identity["environment_id"]
    anchor = read_platform(connection, key)
    # A foreign generation must not be mistaken for absent attachment.
    pins = connection.execute(
        "SELECT recovery_generation,record FROM aep.local_journal_pins WHERE deployment_id=%s AND environment_id=%s",
        key,
    ).fetchall()
    if anchor is None and not pins:
        return "absent"
    if (
        anchor is not None
        and anchor["recovery_generation"] == identity["recovery_generation"]
        and anchor["original_installation"] == origin
        and len(pins) == 1
        and pins[0]["recovery_generation"] == identity["recovery_generation"]
        and pins[0]["record"] == payload["pin_record"]
    ):
        return "present"
    return "unresolved"


def transaction(connection, mode, payload, end):
    """A read-only preflight/readback or one atomic create under the shared lock."""
    _remaining(end)
    started = time.monotonic()
    with connection.transaction():
        if mode != "create":
            connection.execute("SET TRANSACTION READ ONLY")
        _bounds(connection)
        _owner(connection, payload["binding"])
        _schema(connection, payload["binding"])
        connection.row_factory = dict_row
        identity = payload["origin"]["identity"]
        key = identity["deployment_id"], identity["environment_id"]
        lock_platform(connection, key)
        state = _pair(connection, payload)
        if mode == "create":
            if state != "absent":
                raise ValueError("installation_database_not_absent")
            _remaining(end)
            insert_platform(
                connection, key, identity["recovery_generation"], origin=payload["origin"]
            )
            insert_journal_pin(
                connection, key, identity["recovery_generation"], payload["pin_record"]
            )
            state = "present"
        elif mode == "preflight" and state != "absent" or mode == "observe" and state != "present":
            state = "unresolved"
        _remaining(end)
        if time.monotonic() - started >= 10:
            raise ValueError("installation_database_deadline")
    # COMMIT acknowledgment is not independent readback. The lifecycle owner
    # must invoke a new observe child before publishing complete.
    return state


def execute(mode, payload, password, ca_path, end):
    if pq.__impl__ != "binary" or not 180000 <= pq.version() < 190000:
        raise ValueError("installation_database_libpq")
    if mode not in {"preflight", "create", "observe"}:
        raise ValueError("installation_database_mode")
    payload = validate_payload(payload)
    _remaining(end)
    with psycopg.connect(
        autocommit=True, **connection_parameters(payload, password, ca_path)
    ) as connection:
        if not connection.pgconn.ssl_in_use:
            raise ValueError("installation_database_tls")
        return transaction(connection, mode, payload, end)


def _descriptor(number, maximum):
    fd = int(number)
    if fd < 3:
        raise ValueError("installation_database_descriptor")
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError("installation_database_descriptor")
    with os.fdopen(fd, "rb", closefd=True) as stream:
        raw = stream.read(maximum + 1)
    if not raw or len(raw) > maximum:
        raise ValueError("installation_database_descriptor")
    return raw


def main():
    result = {"state": "unresolved", "implementation": pq.__impl__, "libpq_version": pq.version()}
    try:
        if len(sys.argv) != 3 or sys.argv[1] == sys.argv[2]:
            raise ValueError("installation_database_protocol")
        request = strict_json(
            _descriptor(sys.argv[1], CONTROL_BYTES + 1024), max_bytes=CONTROL_BYTES + 1024
        )
        shape(request, {"mode", "payload", "end"})
        end = request["end"]
        if type(end) not in (int, float) or not math.isfinite(end):
            raise ValueError("installation_database_deadline")
        password = _descriptor(sys.argv[2], PASSWORD_BYTES)
        ca_path = Path.cwd() / "ca.pem"
        fd = os.open(ca_path, os.O_RDONLY | os.O_NOFOLLOW)
        ca = _descriptor(str(fd), CA_BYTES)
        if digest(ca) != request["payload"]["target"]["ca_sha256"]:
            raise ValueError("installation_database_ca")
        result["state"] = execute(request["mode"], request["payload"], password, ca_path, end)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, psycopg.Error):
        pass
    sys.stdout.buffer.write(canonical_json(result))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
