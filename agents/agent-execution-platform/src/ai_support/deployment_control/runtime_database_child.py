"""Fixed read-only runtime-original SQL child, never an initializer or permission."""

import math
import os
import sys
import time
from pathlib import Path

import psycopg
from psycopg import pq

from ai_support.contracts import canonical_json, strict_json
from ai_support.local_operators.journal import digest, shape
from ai_support.local_operators.runtime_installation import verify_runtime_original

from .installation_database_child import _connection_parameters, _descriptor, _remaining
from .installation_database_io import CA_BYTES, CONTROL_BYTES, PASSWORD_BYTES, validate_payload


def connection_parameters(payload, password, ca_path):
    return _connection_parameters(
        payload,
        password,
        ca_path,
        user=payload["binding"]["runtime_role"],
        application_name="aep-runtime-original",
    )


def transaction(connection, payload, end):
    _remaining(end)
    started = time.monotonic()
    with connection.transaction():
        connection.execute("SET TRANSACTION READ ONLY")
        verify_runtime_original(connection, payload)
        _remaining(end)
        if time.monotonic() - started >= 10:
            raise ValueError("runtime_database_deadline")
    _remaining(end)
    return "present"


def execute(payload, password, ca_path, end):
    if pq.__impl__ != "binary" or not 180000 <= pq.version() < 190000:
        raise ValueError("runtime_database_libpq")
    payload = validate_payload(payload)
    _remaining(end)
    with psycopg.connect(
        autocommit=True, **connection_parameters(payload, password, ca_path)
    ) as connection:
        if not connection.pgconn.ssl_in_use:
            raise ValueError("runtime_database_tls")
        return transaction(connection, payload, end)


def main():
    result = {"state": "unresolved", "implementation": pq.__impl__, "libpq_version": pq.version()}
    try:
        if len(sys.argv) != 3 or sys.argv[1] == sys.argv[2]:
            raise ValueError("runtime_database_protocol")
        request = strict_json(
            _descriptor(sys.argv[1], CONTROL_BYTES + 1024), max_bytes=CONTROL_BYTES + 1024
        )
        shape(request, {"payload", "end"})
        end = request["end"]
        if type(end) not in (int, float) or not math.isfinite(end):
            raise ValueError("runtime_database_deadline")
        password = _descriptor(sys.argv[2], PASSWORD_BYTES)
        ca_path = Path.cwd() / "ca.pem"
        fd = os.open(ca_path, os.O_RDONLY | os.O_NOFOLLOW)
        ca = _descriptor(str(fd), CA_BYTES)
        if digest(ca) != request["payload"]["target"]["ca_sha256"]:
            raise ValueError("runtime_database_ca")
        result["state"] = execute(request["payload"], password, ca_path, end)
    except (OSError, ValueError, TypeError, KeyError, RecursionError, psycopg.Error):
        pass
    sys.stdout.buffer.write(canonical_json(result))
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
