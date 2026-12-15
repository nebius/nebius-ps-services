"""Fixed captured-package SQL operation; lifecycle alone owns dispatch permission."""

import time

import psycopg
from psycopg import pq

from ai_support.db.application_installation_context import _read_context, _wire_context
from ai_support.db.installation_schema import (
    create_schema,
    lock_schema,
    require_absent,
    verify_schema,
)

from .installation_database_child import _remaining, connection_parameters
from .installation_database_io import validate_payload
from .installation_domain_profiles import origin_profile
from .registry import _bounds, _owner


def transaction(connection, mode, payload, application_context, end):
    _wire_context(application_context, payload)
    profile = origin_profile(payload["origin"])
    verify = verify_schema
    if profile.domain != "application_db":
        from ai_support.db.domain_installation_schema import create_schema as create_domain
        from ai_support.db.domain_installation_schema import verify_schema as verify_domain

        verify = verify_domain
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
                if profile.domain == "application_db":
                    create_schema(connection, payload, application_context)
                else:
                    create_domain(connection, payload["binding"], payload["schema"])
                state = "present"
        else:
            verify(connection, payload["binding"], payload["schema"])
            state = "present"
        _remaining(end)
        if time.monotonic() - started >= 10:
            raise ValueError("installation_schema_deadline")
    return state


def execute(mode, payload, application_context, password, ca_path, end):
    if pq.__impl__ != "binary" or not 180000 <= pq.version() < 190000:
        raise ValueError("installation_schema_libpq")
    if mode not in {"preflight", "create", "observe"}:
        raise ValueError("installation_schema_mode")
    payload = validate_payload(payload)
    context = _read_context(application_context, payload)
    _remaining(end)
    parameters = connection_parameters(payload, password, ca_path)
    parameters["application_name"] = "aep-" + origin_profile(payload["origin"]).key + "-schema"
    with psycopg.connect(autocommit=True, **parameters) as connection:
        if not connection.pgconn.ssl_in_use:
            raise ValueError("installation_schema_tls")
        return transaction(connection, mode, payload, context, end)
