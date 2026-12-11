"""Fixed captured-package SQL operation; lifecycle alone owns dispatch permission."""

import time

import psycopg
from psycopg import pq

from ai_support.db.installation_schema import (
    create_schema,
    lock_schema,
    require_absent,
    verify_schema,
)

from .installation_database_child import _remaining, connection_parameters
from .installation_database_io import validate_payload
from .registry import _bounds, _owner


def transaction(connection, mode, payload, end):
    _remaining(end)
    started = time.monotonic()
    with connection.transaction():
        if mode != "create":
            connection.execute("SET TRANSACTION READ ONLY")
        _bounds(connection)
        _owner(connection, payload["binding"])
        lock_schema(connection)
        if mode in {"preflight", "create"}:
            require_absent(connection)
            state = "absent"
            if mode == "create":
                _remaining(end)
                create_schema(connection, payload["binding"], payload["schema"])
                state = "present"
        else:
            verify_schema(connection, payload["binding"], payload["schema"])
            state = "present"
        _remaining(end)
        if time.monotonic() - started >= 10:
            raise ValueError("installation_schema_deadline")
    return state


def execute(mode, payload, password, ca_path, end):
    if pq.__impl__ != "binary" or not 180000 <= pq.version() < 190000:
        raise ValueError("installation_schema_libpq")
    if mode not in {"preflight", "create", "observe"}:
        raise ValueError("installation_schema_mode")
    payload = validate_payload(payload)
    _remaining(end)
    parameters = connection_parameters(payload, password, ca_path)
    parameters["application_name"] = "aep-application-schema"
    with psycopg.connect(autocommit=True, **parameters) as connection:
        if not connection.pgconn.ssl_in_use:
            raise ValueError("installation_schema_tls")
        return transaction(connection, mode, payload, end)
