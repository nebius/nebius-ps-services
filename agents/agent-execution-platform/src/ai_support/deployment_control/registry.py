"""One application registry authority and one bounded registered transaction owner."""

from __future__ import annotations

import hashlib
import time
from datetime import timedelta

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from ai_support.contracts import canonical_json
from ai_support.db.binding import check_identity, validate_binding, validate_connection

from .inputs import MAX_REGISTRATION_SECONDS, SERVICE_ROLE, command, identity, leaf, timestamp
from .transport import peer_from_scope

TRANSACTION_SECONDS = 10


def _binding(value):
    value = validate_binding(value)
    if value["database_name"] != "application_db":
        raise ValueError("Lifecycle identity requires application authority")
    return value


def _bounds(connection):
    # PostgreSQL 18 is the qualified owner. Unsupported settings fail closed.
    connection.execute("SET LOCAL lock_timeout='2s'")
    connection.execute("SET LOCAL statement_timeout='5s'")
    connection.execute("SET LOCAL idle_in_transaction_session_timeout='5s'")
    connection.execute("SET LOCAL transaction_timeout='10s'")
    connection.execute("SET LOCAL search_path=pg_catalog")


def _guard(connection, deployment, environment):
    key = canonical_json(["aep.lifecycle", deployment, environment]).decode()
    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))


def _clock(connection):
    return connection.execute("SELECT clock_timestamp()").fetchone()[0]


def _deadline(started):
    if time.monotonic() - started >= TRANSACTION_SECONDS:
        raise ValueError("Lifecycle transaction expired")


def _owner(connection, binding):
    check_identity(connection, binding, "migration")
    owner = binding["owner_role"]
    row = connection.execute(
        "SELECT rolcanlogin,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolinherit,rolreplication "
        "FROM pg_roles WHERE rolname=%s",
        (owner,),
    ).fetchone()
    database_owner = connection.execute(
        "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"
    ).fetchone()
    if row != (False,) * 7 or database_owner != (owner,):
        raise ValueError("Unsafe lifecycle migration owner")
    connection.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(owner)))


def _register_valid(certificate, expires, now):
    if not (
        certificate.not_before <= now < expires <= certificate.not_after
        and expires <= now + timedelta(seconds=MAX_REGISTRATION_SECONDS)
    ):
        raise ValueError("Lifecycle registration validity rejected")


