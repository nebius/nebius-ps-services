"""Fixed migration journal transactions; no installation creation or caller SQL."""

from __future__ import annotations

import math
import os
import stat
import sys
import time
from pathlib import Path

import psycopg
from psycopg import pq
from psycopg.rows import dict_row

from ai_support.contracts import canonical_json, strict_json
from ai_support.db.installation_schema import lock_schema, verify_schema
from ai_support.deployment_control.installation_database_child import (
    _connection_parameters,
    _descriptor,
    _remaining,
)
from ai_support.deployment_control.installation_database_io import (
    CA_BYTES,
    CONTROL_BYTES,
    PASSWORD_BYTES,
    validate_payload,
)
from ai_support.deployment_control.registry import _bounds, _owner

from .inputs import require
from .installation import lock_platform
from .journal import digest, shape
from .migration_journal_transactions import (
    DATA_BYTES,
    RESULT_BYTES,
    validate_action,
)
from .migration_journal_transactions import (
    execute as execute_transaction,
)

REQUEST_BYTES = CONTROL_BYTES + DATA_BYTES + 4096


def connection_parameters(payload, password, ca_path):
    return _connection_parameters(
        payload,
        password,
        ca_path,
        user=payload["binding"]["migration_role"],
        application_name="aep-migration-journal",
    )


def transaction(connection, payload, action, data, end):
    """Guard and execute exactly one transaction; failures do not authorize retry."""
    validate_action(action, data)
    _remaining(end)
    started = time.monotonic()
    with connection.transaction():
        if action in {"pin", "attachment-admit", "seal-observe"}:
            connection.execute("SET TRANSACTION READ ONLY")
        _bounds(connection)
        _owner(connection, payload["binding"])
        lock_schema(connection)
        verify_schema(connection, payload["binding"], payload["schema"])
        connection.row_factory = dict_row
        identity = payload["origin"]["identity"]
        lock_platform(connection, (identity["deployment_id"], identity["environment_id"]))
        result = execute_transaction(connection, payload, action, data)
        require(type(result) is dict and len(canonical_json(result)) <= RESULT_BYTES)
        _remaining(end)
        require(time.monotonic() - started < 10)
    return result


def execute(payload, action, data, password, ca_path, end):
    require(pq.__impl__ == "binary" and 180000 <= pq.version() < 190000)
    payload = validate_payload(payload)
    validate_action(action, data)
    _remaining(end)
    with psycopg.connect(
        autocommit=True, **connection_parameters(payload, password, ca_path)
    ) as connection:
        require(connection.pgconn.ssl_in_use)
        return transaction(connection, payload, action, data, end)


def write_result(number, result):
    descriptor = int(number)
    require(descriptor >= 3)
    info = os.fstat(descriptor)
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o077
        and info.st_size == 0
    )
    raw = canonical_json(result)
    require(0 < len(raw) <= RESULT_BYTES)
    with os.fdopen(descriptor, "wb", closefd=True) as stream:
        stream.write(raw)
        stream.flush()


def main():
    observation = {
        "state": "unresolved",
        "implementation": pq.__impl__,
        "libpq_version": pq.version(),
    }
    try:
        require(len(sys.argv) == 4 and len(set(sys.argv[1:])) == 3)
        request = strict_json(_descriptor(sys.argv[1], REQUEST_BYTES), max_bytes=REQUEST_BYTES)
        shape(request, {"payload", "action", "data", "end"})
        end = request["end"]
        require(type(end) in (int, float) and math.isfinite(end))
        password = _descriptor(sys.argv[2], PASSWORD_BYTES)
        ca_path = Path.cwd() / "ca.pem"
        descriptor = os.open(ca_path, os.O_RDONLY | os.O_NOFOLLOW)
        ca = _descriptor(str(descriptor), CA_BYTES)
        require(digest(ca) == request["payload"]["target"]["ca_sha256"])
        result = execute(
            request["payload"], request["action"], request["data"], password, ca_path, end
        )
        write_result(sys.argv[3], result)
        _remaining(end)
        observation["state"] = "completed"
    except (OSError, ValueError, TypeError, KeyError, RecursionError, psycopg.Error):
        pass
    # Never put transaction records, credentials or exception text here.
    sys.stdout.buffer.write(canonical_json(observation))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