def operate(binding, url, action, raw_command, certificate_pem=None):
    """Privileged local operator only. Inputs never enter exception text or receipts."""
    binding = _binding(binding)
    try:
        validate_connection(binding, url, "migration")
    except psycopg.Error:
        raise ValueError("Lifecycle database input rejected") from None
    request = command(action, raw_command)
    certificate = leaf(certificate_pem, pem=True) if action == "register" else None
    if action == "revoke" and certificate_pem is not None:
        raise ValueError("Revoke does not accept a certificate")
    digest_value = {"action": action, "command": request}
    if certificate:
        digest_value["certificate_sha256"] = certificate.fingerprint
    digest = hashlib.sha256(canonical_json(digest_value)).hexdigest()
    try:
        with psycopg.connect(url, autocommit=True, connect_timeout=5) as connection:
            with connection.transaction():
                started = time.monotonic()
                _bounds(connection)
                _owner(connection, binding)
                # One global command identity, even when competing requests name different scopes.
                connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ("aep.lifecycle.command:" + request["command_id"],),
                )
                _guard(connection, request["deployment_id"], request["environment_id"])
                prior = connection.execute(
                    "SELECT request_sha256,receipt FROM aep.lifecycle_operator_receipts WHERE command_id=%s",
                    (request["command_id"],),
                ).fetchone()
                if prior:
                    if prior[0] != digest:
                        raise ValueError("Lifecycle command identity conflict")
                    _deadline(started)
                    return prior[1]
                now = _clock(connection)
                if certificate:
                    expires = timestamp(request["expires_at"])
                    _register_valid(certificate, expires, now)
                    connection.execute(
                        "INSERT INTO aep.lifecycle_registrations "
                        "(registration_id,certificate_sha256,deployment_id,environment_id,service_role,instance_id,"
                        "revision,certificate_not_before,certificate_not_after,registered_at,expires_at) "
                        "VALUES(%s,%s,%s,%s,%s,%s,1,%s,%s,%s,%s)",
                        (
                            request["registration_id"],
                            certificate.fingerprint,
                            request["deployment_id"],
                            request["environment_id"],
                            request["service_role"],
                            request["instance_id"],
                            certificate.not_before,
                            certificate.not_after,
                            now,
                            expires,
                        ),
                    )
                    revision = 1
                else:
                    row = connection.execute(
                        "UPDATE aep.lifecycle_registrations SET revision=2,revoked_at=%s "
                        "WHERE registration_id=%s AND deployment_id=%s AND environment_id=%s "
                        "AND revision=%s AND revoked_at IS NULL RETURNING revision",
                        (
                            now,
                            request["registration_id"],
                            request["deployment_id"],
                            request["environment_id"],
                            request["expected_revision"],
                        ),
                    ).fetchone()
                    if row is None:
                        raise ValueError("Lifecycle revision conflict")
                    revision = row[0]
                receipt = {
                    "command_id": request["command_id"],
                    "request_sha256": digest,
                    "registration_id": request["registration_id"],
                    "action": action,
                    "deployment_id": request["deployment_id"],
                    "environment_id": request["environment_id"],
                    "expected_revision": request["expected_revision"],
                    "revision": revision,
                    "migration_role": binding["migration_role"],
                    "recorded_at": now.isoformat(),
                }
                connection.execute(
                    "INSERT INTO aep.lifecycle_operator_receipts VALUES(%s,%s,%s,%s,%s)",
                    (
                        request["command_id"],
                        digest,
                        request["registration_id"],
                        binding["migration_role"],
                        Jsonb(receipt),
                    ),
                )
                _deadline(started)
                if certificate:
                    _register_valid(certificate, expires, _clock(connection))
                # Nothing follows this final check inside the transaction except COMMIT.
            return receipt
    except psycopg.Error:
        raise ValueError("Lifecycle operator transaction rejected") from None


class RegisteredLifecycle:
    """Server-owned SQL-only transaction; no request body, header or caller identity grants access.

    The callback is trusted local implementation code, not a plugin or remote command.
    It must not perform network I/O or manage transaction/role/settings. This owner
    commits only after its final fresh registration check. Future activation must
    additionally compose its independently owned database fence here.
    """

    def __init__(self, pool, deployment_id, environment_id, service_role=SERVICE_ROLE):
        self.pool = pool
        self.binding = _binding(pool.binding)
        self.deployment = identity(deployment_id)
        self.environment = identity(environment_id)
        if service_role != SERVICE_ROLE:
            raise ValueError("Invalid lifecycle service role")
        self.service_role = service_role

    def _current(self, connection, peer):
        row = connection.execute(
            "SELECT registration_id,instance_id,revision FROM aep.lifecycle_registrations "
            "WHERE certificate_sha256=%s AND deployment_id=%s AND environment_id=%s "
            "AND service_role=%s AND revoked_at IS NULL "
            "AND certificate_not_before=%s AND certificate_not_after=%s "
            "AND certificate_not_before<=clock_timestamp() AND clock_timestamp()<expires_at "
            "AND clock_timestamp()<certificate_not_after",
            (
                peer.fingerprint,
                self.deployment,
                self.environment,
                self.service_role,
                peer.not_before,
                peer.not_after,
            ),
        ).fetchone()
        if row is None:
            raise ValueError("Lifecycle registration unavailable")
        return row

    def run(self, scope, local_sql):
        peer = peer_from_scope(scope)
        try:
            with self.pool.connection(timeout=5) as connection:
                check_identity(connection, self.binding, "runtime")
                with connection.transaction():
                    started = time.monotonic()
                    _bounds(connection)
                    _guard(connection, self.deployment, self.environment)
                    registration = self._current(connection, peer)
                    result = local_sql(connection, registration)
                    _deadline(started)
                    self._current(connection, peer)
                    # No caller work, I/O or additional SQL after this validity check.
                return result
        except psycopg.Error:
            raise ValueError("Lifecycle transaction rejected") from None
